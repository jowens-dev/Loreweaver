"""Regression tests for Weave Deck payoff selection, directional synergy vectors,
cheapest-printing pricing, and the 15-commander Bad Commander Rehab shortlist (+ Belbe).
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import db  # noqa: E402
import deck_builder  # noqa: E402
import pricing_engine  # noqa: E402
import synergy_engine  # noqa: E402

BASIC_LANDS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}

REHAB_SPECS = [
    ("Mishra, Artificer Prodigy", ["Possibility Storm", "Blood Funnel", "Planar Chaos", "Nullstone Gargoyle", "Ice Cave", "Praetor's Grasp"]),
    ("Akuta, Born of Ash", ["Waste Not", "Liliana's Caress", "Megrim", "Raiders' Wake", "Fell Specter", "Sangromancer", "Reliquary Tower"]),
    ("Axelrod Gunnarson", ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Mayhem Devil", "Syr Konrad, the Grim", "Falkenrath Noble", "Judith, the Scourge Diva"]),
    ("Garza Zol, Plague Queen", ["Blood Artist", "Zulaport Cutthroat", "Syr Konrad, the Grim", "Harvester of Souls", "Grim Haruspex", "Midnight Reaper", "Phyrexian Arena"]),
    ("Iname as One", ["Living Death", "Patriarch's Bidding", "Victimize", "Reanimate", "Rise of the Dark Realms", "Twilight's Call", "Haunting Voyage", "Dread Return"]),
    ("Kiyomaro, First to Stand", ["Reliquary Tower", "Thought Vessel", "Empyrial Plate", "Ivory Tower", "Well of Lost Dreams", "Decanter of Endless Water", "Soul Warden"]),
    ("Hallar, the Firefletcher", ["Hardened Scales", "Branching Evolution", "Kami of Whispered Hopes", "Ozolith, the Shattered Spire", "Rhythm of the Wild", "Inspiring Call"]),
    ("Soramaro, First to Dream", ["Reliquary Tower", "Thought Vessel", "Body of Knowledge", "Sturmgeist", "Psychosis Crawler", "Wizard Class", "Chasm Skulker", "Proft's Eidetic Memory"]),
    ("Tymaret, the Murder King", ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Mayhem Devil", "Syr Konrad, the Grim", "Pitiless Plunderer", "Judith, the Scourge Diva"]),
    ("Sekki, Seasons' Guide", ["Hardened Scales", "Branching Evolution", "Warstorm Surge", "Overwhelming Stampede", "Beastmaster Ascension", "Shamanic Revelation", "Bower Passage", "Gaea's Anthem"]),
    ("He Who Hungers", ["Blood Artist", "Zulaport Cutthroat", "Waste Not", "Liliana's Caress", "Megrim", "Raiders' Wake", "Fell Specter", "Syr Konrad, the Grim"]),
    ("The Archimandrite", ["Reliquary Tower", "Thought Vessel", "Well of Lost Dreams", "Drogskol Reaver", "Psychosis Crawler", "Soul Warden", "Ivory Tower", "Wizard Class"]),
    ("Neheb, the Worthy", ["Waste Not", "Liliana's Caress", "Megrim", "Raiders' Wake", "Fell Specter", "Archfiend of Ifnir", "Sangromancer", "Glint-Horn Buccaneer"]),
    ("Sek'Kuar, Deathkeeper", ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Mayhem Devil", "Syr Konrad, the Grim", "Pitiless Plunderer", "Poison-Tip Archer", "Judith, the Scourge Diva"]),
    ("Hazoret the Fervent", ["Containment Construct", "Conspiracy Theorist", "Bag of Holding", "Currency Converter", "Glint-Horn Buccaneer", "Fiery Temper", "Anje's Ravager", "Grafted Skullcap", "Avaricious Dragon"]),
    ("Belbe, Corrupted Observer", ["Sanctum of Stone Fangs", "Creeping Bloodsucker", "Night Market Lookout", "Vicious Rumors", "Blood Artist", "Zulaport Cutthroat", "God-Pharaoh's Statue", "Forsaken Monument"]),
]


def _all_deck_names(deck: dict) -> set[str]:
    names: set[str] = set()
    for cards in deck["categories"].values():
        for c in cards:
            names.add(c["name"])
    return names


def _assert_legal_budget_deck(deck: dict, allowed_colors: set[str], max_price: float = 100.0) -> None:
    assert deck["total_cards"] == 100, f"Expected 100 cards, got {deck['total_cards']}"
    assert sum(len(v) for v in deck["categories"].values()) == 100
    assert deck["stats"]["total_price"] < max_price, (
        f"{deck['commander']['name']} exceeded ${max_price:.2f} cap: ${deck['stats']['total_price']:.2f}"
    )

    seen_nonbasics: set[str] = set()
    for cards in deck["categories"].values():
        for c in cards:
            c_id = set(c.get("color_identity", []))
            assert c_id.issubset(allowed_colors), f"{c['name']} violates identity {allowed_colors}"
            if c["name"] not in BASIC_LANDS:
                nl = c["name"].lower()
                assert nl not in seen_nonbasics, f"Duplicate non-basic: {c['name']}"
                seen_nonbasics.add(nl)
                assert nl not in deck_builder.COMPACT_COMBO_CARDS, (
                    f"Compact combo card '{c['name']}' leaked under no_combos!"
                )


def test_mishra_includes_possibility_storm_and_blood_funnel():
    """Mandatory regression: Mishra (Budget <$100, Bracket 3, No Infinites) MUST include both signature pieces."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Mishra, Artificer Prodigy",
            bracket=3,
            budget="budget",
            house_rules=["no_combos"],
        )
        names = _all_deck_names(deck)
        _assert_legal_budget_deck(deck, {"U", "B", "R"})
        assert "Possibility Storm" in names, "Mishra deck missed Possibility Storm!"
        assert "Blood Funnel" in names, "Mishra deck missed Blood Funnel!"
    finally:
        conn.close()


