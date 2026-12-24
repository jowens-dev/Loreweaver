"""Objective Synergy Commander Deck Architect Engine.

Builds complete, tournament-legal 100-card Commander decks from scratch based on:
1. Commander or Deck Idea prompt
2. Bracket preference (1: Exhibition, 2: Battlecruiser, 3: Clash, 4: High-Power, 5: Unlimited)
3. Budget tier ('budget', 'moderate', 'unlimited')
4. Color preference
5. Preferred win condition ('combat', 'combo', 'drain', 'stax', 'burn', 'voltron', 'mill')
"""

from __future__ import annotations

import math
import re
import sqlite3
from typing import Any

try:
    from scripts import db
    from scripts.hybrid_engine import detect_resource_profile
    from scripts.math_utils import hypergeometric_cdf_ge, calculate_joint_consistency
    from scripts import deck_exporter
    from scripts.pricing_engine import (
        calculate_composite_score,
        calculate_price_penalty,
        calculate_spice_bonus,
        get_bulk_prices,
        get_card_price,
        get_manapool_affiliate_url,
        DEFAULT_SENTINEL_PRICE
    )
    from scripts.synergy_engine import (
        compile_card_vector,
        evaluate_directed_edges,
        evaluate_pairwise_synergy,
        compute_marginal_graph_gain,
        compute_plan_coherence,
        has_counter_plan,
        has_triggered_lifegain_output,
        is_aura_commander,
        is_cmd_damage_death_commander,
        is_copy_clone_commander,
        is_experience_commander,
        is_kicker_card,
        is_kicker_payoff_commander,
        is_legendary_historic_commander,
        is_positive_aura,
        is_saboteur_commander,
        is_tap_ping_death_commander,
        is_topdeck_commander,
        score_commander_payoff_alignment,
        is_spell_redirect_search_commander,
        strip_self_return_death_clauses,
    )
except ImportError:
    import db
    from hybrid_engine import detect_resource_profile
    from math_utils import hypergeometric_cdf_ge, calculate_joint_consistency
    import deck_exporter
    from pricing_engine import (
        calculate_composite_score,
        calculate_price_penalty,
        calculate_spice_bonus,
        get_bulk_prices,
        get_card_price,
        get_manapool_affiliate_url,
        DEFAULT_SENTINEL_PRICE
    )
    from synergy_engine import (
        compile_card_vector,
        evaluate_directed_edges,
        evaluate_pairwise_synergy,
        compute_marginal_graph_gain,
        compute_plan_coherence,
        has_counter_plan,
        has_triggered_lifegain_output,
        is_aura_commander,
        is_cmd_damage_death_commander,
        is_copy_clone_commander,
        is_experience_commander,
        is_kicker_card,
        is_kicker_payoff_commander,
        is_legendary_historic_commander,
        is_positive_aura,
        is_saboteur_commander,
        is_tap_ping_death_commander,
        is_topdeck_commander,
        score_commander_payoff_alignment,
        is_spell_redirect_search_commander,
        strip_self_return_death_clauses,
    )

# --- COLOR & ALIAS DICTIONARIES ---
COLOR_MAP: dict[str, set[str]] = {
    # Single colors
    "white": {"W"}, "w": {"W"}, "mono white": {"W"}, "monowhite": {"W"},
    "blue": {"U"}, "u": {"U"}, "mono blue": {"U"}, "monoblue": {"U"},
    "black": {"B"}, "b": {"B"}, "mono black": {"B"}, "monoblack": {"B"},
    "red": {"R"}, "r": {"R"}, "mono red": {"R"}, "monored": {"R"},
    "green": {"G"}, "g": {"G"}, "mono green": {"G"}, "monogreen": {"G"},
    "colorless": set(), "c": set(),
    # Guilds (2-color)
    "azorius": {"W", "U"}, "wu": {"W", "U"}, "uw": {"W", "U"},
    "dimir": {"U", "B"}, "ub": {"U", "B"}, "bu": {"U", "B"},
    "rakdos": {"B", "R"}, "br": {"B", "R"}, "rb": {"B", "R"},
    "gruul": {"R", "G"}, "rg": {"R", "G"}, "gr": {"R", "G"},
    "selesnya": {"W", "G"}, "wg": {"W", "G"}, "gw": {"W", "G"},
    "orzhov": {"W", "B"}, "wb": {"W", "B"}, "bw": {"W", "B"},
    "izzet": {"U", "R"}, "ur": {"U", "R"}, "ru": {"U", "R"},
    "golgari": {"B", "G"}, "bg": {"B", "G"}, "gb": {"B", "G"},
    "boros": {"W", "R"}, "wr": {"W", "R"}, "rw": {"W", "R"},
    "simic": {"U", "G"}, "ug": {"U", "G"}, "gu": {"U", "G"},
    # Shards & Wedges (3-color)
    "esper": {"W", "U", "B"},
    "grixis": {"U", "B", "R"},
    "jund": {"B", "R", "G"},
    "naya": {"W", "R", "G"},
    "bant": {"W", "U", "G"},
    "abzan": {"W", "B", "G"},
    "jeskai": {"W", "U", "R"},
    "sultai": {"B", "G", "U"},
    "mardu": {"W", "B", "R"},
    "temur": {"U", "R", "G"},
    # 4-color
    "glint-eye": {"U", "B", "R", "G"}, "chaos": {"U", "B", "R", "G"},
    "dune-brood": {"W", "B", "R", "G"}, "aggression": {"W", "B", "R", "G"},
    "ink-treader": {"W", "U", "R", "G"}, "altruism": {"W", "U", "R", "G"},
    "witch-maw": {"W", "U", "B", "G"}, "growth": {"W", "U", "B", "G"},
    "yore-tiller": {"W", "U", "B", "R"}, "artifice": {"W", "U", "B", "R"},
    # 5-color
    "5c": {"W", "U", "B", "R", "G"}, "five color": {"W", "U", "B", "R", "G"},
    "wubrg": {"W", "U", "B", "R", "G"}, "all": {"W", "U", "B", "R", "G"},
}

WUBRG_ORDER = ["W", "U", "B", "R", "G"]

# --- BRACKET CONFIGURATIONS (WotC Commander Brackets Beta Update — Dec 14, 2026) ---
BRACKET_CONFIGS = {
    1: {
        "name": "Exhibition",
        "setup_turns": "~9",
        "description": "Exhibition (~9 setup turns): 0 Game Changers, 0 Permanent Fast Mana, no 2-card combos, no mass land denial, extra-turn intent <=1 (no recursion).",
        "target_lands": 38,
        "target_ramp": 8,
        "target_draw": 10,
        "target_removal": 8,
        "target_synergy": 32,
        "target_win_con": 3,
        "max_game_changers": 0,
        "max_fast_mana": 0,
        "allow_fast_mana": False,
        "allow_sol_ring": False,
        "allow_tutors": True,
        "allow_combos": False,
        "allow_mld": False,
        "max_extra_turns": 1,
        "cedh_meta": False,
        "target_avg_cmc": 3.8,
    },
    2: {
        "name": "Battlecruiser",
        "setup_turns": "~8",
        "description": "Battlecruiser (~8 setup turns): 0 Game Changers, 0 Permanent Fast Mana, no 2-card combos, no mass land denial, extra-turn intent <=1 (no recursion).",
        "target_lands": 37,
        "target_ramp": 10,
        "target_draw": 10,
        "target_removal": 10,
        "target_synergy": 28,
        "target_win_con": 4,
        "max_game_changers": 0,
        "max_fast_mana": 0,
        "allow_fast_mana": False,
        "allow_sol_ring": True,
        "allow_tutors": True,
        "allow_combos": False,
        "allow_mld": False,
        "max_extra_turns": 1,
        "cedh_meta": False,
        "target_avg_cmc": 3.4,
    },
    3: {
        "name": "Clash",
        "setup_turns": "~7",
        "description": "Clash (~7 setup turns): <=3 Game Changers, ZERO Permanent Fast Mana, no 2-card combos at any point, no mass land denial, extra-turn intent <=1 (no recursion).",
        "target_lands": 35,
        "target_ramp": 11,
        "target_draw": 11,
        "target_removal": 12,
        "target_synergy": 26,
        "target_win_con": 4,
        "max_game_changers": 3,
        "max_fast_mana": 0,
        "allow_fast_mana": False,
        "allow_sol_ring": True,
        "allow_tutors": True,
        "allow_combos": False,
        "allow_mld": False,
        "max_extra_turns": 1,
        "cedh_meta": False,
        "target_avg_cmc": 2.9,
    },
    4: {
        "name": "High-Power",
        "setup_turns": "~5",
        "description": "High-Power (~5 setup turns): <=6 Game Changers, <=3 Permanent Fast Mana, combos & extra turns allowed, NO mass land denial.",
        "target_lands": 33,
        "target_ramp": 13,
        "target_draw": 12,
        "target_removal": 13,
        "target_synergy": 24,
        "target_win_con": 4,
        "max_game_changers": 6,
        "max_fast_mana": 3,
        "allow_fast_mana": True,
        "allow_sol_ring": True,
        "allow_tutors": True,
        "allow_combos": True,
        "allow_mld": False,
        "max_extra_turns": None,
        "cedh_meta": False,
        "target_avg_cmc": 2.4,
    },
    5: {
        "name": "Unlimited",
        "setup_turns": "Any",
        "description": "Unlimited: no bracket restrictions (old B4 + cEDH merged).",
        "target_lands": 28,
        "target_ramp": 15,
        "target_draw": 12,
        "target_removal": 15,
        "target_synergy": 25,
        "target_win_con": 4,
        "max_game_changers": None,
        "max_fast_mana": None,
        "allow_fast_mana": True,
        "allow_sol_ring": True,
        "allow_tutors": True,
        "allow_combos": True,
        "allow_mld": True,
        "max_extra_turns": None,
        "cedh_meta": True,
        "target_avg_cmc": 1.6,
    },
}

# --- OFFICIAL DEC 14, 2026 GAME CHANGERS LIST (59 cards across 5 categories) ---
def _gc_key(name: str) -> str:
    """Normalize a card name (stripping back-face ' // ...') for GC/PFM/MLD lookup."""
    s = (name or "").strip().lower()
    return s.split(" // ", 1)[0].strip() if " // " in s else s


GAME_CHANGERS_DISRUPTION: set[str] = {
    "aura shards", "braids, cabal minion", "cyclonic rift", "drannith magistrate",
    "farewell", "fierce guardianship", "force of will", "glacial chasm",
    "grand arbiter augustin iv", "humility", "narset, parter of veils",
    "notion thief", "opposition agent", "orcish bowmasters",
    "teferi's protection", "tergrid, god of fright", "the tabernacle at pendrell vale",
}
GAME_CHANGERS_TUTORS: set[str] = {
    "crop rotation", "demonic consultation", "demonic tutor", "enlightened tutor",
    "entomb", "gamble", "gifts ungiven", "imperial seal", "intuition",
    "mystical tutor", "natural order", "survival of the fittest", "tainted pact",
    "vampiric tutor", "worldly tutor",
}
GAME_CHANGERS_RESOURCE: set[str] = {
    "bolas's citadel", "field of the dead", "griselbrand", "jeska's will",
    "mana drain", "necropotence", "rhystic study", "seedborn muse",
    "smothering tithe", "sylvan primordial", "the one ring",
}
PERMANENT_FAST_MANA_12: set[str] = {
    "ancient tomb", "chrome mox", "gaea's cradle", "gemstone caverns",
    "grim monolith", "lion's eye diamond", "mana vault", "mishra's workshop",
    "mox amber", "mox diamond", "mox opal", "serra's sanctum",
}
GAME_CHANGERS_COMBO: set[str] = {
    "ad nauseam", "displacer kitten", "thassa's oracle", "underworld breach",
}
GAME_CHANGERS_59: set[str] = (
    GAME_CHANGERS_DISRUPTION
    | GAME_CHANGERS_TUTORS
    | GAME_CHANGERS_RESOURCE
    | PERMANENT_FAST_MANA_12
    | GAME_CHANGERS_COMBO
)

# Mass Land Denial (hindering 4+ lands per player without replacement; barred B1-B4)
MASS_LAND_DENIAL_CARDS: set[str] = {
    "armageddon", "ravages of war", "cataclysm", "obliterate", "jokulhaups",
    "decree of annihilation", "ruination", "sunder", "fall of the thran",
    "winter orb", "static orb", "stasis", "winter moon", "blood moon",
    "magus of the moon", "back to basics", "hokori, dust drinker",
    "rising waters", "mana vortex", "devastation", "keldon firebombers",
    "global ruin", "worldslayer", "apocalypse", "wildfire",
    "destructive force", "thoughts of ruin", "contamination",
}
_MLD_ORACLE_RE = re.compile(
    r"(?:destroy|exile|sacrifices?|return)\s+all\s+(?:creatures\s+and\s+(?:all\s+)?)?(?:nonbasic\s+)?lands"
    r"|lands\s+don'?t\s+untap"
    r"|nonbasic\s+lands\s+are\s+(?:mountains|islands|swamps|plains|forests|wastes)",
    re.IGNORECASE,
)
_EXTRA_TURN_RE = re.compile(
    r"\btakes?\s+(?:an|two|three|four|five|\d+|additional)\s+extra\s+turns?\b",
    re.IGNORECASE,
)


def is_mass_land_denial_card(card: dict[str, Any]) -> bool:
    """Return True for cards that hinder 4+ lands per player without replacement (MLD)."""
    nl = _gc_key(card.get("name") or "")
    if nl in MASS_LAND_DENIAL_CARDS:
        return True
    return bool(_MLD_ORACLE_RE.search(card.get("oracle_text") or ""))


def is_extra_turn_card(card: dict[str, Any]) -> bool:
    """Return True for cards that grant one or more extra turns."""
    return bool(_EXTRA_TURN_RE.search(card.get("oracle_text") or ""))


def validate_deck_bracket(cards: list[dict[str, Any]], target_bracket: int) -> dict[str, Any]:
    """Audit a deck against the Dec 14, 2026 Commander Brackets Beta rules.

    Returns exact counts, offending card names, and compliance status.
    """
    b = max(1, min(5, int(target_bracket)))
    cfg = BRACKET_CONFIGS[b]
    gc_found = sorted({c["name"] for c in cards if _gc_key(c.get("name") or "") in GAME_CHANGERS_59})
    pfm_found = sorted({c["name"] for c in cards if _gc_key(c.get("name") or "") in PERMANENT_FAST_MANA_12})
    sol_ring_found = sorted({c["name"] for c in cards if _gc_key(c.get("name") or "") == "sol ring"})
    combo_found = sorted({c["name"] for c in cards if _gc_key(c.get("name") or "") in DISALLOWED_LOW_BRACKET_COMBOS})
    mld_found = sorted({c["name"] for c in cards if is_mass_land_denial_card(c)})
    et_found = sorted({c["name"] for c in cards if is_extra_turn_card(c)})

    violations: list[str] = []
    max_gc = cfg["max_game_changers"]
    max_pfm = cfg["max_fast_mana"]
    max_et = cfg["max_extra_turns"]

    if max_gc is not None and len(gc_found) > max_gc:
        violations.append(f"Game Changers {len(gc_found)} > {max_gc} ({', '.join(gc_found)})")
    if max_pfm is not None and len(pfm_found) > max_pfm:
        violations.append(f"Permanent Fast Mana {len(pfm_found)} > {max_pfm} ({', '.join(pfm_found)})")
    if not cfg["allow_sol_ring"] and sol_ring_found:
        violations.append(f"Sol Ring barred in B{b} ({', '.join(sol_ring_found)})")
    if not cfg["allow_combos"] and combo_found:
        violations.append(f"Disallowed 2-card combo pieces in B{b} ({', '.join(combo_found)})")
    if not cfg["allow_mld"] and mld_found:
        violations.append(f"Mass Land Denial barred in B{b} ({', '.join(mld_found)})")
    if max_et is not None and len(et_found) > max_et:
        violations.append(f"Extra-turn cards {len(et_found)} > {max_et} ({', '.join(et_found)})")

    return {
        "bracket": b,
        "bracket_name": cfg["name"],
        "setup_turns": cfg["setup_turns"],
        "compliant": len(violations) == 0,
        "violations": violations,
        "game_changers_count": len(gc_found),
        "game_changers_max": max_gc,
        "game_changers_found": gc_found,
        "fast_mana_count": len(pfm_found),
        "fast_mana_max": max_pfm,
        "fast_mana_found": pfm_found,
        "combo_pieces_count": len(combo_found),
        "combo_pieces_found": combo_found,
        "mld_count": len(mld_found),
        "mld_found": mld_found,
        "extra_turns_count": len(et_found),
        "extra_turns_max": max_et,
        "extra_turns_found": et_found,
    }


# --- CARD RESTRICTION LISTS ---
# Note: Sol Ring is intentionally excluded from PERMANENT_FAST_MANA_12 per Dec 14, 2026 rules.
FAST_MANA_CARDS = set(PERMANENT_FAST_MANA_12)

NO_FAST_MANA_CARDS = PERMANENT_FAST_MANA_12 | {
    "sol ring", "lotus petal", "jeweled lotus", "mana crypt"
}

CHEAP_TUTORS = {
    "demonic tutor", "vampiric tutor", "imperial seal", "worldly tutor",
    "mystical tutor", "enlightened tutor", "gamble", "personal tutor"
}

NO_TUTORS_CARDS = CHEAP_TUTORS | {
    "diabolic intent", "grim tutor", "sylvan tutor", "merchant scroll",
    "wishclaw talisman", "tainted pact"
}

EXPENSIVE_RESERVED_LIST = {
    "timetwister", "gaea's cradle", "tabernacle at pendrell vale",
    "candelabra of tawnos", "mishra's workshop", "bazaar of baghdad", "underground sea",
    "volcanic island", "tropical island", "tundra", "bayou", "scrubland", "taiga",
    "badlands", "savannah", "plateau", "mox diamond", "lion's eye diamond", "gilded drake"
}

NO_FREE_SPELLS_CARDS = {
    "fierce guardianship", "force of will", "deflecting swat", "deadly rollick",
    "flawless maneuver", "force of negation", "pact of negation", "mental misstep",
    "mindbreak trap", "misdirection", "obscuring haze", "submerge", "snuff out",
    "force of vigor", "force of despair", "commandeer", "daze", "foil",
    "flare of denial", "flare of malice", "flare of cultivation", "flare of fortitude",
    "flare of duplication", "solitude", "fury", "endurance", "grief", "subtlety"
}

NO_STAX_CARDS = {
    "winter orb", "static orb", "stasis", "armageddon", "blood moon",
    "back to basics", "ruination", "smokestack", "trinisphere",
    "magus of the moon", "ravages of war", "jokulhaups", "obliterate",
    "decree of annihilation", "cataclysm", "sunder", "tangle wire",
    "orb of dreams", "hokori, dust drinker", "rising waters",
    "rule of law", "archon of emeria", "deafening silence", "drannith magistrate",
    "knowledge pool", "possibility storm", "damping sphere", "collector ouphe",
    "null rod", "stony silence", "rest in peace", "cursed totem", "chalice of the void",
    "lodestone golem", "sphere of resistance", "thorn of amethyst",
    "god-pharaoh's statue", "nullstone gargoyle", "planar chaos"
}

FETCHLANDS = {
    "polluted delta", "flooded strand", "bloodstained mire", "wooded foothills",
    "windswept heath", "marsh flats", "scalding tarn", "verdant catacombs",
    "arid mesa", "misty rainforest", "prismatic vista"
}

SHOCKLANDS = {
    "hallowed fountain", "watery grave", "blood crypt", "stomping ground",
    "temple garden", "godless shrine", "steam vents", "overgrown tomb",
    "sacred foundry", "breeding pool"
}

HIGH_VALUE_STAPLES = {
    "the one ring", "rhystic study", "smothering tithe", "esper sentinel",
    "cyclonic rift", "dockside extortionist", "mana drain", "demonic tutor",
    "vampiric tutor", "imperial seal", "sylvan library", "craterhoof behemoth",
    "bolas's citadel", "teferi's protection", "the meathook massacre", "meathook massacre",
    "sheoldred, the apocalypse", "orcish bowmasters", "trouble in pairs",
    "the great henge", "great henge", "parallel lives", "doubling season",
    "anointed procession", "urza's saga", "ancient tomb", "cavern of souls",
    "mana confluence", "city of brass", "boseiju, who endures", "field of the dead",
    "jeska's will", "wheel of fortune", "roaming throne", "finale of devastation",
    "consecrated sphinx", "grand abolisher", "ranger-captain of eos", "dauthi voidwalker",
    "opposition agent", "deflecting swat", "fierce guardianship", "deadly rollick",
    "force of will", "force of negation", "flawless maneuver", "pact of negation",
    "mindbreak trap", "mana vault", "grim monolith", "mox diamond", "chrome mox",
    "mox opal", "lotus petal", "lion's eye diamond"
}

DISALLOWED_LOW_BRACKET_COMBOS = {
    "dual caster mage", "dualcaster mage", "twinflame", "heliod, sun-crowned",
    "walking ballista", "thassa's oracle", "demonic consultation", "underworld breach",
    "kiki-jiki, mirror breaker", "zealous conscripts", "exquisite blood", "sanguine bond",
    "lion's eye diamond", "brain freeze", "tainted pact", "food chain", "squee, the immortal",
    "eternal scourge", "misthollow griffin", "mindcrank", "bloodchief ascension",
    "isochron scepter", "dramatic reversal", "chain of smog", "professor onyx",
    "abdel adrian, gorion's ward", "worldgorger dragon", "animate dead",
    "mikaeus, the unhallowed", "triskelion", "rings of brighthearth", "basalt monolith",
    "painter's servant", "grindstone"
}

COMPACT_COMBO_CARDS = DISALLOWED_LOW_BRACKET_COMBOS

BASIC_LANDS = {"plains", "island", "swamp", "mountain", "forest", "wastes"}


BUDGET_CARD_PRICE_CAPS: dict[str, float] = {
    "ultra_budget": 2.50,
    "budget": 8.00,
    "moderate": 25.00,
    "unlimited": 1_000_000.0,
}

BUDGET_TOTAL_DECK_TARGETS: dict[str, float] = {
    "ultra_budget": 50.00,
    "budget": 100.00,
    "moderate": 250.00,
    "unlimited": 1_000_000.0,
}

BUDGET_BETA_MAP: dict[str, float] = {
    "ultra_budget": 2.5,
    "budget": 2.1,
    "moderate": 1.4,
    "unlimited": 0.15,
}


def is_card_excluded(
    card_name: str,
    budget: str = "moderate",
    house_rules: set[str] | None = None,
    custom_bans: set[str] | None = None,
    bracket: int = 3,
    price_usd: float | None = None,
) -> bool:
    """Check if a card is prohibited by budget constraints, house rules, or custom bans."""
    name_lower = card_name.strip().lower()

    # Basic lands are never banned (essential game pieces for 100-card invariant)
    if name_lower in BASIC_LANDS:
        return False

    # 1. Custom card bans
    if custom_bans and name_lower in custom_bans:
        return True

    # 2. House rules enforcement
    if house_rules:
        if "no_fast_mana" in house_rules and name_lower in NO_FAST_MANA_CARDS:
            return True
        if "no_combos" in house_rules and name_lower in COMPACT_COMBO_CARDS:
            return True
        if "no_free_spells" in house_rules and name_lower in NO_FREE_SPELLS_CARDS:
            return True
        if "no_stax" in house_rules and name_lower in NO_STAX_CARDS:
            return True
        if "no_tutors" in house_rules and name_lower in NO_TUTORS_CARDS:
            return True

    # 3. Budget tier enforcement (static lists + actual USD price threshold)
    if budget == "ultra_budget":
        if name_lower in FETCHLANDS:
            return True
        if name_lower in SHOCKLANDS:
            return True
        if name_lower in EXPENSIVE_RESERVED_LIST:
            return True
        if name_lower in NO_FAST_MANA_CARDS:
            return True
        if name_lower in HIGH_VALUE_STAPLES:
            return True
    elif budget == "budget":
        if name_lower in FETCHLANDS:
            return True
        if name_lower in EXPENSIVE_RESERVED_LIST:
            return True
    elif budget == "moderate":
        if name_lower in EXPENSIVE_RESERVED_LIST:
            return True

    if price_usd is not None:
        if price_usd == DEFAULT_SENTINEL_PRICE:
            if budget in {"ultra_budget", "budget"} or (budget == "moderate" and bracket <= 3):
                return True
        else:
            if budget in {"ultra_budget", "budget"}:
                max_card_price = BUDGET_CARD_PRICE_CAPS.get(budget, 1_000_000.0)
            elif budget == "moderate" and bracket <= 3:
                max_card_price = BUDGET_CARD_PRICE_CAPS["moderate"]
            else:
                max_card_price = 1_000_000.0
            if float(price_usd) > max_card_price:
                return True

    return False

# --- CEDH META STAPLES BY COLOR (BRACKET 5 ONLY) ---
# Note: Format-banned cards (Mana Crypt, Jeweled Lotus, Dockside, Nadu) are strictly omitted.
CEDH_STAPLES_BY_COLOR: dict[str, list[str]] = {
    "colorless": [
        "Mox Diamond", "Chrome Mox", "Lotus Petal", "Sol Ring", "Grim Monolith",
        "Mana Vault", "Mox Opal", "Fellwar Stone", "Arcane Signet", "The One Ring"
    ],
    "W": [
        "Esper Sentinel", "Silence", "Grand Abolisher", "Ranger-Captain of Eos",
        "Swords to Plowshares", "Trouble in Pairs", "Drannith Magistrate", "Enlightened Tutor"
    ],
    "U": [
        "Force of Will", "Force of Negation", "Mindbreak Trap", "Fierce Guardianship",
        "Mental Misstep", "Pact of Negation", "Rhystic Study", "Mystic Remora",
        "Flusterstorm", "Swan Song", "Chain of Vapor", "Cyclonic Rift", "Gitaxian Probe"
    ],
    "B": [
        "Demonic Tutor", "Vampiric Tutor", "Imperial Seal", "Orcish Bowmasters",
        "Dark Ritual", "Cabal Ritual", "Necropotence", "Ad Nauseam", "Deadly Rollick", "Tainted Pact"
    ],
    "R": [
        "Underworld Breach", "Red Elemental Blast", "Pyroblast", "Deflecting Swat",
        "Jeska's Will", "Simian Spirit Guide", "Wheel of Fortune", "Gamble", "Twinflame", "Dualcaster Mage"
    ],
    "G": [
        "Birds of Paradise", "Delighted Halfling", "Elvish Mystic", "Fyndhorn Elves",
        "Llanowar Elves", "Worldly Tutor", "Sylvan Library", "Veil of Summer",
        "Chord of Calling", "Crop Rotation", "Elvish Spirit Guide"
    ],
}

