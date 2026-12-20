"""Comprehensive Popperian Falsification and Unit Test Suite for Draftweaver MTG Draft Engine.

Verifies:
1. Mathematical Scoring Engine (`scripts/draft_engine/scoring_engine.py`):
   - Baseline GIH WR, IWD, rarity/CMC fallbacks
   - Bayesian 10-archetype probability updates & commitment progression
   - Curve deficit/saturation adjustments
   - State transition synergy loops
   - 1-55 composite rating calibration, tier badges, and micro-insights
   - Popperian edge cases: empty packs, NaN/infinite win-rates, string percentages, tie-breaking
2. Post-Draft 40-Card Deck Knapsack Optimizer (`scripts/draft_engine/deck_optimizer.py`):
   - Exact 40-card deck validation (23 spells + 17 lands)
   - Knapsack curve balancing (0-2 1-drops, 5-7 2-drops, 4-6 3-drops, 3-5 4-drops, 2-3 5+ drops)
   - Creature ratio floor (>= 13 creatures)
   - Largest Remainder (Hamilton quota) basic mana split
   - Popperian edge cases: monocolor drafts (no phantom colors/lands), 5-color soup, extreme curves (all 1-drops, all 7-drops),
     zero creatures, small pools (< 23 cards), empty pool, non-basic land deduction, MTGA arena formatting
3. MTG Arena Draft Log Watcher and Parser (`scripts/draft_engine/log_parser.py`):
   - Draft.DraftStatus (bot draft) and Event.GetCombinedRequest (human/premier draft) payloads
   - 0-indexed vs 1-indexed pack and pick numbers
   - SQLite grpId resolution against data/cards.db
   - Popperian edge cases: missing/invalid grpIds, missing cards.db, corrupted log lines, log truncation/rotation
   - MockDraftGenerator simulation
4. End-to-End Pipeline:
   - Full log-to-deck simulation stream
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

# Ensure repository root is on sys.path
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pytest

from scripts.draft_engine import (
    ArenaLogParser,
    Card,
    CardResolver,
    DeckOptimizer,
    DraftLogWatcher,
    DraftScoringEngine,
    DraftState,
    MockDraftGenerator,
    ScoredCard,
    calculate_baseline_score,
    calculate_bayesian_archetype_probabilities,
    calculate_color_commitment_weight,
    calculate_curve_adjustment,
    calculate_synergy_bonus,
    optimize_deck,
    score_candidates,
    score_pack,
)
from scripts.draft_engine.deck_optimizer import (
    BASIC_LAND_NAMES,
    COLOR_PAIRS,
    COLORS,
    TARGET_CURVE,
    is_card_castable,
    is_splash_candidate,
    parse_mana_pips,
)
from scripts.draft_engine.log_parser import (
    DRAFT_NOTIFY_EVENT,
    DRAFT_STATUS_EVENT,
    GET_COMBINED_REQUEST_EVENT,
    MAKE_PICK_EVENT,
    _to_int_list,
)
from scripts.draft_engine.scoring_engine import is_card_splashable
from scripts.draft_watcher import LiveDraftAssistant


# ==============================================================================
# 1. SCORING ENGINE UNIT TESTS
# ==============================================================================

class TestScoringEngineUnit:
    """Unit tests verifying core mathematical scoring behaviors."""

    def test_baseline_score_with_gih_wr_and_iwd(self) -> None:
        """Verify baseline score calculation using Game-In-Hand Win Rate (GIH WR) and IWD."""
        bomb_card = {
            "name": "Krenko, Mob Boss",
            "gih_wr": 0.65,
            "iwd": 0.08,
            "rarity": "rare",
            "cmc": 4,
        }
        score, insights = calculate_baseline_score(bomb_card)
        assert 40.0 <= score <= 52.0
        assert any("bomb" in ins.lower() for ins in insights)
        assert any("top-deck" in ins.lower() for ins in insights)

        staple_card = {
            "name": "Lightning Bolt",
            "gih_wr": 0.56,
            "iwd": 0.01,
            "rarity": "common",
            "cmc": 1,
        }
        staple_score, staple_insights = calculate_baseline_score(staple_card)
        assert 28.0 <= staple_score <= 38.0
        assert any("staple" in ins.lower() for ins in staple_insights)

    def test_baseline_score_heuristic_fallback_rarity_and_cmc(self) -> None:
        """Verify algorithmic fallback to rarity and CMC when win rate metrics are absent."""
        mythic_2drop = {
            "name": "Mythic Powerhouse",
            "rarity": "mythic",
            "cmc": 2.0,
        }
        mythic_score, _ = calculate_baseline_score(mythic_2drop)

        common_6drop = {
            "name": "Common Behemoth",
            "rarity": "common",
            "cmc": 6.0,
        }
        common_score, _ = calculate_baseline_score(common_6drop)

        assert mythic_score > common_score
        assert mythic_score >= 38.0
        assert common_score <= 25.0

    def test_color_commitment_bayesian_updates(self) -> None:
        """Verify posterior probability distribution shifts over 10 two-color archetypes."""
        # 1. Empty draft pool -> uniform prior 0.10
        priors = calculate_bayesian_archetype_probabilities([])
        assert len(priors) == 10
        for pair in COLOR_PAIRS:
            key = f"{pair[0]}{pair[1]}"
            assert pytest.approx(priors[key], 0.01) == 0.10

        # 2. Add Dimir (UB) signpost cards
        dimir_pool = [
            {"name": "Baleful Strix", "colors": ["U", "B"], "mana_cost": "{U}{B}"},
            {"name": "Psychic Frog", "colors": ["U", "B"], "mana_cost": "{U}{B}"},
            {"name": "Counterspell", "colors": ["U"], "mana_cost": "{U}{U}"},
            {"name": "Doom Blade", "colors": ["B"], "mana_cost": "{1}{B}"},
        ]
        posterior = calculate_bayesian_archetype_probabilities(dimir_pool)
        assert posterior["UB"] > 0.70
        assert posterior["RG"] < 0.01

    def test_color_commitment_progression_p1p1_vs_p3p14(self) -> None:
        """Verify open flexibility in early Pack 1 vs strict penalty in late Pack 3."""
        dimir_pool = [
            {"name": f"Dimir Spell {i}", "colors": ["U", "B"], "mana_cost": "{U}{B}"}
            for i in range(20)
        ]
        arch_probs = calculate_bayesian_archetype_probabilities(dimir_pool)

        gruul_card = {
            "name": "Gruul Smash",
            "colors": ["R", "G"],
            "mana_cost": "{2}{R}{G}",
            "cmc": 4,
        }

        # Pack 1 Pick 1: Drafter remains largely open
        w_p1p1, ins_p1p1 = calculate_color_commitment_weight(
            gruul_card, arch_probs, pack_num=1, pick_num=1, baseline_score=35.0
        )
        # Pack 3 Pick 10: Drafter heavily penalized for off-color
        w_p3p10, ins_p3p10 = calculate_color_commitment_weight(
            gruul_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )

        assert w_p1p1 > 0.85
        assert w_p3p10 < 0.35
        assert any("off-color" in ins.lower() for ins in ins_p3p10)

    def test_curve_adjustment_rewards_2drops_and_penalizes_high_drops(self) -> None:
        """Verify curve balancing rewards critical 2-drops and penalizes 5+ CMC flood."""
        # Drafter has 12 spells: zero 2-drops, four 5-drops
        heavy_pool = [
            {"name": f"High Drop {i}", "cmc": 5.0, "type_line": "Creature"} for i in range(4)
        ] + [
            {"name": f"Three Drop {i}", "cmc": 3.0, "type_line": "Creature"} for i in range(8)
        ]

        two_drop = {"name": "Grizzly Bears", "cmc": 2.0, "type_line": "Creature"}
        high_drop = {"name": "Colossal Dreadmaw", "cmc": 6.0, "type_line": "Creature"}

        adj_2d, ins_2d = calculate_curve_adjustment(two_drop, heavy_pool, pack_num=2, pick_num=7)
        adj_high, ins_high = calculate_curve_adjustment(high_drop, heavy_pool, pack_num=2, pick_num=7)

        assert adj_2d > 0.0
        assert any("2-drop" in ins.lower() for ins in ins_2d)

        assert adj_high < 0.0
        assert any("saturation" in ins.lower() or "5+" in ins for ins in ins_high)

    def test_synergy_bonus_mechanical_interactions(self) -> None:
        """Verify synergy detection triggers bonus points and micro-insights."""
        picked = [
            {
                "name": "Blood Artist",
                "type_line": "Creature — Vampire",
                "oracle_text": "Whenever a creature dies, target player loses 1 life and you gain 1 life.",
            }
        ]
        sac_outlet = {
            "name": "Viscera Seer",
            "type_line": "Creature — Vampire Wizard",
            "oracle_text": "Sacrifice a creature: Scry 1.",
        }

        bonus, notes, is_loop = calculate_synergy_bonus(sac_outlet, picked)
        assert bonus > 0.0
        assert len(notes) > 0

    def test_composite_rating_calibration_and_tier_badges(self) -> None:
        """Verify Draftsmith tier badge thresholds (S, A, B, C, D, F) across 1-55 scale."""
        engine = DraftScoringEngine()
        candidates = [
            {"name": "Bomb", "gih_wr": 0.68, "cmc": 3, "colors": ["U"], "mana_cost": "{2}{U}"},
            {"name": "Staple", "gih_wr": 0.58, "cmc": 2, "colors": ["U"], "mana_cost": "{1}{U}"},
            {"name": "Filler", "gih_wr": 0.51, "cmc": 3, "colors": ["U"], "mana_cost": "{2}{U}"},
            {"name": "Dud", "gih_wr": 0.42, "cmc": 5, "colors": ["U"], "mana_cost": "{4}{U}"},
        ]
        picked = [{"name": "Island", "colors": ["U"], "mana_cost": "{U}"}]
        scored = engine.score_candidates(candidates, picked, pack_num=1, pick_num=1)

        assert len(scored) == 4
        assert scored[0]["composite_rating"] >= scored[1]["composite_rating"]
        assert scored[1]["composite_rating"] >= scored[2]["composite_rating"]
        assert scored[2]["composite_rating"] >= scored[3]["composite_rating"]

        for item in scored:
            rating = item["composite_rating"]
            tier = item["tier_badge"]
            assert 1.0 <= rating <= 55.0
            if rating >= 46.0:
                assert tier == "S"
            elif rating >= 38.0:
                assert tier == "A"
            elif rating >= 30.0:
                assert tier == "B"
            elif rating >= 22.0:
                assert tier == "C"
            elif rating >= 14.0:
                assert tier == "D"
            else:
                assert tier == "F"

    def test_scoring_ranking_and_tie_breaking(self) -> None:
        """Verify sorting by composite_rating descending, with baseline_score as tie-breaker."""
        engine = DraftScoringEngine()
        card_a = {"name": "Card A", "cmc": 3, "rarity": "rare", "colors": ["W"]}
        card_b = {"name": "Card B", "cmc": 3, "rarity": "uncommon", "colors": ["W"]}

        scored = engine.score_candidates([card_b, card_a], [], pack_num=1, pick_num=1)
        assert scored[0]["name"] == "Card A"


# ==============================================================================
# 2. SCORING ENGINE POPPERIAN FALSIFICATION TESTS
# ==============================================================================

class TestScoringEnginePopperianEdgeCases:
    """Popperian adversarial falsification probes pushing mathematical boundaries."""

    def test_reductio_ad_absurdum_empty_packs_and_empty_pools(self) -> None:
        """Test null/empty collections do not crash and return empty output."""
        assert score_candidates([], []) == []
        assert score_pack([], []) == []

    def test_reductio_ad_absurdum_extreme_and_corrupt_win_rates(self) -> None:
        """Push GIH WR to programmatic bounds: strings with %, decimals, negatives, NaN, inf, >100%."""
        extreme_cases = [
            ("59.4%", 30.0, 45.0),
            (0.594, 30.0, 45.0),
            (59.4, 30.0, 45.0),
            (-100.0, 5.0, 15.0),   # Clamped to minimum
            (999.0, 45.0, 52.0),    # Clamped to maximum
            (float("nan"), 5.0, 52.0),  # Falls back cleanly
            (float("inf"), 5.0, 52.0),  # Falls back cleanly
            (None, 5.0, 52.0),
            ("corrupt_string", 5.0, 52.0),
        ]
        for val, min_expected, max_expected in extreme_cases:
            card = {"name": "Test Card", "gih_wr": val, "cmc": 2, "rarity": "common"}
            score, _ = calculate_baseline_score(card)
            assert not math.isnan(score), f"Score for {val} was NaN"
            assert not math.isinf(score), f"Score for {val} was Inf"
            assert min_expected <= score <= max_expected, f"Failed for val: {val}, got {score}"

    def test_black_swan_colorless_artifacts_and_lands(self) -> None:
        """Colorless cards must maintain full commitment flexibility (1.0 weight) in all packs."""
        dimir_pool = [{"name": "Baleful Strix", "colors": ["U", "B"]}] * 20
        arch_probs = calculate_bayesian_archetype_probabilities(dimir_pool)

        colorless_artifact = {
            "name": "Solemn Simulacrum",
            "colors": [],
            "mana_cost": "{4}",
            "cmc": 4,
        }
        w, ins = calculate_color_commitment_weight(
            colorless_artifact, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )
        assert w == 1.0
        assert any("colorless" in s.lower() for s in ins)

    def test_quantitative_breaking_point_massive_pool(self) -> None:
        """Ensure Bayesian probability update does not overflow or underflow with 300+ cards."""
        huge_pool = [
            {"name": f"Card {i}", "colors": ["R", "W"] if i % 2 == 0 else ["R"]}
            for i in range(300)
        ]
        probs = calculate_bayesian_archetype_probabilities(huge_pool)
        assert len(probs) == 10
        total_prob = sum(probs.values())
        assert pytest.approx(total_prob, 1e-4) == 1.0
        assert not any(math.isnan(p) or math.isinf(p) for p in probs.values())


# ==============================================================================
# 3. DECK OPTIMIZER UNIT TESTS
# ==============================================================================

class TestDeckOptimizerUnit:
    """Unit tests verifying 40-card knapsack deckbuilder and mana split."""

    @pytest.fixture
    def standard_boros_pool(self) -> List[Dict[str, Any]]:
        """A realistic 45-card pool biased toward Boros (RW)."""
        pool: List[Dict[str, Any]] = []
        # 22 Red cards
        for i in range(22):
            cmc = (i % 5) + 1
            cost = "{R}" if cmc == 1 else f"{{{cmc-1}}}{{R}}"
            pool.append({
                "id": f"r_{i}",
                "name": f"Red Veteran {i}",
                "cmc": float(cmc),
                "mana_cost": cost,
                "colors": ["R"],
                "type_line": "Creature" if i < 16 else "Instant",
                "power": "2", "toughness": "2",
                "gih_wr": 0.56,
            })
        # 18 White cards
        for i in range(18):
            cmc = (i % 4) + 2
            cost = f"{{{cmc-1}}}{{W}}"
            pool.append({
                "id": f"w_{i}",
                "name": f"White Knight {i}",
                "cmc": float(cmc),
                "mana_cost": cost,
                "colors": ["W"],
                "type_line": "Creature" if i < 14 else "Enchantment",
                "power": "2", "toughness": "3",
                "gih_wr": 0.57,
            })
        # 5 Off-color Green cards
        for i in range(5):
            pool.append({
                "id": f"g_{i}",
                "name": f"Green Beast {i}",
                "cmc": 4.0,
                "mana_cost": "{3}{G}",
                "colors": ["G"],
                "type_line": "Creature",
                "power": "4", "toughness": "4",
                "gih_wr": 0.51,
            })
        return pool

    def test_exact_40_card_deck_validation(self, standard_boros_pool: List[Dict[str, Any]]) -> None:
        """Deck optimizer must output exactly 23 non-land spells and 17 basic lands (40 total)."""
        result = optimize_deck(standard_boros_pool, target_spells=23, target_lands=17)
        stats = result["stats"]

        assert stats["total_cards"] == 40
        assert stats["spells_count"] == 23
        assert stats["lands_count"] == 17
        assert sum(stats["mana_split"].values()) == 17
        assert len(result["maindeck"]) == 40
        assert len(result["maindeck_spells"]) == 23

    def test_target_curve_and_creature_floor(self, standard_boros_pool: List[Dict[str, Any]]) -> None:
        """Deck optimizer must honor creature floor (>=13) and limit high drops."""
        result = optimize_deck(standard_boros_pool)
        stats = result["stats"]
        curve = stats["curve"]

        assert stats["creatures_count"] >= 13
        assert stats["creature_ratio"] >= 0.55
        # Limited 5+ CMC constraint: target 2-3
        assert curve["5+"] <= 5
        # 2-drops prioritized
        assert curve["2"] >= 4

    def test_mana_split_hamilton_quota_proportions(self) -> None:
        """Hamilton quota mana split must accurately reflect colored pip demands."""
        optimizer = DeckOptimizer()
        # Spells with heavy Blue demand (20 Blue pips, 5 Black pips)
        spells: List[Card] = []
        for i in range(15):
            spells.append(Card(id=f"u_{i}", name="Blue Spell", mana_cost="{1}{U}{U}", cmc=3))
        for i in range(8):
            spells.append(Card(id=f"b_{i}", name="Black Spell", mana_cost="{1}{B}", cmc=2))

        split = optimizer.solve_mana_split(
            maindeck_spells=spells,
            primary_colors=["U", "B"],
            total_lands=17,
        )
        assert sum(split.values()) == 17
        assert split["Island"] > split["Swamp"]
        assert split["Swamp"] >= 5  # Enforces 2-color minimum floor

    def test_drafted_nonbasic_land_deduction(self, standard_boros_pool: List[Dict[str, Any]]) -> None:
        """Drafted non-basic lands must count toward 17 total lands, reducing basics accordingly."""
        pool_with_dual = list(standard_boros_pool)
        pool_with_dual.append({
            "id": "dual_1",
            "name": "Sacred Foundry",
            "type_line": "Land — Plains Mountain",
            "oracle_text": "{T}: Add {R} or {W}.",
            "colors": [],
            "cmc": 0,
        })
        pool_with_dual.append({
            "id": "dual_2",
            "name": "Inspiring Vantage",
            "type_line": "Land",
            "oracle_text": "{T}: Add {R} or {W}.",
            "colors": [],
            "cmc": 0,
        })

        result = optimize_deck(pool_with_dual, target_spells=23, target_lands=17)
        stats = result["stats"]

        assert stats["total_cards"] == 40
        assert stats["spells_count"] == 23
        assert stats["lands_count"] == 17
        # 2 nonbasics + 15 basics = 17 lands
        assert sum(stats["mana_split"].values()) == 15

    def test_mtga_arena_decklist_formatting(self, standard_boros_pool: List[Dict[str, Any]]) -> None:
        """Arena decklist must follow standard 'Deck' and 'Sideboard' format for direct MTGA import."""
        result = optimize_deck(standard_boros_pool)
        text = result["arena_decklist_text"]

        assert text.startswith("Deck\n")
        assert "Sideboard\n" in text
        deck_section = text.split("Sideboard\n")[0]
        sideboard_section = text.split("Sideboard\n")[1]

        # All lines in Deck section (excluding header) must match "<count> <name>"
        for line in deck_section.strip().split("\n")[1:]:
            parts = line.split(" ", 1)
            assert parts[0].isdigit()
            assert len(parts[1]) > 0


# ==============================================================================
# 4. DECK OPTIMIZER POPPERIAN FALSIFICATION TESTS
# ==============================================================================

class TestDeckOptimizerPopperianEdgeCases:
    """Popperian falsification tests for extreme edge conditions."""

    def test_monocolor_draft_invariants_no_phantom_lands(self) -> None:
        """FALSIFICATION VECTOR: Pure monocolor pool must NOT produce secondary colors or ghost lands.

        Proves that a 100% Blue pool chooses 'Mono-Blue' and exactly 17 Islands.
        """
        pool_mono_blue: List[Dict[str, Any]] = []
        for i in range(45):
            pool_mono_blue.append({
                "id": f"u_{i}",
                "name": f"Merfolk Scout {i}",
                "cmc": 2.0,
                "mana_cost": "{1}{U}",
                "colors": ["U"],
                "type_line": "Creature",
                "power": "2", "toughness": "2",
                "gih_wr": 0.55,
            })

        result = optimize_deck(pool_mono_blue)
        assert result["deck_name"] == "Mono-Blue"
        assert result["colors"] == ["U"]
        assert result["stats"]["mana_split"] == {"Island": 17}
        assert result["stats"]["total_cards"] == 40
        assert result["stats"]["color_pips"]["U"] == 23
        for c in ("W", "B", "R", "G"):
            assert result["stats"]["color_pips"][c] == 0
            assert result["stats"]["mana_split"].get(BASIC_LAND_NAMES[c], 0) == 0

    def test_five_color_soup_optimization(self) -> None:
        """FALSIFICATION VECTOR: 5-color soup pool (9 cards of each color) must find strongest pair + splash."""
        pool_soup: List[Dict[str, Any]] = []
        colors = ["W", "U", "B", "R", "G"]
        for idx, c in enumerate(colors):
            for i in range(9):
                pool_soup.append({
                    "id": f"{c}_{i}",
                    "name": f"{c} Spell {i}",
                    "cmc": float((i % 4) + 1),
                    "mana_cost": f"{{{c}}}" if i % 2 == 0 else f"{{2}}{{{c}}}",
                    "colors": [c],
                    "type_line": "Creature" if i < 6 else "Instant",
                    "power": "2", "toughness": "2",
                    "gih_wr": 0.52 + (0.01 * idx),
                })

        result = optimize_deck(pool_soup)
        assert result["stats"]["total_cards"] == 40
        assert result["stats"]["spells_count"] + result["stats"]["lands_count"] == 40
        assert 20 <= result["stats"]["spells_count"] <= 23
        assert 17 <= result["stats"]["lands_count"] <= 20
        assert sum(result["stats"]["mana_split"].values()) == result["stats"]["lands_count"]
        # Must choose a valid 2-color pair
        assert len(result["colors"]) == 2

    def test_extreme_curve_all_1_drops(self) -> None:
        """FALSIFICATION VECTOR: Pool containing only 1-drops must still build valid 40-card deck."""
        pool_1d = [
            {
                "id": f"one_{i}",
                "name": f"Goblin Guide {i}",
                "cmc": 1.0,
                "mana_cost": "{R}",
                "colors": ["R"],
                "type_line": "Creature",
                "power": "2", "toughness": "2",
                "gih_wr": 0.54,
            }
            for i in range(45)
        ]
        result = optimize_deck(pool_1d)
        assert result["stats"]["total_cards"] == 40
        assert result["stats"]["curve"]["1"] == 23
        assert result["stats"]["curve"]["2"] == 0

    def test_extreme_curve_all_7_drops(self) -> None:
        """FALSIFICATION VECTOR: Pool containing only 7-drops must not crash and build valid deck."""
        pool_7d = [
            {
                "id": f"seven_{i}",
                "name": f"Gargantuan Demon {i}",
                "cmc": 7.0,
                "mana_cost": "{5}{B}{B}",
                "colors": ["B"],
                "type_line": "Creature",
                "power": "7", "toughness": "7",
                "gih_wr": 0.50,
            }
            for i in range(45)
        ]
        result = optimize_deck(pool_7d)
        assert result["stats"]["total_cards"] == 40
        assert result["stats"]["curve"]["5+"] == 23

    def test_zero_creatures_all_instants_pool(self) -> None:
        """FALSIFICATION VECTOR: Pool with zero creatures builds valid spell deck without div-by-zero."""
        pool_spells = [
            {
                "id": f"inst_{i}",
                "name": f"Counter Magic {i}",
                "cmc": 2.0,
                "mana_cost": "{1}{U}",
                "colors": ["U"],
                "type_line": "Instant",
                "oracle_text": "Counter target spell.",
                "gih_wr": 0.52,
            }
            for i in range(45)
        ]
        result = optimize_deck(pool_spells)
        assert result["stats"]["total_cards"] == 40
        assert result["stats"]["creatures_count"] == 0
        assert result["stats"]["creature_ratio"] == 0.0

    def test_reductio_ad_absurdum_empty_and_sub_minimum_pools(self) -> None:
        """FALSIFICATION VECTOR: Empty pools and pools with <23 cards must degrade gracefully."""
        # 1. Empty pool
        res_empty = optimize_deck([])
        assert res_empty["stats"]["total_cards"] == 0
        assert res_empty["maindeck"] == []

        # 2. Pool with only 10 cards (less than 23)
        small_pool = [
            {
                "id": f"card_{i}",
                "name": f"Card {i}",
                "cmc": 2.0,
                "mana_cost": "{1}{G}",
                "colors": ["G"],
                "type_line": "Creature",
                "gih_wr": 0.52,
            }
            for i in range(10)
        ]
        res_small = optimize_deck(small_pool)
        assert res_small["stats"]["spells_count"] == 10
        assert res_small["stats"]["lands_count"] == 17
        assert res_small["stats"]["total_cards"] == 27


# ==============================================================================
# 5. LOG PARSER UNIT TESTS
# ==============================================================================

class TestLogParserUnit:
    """Unit tests verifying MTGA Player.log parsing and card resolution."""

    @pytest.fixture
    def test_resolver(self) -> CardResolver:
        """CardResolver pointing to SQLite data/cards.db."""
        return CardResolver()

    def test_sqlite_card_resolver_known_cards(self, test_resolver: CardResolver) -> None:
        """Verify grpId resolution against real SQLite database (data/cards.db)."""
        # Let's inspect a real card from the DB
        conn = test_resolver._get_connection()
        assert conn is not None, "data/cards.db connection could not be established"
        test_resolver._inspect_schema(conn)
        id_col = test_resolver._id_col or "id"
        cur = conn.cursor()
        cur.execute(f"SELECT {id_col}, name FROM cards LIMIT 5")
        rows = cur.fetchall()
        conn.close()

        for gid, name in rows:
            resolved = test_resolver.resolve_name(gid)
            assert resolved == name
            card_dict = test_resolver.resolve_card(gid)
            assert card_dict["name"] == name
            assert card_dict["grpId"] == gid

    def test_bot_draft_status_parsing(self, test_resolver: CardResolver) -> None:
        """Verify parsing of Draft.DraftStatus (Bot/Quick Draft)."""
        gen = MockDraftGenerator(resolver=test_resolver)
        parser = ArenaLogParser(resolver=test_resolver)

        sample_pack = gen.card_pool[:14]
        sample_pool = gen.card_pool[14:20]

        payload = gen.create_draft_status_payload(
            pack_number=1,
            pick_number=5,
            draft_pack=sample_pack,
            picked_cards=sample_pool,
            event_name="QuickDraft_TDM",
        )

        state = parser.parse_payload(payload)
        assert state is not None
        assert state.event_type == DRAFT_STATUS_EVENT
        assert state.pack_number == 1
        assert state.pick_number == 5
        assert state.pack_card_ids == sample_pack
        assert state.drafted_pool == sample_pool
        assert len(state.resolved_pack_names) == 14
        assert len(state.resolved_pool_names) == 6

    def test_premier_draft_get_combined_request_parsing(self, test_resolver: CardResolver) -> None:
        """Verify parsing of Event.GetCombinedRequest (Premier/Human Draft)."""
        gen = MockDraftGenerator(resolver=test_resolver)
        parser = ArenaLogParser(resolver=test_resolver)

        sample_pack = gen.card_pool[:12]
        sample_pool = gen.card_pool[12:26]

        payload = gen.create_combined_request_payload(
            pack_number=2,
            pick_number=3,
            draft_pack=sample_pack,
            picked_cards=sample_pool,
            event_name="PremierDraft_TDM",
        )

        state = parser.parse_payload(payload)
        assert state is not None
        assert state.event_type == GET_COMBINED_REQUEST_EVENT
        assert state.pack_number == 2
        assert state.pick_number == 3
        assert state.pack_card_ids == sample_pack
        assert state.drafted_pool == sample_pool

    def test_pack_and_pick_number_normalization(self, test_resolver: CardResolver) -> None:
        """Verify 0-indexed vs 1-indexed pack and pick numbers."""
        gen = MockDraftGenerator(resolver=test_resolver)
        parser = ArenaLogParser(resolver=test_resolver)

        # MTGA sometimes reports 0 for pack 1, pick 1
        payload = gen.create_draft_status_payload(
            pack_number=0,
            pick_number=0,
            draft_pack=[gen.card_pool[0]],
            picked_cards=[],
        )
        state = parser.parse_payload(payload)
        assert state is not None
        assert state.pack_number == 0
        assert state.pick_number == 0
        assert state.pack_num_1_indexed == 1
        assert state.pick_num_1_indexed == 1

    def test_mock_draft_generator_full_simulation(self, test_resolver: CardResolver) -> None:
        """Verify MockDraftGenerator simulates 42 sequential picks (3 packs * 14 picks) plus completed state."""
        gen = MockDraftGenerator(resolver=test_resolver)
        events = gen.simulate_draft(packs=3, picks_per_pack=14, strategy="first")

        # 42 picks + 1 completed event = 43 events
        assert len(events) == 43
        parser = ArenaLogParser(resolver=test_resolver)

        first_state = parser.parse_payload(events[0])
        assert first_state is not None
        assert first_state.pack_num_1_indexed == 1
        assert first_state.pick_num_1_indexed == 1
        assert len(first_state.pack_card_ids) == 14
        assert len(first_state.drafted_pool) == 0
        assert not first_state.is_completed

        last_pick_state = parser.parse_payload(events[41])
        assert last_pick_state is not None
        assert last_pick_state.pack_num_1_indexed == 3
        assert last_pick_state.pick_num_1_indexed == 14
        assert len(last_pick_state.drafted_pool) == 41

        completed_state = parser.parse_payload(events[42])
        assert completed_state is not None
        assert completed_state.is_completed
        assert len(completed_state.drafted_pool) == 42
        assert len(completed_state.pack_card_ids) == 0


# ==============================================================================
# 6. LOG PARSER POPPERIAN FALSIFICATION TESTS
# ==============================================================================

class TestLogParserPopperianEdgeCases:
    """Popperian edge cases for missing IDs, corrupt logs, and stream truncation."""

    def test_missing_and_invalid_grpids(self) -> None:
        """Missing or malformed grpIds must gracefully resolve to fallback labels."""
        resolver = CardResolver()
        invalid_ids = [999999999, -42, "not_an_id", None]

        for gid in invalid_ids:
            name = resolver.resolve_name(gid)  # type: ignore[arg-type]
            assert "Unknown Card" in name
            card = resolver.resolve_card(gid)  # type: ignore[arg-type]
            assert "Unknown Card" in card["name"]

    def test_missing_database_graceful_fallback(self, tmp_path: Path) -> None:
        """CardResolver pointing to a non-existent database file must not crash."""
        ghost_db = tmp_path / "ghost.db"
        resolver = CardResolver(db_path=ghost_db)
        # Should cleanly use fallback strings without unhandled exceptions
        name = resolver.resolve_name(12345)
        assert name == "Unknown Card (12345)"

    def test_corrupt_and_truncated_log_lines(self) -> None:
        """ArenaLogParser must safely ignore malformed JSON or corrupted prefix lines."""
        parser = ArenaLogParser()
        malformed_inputs = [
            "[UnityCrossThreadLogger]11/12/2026: <== Draft.DraftStatus {corrupted: json",
            "[UnityCrossThreadLogger] unrelated chat line: hello world",
            "{'invalid_quotes': True}",
            "",
            "   ",
            "{'DraftPack': [1, 2], 'missing_brace'",
        ]
        for line in malformed_inputs:
            res = parser.parse_line(line)
            assert res is None

    def test_draft_log_watcher_file_truncation_recovery(self, tmp_path: Path) -> None:
        """FALSIFICATION VECTOR: DraftLogWatcher must recover when MTGA truncates or rotates Player.log."""
        log_file = tmp_path / "Player.log"
        gen = MockDraftGenerator()

        # Step 1: Write initial 14-card pack (large line)
        p1 = gen.create_draft_status_payload(pack_number=1, pick_number=1, draft_pack=list(range(100, 114)), picked_cards=[])
        line1 = gen.format_log_line(p1)
        log_file.write_text(line1 + "\n", encoding="utf-8")

        watcher = DraftLogWatcher(log_file)
        new_states_1 = watcher.check_for_updates()
        assert len(new_states_1) == 1
        assert len(new_states_1[0].pack_card_ids) == 14

        # Step 2: Simulate file truncation (smaller file overwrites in place)
        p2 = gen.create_draft_status_payload(pack_number=1, pick_number=2, draft_pack=[201], picked_cards=[])
        line2 = gen.format_log_line(p2)
        assert len(line2) < len(line1)
        log_file.write_text(line2 + "\n", encoding="utf-8")

        # Watcher must detect file shrank, reset offset, and read the new line
        new_states_2 = watcher.check_for_updates()
        assert len(new_states_2) == 1
        assert new_states_2[0].pack_card_ids == [201]

        # Step 2b: Simulate in-place overwrite with equal-length line (same inode AND same file size, different content)
        p2b = gen.create_draft_status_payload(pack_number=1, pick_number=2, draft_pack=[202], picked_cards=[])
        line2b = gen.format_log_line(p2b)
        assert len(line2b) == len(line2)
        log_file.write_text(line2b + "\n", encoding="utf-8")

        new_states_2b = watcher.check_for_updates()
        assert len(new_states_2b) == 1
        assert new_states_2b[0].pack_card_ids == [202]

        # Step 3: Simulate log rotation (log file unlinked and recreated with new inode)
        log_file.unlink()
        p3 = gen.create_draft_status_payload(pack_number=1, pick_number=3, draft_pack=[301], picked_cards=[])
        line3 = gen.format_log_line(p3)
        log_file.write_text(line3 + "\n", encoding="utf-8")

        new_states_3 = watcher.check_for_updates()
        assert len(new_states_3) == 1
        assert new_states_3[0].pack_card_ids == [301]


# ==============================================================================
# 7. END-TO-END DRAFTWEAVER PIPELINE INTEGRATION TEST
# ==============================================================================

class TestDraftweaverEndToEndPipeline:
    """Verifies complete end-to-end integration: Log Stream -> Scoring -> Knapsack 40-Card Deck."""

    def test_complete_draft_and_deckbuild_pipeline(self) -> None:
        """Simulate an entire draft session from raw MTGA logs to final optimized 40-card deck."""
        resolver = CardResolver()
        parser = ArenaLogParser(resolver=resolver)
        gen = MockDraftGenerator(resolver=resolver)

        # 1. Simulate 42 draft picks (+ 1 completion event)
        simulated_events = gen.simulate_draft(packs=3, picks_per_pack=14, strategy="first")
        assert len(simulated_events) == 43

        # 2. Process log events through parser and score candidates for each pick
        picked_pool_cards: List[Dict[str, Any]] = []
        engine = DraftScoringEngine()

        for idx, event in enumerate(simulated_events):
            # Format as MTGA raw log line
            log_line = gen.format_log_line(event)
            state = parser.parse_line(log_line)
            assert state is not None

            if state.is_completed:
                picked_pool_cards = resolver.resolve_pool_cards(state.drafted_pool)
                break

            # Resolve candidates & pool
            candidates = resolver.resolve_pack_cards(state.pack_card_ids)
            picked = resolver.resolve_pool_cards(state.drafted_pool)

            # Score candidates
            scored = engine.score_candidates(
                candidates,
                picked,
                pack_num=state.pack_num_1_indexed,
                pick_num=state.pick_num_1_indexed,
            )
            assert len(scored) == len(candidates)
            assert scored[0]["composite_rating"] >= scored[-1]["composite_rating"]

        assert len(picked_pool_cards) == 42

        # 3. Optimize the 42-card pool into final 40-card deck
        deck_result = optimize_deck(picked_pool_cards, target_spells=23, target_lands=17)

        # 4. Rigorous assertions on final deck
        stats = deck_result["stats"]
        assert stats["total_cards"] == 40
        assert stats["spells_count"] == 23
        assert stats["lands_count"] == 17
        assert sum(stats["mana_split"].values()) + stats.get("nonbasic_lands_count", 0) == 17
        assert len(deck_result["maindeck"]) == 40
        assert len(deck_result["maindeck_spells"]) == 23
        assert len(deck_result["sideboard"]) == len(picked_pool_cards) - (stats["spells_count"] + stats.get("nonbasic_lands_count", 0))

        # MTGA export text verification
        arena_text = deck_result["arena_decklist_text"]
        assert "Deck\n" in arena_text
        assert "Sideboard\n" in arena_text
        # Verify basic lands are listed in Deck section
        assert any(b in arena_text for b in BASIC_LAND_NAMES.values())


# ==============================================================================
# 8. P0 REGRESSION & POPPERIAN TESTS (PREMIER DRAFT, RAW DB, INSIGHTS, SPLASH)
# ==============================================================================

class TestToIntList:
    """Unit and edge-case tests for `_to_int_list` sanitization."""

    def test_comma_separated_strings_and_whitespace(self) -> None:
        assert _to_int_list("106790,106613,106628") == [106790, 106613, 106628]
        assert _to_int_list(" 101 , , 202, bad, 303 ") == [101, 202, 303]
        assert _to_int_list("1, 2.5, -3, 4") == [1, -3, 4]

    def test_empty_none_booleans_and_dicts(self) -> None:
        assert _to_int_list("") == []
        assert _to_int_list("   ") == []
        assert _to_int_list(None) == []
        assert _to_int_list(123) == []
        assert _to_int_list([True, False, 101]) == [101]
        assert _to_int_list([{"cardId": 0}, {"grpId": 42}, {"cardId": True}]) == [0, 42]
        assert _to_int_list([{"cardId": None, "grpId": 99}, {"id": "77"}, {"cardId": "bad"}]) == [99, 77]


class TestPremierDraftReplay:
    """Hermetic anonymized Premier Draft replay, filtering, deduplication, and reset tests."""

    @staticmethod
    def _make_hermetic_parser(tmp_path: Path) -> ArenaLogParser:
        resolver = CardResolver(
            db_path=tmp_path / "nonexistent_cards.db",
            arena_db_path=tmp_path / "nonexistent_raw.mtga",
        )
        return ArenaLogParser(resolver=resolver)

    @staticmethod
    def _build_courses_v2_noise_line(draft_pool_42: List[int]) -> str:
        payload = {
            "Courses": [
                {
                    "CourseId": "constructed-bo3-001",
                    "InternalEventName": "Constructed_BestOf3",
                    "CurrentModule": "CreateMatch",
                    "CourseDeck": {
                        "MainDeck": [{"cardId": 1001, "quantity": 4}],
                        "Sideboard": [],
                    },
                },
                {
                    "CourseId": "jump-in-001",
                    "InternalEventName": "Jump_In_2024",
                    "CurrentModule": "CreateMatch",
                    "CardPool": list(range(2001, 2041)),
                },
                {
                    "CourseId": "alchemy-ladder-001",
                    "InternalEventName": "Alchemy_Ladder",
                    "CurrentModule": "CreateMatch",
                    "CourseDeck": {
                        "MainDeck": [{"cardId": 3001, "quantity": 4}],
                        "Sideboard": [],
                    },
                },
                {
                    "CourseId": "premier-completed-001",
                    "InternalEventName": "PremierDraft_ANON",
                    "CurrentModule": "CreateMatch",
                    "CardPool": list(draft_pool_42),
                },
            ]
        }
        return json.dumps(payload, separators=(",", ":"))

    def test_full_42_pack_premier_draft_replay_and_noise_filtering(self, tmp_path: Path) -> None:
        parser = self._make_hermetic_parser(tmp_path)
        draft_id = "anon-draft-001"
        lines: List[str] = []
        expected_picks: List[int] = []
        all_pool_42 = [900001 + (p * 20) + k for p in range(3) for k in range(14)]

        lines.append(self._build_courses_v2_noise_line(all_pool_42))
        seq = 0
        for pack in range(1, 4):
            pack_start = 900001 + (pack - 1) * 20
            remaining = list(range(pack_start, pack_start + 14))
            for pick in range(1, 15):
                seq += 1
                chosen = remaining[0]
                notify_obj = {
                    "draftId": draft_id,
                    "SelfPick": pick,
                    "SelfPack": pack,
                    "PackCards": ",".join(str(cid) for cid in remaining),
                }
                lines.append(
                    f"[UnityCrossThreadLogger]Draft.Notify {json.dumps(notify_obj, separators=(',', ':'))}"
                )

                req_inner = json.dumps(
                    {
                        "DraftId": draft_id,
                        "GrpIds": [chosen],
                        "Pack": pack,
                        "Pick": pick,
                    },
                    separators=(",", ":"),
                )
                req_outer = {"id": f"req-{seq}", "request": req_inner}
                lines.append(
                    f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} {json.dumps(req_outer, separators=(',', ':'))}"
                )
                lines.append(f"<== {MAKE_PICK_EVENT}(req-{seq})")
                lines.append('{"IsPickSuccessful":true}')

                if seq in (1, 14, 28, 42):
                    lines.append(self._build_courses_v2_noise_line(all_pool_42))

                expected_picks.append(chosen)
                remaining.pop(0)

        states = parser.parse_log_text("\n".join(lines))

        assert len(states) == 42
        assert all(s.event_type == DRAFT_NOTIFY_EVENT for s in states)
        assert all(s.indices_are_1_based for s in states)
        assert [(s.pack_num_1_indexed, s.pick_num_1_indexed) for s in states] == [
            (p, k) for p in range(1, 4) for k in range(1, 15)
        ]
        assert [len(s.drafted_pool) for s in states] == list(range(42))
        assert parser.get_drafted_pool(draft_id) == expected_picks
        assert len(parser.get_drafted_pool(draft_id)) == 42
        assert all(not s.is_completed for s in states)

        # Bare CourseDeck payload and bare EventGetCoursesV2 noise must emit 0 states
        bare_deck = {"CourseDeck": {"MainDeck": [{"cardId": 1001, "quantity": 4}], "Sideboard": []}}
        assert parser.parse_payload(bare_deck) is None
        assert parser.parse_line(self._build_courses_v2_noise_line(all_pool_42)) is None

    def test_mid_draft_notify_preserves_1_based_indices(self, tmp_path: Path) -> None:
        parser = self._make_hermetic_parser(tmp_path)
        line = (
            '[UnityCrossThreadLogger]Draft.Notify '
            '{"draftId":"anon-mid-001","SelfPick":3,"SelfPack":2,"PackCards":"900050,900051,900052"}'
        )
        state = parser.parse_line(line)
        assert state is not None
        assert state.event_type == DRAFT_NOTIFY_EVENT
        assert state.indices_are_1_based is True
        assert state.pack_num_1_indexed == 2
        assert state.pick_num_1_indexed == 3
        assert state.drafted_pool == []
        assert state.pack_card_ids == [900050, 900051, 900052]

    def test_make_pick_deduplication_malformed_isolation_and_reset(self, tmp_path: Path) -> None:
        parser = self._make_hermetic_parser(tmp_path)

        def emit_pick(draft_id: str, grp_ids: Any, pack: Any, pick: Any) -> None:
            inner = json.dumps({"DraftId": draft_id, "GrpIds": grp_ids, "Pack": pack, "Pick": pick})
            outer = json.dumps({"id": "req-x", "request": inner})
            assert parser.parse_line(f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} {outer}") is None

        # Valid pick 1,1
        emit_pick("draft-A", [900001], 1, 1)
        assert parser.get_drafted_pool("draft-A") == [900001]

        # Duplicate (DraftId, Pack, Pick) must NOT grow pool
        emit_pick("draft-A", [900099], 1, 1)
        assert parser.get_drafted_pool("draft-A") == [900001]

        # Duplicate grpId at a DIFFERENT (Pack, Pick) MUST be retained
        emit_pick("draft-A", [900001], 1, 2)
        assert parser.get_drafted_pool("draft-A") == [900001, 900001]

        # Malformed picks must be ignored
        for bad_grp, bad_pack, bad_pick in [
            ([900010], 0, 3),
            ([900011], 1, 0),
            ([900012], True, 4),
            ([900013], 1, 1.5),
            ([], 1, 5),
        ]:
            emit_pick("draft-A", bad_grp, bad_pack, bad_pick)
        assert parser.get_drafted_pool("draft-A") == [900001, 900001]

        # Second draftId isolates pools cleanly
        emit_pick("draft-B", [910001], 1, 1)
        assert parser.get_drafted_pool("draft-A") == [900001, 900001]
        assert parser.get_drafted_pool("draft-B") == [910001]

        # Reset clears all pools and deduplication state
        parser.reset_draft_state()
        assert parser.get_drafted_pool("draft-A") == []
        assert parser.get_drafted_pool("draft-B") == []
        emit_pick("draft-A", [900777], 1, 1)
        assert parser.get_drafted_pool("draft-A") == [900777]


class TestCardResolverRawDbEnrichment:
    """Hermetic mock Raw_CardDatabase_*.mtga paired with real data/cards.db enrichment."""

    @staticmethod
    def _create_mock_raw_db(path: Path) -> Path:
        conn = sqlite3.connect(str(path))
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE Cards (
                GrpId INTEGER PRIMARY KEY,
                TitleId INTEGER,
                OldSchoolManaText TEXT,
                Rarity INTEGER,
                Types TEXT,
                Colors TEXT,
                ExpansionCode TEXT,
                AbilityIds TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE Localizations_enUS (
                LocId INTEGER,
                Formatted INTEGER,
                Loc TEXT
            )
            """
        )
        cur.executemany(
            "INSERT INTO Cards VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (800001, 6001, "o1oB", 3, "2", "3", "AVR", "1:7001"),
                (800002, 6002, "oB", 2, "2", "3", "M11", ""),
                (800003, 6003, "o1oGo(W/U)", 3, "2", "5", "TRK", "1:7003,2:7004"),
            ],
        )
        cur.executemany(
            "INSERT INTO Localizations_enUS VALUES (?, ?, ?)",
            [
                (6001, 0, "<nobr>Blood Artist</nobr>"),
                (6001, 1, "WRONG_TITLE_PRIORITY"),
                (7001, 0, "DUMMY RAW ABILITY THAT CARDS DB MUST OVERRIDE"),
                (6002, 0, "<nobr>Viscera Seer</nobr>"),
                (6003, 0, "<nobr>Synth Saurian Explorer</nobr>"),
                (7003, 1, "WRONG_ABILITY_PRIORITY"),
                (7003, 0, "<i>Landfall</i><nobr> —</nobr> Whenever a land enters, tap {oT} or pay {o6}."),
                (7004, 2, "<nobr>Add {oG}.</nobr>"),
            ],
        )
        conn.commit()
        conn.close()
        return path

    def test_cards_db_enrichment_and_ability_ids_fallback(self, tmp_path: Path) -> None:
        raw_db = self._create_mock_raw_db(tmp_path / "Raw_CardDatabase_mock.mtga")
        resolver = CardResolver(arena_db_path=raw_db)

        blood_artist = resolver.resolve_card(800001)
        assert blood_artist["name"] == "Blood Artist"
        assert "dies" in blood_artist["oracle_text"].lower()
        assert "DUMMY RAW ABILITY" not in blood_artist["oracle_text"]
        assert blood_artist["edhrec_rank"] is not None
        assert blood_artist["type_line"] == "Creature — Vampire"

        viscera_seer = resolver.resolve_card(800002)
        assert viscera_seer["name"] == "Viscera Seer"
        assert "sacrifice a creature" in viscera_seer["oracle_text"].lower()
        assert viscera_seer["edhrec_rank"] is not None
        assert viscera_seer["type_line"] == "Creature — Vampire Wizard"

        bonus, notes, _ = calculate_synergy_bonus(viscera_seer, [blood_artist])
        assert bonus > 0.0
        assert len(notes) > 0

        synthetic = resolver.resolve_card(800003)
        assert synthetic["name"] == "Synth Saurian Explorer"
        assert synthetic["mana_cost"] == "{1}{G}{W/U}"
        assert synthetic["edhrec_rank"] is None
        assert (
            synthetic["oracle_text"]
            == "Landfall — Whenever a land enters, tap {T} or pay {6}.\nAdd {G}."
        )
        for markup in ("<nobr>", "</nobr>", "<i>", "</i>", "{oT}", "{o6}", "{oG}"):
            assert markup not in synthetic["oracle_text"]

    def test_resolve_name_before_resolve_card_keeps_enrichment(self, tmp_path: Path) -> None:
        raw_db = self._create_mock_raw_db(tmp_path / "Raw_CardDatabase_mock.mtga")
        resolver = CardResolver(arena_db_path=raw_db)

        assert resolver.resolve_name(800001) == "Blood Artist"
        card = resolver.resolve_card(800001)
        assert card["name"] == "Blood Artist"
        assert "dies" in card["oracle_text"].lower()
        assert card["edhrec_rank"] is not None
        assert card["type_line"] == "Creature — Vampire"


