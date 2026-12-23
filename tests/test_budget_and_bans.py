"""Unit tests for Budget Tiers, House Rules, and Ban-List Filters in Loreweaver."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pytest
from fastapi.testclient import TestClient

import db
import deck_builder
from api import app

client = TestClient(app)

FETCHLAND_NAMES = {
    "Polluted Delta", "Flooded Strand", "Bloodstained Mire", "Wooded Foothills",
    "Windswept Heath", "Marsh Flats", "Scalding Tarn", "Verdant Catacombs",
    "Arid Mesa", "Misty Rainforest", "Prismatic Vista"
}

SHOCKLAND_NAMES = {
    "Hallowed Fountain", "Watery Grave", "Blood Crypt", "Stomping Ground",
    "Temple Garden", "Godless Shrine", "Steam Vents", "Overgrown Tomb",
    "Sacred Foundry", "Breeding Pool"
}

RESERVED_LIST_NAMES = {
    "Timetwister", "Gaea's Cradle", "Tabernacle at Pendrell Vale",
    "Candelabra of Tawnos", "Mishra's Workshop", "Bazaar of Baghdad", "Underground Sea",
    "Volcanic Island", "Tropical Island", "Tundra", "Bayou", "Scrubland", "Taiga",
    "Badlands", "Savannah", "Plateau", "Mox Diamond", "Lion's Eye Diamond", "Gilded Drake"
}

FAST_MANA_NAMES = {
    "Sol Ring", "Mana Vault", "Grim Monolith", "Mox Diamond",
    "Chrome Mox", "Lotus Petal", "Mox Opal", "Ancient Tomb", "Lion's Eye Diamond"
}

FREE_SPELL_NAMES = {
    "Fierce Guardianship", "Force of Will", "Deflecting Swat", "Deadly Rollick",
    "Flawless Maneuver", "Force of Negation", "Pact of Negation", "Mental Misstep",
    "Mindbreak Trap"
}

STAX_NAMES = {
    "Winter Orb", "Static Orb", "Stasis", "Armageddon", "Blood Moon",
    "Back to Basics", "Ruination", "Smokestack", "Trinisphere", "Rule of Law"
}

COMBO_NAMES = {
    "Thassa's Oracle", "Demonic Consultation", "Tainted Pact", "Underworld Breach",
    "Brain Freeze", "Lion's Eye Diamond", "Heliod, Sun-Crowned", "Walking Ballista",
    "Dualcaster Mage", "Twinflame", "Exquisite Blood", "Sanguine Bond"
}

TUTOR_NAMES = {
    "Demonic Tutor", "Vampiric Tutor", "Imperial Seal", "Worldly Tutor",
    "Mystical Tutor", "Enlightened Tutor", "Gamble"
}


def get_all_card_names(deck: dict) -> set[str]:
    """Helper to collect all card names from deck categories."""
    names = set()
    for cat_name, cards in deck["categories"].items():
        for c in cards:
            names.add(c["name"])
    return names


def test_no_fast_mana_strips_sol_ring_and_fast_mana_in_high_brackets():
    """Verify 'no_fast_mana' house rule strips Sol Ring and fast rocks in Brackets 4 and 5."""
    conn = db.get_connection()
    try:
        # Bracket 4
        deck_b4 = deck_builder.build_deck(
            conn=conn,
            commander_name="Belbe, Corrupted Observer",
            bracket=4,
            budget="unlimited",
            house_rules=["no_fast_mana"]
        )
        names_b4 = get_all_card_names(deck_b4)
        for fm in FAST_MANA_NAMES:
            assert fm not in names_b4, f"Fast mana '{fm}' leaked into Bracket 4 deck under 'no_fast_mana'"

        # Bracket 5 (cEDH)
        deck_b5 = deck_builder.build_deck(
            conn=conn,
            commander_name="Talion, the Kindly Lord",
            bracket=5,
            budget="unlimited",
            preferred_win_con="combo",
            house_rules=["no_fast_mana"]
        )
        names_b5 = get_all_card_names(deck_b5)
        for fm in FAST_MANA_NAMES:
            assert fm not in names_b5, f"Fast mana '{fm}' leaked into Bracket 5 deck under 'no_fast_mana'"
        assert deck_b5["total_cards"] == 100
    finally:
        conn.close()


def test_no_combos_house_rule_strips_combo_lines():
    """Verify 'no_combos' house rule strips 2-card and compact combo lines even in cEDH Bracket 5."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Talion, the Kindly Lord",
            bracket=5,
            budget="unlimited",
            preferred_win_con="combo",
            house_rules=["no_combos"]
        )
        names = get_all_card_names(deck)
        for combo_card in COMBO_NAMES:
            assert combo_card not in names, f"Combo card '{combo_card}' leaked into deck with 'no_combos' active"
        assert deck["total_cards"] == 100
    finally:
        conn.close()