# --- DEDICATED WIN-CONDITION PACKAGES ---
WIN_CON_PACKAGES: dict[str, list[dict[str, Any]]] = {
    "combat": [
        {"name": "Craterhoof Behemoth", "colors": {"G"}, "desc": "Haste mass overrun providing lethal trample damage."},
        {"name": "Moonshaker Cavalry", "colors": {"W"}, "desc": "White Craterhoof providing flying and massive power buff."},
        {"name": "Triumph of the Hordes", "colors": {"G"}, "desc": "Mass infect and trample for one-shot combat finishes."},
        {"name": "Beastmaster Ascension", "colors": {"G"}, "desc": "+5/+5 static anthem to all creatures once counters are charged."},
        {"name": "Overwhelming Stampede", "colors": {"G"}, "desc": "Doubles highest power across your entire board with trample."},
        {"name": "End-Raze Forerunners", "colors": {"G"}, "desc": "Budget Craterhoof granting +2/+2, vigilance, and trample."},
        {"name": "Akroma's Will", "colors": {"W"}, "desc": "Instant-speed unblockable, double strike, and indestructible alpha strike."},
        {"name": "True Conviction", "colors": {"W"}, "desc": "Grants double strike and lifelink to your entire team."},
        {"name": "Shared Animosity", "colors": {"R"}, "requires_theme": "tribal_or_tokens", "desc": "Exponential combat power scaling for attacking creatures."},
        {"name": "Aggravated Assault", "colors": {"R"}, "desc": "Repeatable extra combat steps."},
        {"name": "Moraug, Fury of Akoum", "colors": {"R"}, "requires_theme": "landfall", "desc": "Landfall-triggered cascading combat steps."},
        {"name": "Combat Celebrant", "colors": {"R"}, "desc": "Exert attacker triggering an extra combat phase."},
        {"name": "Port Razer", "colors": {"R"}, "desc": "Extra combat phase for each different opponent damaged."},
        {"name": "Karlach, Fury of Avernus", "colors": {"R"}, "desc": "First strike and extra combat phase on first attack each turn."},
        {"name": "Pathbreaker Ibex", "colors": {"G"}, "desc": "Repeated trample overrun matching highest power."},
        {"name": "Elesh Norn, Grand Cenobite", "colors": {"W"}, "desc": "Asymmetric board lock and combat swing."},
        {"name": "Akroma's Memorial", "colors": set(), "desc": "Colorless haste, flying, and vigilance board enabler."},
        {"name": "Kappa Cannoneer", "colors": {"U"}, "requires_theme": "artifact", "desc": "Unblockable scaling artifact combat threat."},
        {"name": "Cyberdrive Awakener", "colors": {"U"}, "requires_theme": "artifact", "desc": "Turns all noncreature artifacts into flying 4/4 attackers."},
        {"name": "Myr Battlesphere", "colors": set(), "requires_theme": "artifact", "desc": "Creates 4 Myr tokens and attacks for massive tapped-artifact damage."}
    ],
    "drain": [
        {"name": "Blood Artist", "colors": {"B"}, "desc": "Targeted drain whenever any creature dies."},
        {"name": "Zulaport Cutthroat", "colors": {"B"}, "desc": "Drain each opponent whenever your creatures die."},
        {"name": "Cruel Celebrant", "colors": {"W", "B"}, "desc": "Each opponent loses 1 life whenever your creature dies."},
        {"name": "Bastion of Remembrance", "colors": {"B"}, "desc": "Enchantment-based aristocrats drain protected from sweepers."},
        {"name": "Elas il-Kor, Sadistic Pilgrim", "colors": {"W", "B"}, "desc": "Deathtouch drain engine for creature death triggers."},
        {"name": "Marionette Apprentice", "colors": {"B"}, "desc": "Drains opponents on creature or artifact death."},
        {"name": "Marionette Master", "colors": {"B"}, "desc": "Massive life loss whenever an artifact you control hits the graveyard."},
        {"name": "Nadier's Nightblade", "colors": {"B"}, "desc": "Drains all opponents whenever a token you control leaves play."},
        {"name": "Mirkwood Bats", "colors": {"B"}, "desc": "Drains all opponents on both token creation and token sacrifice."},
        {"name": "Corpse Knight", "colors": {"W", "B"}, "desc": "Each opponent loses 1 life whenever another creature enters under your control."},
        {"name": "Mayhem Devil", "colors": {"B", "R"}, "desc": "Direct ping damage whenever any player sacrifices a permanent."},
        {"name": "Syr Konrad, the Grim", "colors": {"B"}, "desc": "Mass drain whenever creatures enter or leave graveyards."},
        {"name": "Bolas's Citadel", "colors": {"B"}, "desc": "Sacrifice 10 permanents to deal 10 damage to each opponent."},
        {"name": "Gray Merchant of Asphodel", "colors": {"B"}, "desc": "Massive devotion-scaled table drain."},
        {"name": "Exsanguinate", "colors": {"B"}, "desc": "Large X-mana drain wiping all opponents simultaneously."}
    ],
    "combo": [
        {"name": "Thassa's Oracle", "colors": {"U"}, "desc": "Primary cEDH win con paired with Consultation or Tainted Pact."},
        {"name": "Demonic Consultation", "colors": {"B"}, "desc": "Exiles entire library to enable instant Thassa's Oracle trigger."},
        {"name": "Underworld Breach", "colors": {"R"}, "desc": "Graveyard recursion loop enabling infinite storm/mana."},
        {"name": "Brain Freeze", "colors": {"U"}, "desc": "Storm finisher with Underworld Breach to mill entire table."},
        {"name": "Lion's Eye Diamond", "colors": set(), "desc": "Infinite mana catalyst with Underworld Breach."},
        {"name": "Isochron Scepter", "colors": set(), "desc": "Imprints Dramatic Reversal for infinite mana and storm."},
        {"name": "Dramatic Reversal", "colors": {"U"}, "desc": "Untaps all nonland permanents for infinite mana with Isochron Scepter."},
        {"name": "Laboratory Maniac", "colors": {"U"}, "desc": "Wins the game immediately upon drawing from an empty library."},
        {"name": "Jace, Wielder of Mysteries", "colors": {"U"}, "desc": "Self-mill planeswalker that wins when your library is empty."},
        {"name": "Heliod, Sun-Crowned", "colors": {"W"}, "desc": "Grants lifelink to Walking Ballista for infinite ping loop."},
        {"name": "Walking Ballista", "colors": set(), "desc": "Damage conduit for infinite mana or Heliod lifelink loop."},
        {"name": "Dualcaster Mage", "colors": {"R"}, "desc": "Infinite hasty copy combo with Twinflame."},
        {"name": "Twinflame", "colors": {"R"}, "desc": "Copy spell that loops infinitely with Dualcaster Mage."},
        {"name": "Niv-Mizzet, Parun", "colors": {"U", "R"}, "desc": "One-card infinite draw/damage combo with Curiosity effects."},
        {"name": "Curiosity", "colors": {"U"}, "desc": "Forms infinite draw/damage loop with Niv-Mizzet or Glint-Horn Buccaneer."},
        {"name": "Food Chain", "colors": {"G"}, "desc": "Infinite creature mana generator with cast-from-exile creatures."},
        {"name": "Squee, the Immortal", "colors": {"R"}, "desc": "Castable from exile to fuel infinite Food Chain mana."},
        {"name": "Kiki-Jiki, Mirror Breaker", "colors": {"R"}, "desc": "Infinite haste creature copies with Zealous Conscripts."},
        {"name": "Zealous Conscripts", "colors": {"R"}, "desc": "Untaps Kiki-Jiki on ETB for infinite attacker swarm."},
        {"name": "Peregrine Drake", "colors": {"U"}, "desc": "Untaps 5 lands on ETB for infinite flicker mana loops."},
        {"name": "Deadeye Navigator", "colors": {"U"}, "desc": "Soulbond flicker engine for infinite ETB mana and triggers."},
        {"name": "Exquisite Blood", "colors": {"B"}, "desc": "Infinite lifegain/damage loop with Sanguine Bond / Vito."},
        {"name": "Sanguine Bond", "colors": {"B"}, "desc": "Causes opponents to lose life whenever you gain life."}
    ],
    "stax": [
        {"name": "Rule of Law", "colors": {"W"}, "desc": "Hard limit of one spell per turn shuts down storm and combo."},
        {"name": "Archon of Emeria", "colors": {"W"}, "desc": "Rule of Law on a flying body plus nonbasic lands enter tapped."},
        {"name": "Deafening Silence", "colors": {"W"}, "desc": "Limits noncreature spells to one per turn."},
        {"name": "Drannith Magistrate", "colors": {"W"}, "desc": "Prevents opponents from casting commanders or spells from exile/graveyard."},
        {"name": "Dauthi Voidwalker", "colors": {"B"}, "desc": "Complete one-sided graveyard exile with free spell theft."},
        {"name": "Opposition Agent", "colors": {"B"}, "desc": "Searches opponents' libraries whenever they search, stealing tutors."},
        {"name": "Aven Mindcensor", "colors": {"W"}, "desc": "Restricts opponent library searches to top 4 cards."},
        {"name": "Trinisphere", "colors": set(), "desc": "Forces all spells to cost at least 3 mana, punishing cheap cantrips."},
        {"name": "Collector Ouphe", "colors": {"G"}, "desc": "Shuts off all activated artifact abilities and fast mana rocks."},
        {"name": "Blood Moon", "colors": {"R"}, "desc": "Turns all nonbasic lands into Mountains, crippling greedy mana bases."},
        {"name": "Narset, Parter of Veils", "colors": {"U"}, "desc": "Shuts down opponent extra card draw while digging for lock pieces."},
        {"name": "Notion Thief", "colors": {"U", "B"}, "desc": "Steals all extra cards opponents would draw outside their draw step."},
        {"name": "Ashiok, Dream Render", "colors": {"U", "B"}, "desc": "Shuts off opponent library searching while exiling graveyards."},
        {"name": "Damping Sphere", "colors": set(), "desc": "Taxes multi-spell storm turns and shuts down multi-mana lands."},
        {"name": "Grafdigger's Cage", "colors": set(), "desc": "Prevents creatures from entering from graveyards or libraries."},
        {"name": "Soulless Jailer", "colors": set(), "desc": "Locks out graveyard casting and noncreature spells from exile/library."},
        {"name": "Vexing Bauble", "colors": set(), "desc": "Counters every spell cast for zero mana."},
        {"name": "Blind Obedience", "colors": {"W"}, "desc": "Artifacts and creatures opponents control enter tapped."}
    ],
    "burn": [
        {"name": "Guttersnipe", "colors": {"R"}, "desc": "Deals 2 damage to each opponent for every instant/sorcery cast."},
        {"name": "Fiery Inscription", "colors": {"R"}, "desc": "Enchantment Guttersnipe dealing 2 damage per instant/sorcery."},
        {"name": "Kessig Flamebreather", "colors": {"R"}, "desc": "Pings each opponent for 1 on every noncreature spell cast."},
        {"name": "Firebrand Archer", "colors": {"R"}, "desc": "Pings each opponent for 1 whenever you cast a noncreature spell."},
        {"name": "Reckless Fireweaver", "colors": {"R"}, "desc": "Deals 1 damage to each opponent whenever an artifact enters under your control."},
        {"name": "Ingenious Artillerist", "colors": {"R"}, "desc": "Deals damage equal to the number of artifacts entering under your control."},
        {"name": "Torbran, Thane of Red Fell", "colors": {"R"}, "desc": "Adds +2 damage to all red sources and burn spells."},
        {"name": "Roiling Vortex", "colors": {"R"}, "desc": "Passive upkeep burn and 5 damage penalty for free spells."},
        {"name": "Sulfuric Vortex", "colors": {"R"}, "desc": "Shuts off lifegain while dealing 2 damage each upkeep."},
        {"name": "Torment of Hailfire", "colors": {"B"}, "desc": "Crushing X-spell forcing life loss, discard, and sacrifice."},
        {"name": "Exsanguinate", "colors": {"B"}, "desc": "Direct burn draining life from all opponents simultaneously."},
        {"name": "Vito, Thorn of the Dusk Rose", "colors": {"B"}, "desc": "Converts lifegain into direct target burn."},
        {"name": "Aetherflux Reservoir", "colors": set(), "desc": "50-damage laser beam fueled by storm lifegain."}
    ],
    "voltron": [
        {"name": "Swiftfoot Boots", "colors": set(), "desc": "Hexproof and haste protection for the commander."},
        {"name": "Lightning Greaves", "colors": set(), "desc": "0-equip shroud and haste engine."},
        {"name": "Blackblade Reforged", "colors": set(), "desc": "Massive legendary equipment scaling power with land count."},
        {"name": "Loxodon Warhammer", "colors": set(), "desc": "+3/+0, trample, and lifelink for commander combat damage."},
        {"name": "Nettlecyst", "colors": set(), "desc": "Living weapon scaling +1/+1 for every artifact and enchantment you control."},
        {"name": "Cranial Plating", "colors": {"B"}, "desc": "Instant-speed attach granting +1/+0 per artifact you control."},
        {"name": "Two-Handed Axe // Sweeping Cleave", "colors": {"R"}, "desc": "Doubles attacking commander's power and grants double strike."},
        {"name": "Fireshrieker", "colors": set(), "desc": "Grants double strike for lethal two-hit commander damage."},
        {"name": "Whispersilk Cloak", "colors": set(), "desc": "Grants shroud and makes the equipped commander completely unblockable."},
        {"name": "Hero's Blade", "colors": set(), "desc": "Auto-attaches whenever a legendary creature enters and grants +3/+2."},
        {"name": "Golem-Skin Gauntlets", "colors": set(), "desc": "Budget equipment scaling +1/+0 for each attached equipment."},
        {"name": "Sword of Feast and Famine", "colors": set(), "desc": "Untaps lands on combat damage and forces opponent discard."},
        {"name": "Colossus Hammer", "colors": set(), "desc": "+10/+10 power boost for lethal commander damage."},
        {"name": "Shadowspear", "colors": set(), "desc": "Trample and lifelink plus hexproof/indestructible removal."},
        {"name": "Hammer of Nazahn", "colors": set(), "desc": "Auto-equips all equipment on entry while granting indestructible."},
        {"name": "Puresteel Paladin", "colors": {"W"}, "desc": "Card draw on equipment entry and free 0-mana equip costs."}
    ],
    "mill": [
        {"name": "Maddening Cacophony", "colors": {"U"}, "desc": "Kicked spell mills half of each opponent's library."},
        {"name": "Bruvac the Grandiloquent", "colors": {"U"}, "desc": "Doubles all cards opponents mill."},
        {"name": "Ruin Crab", "colors": {"U"}, "desc": "Landfall engine milling each opponent 3 cards."},
        {"name": "Hedron Crab", "colors": {"U"}, "desc": "1-CMC landfall crab milling target player 3 cards per land."},
        {"name": "Fractured Sanity", "colors": {"U"}, "desc": "Each opponent mills 14 cards (or 4 with instant cycling)."},
        {"name": "Psychic Corrosion", "colors": {"U"}, "desc": "Each opponent mills 2 cards whenever you draw a card."},
        {"name": "Sphinx's Tutelage", "colors": {"U"}, "desc": "Repeatable mill engine triggered on every card draw."},
        {"name": "Consuming Aberration", "colors": {"U", "B"}, "desc": "Grinds each opponent's library until they hit a land on every spell you cast."},
        {"name": "Mind Grind", "colors": {"U", "B"}, "desc": "X-spell forcing each opponent to mill until they reveal X lands."},
        {"name": "Tasha's Hideous Laughter", "colors": {"U"}, "desc": "Exiles opponent cards until total mana value reaches 20."},
        {"name": "Syr Konrad, the Grim", "colors": {"B"}, "desc": "Converts mill into massive table-wide life loss."},
        {"name": "Laboratory Maniac", "colors": {"U"}, "desc": "Win the game when attempting to draw from an empty library."},
        {"name": "Thassa's Oracle", "colors": {"U"}, "desc": "Alternate win when library count is less than or equal to devotion."}
    ]
}


def resolve_color_identity(color_input: str | list[str] | set[str] | None) -> set[str]:
    """Parse flexible color strings or lists into a validated set of WUBRG letters."""
    if not color_input:
        return set()
    if isinstance(color_input, (list, set)):
        result = set()
        for item in color_input:
            result.update(resolve_color_identity(str(item)))
        return result

    raw = str(color_input).strip().lower()
    if raw in COLOR_MAP:
        return set(COLOR_MAP[raw])

    tokens = re.split(r"[,/\s]+", raw)
    colors = set()
    for tok in tokens:
        cleaned = tok.strip().upper()
        if cleaned in WUBRG_ORDER:
            colors.add(cleaned)
        elif tok in COLOR_MAP:
            colors.update(COLOR_MAP[tok])
    return colors


def infer_win_con_from_idea(deck_idea: str, preferred_win_con: str = "combat") -> str:
    """Infer intended win condition from natural language deck_idea prompt if user left win_con on default 'combat'."""
    pw = (preferred_win_con or "combat").strip().lower()
    if pw not in WIN_CON_PACKAGES:
        pw = "combat"
    if pw != "combat" or not deck_idea or not deck_idea.strip():
        return pw

    text = deck_idea.lower()
    if re.search(r"\b(mill(?:s|ed|ing)?|empty\s+library|self[-\s]?mill|lab\s+man|laboratory\s+maniac)\b", text):
        return "mill"
    if re.search(r"\b(voltron|commander\s+damage|cmdr\s+damage|equipment|equip(?:s|ped|ping)?|auras?|21\s+damage)\b", text):
        return "voltron"
    if re.search(r"\b(stax|rule\s+of\s+law|hatebears?|resource\s+denial|lockdown|prison|winter\s+orb|tax(?:es|ing)?)\b", text):
        return "stax"
    if re.search(r"\b(infinite|combos?|thassa'?s?\s+oracle|demonic\s+consultation|underworld\s+breach|brain\s+freeze|storm|loops?|aetherflux)\b", text):
        return "combo"
    if re.search(r"\b(aristocrats?|drain(?:s|ed|ing)?|sacrific(?:e|es|ed|ing)|blood\s+artist|zulaport|life\s+loss|lifegain)\b", text):
        return "drain"
    if re.search(r"\b(burn(?:s|ing)?|group\s+slug|ping(?:s|ed|ing|ers?)?|direct\s+damage|guttersnipe|torment\s+of\s+hailfire|exsanguinate)\b", text):
        return "burn"
    return pw


def extract_strategy_intents(deck_idea: str, win_con: str = "") -> dict[str, Any]:
    """Semantic strategy parser extracting normalized intents, themes, and mechanics."""
    raw_idea = (deck_idea or "").strip()
    raw_win_con = (win_con or "").strip().lower()

    # Normalize text: lowercase and strip smart quotes / apostrophes
    normalized = raw_idea.lower()
    normalized = normalized.replace("’", "'")
    normalized_no_apos = normalized.replace("'", "")

    # Tokenize words (length >= 2)
    words = re.findall(r"\b[a-z0-9\+\-\/]{2,}\b", normalized_no_apos)

    # Stemming and morphological normalization map
    stemmed_tokens = set()
    for w in words:
        if w in {"planeswalkers", "planeswalker"}:
            stemmed_tokens.add("planeswalker")
        elif w in {"counters", "counter"}:
            stemmed_tokens.add("counter")
        elif w in {"tokens", "token"}:
            stemmed_tokens.add("token")
        elif w in {"turns", "turn"}:
            stemmed_tokens.add("turn")
        elif w in {"lands", "land"}:
            stemmed_tokens.add("land")
        elif w in {"flickers", "flickering", "blinks", "blinking"}:
            stemmed_tokens.add("blink")
        elif w in {"sacrifices", "sacrificing", "aristocrats"}:
            stemmed_tokens.add("sacrifice")
        elif w in {"enchantments", "enchantresses", "enchantress"}:
            stemmed_tokens.add("enchantress")
        elif w in {"spellslingers", "spellslinging"}:
            stemmed_tokens.add("spellslinger")
        elif w.startswith("proliferat"):
            stemmed_tokens.add("proliferate")
        else:
            stemmed_tokens.add(w)

    if raw_win_con:
        stemmed_tokens.add(raw_win_con)

    # 1. Planeswalker Theme
    is_planeswalker_theme = bool(
        "planeswalker" in stemmed_tokens or
        "superfriends" in normalized_no_apos or
        "loyalty" in normalized_no_apos or
        "planeswalker" in normalized_no_apos
    )

    # 2. Multi-Activation & Timing Enablers
    multi_activation_patterns = [
        "multiple times", "twice", "additional time", "additional times",
        "every turn", "everyones turn", "everyone turn", "opponents turn",
        "opponent turn", "each turn", "instant speed", "flash",
        "on each player", "each players turn", "each player's turn",
        "any player turn", "any players turn", "all turns"
    ]
    is_multi_activation = any(p in normalized_no_apos for p in multi_activation_patterns)

    # 3. Stax
    stax_patterns = ["stax", "rule of law", "tax", "resource denial", "hatebears", "lockdown"]
    is_stax = raw_win_con == "stax" or any(p in normalized_no_apos for p in stax_patterns)

    # 4. Counters (word-boundary check prevents 'counterspell' / 'encounters' false positives)
    is_counters = bool(
        "counter" in stemmed_tokens or "proliferate" in stemmed_tokens or "+1/+1" in normalized_no_apos or
        "proliferat" in normalized_no_apos or bool(re.search(r"\bcounters?\b", normalized_no_apos))
    )

    # 5. Tokens
    is_tokens = bool(
        "token" in stemmed_tokens or "populate" in normalized_no_apos or "go-wide" in normalized_no_apos
    )

    # 6. Sacrifice
    is_sacrifice = bool(
        "sacrifice" in stemmed_tokens or "aristocrats" in normalized_no_apos or "dies" in stemmed_tokens
    )

    # 7. Enchantress
    is_enchantress = bool(
        "enchantress" in stemmed_tokens or "constellation" in normalized_no_apos
        or ("enchantment" in normalized_no_apos and "enchantment removal" not in normalized_no_apos)
    )

    # 8. Spellslinger
    is_spellslinger = bool(
        "spellslinger" in stemmed_tokens or "storm" in stemmed_tokens or "magecraft" in normalized_no_apos
    )

    # 9. Blink
    is_blink = bool(
        "blink" in stemmed_tokens or "flicker" in normalized_no_apos
    )

    # 10. Landfall
    is_landfall = bool(
        "landfall" in normalized_no_apos or "land" in stemmed_tokens
    )

    return {
        "is_planeswalker_theme": is_planeswalker_theme,
        "is_multi_activation": is_multi_activation,
        "is_stax": is_stax,
        "is_counters": is_counters,
        "is_tokens": is_tokens,
        "is_sacrifice": is_sacrifice,
        "is_enchantress": is_enchantress,
        "is_spellslinger": is_spellslinger,
        "is_blink": is_blink,
        "is_landfall": is_landfall,
        "tokens": stemmed_tokens,
        "raw_text": raw_idea,
        "normalized_text": normalized_no_apos
    }


def generate_planeswalker_blueprint(
    commanders: list[dict[str, Any]],
    deck_cards: dict[str, dict[str, Any]],
    preferred_win_con: str,
    bracket: int,
    intents: dict[str, Any]
) -> str:
    """Structure win_con_execution as a detailed 5-section Game State Blueprint."""
    # 1. Identify multi-activation & timing enablers present in deck
    enablers_all = [
        "The Chain Veil", "Oath of Teferi", "Teferi, Temporal Archmage",
        "Teferi, Master of Time", "Ichormoon Gauntlet", "Displacer Kitten",
        "Rings of Brighthearth", "Lithoform Engine"
    ]
    present_enablers = [name for name in enablers_all if name.lower() in deck_cards]

    # 2. Identify planeswalkers present
    deck_pws = [c for c in deck_cards.values() if "planeswalker" in c.get("type_line", "").lower()]
    deck_pws.sort(key=lambda c: c.get("edhrec_rank") or 99999)
    pw_names = [c["name"] for c in deck_pws[:6]]

    # 3. Identify stax pieces present
    stax_all = [
        "Rule of Law", "Archon of Emeria", "Drannith Magistrate",
        "Deafening Silence", "Dauthi Voidwalker", "Opposition Agent", "Aven Mindcensor"
    ]
    present_stax = [name for name in stax_all if name.lower() in deck_cards]

    cmd_display = " // ".join(c["name"] for c in commanders) if len(commanders) == 1 else " & ".join(c["name"] for c in commanders)
    bridge_mention = "the Prismatic Bridge" if "Esika" in cmd_display else cmd_display

    # Section 1: Tactical Concept
    if intents.get("is_stax"):
        concept_title = "⚡ Tactical Concept: Planeswalker Multi-Activation & Asymmetric Stax Lock"
    else:
        concept_title = f"⚡ Tactical Concept: Planeswalker Multi-Activation & {preferred_win_con.capitalize()} Engine"

    # Section 2: Game State Engine
    enabler_list_str = ", ".join(present_enablers) if present_enablers else "The Chain Veil, Oath of Teferi, Teferi, Temporal Archmage, and Teferi, Master of Time"
    engine_str = (
        f"⚙️ Game State Engine: Assembles the multi-activation engine using {enabler_list_str}. "
        f"These key pieces unlock compounding value by granting multiple loyalty activations per turn and unlocking "
        f"instant-speed loyalty activations during each opponent's turn. Activating planeswalkers on everyone's turn "
        f"accelerates loyalty velocity up to 4x per round of turns, achieving game-winning emblems in a single turn cycle."
    )

    # Section 3: Planeswalker Arsenal
    if pw_names:
        arsenal_str = (
            f"🎯 Planeswalker Arsenal: Anchored by {len(deck_pws)} planeswalkers, featuring {', '.join(pw_names)}. "
            f"Each planeswalker generates continuous card advantage, board control, and lethal ultimate abilities."
        )
    else:
        arsenal_str = "🎯 Planeswalker Arsenal: High-density superfriends suite commanding the battlefield."

    # Section 4: Win Condition Synergy
    if intents.get("is_stax"):
        stax_str = f" ({', '.join(present_stax)})" if present_stax else ""
        win_con_str = (
            f"🛡️ Win Condition Synergy: Asymmetric Stax Chokehold{stax_str}. Under Rule of Law and Archon of Emeria, "
            f"opponents can only cast one spell per turn, crippling combo attempts and storm velocity. "
            f"Crucially, Planeswalker loyalty abilities are activated abilities on existing permanents—completely bypassing "
            f"spell-casting restrictions. While opponents remain choked under stax, your planeswalkers generate repeated "
            f"value across every player's turn until ticking into game-ending ultimate emblems."
        )
    else:
        win_con_str = (
            f"🛡️ Win Condition Synergy: Converts loyalty acceleration directly into victory through {preferred_win_con.upper()}, "
            f"utilizing multi-activation triggers to dominate the board while maintaining defensive superiority."
        )

    # Section 5: Turn-by-Turn Game Progression
    enabler_example = present_enablers[0] if present_enablers else "The Chain Veil"
    progression_str = (
        f"📈 Turn-by-Turn Game Progression:\n"
        f"  • Turns 1–3 (Setup): Lay down mana acceleration and asymmetric stax locks.\n"
        f"  • Turns 4–5 (Engine Deployment): Deploy {bridge_mention} / Planeswalkers alongside {enabler_example} or Oath of Teferi.\n"
        f"  • Endgame (Lockdown & Ultimates): Activate loyalty abilities 2–4 times across every opponent's turn, ticking up to game-ending ultimate emblems (Teferi, Liliana, Chandra, Nicol Bolas) while opponents remain choked under stax."
    )

    return f"{concept_title}\n\n{engine_str}\n\n{arsenal_str}\n\n{win_con_str}\n\n{progression_str}"


