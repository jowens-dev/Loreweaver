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


def _assert_legal_budget_deck(
    deck: dict,
    allowed_colors: set[str],
    max_price: float = 100.0,
    check_no_combos: bool = True,
) -> None:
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
                if check_no_combos:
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


def test_bad_commander_rehab_shortlist_all_at_least_5_signature_hits():
    """Every commander in the 15-commander Bad Commander Rehab shortlist (+ Belbe) must hit >=5 signature payoffs."""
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
            assert len(hits) >= 5, f"{cmd_name} only hit {len(hits)}/{len(sigs)} signature payoffs: {hits}"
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

        # 2. Multi-archetype return type + positive/negative archetype checks (no false-positive leakage)
        koz_arch = deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Kozilek, the Great Distortion"))
        assert isinstance(koz_arch, set)
        assert "discard_payoff" not in koz_arch
        assert "discard_payoff" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Kiyomaro, First to Stand"))
        assert "counters_plus" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Atraxa, Praetors' Voice"))
        korvold_arch = deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Korvold, Fae-Cursed King"))
        assert "death_triggers" in korvold_arch
        assert "counters_plus" not in korvold_arch
        assert "death_triggers" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Teysa Karlov"))
        omnath_arch = deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Omnath, Locus of Creation"))
        assert "landfall" in omnath_arch
        assert "lifegain" not in omnath_arch
        assert "mass_reanimation" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Sharuum the Hegemon"))
        assert "mass_reanimation" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Tasigur, the Golden Fang"))
        assert "group_slug_bleed" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Yuriko, the Tiger's Shadow"))
        assert "group_slug_bleed" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Purphoros, God of the Forge"))

        # 2b. Unseen falsifier counterexamples must not false-trigger counters_plus / discard_payoff / defender / death_triggers
        for self_ctr in ("Yahenni, Undying Partisan", "Grimgrin, Corpse-Born", "Olivia Voldaren"):
            c_obj = db.get_card_by_name(conn, self_ctr)
            if c_obj:
                assert "counters_plus" not in deck_builder.detect_commander_archetypes(c_obj), f"{self_ctr} false-triggered counters_plus"
        for looter in ("Rielle, the Everwise", "Varina, Lich Queen"):
            c_obj = db.get_card_by_name(conn, looter)
            if c_obj:
                assert "discard_payoff" not in deck_builder.detect_commander_archetypes(c_obj), f"{looter} false-triggered discard_payoff"
        doran = db.get_card_by_name(conn, "Doran, the Siege Tower")
        if doran:
            assert "defender" not in deck_builder.detect_commander_archetypes(doran)
        visara = db.get_card_by_name(conn, "Visara the Dreadful")
        if visara:
            assert "death_triggers" not in deck_builder.detect_commander_archetypes(visara)
        assert not deck_builder.extract_strategy_intents("counterspell control deck")["is_counters"]
        assert not deck_builder.extract_strategy_intents("no enchantment removal")["is_enchantress"]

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