def test_mishra_no_stax_still_excludes_possibility_storm():
    """House rule 'no_stax' must still override archetype payoff floor for Possibility Storm."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Mishra, Artificer Prodigy",
            bracket=3,
            budget="budget",
            house_rules=["no_combos", "no_stax"],
        )
        names = _all_deck_names(deck)
        _assert_legal_budget_deck(deck, {"U", "B", "R"})
        assert "Possibility Storm" not in names, "no_stax house rule failed to exclude Possibility Storm!"
        assert "Blood Funnel" in names, "Blood Funnel should remain legal under no_stax!"
    finally:
        conn.close()


def test_key_archetype_mandatory_payoffs():
    """Verify explicit required signature payoffs across death, discard, counter, reanimation, and hellbent decks."""
    conn = db.get_connection()
    try:
        # Death-trigger decks: Blood Artist or Zulaport Cutthroat
        for cmd in ("Tymaret, the Murder King", "Sek'Kuar, Deathkeeper"):
            d = deck_builder.build_deck(conn=conn, commander_name=cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            names = _all_deck_names(d)
            assert {"Blood Artist", "Zulaport Cutthroat"} & names, f"{cmd} missed Blood Artist and Zulaport Cutthroat!"

        # Discard decks: Waste Not or Liliana's Caress
        for cmd in ("Akuta, Born of Ash", "Neheb, the Worthy"):
            d = deck_builder.build_deck(conn=conn, commander_name=cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            names = _all_deck_names(d)
            assert {"Waste Not", "Liliana's Caress"} & names, f"{cmd} missed Waste Not and Liliana's Caress!"

        # Counter decks: Hardened Scales
        for cmd in ("Hallar, the Firefletcher", "Sekki, Seasons' Guide"):
            d = deck_builder.build_deck(conn=conn, commander_name=cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            names = _all_deck_names(d)
            assert "Hardened Scales" in names, f"{cmd} missed Hardened Scales!"

        # Iname as One: at least one mass-reanimation payoff
        d_iname = deck_builder.build_deck(conn=conn, commander_name="Iname as One", bracket=3, budget="budget", house_rules=["no_combos"])
        iname_names = _all_deck_names(d_iname)
        mass_reanim = {"Living Death", "Patriarch's Bidding", "Victimize", "Reanimate", "Rise of the Dark Realms", "Twilight's Call", "Haunting Voyage"}
        assert mass_reanim & iname_names, "Iname as One missed all mass-reanimation payoffs!"

        # Hazoret: at least 2 madness/hellbent/discard payoffs
        d_haz = deck_builder.build_deck(conn=conn, commander_name="Hazoret the Fervent", bracket=3, budget="budget", house_rules=["no_combos"])
        haz_names = _all_deck_names(d_haz)
        haz_payoffs = {"Containment Construct", "Conspiracy Theorist", "Bag of Holding", "Currency Converter", "Glint-Horn Buccaneer", "Fiery Temper", "Anje's Ravager", "Grafted Skullcap", "Avaricious Dragon"}
        assert len(haz_payoffs & haz_names) >= 2, f"Hazoret got fewer than 2 madness/hellbent payoffs: {haz_payoffs & haz_names}"
    finally:
        conn.close()


def test_bad_commander_rehab_shortlist_all_at_least_2_signature_hits():
    """Every commander in the 15-commander Bad Commander Rehab shortlist (+ Belbe) must hit >=2 signature payoffs."""
    conn = db.get_connection()
    try:
        for cmd_name, sigs in REHAB_SPECS:
            d = deck_builder.build_deck(
                conn=conn,
                commander_name=cmd_name,
                bracket=3,
                budget="budget",
                house_rules=["no_combos"],
            )
            allowed = set(d["commander"]["color_identity"])
            _assert_legal_budget_deck(d, allowed, max_price=100.0)
            names = _all_deck_names(d)
            hits = [s for s in sigs if s in names]
            assert len(hits) >= 2, f"{cmd_name} only hit {len(hits)}/{len(sigs)} signature payoffs: {hits}"
    finally:
        conn.close()


def test_directional_synergy_tags_and_payoff_over_fodder():
    """Verify directional tags fire accurately, Counterspell stays untagged, and Blood Artist outscores Fleshbag Marauder."""
    conn = db.get_connection()
    try:
        pstorm = db.get_card_by_name(conn, "Possibility Storm")
        bfunnel = db.get_card_by_name(conn, "Blood Funnel")
        counterspell = db.get_card_by_name(conn, "Counterspell")
        blood_artist = db.get_card_by_name(conn, "Blood Artist")
        fleshbag = db.get_card_by_name(conn, "Fleshbag Marauder")
        waste_not = db.get_card_by_name(conn, "Waste Not")
        hardened = db.get_card_by_name(conn, "Hardened Scales")
        living_death = db.get_card_by_name(conn, "Living Death")
        tymaret = db.get_card_by_name(conn, "Tymaret, the Murder King")

        assert "exiles_own_spell" in synergy_engine.compile_card_vector(pstorm).tags
        assert "counters_own_spell" in synergy_engine.compile_card_vector(bfunnel).tags
        assert "counters_own_spell" not in synergy_engine.compile_card_vector(counterspell).tags
        assert "payoff_on_death" in synergy_engine.compile_card_vector(blood_artist).tags
        assert "payoff_on_death" not in synergy_engine.compile_card_vector(fleshbag).tags
        assert "payoff_on_discard" in synergy_engine.compile_card_vector(waste_not).tags
        assert "payoff_on_counter" in synergy_engine.compile_card_vector(hardened).tags
        assert "mass_reanimation" in synergy_engine.compile_card_vector(living_death).tags

        ba_score = deck_builder.score_synergy(blood_artist, tymaret, set(), "combat", 3)
        fb_score = deck_builder.score_synergy(fleshbag, tymaret, set(), "combat", 3)
        assert ba_score > fb_score, f"Expected Blood Artist ({ba_score}) to outscore Fleshbag Marauder ({fb_score}) for Tymaret"
    finally:
        conn.close()


def test_cheapest_printing_prices_and_dfc_alias_lookup():
    """Verify key staples use cheapest paper printings (<= $8.00) and DFC front-face lookup avoids sentinel $999."""
    conn = db.get_connection()
    try:
        for nm in ("Waste Not", "Liliana's Caress", "Reanimate", "Possibility Storm", "Blood Funnel", "Victimize", "Megrim", "Glint-Horn Buccaneer"):
            p = pricing_engine.get_card_price(conn, nm)
            assert 0.0 < p <= 8.0, f"{nm} priced at ${p:.2f} (expected cheapest paper printing <= $8.00)"

        tergrid_front = pricing_engine.get_card_price(conn, "Tergrid, God of Fright")
        tergrid_full = pricing_engine.get_card_price(conn, "Tergrid, God of Fright // Tergrid's Lantern")
        assert tergrid_front < pricing_engine.DEFAULT_SENTINEL_PRICE
        assert tergrid_front == tergrid_full
    finally:
        conn.close()


def test_cleanroom_tribunal_regressions():
    """Lock in fixes caught by cleanroom-auditor and cleanroom-falsifier."""
    import sqlite3

    conn = db.get_connection()
    try:
        # 1. evaluate_candidate_in_deck propagates directional payoff bonuses (Mishra + PStorm/BFunnel + Ice Cave)
        mishra = db.get_card_by_name(conn, "Mishra, Artificer Prodigy")
        pstorm = db.get_card_by_name(conn, "Possibility Storm")
        bfunnel = db.get_card_by_name(conn, "Blood Funnel")
        ice_cave = db.get_card_by_name(conn, "Ice Cave")
        assert "counters_own_spell" in synergy_engine.compile_card_vector(ice_cave).tags
        assert synergy_engine.evaluate_candidate_in_deck(pstorm, mishra, price=1.09)["raw_synergy"] >= 130.0
        assert synergy_engine.evaluate_candidate_in_deck(bfunnel, mishra, price=2.16)["raw_synergy"] >= 120.0

        # 2. Negative archetype checks (no false-positive leakage)
        assert "discard_payoff" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Kozilek, the Great Distortion"))
        assert "discard_payoff" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Kiyomaro, First to Stand"))
        assert "counters_plus" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Atraxa, Praetors' Voice"))
        assert "mass_reanimation" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Sharuum the Hegemon"))
        assert "mass_reanimation" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Tasigur, the Golden Fang"))
        assert "group_slug_bleed" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Yuriko, the Tiger's Shadow"))
        assert "group_slug_bleed" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Purphoros, God of the Forge"))

        # 3. 4c/5c total budget caps hold across ultra_budget, budget, and moderate
        for cmd in ("Kenrith, the Returned King", "Atraxa, Praetors' Voice"):
            for b, cap in (("ultra_budget", 50.0), ("budget", 100.0), ("moderate", 250.0)):
                d = deck_builder.build_deck(conn, commander_name=cmd, bracket=3, budget=b, house_rules=["no_combos"])
                assert d["total_cards"] == 100
                assert d["stats"]["total_price"] <= cap, f"{cmd} ({b}) exceeded ${cap}: ${d['stats']['total_price']:.2f}"

        # 4. no_stax blocks Nullstone Gargoyle, Planar Chaos, and God-Pharaoh's Statue
        d_mishra_nostax = deck_builder.build_deck(conn, commander_name="Mishra, Artificer Prodigy", bracket=3, budget="budget", house_rules=["no_stax"])
        ns_names = _all_deck_names(d_mishra_nostax)
        for blocked in ("Possibility Storm", "Nullstone Gargoyle", "Planar Chaos", "God-Pharaoh's Statue"):
            assert blocked not in ns_names, f"{blocked} leaked under no_stax!"

        # 5. Sentinel price cannot bypass ultra_budget/budget card caps
        assert deck_builder.is_card_excluded("Fake $2000 Card", budget="ultra_budget", price_usd=999.0) is True
        assert deck_builder.is_card_excluded("Fake $2000 Card", budget="budget", price_usd=999.0) is True

        # 6. Read-only SQLite connection returns real prices from get_bulk_prices
        ro = sqlite3.connect(f"file:{db.DEFAULT_DB_PATH}?mode=ro", uri=True)
        try:
            prices = pricing_engine.get_bulk_prices(ro, ["Waste Not", "Possibility Storm"])
            assert prices["Possibility Storm"] < 2.0
            assert prices["Waste Not"] < 8.0
        finally:
            ro.close()
    finally:
        conn.close()