def find_matching_commander(
    conn: sqlite3.Connection,
    prompt: str,
    color_pref: set[str] | None = None,
    win_con: str = "combat",
    bracket: int = 3,
    custom_bans: set[str] | None = None,
    intents: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Select the best matching legendary creature from cards.db based on prompt, colors, and bracket."""
    cursor = conn.cursor()
    color_filter = ""
    params: list[Any] = []

    if intents is None:
        intents = extract_strategy_intents(prompt, win_con)

    if color_pref is not None:
        legal_identities = db.get_legal_color_identities(color_pref)
        placeholders = ",".join("?" * len(legal_identities))
        color_filter = f"AND color_identity IN ({placeholders})"
        params.extend(legal_identities)

    sql = f"""
        SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
               subtypes, colors, color_identity, oracle_text, flavor_text,
               set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
               is_commander, commander_legal
        FROM cards
        WHERE is_commander = 1
          AND commander_legal = 1
          AND edhrec_rank IS NOT NULL
          {color_filter}
        ORDER BY edhrec_rank ASC
        LIMIT 300
    """
    cursor.execute(sql, params)
    candidates = [db.parse_card_row(row) for row in cursor.fetchall()]

    if not candidates:
        return None

    prompt_tokens = {w.lower() for w in re.findall(r"\b\w{3,}\b", prompt)}
    prompt_tokens.update(intents.get("tokens", set()))
    prompt_tokens.add(win_con.lower())

    best_card: dict[str, Any] | None = None
    best_score = -1e9

    for cand in candidates:
        if custom_bans and cand["name_lower"] in custom_bans:
            continue
        text = f"{cand['name']} {cand.get('oracle_text', '')} {cand.get('type_line', '')}".lower()
        score = 0.0

        # Color preference matching
        cand_colors = set(cand.get("color_identity", []))
        if color_pref:
            if cand_colors == color_pref:
                score += 50.0
            elif color_pref.issubset(cand_colors):
                score += 25.0
            else:
                score -= 40.0

        # Superfriends / Planeswalker Commander Boost
        if intents.get("is_planeswalker_theme"):
            superfriends_commanders = {
                "sisay, weatherlight captain",
                "atraxa, praetors' voice",
                "commodore guff",
                "carth the lion",
                "esika, god of the tree // the prismatic bridge",
                "teferi, temporal archmage"
            }
            if cand["name_lower"] in superfriends_commanders or any(s in cand["name_lower"] for s in ["esika", "prismatic bridge", "commodore guff", "carth the lion", "atraxa, praetors"]):
                score += 150.0
            if "planeswalker" in text or "loyalty" in text:
                score += 80.0
            if "proliferate" in text:
                score += 40.0

        # Prompt token matches
        for tok in prompt_tokens:
            if tok in text:
                score += 15.0

        # EDHREC popularity bonus
        rank = cand.get("edhrec_rank") or 10000
        score += max(0.0, (10000.0 - rank) / 1000.0)

        # Bracket curve penalty for high CMC in brackets 4 and 5
        cmc = cand.get("cmc") or 4.0
        if bracket >= 4 and cmc > 4:
            score -= (cmc - 4) * 5.0
        elif bracket <= 2 and cmc >= 5:
            score += 3.0

        if score > best_score:
            best_score = score
            best_card = cand

    return best_card


def classify_card_role(card: dict[str, Any]) -> set[str]:
    """Classify a card into operational roles (land, ramp, draw, removal, protection, tutor)."""
    roles = set()
    name = card["name"].lower()
    type_line = card.get("type_line", "").lower()
    oracle = card.get("oracle_text", "").lower()
    types = [t.lower() for t in card.get("types", [])]

    if "land" in types or "land" in type_line:
        roles.add("land")
        return roles

    # Fast Mana & Ramp
    if name in FAST_MANA_CARDS or name in {"sol ring", "arcane signet", "fellwar stone"}:
        roles.add("ramp")
    elif re.search(r"({t}: add|add\s+{[wubrgc]}|create\s+.*treasure|search\s+your\s+library\s+for\s+a\s+.*land)", oracle):
        roles.add("ramp")

    # Card Draw & Card Advantage
    if re.search(r"(draw\s+(\w+|\d+)?\s*cards?|draws\s+a\s+card|look\s+at\s+the\s+top|investigate)", oracle):
        roles.add("draw")

    # Removal & Sweepers
    if re.search(r"(destroy|exile|counter)\s+target|deals?\s+(\d+|x)\s+damage\s+to\s+target|shuffles?\s+it\s+into\s+(?:their|its\s+owner'?s)\s+library", oracle):
        roles.add("removal")
    if re.search(r"(destroy\s+all|exile\s+all|each\s+opponent\s+sacrifices|all\s+creatures\s+get\s+-)", oracle):
        roles.add("removal")

    # Tutors
    if re.search(r"search\s+your\s+library\s+for\s+a\s+(card|creature|artifact|instant|sorcery|enchantment)", oracle):
        roles.add("tutor")

    # Protection
    if re.search(r"\b(hexproof|shroud|indestructible|phase\s+out|protection\s+from)\b", oracle):
        roles.add("protection")

    return roles


# Softened Weave Deck price drag beta (keeps hard per-card caps + total budget guard while
# preventing $1-$6 archetype payoffs from being crushed 5x by $0.15 fodder)
WEAVE_BUDGET_BETA_MAP: dict[str, float] = {
    "ultra_budget": 2.0,
    "budget": 1.35,
    "moderate": 1.0,
    "unlimited": 0.0,
}

TRIBE_PLURALS: dict[str, str] = {
    "elf": "elves",
    "wolf": "wolves",
    "dwarf": "dwarves",
    "ally": "allies",
    "faerie": "faeries",
    "zombie": "zombies",
    "merfolk": "merfolk",
    "samurai": "samurai",
    "ninja": "ninjas",
    "sphinx": "sphinxes",
    "fungus": "fungi",
    "ox": "oxen",
    "mouse": "mice",
    "vampire": "vampires",
    "dinosaur": "dinosaurs",
    "goblin": "goblins",
    "dragon": "dragons",
    "sliver": "slivers",
    "spirit": "spirits",
    "minotaur": "minotaurs",
    "elemental": "elementals",
    "angel": "angels",
    "demon": "demons",
    "rogue": "rogues",
    "wizard": "wizards",
    "pirate": "pirates",
    "knight": "knights",
    "soldier": "soldiers",
    "human": "humans",
    "cat": "cats",
    "dog": "dogs",
    "bird": "birds",
    "snake": "snakes",
    "rat": "rats",
    "bat": "bats",
    "bear": "bears",
    "treefolk": "treefolk",
    "hydra": "hydras",
    "eldrazi": "eldrazi",
    "phyrexian": "phyrexians",
    "artifact": "artifacts",
    "shaman": "shamans",
    "druid": "druids",
    "cleric": "clerics",
    "advisor": "advisors",
    "artificer": "artificers",
    "monk": "monks",
    "warrior": "warriors",
    "assassin": "assassins",
    "skeleton": "skeletons",
    "horror": "horrors",
    "myr": "myr",
    "construct": "constructs",
    "golem": "golems",
    "saproling": "saprolings",
}

GENERIC_NON_TRIBAL_SUBTYPES = {
    "legendary", "creature", "artifact", "snow", "elder", "avatar", "god",
    "noble", "advisor", "warrior", "shaman", "druid", "knight", "soldier",
    "enchantment", "planeswalker", "phyrexian",
}

SHARED_TRIBAL_PAYOFF_NAMES = [
    "Shared Animosity",
    "Kindred Discovery",
    "Herald's Horn",
    "Vanquisher's Banner",
    "Icon of Ancestry",
    "Patchwork Banner",
    "Realmwalker",
    "Patriarch's Bidding",
    "Haunting Voyage",
]


def _tribe_plural(tribe: str) -> str:
    t = tribe.strip().lower()
    if t in TRIBE_PLURALS:
        return TRIBE_PLURALS[t]
    if t.endswith("y") and len(t) > 2 and t[-2] not in "aeiou":
        return t[:-1] + "ies"
    if t.endswith(("s", "x", "z", "ch", "sh")):
        return t + "es"
    return t + "s"


def detect_commander_tribes(commander: dict[str, Any]) -> list[str]:
    """Derive mechanically supported creature tribes strictly from commander subtypes + oracle text."""
    subtypes = [str(s).strip().lower() for s in (commander.get("subtypes") or []) if s]
    cmd_o = str(commander.get("oracle_text") or "").lower()
    if not cmd_o or not subtypes:
        return []

    found: list[str] = []
    for st in subtypes:
        if len(st) <= 2 or st in GENERIC_NON_TRIBAL_SUBTYPES:
            continue
        if st == "human" and "non-human" in cmd_o:
            continue
        sg = re.escape(st)
        pl = re.escape(_tribe_plural(st))
        patterns = [
            rf"(?:other|each|all|another|a|an|any\s+number\s+of|tap\s+\w+\s+untapped)\s+(?:{sg}|{pl})\s+(?:you\s+control|spell|creature|card|permanent)",
            rf"whenever\s+(?:a|an|another)\s+{sg}\s+(?:you\s+control|enters|dies|attacks|deals\s+combat\s+damage)",
            rf"number\s+of\s+{pl}\s+you\s+control",
            rf"\b{pl}\s+you\s+control\s+(?:get|have|gain)",
            rf"\b{sg}\s+creature\s+cards?\b",
            rf"\b{sg}\s+permanent\s+cards?\b",
            rf"\bsacrifice\s+a\s+{sg}\b",
            rf"\b{sg}\s+spells?\s+you\s+cast\b",
        ]
        if any(re.search(p, cmd_o) for p in patterns):
            if st not in found:
                found.append(st)
    return found


def query_tribal_payoffs_and_creatures(
    conn: sqlite3.Connection,
    allowed_colors: set[str],
    tribe: str,
    limit_payoffs: int = 150,
    limit_creatures: int = 120,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Dynamically query tribal lords, cost reducers, type payoffs, and on-tribe creatures."""
    cursor = conn.cursor()
    legal_ids = db.get_legal_color_identities(allowed_colors)
    placeholders = ",".join("?" * len(legal_ids))
    sg = tribe.strip().lower()
    pl = _tribe_plural(sg)
    sg_re = re.escape(sg)
    pl_re = re.escape(pl)
    word_pat = re.compile(rf"\b(?:{sg_re}|{pl_re})\b", re.IGNORECASE)

    like_clauses = [
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
        "oracle_text LIKE ?",
    ]
    like_params = [
        f"%other {sg}%",
        f"%other {pl}%",
        f"%{pl} you control%",
        f"%each {sg} you control%",
        f"%{sg} spells you cast cost%",
        f"%whenever a {sg}%",
        f"%whenever an {sg}%",
        f"%whenever another {sg}%",
        f"%for each {sg}%",
        f"%control a {sg}%",
        f"%{sg} creature card%",
    ]
    sql_payoffs = f"""
        SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
               subtypes, colors, color_identity, oracle_text, flavor_text,
               set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
               is_commander, commander_legal
        FROM cards
        WHERE color_identity IN ({placeholders})
          AND commander_legal = 1
          AND ({' OR '.join(like_clauses)})
        ORDER BY COALESCE(edhrec_rank, 999999) ASC
        LIMIT ?
    """
    cursor.execute(sql_payoffs, legal_ids + like_params + [limit_payoffs])
    # Word-boundary post-filter prevents short tribes like 'bat' matching 'combat'/'battle'
    payoff_rows = [
        parsed for parsed in (db.parse_card_row(r) for r in cursor.fetchall())
        if word_pat.search(parsed.get("oracle_text") or "")
    ]

    # Score tribal payoffs dynamically: lords (+1/+1), cost reducers, mana generators, triggers, then EDHREC rank
    def _tribal_payoff_rank(card: dict[str, Any]) -> tuple[float, int]:
        ot = (card.get("oracle_text") or "").lower()
        t_score = 0.0
        # Anthem / lord buff (word-boundary scoped so 'bat' != 'combat')
        if re.search(rf"(?:other\s+)?\b(?:{sg_re}|{pl_re})\b.{{0,40}}get\s+\+[1-9]/\+[0-9]", ot):
            t_score += 50.0
        # Cost reduction
        if re.search(rf"\b{sg_re}\b\s+spells?\s+(?:you\s+cast\s+)?cost\s+\{{", ot):
            t_score += 48.0
        # Repeatable trigger / draw / drain / haste / mana per tribe member
        if re.search(rf"whenever\s+(?:a|an|another)\s+\b{sg_re}\b", ot):
            t_score += 40.0
        if re.search(rf"for\s+each\s+\b{sg_re}\b", ot):
            t_score += 40.0
        if re.search(rf"(?:other\s+)?\b{pl_re}\b\s+you\s+control\s+have\s+", ot):
            t_score += 36.0
        if re.search(rf"search\s+your\s+library\s+for\s+a\s+\b{sg_re}\b", ot):
            t_score += 38.0
        if re.search(rf"add\s+\{{.*\b{sg_re}\b", ot):
            t_score += 35.0
        if re.search(rf"\b{sg_re}\b\s+spells?\s+(?:cost|can't)", ot):
            t_score += 30.0
        if "deals damage" in ot and word_pat.search(ot):
            t_score += 22.0
        if "each opponent loses" in ot and word_pat.search(ot):
            t_score += 28.0
        if "draw" in ot and word_pat.search(ot):
            t_score += 25.0
        if "create" in ot and "token" in ot and word_pat.search(ot):
            t_score += 22.0
        if "artifact" in (card.get("type_line") or "").lower():
            t_score += 10.0
        # Penalize purely conditional single-body text
        if card.get("name") in SHARED_TRIBAL_PAYOFF_NAMES:
            t_score += 35.0
        rank = card.get("edhrec_rank")
        rank_i = int(rank) if rank is not None else 999999
        # Higher t_score first, then lower edhrec_rank
        return (-t_score, rank_i)

    # Also include shared generic tribal payoffs in-color
    q_shared = ",".join("?" * len(SHARED_TRIBAL_PAYOFF_NAMES))
    sql_shared = f"""
        SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
               subtypes, colors, color_identity, oracle_text, flavor_text,
               set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
               is_commander, commander_legal
        FROM cards
        WHERE color_identity IN ({placeholders})
          AND commander_legal = 1
          AND name IN ({q_shared})
    """
    cursor.execute(sql_shared, legal_ids + SHARED_TRIBAL_PAYOFF_NAMES)
    shared_rows = [db.parse_card_row(r) for r in cursor.fetchall()]

    dedup_payoffs: dict[str, dict[str, Any]] = {}
    for row in payoff_rows + shared_rows:
        if row["name_lower"] not in dedup_payoffs:
            dedup_payoffs[row["name_lower"]] = row
    sorted_payoffs = sorted(dedup_payoffs.values(), key=_tribal_payoff_rank)

    # Query on-tribe creatures only when requested (exact JSON subtype match)
    if limit_creatures <= 0:
        return sorted_payoffs, []
    sql_creatures = f"""
        SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
               subtypes, colors, color_identity, oracle_text, flavor_text,
               set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
               is_commander, commander_legal
        FROM cards
        WHERE color_identity IN ({placeholders})
          AND commander_legal = 1
          AND type_line LIKE '%Creature%'
          AND subtypes LIKE ?
        ORDER BY COALESCE(edhrec_rank, 999999) ASC
        LIMIT ?
    """
    cursor.execute(sql_creatures, legal_ids + [f'%"{sg}"%', limit_creatures])
    creature_rows = [db.parse_card_row(r) for r in cursor.fetchall()]

    return sorted_payoffs, creature_rows


_COLOR_WORD_TO_CODE = {
    "white": "W",
    "blue": "U",
    "black": "B",
    "red": "R",
    "green": "G",
}


def is_off_color_hosed_card(card: dict[str, Any], allowed_colors: set[str]) -> bool:
    """Return True if a colorless card's spell-discount/trigger/anthem targets only off-color spells."""
    if card.get("color_identity"):
        # Colored cards (e.g. Planeshift Familiars like Nightscape Familiar) are legal and useful in-color
        return False
    oracle = str(card.get("oracle_text") or "").lower()
    if not oracle:
        return False
    clause_patterns = (
        r"((?:(?:white|blue|black|red|green)(?:\s+and\s+|\s*,\s*|\s+or\s+)?)+)\s+(?:(?:creature|instant|sorcery|enchantment|artifact|permanent)\s+)?spells?\s+you\s+cast\s+cost\b",
        r"\bwhenever\s+you\s+cast\s+an?\s+((?:(?:white|blue|black|red|green)(?:\s+and\s+|\s*,\s*|\s+or\s+)?)+)\s+(?:(?:instant|sorcery|creature|enchantment|artifact|permanent)(?:\s+or\s+(?:instant|sorcery|creature|enchantment|artifact|permanent))?\s+)?spell\b",
        r"((?:(?:white|blue|black|red|green)(?:\s+and\s+|\s*,\s*|\s+or\s+)?)+)\s+creatures?\s+you\s+control\s+get\b",
    )
    for pat in clause_patterns:
        for m in re.finditer(pat, oracle):
            colors_found = [
                _COLOR_WORD_TO_CODE[cw]
                for cw in re.findall(r"\b(white|blue|black|red|green)\b", m.group(1))
            ]
            if colors_found and all(c not in allowed_colors for c in colors_found):
                return True
    return False


def is_generic_tribal_choice_card(card: dict[str, Any]) -> bool:
    """Return True for non-land generic tribal payoff cards like Vanquisher's Banner / Herald's Horn / Icon of Ancestry.

    Excludes trigger doublers (Roaming Throne), board wipes (Crippling Fear, Raise the Palisade),
    and protection pieces (Steely Resolve) that are staples outside tribal decks.
    """
    tl = str(card.get("type_line") or "").lower()
    if "land" in tl:
        return False
    oracle = str(card.get("oracle_text") or "").lower()
    if not re.search(r"\bchoose\s+a\s+creature\s+type\b", oracle):
        return False
    if "triggers an additional time" in oracle or "get -3/-3" in oracle or "return all creatures" in oracle or "have shroud" in oracle:
        return False
    return any(k in oracle for k in (
        "of the chosen type get +",
        "of the chosen type cost {",
        "creature spell of the chosen type",
        "creature of the chosen type",
        "look at the top card of your library",
        "put a charge counter",
    ))


def is_free_cast_counter_hoser(card: dict[str, Any]) -> bool:
    """Return True for symmetrical free-spell counters like Vexing Bauble that nonbo with Possibility Storm.

    Preserves opponent-only hatebears (Lavinia, Boromir) that do not counter your own free casts.
    """
    oracle = str(card.get("oracle_text") or "").lower()
    return (
        "no mana was spent to cast it" in oracle
        and "counter that spell" in oracle
        and "opponent" not in oracle
    )


# Proven format-legal archetype payoff staples (ordered by mechanical impact)
ARCHETYPE_PAYOFF_STAPLES: dict[str, list[str]] = {
    "spell_redirect_search": [
        "Possibility Storm",
        "Blood Funnel",
        "Planar Chaos",
        "Nullstone Gargoyle",
        "Ice Cave",
        "Void Mirror",
        "Praetor's Grasp",
        "Thada Adel, Acquisitor",
        "Gonti, Lord of Luxury",
    ],
    "death_triggers": [
        "Blood Artist",
        "Zulaport Cutthroat",
        "Bastion of Remembrance",
        "Cruel Celebrant",
        "Elas il-Kor, Sadistic Pilgrim",
        "Mayhem Devil",
        "Pitiless Plunderer",
        "Syr Konrad, the Grim",
        "Falkenrath Noble",
        "Vindictive Vampire",
        "Poison-Tip Archer",
        "Judith, the Scourge Diva",
        "Mirkwood Bats",
        "Grim Haruspex",
        "Midnight Reaper",
        "Harvester of Souls",
    ],
    "discard_payoff": [
        "Waste Not",
        "Liliana's Caress",
        "Megrim",
        "Raiders' Wake",
        "Fell Specter",
        "Archfiend of Ifnir",
        "Sangromancer",
        "Faith of the Devoted",
        "Geth's Grimoire",
        "Bone Miser",
        "Tinybones, Trinket Thief",
    ],
    "hellbent_madness": [
        "Containment Construct",
        "Conspiracy Theorist",
        "Bag of Holding",
        "Currency Converter",
        "Glint-Horn Buccaneer",
        "Fiery Temper",
        "Anje's Ravager",
        "Grafted Skullcap",
        "Avaricious Dragon",
        "Squee, Goblin Nabob",
        "Library of Leng",
    ],
    "counters_plus": [
        "Hardened Scales",
        "Branching Evolution",
        "Ozolith, the Shattered Spire",
        "Kami of Whispered Hopes",
        "Winding Constrictor",
        "Evolution Sage",
        "Flux Channeler",
        "Inexorable Tide",
        "Tekuthal, Inquiry Dominus",
        "Deepglow Skate",
        "Rhythm of the Wild",
        "Inspiring Call",
        "Doubling Season",
        "The Ozolith",
    ],
    "mass_reanimation": [
        "Living Death",
        "Patriarch's Bidding",
        "Victimize",
        "Reanimate",
        "Rise of the Dark Realms",
        "Twilight's Call",
        "Haunting Voyage",
        "Dread Return",
        "Unburial Rites",
        "Necromantic Selection",
        "Command the Dreadhorde",
        "Beacon of Unrest",
        "Zombify",
        "Vigor Mortis",
        "Incarnation Technique",
        "Bringer of the Last Gift",
    ],
    "hand_size": [
        "Psychosis Crawler",
        "Body of Knowledge",
        "Sturmgeist",
        "Empyrial Plate",
        "Wizard Class",
        "Chasm Skulker",
        "Proft's Eidetic Memory",
        "Ivory Tower",
        "Venser's Journal",
        "Well of Lost Dreams",
        "Thought Vessel",
        "Decanter of Endless Water",
    ],
    "lifegain": [
        "Soul Warden",
        "Well of Lost Dreams",
        "Marauding Blight-Priest",
        "Witch of the Moors",
        "Veinwitch Coven",
        "Starscape Cleric",
        "Defiant Bloodlord",
        "Epicure of Blood",
        "Drogskol Reaver",
        "Vito, Thorn of the Dusk Rose",
        "Sanguine Bond",
        "Aetherflux Reservoir",
        "Ivory Tower",
        "Dina, Soul Steeper",
        "Enduring Tenacity",
    ],
    "commander_damage_death": [
        "Basilisk Collar",
        "Gorgon's Head",
        "Gorgon Flail",
        "Falthis, Shadowcat Familiar",
        "The Masamune",
        "Waltz of Rage",
        "Chandra's Ignition",
        "Viridian Longbow",
        "Archetype of Finality",
        "Death Pits of Rath",
        "Nemesis Mask",
        "Grappling Hook",
        "Lure",
        "Arcbond",
        "Thornbite Staff",
        "Fire Whip",
        "Power of Fire",
        "Quietus Spike",
        "Vorpal Sword",
        "Zagras, Thief of Heartbeats",
        "Rune of Mortality",
        "Agent of the Shadow Thieves",
        "Scourge of the Throne",
        "Combat Celebrant",
        "Seize the Day",
        "World at War",
        "Saryth, the Viper's Fang",
        "Ohran Frostfang",
    ],
    "token_payoff": [
        "Warstorm Surge",
        "Overwhelming Stampede",
        "Beastmaster Ascension",
        "Shamanic Revelation",
        "Bower Passage",
        "Gaea's Anthem",
        "Sylvan Anthem",
        "Mirkwood Bats",
        "Bastion of Remembrance",
        "Parallel Lives",
    ],
    "group_slug_bleed": [
        "Sanctum of Stone Fangs",
        "Creeping Bloodsucker",
        "Night Market Lookout",
        "Vicious Rumors",
        "God-Pharaoh's Statue",
        "Forsaken Monument",
        "Wurmcoil Engine",
    ],
    "draw_punish_wheels": [
        "Psychosis Crawler",
        "Underworld Dreams",
        "Spiteful Visions",
        "Fate Unraveler",
        "Windfall",
        "Whispering Madness",
        "Dark Deal",
        "Wheel of Misfortune",
        "Waste Not",
        "Liliana's Caress",
        "Megrim",
        "Peer into the Abyss",
        "Ominous Seas",
    ],
    "defender": [
        "Assault Formation",
        "High Alert",
        "Rolling Stones",
        "Tetsuko Umezawa, Fugitive",
        "Axebane Guardian",
        "Overgrown Battlement",
        "Wall of Omens",
        "Wall of Blossoms",
        "Wall of Denial",
        "Stalwart Shield-Bearers",
        "Tower Defense",
        "Slaughter the Strong",
        "Dusk // Dawn",
        "Crashing Drawbridge",
        "Drift of Phantasms",
        "Sunscape Familiar",
    ],
    "landfall": [
        "Oracle of Mul Daya",
        "Ramunap Excavator",
        "Tatyova, Benthic Druid",
        "Scute Swarm",
        "Lotus Cobra",
        "Tireless Provisioner",
        "Felidar Retreat",
        "Wayward Swordtooth",
        "Mina and Denn, Wildborn",
        "Ancient Greenwarden",
        "Moraug, Fury of Akoum",
        "Azusa, Lost but Seeking",
        "Aesi, Tyrant of Gyre Strait",
        "Avenger of Zendikar",
        "Rampaging Baloths",
        "Retreat to Coralhelm",
        "Omnath, Locus of Rage",
        "Exploration",
        "Dryad of the Ilysian Grove",
    ],
    "bounce_recast": [
        "Shrieking Drake",
        "Whitemane Lion",
        "Stonecloaker",
        "Beast Whisperer",
        "Soul Warden",
        "Kor Skyfisher",
        "Lotus Cobra",
        "Guardian Project",
        "Cloud of Faeries",
        "Peregrine Drake",
        "Dream Stalker",
        "Soul of the Harvest",
        "Primordial Sage",
        "Intruder Alarm",
        "The Great Henge",
    ],
    "evasive_ninjutsu": [
        "Changeling Outcast",
        "Slither Blade",
        "Triton Shorestalker",
        "Ornithopter",
        "Memnite",
        "Ingenious Infiltrator",
        "Silver-Fur Master",
        "Moon-Circuit Hacker",
        "Prosperous Thief",
        "Thousand-Faced Shadow",
        "Fallen Shinobi",
        "Mist-Syndicate Naga",
        "Tormented Soul",
        "Gudul Lurker",
        "Gingerbrute",
        "Siren Stormtamer",
        "Faerie Seer",
        "Tetsuko Umezawa, Fugitive",
        "Ninja of the Deep Hours",
        "Arcane Adaptation",
    ],
    "attack_triggers": [
        "Blade Historian",
        "Angrath's Marauders",
        "General Ferrous Rokiric",
        "Adeline, Resplendent Cathar",
        "Loyal Apprentice",
        "Goblin Rabblemaster",
        "Legion Warboss",
        "Skyknight Vanguard",
        "Gingerbrute",
        "Signal Pest",
        "Goldnight Commander",
        "Lena, Selfless Champion",
        "Geist-Honored Monk",
        "Rionya, Fire Dancer",
        "Thalia's Lieutenant",
        "Krenko, Tin Street Kingpin",
        "Silverwing Squadron",
    ],
    "enchantress": [
        "Enchantress's Presence",
        "Mesa Enchantress",
        "Satyr Enchanter",
        "Setessan Champion",
        "Eidolon of Blossoms",
        "Verduran Enchantress",
        "Sanctum Weaver",
        "Destiny Spinner",
        "Sterling Grove",
        "Sigil of the Empty Throne",
        "Archon of Sun's Grace",
        "Jukai Naturalist",
        "Herald of the Pantheon",
    ],
    "blink_etb": [
        "Panharmonicon",
        "Soulherder",
        "Teleportation Circle",
        "Strionic Resonator",
        "Ephemerate",
        "Cloudshift",
        "Conjurer's Closet",
        "Mulldrifter",
        "Cloudblazer",
        "Archaeomancer",
        "Coiling Oracle",
        "Risen Reef",
        "Wood Elves",
        "Springbloom Druid",
        "Eternal Witness",
        "Ravenous Chupacabra",
        "Reflector Mage",
        "Deadeye Navigator",
    ],
    "heroic_spellslinger": [
        "Defiant Strike",
        "Expedite",
        "Crimson Wisps",
        "Shelter",
        "Gods Willing",
        "Young Pyromancer",
        "Monastery Mentor",
        "Guttersnipe",
        "Zada, Hedron Grinder",
        "Fists of Flame",
        "Psychotic Fury",
        "Kessig Flamebreather",
        "Tenth District Legionnaire",
    ],
    "exile_treasure": [
        "Marionette Master",
        "Marionette Apprentice",
        "Reckless Fireweaver",
        "Mayhem Devil",
        "Nadier's Nightblade",
        "Mirkwood Bats",
        "Wild-Magic Sorcerer",
        "Professional Face-Breaker",
        "Storm-Kiln Artist",
        "Laelia, the Blade Reforged",
        "Disciple of the Vault",
        "Juri, Master of the Revue",
        "Xorn",
        "Passionate Archaeologist",
    ],
    "creature_etb_swarm": [
        "Impact Tremors",
        "Witty Roastmaster",
        "Molten Gatekeeper",
        "Krenko, Mob Boss",
        "Siege-Gang Commander",
        "Beetleback Chief",
        "Pia and Kiran Nalaar",
        "Goblin Bombardment",
        "Torbran, Thane of Red Fell",
        "Dragon Fodder",
        "Krenko's Command",
        "Hordeling Outburst",
        "Anax, Hardened in the Forge",
    ],
    "graveyard_permanents": [
        "Spore Frog",
        "Sakura-Tribe Elder",
        "Eternal Witness",
        "Plaguecrafter",
        "Seal of Primordium",
        "Kaya's Ghostform",
        "Syr Konrad, the Grim",
        "Pernicious Deed",
        "Wayfarer's Bauble",
        "Mulldrifter",
        "Underrealm Lich",
    ],
    "topdeck_library_manip": [
        "Brainstorm",
        "Ponder",
        "Preordain",
        "Scroll Rack",
        "Sensei's Divining Top",
        "Sylvan Library",
        "Future Sight",
        "Magus of the Future",
        "The Reality Chip",
        "Crystal Ball",
        "Soothsaying",
        "Mystic Speculation",
        "Courser of Kruphix",
        "Augur of Autumn",
        "Experimental Frenzy",
        "Bolas's Citadel",
        "Opt",
        "Consider",
        "Serum Visions",
        "Portent",
        "Predict",
        "Eligeth, Crossroads Augur",
        "Eyes Everywhere",
        "Netherese Puzzle-Ward",
        "Precognition Field",
        "One with the Multiverse",
        "Reason // Believe",
        "Noxious Revival",
        "Reclaim",
    ],
    "combat_damage_to_player": [
        "Whispersilk Cloak",
        "Trailblazer's Boots",
        "Aqueous Form",
        "Key to the City",
        "Prowler's Helm",
        "Slip Through Space",
        "Distortion Strike",
        "Artful Dodge",
        "Dauthi Embrace",
        "Brotherhood Regalia",
        "Winged Boots",
        "Fireshrieker",
        "Duelist's Heritage",
        "Flaming Fist",
        "Battle Mastery",
        "Embercleave",
        "Silverblade Paladin",
        "Temur Battle Rage",
        "Lizard Blades",
        "Combat Celebrant",
        "Port Razer",
        "Seize the Day",
        "World at War",
        "Scourge of the Throne",
        "Dictate of the Twin Gods",
        "Gratuitous Violence",
        "Spirit Mantle",
        "Unquestioned Authority",
        "Steel of the Godhead",
        "Fleetfeather Sandals",
        "Hot Soup",
    ],
    "spellslinger": [
        "Guttersnipe",
        "Young Pyromancer",
        "Talrand, Sky Summoner",
        "Murmuring Mystic",
        "Monastery Mentor",
        "Third Path Iconoclast",
        "Storm-Kiln Artist",
        "Archmage Emeritus",
        "Veyran, Voice of Duality",
        "Kess, Dissident Mage",
        "Goblin Electromancer",
        "Nightscape Familiar",
        "Fiery Inscription",
        "Erebor Flamesmith",
        "Firebrand Archer",
        "Thermo-Alchemist",
        "Kessig Flamebreather",
        "Coruscation Mage",
        "Crackling Drake",
        "Frantic Search",
        "Faithless Looting",
        "Consider",
        "Opt",
        "Ponder",
        "Preordain",
    ],
    "equipment_voltron": [
        "Puresteel Paladin",
        "Sram, Senior Edificer",
        "Sigarda's Aid",
        "Forge Anew",
        "Brass Squire",
        "Open the Armory",
        "Nettlecyst",
        "Cranial Plating",
        "All That Glitters",
        "Swiftfoot Boots",
        "Masterwork of Ingenuity",
        "Loxodon Warhammer",
        "Behemoth Sledge",
        "Danitha Capashen, Paragon",
        "Bruenor Battlehammer",
        "Armory Automaton",
        "Reyav, Master Smith",
        "Koll, the Forgemaster",
        "Astor, Bearer of Blades",
        "Colossus Hammer",
        "Sword of the Animist",
        "Mask of Memory",
    ],
    "artifact_matters": [
        "Foundry Inspector",
        "Jhoira's Familiar",
        "Etherium Sculptor",
        "Enthusiastic Mechanaut",
        "Padeem, Consul of Innovation",
        "Sai, Master Thopterist",
        "Emry, Lurker of the Loch",
        "Jhoira, Weatherlight Captain",
        "Thought Monitor",
        "Thoughtcast",
        "Shimmer Dragon",
        "Kappa Cannoneer",
        "Myr Battlesphere",
        "Reckless Fireweaver",
        "Ingenious Artillerist",
        "Hedron Detonator",
        "Marionette Apprentice",
        "Disciple of the Vault",
        "Mirrodin Besieged",
        "Efficient Construction",
        "Scrap Trawler",
        "Myr Retriever",
        "Junk Diver",
    ],
    "graveyard_value": [
        "Stitcher's Supplier",
        "Satyr Wayfinder",
        "Grisly Salvage",
        "Mulch",
        "Millikin",
        "Deranged Assistant",
        "Perpetual Timepiece",
        "Syr Konrad, the Grim",
        "Kessig Cagebreakers",
        "Old Stickfingers",
        "Eternal Witness",
        "Timeless Witness",
        "Skullwinder",
        "Victimize",
        "Dread Return",
        "Unburial Rites",
        "Life from the Loam",
    ],
    "card_draw_engine": [
        "Psychosis Crawler",
        "Chasm Skulker",
        "Proft's Eidetic Memory",
        "Wizard Class",
        "Jolrael, Mwonvuli Recluse",
        "Ominous Seas",
        "Oneirophage",
        "Faerie Vandal",
        "Nadir Kraken",
        "Body of Knowledge",
        "Sturmgeist",
        "Thought Vessel",
        "Decanter of Endless Water",
        "Lorescale Coatl",
        "Empyrial Plate",
    ],
    "self_discard_looting": [
        "Containment Construct",
        "Conspiracy Theorist",
        "Archfiend of Ifnir",
        "Feast of Sanity",
        "Drake Haven",
        "Faith of the Devoted",
        "Currency Converter",
        "Bag of Holding",
        "Shadow of the Grave",
        "Library of Leng",
        "Oskar, Rubbish Reclaimer",
        "Anje's Ravager",
        "Big Score",
        "Unexpected Windfall",
        "Thrill of Possibility",
        "Cathartic Reunion",
        "Faithless Looting",
        "Frantic Search",
    ],
    "planeswalker_superfriends": [
        "Oath of Teferi",
        "The Chain Veil",
        "Ichormoon Gauntlet",
        "Flux Channeler",
        "Evolution Sage",
        "Deepglow Skate",
        "Carth the Lion",
        "Lae'zel, Vlaakith's Champion",
        "Djeru, With Eyes Open",
        "Call the Gatewatch",
        "Ignite the Beacon",
        "Oath of Gideon",
        "Oath of Nissa",
        "Contentious Plan",
        "Experimental Augury",
        "Tekuthal, Inquiry Dominus",
        "Throne of Geth",
    ],
    "burn_group_slug": [
        "Torbran, Thane of Red Fell",
        "Fiendish Duo",
        "Dictate of the Twin Gods",
        "Gratuitous Violence",
        "Mechanized Warfare",
        "Roiling Vortex",
        "Sulfuric Vortex",
        "Rampaging Ferocidon",
        "Harsh Mentor",
        "Sanctum of Stone Fangs",
        "Court of Ire",
        "Mogis, God of Slaughter",
        "Syr Konrad, the Grim",
        "Coruscation Mage",
        "Erebor Flamesmith",
        "Firebrand Archer",
        "Kessig Flamebreather",
        "Guttersnipe",
        "Impact Tremors",
    ],
    "exile_cascade": [
        "Laelia, the Blade Reforged",
        "Prosper, Tome-Bound",
        "Vega, the Watcher",
        "Plargg and Nassari",
        "Iraxxa, Empress of Mars",
        "Flamekin Herald",
        "Imoti, Celebrant of Bounty",
        "The Flux",
        "Memory Worm",
        "Commander Liara Portyr",
        "Wild-Magic Sorcerer",
        "Nalfeshnee",
    ],
    "extra_combat_aggro": [
        "Combat Celebrant",
        "Port Razer",
        "Seize the Day",
        "World at War",
        "Scourge of the Throne",
        "Response // Resurgence",
        "Waves of Aggression",
        "Fury of the Horde",
        "Angrath's Marauders",
        "Berserkers' Onslaught",
        "Duelist's Heritage",
        "Flaming Fist",
        "Godo, Bandit Warlord",
        "Moraug, Fury of Akoum",
    ],
    "mana_big_spells": [
        "Gilanra, Caller of Wirewood",
        "Imoti, Celebrant of Bounty",
        "Up the Beanstalk",
        "Garruk's Uprising",
        "Elemental Bond",
        "Return of the Wildspeaker",
        "Goreclaw, Terror of Qal Sisma",
        "Gilded Lotus",
        "Hedron Archive",
        "Worn Powerstone",
        "Mana Reflection",
        "Unbound Flourishing",
        "Skyshroud Claim",
        "Explosive Vegetation",
    ],
    "copy_clone_effects": [
        "Clone",
        "Clever Impersonator",
        "Spark Double",
        "Sakashima of a Thousand Faces",
        "Sakashima the Impostor",
        "Phyrexian Metamorph",
        "Mirror Image",
        "Flesh Duplicate",
        "Irenicus's Vile Duplication",
        "Auton Soldier",
        "Quantum Misalignment",
        "Rite of Replication",
        "Cackling Counterpart",
        "Quasiduplicate",
        "Twinflame",
        "Heat Shimmer",
        "Electroduplicate",
        "Jaxis, the Troublemaker",
        "Brudiclad, Telchor Engineer",
        "Saheeli Rai",
        "Twinning Staff",
        "Double Vision",
        "Swarm Intelligence",
        "Mirari",
        "Expansion // Explosion",
        "Narset's Reversal",
        "Helm of the Host",
        "Blade of Selves",
        "Sundering Growth",
        "Druid's Deliverance",
        "Rootborn Defenses",
        "Full Flowering",
        "Second Harvest",
        "Mirror Box",
    ],
    "aura_voltron": [
        "Kor Spiritdancer",
        "Sram, Senior Edificer",
        "Mesa Enchantress",
        "Setessan Champion",
        "Eidolon of Blossoms",
        "Satyr Enchanter",
        "Danitha Capashen, Paragon",
        "Transcendent Envoy",
        "Starnheim Courser",
        "Hero of Iroas",
        "Starfield Mystic",
        "Open the Armory",
        "Heliod's Pilgrim",
        "Sovereigns of Lost Alara",
        "Three Dreams",
        "Retether",
        "Mantle of the Ancients",
        "Open the Vaults",
        "Light-Paws, Emperor's Voice",
        "Umbra Mystic",
        "Danitha, New Benalia's Light",
        "Karametra's Blessing",
        "All That Glitters",
        "Ethereal Armor",
        "Sage's Reverie",
        "Battle Mastery",
        "Eldrazi Conscription",
        "Steel of the Godhead",
        "Spirit Mantle",
        "Unquestioned Authority",
        "Aqueous Form",
        "Corrupted Conscience",
        "Hyena Umbra",
        "Eel Umbra",
        "Shielded by Faith",
        "Timely Ward",
        "Indestructibility",
        "Gift of Immortality",
        "Curator's Ward",
        "Spectra Ward",
        "Demonic Embrace",
        "Unholy Indenture",
        "Kaya's Ghostform",
        "Audacity",
        "Madcap Skills",
        "Bear Umbra",
        "Boar Umbra",
        "Snake Umbra",
        "Spider Umbra",
        "Angelic Destiny",
        "Gryff's Boon",
        "Rancor",
        "Ancestral Mask",
        "Alpha Authority",
        "Canopy Cover",
        "Winds of Rath",
        "Brilliant Restoration",
    ],
    "experience_counters": [
        "Flux Channeler",
        "Evolution Sage",
        "Thrummingbird",
        "Contentious Plan",
        "Experimental Augury",
        "Lae'zel, Vlaakith's Champion",
        "Vorinclex, Monstrous Raider",
        "Staff of Compleation",
        "Tekuthal, Inquiry Dominus",
        "Inexorable Tide",
        "Grateful Apparition",
    ],
    "legendary_historic_matters": [
        "Relic of Legends",
        "Honor-Worn Shaku",
        "Time of Need",
        "Search for Glory",
        "Board the Weatherlight",
        "Flowering of the White Tree",
        "Heroes' Podium",
        "Day of Destiny",
        "Urza's Ruinous Blast",
        "Primevals' Glorious Rebirth",
        "Reki, the History of Kamigawa",
        "Shanid, Sleepers' Scourge",
        "Kethis, the Hidden Hand",
        "Arvad the Cursed",
        "Jhoira, Weatherlight Captain",
        "Bard Class",
        "Gwenna, Eyes of Gaea",
        "Cadric, Soul Kindler",
        "Ratadrabik of Urborg",
        "Teshar, Ancestor's Apostle",
        "Kolvori, God of Kinship",
        "Weatherlight",
        "Dihada, Binder of Wills",
        "Esika, God of the Tree",
        "Jodah's Codex",
        "Yoshimaru, Ever Faithful",
        "General's Enforcer",
        "Skrelv, Defector Mite",
    ],
    "kicked_spell_cast": [
        "Rumbling Aftershocks",
        "Vine Gecko",
        "Elfhame Druid",
        "Bloodstone Goblin",
        "Coralhelm Chronicler",
        "Lullmage's Familiar",
        "Merfolk Falconer",
        "Risen Riptide",
        "Volshe Tideturner",
        "Roost of Drakes",
        "Everflowing Chalice",
        "Skyclave Relic",
        "Vastwood Surge",
        "Grow from the Ashes",
        "Primal Growth",
        "Burst Lightning",
        "Fight with Fire",
        "Comet Storm",
        "Molten Disaster",
        "Cinderclasm",
        "Inscription of Abundance",
        "Inscription of Insight",
        "Rite of Replication",
        "Maddening Cacophony",
        "Into the Roil",
        "Blink of an Eye",
        "Wolfbriar Elemental",
        "Joraga Warcaller",
        "Strength of the Tajuru",
        "Vines of Vastwood",
        "Saproling Migration",
        "Hunting Wilds",
    ],
}

# Dedicated tap-ping / deathtouch / untap staples injected ONLY for tap-ping targeted-death commanders
TAP_PING_DEATH_STAPLES: list[str] = [
    "Thornbite Staff",
    "Puppet Strings",
    "Sting, the Glinting Dagger",
    "Drumbellower",
    "Magewright's Stone",
    "Thousand-Year Elixir",
    "Basilisk Collar",
    "Gorgon's Head",
    "Gorgon Flail",
    "Rune of Mortality",
    "Falthis, Shadowcat Familiar",
]

# Spell-copy & token-spell staples injected ONLY for instant/sorcery copy or conspire commanders
SPELL_COPY_TOKEN_STAPLES: list[str] = [
    "Twinferno",
    "Increasing Vengeance",
    "Howl of the Horde",
    "Dual Strike",
    "Reverberate",
    "Krenko's Command",
    "Dragon Fodder",
    "Hordeling Outburst",
    "Chatterstorm",
    "Saproling Migration",
    "Sprout Swarm",
    "Empty the Warrens",
    "Tempt with Vengeance",
]

ARCHETYPE_FLOOR_MIN: dict[str, int] = {
    "spell_redirect_search": 4,
    "death_triggers": 4,
    "discard_payoff": 3,
    "hellbent_madness": 4,
    "counters_plus": 4,
    "mass_reanimation": 5,
    "hand_size": 3,
    "lifegain": 2,
    "token_payoff": 3,
    "group_slug_bleed": 3,
    "draw_punish_wheels": 5,
    "defender": 6,
    "landfall": 5,
    "bounce_recast": 5,
    "evasive_ninjutsu": 6,
    "attack_triggers": 5,
    "enchantress": 5,
    "blink_etb": 5,
    "heroic_spellslinger": 5,
    "exile_treasure": 5,
    "creature_etb_swarm": 5,
    "graveyard_permanents": 4,
    "commander_damage_death": 3,
    "topdeck_library_manip": 4,
    "combat_damage_to_player": 4,
    "spellslinger": 4,
    "equipment_voltron": 4,
    "artifact_matters": 4,
    "graveyard_value": 3,
    "card_draw_engine": 3,
    "self_discard_looting": 3,
    "planeswalker_superfriends": 4,
    "burn_group_slug": 3,
    "exile_cascade": 4,
    "extra_combat_aggro": 3,
    "mana_big_spells": 3,
    "copy_clone_effects": 4,
    "aura_voltron": 5,
    "experience_counters": 4,
    "legendary_historic_matters": 5,
    "kicked_spell_cast": 6,
}

# Thin-pool floor overrides applied at ultra_budget ($2.50/card cap) so floors remain achievable
ARCHETYPE_FLOOR_MIN_UB: dict[str, int] = {
    "draw_punish_wheels": 3,
    "mass_reanimation": 3,
    "spell_redirect_search": 3,
    "hellbent_madness": 3,
    "legendary_historic_matters": 3,
    "kicked_spell_cast": 6,
}

# Deterministic iteration order so core primary engines always secure floor slots first
ARCHETYPE_PRIORITY: list[str] = [
    "spell_redirect_search",
    "commander_damage_death",
    "kicked_spell_cast",
    "legendary_historic_matters",
    "draw_punish_wheels",
    "defender",
    "landfall",
    "bounce_recast",
    "evasive_ninjutsu",
    "attack_triggers",
    "enchantress",
    "blink_etb",
    "heroic_spellslinger",
    "exile_treasure",
    "creature_etb_swarm",
    "graveyard_permanents",
    "death_triggers",
    "discard_payoff",
    "hellbent_madness",
    "mass_reanimation",
    "counters_plus",
    "hand_size",
    "lifegain",
    "group_slug_bleed",
    "token_payoff",
    "topdeck_library_manip",
    "combat_damage_to_player",
    "copy_clone_effects",
    "aura_voltron",
    "equipment_voltron",
    "planeswalker_superfriends",
    "spellslinger",
    "artifact_matters",
    "exile_cascade",
    "graveyard_value",
    "self_discard_looting",
    "burn_group_slug",
    "extra_combat_aggro",
    "card_draw_engine",
    "mana_big_spells",
    "experience_counters",
]


def _order_archetypes(archetypes: set[str] | list[str]) -> list[str]:
    """Order detected archetypes deterministically with tribal entries right after core non-tribal payoffs."""
    arch_set = set(archetypes)
    ordered = [a for a in ARCHETYPE_PRIORITY if a in arch_set]
    tribes = sorted(a for a in arch_set if a.startswith("tribal:"))
    extras = sorted(a for a in arch_set if a not in ARCHETYPE_PRIORITY and not a.startswith("tribal:"))
    # Put tribal ahead of secondary token_payoff & combat_damage_to_player so tribal lords always secure slots first
    tribes_and_extras = tribes + extras
    if tribes:
        for anchor in ("token_payoff", "topdeck_library_manip", "combat_damage_to_player"):
            if anchor in ordered:
                idx = ordered.index(anchor)
                return ordered[:idx] + tribes + ordered[idx:] + extras
    return ordered + tribes_and_extras


def detect_commander_archetypes(
    commander: dict[str, Any],
    cmd_vec: Any = None,
    prompt_tokens: set[str] | None = None,
    intents: dict[str, Any] | None = None
) -> set[str]:
    """Deterministically detect all mechanical archetypes from commander rules text and CardVector."""
    if cmd_vec is None:
        cmd_vec = compile_card_vector(commander)
    cmd_o = str(commander.get("oracle_text") or "").lower()
    cmd_text = f"{commander.get('name', '')} {cmd_o}".lower()
    pt = prompt_tokens or set()
    archetypes: set[str] = set()

    if is_spell_redirect_search_commander(cmd_vec):
        archetypes.add("spell_redirect_search")

    if is_cmd_damage_death_commander(cmd_vec):
        archetypes.add("commander_damage_death")

    # Death / sacrifice / death-trigger doubling (Teysa "dying", Korvold "sacrifice a permanent", Tergrid)
    # Exclude self-return-on-death Gods (e.g. The Locust God, The Scarab God) so they don't build aristocrats shells
    cmd_o_death_check = strip_self_return_death_clauses(cmd_o)
    _cmd_full_name = str(commander.get("name") or "").lower().strip()
    if _cmd_full_name:
        cmd_o_death_check = re.sub(
            r"when\s+" + re.escape(_cmd_full_name) + r"\s+dies,\s*return\s+(?:it|" + re.escape(_cmd_full_name) + r")\s+to\s+its\s+owner'?s\s+hand[^\n.]*\.?",
            "",
            cmd_o_death_check,
        )
    only_self_return_death = (
        cmd_o_death_check != cmd_o
        and not bool(re.search(r"\b(?:dies|dying)\b", cmd_o_death_check))
        and not bool(re.search(r"\bsacrifices?\s+(?:a|another|one\s+or\s+more|an)\s+(?:nontoken\s+)?(?:creature|permanent|spirit|zombie|goblin|vampire|elf|token)\b", cmd_o_death_check))
    )
    if (
        (not only_self_return_death and ("creature_dies" in cmd_vec.inputs or "creature_dies" in cmd_vec.outputs))
        or bool(re.search(r"\b(?:dies|dying)\b", cmd_o_death_check))
        or bool(re.search(r"\bsacrifices?\s+(?:a|another|one\s+or\s+more|an)\s+(?:nontoken\s+)?(?:creature|permanent|spirit|zombie|goblin|vampire|elf|token)\b", cmd_o_death_check))
        or (intents and intents.get("is_sacrifice"))
        or "aristocrats" in pt
    ):
        archetypes.add("death_triggers")

    # Exclude Kozilek counterspell cost and pure self-discard/looting/connive (Rielle, Raffine, Varina)
    if "discard a card with mana value" not in cmd_o and (
        "more cards in hand than each opponent" in cmd_o
        or "one or fewer cards in hand" in cmd_o
        or "madness" in cmd_o
        or bool(re.search(r"\b(?:opponent|each\s+player|that\s+player|target\s+player)\s+discards?\b", cmd_o))
    ):
        archetypes.add("discard_payoff")

    if (
        "one or fewer cards in hand" in cmd_o
        or "no cards in hand" in cmd_o
        or "hellbent" in cmd_o
        or "discard a card:" in cmd_o
        or "madness" in pt
    ):
        archetypes.add("hellbent_madness")

    # Counters require counters as the plan (proliferate, enters-with, scaling, multi-creature) — NOT Korvold self-reward
    if has_counter_plan(cmd_o) or (intents and intents.get("is_counters")):
        archetypes.add("counters_plus")

    if (
        ("graveyard" in cmd_o and ("spirit" in cmd_o or "creature card" in cmd_o) and "may cast" not in cmd_o)
        or "reanimate" in pt
        or "reanimator" in pt
    ):
        archetypes.add("mass_reanimation")

    if (
        "cards in your hand" in cmd_o
        or "more cards in hand" in cmd_o
        or "hand size" in cmd_o
    ):
        archetypes.add("hand_size")

    # Tightened lifegain: exclude incidental gain-life bonuses (Omnath, Queza, Lathril, Sythis)
    if (
        "whenever you gain life" in cmd_o
        or "for each 1 life you gained" in cmd_o
        or "life you gained" in cmd_o
        or "you gain x life" in cmd_o
    ):
        archetypes.add("lifegain")

    if (
        "token_created" in cmd_vec.outputs
        or ("token" in cmd_o and "create" in cmd_o)
        or (intents and intents.get("is_tokens"))
    ):
        archetypes.add("token_payoff")

    if (
        "lost life this turn" in cmd_o
        or ("adds {c}{c}" in cmd_o and "opponent" in cmd_o)
    ):
        archetypes.add("group_slug_bleed")

    # --- New generalized archetypes derived from oracle trigger structure ---
    if (
        bool(re.search(r"whenever\s+(?:an\s+opponent|a\s+player)\s+draws\s+a\s+card", cmd_o))
        or "each player draws an additional card" in cmd_o
        or bool(re.search(r"whenever\s+you\s+draw\s+a\s+card[^\n]*(?:loses?\s+\d+\s+life|deals?\s+\d+\s+damage)", cmd_o))
        or "wheel" in pt
        or "wheels" in pt
    ):
        archetypes.add("draw_punish_wheels")

    if (
        bool(re.search(r"\bwith\s+defender\b", cmd_o))
        or (bool(re.search(r"toughness\s+rather\s+than\s+(?:its|their)\s+power", cmd_o)) and "defender" in cmd_o)
        or bool(re.search(r"defender[^\n]*toughness", cmd_o))
        or "defender" in pt
        or "walls" in pt
    ):
        archetypes.add("defender")

    for tribe in detect_commander_tribes(commander):
        archetypes.add(f"tribal:{tribe}")

    if (
        "landfall" in cmd_o
        or bool(re.search(r"whenever\s+a\s+land(?:\s+you\s+control)?\s+enters", cmd_o))
        or "play an additional land" in cmd_o
        or (intents and intents.get("is_landfall"))
    ):
        archetypes.add("landfall")

    if (
        "whenever you cast a creature spell" in cmd_o
        or bool(re.search(r"return\s+(?:target|a|another)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand", cmd_o))
    ):
        archetypes.add("bounce_recast")

    if (
        "ninjutsu" in cmd_o
        or "unblocked attacker" in cmd_o
        or (
            bool(re.search(r"whenever\s+a\s+(?:creature|ninja|rogue|faerie)\s+you\s+control\s+deals\s+combat\s+damage\s+to\s+a\s+player", cmd_o))
            and not any(t in cmd_o for t in ("dinosaur", "dragon", "vampire"))
        )
    ):
        archetypes.add("evasive_ninjutsu")

    if (
        bool(re.search(r"whenever\s+(?:a\s+non-human\s+creature|one\s+or\s+more\s+creatures|a\s+creature|another\s+creature)\s+you\s+control\s+attacks?", cmd_o))
        or "if a creature attacking causes a triggered ability" in cmd_o
    ):
        archetypes.add("attack_triggers")

    if (
        "whenever you cast an enchantment" in cmd_o
        or "constellation" in cmd_o
        or "whenever an enchantment enters" in cmd_o
        or (intents and intents.get("is_enchantress"))
    ):
        archetypes.add("enchantress")

    if (
        "if a permanent entering causes a triggered ability" in cmd_o
        or bool(re.search(r"exile\s+(?:any\s+number\s+of\s+|up\s+to\s+\w+\s+|another\s+)?target\s+(?:nonland\s+)?(?:permanents?|creatures?)[^\n]*return[^\n]*battlefield", cmd_o))
        or (intents and intents.get("is_blink"))
    ):
        archetypes.add("blink_etb")

    if "whenever you cast an instant or sorcery spell that targets a creature you control" in cmd_o:
        archetypes.add("heroic_spellslinger")

    if bool(re.search(r"whenever\s+you\s+(?:play\s+a\s+card|cast\s+a\s+spell)\s+from\s+exile", cmd_o)):
        archetypes.add("exile_treasure")

    if bool(re.search(r"whenever\s+another\s+creature\s+you\s+control\s+enters[^\n]*(?:deals?\s+\d+\s+damage|loses?\s+\d+\s+life)", cmd_o)):
        archetypes.add("creature_etb_swarm")

    if bool(re.search(r"(?:play\s+a\s+land\s+and\s+)?cast\s+(?:a\s+permanent\s+spell|creature\s+spells)[^\n]*from\s+your\s+graveyard", cmd_o)):
        archetypes.add("graveyard_permanents")

    # --- Part 2: topdeck_library_manip & combat_damage_to_player (saboteur) ---
    if is_topdeck_commander(cmd_vec) and "attack_triggers" not in archetypes:
        archetypes.add("topdeck_library_manip")

    if is_saboteur_commander(cmd_vec) and not (archetypes & {"death_triggers", "commander_damage_death", "draw_punish_wheels", "evasive_ninjutsu"}):
        archetypes.add("combat_damage_to_player")

    if is_aura_commander(cmd_vec):
        archetypes.add("aura_voltron")

    if is_legendary_historic_commander(cmd_vec):
        archetypes.add("legendary_historic_matters")

    if is_kicker_payoff_commander(cmd_vec):
        archetypes.add("kicked_spell_cast")

    # --- Part 1: map remaining specific ontology events to real build-around archetypes ---
    non_innate_p = set(cmd_vec.produces.keys()) - cmd_vec.innate_produces
    cons_ev = set(cmd_vec.consumes.keys())
    all_spec_ev = non_innate_p | cons_ev

    if ("equipment_attach" in all_spec_ev and ("equipment" in cmd_o or "equip" in cmd_o)) or "equipment" in pt or "voltron" in pt:
        archetypes.add("equipment_voltron")

    if "planeswalker_loyalty" in all_spec_ev or (intents and intents.get("is_planeswalker_theme")):
        archetypes.add("planeswalker_superfriends")

    if (
        "legendary_historic_matters" not in archetypes
        and (
            "instant_sorcery_cast" in cons_ev
            or bool(re.search(r"\bmagecraft\b|whenever\s+you\s+cast\s+(?:an\s+instant|a\s+sorcery|a\s+noncreature|your\s+second\s+spell)", cmd_o))
        )
    ):
        archetypes.add("spellslinger")
    elif "legendary_historic_matters" in archetypes and (
        "instant_sorcery_cast" in cons_ev
        or bool(re.search(r"\bmagecraft\b|whenever\s+you\s+cast\s+(?:an\s+instant|a\s+sorcery|a\s+noncreature)", cmd_o))
    ):
        archetypes.add("spellslinger")

    if is_copy_clone_commander(cmd_vec) and "spell_redirect_search" not in archetypes:
        if "spellslinger" not in archetypes or "copy_clone_effects" in cmd_vec.produces:
            archetypes.add("copy_clone_effects")

    if is_experience_commander(cmd_vec):
        # Only add experience_counters for commanders that actually mention experience counters
        if "experience counter" in cmd_o:
            archetypes.add("experience_counters")

    # Draw-trigger token commanders (e.g., The Locust God, Alandra, Minn, Jolrael) get wheel/draw emphasis
    if re.search(r"whenever\s+you\s+draw\s+[^\n.]*create\s+(?:a|an|\d+|that\s+many)", cmd_o):
        archetypes.add("card_draw_engine")

    if (
        ({"artifact_cast", "artifact_etb", "artifact_dies", "non_treasure_artifact_token"} & all_spec_ev)
        and "spell_redirect_search" not in archetypes
        and ("artifact" in cmd_o or "non_treasure_artifact_token" in all_spec_ev)
    ):
        archetypes.add("artifact_matters")

    if "spell_from_exile" in all_spec_ev and "exile_treasure" not in archetypes and "spell_redirect_search" not in archetypes:
        archetypes.add("exile_cascade")

    # Fallback coverage for specific-event commanders with no primary archetype yet (avoids diluting existing decks)
    if not archetypes:
        if {"graveyard_fill", "graveyard_reanimate", "graveyard_permanent_cast"} & all_spec_ev:
            archetypes.add("graveyard_value")
        elif "card_discard_self" in all_spec_ev and "discard a card with mana value" not in cmd_o:
            archetypes.add("self_discard_looting")
        elif "life_loss_opponent" in all_spec_ev:
            archetypes.add("burn_group_slug")
        elif "attack_trigger" in all_spec_ev:
            archetypes.add("extra_combat_aggro")
        elif "targeted_creature_spell" in cons_ev:
            archetypes.add("spellslinger")
        elif "card_draw_self" in all_spec_ev or "hand_size_high" in cons_ev:
            archetypes.add("card_draw_engine")
        elif "mana_ramp" in all_spec_ev:
            archetypes.add("mana_big_spells")
        elif "spell_cast_any" in all_spec_ev:
            archetypes.add("spellslinger")
        elif "combat_damage_evasion" in all_spec_ev:
            archetypes.add("combat_damage_to_player")
        elif {"blink_flicker", "self_bounce"} & cons_ev:
            archetypes.add("blink_etb")

    return archetypes


def score_synergy(
    card: dict[str, Any],
    commander: dict[str, Any],
    prompt_tokens: set[str],
    win_con: str,
    bracket: int,
    intents: dict[str, Any] | None = None,
    cmd_vec: Any = None,
    archetypes: set[str] | list[str] | None = None,
    return_breakdown: bool = False
) -> float | tuple[float, float]:
    """Calculate objective synergy score combining directional trigger->payoff vectors and role rules."""
    name = card["name"].lower()
    oracle = card.get("oracle_text", "").lower()
    type_line = card.get("type_line", "").lower()
    types = [t.lower() for t in card.get("types", [])]
    subtypes = [s.lower() for s in card.get("subtypes", [])]
    cmd_name = commander["name"].lower()
    cmd_text = f"{commander['name']} {commander.get('oracle_text', '')}".lower()
    cmd_subtypes = [s.lower() for s in commander.get("subtypes", [])]
    cmc = card.get("cmc", 3.0)

    if cmd_vec is None:
        cmd_vec = compile_card_vector(commander)
    cand_vec = compile_card_vector(card)
    if archetypes is None:
        archetypes = detect_commander_archetypes(commander, cmd_vec=cmd_vec, prompt_tokens=prompt_tokens, intents=intents)
    arch_set = set(archetypes)

    mech_score = 0.0
    rank_score = 0.0
    matched_archetype = False

    # Directional mechanical synergy engine score (capped so staples & niche payoffs remain calibrated)
    # In Bracket 5 (cEDH), keep scoring lean and curve-first so high-CMC casual engines don't inflate avg CMC.
    if bracket < 5:
        pair_score, _, is_loop = evaluate_pairwise_synergy(cand_vec, cmd_vec, is_commander=True)
        if pair_score > 0.0:
            mech_score += min(200.0, pair_score * 0.65)
            matched_archetype = True
        if is_loop:
            mech_score += 25.0

        # Boost proven archetype payoff staples directly so they outrank generic fodder
        for arch in _order_archetypes(arch_set):
            if arch.startswith("tribal:"):
                continue
            arch_list = [s.lower() for s in ARCHETYPE_PAYOFF_STAPLES.get(arch, [])]
            if name in arch_list:
                pos = arch_list.index(name)
                mech_score += max(45.0, 95.0 - pos * 5.0)
                matched_archetype = True

    score = 0.0

    # 0. Planeswalker Theme & Multi-Activation Engine
    is_pw_theme = (intents.get("is_planeswalker_theme") if intents else ("planeswalker" in prompt_tokens or "superfriends" in prompt_tokens))
    is_multi_act = (intents.get("is_multi_activation") if intents else False)

    if is_pw_theme or is_multi_act:
        # A. All Planeswalkers (+55.0)
        if "planeswalker" in type_line:
            score += 55.0

        # B. Multi-activation & timing enablers (+75.0)
        multi_names = {
            "the chain veil", "oath of teferi", "ichormoon gauntlet", "displacer kitten",
            "teferi, temporal archmage", "teferi, master of time", "rings of brighthearth",
            "lithoform engine"
        }
        if name in multi_names or any(m in name for m in ["chain veil", "oath of teferi", "ichormoon", "displacer kitten"]):
            score += 75.0
        elif "loyalty abilities" in oracle or ("planeswalker" in oracle and ("activate" in oracle or "additional" in oracle)):
            score += 75.0

        # C. Proliferate / Counter Doubling (+45.0)
        prolif_names = {
            "deepglow skate", "doubling season", "vorinclex, monstrous raider",
            "flux channeler", "evolution sage", "inexorable tide", "karn's bastion",
            "contagion engine", "interplanar beacon"
        }
        if name in prolif_names or "proliferate" in oracle or "double the number of each kind of counter" in oracle:
            score += 45.0

        # D. Sweepers / Pillowfort protection (+35.0)
        prot_names = {
            "toxic deluge", "supreme verdict", "damnation", "cyclonic rift",
            "ghostly prison", "propaganda", "sphere of safety"
        }
        if name in prot_names or "creatures can't attack you" in oracle or ("destroy all creatures" in oracle and ("instant" in type_line or "sorcery" in type_line)):
            score += 35.0

    # Detect Big-Mana / Colorless Engine (e.g., Belbe, Zhulodok, Rakdos, Kozilek)
    is_big_mana_engine = (
        "adds {c}{c}" in cmd_text or "colorless mana" in cmd_text or
        "belbe" in cmd_name or "zhulodok" in cmd_name or "big mana" in prompt_tokens
    )

    # 1. Group Slug / Symmetric Bleed / Damage Catalysts
    if "opponent loses" in cmd_text or "damage to each opponent" in cmd_text or "lost life this turn" in cmd_text or "bleed" in prompt_tokens:
        if (
            "each opponent loses" in oracle or
            "damage to each opponent" in oracle or
            "each player loses" in oracle or
            "attacks, each opponent loses" in oracle or
            "becomes tapped, each opponent loses" in oracle or
            "deals 1 damage to each opponent" in oracle or
            "each opponent who doesn" in oracle or
            "deals 2 damage to each" in oracle
        ):
            score += 55.0
            # Extra bonus for cheap 1-2 CMC enablers that trigger on curve
            if cmc <= 2:
                score += 25.0

    # 2. Flash enablers for timing manipulation and phase mana consumption
    if is_big_mana_engine or "flash" in prompt_tokens:
        if (
            "as though they had flash" in oracle or
            "may cast spells this turn as though they had flash" in oracle or
            "may cast creature spells this turn as though they had flash" in oracle or
            ("flash" in oracle and ("colorless" in oracle or "artifact" in oracle)) or
            "flash" in card.get("keywords", [])
        ):
            score += 50.0

        # Big Colorless Bombs (CMC 6+)
        if cmc >= 6 and ("artifact" in types or "eldrazi" in subtypes or not card.get("color_identity")):
            score += 45.0

    # 3. Enchantress / Constellation
    if "enchantment" in cmd_text or "aura" in cmd_text or "enchantress" in prompt_tokens:
        if "enchantment" in type_line:
            score += 25.0
            if cmc <= 3:
                score += 15.0
        if "constellation" in oracle or "whenever you cast an enchantment" in oracle or "whenever an enchantment enters" in oracle:
            score += 45.0

    # 4. Blink / Flicker / ETB
    if ("exile" in cmd_text and ("return" in cmd_text or "enters" in cmd_text)) or "blink" in prompt_tokens or "flicker" in prompt_tokens:
        if ("when" in oracle or "whenever" in oracle) and ("enters the battlefield" in oracle or "enters" in oracle):
            score += 30.0
        if "exile target" in oracle and "return" in oracle:
            score += 40.0

    # 5. Spellslinger / Storm / Magecraft
    if "instant" in cmd_text or "sorcery" in cmd_text or "magecraft" in cmd_text or "spellslinger" in prompt_tokens:
        if "instant" in type_line or "sorcery" in type_line:
            score += 25.0
            if cmc <= 2:
                score += 15.0
        if "magecraft" in oracle or "whenever you cast an instant or sorcery" in oracle or "copy" in oracle:
            score += 40.0

    # 6. +1/+1 Counters / Proliferate (uses directional payoff_on_counter tag instead of self-name string check)
    if "counters_plus" in archetypes:
        if "payoff_on_counter" in cand_vec.tags:
            score += 55.0
        elif "+1/+1 counter" in oracle:
            score += 25.0

    # 7. Tokens / Go-Wide (uses directional payoff_on_tokens tag)
    if "token_payoff" in archetypes:
        if "payoff_on_tokens" in cand_vec.tags:
            score += 50.0
        elif "create" in oracle and "token" in oracle:
            score += 25.0

    # 8. Landfall / Mass Lands
    if "land enters" in cmd_text or "additional land" in cmd_text or "landfall" in cmd_text or "landfall" in prompt_tokens:
        if "landfall" in oracle or "whenever a land enters" in oracle:
            score += 40.0
        if "play an additional land" in oracle or "search your library for a land" in oracle:
            score += 30.0

    # 9. Sacrifice / Aristocrats — prioritize directional death payoffs over sacrifice-as-a-cost fodder
    if "death_triggers" in archetypes:
        if "payoff_on_death" in cand_vec.tags:
            score += 60.0
        elif "dies" in oracle or "dying" in oracle:
            score += 20.0
        elif "sacrifice" in oracle:
            score += 10.0

    # 10. Graveyard / Reanimation
    if "mass_reanimation" in archetypes or "graveyard" in cmd_text or "reanimate" in prompt_tokens:
        if "mass_reanimation" in cand_vec.tags:
            score += 60.0
        elif "return" in oracle and "graveyard" in oracle:
            score += 25.0
        elif "from your graveyard" in oracle:
            score += 18.0

    # 10b. Discard / Hellbent / Madness / Hand-size / Lifegain directional boosts
    if "discard_payoff" in arch_set and "payoff_on_discard" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "hellbent_madness" in arch_set and "payoff_on_hellbent" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "hand_size" in arch_set and "payoff_on_hand_size" in cand_vec.tags:
        score += 45.0
        matched_archetype = True
    if "lifegain" in arch_set and "payoff_on_lifegain" in cand_vec.tags:
        score += 45.0
        matched_archetype = True
    if "commander_damage_death" in arch_set and "payoff_on_cmd_damage_death" in cand_vec.tags:
        score += 15.0
        matched_archetype = True

    # 10c. New archetype directional boosts (prefer on-archetype cards over generic filler)
    if "draw_punish_wheels" in arch_set:
        if "payoff_on_opponent_draw" in cand_vec.tags or "payoff_on_discard" in cand_vec.tags:
            score += 60.0
            matched_archetype = True
    if "defender" in arch_set:
        if "payoff_on_defender" in cand_vec.tags:
            score += 70.0
            matched_archetype = True
        elif "is_defender_creature" in cand_vec.tags:
            score += 50.0
            matched_archetype = True
    if "landfall" in arch_set and "payoff_on_landfall" in cand_vec.tags:
        score += 60.0
        matched_archetype = True
    if "bounce_recast" in arch_set and "payoff_on_bounce_recast" in cand_vec.tags:
        score += 60.0
        matched_archetype = True
    if "evasive_ninjutsu" in arch_set:
        if "payoff_on_evasive_combat" in cand_vec.tags:
            score += 65.0
            matched_archetype = True
        if "evasive_enabler" in cand_vec.tags:
            score += 55.0
            matched_archetype = True
    if "attack_triggers" in arch_set:
        if "payoff_on_attack_trigger" in cand_vec.tags:
            score += 60.0
            matched_archetype = True
        elif "non-human" in cmd_text and "creature" in type_line and "human" not in subtypes and cmc <= 3:
            score += 28.0
            matched_archetype = True
        elif "human" in cmd_text and "human" in subtypes and "creature" in type_line:
            score += 24.0
            matched_archetype = True
    if "enchantress" in arch_set and "payoff_on_enchantress" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "blink_etb" in arch_set and "payoff_on_blink_etb" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "heroic_spellslinger" in arch_set and "payoff_on_targeted_spell" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "exile_treasure" in arch_set and "payoff_on_exile_cast" in cand_vec.tags:
        score += 55.0
        matched_archetype = True
    if "creature_etb_swarm" in arch_set and ("payoff_on_tokens" in cand_vec.tags or ("create" in oracle and "token" in oracle)):
        score += 50.0
        matched_archetype = True
    if "graveyard_permanents" in arch_set and "payoff_on_gy_permanent" in cand_vec.tags:
        score += 50.0
        matched_archetype = True
    if "topdeck_library_manip" in arch_set and (
        "topdeck_enabler" in cand_vec.tags or "payoff_on_topdeck" in cand_vec.tags
    ):
        score += 18.0
        matched_archetype = True
    if "combat_damage_to_player" in arch_set and "payoff_on_saboteur" in cand_vec.tags:
        score += 12.0
        matched_archetype = True
    if "experience_counters" in arch_set:
        if "proliferate" in cand_vec.produces or "experience_counters" in cand_vec.produces or "experience_counters" in cand_vec.consumes:
            score += 30.0
            matched_archetype = True
        if is_tap_ping_death_commander(cmd_vec) and (
            "payoff_on_cmd_damage_death" in cand_vec.tags
            or bool(re.search(r"untap\s+(?:target|equipped)\s+creature|each\s+other\s+player'?s\s+untap\s+step", oracle))
        ):
            score += 40.0
            matched_archetype = True
    if "card_draw_engine" in arch_set and "token_payoff" in arch_set:
        is_pure_sac_outlet = (
            "death_triggers" not in arch_set
            and "sacrifice_outlet" in cand_vec.produces
            and "token_created" not in cand_vec.consumes
            and "creature_etb" not in cand_vec.consumes
            and not bool(re.search(r"deals?\s+\d+\s+damage\s+to\s+(?:any\s+target|each\s+opponent|target\s+creature\s+or\s+player)", oracle))
        )
        if is_pure_sac_outlet:
            score -= 35.0
        else:
            if "card_draw_self" in cand_vec.produces or bool(re.search(r"(?:each\s+player\s+discards|shuffles?\s+their\s+hand)[^\n.]{0,50}draws?", oracle)):
                score += 28.0
                matched_archetype = True
            if "token_created" in cand_vec.consumes or bool(
                re.search(
                    r"whenever\s+(?:a|another)\s+creature\s+you\s+control\s+enters(?![^\n.]{0,25}if\s+(?:you\s+cast|it\s+wasn'?t\s+a\s+token))[^\n.]{0,40}deals?\s+\d+\s+damage\s+to\s+each\s+opponent",
                    oracle,
                )
            ):
                score += 32.0
                matched_archetype = True
    if "copy_clone_effects" in arch_set and (
        "copy_clone_producer" in cand_vec.tags or "payoff_on_copy_clone" in cand_vec.tags
    ):
        score += 25.0
        matched_archetype = True
    if "aura_voltron" in arch_set:
        if "payoff_on_aura" in cand_vec.tags:
            score += 45.0
            matched_archetype = True
        elif is_positive_aura(card):
            score += 38.0
            matched_archetype = True
    if "legendary_historic_matters" in arch_set:
        cand_is_leg_nonland = "legendary" in type_line and "land" not in type_line
        cmd_wants_hist = "historic" in cmd_text
        if "payoff_on_legendary_historic" in cand_vec.tags:
            score += 45.0
            matched_archetype = True
        elif cand_is_leg_nonland:
            score += 30.0
            matched_archetype = True
        elif cmd_wants_hist and ("artifact" in type_line or "saga" in type_line) and "land" not in type_line:
            score += 20.0
            matched_archetype = True
    if "kicked_spell_cast" in arch_set:
        if "payoff_on_kicker" in cand_vec.tags:
            score += 45.0
            matched_archetype = True
        elif "kicker_producer" in cand_vec.tags:
            is_multi = cand_vec.produces.get("kicked_spell_cast", 0.0) >= 1.6
            score += 46.0 if is_multi else 42.0
            matched_archetype = True

    # 11. Artifacts / Equipment / Voltron (split Equipment vs Artifact; bare type-line gets tiebreaker only, NEVER matched_archetype/+15)
    type_tiebreaker = 0.0
    if "equipment" in cmd_text or "equip" in cmd_text or win_con == "voltron":
        if "equipment" in type_line or "equip" in oracle:
            score += 30.0
            matched_archetype = True
    if "artifact" in cmd_text:
        if any(k in oracle for k in ("artifact", "affinity for artifacts", "improvise")):
            score += 22.0
            matched_archetype = True
        elif "artifact" in type_line:
            type_tiebreaker += 4.0

    # 12. Shared Subtype / Typal Bonus (stronger when tribal:<tribe> is a primary archetype)
    tribal_suppressed = bool(arch_set & {"mass_reanimation", "discard_payoff", "hellbent_madness"})
    detected_tribes = set() if tribal_suppressed else {a.split(":", 1)[1] for a in arch_set if a.startswith("tribal:")}
    for s in cmd_subtypes:
        if s not in {"legendary", "creature", "artifact"} and len(s) > 2:
            is_det_tribe = s in detected_tribes
            pl = _tribe_plural(s)
            if s in subtypes and (is_det_tribe or (s not in GENERIC_NON_TRIBAL_SUBTYPES and s != "human")):
                score += 45.0 if is_det_tribe else 20.0
                if is_det_tribe:
                    matched_archetype = True
            if (
                f"all {s}" in oracle
                or f"other {s}" in oracle
                or f"other {pl}" in oracle
                or f"{pl} you control" in oracle
                or f"whenever a {s}" in oracle
                or f"whenever an {s}" in oracle
                or f"whenever another {s}" in oracle
                or f"for each {s}" in oracle
                or f"{s} spells you cast" in oracle
            ):
                score += 65.0 if is_det_tribe else 35.0
                matched_archetype = True

    # Mark mechanical match if any rule block above contributed (bare type_tiebreaker never promotes matched_archetype)
    if score > 0.0:
        matched_archetype = True
    mech_total = mech_score + score
    if matched_archetype and bracket < 5:
        mech_total += 15.0

    # 13. User prompt token matching (skip default 'combat' win-con token so unrelated combat-text cards don't bypass anti-filler spice guard)
    for tok in prompt_tokens:
        if tok == "combat":
            continue
        if tok in name:
            mech_total += 15.0
        elif tok in oracle:
            mech_total += 12.0
        elif tok in type_line:
            mech_total += 10.0

    # 14. Format ubiquity & quality via EDHREC rank (kept separate so zero-synergy filler doesn't get spice-multiplied)
    rank = card.get("edhrec_rank")
    if rank:
        if mech_total > 0.0:
            rank_score = max(0.0, (15000.0 - rank) / 1000.0)
        else:
            rank_score = max(0.0, (15000.0 - rank) / 3000.0)

    total_score = mech_total + rank_score + type_tiebreaker

    # 15. Mana curve scoring based on bracket
    curve_adj = 0.0
    if bracket == 5:
        # Bracket 5 penalizes anything above CMC 2 heavily
        if cmc == 0:
            curve_adj += 15.0
        elif cmc == 1:
            curve_adj += 10.0
        elif cmc == 2:
            curve_adj += 4.0
        else:
            curve_adj -= (cmc - 2) * 18.0
    elif bracket == 4:
        if cmc <= 2:
            curve_adj += 6.0
        elif cmc >= 6 and not is_big_mana_engine:
            curve_adj -= 3.0
    elif bracket <= 2:
        if 4.0 <= cmc <= 7.0:
            curve_adj += 4.0

    total_score += curve_adj
    if return_breakdown:
        return (total_score, mech_total)
    return total_score


def assemble_lands(
    conn: sqlite3.Connection,
    allowed_colors: set[str],
    target_lands: int,
    spells: list[dict[str, Any]],
    bracket: int,
    budget: str = "moderate",
    house_rules: set[str] | None = None,
    custom_bans: set[str] | None = None,
    intents: dict[str, Any] | None = None,
    remaining_budget: float | None = None,
    existing_gc_count: int = 0,
    existing_pfm_count: int = 0,
) -> list[dict[str, Any]]:
    """Assemble a balanced, legal land base with staples, dual lands, and pip-proportional basics."""
    lands: list[dict[str, Any]] = []
    used_names: set[str] = set()
    spent_land_budget = 0.0
    gc_used = existing_gc_count
    pfm_used = existing_pfm_count
    cfg_land = BRACKET_CONFIGS[max(1, min(5, int(bracket)))]

    def try_add(card_name: str) -> bool:
        nonlocal spent_land_budget, gc_used, pfm_used
        ck = _gc_key(card_name)
        if card_name.lower() in used_names:
            return False
        if cfg_land["max_game_changers"] is not None and ck in GAME_CHANGERS_59 and gc_used >= cfg_land["max_game_changers"]:
            return False
        if cfg_land["max_fast_mana"] is not None and ck in PERMANENT_FAST_MANA_12 and pfm_used >= cfg_land["max_fast_mana"]:
            return False
        card_price = get_card_price(conn, card_name)
        if is_card_excluded(
            card_name,
            budget=budget,
            house_rules=house_rules,
            custom_bans=custom_bans,
            bracket=bracket,
            price_usd=card_price,
        ):
            return False
        eff_p = 0.25 if card_price == DEFAULT_SENTINEL_PRICE else float(card_price)
        if remaining_budget is not None:
            # Reserve $0.10 per still-unfilled land slot so basics always fit within budget
            slots_left_after = max(0, target_lands - len(lands) - 1)
            if spent_land_budget + eff_p + (slots_left_after * 0.10) > remaining_budget:
                return False
        c = db.get_card_by_name(conn, card_name)
        if c and set(c["color_identity"]).issubset(allowed_colors):
            c["price"] = card_price
            lands.append(c)
            used_names.add(card_name.lower())
            spent_land_budget += eff_p
            if ck in GAME_CHANGERS_59:
                gc_used += 1
            if ck in PERMANENT_FAST_MANA_12:
                pfm_used += 1
            return True
        return False

    # 1. Colorless commander land suite
    if not allowed_colors:
        colorless_staples = [
            "Ancient Tomb", "Urza's Tower", "Urza's Power Plant", "Urza's Mine",
            "Eldrazi Temple", "Eye of Ugin", "Shrine of the Forsaken Gods",
            "Sanctum of Ugin", "War Room", "Reliquary Tower", "Blast Zone",
            "Scavenger Grounds", "Buried Ruin", "Inventors' Fair", "Darksteel Citadel"
        ]
        for name in colorless_staples:
            if len(lands) >= target_lands:
                break
            if (bracket < 4 or budget in {"budget", "ultra_budget"}) and name in {"Ancient Tomb", "Eye of Ugin"}:
                continue
            try_add(name)

        wastes = db.get_card_by_name(conn, "Wastes")
        while len(lands) < target_lands and wastes:
            lands.append(wastes)
        return lands[:target_lands]

    # 2. Multi-color & Mono-color rainbow/utility staples
    rainbow_staples = ["Command Tower", "Exotic Orchard", "Path of Ancestry", "Reflecting Pool"]
    for s in rainbow_staples:
        if len(allowed_colors) >= 2:
            try_add(s)

    # Fast / High-power utility lands for Brackets 4 & 5
    if bracket >= 4 and budget not in {"budget", "ultra_budget"}:
        try_add("Ancient Tomb")
        try_add("City of Brass")
        try_add("Mana Confluence")

    # In-color utility lands & flash lands
    try_add("Emergence Zone")
    try_add("Winding Canyons")

    if budget not in {"ultra_budget"}:
        if "G" in allowed_colors:
            try_add("Boseiju, Who Endures")
            try_add("Yavimaya, Cradle of Growth")
        if "B" in allowed_colors:
            try_add("Urborg, Tomb of Yawgmoth")
            try_add("Bojuka Bog")
            try_add("Leechridden Swamp")
        if "W" in allowed_colors:
            try_add("High Market")
    else:
        if "B" in allowed_colors:
            try_add("Bojuka Bog")
    try_add("Reliquary Tower")

    # Thematic utility lands for Planeswalker & Counter strategies
    if intents and (intents.get("is_planeswalker_theme") or intents.get("is_counters")):
        try_add("Karn's Bastion")
        try_add("Interplanar Beacon")

    # Dual lands matching exact color pairs in commander identity
    dual_map = {
        frozenset({"U", "B"}): ["Watery Grave", "Morphic Pool", "Underground River", "Drowned Catacomb", "Polluted Delta"],
        frozenset({"B", "G"}): ["Overgrown Tomb", "Undergrowth Stadium", "Llanowar Wastes", "Woodland Cemetery", "Verdant Catacombs"],
        frozenset({"U", "R"}): ["Steam Vents", "Training Center", "Shivan Reef", "Sulfur Falls", "Scalding Tarn"],
        frozenset({"W", "B"}): ["Godless Shrine", "Vault of Champions", "Caves of Koilos", "Isolated Chapel", "Marsh Flats"],
        frozenset({"R", "G"}): ["Stomping Ground", "Spire Garden", "Karplusan Forest", "Rootbound Crag", "Wooded Foothills"],
        frozenset({"W", "U"}): ["Hallowed Fountain", "Sea of Clouds", "Adarkar Wastes", "Glacial Fortress", "Flooded Strand"],
        frozenset({"B", "R"}): ["Blood Crypt", "Luxury Suite", "Sulfurous Springs", "Dragonskull Summit", "Bloodstained Mire"],
        frozenset({"W", "G"}): ["Temple Garden", "Bountiful Promenade", "Brushland", "Sunpetal Grove", "Windswept Heath"],
        frozenset({"W", "R"}): ["Sacred Foundry", "Spectator Seating", "Battlefield Forge", "Clifftop Retreat", "Arid Mesa"],
        frozenset({"U", "G"}): ["Breeding Pool", "Rejuvenating Springs", "Yavimaya Coast", "Hinterland Harbor", "Misty Rainforest"]
    }

    # Budget taplands & bounce lands
    bounce_map = {
        frozenset({"U", "B"}): "Dimir Aqueduct",
        frozenset({"B", "G"}): "Golgari Rot Farm",
        frozenset({"U", "R"}): "Izzet Boilerworks",
        frozenset({"W", "B"}): "Orzhov Basilica",
        frozenset({"R", "G"}): "Gruul Turf",
        frozenset({"W", "U"}): "Azorius Chancery",
        frozenset({"B", "R"}): "Rakdos Carnarium",
        frozenset({"W", "G"}): "Selesnya Sanctuary",
        frozenset({"W", "R"}): "Boros Garrison",
        frozenset({"U", "G"}): "Simic Growth Chamber"
    }

    temple_map = {
        frozenset({"U", "B"}): "Temple of Deceit",
        frozenset({"B", "G"}): "Temple of Malady",
        frozenset({"U", "R"}): "Temple of Epiphany",
        frozenset({"W", "B"}): "Temple of Silence",
        frozenset({"R", "G"}): "Temple of Abandon",
        frozenset({"W", "U"}): "Temple of Enlightenment",
        frozenset({"B", "R"}): "Temple of Malice",
        frozenset({"W", "G"}): "Temple of Plenty",
        frozenset({"W", "R"}): "Temple of Triumph",
        frozenset({"U", "G"}): "Temple of Mystery"
    }

    gain_map = {
        frozenset({"U", "B"}): "Dismal Backwater",
        frozenset({"B", "G"}): "Jungle Hollow",
        frozenset({"U", "R"}): "Swiftwater Cliffs",
        frozenset({"W", "B"}): "Scoured Barrens",
        frozenset({"R", "G"}): "Rugged Highlands",
        frozenset({"W", "U"}): "Tranquil Cove",
        frozenset({"B", "R"}): "Bloodfell Caves",
        frozenset({"W", "G"}): "Blossoming Sands",
        frozenset({"W", "R"}): "Wind-Scarred Crag",
        frozenset({"U", "G"}): "Thornwood Falls"
    }

    import itertools
    for pair in itertools.combinations(sorted(allowed_colors), 2):
        pair_set = frozenset(pair)
        if pair_set in dual_map:
            for d in dual_map[pair_set]:
                if len(lands) >= target_lands - len(allowed_colors):
                    break
                try_add(d)

        # In budget and ultra_budget, inject bounce lands, scry temples, and gainlands
        if budget in {"ultra_budget", "budget"} and len(lands) < target_lands - len(allowed_colors):
            if pair_set in bounce_map:
                try_add(bounce_map[pair_set])
            if pair_set in temple_map:
                try_add(temple_map[pair_set])
            if budget == "ultra_budget" and pair_set in gain_map:
                try_add(gain_map[pair_set])

    if budget in {"ultra_budget", "budget"} and len(allowed_colors) >= 2:
        try_add("Evolving Wilds")
        try_add("Terramorphic Expanse")
        try_add("Myriad Landscape")

    # 3. Pip-proportional basic land allocation
    pip_counts = {c: 0 for c in allowed_colors}
    for sp in spells:
        cost = sp.get("mana_cost") or ""
        for c in allowed_colors:
            pip_counts[c] += cost.count(f"{{{c}}}")

    total_pips = sum(pip_counts.values()) or 1
    remaining_slots = max(0, target_lands - len(lands))

    basic_lookup = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
    allocated: dict[str, int] = {}
    for c in sorted(allowed_colors):
        prop = pip_counts[c] / total_pips
        count = max(1, round(prop * remaining_slots))
        allocated[c] = count

    diff = sum(allocated.values()) - remaining_slots
    while diff > 0 and len(allowed_colors) > 0:
        reducible = [col for col, cnt in allocated.items() if cnt > 1]
        if not reducible:
            break
        max_col = max(reducible, key=lambda col: allocated[col])
        allocated[max_col] -= 1
        diff -= 1
    if diff < 0 and len(allowed_colors) > 0:
        min_col = min(allocated, key=allocated.get)
        allocated[min_col] += abs(diff)

    for c, cnt in allocated.items():
        b_card = db.get_card_by_name(conn, basic_lookup[c])
        if b_card:
            for _ in range(cnt):
                lands.append(b_card)

    first_basic = db.get_card_by_name(conn, basic_lookup[sorted(allowed_colors)[0]])
    while len(lands) < target_lands and first_basic:
        lands.append(first_basic)

    return lands[:target_lands]


def query_targeted_synergy_candidates(
    conn: sqlite3.Connection,
    allowed_colors: set[str],
    commander: dict[str, Any],
    prompt_tokens: set[str],
    intents: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Query targeted archetypes from SQLite to ensure high-synergy enablers are included in the pool."""
    cursor = conn.cursor()
    legal_ids = db.get_legal_color_identities(allowed_colors)
    placeholders = ",".join("?" * len(legal_ids))
    cmd_text = f"{commander['name']} {commander.get('oracle_text', '')}".lower()

    targeted: list[dict[str, Any]] = []

    is_pw = intents.get("is_planeswalker_theme", False) if intents else ("planeswalker" in prompt_tokens or "superfriends" in prompt_tokens)
    is_multi = intents.get("is_multi_activation", False) if intents else False
    is_stax = intents.get("is_stax", False) if intents else ("stax" in prompt_tokens)

    # 0. Planeswalker & Multi-Activation targeted suite
    if is_pw or is_multi:
        # Query A: High-impact Planeswalkers in allowed colors
        sql_pw = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND type_line LIKE '%Planeswalker%'
              AND edhrec_rank IS NOT NULL
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql_pw, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

        # Query B: Multi-activation & timing enablers
        multi_activation_names = [
            "The Chain Veil", "Oath of Teferi", "Ichormoon Gauntlet", "Displacer Kitten",
            "Teferi, Temporal Archmage", "Teferi, Master of Time", "Rings of Brighthearth",
            "Lithoform Engine"
        ]
        q_multi = ",".join("?" * len(multi_activation_names))
        sql_multi = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND name IN ({q_multi})
        """
        cursor.execute(sql_multi, legal_ids + multi_activation_names)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

        # Query C: Loyalty acceleration & proliferate
        proliferate_names = [
            "Deepglow Skate", "Doubling Season", "Vorinclex, Monstrous Raider",
            "Flux Channeler", "Evolution Sage", "Inexorable Tide", "Karn's Bastion",
            "Contagion Engine", "Interplanar Beacon"
        ]
        q_prolif = ",".join("?" * len(proliferate_names))
        sql_prolif = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND (
                name IN ({q_prolif})
                OR oracle_text LIKE '%proliferate%'
              )
            ORDER BY edhrec_rank ASC LIMIT 50
        """
        cursor.execute(sql_prolif, legal_ids + proliferate_names)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

        # Query D: Creature sweepers & pillowfort protection
        protection_names = [
            "Toxic Deluge", "Supreme Verdict", "Damnation", "Cyclonic Rift",
            "Ghostly Prison", "Propaganda", "Sphere of Safety"
        ]
        q_prot = ",".join("?" * len(protection_names))
        sql_prot = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND (
                name IN ({q_prot})
                OR (
                    (type_line LIKE '%Sorcery%' OR type_line LIKE '%Instant%')
                    AND (oracle_text LIKE '%destroy all creatures%' OR oracle_text LIKE '%exile all creatures%')
                )
              )
            ORDER BY edhrec_rank ASC LIMIT 40
        """
        cursor.execute(sql_prot, legal_ids + protection_names)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if is_stax:
        stax_names = [
            "Rule of Law", "Archon of Emeria", "Deafening Silence", "Drannith Magistrate",
            "Dauthi Voidwalker", "Opposition Agent", "Aven Mindcensor", "Trinisphere",
            "Collector Ouphe", "Grand Abolisher"
        ]
        q_stax = ",".join("?" * len(stax_names))
        sql_stax = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND name IN ({q_stax})
        """
        cursor.execute(sql_stax, legal_ids + stax_names)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 1. Pinger / Bleeder enablers if life loss / damage triggers commander
    if "opponent loses" in cmd_text or "damage to each opponent" in cmd_text or "lost life this turn" in cmd_text:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%each opponent loses%'
                OR oracle_text LIKE '%damage to each opponent%'
                OR oracle_text LIKE '%each opponent who doesn%'
                OR oracle_text LIKE '%becomes tapped, each opponent loses%'
                OR oracle_text LIKE '%attacks, each opponent loses%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 2. Flash enablers if big-mana engine or flash in prompt
    is_big_mana = "adds {c}{c}" in cmd_text or "colorless mana" in cmd_text or "flash" in prompt_tokens
    if is_big_mana:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%as though they had flash%'
                OR oracle_text LIKE '%may cast%flash%'
              )
            ORDER BY edhrec_rank ASC LIMIT 30
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

        # 3. Big Colorless Bombs (CMC 6+)
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND cmc >= 6
              AND (types LIKE '%artifact%' OR subtypes LIKE '%eldrazi%' OR color_identity = '')
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 4. Sacrifice / Aristocrats targeted pool
    if "sacrifice" in cmd_text or "dies" in cmd_text or "aristocrats" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever another creature dies%'
                OR oracle_text LIKE '%whenever a creature you control dies%'
                OR oracle_text LIKE '%sacrifice a creature%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 5. Enchantress / Constellation
    if "enchantment" in cmd_text or "aura" in cmd_text or "enchantress" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                type_line LIKE '%Enchantment%'
                OR oracle_text LIKE '%constellation%'
                OR oracle_text LIKE '%cast an enchantment%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 6. Blink / Flicker / ETB
    if ("exile" in cmd_text and ("return" in cmd_text or "enters" in cmd_text)) or "blink" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%exile%return%battlefield%'
                OR oracle_text LIKE '%when%enters the battlefield%'
                OR oracle_text LIKE '%whenever%enters the battlefield%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 7. Spellslinger / Storm / Magecraft
    if "instant" in cmd_text or "sorcery" in cmd_text or "magecraft" in cmd_text or "spellslinger" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                type_line LIKE '%Instant%'
                OR type_line LIKE '%Sorcery%'
                OR oracle_text LIKE '%magecraft%'
                OR oracle_text LIKE '%cast an instant or sorcery%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 8. Landfall / Lands
    if "land enters" in cmd_text or "additional land" in cmd_text or "landfall" in cmd_text or "landfall" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%landfall%'
                OR oracle_text LIKE '%whenever a land enters%'
                OR oracle_text LIKE '%play an additional land%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 9. +1/+1 Counters / Proliferate
    if "+1/+1 counter" in cmd_text or "proliferate" in cmd_text or "counters" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%+1/+1 counter%'
                OR oracle_text LIKE '%proliferate%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 10. Tokens / Go-Wide
    if ("token" in cmd_text and "create" in cmd_text) or "token" in prompt_tokens:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%create%token%'
                OR oracle_text LIKE '%populate%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # 11. Detected Archetype Payoff Staples + Niche Oracle Queries (eliminates top-800 rank blind spot)
    cmd_vec = compile_card_vector(commander)
    archetypes = detect_commander_archetypes(commander, cmd_vec=cmd_vec, prompt_tokens=prompt_tokens, intents=intents)

    payoff_names: list[str] = []
    for arch in _order_archetypes(archetypes):
        if arch.startswith("tribal:"):
            continue
        payoff_names.extend(ARCHETYPE_PAYOFF_STAPLES.get(arch, []))
    if payoff_names:
        unique_payoffs = list(dict.fromkeys(payoff_names))
        q_payoffs = ",".join("?" * len(unique_payoffs))
        sql_payoffs = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND name IN ({q_payoffs})
        """
        cursor.execute(sql_payoffs, legal_ids + unique_payoffs)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    # Dynamic tribal payoff + creature pool queries
    for arch in _order_archetypes(archetypes):
        if arch.startswith("tribal:"):
            tribe = arch.split(":", 1)[1]
            t_payoffs, t_creatures = query_tribal_payoffs_and_creatures(conn, allowed_colors, tribe)
            targeted.extend(t_payoffs)
            targeted.extend(t_creatures)

    if "experience_counters" in archetypes:
        exp_extra_sql = ""
        if is_tap_ping_death_commander(cmd_vec):
            exp_extra_sql = """
                OR oracle_text LIKE '%untap target creature%'
                OR oracle_text LIKE '%untap equipped creature%'
                OR oracle_text LIKE '%each other player''s untap step%'
            """
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%proliferate%'
                OR oracle_text LIKE '%experience counter%'
                {exp_extra_sql}
              )
            ORDER BY edhrec_rank ASC LIMIT 60
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "legendary_historic_matters" in archetypes:
        sql_leg = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                (type_line LIKE '%Legendary%' AND type_line NOT LIKE '%Land%')
                OR oracle_text LIKE '%legendary spell%'
                OR oracle_text LIKE '%legendary creature%'
                OR oracle_text LIKE '%legendary permanent%'
                OR oracle_text LIKE '%legendary card%'
                OR oracle_text LIKE '%historic spell%'
                OR oracle_text LIKE '%historic permanent%'
              )
            ORDER BY edhrec_rank ASC LIMIT 120
        """
        cursor.execute(sql_leg, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "kicked_spell_cast" in archetypes:
        sql_kick = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND (
                lower(keywords) LIKE '%kicker%'
                OR lower(oracle_text) LIKE '%kicked spell%'
                OR lower(oracle_text) LIKE '%if that spell was kicked%'
                OR lower(oracle_text) LIKE '%card with a kicker cost%'
                OR lower(oracle_text) LIKE '%have %kicker%'
              )
            ORDER BY (edhrec_rank IS NULL), edhrec_rank ASC LIMIT 140
        """
        cursor.execute(sql_kick, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "copy_clone_effects" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%token that''s a copy%'
                OR oracle_text LIKE '%tokens that are copies%'
                OR oracle_text LIKE '%enter as a copy%'
                OR oracle_text LIKE '%enters as a copy%'
                OR oracle_text LIKE '%enter the battlefield as a copy%'
                OR oracle_text LIKE '%becomes a copy%'
                OR oracle_text LIKE '%copy target instant%'
                OR oracle_text LIKE '%copy target sorcery%'
                OR oracle_text LIKE '%copy target spell%'
                OR oracle_text LIKE '%copy target permanent%'
                OR oracle_text LIKE '%copy target creature%'
                OR oracle_text LIKE '%legend rule%'
                OR oracle_text LIKE '%magecraft%'
                OR oracle_text LIKE '%whenever you copy%'
                OR oracle_text LIKE '%whenever you cast or copy%'
                OR oracle_text LIKE '%Populate%'
              )
            ORDER BY edhrec_rank ASC LIMIT 60
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "aura_voltron" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                subtypes LIKE '%Aura%'
                OR oracle_text LIKE '%whenever an aura%'
                OR oracle_text LIKE '%aura you control%'
                OR oracle_text LIKE '%aura card%'
                OR oracle_text LIKE '%aura spell%'
                OR oracle_text LIKE '%for each aura%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "topdeck_library_manip" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%scry %'
                OR oracle_text LIKE '%surveil %'
                OR oracle_text LIKE '%on top of your library%'
                OR oracle_text LIKE '%from the top of your library%'
                OR oracle_text LIKE '%whenever you scry%'
                OR oracle_text LIKE '%whenever you surveil%'
                OR oracle_text LIKE '%Miracle {{%'
                OR oracle_text LIKE '%Miracle —%'
              )
            ORDER BY edhrec_rank ASC LIMIT 60
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "combat_damage_to_player" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%equipped creature%can''t be blocked%'
                OR oracle_text LIKE '%enchanted creature%can''t be blocked%'
                OR oracle_text LIKE '%target creature%can''t be blocked%'
                OR oracle_text LIKE '%landwalk%'
                OR oracle_text LIKE '%has%double strike%'
                OR oracle_text LIKE '%gains%double strike%'
                OR oracle_text LIKE '%double strike until end of turn%'
                OR oracle_text LIKE '%additional combat phase%'
                OR oracle_text LIKE '%extra combat phase%'
                OR oracle_text LIKE '%double that damage%'
              )
            ORDER BY edhrec_rank ASC LIMIT 60
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "commander_damage_death" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%equipped creature%deathtouch%'
                OR oracle_text LIKE '%enchanted creature%deathtouch%'
                OR oracle_text LIKE '%enchanted permanent%deathtouch%'
                OR oracle_text LIKE '%commanders you control%deathtouch%'
                OR oracle_text LIKE '%commander creatures you own%deathtouch%'
                OR oracle_text LIKE '%creatures you control have deathtouch%'
                OR oracle_text LIKE '%whenever a creature is dealt damage, destroy it%'
                OR oracle_text LIKE '%all creatures able to block%'
                OR oracle_text LIKE '%must be blocked if able%'
                OR oracle_text LIKE '%all creatures block each combat%'
                OR oracle_text LIKE '%block it this turn if able%'
                OR oracle_text LIKE '%equipped creature has "%: This creature deals%'
                OR oracle_text LIKE '%enchanted creature has "%: This creature deals%'
                OR oracle_text LIKE '%deals damage equal to its power to each other creature%'
                OR oracle_text LIKE '%deals that much damage to each other creature%'
                OR oracle_text LIKE '%additional combat phase%'
                OR oracle_text LIKE '%extra combat phase%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if has_triggered_lifegain_output(cmd_vec) and "lifegain" not in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever you gain life%'
                OR oracle_text LIKE '%if you gained life this turn%'
                OR oracle_text LIKE '%for each 1 life you gained%'
              )
            ORDER BY edhrec_rank ASC LIMIT 25
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "draw_punish_wheels" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever an opponent draws a card%'
                OR oracle_text LIKE '%whenever a player draws a card%'
                OR oracle_text LIKE '%each player discards%draws%'
                OR oracle_text LIKE '%whenever you draw a card%loses%life%'
                OR oracle_text LIKE '%whenever you draw a card%damage%'
                OR oracle_text LIKE '%whenever%discards%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "defender" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%with defender%'
                OR oracle_text LIKE '%toughness rather than%'
                OR oracle_text LIKE '%equal to its toughness%'
                OR (type_line LIKE '%Creature%' AND keywords LIKE '%defender%')
              )
            ORDER BY edhrec_rank ASC LIMIT 120
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "landfall" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%landfall%'
                OR oracle_text LIKE '%whenever a land%enters%'
                OR oracle_text LIKE '%play an additional land%'
                OR oracle_text LIKE '%play lands from your graveyard%'
              )
            ORDER BY edhrec_rank ASC LIMIT 100
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "bounce_recast" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%return a creature you control to its owner%'
                OR oracle_text LIKE '%return another creature you control to its owner%'
                OR oracle_text LIKE '%whenever you cast a creature spell%draw%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "evasive_ninjutsu" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%ninjutsu%'
                OR (type_line LIKE '%Creature%' AND cmc <= 2 AND oracle_text LIKE '%can''t be blocked%')
                OR (type_line LIKE '%Creature%' AND cmc = 0)
                OR (type_line LIKE '%Creature%' AND cmc <= 1 AND keywords LIKE '%flying%')
              )
            ORDER BY edhrec_rank ASC LIMIT 100
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "attack_triggers" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%attacking creatures you control%'
                OR oracle_text LIKE '%tapped and attacking%'
                OR oracle_text LIKE '%double strike%'
                OR oracle_text LIKE '%double that damage%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])
        if "non-human" in cmd_text and "human" in cmd_text:
            sql_nh = f"""
                SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                       subtypes, colors, color_identity, oracle_text, flavor_text,
                       set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                       is_commander, commander_legal
                FROM cards
                WHERE color_identity IN ({placeholders})
                  AND commander_legal = 1
                  AND edhrec_rank IS NOT NULL
                  AND type_line LIKE '%Creature%'
                  AND cmc <= 3
                  AND COALESCE(subtypes, '[]') NOT LIKE '%"human"%'
                ORDER BY edhrec_rank ASC LIMIT 60
            """
            cursor.execute(sql_nh, legal_ids)
            targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])
            sql_hu = f"""
                SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                       subtypes, colors, color_identity, oracle_text, flavor_text,
                       set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                       is_commander, commander_legal
                FROM cards
                WHERE color_identity IN ({placeholders})
                  AND commander_legal = 1
                  AND edhrec_rank IS NOT NULL
                  AND type_line LIKE '%Creature%'
                  AND subtypes LIKE '%"human"%'
                ORDER BY edhrec_rank ASC LIMIT 60
            """
            cursor.execute(sql_hu, legal_ids)
            targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "enchantress" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever you cast an enchantment%'
                OR oracle_text LIKE '%constellation%'
                OR oracle_text LIKE '%whenever an enchantment%enters%'
                OR type_line LIKE '%Enchantment%'
              )
            ORDER BY edhrec_rank ASC LIMIT 90
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "blink_etb" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%exile%return%to the battlefield%'
                OR oracle_text LIKE '%triggers an additional time%'
                OR oracle_text LIKE '%copy target triggered ability%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "heroic_spellslinger" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (type_line LIKE '%Instant%' OR type_line LIKE '%Sorcery%')
              AND cmc <= 2
              AND oracle_text LIKE '%target creature%'
              AND (oracle_text LIKE '%draw a card%' OR oracle_text LIKE '%protection from%' OR oracle_text LIKE '%indestructible%')
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "exile_treasure" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%from exile%'
                OR oracle_text LIKE '%whenever an artifact%put into a graveyard%'
                OR oracle_text LIKE '%whenever a token%leaves%'
                OR oracle_text LIKE '%create%treasure token%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "creature_etb_swarm" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever another creature%enters%damage%'
                OR oracle_text LIKE '%whenever a creature%enters%damage%'
                OR oracle_text LIKE '%create%1/1%token%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "graveyard_permanents" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND oracle_text LIKE '%sacrifice%'
              AND cmc <= 4
              AND type_line NOT LIKE '%Instant%'
              AND type_line NOT LIKE '%Sorcery%'
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "discard_payoff" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever%discards%'
                OR oracle_text LIKE '%whenever you discard%'
                OR oracle_text LIKE '%madness%'
              )
            ORDER BY edhrec_rank ASC LIMIT 60
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "hellbent_madness" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%hellbent%'
                OR oracle_text LIKE '%one or fewer cards in hand%'
                OR oracle_text LIKE '%no cards in hand%'
                OR oracle_text LIKE '%madness%'
              )
            ORDER BY edhrec_rank ASC LIMIT 50
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "mass_reanimation" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%all creature cards from all graveyards%'
                OR oracle_text LIKE '%returns all creature cards%'
                OR oracle_text LIKE '%exiles all creature cards from their graveyard%'
                OR (oracle_text LIKE '%from your graveyard to the battlefield%' AND cmc <= 5)
              )
            ORDER BY edhrec_rank ASC LIMIT 50
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "hand_size" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%no maximum hand size%'
                OR oracle_text LIKE '%equal to the number of cards in your hand%'
                OR oracle_text LIKE '%whenever you draw a card%'
              )
            ORDER BY edhrec_rank ASC LIMIT 50
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "lifegain" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever you gain life%'
                OR oracle_text LIKE '%whenever another creature enters%gain 1 life%'
                OR oracle_text LIKE '%if you gained life this turn%'
                OR oracle_text LIKE '%for each 1 life you gained%'
              )
            ORDER BY edhrec_rank ASC LIMIT 50
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "spell_redirect_search" in archetypes:
        sql = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND (type_line LIKE '%Enchantment%' OR type_line LIKE '%Artifact%' OR type_line LIKE '%Creature%')
              AND (
                oracle_text LIKE '%counter that spell%'
                OR oracle_text LIKE '%bottom of their library%'
              )
              AND oracle_text NOT LIKE '%no mana was spent%'
              AND oracle_text NOT LIKE '%same name as the spell%'
            ORDER BY edhrec_rank ASC LIMIT 40
        """
        cursor.execute(sql, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    if "artifact" in cmd_text or "spell_redirect_search" in archetypes:
        sql_art = f"""
            SELECT id, name, name_lower, mana_cost, cmc, type_line, types,
                   subtypes, colors, color_identity, oracle_text, flavor_text,
                   set_code, set_type, layout, reprint, keywords, image_url, edhrec_rank,
                   is_commander, commander_legal
            FROM cards
            WHERE color_identity IN ({placeholders})
              AND commander_legal = 1
              AND edhrec_rank IS NOT NULL
              AND (
                oracle_text LIKE '%whenever you cast an artifact%'
                OR oracle_text LIKE '%whenever an artifact%enters%'
                OR oracle_text LIKE '%affinity for artifacts%'
                OR oracle_text LIKE '%artifact spells you cast cost%'
              )
            ORDER BY edhrec_rank ASC LIMIT 80
        """
        cursor.execute(sql_art, legal_ids)
        targeted.extend([db.parse_card_row(r) for r in cursor.fetchall()])

    return targeted


def build_deck(
    conn: sqlite3.Connection,
    commander_name: str | list[str] = "",
    deck_idea: str = "",
    bracket: int = 3,
    budget: str = "moderate",
    color_preference: str | list[str] = "",
    preferred_win_con: str = "combat",
    house_rules: list[str] | set[str] | None = None,
    custom_bans: list[str] | set[str] | None = None
) -> dict[str, Any]:
    """Assemble a tournament-legal 100-card Commander deck meeting all constraints and synergy quotas."""
    bracket = max(1, min(5, int(bracket)))
    cfg = BRACKET_CONFIGS[bracket]
    preferred_win_con = infer_win_con_from_idea(deck_idea, preferred_win_con)
    if preferred_win_con not in WIN_CON_PACKAGES:
        preferred_win_con = "combat"

    house_rules_set = {str(r).strip().lower() for r in (house_rules or []) if str(r).strip()}
    custom_bans_set = {str(b).strip().lower() for b in (custom_bans or []) if str(b).strip()}
    budget = budget.strip().lower() if budget else "moderate"
    if budget not in {"ultra_budget", "budget", "moderate", "unlimited"}:
        budget = "moderate"

    # Extract semantic strategy intents
    intents = extract_strategy_intents(deck_idea, preferred_win_con)

    # In Brackets 1 and 2 or with no_combos house rule, infinite combos are strictly disallowed
    if (not cfg["allow_combos"] or "no_combos" in house_rules_set) and preferred_win_con == "combo":
        preferred_win_con = "combat"

    raw_color_str = str(color_preference).strip().lower()
    pref_colors = resolve_color_identity(color_preference)
    is_explicit_colorless = raw_color_str in {"colorless", "c"}
    effective_color_pref = pref_colors if (pref_colors or is_explicit_colorless) else None

    # 1. Resolve Commander(s) - Supports Single Commanders and MTG Rule 903.3a Partner Pairings
    commanders: list[dict[str, Any]] = []
    raw_names = []
    if isinstance(commander_name, list):
        raw_names = [n.strip() for n in commander_name if n and n.strip()]
    elif isinstance(commander_name, str) and commander_name.strip():
        # Split on common partner delimiters (" / ", " // ", " & ", ",")
        if " // " in commander_name and "land" not in commander_name.lower():
            # Check if this is a DFC or a partner pair
            resolved_single = db.get_card_by_name(conn, commander_name.strip())
            if resolved_single and resolved_single.get("is_commander"):
                raw_names = [commander_name.strip()]
            else:
                raw_names = [p.strip() for p in commander_name.split(" // ") if p.strip()]
        elif " / " in commander_name:
            raw_names = [p.strip() for p in commander_name.split(" / ") if p.strip()]
        elif " & " in commander_name:
            raw_names = [p.strip() for p in commander_name.split(" & ") if p.strip()]
        else:
            raw_names = [commander_name.strip()]

    if raw_names:
        for r_name in raw_names[:2]:
            cmd = db.get_card_by_name(conn, r_name)
            if not cmd:
                raise ValueError(f"Commander '{r_name}' not found in tournament-legal database.")
            if not cmd.get("is_commander") or not cmd.get("commander_legal"):
                raise ValueError(f"Card '{cmd['name']}' is not a tournament-legal Commander.")
            if is_card_excluded(cmd["name"], budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                raise ValueError(f"Commander '{cmd['name']}' is prohibited by current house rules or ban list.")
            commanders.append(cmd)
    else:
        discovered = find_matching_commander(
            conn=conn,
            prompt=deck_idea or preferred_win_con,
            color_pref=effective_color_pref,
            win_con=preferred_win_con,
            bracket=bracket,
            custom_bans=custom_bans_set,
            intents=intents
        )
        if not discovered:
            discovered = db.get_card_by_name(conn, "Belbe, Corrupted Observer")
        if not discovered or not discovered.get("is_commander") or not discovered.get("commander_legal") or is_card_excluded(discovered["name"], budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
            # Fallback to first legal commander not banned
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM cards WHERE is_commander = 1 AND commander_legal = 1 ORDER BY edhrec_rank ASC LIMIT 50")
            for row in cursor.fetchall():
                c_cand = db.get_card_by_name(conn, row[0])
                if c_cand and not is_card_excluded(c_cand["name"], budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                    discovered = c_cand
                    break
        if not discovered:
            raise ValueError("Could not find or resolve a valid tournament-legal Commander.")
        commanders.append(discovered)

    primary_commander = commanders[0]
    num_commanders = len(commanders)

    allowed_colors = set()
    for cmd in commanders:
        allowed_colors.update(cmd.get("color_identity", []))

    prompt_tokens = {w.lower() for w in re.findall(r"\b\w{3,}\b", deck_idea)}
    prompt_tokens.update(intents.get("tokens", set()))
    prompt_tokens.add(preferred_win_con)

    # 2. Query Card Pools Legal in Commander Identity (General Pool + Targeted Synergy Pool)
    general_pool = db.get_cards_by_identity(conn, allowed_colors, limit=800)
    targeted_pool = query_targeted_synergy_candidates(conn, allowed_colors, primary_commander, prompt_tokens, intents=intents)

    # Deduplicate pool by canonical lowercase name
    combined_pool_map: dict[str, dict[str, Any]] = {}
    for c in targeted_pool + general_pool:
        if c["name_lower"] not in combined_pool_map:
            combined_pool_map[c["name_lower"]] = c

    pool = list(combined_pool_map.values())
    commander_names_lower = {cmd["name"].lower() for cmd in commanders}

    # 3. Filter pool by Bracket, Budget, House Rules, & Custom Bans
    primary_cmd_vec = compile_card_vector(primary_commander)
    primary_cmd_text_lc = f"{primary_commander.get('name', '')} {primary_commander.get('oracle_text', '')}".lower()
    detected_archetypes = detect_commander_archetypes(
        primary_commander, cmd_vec=primary_cmd_vec, prompt_tokens=prompt_tokens, intents=intents
    )
    ordered_archetypes = _order_archetypes(detected_archetypes)
    allow_generic_tribal = (
        any(a.startswith("tribal:") for a in detected_archetypes)
        or "tribal" in prompt_tokens
        or "typal" in prompt_tokens
    )
    block_free_cast_hosers = "spell_redirect_search" in detected_archetypes

    pool_prices = get_bulk_prices(conn, [c["name"] for c in pool])
    filtered_pool: list[dict[str, Any]] = []
    for c in pool:
        name_lower = c["name"].lower()
        if name_lower in commander_names_lower:
            continue

        c_price = pool_prices.get(c["name"], get_card_price(conn, c["name"]))
        c["price"] = c_price

        if is_card_excluded(
            c["name"],
            budget=budget,
            house_rules=house_rules_set,
            custom_bans=custom_bans_set,
            bracket=bracket,
            price_usd=c_price,
        ):
            continue
        if is_off_color_hosed_card(c, allowed_colors):
            continue
        if not allow_generic_tribal and is_generic_tribal_choice_card(c):
            continue
        if block_free_cast_hosers and is_free_cast_counter_hoser(c):
            continue

        if not cfg["allow_fast_mana"] and name_lower in PERMANENT_FAST_MANA_12:
            continue
        if not cfg["allow_sol_ring"] and name_lower == "sol ring":
            continue
        if not cfg["allow_combos"] and name_lower in DISALLOWED_LOW_BRACKET_COMBOS:
            continue
        if not cfg["allow_mld"] and is_mass_land_denial_card(c):
            continue
        if cfg["max_game_changers"] == 0 and name_lower in GAME_CHANGERS_59:
            continue
        if budget in {"budget", "ultra_budget"} and name_lower in EXPENSIVE_RESERVED_LIST:
            continue

        filtered_pool.append(c)

    # 4. Universal Staples & Mandatory Bracket 5 cEDH Meta Staples
    deck_cards: dict[str, dict[str, Any]] = {}
    categorized: dict[str, list[dict[str, Any]]] = {
        "ramp": [], "draw": [], "removal": [], "win_con": [], "synergy": [], "lands": []
    }

    def _effective_card_price(card: dict[str, Any]) -> float:
        c_name = card["name"]
        if c_name.lower() in BASIC_LANDS:
            return 0.10
        raw_p = card.get("price")
        if raw_p is None or raw_p == DEFAULT_SENTINEL_PRICE:
            raw_p = pool_prices.get(c_name, get_card_price(conn, c_name))
        return 0.25 if raw_p == DEFAULT_SENTINEL_PRICE else float(raw_p)

    running_price = sum(_effective_card_price(cmd) for cmd in commanders)
    budget_total_target = BUDGET_TOTAL_DECK_TARGETS.get(budget, 1_000_000.0)
    enforce_running_budget = budget in {"ultra_budget", "budget", "moderate"}
    # Reserve conservative allowance for lands when enforcing total deck budget
    land_reserve = cfg["target_lands"] * (0.30 if budget == "ultra_budget" else (0.50 if budget == "budget" else 1.50)) if enforce_running_budget else 0.0

    # Track live producer/consumer event counts for v2 greedy marginal-gain selection
    vec_cache: dict[str, Any] = {primary_commander["name"].lower(): primary_cmd_vec}
    deck_produces: dict[str, float] = {}
    deck_consumes: dict[str, float] = {}
    deck_prod_counts: dict[str, int] = {}
    deck_cons_counts: dict[str, int] = {}

    def _get_vec(card_obj: dict[str, Any]) -> Any:
        nl_key = card_obj["name"].lower()
        v = vec_cache.get(nl_key)
        if v is None:
            v = compile_card_vector(card_obj)
            vec_cache[nl_key] = v
        return v

    def _register_vec_events(v: Any) -> None:
        for ev, w in v.produces.items():
            if ev in v.innate_produces and not ev.startswith("tribal:"):
                continue
            deck_produces[ev] = deck_produces.get(ev, 0.0) + min(1.5, w)
            deck_prod_counts[ev] = deck_prod_counts.get(ev, 0) + 1
        for ev, w in v.consumes.items():
            deck_consumes[ev] = deck_consumes.get(ev, 0.0) + min(1.5, w)
            deck_cons_counts[ev] = deck_cons_counts.get(ev, 0) + 1

    _register_vec_events(primary_cmd_vec)
    for partner_cmd in commanders[1:]:
        _register_vec_events(_get_vec(partner_cmd))
    primary_core_events = set(primary_cmd_vec.consumes.keys()) | (set(primary_cmd_vec.produces.keys()) - primary_cmd_vec.innate_produces)

    def add_card(card: dict[str, Any], role: str, enforce_budget_cap: bool = True) -> bool:
        nonlocal running_price
        nl = card["name"].lower()
        if nl in deck_cards or nl in commander_names_lower:
            return False
        if role != "lands" and ("land" in classify_card_role(card) or "land" in (card.get("type_line") or "").lower()):
            return False
        c_price = card.get("price")
        if c_price is None:
            c_price = pool_prices.get(card["name"], get_card_price(conn, card["name"]))
            card["price"] = c_price
        if is_card_excluded(
            card["name"],
            budget=budget,
            house_rules=house_rules_set,
            custom_bans=custom_bans_set,
            bracket=bracket,
            price_usd=c_price,
        ):
            return False
        if is_off_color_hosed_card(card, allowed_colors):
            return False
        if not allow_generic_tribal and is_generic_tribal_choice_card(card):
            return False
        if block_free_cast_hosers and is_free_cast_counter_hoser(card):
            return False
        # Dec 14, 2026 live bracket cap enforcement (GC, Permanent Fast Mana, MLD, Extra-Turn)
        # Always include commanders so GC/PFM/ET commanders consume their slot instead of overflowing!
        ck = _gc_key(card["name"])
        if not cfg["allow_mld"] and is_mass_land_denial_card(card):
            return False
        if not cfg["allow_combos"] and ck in DISALLOWED_LOW_BRACKET_COMBOS:
            return False
        if ck in GAME_CHANGERS_59 and cfg["max_game_changers"] is not None:
            cur_gc = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in GAME_CHANGERS_59) + sum(
                1 for nm in deck_cards if _gc_key(nm) in GAME_CHANGERS_59
            )
            if cur_gc >= cfg["max_game_changers"]:
                return False
        if ck in PERMANENT_FAST_MANA_12 and cfg["max_fast_mana"] is not None:
            cur_pfm = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in PERMANENT_FAST_MANA_12) + sum(
                1 for nm in deck_cards if _gc_key(nm) in PERMANENT_FAST_MANA_12
            )
            if cur_pfm >= cfg["max_fast_mana"]:
                return False
        if cfg["max_extra_turns"] is not None and is_extra_turn_card(card):
            cur_et = sum(1 for c_obj in commanders if is_extra_turn_card(c_obj)) + sum(
                1 for c_obj in deck_cards.values() if is_extra_turn_card(c_obj)
            )
            if cur_et >= cfg["max_extra_turns"]:
                return False
        eff_p = 0.25 if c_price == DEFAULT_SENTINEL_PRICE else float(c_price)
        if enforce_running_budget and enforce_budget_cap and (running_price + eff_p > budget_total_target - land_reserve):
            return False
        deck_cards[nl] = card
        categorized[role].append(card)
        running_price += eff_p
        if role != "lands":
            _register_vec_events(_get_vec(card))
        return True

    # Format staple ramp (Sol Ring, Arcane Signet) for Brackets 2-5
    if cfg["allow_sol_ring"] and not is_card_excluded("Sol Ring", budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
        card = db.get_card_by_name(conn, "Sol Ring")
        if card and set(card["color_identity"]).issubset(allowed_colors):
            add_card(card, "ramp")

    if not is_card_excluded("Arcane Signet", budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
        card = db.get_card_by_name(conn, "Arcane Signet")
        if card and set(card["color_identity"]).issubset(allowed_colors):
            add_card(card, "ramp")

    # In budget or ultra_budget, inject common budget ramp options
    if budget in {"ultra_budget", "budget"}:
        budget_ramp = ["Mind Stone", "Commander's Sphere", "Wayfarer's Bauble", "Fellwar Stone"]
        if "G" in allowed_colors:
            budget_ramp.extend(["Rampant Growth", "Cultivate", "Kodama's Reach", "Sakura-Tribe Elder", "Farseek"])
        for r_name in budget_ramp:
            if not is_card_excluded(r_name, budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                r_card = db.get_card_by_name(conn, r_name)
                if r_card and set(r_card["color_identity"]).issubset(allowed_colors):
                    add_card(r_card, "ramp")

    # 4.5 / 4.8. Archetype Payoff Staple Floor & Theme-Scored Win-Condition Package
    # When preferred_win_con is the default 'combat' and real archetypes were detected (non-cEDH),
    # run Step 4.8 FIRST so expensive commanders (e.g. Edgar $30.86, Atraxa $24.05) allocate
    # budget to core archetype payoffs before generic combat finishers.
    is_artifact_cmd = (
        "artifact" in primary_cmd_text_lc
        or "artifact" in prompt_tokens
        or "spell_redirect_search" in detected_archetypes
    )
    is_landfall_cmd = "landfall" in detected_archetypes
    is_tribal_or_tokens_cmd = (
        "token_payoff" in detected_archetypes
        or any(a.startswith("tribal:") for a in detected_archetypes)
    )

    def _run_win_con_package() -> None:
        active_themes: set[str] = set()
        if is_artifact_cmd:
            active_themes.add("artifact")
        if is_landfall_cmd:
            active_themes.add("landfall")
        if is_tribal_or_tokens_cmd:
            active_themes.add("tribal_or_tokens")

        ranked_pkg: list[tuple[int, float, dict[str, Any]]] = []
        for pkg_item in WIN_CON_PACKAGES[preferred_win_con]:
            req_theme = pkg_item.get("requires_theme")
            if req_theme and req_theme not in active_themes:
                continue
            if is_card_excluded(pkg_item["name"], budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                continue
            if not pkg_item["colors"].issubset(allowed_colors):
                continue
            card = db.get_card_by_name(conn, pkg_item["name"])
            if not card:
                continue
            nl = card["name"].lower()
            if (not cfg["allow_combos"] or "no_combos" in house_rules_set) and preferred_win_con == "combo":
                continue
            if (not cfg["allow_fast_mana"] or "no_fast_mana" in house_rules_set) and nl in FAST_MANA_CARDS:
                continue
            if bracket <= 3 and nl in {"thassa's oracle", "demonic consultation", "underworld breach", "lion's eye diamond"}:
                continue
            c_vec = compile_card_vector(card)
            p_score, _, _ = evaluate_pairwise_synergy(c_vec, primary_cmd_vec, is_commander=True)
            _, m_score = score_synergy(
                card, primary_commander, prompt_tokens, preferred_win_con, bracket,
                intents=intents, cmd_vec=primary_cmd_vec, archetypes=detected_archetypes,
                return_breakdown=True
            )
            theme_priority = 2 if (req_theme and req_theme in active_themes) else (1 if (p_score > 0.0 or m_score > 0.0) else 0)
            # Only defer 0-synergy generic finishers on non-cEDH artifact-themed combat builds so non-token
            # landfall/tribal decks keep Craterhoof/Akroma's Memorial/Aggravated Assault and Bracket 5
            # fills all 4 win_con slots before cEDH fast mana consumes the moderate budget cap.
            if preferred_win_con == "combat" and not cfg["cedh_meta"] and "artifact" in active_themes and theme_priority == 0:
                continue
            ranked_pkg.append((theme_priority, p_score + m_score, card))

        if preferred_win_con == "combat":
            ranked_pkg.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, card in ranked_pkg:
            if len(categorized["win_con"]) >= cfg["target_win_con"]:
                break
            add_card(card, "win_con")

    # Track which cards were placed by the Step 4.8 archetype floor so budget reconciliation protects them first
    floor_card_names: set[str] = set()

    def _is_spell_copy_commander_text(text_lc: str) -> bool:
        return bool(
            re.search(
                r"(?:copy\s+(?:target\s+|that\s+)?(?:instant|sorcery)|each\s+(?:[a-z]+\s+){0,3}(?:instant|sorcery)[^\n.]*\bconspire\b)",
                text_lc,
            )
        )

    def _run_archetype_floor() -> None:
        if cfg["cedh_meta"] or not ordered_archetypes:
            return
        floor_total_cap = 12
        floor_added_total = 0
        skip_tribal_floor = bool(detected_archetypes & {"mass_reanimation", "discard_payoff", "hellbent_madness"})
        for arch in ordered_archetypes:
            if floor_added_total >= floor_total_cap:
                break
            if arch.startswith("tribal:"):
                if skip_tribal_floor:
                    continue
                tribe = arch.split(":", 1)[1]
                t_payoffs, _ = query_tribal_payoffs_and_creatures(conn, allowed_colors, tribe, limit_payoffs=50, limit_creatures=0)
                t_target = 5
                t_count = 0
                for t_card in t_payoffs:
                    if t_count >= t_target or floor_added_total >= floor_total_cap:
                        break
                    nl = t_card["name"].lower()
                    if nl in deck_cards or nl in commander_names_lower:
                        continue
                    if not t_card.get("commander_legal"):
                        continue
                    if not set(t_card.get("color_identity", [])).issubset(allowed_colors):
                        continue
                    if "land" in classify_card_role(t_card) or "land" in (t_card.get("type_line") or "").lower():
                        continue
                    if not cfg["allow_fast_mana"] and nl in PERMANENT_FAST_MANA_12:
                        continue
                    if not cfg["allow_sol_ring"] and nl == "sol ring":
                        continue
                    if not cfg["allow_combos"] and nl in DISALLOWED_LOW_BRACKET_COMBOS:
                        continue
                    if not cfg["allow_mld"] and is_mass_land_denial_card(t_card):
                        continue
                    if cfg["max_game_changers"] == 0 and nl in GAME_CHANGERS_59:
                        continue
                    t_price = pool_prices.get(t_card["name"], get_card_price(conn, t_card["name"]))
                    t_card["price"] = t_price
                    if is_card_excluded(
                        t_card["name"],
                        budget=budget,
                        house_rules=house_rules_set,
                        custom_bans=custom_bans_set,
                        bracket=bracket,
                        price_usd=t_price,
                    ):
                        continue
                    if add_card(t_card, "synergy"):
                        floor_card_names.add(nl)
                        t_count += 1
                        floor_added_total += 1
                continue

            arch_staples = list(ARCHETYPE_PAYOFF_STAPLES.get(arch, []))
            if arch == "experience_counters" and is_tap_ping_death_commander(primary_cmd_vec):
                arch_staples.extend(TAP_PING_DEATH_STAPLES)
            if arch == "copy_clone_effects" and _is_spell_copy_commander_text(primary_cmd_text_lc):
                arch_staples.extend(SPELL_COPY_TOKEN_STAPLES)
            arch_target = (
                ARCHETYPE_FLOOR_MIN_UB.get(arch, ARCHETYPE_FLOOR_MIN.get(arch, 3))
                if budget == "ultra_budget"
                else ARCHETYPE_FLOOR_MIN.get(arch, 3)
            )
            arch_count = sum(1 for nm in arch_staples if nm.lower() in deck_cards)
            for s_name in arch_staples:
                if arch_count >= arch_target or floor_added_total >= floor_total_cap:
                    break
                nl = s_name.lower()
                if nl in deck_cards or nl in commander_names_lower:
                    continue
                if not cfg["allow_fast_mana"] and nl in PERMANENT_FAST_MANA_12:
                    continue
                if not cfg["allow_sol_ring"] and nl == "sol ring":
                    continue
                if not cfg["allow_combos"] and _gc_key(nl) in DISALLOWED_LOW_BRACKET_COMBOS:
                    continue
                if not cfg["allow_mld"] and nl in MASS_LAND_DENIAL_CARDS:
                    continue
                if cfg["max_game_changers"] == 0 and _gc_key(nl) in GAME_CHANGERS_59:
                    continue
                s_card = db.get_card_by_name(conn, s_name)
                if not s_card or not s_card.get("commander_legal"):
                    continue
                if not set(s_card.get("color_identity", [])).issubset(allowed_colors):
                    continue
                if "land" in classify_card_role(s_card) or "land" in (s_card.get("type_line") or "").lower():
                    continue
                s_price = pool_prices.get(s_card["name"], get_card_price(conn, s_card["name"]))
                s_card["price"] = s_price
                if is_card_excluded(
                    s_card["name"],
                    budget=budget,
                    house_rules=house_rules_set,
                    custom_bans=custom_bans_set,
                    bracket=bracket,
                    price_usd=s_price,
                ):
                    continue
                if add_card(s_card, "synergy"):
                    floor_card_names.add(nl)
                    arch_count += 1
                    floor_added_total += 1

    if preferred_win_con == "combat" and not cfg["cedh_meta"] and ordered_archetypes:
        _run_archetype_floor()
        _run_win_con_package()
    else:
        _run_win_con_package()
        _run_archetype_floor()

    if cfg["cedh_meta"]:
        for s_name in CEDH_STAPLES_BY_COLOR["colorless"]:
            if is_card_excluded(s_name, budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                continue
            card = db.get_card_by_name(conn, s_name)
            if card and set(card["color_identity"]).issubset(allowed_colors):
                role = "ramp" if any(k in s_name.lower() for k in ("stone", "mana", "mox", "sol", "petal", "signet", "monolith")) else "draw"
                add_card(card, role)

        for col in allowed_colors:
            for s_name in CEDH_STAPLES_BY_COLOR.get(col, []):
                if is_card_excluded(s_name, budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                    continue
                card = db.get_card_by_name(conn, s_name)
                if card and set(card["color_identity"]).issubset(allowed_colors):
                    roles = classify_card_role(card)
                    role = "ramp" if "ramp" in roles else ("draw" if "draw" in roles else "removal")
                    add_card(card, role)

    # 6. Fill Role Quotas via v2 Deterministic Greedy Marginal-Gain Selection
    candidate_names = [c["name"] for c in filtered_pool]
    prices_map = get_bulk_prices(conn, candidate_names)
    weave_beta = WEAVE_BUDGET_BETA_MAP.get(budget, 1.0)

    # Precompute static candidate metadata & vectors + commander directed edges once; live deck gain updates after EVERY pick
    candidate_meta: list[tuple[dict[str, Any], set[str], float, float, float, float, int, str]] = []
    cmd_edge_cache: dict[str, Any] = {}
    scored_candidates = []
    for c in filtered_pool:
        nl = c["name"].lower()
        if nl in deck_cards:
            continue
        roles = classify_card_role(c)
        if "land" in roles:
            continue
        cvec = _get_vec(c)
        cmd_edge_cache[nl] = evaluate_directed_edges(cvec, primary_cmd_vec, is_commander=True)
        raw_score, mech_score = score_synergy(
            c, primary_commander, prompt_tokens, preferred_win_con, bracket,
            intents=intents, cmd_vec=primary_cmd_vec, archetypes=detected_archetypes,
            return_breakdown=True
        )
        c_price = prices_map.get(c["name"], DEFAULT_SENTINEL_PRICE)
        penalty = 1.0 if budget == "unlimited" else calculate_price_penalty(c_price, beta=weave_beta)
        raw_spice = calculate_spice_bonus(c.get("edhrec_rank")) if budget != "unlimited" else 1.0
        effective_spice = 1.0 + 0.25 * (raw_spice - 1.0)
        if budget == "unlimited":
            static_score = raw_score
        elif mech_score > 0.0:
            static_score = (float(raw_score) * effective_spice) / penalty
        else:
            static_score = float(raw_score) / (penalty * 1.5)
        rank_tie = int(c.get("edhrec_rank") or 99999)
        candidate_meta.append((c, roles, float(raw_score), float(mech_score), float(penalty), float(effective_spice), rank_tie, nl))
        scored_candidates.append((static_score, c, roles))

    scored_candidates.sort(key=lambda x: x[0], reverse=True)

    max_pw_quota = 16 if intents.get("is_planeswalker_theme") else 999

    def get_pw_count() -> int:
        return sum(1 for c in deck_cards.values() if "planeswalker" in c.get("type_line", "").lower())

    def _greedy_pick(
        role: str,
        stop_fn: Any,
        eligibility_fn: Any,
        score_adjust_fn: Any = None,
        apply_orphan_penalty: bool = False,
        on_picked_fn: Any = None,
        enforce_budget_cap: bool = True,
    ) -> int:
        """Repeatedly pick the highest marginal-gain legal candidate, recomputing against live deck events."""
        picked = 0
        rejected: set[str] = set()
        # Keep only eligible candidates once per role pass for speed, then re-check dynamic limits inside loop
        active_meta = [
            m for m in candidate_meta
            if m[7] not in deck_cards and eligibility_fn(m[0], m[1])
        ]
        while not stop_fn():
            best_key = None
            best_card = None
            best_mech_score = 0.0
            rem_budget_headroom = (budget_total_target - land_reserve - running_price) if (enforce_running_budget and enforce_budget_cap) else None
            for c, roles, raw_score, mech_score, penalty, effective_spice, rank_tie, nl in active_meta:
                if nl in deck_cards or nl in rejected:
                    continue
                if rem_budget_headroom is not None:
                    raw_cp = prices_map.get(c["name"], DEFAULT_SENTINEL_PRICE)
                    eff_cp = 0.25 if raw_cp == DEFAULT_SENTINEL_PRICE else float(raw_cp)
                    if eff_cp > rem_budget_headroom:
                        continue
                if not eligibility_fn(c, roles):
                    continue
                cvec = _get_vec(c)
                mg = compute_marginal_graph_gain(
                    cand_vec=cvec,
                    cmd_vec=primary_cmd_vec,
                    deck_produces=deck_produces,
                    deck_consumes=deck_consumes,
                    role=role,
                    has_mech_signal=(mech_score > 0.0),
                    apply_orphan_penalty=(apply_orphan_penalty and bracket < 5),
                    deck_prod_counts=deck_prod_counts,
                    deck_cons_counts=deck_cons_counts,
                    cmd_edge_result=cmd_edge_cache.get(nl),
                    compute_reason=False,
                    core_events=primary_core_events,
                )
                graph_term = mg["marginal_score"] if bracket < 5 else (0.15 * mg["marginal_score"])
                combined = raw_score + (0.55 * graph_term)
                if budget == "unlimited":
                    eff_score = combined
                elif mech_score > 0.0 or mg["has_cmd_edge"] or mg["has_deck_edge"]:
                    eff_score = (combined * effective_spice) / penalty if combined >= 0.0 else combined * max(1.0, penalty)
                else:
                    eff_score = (combined / (penalty * 1.5)) if combined >= 0.0 else (combined * (penalty * 1.5))
                if score_adjust_fn is not None:
                    eff_score = score_adjust_fn(eff_score, c)
                key = (-round(eff_score, 6), rank_tie, nl)
                if best_key is None or key < best_key:
                    best_key = key
                    best_card = c
                    best_mech_score = mech_score
            if best_card is None:
                break
            best_nl = best_card["name"].lower()
            # Compute reason BEFORE add_card so counts never self-count best_card and has_mech_signal is exact
            best_mg = compute_marginal_graph_gain(
                cand_vec=_get_vec(best_card),
                cmd_vec=primary_cmd_vec,
                deck_produces=deck_produces,
                deck_consumes=deck_consumes,
                role=role,
                has_mech_signal=(best_mech_score > 0.0),
                apply_orphan_penalty=(apply_orphan_penalty and bracket < 5),
                deck_prod_counts=deck_prod_counts,
                deck_cons_counts=deck_cons_counts,
                cmd_edge_result=cmd_edge_cache.get(best_nl),
                compute_reason=True,
                core_events=primary_core_events,
            )
            if add_card(best_card, role, enforce_budget_cap=enforce_budget_cap):
                best_card["selection_reason"] = best_mg["reason"]
                best_card["graph_edges"] = best_mg["matched_events"]
                best_card["is_plan_orphan"] = best_mg["is_orphan"]
                picked += 1
                if on_picked_fn is not None:
                    on_picked_fn(best_card)
            else:
                rejected.add(best_nl)
        return picked

    # Fill Ramp quota
    _greedy_pick(
        role="ramp",
        stop_fn=lambda: len(categorized["ramp"]) >= cfg["target_ramp"],
        eligibility_fn=lambda card, roles: "ramp" in roles and not ("planeswalker" in card.get("type_line", "").lower() and get_pw_count() >= 2),
        apply_orphan_penalty=False,
    )

    # Fill Win Con quota if WIN_CON_PACKAGES fell short due to budget or custom bans
    if len(categorized["win_con"]) < cfg["target_win_con"]:
        def matches_win_con_mode(card_obj: dict[str, Any], mode: str) -> bool:
            ol = (card_obj.get("oracle_text") or "").lower()
            tl = (card_obj.get("type_line") or "").lower()
            cmc_v = float(card_obj.get("cmc") or 0.0)
            if mode == "mill":
                return "mill" in ol or "library into their graveyard" in ol or "cards from the top of their library" in ol
            if mode == "voltron":
                return "equipment" in tl or "aura" in tl or "equip" in ol or "enchant creature" in ol or "double strike" in ol
            if mode == "stax":
                return any(k in ol for k in ["can't cast", "costs {", "cost {", "enter tapped", "enters tapped", "each player sacrifices", "opponents can't", "more to cast"])
            if mode == "drain":
                return "each opponent loses" in ol or ("loses" in ol and "you gain" in ol)
            if mode == "burn":
                return "damage to each opponent" in ol or "damage to any target" in ol or "deals 2 damage to each" in ol
            if mode == "combo":
                return "win the game" in ol or "copy target" in ol or "untap all" in ol or "without paying its mana cost" in ol
            if is_artifact_cmd and ("artifact" in tl or "artifact" in ol) and cmc_v >= 4:
                if "creature" in tl or any(k in ol for k in ("becomes a ", "become artifact creatures", "deals ", "loses ", "trample", "double strike")):
                    return True
            return "trample" in ol or "extra combat" in ol or "additional combat" in ol or ("creature" in tl and cmc_v >= 5)

        _greedy_pick(
            role="win_con",
            stop_fn=lambda: len(categorized["win_con"]) >= cfg["target_win_con"],
            eligibility_fn=lambda card, roles: matches_win_con_mode(card, preferred_win_con),
            apply_orphan_penalty=False,
        )

        # Second-pass general finisher fallback only if archetype-specific pass still needs a slot
        if len(categorized["win_con"]) < cfg["target_win_con"]:
            _greedy_pick(
                role="win_con",
                stop_fn=lambda: len(categorized["win_con"]) >= cfg["target_win_con"],
                eligibility_fn=lambda card, roles: (
                    "win_con" in roles
                    or float(card.get("cmc") or 0.0) >= 5
                    or "trample" in (card.get("oracle_text") or "").lower()
                    or "each opponent loses" in (card.get("oracle_text") or "").lower()
                    or "damage to each opponent" in (card.get("oracle_text") or "").lower()
                    or "win the game" in (card.get("oracle_text") or "").lower()
                ),
                apply_orphan_penalty=False,
            )

    # Fill Draw quota
    _greedy_pick(
        role="draw",
        stop_fn=lambda: len(categorized["draw"]) >= cfg["target_draw"],
        eligibility_fn=lambda card, roles: "draw" in roles and not ("planeswalker" in card.get("type_line", "").lower() and get_pw_count() >= 3),
        apply_orphan_penalty=False,
    )

    # Fill Removal quota (rank by synergy + efficiency/flexibility quality so Terminate/Bedevil/Chaos Warp/Vandalblast beat Murder)
    def _removal_quality_bonus(card_obj: dict[str, Any]) -> float:
        if bracket >= 5:
            return 0.0
        ol = (card_obj.get("oracle_text") or "").lower()
        raw_cmc = card_obj.get("cmc")
        cmc_v = float(raw_cmc) if raw_cmc is not None else 3.0
        q = 0.0
        is_sweeper = bool(re.search(r"\b(?:destroy all|exile all|overload)\b", ol))
        if cmc_v <= 1.0:
            q += 24.0
        elif cmc_v == 2.0:
            q += 20.0
        elif cmc_v == 3.0:
            q += 6.0
        elif cmc_v >= 4.0 and not is_sweeper:
            q -= 6.0
        # Word-boundary targeting/flexibility check (avoids 'nonartifact'/'nonenchantment' false positives)
        is_flexible = is_sweeper or bool(
            re.search(
                r"(?:destroy|exile)\s+target\s+(?:[\w\s,]*\b(?:artifact|enchantment|planeswalker|permanent)\b)"
                r"|\btarget\s+nonland\s+permanent\b"
                r"|\bshuffles?\s+it\s+into\b",
                ol,
            )
        )
        if is_flexible:
            q += 18.0
        rank_v = card_obj.get("edhrec_rank")
        if rank_v is not None:
            q += max(0.0, (1500.0 - float(rank_v)) / 75.0)
        # Penalize vanilla 3-CMC single-target creature-only / Cancel-tier filler
        if cmc_v == 3.0 and not is_flexible and len(ol.strip()) <= 65:
            if ol.strip() in {"destroy target creature.", "counter target spell."} or re.match(r"^destroy\s+target\s+non\w+\s+creature", ol.strip()):
                q -= 15.0
        return q

    def _removal_sort_key(base_score: float, card_obj: dict[str, Any]) -> float:
        bonus = _removal_quality_bonus(card_obj)
        if budget == "unlimited":
            return base_score + bonus
        c_p = prices_map.get(card_obj["name"], DEFAULT_SENTINEL_PRICE)
        pen = calculate_price_penalty(c_p, beta=weave_beta)
        return base_score + (bonus / max(1.0, pen * 0.75))

    _greedy_pick(
        role="removal",
        stop_fn=lambda: len(categorized["removal"]) >= cfg["target_removal"],
        eligibility_fn=lambda card, roles: "removal" in roles and not ("planeswalker" in card.get("type_line", "").lower() and get_pw_count() >= 5),
        score_adjust_fn=_removal_sort_key,
        apply_orphan_penalty=False,
    )

    # Priority Drafting for Planeswalker Theme & Multi-Activation Engine
    target_nonlands = 100 - num_commanders - cfg["target_lands"]
    current_nonlands = sum(len(v) for k, v in categorized.items() if k != "lands")

    if intents.get("is_planeswalker_theme") or intents.get("is_multi_activation"):
        # Priority A: Draft key legal multi-activation / timing enablers
        multi_activation_priority = [
            "The Chain Veil", "Oath of Teferi", "Teferi, Temporal Archmage",
            "Teferi, Master of Time", "Ichormoon Gauntlet", "Displacer Kitten"
        ]
        for name in multi_activation_priority:
            if current_nonlands >= target_nonlands:
                break
            if name.lower() not in deck_cards:
                cand_card = db.get_card_by_name(conn, name)
                if cand_card and set(cand_card.get("color_identity", [])).issubset(allowed_colors):
                    if not is_card_excluded(cand_card["name"], budget=budget, house_rules=house_rules_set, custom_bans=custom_bans_set, bracket=bracket):
                        if add_card(cand_card, "synergy"):
                            current_nonlands += 1

        # Priority B: Enforce Planeswalker Core Quota (draft at least 14 planeswalkers, up to 16)
        target_pw_quota = 15
        current_pw_count = get_pw_count()
        if current_pw_count < target_pw_quota:
            for score, card, roles in scored_candidates:
                if current_pw_count >= target_pw_quota or current_nonlands >= target_nonlands:
                    break
                if "planeswalker" in card.get("type_line", "").lower() and card["name"].lower() not in deck_cards:
                    if add_card(card, "synergy"):
                        current_nonlands += 1
                        current_pw_count += 1

    # Archetype creature / enabler density quotas (before generic synergy fill; respects budget caps)
    if not cfg["cedh_meta"] and detected_archetypes:
        is_spell_copy_cmd = _is_spell_copy_commander_text(primary_cmd_text_lc)

        # Track 2: Saboteur body density (combat_damage_to_player commanders need >= 24 creatures so equipment has bodies).
        # Prefer budget-efficient evasive bodies (<=3 CMC, <=$2.50) first so saboteurs connect without inflating deck cost.
        if (
            "combat_damage_to_player" in detected_archetypes
            and not (detected_archetypes & {"evasive_ninjutsu", "aura_voltron", "equipment_voltron", "exile_cascade"})
            and not any(a.startswith("tribal:") for a in detected_archetypes)
        ):
            def _is_creature(card_obj: dict[str, Any]) -> bool:
                return "creature" in (card_obj.get("type_line") or "").lower()

            _EVASIVE_KW_SET = {"flying", "shadow", "skulk", "menace", "horsemanship", "fear", "intimidate"}

            def _is_evasive_body(card_obj: dict[str, Any]) -> bool:
                kws = {str(k).lower() for k in (card_obj.get("keywords") or [])}
                if "defender" in kws:
                    return False
                if kws & _EVASIVE_KW_SET:
                    return True
                o_clean = re.sub(r"\([^)]*\)", "", (card_obj.get("oracle_text") or "").lower())
                if re.search(r"\bdefender\b", o_clean):
                    return False
                return bool(re.search(r"\bcan'?t\s+be\s+blocked\b", o_clean))

            cr_count = sum(1 for c in deck_cards.values() if _is_creature(c))
            tiers = (
                (
                    (3.0, True, 2.50),
                    (3.0, False, 2.50),
                    (3.0, True, 1_000_000.0),
                    (3.0, False, 1_000_000.0),
                    (99.0, False, 1_000_000.0),
                )
                if budget in ("ultra_budget", "budget")
                else ((3.0, True, 1_000_000.0), (3.0, False, 1_000_000.0), (99.0, False, 1_000_000.0))
            )
            for max_cmc, require_evasive, max_unit_price in tiers:
                for score, card, roles in scored_candidates:
                    if cr_count >= 24 or current_nonlands >= target_nonlands:
                        break
                    if not _is_creature(card):
                        continue
                    cmc_val = 9.0 if card.get("cmc") is None else float(card["cmc"])
                    if cmc_val > max_cmc:
                        continue
                    if require_evasive and not _is_evasive_body(card):
                        continue
                    raw_p = card.get("price")
                    if raw_p is None:
                        raw_p = pool_prices.get(card["name"])
                    unit_price = float(raw_p) if raw_p is not None else 999.0
                    if unit_price > max_unit_price:
                        continue
                    if add_card(card, "synergy"):
                        cr_count += 1
                        current_nonlands += 1

        # Track 4A: Reanimation + death-trigger commanders balance repeatable creature sacrifice fodder (>= 10)
        if (
            ("mass_reanimation" in detected_archetypes or "graveyard_value" in detected_archetypes)
            and "death_triggers" in detected_archetypes
        ):
            def _is_creature_sac_fodder(card_obj: dict[str, Any]) -> bool:
                if "creature" not in (card_obj.get("type_line") or "").lower():
                    return False
                if "sacrifice_fodder" not in _get_vec(card_obj).produces:
                    return False
                o_lc = (card_obj.get("oracle_text") or "").lower()
                return bool(
                    re.search(
                        r"(?:creature\s+token|\bundying\b|\bpersist\b|\bafterlife\b|\bdecayed\b|\bevoke\b|\bexploit\b|return\s+[^\n.]{0,30}\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield|sacrifice\s+(?:~|this\s+creature|a\s+creature|another\s+creature))",
                        o_lc,
                    )
                )

            fodder_count = sum(1 for c in deck_cards.values() if _is_creature_sac_fodder(c))
            for score, card, roles in scored_candidates:
                if fodder_count >= 10 or current_nonlands >= target_nonlands:
                    break
                if _is_creature_sac_fodder(card) and add_card(card, "synergy"):
                    fodder_count += 1
                    current_nonlands += 1

        # Track 4B: Instant/sorcery copy & conspire commanders balance token-making spells (>= 6) & copy payoffs (>= 2)
        if (
            is_spell_copy_cmd
            and ("copy_clone_effects" in detected_archetypes or "spellslinger" in detected_archetypes)
            and ("token_payoff" in detected_archetypes or "conspire" in primary_cmd_text_lc)
        ):
            tok_spell_count = sum(
                1 for c in deck_cards.values()
                if any(t in (c.get("type_line") or "").lower() for t in ("instant", "sorcery"))
                and "token_created" in _get_vec(c).produces
            )
            for score, card, roles in scored_candidates:
                if tok_spell_count >= 6 or current_nonlands >= target_nonlands:
                    break
                if (
                    any(t in (card.get("type_line") or "").lower() for t in ("instant", "sorcery"))
                    and "token_created" in _get_vec(card).produces
                    and add_card(card, "synergy")
                ):
                    tok_spell_count += 1
                    current_nonlands += 1
            if "copy_clone_effects" in detected_archetypes:
                def _is_spell_copy_consumer(card_obj: dict[str, Any]) -> bool:
                    cv = _get_vec(card_obj)
                    if "copy_clone_effects" not in cv.consumes:
                        return False
                    o_lc = (card_obj.get("oracle_text") or "").lower()
                    return bool(re.search(r"\bmagecraft\b|copy\s+(?:an?\s+|one\s+or\s+more\s+)?(?:instant|sorcery|spell)", o_lc))

                copy_cons_count = sum(1 for c in deck_cards.values() if _is_spell_copy_consumer(c))
                for score, card, roles in scored_candidates:
                    if copy_cons_count >= 2 or current_nonlands >= target_nonlands:
                        break
                    if _is_spell_copy_consumer(card) and add_card(card, "synergy"):
                        copy_cons_count += 1
                        current_nonlands += 1

        # Track 4C: Draw-trigger token commanders (e.g. Locust God, Alandra) floor draw/wheel cards (>= 12)
        if "card_draw_engine" in detected_archetypes and "token_payoff" in detected_archetypes:
            draw_eng_count = sum(1 for c in deck_cards.values() if "card_draw_self" in _get_vec(c).produces)
            for score, card, roles in scored_candidates:
                if draw_eng_count >= 12 or current_nonlands >= target_nonlands:
                    break
                if "card_draw_self" in _get_vec(card).produces and add_card(card, "synergy"):
                    draw_eng_count += 1
                    current_nonlands += 1

        # Kicker / Multikicker spell density quota (Hallar / Verazol: target 15–25 kicker spells in the 99, aiming at 20)
        if "kicked_spell_cast" in detected_archetypes:
            kicker_count = sum(1 for c in deck_cards.values() if is_kicker_card(c))
            for score, card, roles in scored_candidates:
                if kicker_count >= 20 or current_nonlands >= target_nonlands:
                    break
                if is_kicker_card(card) and add_card(card, "synergy"):
                    floor_card_names.add(card["name"].lower())
                    kicker_count += 1
                    current_nonlands += 1

        # Legendary nonland density quota (Jodah / Sisay / Dihada / Shanid / Kethis / Reki: target >= 28 in the 99)
        if "legendary_historic_matters" in detected_archetypes:
            def _is_leg_nonland(card_obj: dict[str, Any]) -> bool:
                tl_lc = (card_obj.get("type_line") or "").lower()
                return "legendary" in tl_lc and "land" not in tl_lc

            leg_count = sum(1 for c in deck_cards.values() if _is_leg_nonland(c))
            for score, card, roles in scored_candidates:
                if leg_count >= 28 or current_nonlands >= target_nonlands:
                    break
                if _is_leg_nonland(card) and add_card(card, "synergy"):
                    leg_count += 1
                    current_nonlands += 1

        # Aura subtype density (Bruna / Light-Paws / Siona / Mazzy: target >= 14 constructive Aura cards)
        if "aura_voltron" in detected_archetypes:
            aura_count = sum(1 for c in deck_cards.values() if is_positive_aura(c))
            for score, card, roles in scored_candidates:
                if aura_count >= 14 or current_nonlands >= target_nonlands:
                    break
                if is_positive_aura(card) and add_card(card, "synergy"):
                    aura_count += 1
                    current_nonlands += 1

        # Defender density (Arcades: target >= 12 defender creatures)
        if "defender" in detected_archetypes:
            def _is_def(card_obj: dict[str, Any]) -> bool:
                if "creature" not in (card_obj.get("type_line") or "").lower():
                    return False
                kws = {str(k).lower() for k in (card_obj.get("keywords") or [])}
                return "defender" in kws or bool(re.search(r"\bdefender\b", (card_obj.get("oracle_text") or "").lower()))

            def_count = sum(1 for c in deck_cards.values() if _is_def(c))
            for score, card, roles in scored_candidates:
                if def_count >= 12 or current_nonlands >= target_nonlands:
                    break
                if _is_def(card) and add_card(card, "synergy"):
                    def_count += 1
                    current_nonlands += 1

        # Evasive enabler density (Yuriko / ninjutsu: target >= 8 cheap evasive creatures)
        if "evasive_ninjutsu" in detected_archetypes:
            def _is_evasive(card_obj: dict[str, Any]) -> bool:
                return "evasive_enabler" in compile_card_vector(card_obj).tags

            ev_count = sum(1 for c in deck_cards.values() if _is_evasive(c))
            for score, card, roles in scored_candidates:
                if ev_count >= 8 or current_nonlands >= target_nonlands:
                    break
                if _is_evasive(card) and add_card(card, "synergy"):
                    ev_count += 1
                    current_nonlands += 1

        # Tribal creature density (only when tribal isn't overshadowed by reanimation/discard/hellbent)
        primary_tribal_blockers = {"mass_reanimation", "discard_payoff", "hellbent_madness"}
        if not (detected_archetypes & primary_tribal_blockers):
            for arch in ordered_archetypes:
                if not arch.startswith("tribal:"):
                    continue
                tribe = arch.split(":", 1)[1]
                target_density = 6 if (tribe == "ninja" and "evasive_ninjutsu" in detected_archetypes) else 18

                def _on_tribe(card_obj: dict[str, Any], tr: str = tribe) -> bool:
                    return "creature" in (card_obj.get("type_line") or "").lower() and tr in [s.lower() for s in (card_obj.get("subtypes") or [])]

                tr_count = sum(1 for c in deck_cards.values() if _on_tribe(c))
                for score, card, roles in scored_candidates:
                    if tr_count >= target_density or current_nonlands >= target_nonlands:
                        break
                    if _on_tribe(card) and add_card(card, "synergy"):
                        tr_count += 1
                        current_nonlands += 1

        # Winota-style non-Human / Human balanced attack split
        if "attack_triggers" in detected_archetypes and "non-human" in primary_cmd_text_lc and "human" in primary_cmd_text_lc:
            def _is_nonhuman(card_obj: dict[str, Any]) -> bool:
                return (
                    "creature" in (card_obj.get("type_line") or "").lower()
                    and "human" not in [s.lower() for s in (card_obj.get("subtypes") or [])]
                    and float(card_obj.get("cmc") or 9.0) <= 3.0
                )

            def _is_human(card_obj: dict[str, Any]) -> bool:
                return (
                    "creature" in (card_obj.get("type_line") or "").lower()
                    and "human" in [s.lower() for s in (card_obj.get("subtypes") or [])]
                )

            nh_count = sum(1 for c in deck_cards.values() if _is_nonhuman(c))
            for score, card, roles in scored_candidates:
                if nh_count >= 8 or current_nonlands >= target_nonlands:
                    break
                if _is_nonhuman(card) and add_card(card, "synergy"):
                    nh_count += 1
                    current_nonlands += 1

            hu_count = sum(1 for c in deck_cards.values() if _is_human(c))
            for score, card, roles in scored_candidates:
                if hu_count >= 6 or current_nonlands >= target_nonlands:
                    break
                if _is_human(card) and add_card(card, "synergy"):
                    hu_count += 1
                    current_nonlands += 1

    # Fill Synergy core via v2 greedy marginal-gain selection (with strong orphan penalty for zero-edge filler)
    _greedy_pick(
        role="synergy",
        stop_fn=lambda: sum(len(v) for k, v in categorized.items() if k != "lands") >= target_nonlands,
        eligibility_fn=lambda card, roles: not (intents.get("is_planeswalker_theme") and "planeswalker" in card.get("type_line", "").lower() and get_pw_count() >= max_pw_quota),
        apply_orphan_penalty=True,
    )
    current_nonlands = sum(len(v) for k, v in categorized.items() if k != "lands")

    # Safety Guarantee: Enforce Planeswalker quota if non-planeswalkers filled slots early
    if intents.get("is_planeswalker_theme"):
        current_pw_count = get_pw_count()
        if current_pw_count < 14:
            available_pws = [c for score, c, roles in scored_candidates if "planeswalker" in c.get("type_line", "").lower() and c["name"].lower() not in deck_cards]
            for pw_card in available_pws:
                if current_pw_count >= 14:
                    break
                # Replace lowest scored non-planeswalker, non-enabler synergy card
                non_pw_synergy = [c for c in categorized["synergy"] if "planeswalker" not in c.get("type_line", "").lower() and c["name"].lower() not in {"the chain veil", "oath of teferi", "ichormoon gauntlet", "displacer kitten"}]
                if non_pw_synergy:
                    to_remove = non_pw_synergy[-1]
                    rem_price = _effective_card_price(to_remove)
                    categorized["synergy"].remove(to_remove)
                    deck_cards.pop(to_remove["name"].lower(), None)
                    running_price = max(0.0, running_price - rem_price)
                    current_nonlands -= 1
                    if add_card(pw_card, "synergy"):
                        current_nonlands += 1
                        current_pw_count += 1
                    else:
                        # Restore removed card if replacement could not be added
                        deck_cards[to_remove["name"].lower()] = to_remove
                        categorized["synergy"].append(to_remove)
                        running_price += rem_price
                        current_nonlands += 1

    # Invariant Backfill: If nonlands are short of target (e.g. tight budget guard), backfill cheapest legal cards first
    if current_nonlands < target_nonlands:
        cheapest_fallback = sorted(
            filtered_pool,
            key=lambda card_obj: prices_map.get(card_obj["name"], DEFAULT_SENTINEL_PRICE)
        )
        for c in cheapest_fallback:
            if current_nonlands >= target_nonlands:
                break
            if "land" not in classify_card_role(c):
                if add_card(c, "synergy", enforce_budget_cap=False):
                    current_nonlands += 1

    # Budget Reconciliation: if running_price + adapted basic-land floor exceeds budget cap, swap highest-priced
    # low-coherence/non-floor nonland cards with cheap ON-PLAN unused legal nonland cards first (preserves 100 cards).
    adapted_land_count = max(cfg["target_lands"], 100 - num_commanders - len(deck_cards))
    land_floor_cost = adapted_land_count * 0.10
    if enforce_running_budget and (running_price + land_floor_cost > budget_total_target):
        pre_coh = compute_plan_coherence(
            primary_commander, categorized, detected_archetypes,
            vec_cache=vec_cache, partner_commanders=commanders[1:],
        )
        pre_orphans = set(pre_coh["orphans"])
        meta_mech_map = {m[7]: m[3] for m in candidate_meta}
        meta_raw_map = {m[7]: m[2] for m in candidate_meta}

        def _repl_sort_key(card_obj: dict[str, Any]) -> tuple[int, float, float, str]:
            nl_r = card_obj["name"].lower()
            p_r = float(prices_map.get(card_obj["name"], DEFAULT_SENTINEL_PRICE))
            mg_r = compute_marginal_graph_gain(
                cand_vec=_get_vec(card_obj),
                cmd_vec=primary_cmd_vec,
                deck_produces=deck_produces,
                deck_consumes=deck_consumes,
                role="synergy",
                has_mech_signal=(meta_mech_map.get(nl_r, 0.0) > 0.0),
                apply_orphan_penalty=False,
                cmd_edge_result=cmd_edge_cache.get(nl_r),
                compute_reason=False,
                core_events=primary_core_events,
            )
            on_plan = 0 if (mg_r["has_cmd_edge"] or mg_r["has_deck_edge"]) else 1
            return (on_plan, round(p_r, 2), -meta_raw_map.get(nl_r, 0.0), nl_r)

        max_removable_p = max(
            (_effective_card_price(ex) for rn in ("synergy", "win_con", "draw", "removal", "ramp") for ex in categorized[rn]),
            default=0.0,
        )
        cheap_repls = sorted(
            (
                c_cand for c_cand in filtered_pool
                if c_cand["name"].lower() not in deck_cards
                and c_cand["name"].lower() not in commander_names_lower
                and "land" not in classify_card_role(c_cand)
                and float(prices_map.get(c_cand["name"], DEFAULT_SENTINEL_PRICE)) < min(DEFAULT_SENTINEL_PRICE, max_removable_p)
            ),
            key=_repl_sort_key,
        )
        repl_idx = 0
        for protect_floor in (True, False):
            while (running_price + land_floor_cost > budget_total_target) and repl_idx < len(cheap_repls):
                repl = cheap_repls[repl_idx]
                repl_idx += 1
                repl_nl = repl["name"].lower()
                if repl_nl in deck_cards or repl_nl in commander_names_lower:
                    continue
                if intents.get("is_planeswalker_theme") and "planeswalker" in repl.get("type_line", "").lower() and get_pw_count() >= max_pw_quota:
                    continue
                repl_ck = _gc_key(repl["name"])
                if not cfg["allow_mld"] and is_mass_land_denial_card(repl):
                    continue
                if not cfg["allow_combos"] and repl_ck in DISALLOWED_LOW_BRACKET_COMBOS:
                    continue
                if repl_ck in GAME_CHANGERS_59 and cfg["max_game_changers"] is not None:
                    cur_gc_r = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in GAME_CHANGERS_59) + sum(
                        1 for nm in deck_cards if _gc_key(nm) in GAME_CHANGERS_59
                    )
                    if cur_gc_r >= cfg["max_game_changers"]:
                        continue
                if repl_ck in PERMANENT_FAST_MANA_12 and cfg["max_fast_mana"] is not None:
                    cur_pfm_r = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in PERMANENT_FAST_MANA_12) + sum(
                        1 for nm in deck_cards if _gc_key(nm) in PERMANENT_FAST_MANA_12
                    )
                    if cur_pfm_r >= cfg["max_fast_mana"]:
                        continue
                if cfg["max_extra_turns"] is not None and is_extra_turn_card(repl):
                    cur_et_r = sum(1 for c_obj in commanders if is_extra_turn_card(c_obj)) + sum(
                        1 for c_obj in deck_cards.values() if is_extra_turn_card(c_obj)
                    )
                    if cur_et_r >= cfg["max_extra_turns"]:
                        continue
                repl_p = _effective_card_price(repl)
                # Prefer removing priciest non-floor orphan/low-synergy cards first
                removable: list[tuple[int, float, str, dict[str, Any]]] = []
                for role_name in ("synergy", "win_con", "draw", "removal", "ramp"):
                    for existing in categorized[role_name]:
                        if protect_floor and existing["name"].lower() in floor_card_names:
                            continue
                        ex_p = _effective_card_price(existing)
                        if ex_p > repl_p + 0.01:
                            ex_orphan = 0 if existing["name"] in pre_orphans else 1
                            removable.append((ex_orphan, -ex_p, role_name, existing))
                if not removable:
                    break
                removable.sort(key=lambda item: (item[0], item[1]))
                _, neg_old_p, old_role, old_card = removable[0]
                old_p = -neg_old_p
                categorized[old_role].remove(old_card)
                deck_cards.pop(old_card["name"].lower(), None)
                running_price = max(0.0, running_price - old_p)
                repl["price"] = prices_map.get(repl["name"], get_card_price(conn, repl["name"]))
                repl.pop("selection_reason", None)
                repl.pop("graph_edges", None)
                deck_cards[repl_nl] = repl
                categorized[old_role].append(repl)
                running_price += repl_p
                _register_vec_events(_get_vec(repl))

    # 7. Assemble Lands (Adaptive target_lands for 100-card invariant guarantee)
    spells = [c for c in deck_cards.values() if "land" not in classify_card_role(c)]
    target_lands = cfg["target_lands"]
    target_nonlands = 100 - num_commanders - target_lands
    if len(spells) < target_nonlands:
        target_lands = 100 - num_commanders - len(spells)

    remaining_land_budget = (budget_total_target - running_price - 0.60) if enforce_running_budget else None
    pre_land_gc = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in GAME_CHANGERS_59) + sum(
        1 for nm in deck_cards if _gc_key(nm) in GAME_CHANGERS_59
    )
    pre_land_pfm = sum(1 for c_obj in commanders if _gc_key(c_obj.get("name") or "") in PERMANENT_FAST_MANA_12) + sum(
        1 for nm in deck_cards if _gc_key(nm) in PERMANENT_FAST_MANA_12
    )
    lands = assemble_lands(
        conn=conn,
        allowed_colors=allowed_colors,
        target_lands=target_lands,
        spells=spells,
        bracket=bracket,
        budget=budget,
        house_rules=house_rules_set,
        custom_bans=custom_bans_set,
        intents=intents,
        remaining_budget=remaining_land_budget,
        existing_gc_count=pre_land_gc,
        existing_pfm_count=pre_land_pfm,
    )
    
    # Invariant Land Guarantee: Ensure lands length matches target_lands exactly
    basic_lookup = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
    fallback_basic_name = basic_lookup[sorted(allowed_colors)[0]] if allowed_colors else "Wastes"
    fallback_basic = db.get_card_by_name(conn, fallback_basic_name)

    while len(lands) < target_lands and fallback_basic:
        lands.append(fallback_basic)
    if len(lands) > target_lands:
        lands = lands[:target_lands]

    # Absolute 100-card invariant guarantee
    current_total = num_commanders + len(spells) + len(lands)
    while current_total < 100 and fallback_basic:
        lands.append(fallback_basic)
        current_total += 1
    while current_total > 100 and len(lands) > 0:
        lands.pop()
        current_total -= 1

    categorized["lands"] = lands

    # 8. Compute Deck Statistics, Pricing, Plan Coherence & Hypergeometric Consistency
    full_decklist_cards = commanders + list(deck_cards.values()) + lands
    all_deck_names = [c["name"] for c in full_decklist_cards]
    final_prices_map = get_bulk_prices(conn, all_deck_names)

    # Recompute exact final event counts so backfilled selection_reason reflects the final 100-card deck
    deck_produces.clear()
    deck_consumes.clear()
    deck_prod_counts.clear()
    deck_cons_counts.clear()
    _register_vec_events(primary_cmd_vec)
    for partner_cmd in commanders[1:]:
        _register_vec_events(_get_vec(partner_cmd))
    for role_name in ("ramp", "draw", "removal", "win_con", "synergy"):
        for c in categorized[role_name]:
            _register_vec_events(_get_vec(c))

    # Backfill explainable selection_reason / graph_edges for Step 4/4.5/4.8 locked, reconciled, or orphan-flipped cards
    coherence_report = compute_plan_coherence(
        primary_commander, categorized, detected_archetypes,
        vec_cache=vec_cache, partner_commanders=commanders[1:],
    )
    orphan_set = set(coherence_report["orphans"])
    for role_name in ("ramp", "draw", "removal", "win_con", "synergy"):
        for c in categorized[role_name]:
            final_is_orphan = c["name"] in orphan_set
            if not c.get("selection_reason") or c.get("is_plan_orphan") != final_is_orphan:
                cvec = _get_vec(c)
                # Exclude card's own counts when explaining its synergy with the rest of the deck
                adj_prod = dict(deck_produces)
                adj_cons = dict(deck_consumes)
                adj_pcnt = dict(deck_prod_counts)
                adj_ccnt = dict(deck_cons_counts)
                for ev, w in cvec.produces.items():
                    if ev in cvec.innate_produces and not ev.startswith("tribal:"):
                        continue
                    adj_prod[ev] = max(0.0, adj_prod.get(ev, 0.0) - min(1.5, w))
                    adj_pcnt[ev] = max(0, adj_pcnt.get(ev, 0) - 1)
                for ev, w in cvec.consumes.items():
                    adj_cons[ev] = max(0.0, adj_cons.get(ev, 0.0) - min(1.5, w))
                    adj_ccnt[ev] = max(0, adj_ccnt.get(ev, 0) - 1)
                mg = compute_marginal_graph_gain(
                    cand_vec=cvec,
                    cmd_vec=primary_cmd_vec,
                    deck_produces=adj_prod,
                    deck_consumes=adj_cons,
                    role=role_name,
                    has_mech_signal=(c["name"].lower() in floor_card_names),
                    apply_orphan_penalty=False,
                    deck_prod_counts=adj_pcnt,
                    deck_cons_counts=adj_ccnt,
                    cmd_edge_result=cmd_edge_cache.get(c["name"].lower()),
                    compute_reason=True,
                    core_events=primary_core_events,
                )
                c["selection_reason"] = mg["reason"]
                c["graph_edges"] = mg["matched_events"]
            c["is_plan_orphan"] = final_is_orphan

    total_price_usd = 0.0
    for c in full_decklist_cards:
        c_name = c["name"]
        if c_name.lower() in BASIC_LANDS:
            p_val = 0.10
        else:
            raw_p = c.get("price")
            if raw_p is None or raw_p == DEFAULT_SENTINEL_PRICE:
                raw_p = final_prices_map.get(c_name, DEFAULT_SENTINEL_PRICE)
            p_val = 0.25 if raw_p == DEFAULT_SENTINEL_PRICE else round(float(raw_p), 2)
        c["price"] = p_val
        c["mana_pool_url"] = get_manapool_affiliate_url(c_name, ref="loreweaver", source="loreweaver_deck")
        total_price_usd += p_val
    total_price_usd = round(total_price_usd, 2)

    nonland_spells = [c for c in full_decklist_cards if "land" not in classify_card_role(c) and c["name"] not in {cmd["name"] for cmd in commanders}]

    avg_cmc = round(sum(c.get("cmc", 0.0) for c in nonland_spells) / max(1, len(nonland_spells)), 2)

    mana_curve: dict[str, int] = {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6+": 0}
    for c in nonland_spells:
        cmc_val = int(c.get("cmc", 0))
        if cmc_val >= 6:
            mana_curve["6+"] += 1
        else:
            mana_curve[str(cmc_val)] += 1

    land_count = len(lands)
    ramp_count = len(categorized["ramp"])
    total_deck = num_commanders + len(spells) + len(lands)
    p_3_lands_t3 = hypergeometric_cdf_ge(total_deck, 9, land_count, 3) * 100.0
    p_turn2_ramp = calculate_joint_consistency(total_deck, 8, land_count, 2, ramp_count, 1, 0, 0) * 100.0
    consistency = {
        "p_3_lands_turn_3": f"{p_3_lands_t3:.1f}%",
        "p_land_and_ramp_turn_2": f"{p_turn2_ramp:.1f}%"
    }

    engine_dossier = detect_resource_profile(primary_commander)

    # Detailed Win Condition & Engine Walkthrough
    cmd_name = " & ".join(c["name"] for c in commanders)
    cmd_oracle = " ".join((c.get("oracle_text") or "").lower() for c in commanders)

    if intents.get("is_planeswalker_theme"):
        win_con_exec = generate_planeswalker_blueprint(commanders, deck_cards, preferred_win_con, bracket, intents)
    elif "adds {c}{c}" in cmd_oracle or "belbe" in cmd_name.lower():
        win_con_exec = (
            f"⚡ Belbe Operational Engine: Deploys cheap 1–2 CMC symmetric bleeders (e.g. Creeping Bloodsucker, "
            f"Sanctum of Stone Fangs, Night Market Lookout, Thornbow Archer) to reliably trigger Belbe for up to 6 {{C}} "
            f"colorless mana. Leverages flash enablers (Liberator, Urza's Battlethopter, Shimmer Myr, Vedalken Orrery) "
            f"to consume mana generated during opponents' postcombat main phases, casting massive colorless bombs "
            f"(Portal to Phyrexia, Void Winnower, Wurmcoil Engine, Eldrazi Titans) at instant speed."
        )
    else:
        win_con_exec = (
            f"Executes victory through {preferred_win_con.upper()} using key cards: "
            f"{', '.join(c['name'] for c in categorized['win_con'][:3])}. "
            f"Engine catalyst: {engine_dossier.get('catalyst', 'Resource acceleration')}. "
            f"Tuned for Bracket {bracket} ({cfg['name']})."
        )

    # Exportable text decklist
    text_lines = [f"// Commander"]
    for cmd in commanders:
        text_lines.append(f"1 {cmd['name']}")
    text_lines.append("")

    for role, group in categorized.items():
        if not group:
            continue
        text_lines.append(f"// {role.capitalize()} ({len(group)})")
        counts: dict[str, int] = {}
        for c in group:
            counts[c["name"]] = counts.get(c["name"], 0) + 1
        for name, cnt in sorted(counts.items()):
            text_lines.append(f"{cnt} {name}")
        text_lines.append("")

    export_decklist = "\n".join(text_lines).strip()

    all_deck_cards_for_audit = commanders + spells + lands
    bracket_compliance = validate_deck_bracket(all_deck_cards_for_audit, bracket)
    leg_nonlands_in_99 = sum(
        1 for c in spells
        if "legendary" in (c.get("type_line") or "").lower()
        and "land" not in (c.get("type_line") or "").lower()
    )
    if "legendary_historic_matters" in detected_archetypes:
        coherence_report["legendary_nonlands_in_99"] = leg_nonlands_in_99
        if leg_nonlands_in_99 < 25:
            coherence_report["legendary_density_note"] = (
                f"Budget/color pool reached {leg_nonlands_in_99}/25 legendary nonlands in the 99."
            )

    if "kicked_spell_cast" in detected_archetypes:
        kicker_in_99 = sum(1 for c in spells if is_kicker_card(c))
        coherence_report["kicker_spells_in_99"] = kicker_in_99
        if not cfg["cedh_meta"]:
            coherence_report["kicker_target_range"] = [15, 25]
            if kicker_in_99 < 15:
                coherence_report["kicker_density_note"] = (
                    f"Budget/color pool reached {kicker_in_99}/15 kicker spells in the 99."
                )

    return {
        "commander": primary_commander,
        "commanders": commanders,
        "deck_idea": deck_idea,
        "bracket": {
            "tier": bracket,
            "name": cfg["name"],
            "setup_turns": cfg["setup_turns"],
            "description": cfg["description"]
        },
        "bracket_compliance": bracket_compliance,
        "budget": budget,
        "house_rules": sorted(house_rules_set),
        "custom_bans": sorted(custom_bans_set),
        "preferred_win_con": preferred_win_con,
        "win_con_execution": win_con_exec,
        "total_cards": num_commanders + len(spells) + len(lands),
        "stats": {
            "card_count": num_commanders + len(spells) + len(lands),
            "avg_cmc": avg_cmc,
            "total_price": total_price_usd,
            "total_price_usd": total_price_usd,
            "budget_target_usd": BUDGET_TOTAL_DECK_TARGETS.get(budget, 250.0),
            "mana_curve": mana_curve,
            "roles": {
                "lands": len(lands),
                "ramp": len(categorized["ramp"]),
                "draw": len(categorized["draw"]),
                "removal": len(categorized["removal"]),
                "win_con": len(categorized["win_con"]),
                "synergy": len(categorized["synergy"])
            },
            "hypergeometric_consistency": consistency,
            "plan_coherence_pct": coherence_report["coherence_pct"],
            "orphan_count": coherence_report["orphan_count"],
            "synergy_orphan_count": coherence_report["synergy_orphan_count"],
        },
        "coherence": coherence_report,
        "engine_dossier": engine_dossier,
        "categories": {
            "commander": commanders,
            "ramp": categorized["ramp"],
            "draw": categorized["draw"],
            "removal": categorized["removal"],
            "win_con": categorized["win_con"],
            "synergy": categorized["synergy"],
            "lands": categorized["lands"]
        },
        "decklist_text": export_decklist,
        "exports": deck_exporter.export_all_formats({
            "commanders": commanders,
            "commander": primary_commander,
            "categories": {
                "commander": commanders,
                "ramp": categorized["ramp"],
                "draw": categorized["draw"],
                "removal": categorized["removal"],
                "win_con": categorized["win_con"],
                "synergy": categorized["synergy"],
                "lands": categorized["lands"]
            }
        })
    }