def test_no_free_spells_strips_free_counterspells_and_interaction():
    """Verify 'no_free_spells' strips free counterspells and free interaction in high power."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=5,
            budget="unlimited",
            house_rules=["no_free_spells"]
        )
        names = get_all_card_names(deck)
        for free_spell in FREE_SPELL_NAMES:
            assert free_spell not in names, f"Free spell '{free_spell}' leaked into deck with 'no_free_spells' active"
        assert deck["total_cards"] == 100
    finally:
        conn.close()


def test_no_stax_strips_stax_and_mass_land_destruction():
    """Verify 'no_stax' strips Winter Orb, Blood Moon, Trinisphere, etc."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=4,
            budget="unlimited",
            preferred_win_con="stax",
            house_rules=["no_stax"]
        )
        names = get_all_card_names(deck)
        for stax_card in STAX_NAMES:
            assert stax_card not in names, f"Stax card '{stax_card}' leaked into deck with 'no_stax' active"
        assert deck["total_cards"] == 100
    finally:
        conn.close()


def test_no_tutors_strips_cheap_tutors():
    """Verify 'no_tutors' strips Demonic Tutor, Vampiric Tutor, Imperial Seal, etc."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=5,
            budget="unlimited",
            house_rules=["no_tutors"]
        )
        names = get_all_card_names(deck)
        for tutor_card in TUTOR_NAMES:
            assert tutor_card not in names, f"Tutor '{tutor_card}' leaked into deck with 'no_tutors' active"
        assert deck["total_cards"] == 100
    finally:
        conn.close()


def test_custom_card_bans_guarantees_cards_never_appear():
    """Verify custom card bans (case-insensitive) strictly exclude specified cards."""
    conn = db.get_connection()
    try:
        banned = ["Rhystic Study", "Smothering Tithe", "The One Ring", "Esper Sentinel"]
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=4,
            budget="unlimited",
            custom_bans=["  rhystic STUDY ", "SMOTHERING tithe  ", "The One Ring", "Esper Sentinel"]
        )
        names = get_all_card_names(deck)
        for b in banned:
            assert b not in names, f"Custom banned card '{b}' appeared in deck!"
        assert deck["total_cards"] == 100
    finally:
        conn.close()


def test_ultra_budget_produces_100_valid_cards_with_zero_fetchlands_or_reserved_list():
    """Verify 'ultra_budget' (<$50) produces 100 cards with zero fetchlands, zero shocklands, and zero reserved list."""
    conn = db.get_connection()
    try:
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=3,
            budget="ultra_budget",
            preferred_win_con="combat"
        )
        names = get_all_card_names(deck)

        assert deck["total_cards"] == 100
        assert deck["budget"] == "ultra_budget"

        # Zero fetchlands
        for f in FETCHLAND_NAMES:
            assert f not in names, f"Fetchland '{f}' found in ultra_budget deck!"

        # Zero shocklands
        for s in SHOCKLAND_NAMES:
            assert s not in names, f"Shockland '{s}' found in ultra_budget deck!"

        # Zero reserved list
        for r in RESERVED_LIST_NAMES:
            assert r not in names, f"Reserved list card '{r}' found in ultra_budget deck!"

        # Zero fast mana
        for m in FAST_MANA_NAMES:
            assert m not in names, f"Fast mana '{m}' found in ultra_budget deck!"

        # Has valid budget alternatives (bounce lands, scry temples, or basics)
        lands = [c["name"] for c in deck["categories"]["lands"]]
        has_budget_fixing = any(
            "Aqueduct" in l or "Rot Farm" in l or "Boilerworks" in l or "Temple of" in l or
            "Wilds" in l or "Expanse" in l or "Landscape" in l
            for l in lands
        )
        assert has_budget_fixing, "Ultra-budget deck did not include budget replacement lands!"
    finally:
        conn.close()


def test_exact_100_card_invariant_under_extreme_bans():
    """Verify exact 100-card invariant is upheld even when all 5 house rules and extensive custom bans are active."""
    conn = db.get_connection()
    try:
        heavy_bans = [
            "Sol Ring", "Arcane Signet", "Command Tower", "Rhystic Study", "Smothering Tithe",
            "The One Ring", "Cyclonic Rift", "Swords to Plowshares", "Demonic Tutor",
            "Vampiric Tutor", "Bolas's Citadel", "Craterhoof Behemoth", "Cultivate",
            "Kodama's Reach", "Beast Within", "Fellwar Stone", "Mind Stone"
        ]
        deck = deck_builder.build_deck(
            conn=conn,
            commander_name="Kenrith, the Returned King",
            bracket=3,
            budget="ultra_budget",
            house_rules=["no_combos", "no_fast_mana", "no_free_spells", "no_stax", "no_tutors"],
            custom_bans=heavy_bans
        )
        names = get_all_card_names(deck)

        # 100 card invariant check
        assert deck["total_cards"] == 100
        for b in heavy_bans:
            assert b not in names, f"Heavy banned card '{b}' appeared in deck!"

        # Color identity validation
        allowed_colors = set(deck["commander"]["color_identity"])
        for cat_name, cards in deck["categories"].items():
            for c in cards:
                c_id = set(c.get("color_identity", []))
                assert c_id.issubset(allowed_colors), f"Card '{c['name']}' violates color identity {allowed_colors}"

        # Singleton rule verification (except basic lands)
        basic_names = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
        card_counts = {}
        for cat_name, cards in deck["categories"].items():
            for c in cards:
                if c["name"] not in basic_names:
                    card_counts[c["name"]] = card_counts.get(c["name"], 0) + 1

        duplicates = {k: v for k, v in card_counts.items() if v > 1}
        assert not duplicates, f"Singleton violation under extreme bans: {duplicates}"
    finally:
        conn.close()


def test_api_build_endpoint_with_budget_and_house_rules():
    """Verify POST /api/build accepts budget, house_rules, and custom_bans and enforces them."""
    payload = {
        "commander": "Belbe, Corrupted Observer",
        "bracket": 4,
        "budget": "ultra_budget",
        "house_rules": ["no_fast_mana", "no_combos"],
        "custom_bans": ["Sol Ring", "Mana Vault", "Wurmcoil Engine"]
    }
    response = client.post("/api/build", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert data["total_cards"] == 100
    assert data["budget"] == "ultra_budget"
    assert "no_fast_mana" in data["house_rules"]
    assert "no_combos" in data["house_rules"]

    deck_names = set()
    for cat_name, cards in data["categories"].items():
        for c in cards:
            deck_names.add(c["name"])

    assert "Sol Ring" not in deck_names
    assert "Mana Vault" not in deck_names
    assert "Wurmcoil Engine" not in deck_names
    assert "Overgrown Tomb" not in deck_names  # Shockland excluded in ultra_budget
    assert "Verdant Catacombs" not in deck_names  # Fetchland excluded in ultra_budget
    assert data["stats"]["total_price"] < 50.0  # Strict ultra_budget deck cost (<$50)


def test_swap_candidates_enforces_budget_house_rules_and_custom_bans():
    """Verify GET /api/swap-candidates strictly filters by budget cap, house_rules, and custom_bans."""
    response = client.get(
        "/api/swap-candidates",
        params=[
            ("card_name", "Mind Stone"),
            ("commander", "Mishra, Artificer Prodigy"),
            ("category", "win con"),
            ("bracket", "4"),
            ("budget", "ultra_budget"),
            ("house_rules", "no_fast_mana"),
            ("house_rules", "no_combos"),
            ("custom_bans", "Moraug, Fury of Akoum"),
            ("limit", "8"),
        ],
    )
    assert response.status_code == 200
    candidates = response.json()
    assert len(candidates) > 0

    for cand in candidates:
        assert cand["name"] != "Moraug, Fury of Akoum", "Custom banned card leaked into swap candidates!"
        assert cand["name"] not in COMBO_NAMES, f"Combo card '{cand['name']}' leaked under no_combos!"
        assert cand["name"] not in FAST_MANA_NAMES, f"Fast mana '{cand['name']}' leaked under no_fast_mana!"
        assert cand["price"] <= 2.50, f"Card '{cand['name']}' (${cand['price']}) exceeded ultra_budget $2.50 cap!"


def test_all_34149_cards_priced_in_database():
    """Verify card_prices table covers 100% of cards in data/cards.db so zero cards hit sentinel $999."""
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM cards")
        total_cards = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM card_prices WHERE price_usd > 0 AND price_usd < 999.0")
        priced_cards = cur.fetchone()[0]
        assert priced_cards >= total_cards, f"Only {priced_cards}/{total_cards} cards have real non-sentinel prices!"
    finally:
        conn.close()


def test_paper_only_usd_cheapest_printing_integrity(tmp_path, monkeypatch):
    """Verify digital-only/tix/null/zero/bool/NaN printings and EUR-only placeholders never beat real paper USD prices."""
    import io
    import json
    import sqlite3
    import urllib.request
    import pricing_engine

    # 1. Unit exclusions on _extract_paper_usd_price (including sub-cent rounding, high USD, bool, malformed)
    mtgo_only = {
        "name": "Wheel of Fortune",
        "set": "vma",
        "set_type": "masters",
        "digital": True,
        "games": ["mtgo"],
        "prices": {"usd": None, "usd_foil": None, "eur": None, "tix": "0.48"},
    }
    arena_only = {
        "name": "Test Arena Card",
        "set": "ymid",
        "set_type": "alchemy",
        "digital": False,
        "games": ["arena"],
        "prices": {"usd": "0.05", "usd_foil": None},
    }
    alchemy_paper_flag = {
        "name": "Test Alchemy Paper",
        "set": "ymid",
        "set_type": "alchemy",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "0.05"},
    }
    missing_games = {
        "name": "Test No Games",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "prices": {"usd": "0.05"},
    }
    zero_and_null = {
        "name": "Test Zero Price",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "0.00", "usd_foil": None, "tix": "0.02"},
    }
    gold_border = {
        "name": "Test Gold Border",
        "set": "wc99",
        "set_type": "memorabilia",
        "digital": False,
        "games": ["paper"],
        "border_color": "gold",
        "prices": {"usd": "1.00"},
    }
    summer_magic_eur = {
        "name": "Wheel of Fortune",
        "set": "sum",
        "set_type": "core",
        "digital": False,
        "games": ["paper"],
        "border_color": "white",
        "prices": {"usd": None, "usd_foil": None, "eur": "0.02", "tix": None},
    }
    revised_paper = {
        "name": "Wheel of Fortune",
        "set": "3ed",
        "set_type": "core",
        "digital": False,
        "games": ["paper"],
        "border_color": "white",
        "prices": {"usd": "400.01", "usd_foil": None, "eur": "265.45", "tix": None},
    }
    high_usd_with_bogus_eur = {
        "name": "Timetwister",
        "set": "sum",
        "set_type": "core",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "5000.00", "usd_foil": None, "eur": "0.02"},
    }
    sub_cent_and_foil = {
        "name": "Sub Cent Card",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "0.004", "usd_foil": "12.50"},
    }
    edge_bad_prices = {
        "name": "Bad Prices Card",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "NaN", "usd_foil": "inf", "usd_etched": True},
    }
    near_sentinel = {
        "name": "Near Sentinel",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "games": ["paper"],
        "prices": {"usd": "998.999"},
    }
    non_dict_prices = {
        "name": "Malformed Card",
        "set": "abc",
        "set_type": "expansion",
        "digital": False,
        "games": ["paper"],
        "prices": ["not", "a", "dict"],
    }
    assert pricing_engine._extract_paper_usd_price(mtgo_only) is None
    assert pricing_engine._extract_paper_usd_price(mtgo_only, allow_eur_fallback=True) is None
    assert pricing_engine._extract_paper_usd_price(arena_only) is None
    assert pricing_engine._extract_paper_usd_price(alchemy_paper_flag) is None
    assert pricing_engine._extract_paper_usd_price(missing_games) is None
    assert pricing_engine._extract_paper_usd_price(zero_and_null) is None
    assert pricing_engine._extract_paper_usd_price(gold_border) is None
    assert pricing_engine._extract_paper_usd_price(summer_magic_eur) is None
    assert pricing_engine._extract_paper_usd_price(revised_paper) == 400.01
    assert pricing_engine._extract_paper_usd_price(high_usd_with_bogus_eur, allow_eur_fallback=True) is None
    assert pricing_engine._extract_paper_usd_price(sub_cent_and_foil) == 12.50
    assert pricing_engine._extract_paper_usd_price(edge_bad_prices) is None
    assert pricing_engine._extract_paper_usd_price(near_sentinel) is None
    assert pricing_engine._extract_paper_usd_price(non_dict_prices) is None

    # 2. Bulk refresh: strict paper USD precedence (both orderings), reserved_estimate protection,
    #    EUR fallback provenance, high-USD suppression, and malformed JSONL resilience.
    mem_conn = sqlite3.connect(":memory:")
    mem_conn.execute("CREATE TABLE cards (name_lower TEXT PRIMARY KEY)")
    mem_conn.execute("CREATE TABLE card_aliases (alias_lower TEXT PRIMARY KEY, canonical_name_lower TEXT)")
    for nm in ("wheel of fortune", "eur only test card", "timetwister", "reserved eur only"):
        mem_conn.execute("INSERT INTO cards VALUES (?)", (nm,))
    pricing_engine.init_price_table(mem_conn)
    mem_conn.execute("INSERT INTO card_prices (name_lower, price_usd, source) VALUES ('reserved eur only', 250.0, 'reserved_estimate')")
    mem_conn.commit()
    bulk_file = tmp_path / "bulk.jsonl"
    lines = [
        json.dumps(revised_paper),
        json.dumps(summer_magic_eur),
        json.dumps(mtgo_only),
        json.dumps(high_usd_with_bogus_eur),
        "{not valid json",
        json.dumps({
            "name": "EUR Only Test Card",
            "set": "psal",
            "set_type": "core",
            "digital": False,
            "games": ["paper"],
            "prices": {"usd": None, "usd_foil": None, "eur": "5.00"},
        }),
        json.dumps({
            "name": "Reserved EUR Only",
            "set": "sum",
            "set_type": "core",
            "digital": False,
            "games": ["paper"],
            "prices": {"usd": None, "usd_foil": None, "eur": "0.02"},
        }),
    ]
    bulk_file.write_text("\n".join(lines), encoding="utf-8")
    updated = pricing_engine.refresh_cheapest_prices_from_bulk(mem_conn, bulk_json_path=bulk_file)
    assert updated == 2
    got = {r[0]: (r[1], r[2]) for r in mem_conn.execute("SELECT name_lower, price_usd, source FROM card_prices").fetchall()}
    assert got["wheel of fortune"] == (400.01, "scryfall_cheapest")
    assert got["eur only test card"] == (5.50, "scryfall_eur_fallback")
    assert got["reserved eur only"] == (250.0, "reserved_estimate")
    assert "timetwister" not in got

    # 3. Mocked HTTP tests for fetch_and_cache_scryfall_batch & fetch_cheapest_scryfall_price
    class _FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): pass

    def _fake_urlopen_batch(req, timeout=10):
        return _FakeResp(json.dumps({"data": [summer_magic_eur]}).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_batch)
    batch_res = pricing_engine.fetch_and_cache_scryfall_batch(mem_conn, ["Wheel of Fortune"])
    assert batch_res == {}
    assert mem_conn.execute("SELECT price_usd FROM card_prices WHERE name_lower='wheel of fortune'").fetchone()[0] == 400.01

    def _fake_urlopen_prints(req, timeout=10):
        return _FakeResp(json.dumps({"data": [summer_magic_eur, sub_cent_and_foil, revised_paper]}).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen_prints)
    assert pricing_engine.fetch_cheapest_scryfall_price("Wheel of Fortune") == 12.50
    mem_conn.close()

    # 4. Real data/cards.db sanity: 4 Reserved List staples + 2 previously EUR-undercut staples carry paper USD prices
    conn = db.get_connection()
    try:
        for rl_name, floor in (
            ("Wheel of Fortune", 200.0),
            ("Tundra", 300.0),
            ("Badlands", 300.0),
            ("Scrubland", 250.0),
            ("Birds of Paradise", 5.0),
            ("Luminarch Ascension", 8.0),
        ):
            p = pricing_engine.get_card_price(conn, rl_name)
            assert p >= floor, f"{rl_name} priced suspiciously low at ${p:.2f} (expected >= ${floor:.2f})"

        # Budget Locust God weave must never leak Wheel of Fortune under $100 cap / $8 card cap
        lg_deck = deck_builder.build_deck(
            conn=conn,
            commander_name="The Locust God",
            bracket=3,
            budget="budget",
            house_rules=["no_combos"],
        )
        lg_names = {c["name"] for v in lg_deck["categories"].values() for c in v}
        assert "Wheel of Fortune" not in lg_names, "Reserved List Wheel of Fortune leaked into budget Locust God!"
    finally:
        conn.close()