HOLDOUT_SPECS = [
    ("Wilhelt, the Rotcleaver", ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Diregraf Colossus", "Gravecrawler", "Undead Augur", "Plague Belcher", "Carrion Feeder"]),
    ("Krenko, Mob Boss", ["Goblin Chieftain", "Goblin King", "Goblin Warchief", "Goblin Trashmaster", "Impact Tremors", "Skirk Prospector", "Shared Animosity", "Goblin Matron"]),
    ("Korvold, Fae-Cursed King", ["Blood Artist", "Zulaport Cutthroat", "Pitiless Plunderer", "Mayhem Devil", "Bastion of Remembrance", "Syr Konrad, the Grim", "Mirkwood Bats", "Tireless Provisioner"]),
    ("Atraxa, Praetors' Voice", ["Hardened Scales", "Branching Evolution", "Ozolith, the Shattered Spire", "Evolution Sage", "Flux Channeler", "Inexorable Tide", "Tekuthal, Inquiry Dominus", "Inspiring Call"]),
    ("Yuriko, the Tiger's Shadow", ["Changeling Outcast", "Slither Blade", "Triton Shorestalker", "Ornithopter", "Memnite", "Ingenious Infiltrator", "Silver-Fur Master", "Moon-Circuit Hacker"]),
    ("Muldrotha, the Gravetide", ["Spore Frog", "Sakura-Tribe Elder", "Eternal Witness", "Plaguecrafter", "Seal of Primordium", "Kaya's Ghostform", "Syr Konrad, the Grim", "Underrealm Lich"]),
    ("Edgar Markov", ["Stromkirk Captain", "Legion Lieutenant", "Cordial Vampire", "Sanctum Seeker", "Captivating Vampire", "Champion of Dusk", "Indulgent Aristocrat", "Shared Animosity"]),
    ("Chulane, Teller of Tales", ["Shrieking Drake", "Whitemane Lion", "Stonecloaker", "Beast Whisperer", "Soul Warden", "Kor Skyfisher", "Lotus Cobra", "Guardian Project"]),
    ("Nekusar, the Mindrazer", ["Waste Not", "Liliana's Caress", "Megrim", "Underworld Dreams", "Spiteful Visions", "Fate Unraveler", "Windfall", "Whispering Madness"]),
    ("Teysa Karlov", ["Blood Artist", "Zulaport Cutthroat", "Bastion of Remembrance", "Cruel Celebrant", "Elas il-Kor, Sadistic Pilgrim", "Pitiless Plunderer", "Midnight Reaper", "Grim Haruspex"]),
    ("Anje Falkenrath", ["Waste Not", "Liliana's Caress", "Megrim", "Glint-Horn Buccaneer", "Archfiend of Ifnir", "Containment Construct", "Bone Miser", "Fiery Temper"]),
    ("Xyris, the Writhing Storm", ["Impact Tremors", "Witty Roastmaster", "Windfall", "Wheel of Misfortune", "Shared Animosity", "Beastmaster Ascension", "Psychosis Crawler", "Molten Gatekeeper"]),
    ("Prosper, Tome-Bound", ["Marionette Master", "Marionette Apprentice", "Reckless Fireweaver", "Mayhem Devil", "Nadier's Nightblade", "Mirkwood Bats", "Xorn", "Wild-Magic Sorcerer"]),
    ("Winota, Joiner of Forces", ["Blade Historian", "Angrath's Marauders", "General Ferrous Rokiric", "Loyal Apprentice", "Goblin Rabblemaster", "Legion Warboss", "Ornithopter", "Gingerbrute"]),
    ("Feather, the Redeemed", ["Defiant Strike", "Expedite", "Crimson Wisps", "Shelter", "Gods Willing", "Young Pyromancer", "Guttersnipe", "Zada, Hedron Grinder"]),
    ("Yarok, the Desecrated", ["Panharmonicon", "Mulldrifter", "Coiling Oracle", "Risen Reef", "Wood Elves", "Springbloom Druid", "Eternal Witness", "Ravenous Chupacabra"]),
    ("Gishath, Sun's Avatar", ["Regisaur Alpha", "Kinjalli's Caller", "Drover of the Mighty", "Marauding Raptor", "Forerunner of the Empire", "Otepec Huntmaster", "Etali, Primal Storm", "Quartzwood Crasher"]),
    ("Lathril, Blade of the Elves", ["Elvish Archdruid", "Priest of Titania", "Imperious Perfect", "Marwyn, the Nurturer", "Timberwatch Elf", "Ezuri, Renegade Leader", "Shaman of the Pack", "Elvish Warmaster"]),
    ("Arcades, the Strategist", ["Assault Formation", "High Alert", "Rolling Stones", "Axebane Guardian", "Overgrown Battlement", "Wall of Omens", "Wall of Blossoms", "Tetsuko Umezawa, Fugitive"]),
    ("Sythis, Harvest's Hand", ["Enchantress's Presence", "Satyr Enchanter", "Mesa Enchantress", "Setessan Champion", "Eidolon of Blossoms", "Sanctum Weaver", "Destiny Spinner", "Sigil of the Empty Throne"]),
    ("Omnath, Locus of Creation", ["Azusa, Lost but Seeking", "Oracle of Mul Daya", "Ramunap Excavator", "Aesi, Tyrant of Gyre Strait", "Tatyova, Benthic Druid", "Scute Swarm", "Lotus Cobra", "Felidar Retreat"]),
    ("Purphoros, God of the Forge", ["Impact Tremors", "Witty Roastmaster", "Krenko, Mob Boss", "Siege-Gang Commander", "Beetleback Chief", "Pia and Kiran Nalaar", "Torbran, Thane of Red Fell", "Dragon Fodder"]),
    ("Brago, King Eternal", ["Strionic Resonator", "Soulherder", "Teleportation Circle", "Ephemerate", "Cloudshift", "Mulldrifter", "Cloudblazer", "Archaeomancer"]),
    ("Queza, Augur of Agonies", ["Psychosis Crawler", "Peer into the Abyss", "Windfall", "Ominous Seas", "Drogskol Reaver", "Well of Lost Dreams", "Wizard Class", "Notion Thief"]),
]


def _all_deck_cards(deck: dict) -> list[dict]:
    return [c for cards in deck["categories"].values() for c in cards]


def test_holdout_24_commander_gate_and_explicit_requirements():
    """Verify all 24 holdout commanders pass >=2 signature hits (0 zeros), 100/100 legal <$100, and every named requirement."""
    conn = db.get_connection()
    try:
        built: dict[str, dict] = {}
        for cmd_name, sigs in HOLDOUT_SPECS:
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
            assert len(hits) >= 2, f"Holdout {cmd_name} only hit {len(hits)}/{len(sigs)} signature payoffs: {hits}"
            built[cmd_name] = d

        def _names(cmd: str) -> set[str]:
            return _all_deck_names(built[cmd])

        # Teysa Karlov: Blood Artist AND (Zulaport Cutthroat OR Bastion of Remembrance)
        teysa = _names("Teysa Karlov")
        assert "Blood Artist" in teysa and ({"Zulaport Cutthroat", "Bastion of Remembrance"} & teysa), f"Teysa failed: {teysa}"

        # Korvold: >= 2 aristocrats payoffs
        korv = _names("Korvold, Fae-Cursed King")
        assert len({"Blood Artist", "Zulaport Cutthroat", "Pitiless Plunderer", "Mayhem Devil"} & korv) >= 2, f"Korvold failed: {korv}"

        # Atraxa: Hardened Scales AND (Branching Evolution OR Ozolith, the Shattered Spire)
        atraxa = _names("Atraxa, Praetors' Voice")
        assert "Hardened Scales" in atraxa and ({"Branching Evolution", "Ozolith, the Shattered Spire"} & atraxa), f"Atraxa failed: {atraxa}"

        # Nekusar: >= 2 draw-punish/wheel payoffs
        nek = _names("Nekusar, the Mindrazer")
        assert len({"Waste Not", "Liliana's Caress", "Megrim", "Underworld Dreams", "Spiteful Visions", "Fate Unraveler"} & nek) >= 2, f"Nekusar failed: {nek}"

        # Queza: Psychosis Crawler or >= 1 draw-punish payoff
        queza = _names("Queza, Augur of Agonies")
        assert "Psychosis Crawler" in queza or ({"Underworld Dreams", "Fate Unraveler", "Windfall", "Peer into the Abyss"} & queza), f"Queza failed: {queza}"

        # Arcades: (Assault Formation OR High Alert) AND >= 8 defender creatures
        arc = built["Arcades, the Strategist"]
        arc_names = _names("Arcades, the Strategist")
        assert {"Assault Formation", "High Alert"} & arc_names, f"Arcades missed toughness enabler"
        defender_count = sum(
            1 for c in _all_deck_cards(arc)
            if "creature" in (c.get("type_line") or "").lower()
            and ("defender" in [k.lower() for k in (c.get("keywords") or [])] or "defender" in (c.get("oracle_text") or "").lower())
        )
        assert defender_count >= 8, f"Arcades only has {defender_count} defender creatures (expected >= 8)"

        # Edgar Markov: >= 2 vampire lords/payoffs
        edgar = _names("Edgar Markov")
        assert len({"Stromkirk Captain", "Legion Lieutenant", "Cordial Vampire", "Sanctum Seeker", "Captivating Vampire", "Champion of Dusk"} & edgar) >= 2, f"Edgar failed"

        # Gishath: >= 2 dinosaur payoffs AND dinosaur density >= 15
        gish = built["Gishath, Sun's Avatar"]
        gish_names = _names("Gishath, Sun's Avatar")
        assert len({"Regisaur Alpha", "Kinjalli's Caller", "Drover of the Mighty", "Marauding Raptor", "Forerunner of the Empire"} & gish_names) >= 2, f"Gishath failed"
        dino_count = sum(
            1 for c in _all_deck_cards(gish)
            if "creature" in (c.get("type_line") or "").lower()
            and "dinosaur" in [s.lower() for s in (c.get("subtypes") or [])]
        )
        assert dino_count >= 15, f"Gishath only has {dino_count} Dinosaurs (expected >= 15)"

        # Omnath, Locus of Creation: >= 2 landfall staples
        omn = _names("Omnath, Locus of Creation")
        assert len({"Azusa, Lost but Seeking", "Oracle of Mul Daya", "Ramunap Excavator", "Aesi, Tyrant of Gyre Strait", "Tatyova, Benthic Druid", "Scute Swarm"} & omn) >= 2, f"Omnath failed"

        # Chulane: >= 1 bounce enabler AND (Beast Whisperer OR Soul Warden)
        chul = _names("Chulane, Teller of Tales")
        assert ({"Shrieking Drake", "Whitemane Lion", "Stonecloaker"} & chul) and ({"Beast Whisperer", "Soul Warden"} & chul), f"Chulane failed"

        # Yuriko: >= 3 cheap evasive enablers
        yur = _names("Yuriko, the Tiger's Shadow")
        assert len({"Changeling Outcast", "Slither Blade", "Triton Shorestalker", "Ornithopter", "Memnite"} & yur) >= 3, f"Yuriko failed"

        # Winota: Blade Historian OR Angrath's Marauders OR General Ferrous Rokiric
        win = _names("Winota, Joiner of Forces")
        assert {"Blade Historian", "Angrath's Marauders", "General Ferrous Rokiric"} & win, f"Winota failed"
    finally:
        conn.close()


def test_mishra_perturbations_adapt_cleanly():
    """Verify Mishra adapts cleanly across budget tiers, brackets, no_stax, and custom bans."""
    conn = db.get_connection()
    try:
        for budget, bracket, house_rules, custom_bans, cap in [
            ("ultra_budget", 3, ["no_combos"], [], 50.0),
            ("moderate", 3, ["no_combos"], [], 250.0),
            ("budget", 2, [], [], 100.0),
            ("budget", 4, [], [], 100.0),
            ("budget", 3, ["no_combos", "no_stax"], [], 100.0),
            ("budget", 3, ["no_combos"], ["Possibility Storm"], 100.0),
        ]:
            d = deck_builder.build_deck(
                conn=conn,
                commander_name="Mishra, Artificer Prodigy",
                bracket=bracket,
                budget=budget,
                house_rules=house_rules,
                custom_bans=custom_bans,
            )
            _assert_legal_budget_deck(
                d,
                {"U", "B", "R"},
                max_price=cap,
                check_no_combos=("no_combos" in house_rules or bracket <= 2),
            )
            names = _all_deck_names(d)
            if "no_stax" in house_rules or "Possibility Storm" in custom_bans:
                assert "Possibility Storm" not in names
            else:
                assert "Possibility Storm" in names
            assert "Blood Funnel" in names
    finally:
        conn.close()


def test_mishra_systemic_quality_and_no_nonbos():
    """Regression gate for the 7 systemic engine fixes diagnosed from the live Mishra build."""
    conn = db.get_connection()
    try:
        d1 = deck_builder.build_deck(conn=conn, commander_name="Mishra, Artificer Prodigy", bracket=3, budget="budget", house_rules=["no_combos"])
        d2 = deck_builder.build_deck(conn=conn, commander_name="Mishra, Artificer Prodigy", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(d1, {"U", "B", "R"}, max_price=100.0)
        assert d1["decklist_text"] == d2["decklist_text"], "Mishra deck build must be deterministic!"

        names = _all_deck_names(d1)
        assert "Possibility Storm" in names
        assert "Blood Funnel" in names

        for forbidden in (
            "Cephalid Shrine",
            "Vexing Bauble",
            "Oketra's Monument",
            "Vanquisher's Banner",
            "Rise of the Dark Realms",
            "Frost Titan",
            "Amulet of Safekeeping",
            "Shared Animosity",
        ):
            assert forbidden not in names, f"Off-theme/nonbo card '{forbidden}' leaked into Mishra!"

        # Win conditions must contain on-theme artifact finishers, none at 0.0 mechanical/pairwise synergy
        mishra = d1["commander"]
        mv = synergy_engine.compile_card_vector(mishra)
        wc_cards = d1["categories"]["win_con"]
        wc_names = {c["name"] for c in wc_cards}
        assert len({"Kappa Cannoneer", "Cyberdrive Awakener", "Myr Battlesphere"} & wc_names) >= 2, (
            f"Expected >=2 artifact finishers in win_con, got: {sorted(wc_names)}"
        )
        for wc in wc_cards:
            ps, _, _ = synergy_engine.evaluate_pairwise_synergy(synergy_engine.compile_card_vector(wc), mv, is_commander=True)
            _, ms = deck_builder.score_synergy(wc, mishra, set(), "combat", 3, return_breakdown=True)
            assert (ps > 0.0 or ms > 0.0), f"Win-con '{wc['name']}' scored 0.0 pairwise & mechanical synergy with Mishra!"
    finally:
        conn.close()


def test_systemic_engine_fixes_unit_contracts():
    """Verify innate type-line loops, ward/reanimation exclusions, off-color filter, and removal quality."""
    conn = db.get_connection()
    try:
        mishra = db.get_card_by_name(conn, "Mishra, Artificer Prodigy")
        mv = synergy_engine.compile_card_vector(mishra)
        assert "graveyard_fill" not in mv.inputs

        for zero_card in ("Oketra's Monument", "Bontu's Monument", "Vanquisher's Banner", "Frost Titan", "Amulet of Safekeeping", "Rise of the Dark Realms"):
            c = db.get_card_by_name(conn, zero_card)
            ps, _, is_loop = synergy_engine.evaluate_pairwise_synergy(synergy_engine.compile_card_vector(c), mv, is_commander=True)
            assert is_loop is False, f"{zero_card} formed fake closed loop with Mishra!"
            assert ps == 0.0, f"{zero_card} expected 0.0 pairwise with Mishra, got {ps}"

        for valid_tag in ("Blood Funnel", "Planar Chaos", "Nullstone Gargoyle", "Ice Cave", "Void Mirror"):
            c = db.get_card_by_name(conn, valid_tag)
            assert "counters_own_spell" in synergy_engine.compile_card_vector(c).tags, f"{valid_tag} missing counters_own_spell"

        for blocked_tag in ("Cephalid Shrine", "Vexing Bauble", "Counterspell"):
            c = db.get_card_by_name(conn, blocked_tag)
            assert "counters_own_spell" not in synergy_engine.compile_card_vector(c).tags, f"{blocked_tag} falsely tagged counters_own_spell"

        oketra = db.get_card_by_name(conn, "Oketra's Monument")
        assert deck_builder.is_off_color_hosed_card(oketra, {"U", "B", "R"}) is True
        assert deck_builder.is_off_color_hosed_card(oketra, {"W", "U", "B"}) is False
        # Planeshift Familiars (colored) must NOT be excluded in matching color identities
        nightscape = db.get_card_by_name(conn, "Nightscape Familiar")
        assert deck_builder.is_off_color_hosed_card(nightscape, {"U", "B"}) is False
        assert deck_builder.is_off_color_hosed_card(nightscape, {"B", "R"}) is False
        # Generic tribal filter catches Vanquisher's Banner but preserves lands & Roaming Throne
        assert deck_builder.is_generic_tribal_choice_card(db.get_card_by_name(conn, "Vanquisher's Banner")) is True
        assert deck_builder.is_generic_tribal_choice_card(db.get_card_by_name(conn, "Cavern of Souls")) is False
        roaming = db.get_card_by_name(conn, "Roaming Throne")
        if roaming:
            assert deck_builder.is_generic_tribal_choice_card(roaming) is False
        # Free-cast hoser catches Vexing Bauble but preserves opponent-only Lavinia
        assert deck_builder.is_free_cast_counter_hoser(db.get_card_by_name(conn, "Vexing Bauble")) is True
        lavinia = db.get_card_by_name(conn, "Lavinia, Azorius Renegade")
        if lavinia:
            assert deck_builder.is_free_cast_counter_hoser(lavinia) is False
        # Direct graveyard_fill output suppression on Frost Titan & Amulet of Safekeeping (2nd-person ward)
        assert "graveyard_fill" not in synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Frost Titan")).outputs
        assert "graveyard_fill" not in synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Amulet of Safekeeping")).outputs
        # Bare artifact type-line must NOT grant +19.0 mech_total via matched_archetype promotion
        _, bontu_mech = deck_builder.score_synergy(db.get_card_by_name(conn, "Bontu's Monument"), mishra, set(), "combat", 3, return_breakdown=True)
        assert bontu_mech == 0.0, f"Bontu's Monument got mech_total={bontu_mech} purely from artifact type line!"

        # Removal quality: Mishra's removal must omit Murder-tier filler and favor flexible/efficient Grixis options
        d = deck_builder.build_deck(conn=conn, commander_name="Mishra, Artificer Prodigy", bracket=3, budget="budget", house_rules=["no_combos"])
        rem_names = {c["name"] for c in d["categories"]["removal"]}
        assert "Murder" not in rem_names
        assert len({"Bedevil", "Chaos Warp", "Abrade", "Vandalblast", "Terminate"} & rem_names) >= 3, (
            f"Expected >=3 efficient/flexible removal staples, got: {sorted(rem_names)}"
        )
    finally:
        conn.close()


def test_v2_ontology_and_directed_edges():
    """Verify the v2 45-event producer/consumer ontology, directed edges, and anti-false-positive guards."""
    assert len(synergy_engine.ONTOLOGY_EVENTS) >= 40

    conn = db.get_connection()
    try:
        mishra = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Mishra, Artificer Prodigy"))
        pstorm = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Possibility Storm"))
        bfunnel = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Blood Funnel"))
        teysa = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Teysa Karlov"))
        blood_artist = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Blood Artist"))
        korvold = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Korvold, Fae-Cursed King"))
        atraxa = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Atraxa, Praetors' Voice"))
        nekusar = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Nekusar, the Mindrazer"))
        windfall = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Windfall"))
        waste_not = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Waste Not"))
        muldrotha = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Muldrotha, the Gravetide"))
        brago = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Brago, King Eternal"))
        gishath = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Gishath, Sun's Avatar"))
        kinjalli = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Kinjalli's Caller"))

        # Mishra: own_spell_redirected edge connects Possibility Storm and Blood Funnel
        assert "own_spell_redirected" in mishra.consumes
        assert "own_spell_redirected" in pstorm.produces
        assert "own_spell_redirected" in bfunnel.produces
        ps_score, ps_fwd, _, _, _ = synergy_engine.evaluate_directed_edges(pstorm, mishra, is_commander=True)
        assert ps_score > 0.0 and any(ev == "own_spell_redirected" for ev, _ in ps_fwd)
        bf_score, bf_fwd, _, _, _ = synergy_engine.evaluate_directed_edges(bfunnel, mishra, is_commander=True)
        assert bf_score > 0.0 and any(ev == "own_spell_redirected" for ev, _ in bf_fwd)

        # Teysa Karlov: death_trigger_double amplifies creature_dies edges by 1.8x vs non-doubler
        assert "death_trigger_double" in teysa.produces
        teysa_no_double = synergy_engine.CardVector(
            name="Teysa No Double", type_line=teysa.type_line, cmc=teysa.cmc,
            oracle_text=teysa.oracle_text, inputs=dict(teysa.inputs), outputs=dict(teysa.outputs),
            tags=set(teysa.tags), innate_outputs=set(teysa.innate_outputs),
            is_permanent=teysa.is_permanent, is_repeatable=teysa.is_repeatable,
            produces={k: v for k, v in teysa.produces.items() if k != "death_trigger_double"},
            consumes=dict(teysa.consumes), innate_produces=set(teysa.innate_produces),
        )
        # Blood Artist consumes creature_dies (2.0) and death_trigger_double (1.0); use a pure creature_dies producer
        pure_death = synergy_engine.CardVector(
            name="Test Sac Outlet", type_line="Creature — Vampire", cmc=1.0,
            oracle_text="Sacrifice a creature: Scry 1.",
            is_permanent=True, is_repeatable=True,
            produces={"creature_dies": 1.0}, consumes={},
        )
        s_doubled, _, _, _, _ = synergy_engine.evaluate_directed_edges(pure_death, teysa, is_commander=True)
        s_plain, _, _, _, _ = synergy_engine.evaluate_directed_edges(pure_death, teysa_no_double, is_commander=True)
        assert s_doubled > s_plain * 1.75, f"Expected 1.8x death_trigger_double amplification: {s_doubled} vs {s_plain}"
        teysa_ba, _, _, _, _ = synergy_engine.evaluate_directed_edges(blood_artist, teysa, is_commander=True)
        korv_ba, _, _, _, _ = synergy_engine.evaluate_directed_edges(blood_artist, korvold, is_commander=True)
        assert teysa_ba > 0.0 and korv_ba > 0.0

        # Korvold: aristocrats primary, self-counter strictly secondary (never proliferate/counter_amplification)
        assert "creature_dies" in korvold.produces and "creature_dies" in korvold.consumes
        assert korvold.produces.get("counter_placed", 0.0) <= 0.4
        assert "proliferate" not in korvold.consumes and "counter_amplification" not in korvold.consumes

        # Atraxa: proliferate + counter_placed + counter_amplification
        assert "proliferate" in atraxa.produces and "counter_placed" in atraxa.produces
        assert "counter_amplification" in atraxa.consumes

        # Nekusar / Windfall / Whispering Madness / Waste Not: opponent draw & discard complementarity
        assert "card_draw_opponent" in nekusar.produces and "card_draw_opponent" in nekusar.consumes
        assert "card_draw_opponent" in windfall.produces and "card_discard_opponent" in windfall.produces
        assert "card_discard_opponent" in waste_not.consumes
        assert "card_draw_opponent" not in windfall.consumes
        wmad = db.get_card_by_name(conn, "Whispering Madness")
        if wmad:
            wm_v = synergy_engine.compile_card_vector(wmad)
            assert "card_draw_opponent" in wm_v.produces and "card_draw_opponent" not in wm_v.consumes

        # Muldrotha / Brago / Gishath / Kinjalli's Caller
        assert "graveyard_permanent_cast" in muldrotha.produces
        assert "blink_flicker" in brago.produces
        assert "tribal:dinosaur" in gishath.consumes
        assert "tribal:dinosaur" in kinjalli.consumes

        # Plural singularizer (including 3-letter tribes) + non-tribe guard + transformed DFC guard
        assert synergy_engine._singularize_subtype("elves") == "elf"
        assert synergy_engine._singularize_subtype("wolves") == "wolf"
        assert synergy_engine._singularize_subtype("fairies") == "fairy"
        assert synergy_engine._singularize_subtype("cats") == "cat"
        assert synergy_engine._singularize_subtype("rats") == "rat"
        assert synergy_engine._singularize_subtype("dogs") == "dog"
        assert synergy_engine._singularize_subtype("bats") == "bat"
        assert synergy_engine._singularize_subtype("orcs") == "orc"
        assert synergy_engine._singularize_subtype("gods") == "god"
        assert synergy_engine._singularize_subtype("uses") == "uses"
        assert synergy_engine._singularize_subtype("dies") == "dies"

        # Symmetric-event card must NOT self-count when evaluating its own reason before add_card
        lone_sym = synergy_engine.CardVector(
            name="Lone Test Proliferate", type_line="Artifact", cmc=2.0,
            oracle_text="Proliferate.", is_permanent=True, is_repeatable=True,
            produces={"proliferate": 1.0, "counter_placed": 1.0},
            consumes={"proliferate": 1.0, "counter_placed": 1.0},
        )
        lone_cmd = synergy_engine.CardVector(
            name="Plain Cmd", type_line="Legendary Creature", cmc=3.0,
            oracle_text="Vigilance.", is_permanent=True, is_repeatable=False,
        )
        lone_mg = synergy_engine.compute_marginal_graph_gain(
            lone_sym, lone_cmd, {}, {}, role="synergy", has_mech_signal=False,
            deck_prod_counts={}, deck_cons_counts={}, compute_reason=True,
        )
        assert lone_mg["is_orphan"] is True
        assert "producer in this deck" not in lone_mg["reason"]
        assert "consumer in this deck" not in lone_mg["reason"]
        assert "standalone role card" in lone_mg["reason"]
        kird = db.get_card_by_name(conn, "Kird Ape")
        if kird:
            assert "tribal:forest" not in synergy_engine.compile_card_vector(kird).consumes
        bolas = db.get_card_by_name(conn, "Nicol Bolas, the Ravager // Nicol Bolas, the Arisen")
        if bolas:
            assert "blink_flicker" not in synergy_engine.compile_card_vector(bolas).produces

        # Anti-false-positive guards: ALL 4 nonbos & ward triggers score exact 0.0 v2 edge with Mishra
        for bad_name in ("Cephalid Shrine", "Vexing Bauble", "Frost Titan", "Amulet of Safekeeping"):
            bv = synergy_engine.compile_card_vector(db.get_card_by_name(conn, bad_name))
            assert "own_spell_redirected" not in bv.produces, f"{bad_name} falsely produces own_spell_redirected!"
            assert "graveyard_fill" not in bv.produces, f"{bad_name} falsely produces graveyard_fill!"
            s_mish, fwd_m, bwd_m, is_loop, _ = synergy_engine.evaluate_directed_edges(bv, mishra, is_commander=True)
            assert is_loop is False, f"{bad_name} formed fake closed loop with Mishra!"
            assert not any(ev in {"own_spell_redirected", "graveyard_fill"} for ev, _ in fwd_m + bwd_m), (
                f"{bad_name} got redirect/mill edge with Mishra: {fwd_m} / {bwd_m}"
            )
            assert s_mish == 0.0, f"{bad_name} got non-zero v2 edge with Mishra: {s_mish}"

        # None & empty-deck safety contracts
        assert synergy_engine.evaluate_directed_edges(None, mishra)[0] == 0.0
        assert synergy_engine.compute_marginal_graph_gain(None, mishra, None, None)["is_orphan"] is True
        assert synergy_engine.compute_plan_coherence(None, [])["coherence_pct"] == 0.0
        mish_card = db.get_card_by_name(conn, "Mishra, Artificer Prodigy")
        assert synergy_engine.compute_plan_coherence(mish_card, None)["coherence_pct"] == 0.0
        assert synergy_engine.compute_plan_coherence(mish_card, [])["coherence_pct"] == 0.0
    finally:
        conn.close()


def test_v2_plan_coherence_audit_and_determinism():
    """Verify plan-coherence metric, explainable selection_reason, /api/analyze exposure, and determinism."""
    import hybrid_engine

    conn = db.get_connection()
    try:
        for cmd, min_coh, max_orphans in (
            ("Mishra, Artificer Prodigy", 80.0, 13),
            ("Teysa Karlov", 86.0, 9),
            ("Arcades, the Strategist", 74.0, 17),
        ):
            d1 = deck_builder.build_deck(conn=conn, commander_name=cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            d2 = deck_builder.build_deck(conn=conn, commander_name=cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            assert d1["decklist_text"] == d2["decklist_text"], f"{cmd} build was non-deterministic!"
            assert d1["coherence"] == d2["coherence"], f"{cmd} coherence was non-deterministic!"

            coh = d1["coherence"]
            for key in (
                "coherence_pct", "direct_commander_edges_pct", "connected_count",
                "nonland_count", "orphan_count", "orphans", "synergy_coherence_pct",
                "synergy_orphan_count", "synergy_orphans", "primary_plan_events", "event_balance",
            ):
                assert key in coh, f"Missing coherence key {key}"
            assert d1["stats"]["plan_coherence_pct"] == coh["coherence_pct"]
            assert d1["stats"]["orphan_count"] == coh["orphan_count"]
            assert d1["stats"]["synergy_orphan_count"] == coh["synergy_orphan_count"]
            assert coh["coherence_pct"] >= min_coh, f"{cmd} coherence {coh['coherence_pct']}% < {min_coh}%"
            assert coh["orphan_count"] <= max_orphans, f"{cmd} orphans {coh['orphan_count']} > {max_orphans}"

            # Every nonland card in the 99 carries selection_reason, graph_edges, and accurate is_plan_orphan
            orphan_names = set(coh["orphans"])
            for role in ("ramp", "draw", "removal", "win_con", "synergy"):
                for c in d1["categories"][role]:
                    assert isinstance(c.get("selection_reason"), str) and len(c["selection_reason"]) > 10, (
                        f"{cmd} {role} card '{c['name']}' missing selection_reason"
                    )
                    assert isinstance(c.get("graph_edges"), list)
                    assert c.get("is_plan_orphan") is (c["name"] in orphan_names)

            # hybrid_engine.analyze_deck exposes coherence for the Audit tab
            if cmd == "Mishra, Artificer Prodigy":
                _, mainboard, _ = hybrid_engine.parse_decklist_text(d1["decklist_text"], conn)
                analysis = hybrid_engine.analyze_deck(d1["commander"], mainboard, spice=50, conn=conn)
                assert "coherence" in analysis
                assert analysis["coherence"]["nonland_count"] == coh["nonland_count"]
                assert analysis["deck_stats"]["plan_coherence_pct"] == analysis["coherence"]["coherence_pct"]
                assert analysis["deck_stats"]["orphan_count"] == analysis["coherence"]["orphan_count"]
    finally:
        conn.close()


def test_v2_zero_edge_goodstuff_penalized_in_synergy():
    """Verify compute_marginal_graph_gain penalizes zero-edge orphans in synergy slots and respects apply_orphan_penalty."""
    conn = db.get_connection()
    try:
        mishra = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Mishra, Artificer Prodigy"))
        pstorm = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Possibility Storm"))
        grave_titan = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Grave Titan"))

        ps_gain = synergy_engine.compute_marginal_graph_gain(
            pstorm, mishra, {}, {"own_spell_redirected": 2.5}, role="synergy", apply_orphan_penalty=True
        )
        gt_gain = synergy_engine.compute_marginal_graph_gain(
            grave_titan, mishra, {}, {"own_spell_redirected": 2.5}, role="synergy", apply_orphan_penalty=True
        )
        gt_ramp = synergy_engine.compute_marginal_graph_gain(
            grave_titan, mishra, {}, {"own_spell_redirected": 2.5}, role="ramp", apply_orphan_penalty=True
        )
        gt_unpen = synergy_engine.compute_marginal_graph_gain(
            grave_titan, mishra, {}, {"own_spell_redirected": 2.5}, role="synergy", apply_orphan_penalty=False
        )
        assert ps_gain["is_orphan"] is False and ps_gain["marginal_score"] > 0.0
        assert gt_gain["is_orphan"] is True and gt_gain["orphan_drag"] >= 100.0
        assert gt_ramp["orphan_drag"] == 0.0
        assert gt_unpen["orphan_drag"] == 0.0
        assert ps_gain["marginal_score"] > gt_gain["marginal_score"] + 150.0
    finally:
        conn.close()


def test_commander_damage_death_and_triggered_lifegain():
    """Verify generalized commander_damage_death event parsing, producer/consumer edges,
    triggered lifegain output detection (excluding temp-keyword chaff), and Axelrod/Zurgo weaves.
    """
    assert "commander_damage_death" in synergy_engine.ONTOLOGY_EVENTS
    conn = db.get_connection()
    try:
        # Commanders consuming commander_damage_death (incl. Zurgo Helmsmasher first-word self-ref)
        for cname in (
            "Axelrod Gunnarson",
            "Zurgo Helmsmasher",
            "Madame Vastra",
            "Baron Sengir",
            "Garza Zol, Plague Queen",
        ):
            row = db.get_card_by_name(conn, cname)
            assert row is not None, f"Missing card {cname}"
            vec = synergy_engine.compile_card_vector(row)
            assert "commander_damage_death" in vec.consumes, f"{cname} should consume commander_damage_death"
            assert synergy_engine.is_cmd_damage_death_commander(vec) is True

        # Non-matching commanders must NOT consume commander_damage_death
        for cname in ("Teysa Karlov", "Korvold, Fae-Cursed King", "Mishra, Artificer Prodigy"):
            vec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, cname))
            assert "commander_damage_death" not in vec.consumes, f"{cname} should not consume commander_damage_death"
            assert synergy_engine.is_cmd_damage_death_commander(vec) is False

        # True producers across all four enabler classes (deathtouch, lure, dmg-to-creatures, extra combats)
        for ename in (
            "Gorgon's Head",
            "Falthis, Shadowcat Familiar",
            "Archetype of Finality",
            "Death Pits of Rath",
            "The Masamune",
            "Nemesis Mask",
            "Grappling Hook",
            "Waltz of Rage",
            "Chandra's Ignition",
            "Viridian Longbow",
            "Arcbond",
            "Scourge of the Throne",
            "Combat Celebrant",
        ):
            row = db.get_card_by_name(conn, ename)
            assert row is not None, f"Missing enabler {ename}"
            vec = synergy_engine.compile_card_vector(row)
            assert "commander_damage_death" in vec.produces, f"{ename} should produce commander_damage_death"
            assert "payoff_on_cmd_damage_death" in vec.tags, f"{ename} missing payoff_on_cmd_damage_death"

        # Also verify Rune of Mortality, Agent of the Shadow Thieves, Saryth, Ohran Frostfang, Roar of Challenge
        for extra_enabler in (
            "Rune of Mortality",
            "Agent of the Shadow Thieves",
            "Saryth, the Viper's Fang",
            "Ohran Frostfang",
            "Roar of Challenge",
        ):
            row = db.get_card_by_name(conn, extra_enabler)
            if row is not None:
                evec = synergy_engine.compile_card_vector(row)
                assert "commander_damage_death" in evec.produces, f"{extra_enabler} should produce commander_damage_death"

        # False-positive exclusions (player-only Fiendlash; self-only Breaker of Armies)
        for bad_name in ("Fiendlash", "Breaker of Armies"):
            row = db.get_card_by_name(conn, bad_name)
            assert row is not None, f"Missing card {bad_name}"
            vec = synergy_engine.compile_card_vector(row)
            assert "commander_damage_death" not in vec.produces, f"{bad_name} should NOT produce commander_damage_death"

        # Triggered lifegain output helper (excludes keyword-only lifelink & once-per-turn Omnath)
        ax_vec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Axelrod Gunnarson"))
        assert synergy_engine.has_triggered_lifegain_output(ax_vec) is True
        for neg_lg in ("Teysa Karlov", "Atraxa, Praetors' Voice", "Omnath, Locus of Creation"):
            nvec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, neg_lg))
            assert synergy_engine.has_triggered_lifegain_output(nvec) is False, f"{neg_lg} should not trigger lifegain output"
        assert "lifegain" not in deck_builder.detect_commander_archetypes(
            db.get_card_by_name(conn, "Omnath, Locus of Creation")
        )

        # Genuine lifegain payoffs retain tag; temporary combat-keyword draft chaff drops BOTH tag & life_gain consume
        for lg_name in (
            "Marauding Blight-Priest",
            "Well of Lost Dreams",
            "Witch of the Moors",
            "Veinwitch Coven",
            "Starscape Cleric",
        ):
            lvec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, lg_name))
            assert "payoff_on_lifegain" in lvec.tags, f"{lg_name} should carry payoff_on_lifegain"
        for chaff_name in ("Kalastria Nightwatch", "Nirkana Assassin"):
            cvec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, chaff_name))
            assert "payoff_on_lifegain" not in cvec.tags, f"{chaff_name} temp-keyword chaff should NOT carry payoff_on_lifegain"
            assert "life_gain" not in cvec.consumes, f"{chaff_name} temp-keyword chaff should NOT consume life_gain"

        # Primary lifegain commander Shanna consumes life_gain; Sliver Overlord & Hand of Vecna are NOT corrupted by norm_oracle
        shanna = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Shanna, Purifying Blade"))
        assert "life_gain" in shanna.consumes, "Shanna, Purifying Blade should consume life_gain"
        for tr_name, expected_word in (("Sliver Overlord", "sliver"), ("Sliver Queen", "sliver"), ("Hand of Vecna", "hand")):
            row = db.get_card_by_name(conn, tr_name)
            if row is not None:
                tv = synergy_engine.compile_card_vector(row)
                assert expected_word in tv.oracle_text, f"{tr_name} oracle_text lost {expected_word}"
                if tr_name == "Sliver Overlord":
                    assert "tribal:sliver" in tv.produces or "sliver" in tv.tribes

        # Ensure secondary triggered-lifegain redundancy drag respects redundancy_weight=0.0
        zero_mg = synergy_engine.compute_marginal_graph_gain(
            synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Marauding Blight-Priest")),
            ax_vec,
            {"life_gain": 2.0},
            {"life_gain": 10.0},
            role="synergy",
            redundancy_weight=0.0,
        )
        assert zero_mg["redundancy_drag"] == 0.0

        # Directed life_gain edge from Axelrod to Marauding Blight-Priest
        mbp_vec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Marauding Blight-Priest"))
        edge_score, _fwd, bwd, _is_loop, _notes = synergy_engine.evaluate_directed_edges(
            mbp_vec, ax_vec, is_commander=True
        )
        assert edge_score > 0.0 and any(ev == "life_gain" for ev, _w in bwd)

        # Integration: Axelrod Gunnarson ultra_budget / Bracket 2 / no_combos (Ep. 003 regression)
        ax1 = deck_builder.build_deck(
            conn=conn,
            commander_name="Axelrod Gunnarson",
            bracket=2,
            budget="ultra_budget",
            house_rules=["no_combos"],
        )
        ax2 = deck_builder.build_deck(
            conn=conn,
            commander_name="Axelrod Gunnarson",
            bracket=2,
            budget="ultra_budget",
            house_rules=["no_combos"],
        )
        _assert_legal_budget_deck(ax1, set(ax1["commander"]["color_identity"]), max_price=50.0)
        assert ax1["decklist_text"] == ax2["decklist_text"]
        assert ax1["coherence"] == ax2["coherence"]

        ax_names = _all_deck_names(ax1)
        ax_enablers = [
            n for n in ax_names
            if "commander_damage_death" in synergy_engine.compile_card_vector(db.get_card_by_name(conn, n)).produces
        ]
        non_extra_combat = [
            n for n in ax_enablers
            if "additional combat phase" not in (db.get_card_by_name(conn, n).get("oracle_text") or "").lower()
            and "extra combat phase" not in (db.get_card_by_name(conn, n).get("oracle_text") or "").lower()
        ]
        assert len(ax_enablers) >= 3, f"Axelrod ultra_budget only has {len(ax_enablers)} enablers: {ax_enablers}"
        assert len(non_extra_combat) >= 2, f"Axelrod ultra_budget needs non-extra-combat enablers: {ax_enablers}"
        assert ax1["coherence"]["event_balance"]["life_gain"]["consumers"] >= 2, (
            f"Axelrod life_gain consumers too low: {ax1['coherence']['event_balance'].get('life_gain')}"
        )

        # Integration: Zurgo Helmsmasher budget / Bracket 3 / no_combos
        zurgo = deck_builder.build_deck(
            conn=conn,
            commander_name="Zurgo Helmsmasher",
            bracket=3,
            budget="budget",
            house_rules=["no_combos"],
        )
        _assert_legal_budget_deck(zurgo, set(zurgo["commander"]["color_identity"]), max_price=100.0)
        z_enablers = [
            n for n in _all_deck_names(zurgo)
            if "commander_damage_death" in synergy_engine.compile_card_vector(db.get_card_by_name(conn, n)).produces
        ]
        assert len(z_enablers) >= 2, f"Zurgo budget only has {len(z_enablers)} enablers: {z_enablers}"
    finally:
        conn.close()