class TestLiveDraftAssistantOutput:
    """Verify LiveDraftAssistant.on_pack_event prints micro_insights for every ranked card."""

    def test_on_pack_event_renders_micro_insights(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assistant = LiveDraftAssistant(log_path=tmp_path / "Player.log")
        hermetic_resolver = CardResolver(
            db_path=tmp_path / "none.db",
            arena_db_path=tmp_path / "none.mtga",
        )
        hermetic_resolver.register_card(
            910001,
            "Solar Archangel",
            mana_cost="{3}{W}{W}",
            cmc=5.0,
            type_line="Creature — Angel",
            colors=["W"],
            rarity="rare",
        )
        hermetic_resolver.register_card(
            910002,
            "Reliable Grizzly",
            mana_cost="{1}{G}",
            cmc=2.0,
            type_line="Creature — Bear",
            colors=["G"],
            rarity="common",
            gih_wr=0.57,
        )
        hermetic_resolver.register_card(
            910003,
            "Format Destroyer",
            mana_cost="{2}{B}{B}",
            cmc=4.0,
            type_line="Creature — Demon",
            colors=["B"],
            rarity="mythic",
            gih_wr=0.64,
        )
        assistant.resolver = hermetic_resolver
        assistant.parser.resolver = hermetic_resolver

        state = DraftState(
            event_type=DRAFT_NOTIFY_EVENT,
            pack_number=1,
            pick_number=1,
            pack_card_ids=[910001, 910002, 910003],
            drafted_pool=[],
            indices_are_1_based=True,
        )
        expected_scored = assistant.engine.score_candidates(
            hermetic_resolver.resolve_pack_cards(state.pack_card_ids),
            [],
            pack_num=1,
            pick_num=1,
        )

        assistant.on_pack_event(state)
        raw_out = capsys.readouterr().out
        clean_out = re.sub(r"\x1b\[[0-9;]*m", "", raw_out)
        pick_lines = [
            line for line in clean_out.splitlines() if "PICK:" in line or line.lstrip().startswith("#")
        ]
        assert len(pick_lines) == 3

        for line, card in zip(pick_lines, expected_scored):
            insights = card["micro_insights"]
            assert insights and insights[0].strip()
            assert card["name"] in line
            assert f" — {insights[0]}" in line

        assert "Heuristic rating" in clean_out
        assert "Solid limited staple" in clean_out
        assert "Format bomb" in clean_out


class TestSplashabilityAndColorCommitment:
    """Off-color pip counting in is_card_splashable and splash weighting in color commitment."""

    @pytest.mark.parametrize(
        ("mana_cost", "cmc", "baseline", "archetype_colors", "expected"),
        [
            ("{2}{W}{U}", 4.0, 35.0, {"W", "G"}, True),
            ("{2}{U}{U}", 4.0, 35.0, {"W", "G"}, False),
            ("{2}{W}{U}", 4.0, 35.0, {"B", "R"}, False),
            ("{2}{W}{W}{U}", 5.0, 35.0, {"W", "G"}, True),
            ("{2}{W}{U}{U}", 5.0, 35.0, {"W", "G"}, False),
            ("{W}{U}", 2.0, 35.0, {"W", "G"}, False),
            ("{2}{W}{U}", 4.0, 25.0, {"W", "G"}, False),
            ("{2}{W}{U}", 4.0, 35.0, None, False),
            ("{3}{U}", 4.0, 35.0, None, True),
            ("{2}{W/U}", 3.0, 35.0, {"W", "G"}, True),
            ("{1}{U/B}{U/B}", 3.0, 35.0, {"W", "G"}, False),
            ("{2/R}", 3.0, 35.0, {"W", "G"}, True),
            ("{R/P}", 3.0, 35.0, {"W", "G"}, True),
            ("{2}{W}{U}", 4.0, float("nan"), {"W", "G"}, False),
            ("{2}{W}{U}", 4.0, 35.0, set(), False),
        ],
    )
    def test_is_card_splashable_off_color_pips(
        self,
        mana_cost: str,
        cmc: float,
        baseline: float,
        archetype_colors: Any,
        expected: bool,
    ) -> None:
        card = {"name": "Splash Probe", "mana_cost": mana_cost, "cmc": cmc}
        assert is_card_splashable(card, baseline, archetype_colors=archetype_colors) is expected

    def test_color_commitment_prefers_splashable_over_double_off_color(self) -> None:
        gw_pool = [
            {"name": f"GW Signpost {i}", "colors": ["G", "W"], "mana_cost": "{G}{W}"}
            for i in range(20)
        ]
        arch_probs = calculate_bayesian_archetype_probabilities(gw_pool)
        assert max(arch_probs.items(), key=lambda kv: kv[1])[0] == "GW"

        splash_card = {
            "name": "Azorius Splash",
            "colors": ["W", "U"],
            "mana_cost": "{2}{W}{U}",
            "cmc": 4.0,
        }
        double_off_card = {
            "name": "Double Blue",
            "colors": ["U"],
            "mana_cost": "{2}{U}{U}",
            "cmc": 4.0,
        }

        w_splash, ins_splash = calculate_color_commitment_weight(
            splash_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )
        w_double, ins_double = calculate_color_commitment_weight(
            double_off_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )

        assert w_splash > w_double + 0.25
        assert any("splash" in ins.lower() for ins in ins_splash)
        assert not any("splash" in ins.lower() for ins in ins_double)


# ==============================================================================
# 9. DIRECTIVE 7 ROUND-2 REMEDIATION REGRESSION TESTS (D1–D6)
# ==============================================================================

class TestDirective7Regressions:
    """Popperian regression tests covering Round 1 Tribunal Directives 1–6."""

    @staticmethod
    def _make_hermetic_parser(tmp_path: Path) -> ArenaLogParser:
        resolver = CardResolver(
            db_path=tmp_path / "nonexistent_cards.db",
            arena_db_path=tmp_path / "nonexistent_raw.mtga",
        )
        return ArenaLogParser(resolver=resolver)

    # --- D1: parse_payload dispatch precedence ---
    def test_d1_draft_status_with_empty_pack_cards_stays_in_draft_status(self, tmp_path: Path) -> None:
        parser = self._make_hermetic_parser(tmp_path)
        line = (
            "[UnityCrossThreadLogger]Draft.DraftStatus "
            '{"PackCards":"","PickedCards":[101,102],"DraftStatus":"Completed","PackNumber":2,"PickNumber":13}'
        )
        state = parser.parse_line(line)
        assert state is not None
        assert state.event_type == DRAFT_STATUS_EVENT
        assert state.pack_card_ids == []
        assert state.drafted_pool == [101, 102]
        assert state.is_completed is True
        assert state.indices_are_1_based is False

    # --- D2: _parse_combined_request filtering & non-dict DraftProgress ---
    def test_d2_combined_request_skips_inactive_courses_and_handles_corrupt_draft_progress(
        self, tmp_path: Path
    ) -> None:
        parser = self._make_hermetic_parser(tmp_path)
        payload = {
            "method": GET_COMBINED_REQUEST_EVENT,
            "Courses": [
                {
                    "CourseId": "c-prize",
                    "InternalEventName": "PremierDraft_OLD",
                    "CurrentModule": "ClaimPrize",
                    "DraftPack": [11],
                },
                {
                    "CourseId": "c-deckbuild",
                    "InternalEventName": "PremierDraft_DECK",
                    "CurrentModule": "DeckBuild",
                    "DraftPack": [12],
                },
                {
                    "CourseId": "c-completed",
                    "InternalEventName": "PremierDraft_DONE",
                    "CurrentModule": "Draft",
                    "DraftStatus": "Completed",
                    "DraftPack": [13],
                },
                {
                    "CourseId": "c-unnamed-pool",
                    "CardPool": [14, 15, 16],
                },
                {
                    "CourseId": "c-bad-progress",
                    "InternalEventName": "PremierDraft_BADPROG",
                    "CurrentModule": "Draft",
                    "DraftStatus": "Completed",
                    "DraftProgress": "corrupt",
                },
                {
                    "CourseId": "c-live",
                    "InternalEventName": "PremierDraft_LIVE",
                    "CurrentModule": "Draft",
                    "DraftPack": [201, 202],
                    "CardPool": [200],
                },
            ],
        }
        state = parser.parse_payload(payload)
        assert state is not None
        assert state.event_type == GET_COMBINED_REQUEST_EVENT
        assert state.event_name == "PremierDraft_LIVE"
        assert state.course_id == "c-live"
        assert state.pack_card_ids == [201, 202]
        assert state.drafted_pool == [200]

        # Active course with non-dict DraftProgress must not raise AttributeError
        corrupt_active = {
            "method": GET_COMBINED_REQUEST_EVENT,
            "Courses": [
                {
                    "CourseId": "c-corrupt-active",
                    "InternalEventName": "PremierDraft_CORRUPT",
                    "CurrentModule": "Draft",
                    "DraftProgress": "corrupt",
                    "DraftPack": [301],
                }
            ],
        }
        corrupt_state = parser.parse_payload(corrupt_active)
        assert corrupt_state is not None
        assert corrupt_state.pack_card_ids == [301]

        # Unnamed course with CardPool only (no InternalEventName, DraftPack, or DraftStatus) -> None
        unnamed_only = {
            "method": GET_COMBINED_REQUEST_EVENT,
            "Courses": [{"CourseId": "c-pool-only", "CardPool": [401, 402, 403]}],
        }
        assert parser.parse_payload(unnamed_only) is None

    # --- D3: EventPlayerDraftMakePick failure rollback & dangling response ---
    def test_d3_make_pick_split_line_failure_rollback_and_retry(self, tmp_path: Path) -> None:
        parser = self._make_hermetic_parser(tmp_path)

        fail_req = json.dumps({"DraftId": "d1", "GrpIds": [101], "Pack": 1, "Pick": 1})
        assert parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-fail-1", "request": fail_req})}'
        ) is None
        assert parser.get_drafted_pool("d1") == [101]
        assert "req-fail-1" in parser._pending_pick_reqs

        assert parser.parse_line(f"<== {MAKE_PICK_EVENT}(req-fail-1)") is None
        assert parser._awaiting_pick_response_id == "req-fail-1"
        assert parser.parse_line('{"IsPickSuccessful":false}') is None

        assert parser.get_drafted_pool("d1") == []
        assert ("d1", 1, 1) not in parser._seen_picks
        assert parser._pending_pick_reqs == {}
        assert parser._awaiting_pick_response_id is None

        ok_req = json.dumps({"DraftId": "d1", "GrpIds": [202], "Pack": 1, "Pick": 1})
        assert parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-ok-1", "request": ok_req})}'
        ) is None
        assert parser.parse_line(f"<== {MAKE_PICK_EVENT}(req-ok-1)") is None
        assert parser.parse_line('{"IsPickSuccessful":true}') is None

        assert parser.get_drafted_pool("d1") == [202]
        assert parser._pending_pick_reqs == {}
        assert parser._awaiting_pick_response_id is None

    def test_d3_make_pick_inline_out_of_order_rollback_and_dangling_response(
        self, tmp_path: Path
    ) -> None:
        parser = self._make_hermetic_parser(tmp_path)

        req1 = json.dumps({"DraftId": "d2", "GrpIds": [111], "Pack": 1, "Pick": 1})
        req2 = json.dumps({"DraftId": "d2", "GrpIds": [222], "Pack": 1, "Pick": 2})
        parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-inline", "request": req1})}'
        )
        parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-second", "request": req2})}'
        )
        assert parser.get_drafted_pool("d2") == [111, 222]

        # Out-of-order inline failure removes only 111 and retains 222
        assert (
            parser.parse_line(f'<== {MAKE_PICK_EVENT}(req-inline) {{"IsPickSuccessful":false}}')
            is None
        )
        assert parser.get_drafted_pool("d2") == [222]
        assert ("d2", 1, 1) not in parser._seen_picks
        assert ("d2", 1, 2) in parser._seen_picks

        assert (
            parser.parse_line(f'<== {MAKE_PICK_EVENT}(req-second) {{"IsPickSuccessful":true}}')
            is None
        )
        assert parser.get_drafted_pool("d2") == [222]
        assert parser._pending_pick_reqs == {}

        # Dangling _awaiting_pick_response_id clears cleanly before subsequent Draft.Notify
        req3 = json.dumps({"DraftId": "d3", "GrpIds": [333], "Pack": 1, "Pick": 1})
        parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-dangle", "request": req3})}'
        )
        parser.parse_line(f"<== {MAKE_PICK_EVENT}(req-dangle)")
        assert parser._awaiting_pick_response_id == "req-dangle"

        notify_state = parser.parse_line(
            '[UnityCrossThreadLogger]Draft.Notify {"draftId":"d3","SelfPick":2,"SelfPack":1,"PackCards":"401,402"}'
        )
        assert parser._awaiting_pick_response_id is None
        assert notify_state is not None
        assert notify_state.event_type == DRAFT_NOTIFY_EVENT
        assert notify_state.pack_card_ids == [401, 402]
        assert notify_state.drafted_pool == [333]

    # --- D4: Draft.Notify empty/missing PackCards ---
    @pytest.mark.parametrize(
        "notify_body",
        [
            '{"draftId":"d4","SelfPack":1,"SelfPick":2}',
            '{"draftId":"d4","SelfPack":1,"SelfPick":2,"PackCards":""}',
            '{"draftId":"d4","SelfPack":1,"SelfPick":2,"PackCards":"bad"}',
        ],
    )
    def test_d4_draft_notify_missing_or_empty_pack_cards_returns_none(
        self, tmp_path: Path, notify_body: str
    ) -> None:
        parser = self._make_hermetic_parser(tmp_path)
        req = json.dumps({"DraftId": "d4", "GrpIds": [501], "Pack": 1, "Pick": 1})
        parser.parse_line(
            f"[UnityCrossThreadLogger]==> {MAKE_PICK_EVENT} "
            f'{json.dumps({"id": "req-d4", "request": req})}'
        )
        assert parser.parse_line(f"[UnityCrossThreadLogger]Draft.Notify {notify_body}") is None

    # --- D5: CardResolver URI escaping, symlink WAL, and error-cache poisoning ---
    def test_d5_raw_db_uri_escaping_with_spaces_and_hash(self, tmp_path: Path) -> None:
        raw_dir = tmp_path / "mtga raw #1"
        raw_dir.mkdir(parents=True)
        raw_db = raw_dir / "Raw_CardDatabase_mock.mtga"
        conn = sqlite3.connect(str(raw_db))
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE Cards (
                GrpId INTEGER PRIMARY KEY,
                TitleId INTEGER,
                OldSchoolManaText TEXT,
                Rarity INTEGER,
                Types TEXT,
                Colors TEXT,
                ExpansionCode TEXT,
                AbilityIds TEXT
            )
            """
        )
        cur.execute("CREATE TABLE Localizations_enUS (LocId INTEGER, Formatted INTEGER, Loc TEXT)")
        cur.execute("INSERT INTO Cards VALUES (800101, 9001, 'o2oU', 3, '2', '2', 'TST', '')")
        cur.execute("INSERT INTO Localizations_enUS VALUES (9001, 0, '<nobr>Hash Space Card</nobr>')")
        conn.commit()
        conn.close()

        resolver = CardResolver(db_path=tmp_path / "none.db", arena_db_path=raw_db)
        card = resolver.resolve_card(800101)
        assert card["name"] == "Hash Space Card"
        assert card["mana_cost"] == "{2}{U}"

    def test_d5_symlink_to_wal_db_reads_active_wal_data(self, tmp_path: Path) -> None:
        real_dir = tmp_path / "real_db_target"
        real_dir.mkdir(parents=True)
        real_db = real_dir / "cards.db"
        writer = sqlite3.connect(str(real_db))
        try:
            writer.execute("PRAGMA journal_mode=WAL;")
            writer.execute("PRAGMA wal_autocheckpoint=0;")
            writer.execute(
                """
                CREATE TABLE cards (
                    id INTEGER PRIMARY KEY,
                    name TEXT,
                    name_lower TEXT,
                    oracle_text TEXT,
                    edhrec_rank INTEGER,
                    type_line TEXT
                )
                """
            )
            writer.execute(
                "INSERT INTO cards VALUES (1, 'Seed Card', 'seed card', 'Seed text.', 100, 'Creature')"
            )
            writer.commit()
            writer.execute(
                "INSERT INTO cards VALUES (2, 'Wal Card', 'wal card', 'From WAL.', 77, 'Instant')"
            )
            writer.commit()

            wal_sidecar = Path(f"{real_db.resolve()}-wal")
            assert wal_sidecar.exists() and wal_sidecar.stat().st_size > 0

            link_db = tmp_path / "symlink_cards.db"
            link_db.symlink_to(real_db)

            resolver = CardResolver(db_path=link_db, arena_db_path=tmp_path / "none.mtga")
            wal_card = resolver.resolve_card(2)
            assert wal_card["name"] == "Wal Card"
            assert wal_card["oracle_text"] == "From WAL."
            enrichment = resolver._enrich_from_cards_db_by_name("Wal Card")
            assert enrichment["oracle_text"] == "From WAL."
            assert enrichment["edhrec_rank"] == 77
            assert enrichment["type_line"] == "Instant"
        finally:
            writer.close()

    def test_d5_corrupt_db_does_not_poison_schema_or_enrich_cache(self, tmp_path: Path) -> None:
        db_path = tmp_path / "cards.db"
        db_path.write_bytes(b"not a valid sqlite database")

        resolver = CardResolver(db_path=db_path, arena_db_path=tmp_path / "none.mtga")
        assert resolver._enrich_from_cards_db_by_name("Recovered Card") == {}
        assert resolver._schema_inspected is False
        assert "recovered card" not in resolver._name_enrich_cache

        # Replace corrupt file with a valid SQLite DB on the same resolver instance
        db_path.unlink()
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            """
            CREATE TABLE cards (
                id INTEGER PRIMARY KEY,
                name TEXT,
                name_lower TEXT,
                oracle_text TEXT,
                edhrec_rank INTEGER,
                type_line TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO cards VALUES (10, 'Recovered Card', 'recovered card', 'Draw a card.', 420, 'Instant')"
        )
        conn.commit()
        conn.close()

        enriched = resolver._enrich_from_cards_db_by_name("Recovered Card")
        assert enriched["oracle_text"] == "Draw a card."
        assert enriched["edhrec_rank"] == 420
        assert enriched["type_line"] == "Instant"
        assert resolver._schema_inspected is True

    # --- D6: scoring_engine hybrid/twobrid on-color & archetype-blind hybrid ---
    def test_d6_archetype_blind_hybrid_and_on_color_commitment_weights(self) -> None:
        assert (
            is_card_splashable(
                {"mana_cost": "{2}{W/U}", "cmc": 3.0}, 35.0, archetype_colors=None
            )
            is True
        )
        assert (
            is_card_splashable(
                {"mana_cost": "{2}{W}{U}", "cmc": 3.0}, 35.0, archetype_colors=None
            )
            is False
        )
        assert (
            is_card_splashable(
                {"mana_cost": "{2}{W/U}{W}", "cmc": 3.0}, 35.0, archetype_colors=None
            )
            is False
        )

        gw_pool = [
            {"name": f"GW Signpost {i}", "colors": ["G", "W"], "mana_cost": "{G}{W}"}
            for i in range(20)
        ]
        arch_probs = calculate_bayesian_archetype_probabilities(gw_pool)
        assert max(arch_probs.items(), key=lambda kv: kv[1])[0] == "GW"

        hybrid_card = {
            "name": "Azorius Hybrid",
            "colors": ["W", "U"],
            "mana_cost": "{2}{W/U}",
            "cmc": 3.0,
        }
        twobrid_card = {
            "name": "Red Twobrid",
            "colors": ["R"],
            "mana_cost": "{2}{2/R}",
            "cmc": 3.0,
        }
        splash_card = {
            "name": "Azorius Splash",
            "colors": ["W", "U"],
            "mana_cost": "{2}{W}{U}",
            "cmc": 4.0,
        }

        w_hybrid, ins_hybrid = calculate_color_commitment_weight(
            hybrid_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )
        w_twobrid, ins_twobrid = calculate_color_commitment_weight(
            twobrid_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )
        w_splash, ins_splash = calculate_color_commitment_weight(
            splash_card, arch_probs, pack_num=3, pick_num=10, baseline_score=35.0
        )

        assert w_hybrid > 0.95
        assert not any("single off-color pip" in s.lower() for s in ins_hybrid)
        assert not any("splash" in s.lower() for s in ins_hybrid)

        assert w_twobrid > 0.95
        assert not any("single off-color pip" in s.lower() for s in ins_twobrid)
        assert not any("splash" in s.lower() for s in ins_twobrid)

        assert 0.40 <= w_splash <= 0.55
        assert any("single off-color pip" in s.lower() for s in ins_splash)