def test_topdeck_saboteur_and_archetype_coverage():
    """Verify topdeck_library_manip and combat_damage_to_player (saboteur) ontology events,
    strict near-miss exclusions, thin ultra_budget floor sizing, and archetype floor expansion.
    """
    assert len(synergy_engine.ONTOLOGY_EVENTS) == 52
    assert "topdeck_library_manip" in synergy_engine.ONTOLOGY_EVENTS
    assert "combat_damage_to_player" in synergy_engine.ONTOLOGY_EVENTS

    # Thin-pool ultra_budget floors must be smaller than impossible 4-5 floors
    for thin_arch in ("draw_punish_wheels", "mass_reanimation", "spell_redirect_search", "hellbent_madness"):
        assert thin_arch in deck_builder.ARCHETYPE_FLOOR_MIN_UB
        assert deck_builder.ARCHETYPE_FLOOR_MIN_UB[thin_arch] <= 3

    conn = db.get_connection()
    try:
        # 1. topdeck_library_manip producers & consumers
        for en in ("Brainstorm", "Scroll Rack", "Crystal Ball", "Opt", "Soothsaying"):
            row = db.get_card_by_name(conn, en)
            assert row is not None, f"Missing {en}"
            vec = synergy_engine.compile_card_vector(row)
            assert "topdeck_library_manip" in vec.produces, f"{en} should produce topdeck_library_manip"
            assert "topdeck_enabler" in vec.tags, f"{en} missing topdeck_enabler tag"

        for con in ("Eladamri, Korvecdal", "Future Sight", "Bolas's Citadel", "Galea, Kindler of Hope", "Sigarda, Font of Blessings"):
            row = db.get_card_by_name(conn, con)
            assert row is not None, f"Missing {con}"
            vec = synergy_engine.compile_card_vector(row)
            assert "topdeck_library_manip" in vec.consumes, f"{con} should consume topdeck_library_manip"
            assert synergy_engine.is_topdeck_commander(vec) is True

        # Near-miss exclusions for topdeck_library_manip (dig/shuffle/tutor/tuck-removal/draw-2 != topdeck manipulation)
        for neg_td in (
            "Winota, Joiner of Forces",
            "Evolving Wilds",
            "Rampant Growth",
            "Memory Lapse",
            "Submerge",
            "Time Ebb",
            "Temporal Spring",
            "Anticipate",
            "Augur of Bolas",
            "Oath of Nissa",
            "Minn, Wily Illusionist",
            "Jolrael, Mwonvuli Recluse",
            "Alandra, Sky Dreamer",
        ):
            row = db.get_card_by_name(conn, neg_td)
            assert row is not None, f"Missing {neg_td}"
            vec = synergy_engine.compile_card_vector(row)
            assert "topdeck_library_manip" not in vec.produces, f"{neg_td} should NOT produce topdeck_library_manip"
            assert "topdeck_library_manip" not in vec.consumes, f"{neg_td} should NOT consume topdeck_library_manip"
        assert "topdeck_library_manip" not in deck_builder.detect_commander_archetypes(
            db.get_card_by_name(conn, "Winota, Joiner of Forces")
        )
        assert "topdeck_library_manip" not in deck_builder.detect_commander_archetypes(
            db.get_card_by_name(conn, "Minn, Wily Illusionist")
        )

        # 2. combat_damage_to_player (saboteur): commander triggers consume; connection enablers produce
        for sab in ("Drana, Liberator of Malakir", "Tinybones, the Pickpocket", "Gishath, Sun's Avatar", "Yuriko, the Tiger's Shadow", "Edric, Spymaster of Trest"):
            row = db.get_card_by_name(conn, sab)
            assert row is not None, f"Missing {sab}"
            vec = synergy_engine.compile_card_vector(row)
            assert "combat_damage_to_player" in vec.consumes, f"{sab} should consume combat_damage_to_player"
            assert synergy_engine.is_saboteur_commander(vec) is True

        for en in (
            "Whispersilk Cloak",
            "Trailblazer's Boots",
            "Aqueous Form",
            "Fireshrieker",
            "Duelist's Heritage",
            "Flaming Fist",
            "Silverblade Paladin",
            "Unquestioned Authority",
            "Gryff's Boon",
            "Angelic Destiny",
            "Combat Celebrant",
            "Dictate of the Twin Gods",
        ):
            row = db.get_card_by_name(conn, en)
            assert row is not None, f"Missing {en}"
            vec = synergy_engine.compile_card_vector(row)
            assert "combat_damage_to_player" in vec.produces, f"{en} should produce combat_damage_to_player"
            assert "payoff_on_saboteur" in vec.tags, f"{en} missing payoff_on_saboteur tag"

        # CRITICAL near-miss exclusion: standalone self-only evasion creatures must NOT produce combat_damage_to_player
        for self_ev in ("Slither Blade", "Baleful Strix", "Triton Shorestalker", "Changeling Outcast"):
            row = db.get_card_by_name(conn, self_ev)
            assert row is not None, f"Missing {self_ev}"
            vec = synergy_engine.compile_card_vector(row)
            assert "combat_damage_to_player" not in vec.produces, f"{self_ev} self-only evasion should NOT produce combat_damage_to_player"

        # 3. Expanded archetype mappings (Yarok must NOT false-trigger artifact_matters)
        assert "equipment_voltron" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Bruenor Battlehammer"))
        assert "spellslinger" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Talrand, Sky Summoner"))
        assert "spellslinger" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Balmor, Battlemage Captain"))
        assert "artifact_matters" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Jhoira, Weatherlight Captain"))
        assert "artifact_matters" not in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Yarok, the Desecrated"))
        assert "topdeck_library_manip" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Eladamri, Korvecdal"))
        assert "combat_damage_to_player" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Drana, Liberator of Malakir"))

        # 4. Reference sanity checks (Mishra, Akuta, Axelrod unchanged)
        assert deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Mishra, Artificer Prodigy")) == {"spell_redirect_search"}
        assert deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Akuta, Born of Ash")) == {"discard_payoff", "hand_size"}
        assert deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Axelrod Gunnarson")) == {"commander_damage_death", "death_triggers"}

        # 5. Live integration weaves: one topdeck commander + one saboteur commander
        elad1 = deck_builder.build_deck(conn=conn, commander_name="Eladamri, Korvecdal", bracket=3, budget="budget", house_rules=["no_combos"])
        elad2 = deck_builder.build_deck(conn=conn, commander_name="Eladamri, Korvecdal", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(elad1, set(elad1["commander"]["color_identity"]), max_price=100.0)
        assert elad1["decklist_text"] == elad2["decklist_text"]
        assert elad1["coherence"]["event_balance"]["topdeck_library_manip"]["producers"] >= 5

        drana1 = deck_builder.build_deck(conn=conn, commander_name="Drana, Liberator of Malakir", bracket=3, budget="budget", house_rules=["no_combos"])
        drana2 = deck_builder.build_deck(conn=conn, commander_name="Drana, Liberator of Malakir", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(drana1, set(drana1["commander"]["color_identity"]), max_price=100.0)
        assert drana1["decklist_text"] == drana2["decklist_text"]
        assert drana1["coherence"]["event_balance"]["combat_damage_to_player"]["producers"] >= 5

        # 6. Thin-pool ultra_budget floor path exercises ARCHETYPE_FLOOR_MIN_UB cleanly
        nek_ub = deck_builder.build_deck(conn=conn, commander_name="Nekusar, the Mindrazer", bracket=2, budget="ultra_budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(nek_ub, set(nek_ub["commander"]["color_identity"]), max_price=50.0)
    finally:
        conn.close()


def test_copy_clone_tymna_aura_and_vanilla_honesty():
    """Verify copy_clone_effects (with exclusions), Tymna saboteur consumer wording,
    Bruna/Light-Paws Aura density & coherence, and honest vanilla/zero-event metadata.
    """
    assert "copy_clone_effects" in synergy_engine.ONTOLOGY_EVENTS
    conn = db.get_connection()
    try:
        # 1. copy_clone_effects producers & consumers
        for cp in ("Clone", "Spark Double", "Sakashima of a Thousand Faces", "Esix, Fractal Bloom", "Riku of Two Reflections", "Orvar, the All-Form", "Rite of Replication", "Twinflame", "Lithoform Engine"):
            row = db.get_card_by_name(conn, cp)
            assert row is not None, f"Missing {cp}"
            vec = synergy_engine.compile_card_vector(row)
            assert "copy_clone_effects" in vec.produces, f"{cp} should produce copy_clone_effects"
            assert "copy_clone_producer" in vec.tags

        for cc in ("Sakashima of a Thousand Faces", "Veyran, Voice of Duality"):
            vec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, cc))
            assert "copy_clone_effects" in vec.consumes, f"{cc} should consume copy_clone_effects"

        # Exclusions: copy-ability-only cards, pure opponent-control theft, and synthetic bypass tests
        for bad in ("Rings of Brighthearth", "Illusionist's Bracers", "Gogo, Master of Mimicry", "Strionic Resonator", "Agent of Treachery", "Control Magic"):
            row = db.get_card_by_name(conn, bad)
            assert row is not None, f"Missing {bad}"
            vec = synergy_engine.compile_card_vector(row)
            assert "copy_clone_effects" not in vec.produces, f"{bad} should NOT produce copy_clone_effects"

        # Non-vacuous opponent-copy theft exclusion (matches copy_clone_producer regex before guard)
        synth_theft = {
            "name": "Synthetic Theft Clone",
            "type_line": "Instant",
            "cmc": 3.0,
            "oracle_text": "Create a token that's a copy of target nonlegendary creature an opponent controls.",
            "subtypes": [],
            "keywords": [],
        }
        assert "copy_clone_effects" not in synergy_engine.compile_card_vector(synth_theft).produces

        # Non-Aura exclusion & negative Aura exclusion from equipment_attach
        for bad_aura in ("Pacifism", "Darksteel Mutation", "Wild Growth", "Curse of Opulence"):
            arow = db.get_card_by_name(conn, bad_aura)
            if arow is not None:
                assert synergy_engine.is_positive_aura(arow) is False, f"{bad_aura} should NOT be a positive Voltron Aura"
                assert "equipment_attach" not in synergy_engine.compile_card_vector(arow).produces

        # Generic token doublers must NOT be tagged as copy/clone payoffs
        for td in ("Parallel Lives", "Anointed Procession"):
            trow = db.get_card_by_name(conn, td)
            if trow is not None:
                assert "payoff_on_copy_clone" not in synergy_engine.compile_card_vector(trow).tags

        # 2. Tymna the Weaver saboteur consumer wording
        tymna_row = db.get_card_by_name(conn, "Tymna the Weaver")
        tymna_vec = synergy_engine.compile_card_vector(tymna_row)
        assert "combat_damage_to_player" in tymna_vec.consumes
        assert synergy_engine.is_saboteur_commander(tymna_vec) is True
        assert "combat_damage_to_player" in deck_builder.detect_commander_archetypes(tymna_row, cmd_vec=tymna_vec)

        tymna_deck = deck_builder.build_deck(conn=conn, commander_name="Tymna the Weaver", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(tymna_deck, set(tymna_deck["commander"]["color_identity"]), max_price=100.0)
        assert tymna_deck["coherence"]["event_balance"]["combat_damage_to_player"]["producers"] >= 5

        # 3. Bruna & Light-Paws Aura density, pure aura_voltron (no false equipment_voltron), and high coherence
        for aura_cmd in ("Bruna, Light of Alabaster", "Light-Paws, Emperor's Voice"):
            a_row = db.get_card_by_name(conn, aura_cmd)
            a_arch = deck_builder.detect_commander_archetypes(a_row)
            assert "aura_voltron" in a_arch, f"{aura_cmd} missing aura_voltron"
            assert "equipment_voltron" not in a_arch, f"{aura_cmd} should not false-trigger equipment_voltron"
            a_deck = deck_builder.build_deck(conn=conn, commander_name=aura_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            _assert_legal_budget_deck(a_deck, set(a_deck["commander"]["color_identity"]), max_price=100.0)
            aura_count = sum(1 for c in _all_deck_cards(a_deck) if synergy_engine.is_positive_aura(c))
            assert aura_count >= 14, f"{aura_cmd} only has {aura_count} positive Auras (expected >= 14)"
            assert a_deck["coherence"]["coherence_pct"] >= 60.0, f"{aura_cmd} coherence too low: {a_deck['coherence']['coherence_pct']}%"

        # 4. Copy/clone live build (Esix & Sakashima)
        for copy_cmd in ("Esix, Fractal Bloom", "Sakashima of a Thousand Faces"):
            c_deck = deck_builder.build_deck(conn=conn, commander_name=copy_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            _assert_legal_budget_deck(c_deck, set(c_deck["commander"]["color_identity"]), max_price=100.0)
            assert c_deck["coherence"]["event_balance"]["copy_clone_effects"]["producers"] >= 5

        # 5. Vanilla & unmodeled commander UI honesty (Isamaru, Lady Orca, Marvin)
        for van_cmd in ("Isamaru, Hound of Konda", "Lady Orca"):
            v_deck = deck_builder.build_deck(conn=conn, commander_name=van_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            assert v_deck["coherence"]["coherence_status"] == "vanilla_generic"
            assert v_deck["coherence"]["is_generic_commander"] is True
            assert "Commander-specific triggered abilities" not in v_deck["win_con_execution"]
            assert "no commander-specific triggered abilities" in v_deck["win_con_execution"].lower()
        unmodeled_deck = deck_builder.build_deck(conn=conn, commander_name="Marvin, Murderous Mimic", bracket=3, budget="budget", house_rules=["no_combos"])
        assert unmodeled_deck["coherence"]["coherence_status"] == "unmodeled_commander"
        assert unmodeled_deck["coherence"]["is_generic_commander"] is True
        assert "niche/unmodeled mechanics" in unmodeled_deck["engine_dossier"]["catalyst"].lower()
    finally:
        conn.close()


def test_esix_saboteur_experience_and_partial_balance():
    """Verify the 4-track general pass:
    1) Token-replacement consumers ('would create ... tokens'), excluding self-upgrade 'instead create' spells.
    2) Saboteur body density floor (>= 24 creatures) for combat_damage_to_player without regressing Grenzo.
    3) experience_counters ontology event + targeted-death pattern ('when that creature dies this turn');
       Atraxa (proliferate-only) must NOT classify as an experience commander.
    4) Archetype-level balance: reanimation+death fodder floor (Meren/Jarad), spell-copy/conspire token-spell
       & copy-consumer floors (Wort/Kalamax), draw-trigger token draw floor + self-return-on-death exclusion (Locust God/Alandra).
    """
    assert "experience_counters" in synergy_engine.ONTOLOGY_EVENTS
    conn = db.get_connection()
    try:
        # Track 1: Token-replacement consumers
        for tok_repl in (
            "Esix, Fractal Bloom",
            "Doubling Season",
            "Anointed Procession",
            "Parallel Lives",
            "Xorn",
            "Academy Manufactor",
            "Worldwalker Helm",
            "Jinnie Fay, Jetmir's Second",
            "Jolene, the Plunder Queen",
            "Moonlit Meditation",
            "Mirrormind Crown",
            "Fisher's Talent",
            "Divine Visitation",
            "Queen Allenal of Ruadach",
            "Stridehangar Automaton",
            "Ojer Taq, Deepest Foundation",
        ):
            row = db.get_card_by_name(conn, tok_repl)
            assert row is not None, f"Missing {tok_repl}"
            vec = synergy_engine.compile_card_vector(row)
            assert "token_created" in vec.consumes, f"{tok_repl} should consume token_created"

        for non_repl in ("The Final Days", "Mr. House, President and CEO"):
            row = db.get_card_by_name(conn, non_repl)
            assert row is not None, f"Missing {non_repl}"
            vec = synergy_engine.compile_card_vector(row)
            assert "token_created" not in vec.consumes, f"{non_repl} should NOT consume token_created"

        esix_deck = deck_builder.build_deck(conn=conn, commander_name="Esix, Fractal Bloom", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(esix_deck, set(esix_deck["commander"]["color_identity"]), max_price=100.0)
        assert esix_deck["coherence"]["direct_commander_edges_pct"] >= 20.0
        assert esix_deck["coherence"]["coherence_pct"] >= 65.0
        assert esix_deck["coherence"]["event_balance"]["copy_clone_effects"]["producers"] >= 10

        # Track 2: Saboteur body density (Tymna & Drana curve out bodies; Grenzo unaffected)
        for sab_cmd, min_cr, max_eq in (
            ("Tymna the Weaver", 24, 14),
            ("Drana, Liberator of Malakir", 24, 15),
            ("Grenzo, Havoc Raiser", 35, 5),
        ):
            s_deck = deck_builder.build_deck(conn=conn, commander_name=sab_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            _assert_legal_budget_deck(s_deck, set(s_deck["commander"]["color_identity"]), max_price=100.0)
            cards = _all_deck_cards(s_deck)
            cr_cnt = sum(1 for c in cards if "creature" in (c.get("type_line") or "").lower())
            eq_cnt = sum(1 for c in cards if "equipment" in (c.get("type_line") or "").lower())
            assert cr_cnt >= min_cr, f"{sab_cmd} creature count {cr_cnt} < {min_cr}"
            assert eq_cnt <= max_eq, f"{sab_cmd} equipment count {eq_cnt} > {max_eq}"

        # Track 3: experience_counters (including Meren, which officially uses experience counters!)
        for exp_cmd in (
            "Kelsien, the Plague",
            "Meren of Clan Nel Toth",
            "Ezuri, Claw of Progress",
            "Daxos the Returned",
            "Kalemne, Disciple of Iroas",
            "Mizzix of the Izmagnus",
            "Otharri, Suns' Glory",
            "Minthara, Merciless Soul",
        ):
            row = db.get_card_by_name(conn, exp_cmd)
            assert row is not None, f"Missing {exp_cmd}"
            vec = synergy_engine.compile_card_vector(row)
            assert "experience_counters" in vec.produces, f"{exp_cmd} should produce experience_counters"
            assert "experience_counters" in vec.consumes, f"{exp_cmd} should consume experience_counters"
            assert synergy_engine.is_experience_commander(vec) is True

        # Proliferate-only & counter-doubler cards must NOT be classified as experience commanders
        for non_exp_cmd, expected_p in (
            ("Atraxa, Praetors' Voice", 1.0),
            ("Vorinclex, Monstrous Raider", 1.2),
            ("Lae'zel, Vlaakith's Champion", 1.2),
        ):
            ne_row = db.get_card_by_name(conn, non_exp_cmd)
            ne_vec = synergy_engine.compile_card_vector(ne_row)
            assert synergy_engine.is_experience_commander(ne_vec) is False
            assert ne_vec.produces.get("experience_counters", 0.0) >= expected_p
            assert "experience_counters" not in ne_vec.consumes
            assert "experience_counters" not in deck_builder.detect_commander_archetypes(ne_row, cmd_vec=ne_vec)

        # Bare 'when that creature dies this turn' without damage dealt must NOT trigger commander_damage_death
        for non_dmg_death in ("Together Forever", "Reincarnation", "Blessed Defiance", "Grim Javelineer", "Scarblade's Malice"):
            nd_row = db.get_card_by_name(conn, non_dmg_death)
            if nd_row is not None:
                assert "commander_damage_death" not in synergy_engine.compile_card_vector(nd_row).consumes, (
                    f"{non_dmg_death} should NOT consume commander_damage_death"
                )

        # Non-tap-ping experience commanders must NOT pull Kelsien-only tap-ping/deathtouch staples or dead Deepglow Skate
        for non_ping_exp in ("Minthara, Merciless Soul", "Daxos the Returned", "Kalemne, Disciple of Iroas", "Meren of Clan Nel Toth"):
            np_deck = deck_builder.build_deck(conn=conn, commander_name=non_ping_exp, bracket=3, budget="budget", house_rules=["no_combos"])
            np_names = _all_deck_names(np_deck)
            for forbidden in ("Thornbite Staff", "Basilisk Collar", "Gorgon's Head", "Gorgon Flail", "Deepglow Skate"):
                assert forbidden not in np_names, f"{non_ping_exp} leaked tap-ping/dead staple {forbidden}"

        kelsien_deck = deck_builder.build_deck(conn=conn, commander_name="Kelsien, the Plague", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(kelsien_deck, set(kelsien_deck["commander"]["color_identity"]), max_price=100.0)
        assert kelsien_deck["coherence"]["coherence_status"] == "normal"
        assert kelsien_deck["coherence"]["coherence_pct"] >= 60.0
        assert kelsien_deck["coherence"]["event_balance"]["experience_counters"]["producers"] >= 4

        # Track 4A: Reanimation + death-trigger fodder balance (Meren + unseen Jarad)
        for reanim_cmd in ("Meren of Clan Nel Toth", "Jarad, Golgari Lich Lord"):
            r_deck = deck_builder.build_deck(conn=conn, commander_name=reanim_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            _assert_legal_budget_deck(r_deck, set(r_deck["commander"]["color_identity"]), max_price=100.0)
            assert r_deck["coherence"]["event_balance"]["sacrifice_fodder"]["producers"] >= 10

        # Track 4B: Spell-copy / conspire token-spell + copy-consumer balance (Wort ultra_budget + Kalamax budget)
        wort_deck = deck_builder.build_deck(conn=conn, commander_name="Wort, the Raidmother", bracket=3, budget="ultra_budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(wort_deck, set(wort_deck["commander"]["color_identity"]), max_price=50.0)
        wort_arch = deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "Wort, the Raidmother"))
        assert "copy_clone_effects" in wort_arch
        assert wort_deck["coherence"]["event_balance"]["token_created"]["producers"] >= 12
        wort_tok_spells = [
            c["name"] for c in _all_deck_cards(wort_deck)
            if any(t in (c.get("type_line") or "").lower() for t in ("instant", "sorcery"))
            and "token_created" in synergy_engine.compile_card_vector(c).produces
        ]
        assert len(wort_tok_spells) >= 6, f"Wort token spells {len(wort_tok_spells)} < 6: {wort_tok_spells}"
        assert wort_deck["coherence"]["event_balance"]["copy_clone_effects"]["consumers"] >= 1

        # Creature-clone / non-instant-sorcery conspire commanders must NOT pull off-theme vanilla token sorceries
        for non_sp_copy in ("Rassilon, the War President", "Jaxis, the Troublemaker"):
            nc_row = db.get_card_by_name(conn, non_sp_copy)
            if nc_row is not None:
                nc_deck = deck_builder.build_deck(conn=conn, commander_name=non_sp_copy, bracket=3, budget="budget", house_rules=["no_combos"])
                nc_names = _all_deck_names(nc_deck)
                for bad_tok in ("Krenko's Command", "Dragon Fodder", "Hordeling Outburst", "Saproling Migration"):
                    assert bad_tok not in nc_names, f"{non_sp_copy} leaked vanilla token spell {bad_tok}"

        kalamax_deck = deck_builder.build_deck(conn=conn, commander_name="Kalamax, the Stormsire", bracket=3, budget="budget", house_rules=["no_combos"])
        _assert_legal_budget_deck(kalamax_deck, set(kalamax_deck["commander"]["color_identity"]), max_price=100.0)
        assert kalamax_deck["coherence"]["event_balance"]["copy_clone_effects"]["consumers"] >= 2

        # Track 4C: Self-return-on-death Gods excluded from death_triggers (including modern 'this creature' wording)
        for god_cmd in ("The Locust God", "The Scarab God"):
            g_arch = deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, god_cmd))
            assert "death_triggers" not in g_arch, f"{god_cmd} should NOT false-trigger death_triggers"
        assert "death_triggers" in deck_builder.detect_commander_archetypes(db.get_card_by_name(conn, "The Scorpion God"))
        synth_god = {
            "name": "Synthetic Returning God",
            "type_line": "Legendary Creature — God",
            "cmc": 5.0,
            "oracle_text": "Whenever you draw a card, create a 1/1 blue Insect token.\nWhen this creature dies, return it to its owner's hand at the beginning of the next end step.",
            "subtypes": ["God"],
            "keywords": [],
        }
        assert "death_triggers" not in deck_builder.detect_commander_archetypes(synth_god)
        # Non-draw 'Wheel of' cards must NOT get the Track 4C draw/wheel bonus
        locust_row = db.get_card_by_name(conn, "The Locust God")
        locust_vec = synergy_engine.compile_card_vector(locust_row)
        locust_arch = deck_builder.detect_commander_archetypes(locust_row, cmd_vec=locust_vec)
        wot_row = db.get_card_by_name(conn, "Wheel of Torture")
        if wot_row is not None:
            wot_score = deck_builder.score_synergy(
                wot_row, locust_row, set(), "combat", 3, cmd_vec=locust_vec, archetypes=locust_arch
            )
            assert wot_score < 20.0, f"Wheel of Torture got inflated score {wot_score}"

        for draw_cmd in ("The Locust God", "Alandra, Sky Dreamer"):
            d_deck = deck_builder.build_deck(conn=conn, commander_name=draw_cmd, bracket=3, budget="budget", house_rules=["no_combos"])
            _assert_legal_budget_deck(d_deck, set(d_deck["commander"]["color_identity"]), max_price=100.0)
            assert d_deck["coherence"]["event_balance"]["card_draw_self"]["producers"] >= 20

        # Cleanup pass assertions: ETB-damage & Skullclamp consume token_created; Wort conspire consumes
        # instant_sorcery_cast; Locust God suppresses fake sac loops; Tymna prefers budget evasive bodies.
        for tok_pay in ("Impact Tremors", "Witty Roastmaster", "Molten Gatekeeper", "Skullclamp"):
            t_vec = synergy_engine.compile_card_vector(db.get_card_by_name(conn, tok_pay))
            assert "token_created" in t_vec.consumes, f"{tok_pay} should consume token_created"
        assert "token_created" not in synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Soul Warden")).consumes

        wort_chk = deck_builder.build_deck(conn=conn, commander_name="Wort, the Raidmother", bracket=3, budget="ultra_budget", house_rules=["no_combos"])
        assert "instant_sorcery_cast" in synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Wort, the Raidmother")).consumes
        assert wort_chk["coherence"]["direct_commander_edges_pct"] >= 50.0
        assert wort_chk["coherence"]["coherence_pct"] >= 80.0

        lg_chk = deck_builder.build_deck(conn=conn, commander_name="The Locust God", bracket=3, budget="budget", house_rules=["no_combos"])
        lg_names = _all_deck_names(lg_chk)
        assert {"Impact Tremors", "Witty Roastmaster", "Molten Gatekeeper"}.issubset(lg_names)
        assert lg_chk["coherence"]["event_balance"]["token_created"]["consumers"] >= 3
        assert lg_chk["coherence"]["event_balance"]["sacrifice_fodder"]["consumers"] <= 10
        ca_edges = synergy_engine.evaluate_directed_edges(
            synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Carnage Altar")),
            locust_vec,
            is_commander=True,
        )
        assert "sacrifice_outlet" not in {e for e, _ in ca_edges[1]}
        assert "sacrifice_fodder" not in {e for e, _ in ca_edges[2]}

        # Subtype death-trigger draw-token commander (Minn) must NOT lose sacrifice edges
        minn_row = db.get_card_by_name(conn, "Minn, Wily Illusionist")
        if minn_row is not None:
            minn_edges = synergy_engine.evaluate_directed_edges(
                synergy_engine.compile_card_vector(db.get_card_by_name(conn, "Ashnod's Altar")),
                synergy_engine.compile_card_vector(minn_row),
                is_commander=True,
            )
            assert "sacrifice_fodder" in {e for e, _ in minn_edges[2]}

        # Non-creature artifact-token commanders (Prosper) must NOT get creature-only ETB/Skullclamp token_created edges
        prosper_row = db.get_card_by_name(conn, "Prosper, Tome-Bound")
        if prosper_row is not None:
            p_vec = synergy_engine.compile_card_vector(prosper_row)
            for cr_only in ("Impact Tremors", "Skullclamp"):
                p_edges = synergy_engine.evaluate_directed_edges(
                    synergy_engine.compile_card_vector(db.get_card_by_name(conn, cr_only)),
                    p_vec,
                    is_commander=True,
                )
                assert "token_created" not in {e for e, _ in p_edges[2]}, f"Prosper leaked token_created edge to {cr_only}"

        # Damage-dealing sac finishers (Goblin Bombardment) must NOT be nuked by the pure sac-outlet penalty
        gb_row = db.get_card_by_name(conn, "Goblin Bombardment")
        if gb_row is not None:
            gb_score = deck_builder.score_synergy(gb_row, locust_row, set(), "combat", 3, cmd_vec=locust_vec, archetypes=locust_arch)
            assert gb_score >= 0.0, f"Goblin Bombardment wrongly penalized: {gb_score}"

        # Recursive non-legendary fodder & Auras must NOT lose death/sacrifice triggers
        ec_row = db.get_card_by_name(conn, "Endless Cockroaches")
        if ec_row is not None:
            assert "sacrifice_outlet" in synergy_engine.compile_card_vector(ec_row).consumes
        ad_row = db.get_card_by_name(conn, "Angelic Destiny")
        if ad_row is not None:
            assert "dies" in synergy_engine.strip_self_return_death_clauses(ad_row["oracle_text"]).lower()

        tymna_chk = deck_builder.build_deck(conn=conn, commander_name="Tymna the Weaver", bracket=3, budget="budget", house_rules=["no_combos"])
        assert tymna_chk["stats"]["total_price"] <= 85.0
        tymna_cr = sum(1 for c in _all_deck_cards(tymna_chk) if "creature" in (c.get("type_line") or "").lower())
        assert tymna_cr >= 24
    finally:
        conn.close()


def test_legendary_historic_and_dec14_brackets():
    """Verify Part 1 (legendary_historic_matters event & >=25 legendary density floor)
    and Part 2 (Dec 14, 2026 Commander Brackets Beta: 59 GCs, 12 PFM, no tutor-count gate,
    MLD barred B1-B4, B1-B3 extra-turn <=1, Griselbrand & Sylvan Primordial legal as GCs).
    """
    import json

    assert "legendary_historic_matters" in synergy_engine.ONTOLOGY_EVENTS
    assert len(deck_builder.GAME_CHANGERS_59) == 59
    assert len(deck_builder.PERMANENT_FAST_MANA_12) == 12
    assert "sol ring" not in deck_builder.PERMANENT_FAST_MANA_12
    assert "invoke prejudice" not in deck_builder.GAME_CHANGERS_59
    for added in (
        "griselbrand", "sylvan primordial", "entomb", "demonic consultation",
        "tainted pact", "displacer kitten", "mana drain", "mox opal",
        "mox amber", "gemstone caverns",
        "fierce guardianship", "force of will", "glacial chasm",
        "grand arbiter augustin iv", "narset, parter of veils", "notion thief",
        "orcish bowmasters", "tergrid, god of fright", "the tabernacle at pendrell vale",
    ):
        assert added in deck_builder.GAME_CHANGERS_59, f"Missing Dec 14 GC: {added}"
    for removed in (
        "biorhythm", "coalition victory", "consecrated sphinx", "panoptic mirror",
        "elesh norn, grand cenobite", "fall of the thran", "knowledge pool",
        "stasis", "static orb", "torpor orb", "winter orb", "winter moon",
    ):
        assert removed not in deck_builder.GAME_CHANGERS_59, f"Removed/non-GC still listed: {removed}"

    # Python <-> JS exact parity for GAME_CHANGERS (59), PERMANENT_FAST_MANA (12), and LAND_DENIAL_NAMES
    import re as _re
    cfp_js = (REPO_ROOT / "web" / "src" / "utils" / "cfpRules.js").read_text(encoding="utf-8")
    def _js_set(const_name: str) -> set[str]:
        m = _re.search(rf"const {const_name}\s*=\s*new Set\(\[(.*?)\]\);", cfp_js, _re.S)
        if not m:
            m = _re.search(rf"export const {const_name}\s*=\s*new Set\(\[(.*?)\]\);", cfp_js, _re.S)
        assert m, f"Missing {const_name} in cfpRules.js"
        return {s for s in _re.findall(r'"([^"]+)"', m.group(1))}

    js_pfm = _js_set("PERMANENT_FAST_MANA")
    js_gc = _js_set("GAME_CHANGERS") | js_pfm
    js_mld = _js_set("LAND_DENIAL_NAMES")
    assert js_pfm == deck_builder.PERMANENT_FAST_MANA_12, f"PFM mismatch: {js_pfm ^ deck_builder.PERMANENT_FAST_MANA_12}"
    assert js_gc == deck_builder.GAME_CHANGERS_59, f"GC mismatch: {js_gc ^ deck_builder.GAME_CHANGERS_59}"
    assert js_mld == deck_builder.MASS_LAND_DENIAL_CARDS, f"MLD mismatch: {js_mld ^ deck_builder.MASS_LAND_DENIAL_CARDS}"

    # DFC normalization, plural extra-turn regex, MLD regex, and Sol Ring B1 gate
    assert deck_builder.validate_deck_bracket(
        [{"name": "Tergrid, God of Fright // Tergrid's Lantern", "oracle_text": ""}], 2
    )["game_changers_count"] == 1
    assert deck_builder.is_extra_turn_card({"name": "Time Stretch", "oracle_text": "Target player takes two extra turns after this one."}) is True
    assert deck_builder.is_mass_land_denial_card({"name": "Devastation", "oracle_text": "Destroy all creatures and all lands. They can't be regenerated."}) is True
    assert deck_builder.is_mass_land_denial_card({"name": "Keldon Firebombers", "oracle_text": "When Keldon Firebombers enters, each player sacrifices all lands they control except for three."}) is True
    b1_sol = deck_builder.validate_deck_bracket([{"name": "Sol Ring", "oracle_text": "{T}: Add {C}{C}."}], 1)
    assert b1_sol["compliant"] is False

    # Backward innate guard: non-legendary artifact (Sol Ring) must NOT edge to legendary-only Heroes' Podium
    sol_vec = synergy_engine.compile_card_vector({"name": "Sol Ring", "type_line": "Artifact", "oracle_text": "{T}: Add {C}{C}."})
    podium_vec = synergy_engine.compile_card_vector({"name": "Heroes' Podium", "type_line": "Legendary Artifact", "oracle_text": "Each legendary creature you control gets +1/+1 for each other legendary creature you control."})
    edge_score, _, _, _, _ = synergy_engine.evaluate_directed_edges(podium_vec, sol_vec, is_commander=False)
    assert edge_score == 0.0, f"Expected 0.0 backward edge Sol Ring -> Heroes' Podium, got {edge_score}"

    # Bracket validation gate: Ancient Tomb MUST fail Bracket 3 (Clash)
    b3_bad = deck_builder.validate_deck_bracket(
        [{"name": "Ancient Tomb", "oracle_text": "{T}: Add {C}{C}. Ancient Tomb deals 2 damage to you."}],
        3,
    )
    assert b3_bad["compliant"] is False
    assert b3_bad["fast_mana_count"] == 1

    # Sol Ring alone must NOT trigger Permanent Fast Mana violation in Bracket 3
    b3_sol = deck_builder.validate_deck_bracket(
        [{"name": "Sol Ring", "oracle_text": "{T}: Add {C}{C}."}],
        3,
    )
    assert b3_sol["compliant"] is True
    assert b3_sol["fast_mana_count"] == 0

    conn = db.get_connection()
    try:
        # GC commander counts toward B3 cap (Griselbrand + <=2 more GCs == <=3 total, compliant=True)
        gris = deck_builder.build_deck(conn=conn, commander_name="Griselbrand", budget="unlimited", bracket=3)
        assert gris["bracket_compliance"]["compliant"] is True, f"Griselbrand B3 failed: {gris['bracket_compliance']}"
        assert gris["bracket_compliance"]["game_changers_count"] <= 3
        assert "Griselbrand" in gris["bracket_compliance"]["game_changers_found"]
        # Part 1: Jodah & other legendary-matters commanders parse correctly and hit >=25 legendary nonlands
        jodah_row = db.get_card_by_name(conn, "Jodah, the Unifier")
        jodah_vec = synergy_engine.compile_card_vector(jodah_row)
        assert synergy_engine.is_legendary_historic_commander(jodah_vec) is True
        assert "payoff_on_tokens" not in jodah_vec.tags
        assert "spell_cast_any" not in jodah_vec.produces
        jodah_arch = deck_builder.detect_commander_archetypes(jodah_row, cmd_vec=jodah_vec)
        assert "legendary_historic_matters" in jodah_arch
        assert "spellslinger" not in jodah_arch

        for cmd, bud, br in (
            ("Jodah, the Unifier", "budget", 4),
            ("Jodah, the Unifier", "ultra_budget", 2),
            ("Captain Sisay", "budget", 3),
            ("Dihada, Binder of Wills", "budget", 3),
            ("Shanid, Sleepers' Scourge", "budget", 3),
        ):
            d = deck_builder.build_deck(conn=conn, commander_name=cmd, budget=bud, bracket=br, house_rules=["no_combos"])
            _assert_legal_budget_deck(d, set(d["commander"]["color_identity"]), max_price=50.0 if bud == "ultra_budget" else 100.0)
            spells = [c for c in _all_deck_cards(d) if "land" not in (c.get("type_line") or "").lower() and c["name"] != cmd]
            leg_cnt = sum(1 for c in spells if "legendary" in (c.get("type_line") or "").lower())
            assert leg_cnt >= 25, f"{cmd} ({bud} B{br}) only got {leg_cnt} legendary nonlands in the 99"
            assert d["coherence"]["coherence_pct"] >= 65.0
            assert d["bracket_compliance"]["compliant"] is True

        # Part 2: B1-B5 live compliance on unlimited budget
        for br in (1, 2, 3, 4, 5):
            bd = deck_builder.build_deck(conn=conn, commander_name="Atraxa, Praetors' Voice", budget="unlimited", bracket=br)
            assert bd["bracket_compliance"]["compliant"] is True, f"B{br} failed compliance: {bd['bracket_compliance']}"
            if br == 4:
                assert bd["bracket_compliance"]["game_changers_count"] <= 6
                assert bd["bracket_compliance"]["fast_mana_count"] <= 3
                assert bd["bracket_compliance"]["mld_count"] == 0

        # Featured episode decks validate at their quoted Dec 14, 2026 brackets
        raw = (REPO_ROOT / "web" / "src" / "data" / "videoDecksData.js").read_text(encoding="utf-8")
        vdecks = json.loads(raw[raw.index("["):raw.rindex("]") + 1])
        for vd in vdecks[:3]:
            parsed = []
            for line in vd["manapoolExport"].splitlines():
                s = line.strip()
                if not s or s.startswith("//"):
                    continue
                qty_s, name = s.split(" ", 1)
                row = db.get_card_by_name(conn, name) or {"name": name, "oracle_text": ""}
                parsed.extend([row] * int(qty_s))
            res = deck_builder.validate_deck_bracket(parsed, vd["bracket"])
            assert res["compliant"] is True, f"{vd['id']} failed B{vd['bracket']}: {res['violations']}"
    finally:
        conn.close()


def test_kicked_spell_cast_event_and_density_floor():
    """Verify kicked_spell_cast distinguishes kicker producers, payoffs, self-kicker, and hate cards."""
    conn = db.get_connection()
    try:
        hallar_row = db.get_card_by_name(conn, "Hallar, the Firefletcher")
        hallar_vec = synergy_engine.compile_card_vector(hallar_row)
        assert synergy_engine.is_kicker_payoff_commander(hallar_vec) is True
        assert "payoff_on_kicker" in hallar_vec.tags
        assert "kicker_producer" not in hallar_vec.tags
        assert "spell_cast_any" not in hallar_vec.consumes
        assert hallar_vec.consumes.get("kicked_spell_cast", 0.0) >= 1.8
        assert hallar_vec.consumes.get("counter_amplification", 0.0) <= 0.5
        assert hallar_vec.consumes.get("proliferate", 0.0) <= 0.5
        hallar_arch = deck_builder.detect_commander_archetypes(hallar_row, cmd_vec=hallar_vec)
        assert "kicked_spell_cast" in hallar_arch

        verazol_row = db.get_card_by_name(conn, "Verazol, the Split Current")
        verazol_vec = synergy_engine.compile_card_vector(verazol_row)
        assert synergy_engine.is_kicker_payoff_commander(verazol_vec) is True
        assert "payoff_on_kicker" in verazol_vec.tags

        # Self-kicker commanders are PRODUCERS, not kicked-cast payoff commanders
        for self_cmdr in ("Josu Vess, Lich Knight", "Kangee, Aerie Keeper", "Slinn Voda, the Rising Deep"):
            row = db.get_card_by_name(conn, self_cmdr)
            vec = synergy_engine.compile_card_vector(row)
            assert synergy_engine.is_kicker_card(row) is True
            assert synergy_engine.is_kicker_payoff_commander(vec) is False
            assert "kicker_producer" in vec.tags
            assert "payoff_on_kicker" not in vec.tags

        # Kicker granters (Wicker Picker) produce kicker opportunities without inflating castable kicker spell count
        wp_row = db.get_card_by_name(conn, "Wicker Picker")
        if wp_row:
            wp_vec = synergy_engine.compile_card_vector(wp_row)
            assert synergy_engine.is_kicker_card(wp_row) is False
            assert "kicker_producer" in wp_vec.tags

        # Opponent-kicker hate (Ertai's Trickery) must be neither producer nor payoff
        ertai_row = db.get_card_by_name(conn, "Ertai's Trickery")
        ertai_vec = synergy_engine.compile_card_vector(ertai_row)
        assert synergy_engine.is_kicker_card(ertai_row) is False
        assert "kicker_producer" not in ertai_vec.tags
        assert "payoff_on_kicker" not in ertai_vec.tags
        assert "kicked_spell_cast" not in ertai_vec.consumes

        # Kicker producers and kicked-cast payoffs
        for prod_nm in ("Everflowing Chalice", "Fight with Fire", "Vastwood Surge"):
            r = db.get_card_by_name(conn, prod_nm)
            v = synergy_engine.compile_card_vector(r)
            assert synergy_engine.is_kicker_card(r) is True
            assert v.produces.get("kicked_spell_cast", 0.0) >= 1.4
        for pay_nm in ("Rumbling Aftershocks", "Bloodstone Goblin", "Vine Gecko", "Elfhame Druid"):
            r = db.get_card_by_name(conn, pay_nm)
            v = synergy_engine.compile_card_vector(r)
            assert "payoff_on_kicker" in v.tags
            assert v.consumes.get("kicked_spell_cast", 0.0) >= 1.5

        # Live deck synthesis: Hallar ultra B2, Hallar budget B3, Verazol ultra B2
        for cmdr, bud, br, max_p in (
            ("Hallar, the Firefletcher", "ultra_budget", 2, 50.0),
            ("Hallar, the Firefletcher", "budget", 3, 100.0),
            ("Verazol, the Split Current", "ultra_budget", 2, 50.0),
        ):
            d = deck_builder.build_deck(
                conn=conn,
                commander_name=cmdr,
                budget=bud,
                bracket=br,
                preferred_win_con="combat",
                house_rules=["no_combos"],
            )
            _assert_legal_budget_deck(d, set(d["commander"]["color_identity"]), max_price=max_p)
            spells = [c for cat, lst in d["categories"].items() for c in lst if cat not in ("commander", "lands")]
            kicker_cnt = sum(1 for c in spells if synergy_engine.is_kicker_card(c))
            assert kicker_cnt >= 15, f"{cmdr} ({bud} B{br}) only got {kicker_cnt} kicker spells"
            assert d["coherence"].get("kicker_spells_in_99") == kicker_cnt
            assert d["coherence"]["coherence_pct"] >= 70.0
            assert d["bracket_compliance"]["compliant"] is True
    finally:
        conn.close()
