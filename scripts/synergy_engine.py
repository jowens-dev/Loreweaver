"""Intrinsic Synergy Graph & Verb-Matching Engine for Loreweaver.

Evaluates cards through mechanical rules-text state transitions (Inputs / Triggers and Outputs / State Changes).
Identifies closed feedback loops (engines), weights direct Commander synergies at 2.5x,
and calculates composite scores using logarithmic budget drag and obscurity (spice) bonuses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

try:
    from scripts.pricing_engine import (
        calculate_price_penalty,
        calculate_spice_bonus,
        calculate_composite_score,
        get_manapool_affiliate_url,
        DEFAULT_SENTINEL_PRICE,
        DEFAULT_BETA
    )
except ImportError:
    from pricing_engine import (
        calculate_price_penalty,
        calculate_spice_bonus,
        calculate_composite_score,
        get_manapool_affiliate_url,
        DEFAULT_SENTINEL_PRICE,
        DEFAULT_BETA
    )

ALL_DOMAINS = [
    "creature_etb",
    "artifact_etb",
    "creature_dies",
    "artifact_dies",
    "card_draw",
    "card_discard",
    "life_gain",
    "life_loss",
    "counter_placed",
    "token_created",
    "graveyard_fill",
    "spells_cast",
    "land_etb",
    "mana_ramp",
]

DOMAIN_LABELS = {
    "creature_etb": "creature entering the battlefield",
    "artifact_etb": "artifact entering the battlefield",
    "creature_dies": "creature dying / death triggers",
    "artifact_dies": "artifact sacrifice / graveyard triggers",
    "card_draw": "drawing cards",
    "card_discard": "discarding cards",
    "life_gain": "gaining life",
    "life_loss": "opponent life loss / damage",
    "counter_placed": "+1/+1 and loyalty counters",
    "token_created": "creating tokens",
    "graveyard_fill": "filling the graveyard / milling",
    "spells_cast": "casting spells / magecraft",
    "land_etb": "landfall triggers",
    "mana_ramp": "mana acceleration",
}

# Regex patterns for card triggers / fuel requirements (Inputs)
INPUT_PATTERNS: dict[str, list[str]] = {
    "creature_etb": [
        r"whenever\s+.*(another\s+)?creature.*enters",
        r"when(ever)?\s+(this\s+creature|~)\s+enters",
        r"whenever\s+you\s+cast\s+a\s+creature\s+spell"
    ],
    "artifact_etb": [
        r"whenever\s+.*(an\s+)?artifact.*enters",
        r"whenever\s+you\s+cast\s+an\s+artifact"
    ],
    "creature_dies": [
        r"whenever\s+.*(creature|permanent).*\s+dies",
        r"when(ever)?\s+(this\s+creature|~)\s+dies",
        r"whenever\s+a\s+creature\s+is\s+put\s+into\s+a\s+graveyard",
        r"creature\s+you\s+control\s+dies"
    ],
    "artifact_dies": [
        r"whenever\s+an\s+artifact\s+(you\s+control\s+)?is\s+put\s+into\s+a\s+graveyard",
        r"whenever\s+you\s+sacrifice\s+an\s+artifact",
        r"whenever\s+a\s+treasure\s+is\s+sacrificed"
    ],
    "card_draw": [
        r"whenever\s+you\s+draw\s+a\s+card",
        r"whenever\s+a\s+player\s+draws\s+a\s+card",
        r"draw\s+your\s+second\s+card",
        r"more\s+cards\s+in\s+hand",
        r"cards\s+in\s+(your\s+)?hand",
        r"hand\s+size"
    ],
    "card_discard": [
        r"whenever\s+you\s+discard\s+a\s+card",
        r"whenever\s+an\s+opponent\s+discards",
        r"whenever\s+a\s+player\s+discards"
    ],
    "life_gain": [
        r"whenever\s+you\s+gain\s+life",
        r"for\s+each\s+1\s+life\s+you\s+gained"
    ],
    "life_loss": [
        r"whenever\s+an\s+opponent\s+loses\s+life",
        r"whenever\s+a\s+(player|opponent)\s+is\s+dealt\s+damage",
        r"deals\s+damage\s+to\s+(an\s+opponent|a\s+player)",
        r"lost\s+life\s+this\s+turn"
    ],
    "counter_placed": [
        r"whenever\s+.*counters?\s+(are|is)\s+put",
        r"whenever\s+you\s+put\s+.*counter",
        r"modified\s+creatures"
    ],
    "token_created": [
        r"whenever\s+you\s+create\s+.*token",
        r"if\s+one\s+or\s+more\s+tokens\s+would\s+be\s+created"
    ],
    "graveyard_fill": [
        r"whenever\s+a\s+card\s+is\s+put\s+into\s+your\s+graveyard",
        r"cards?\s+in\s+your\s+graveyard",
        r"undergrowth",
        r"return\s+.*\s+from\s+your\s+graveyard",
        r"leaves?\s+(your\s+)?graveyard",
        r"search\s+your\s+graveyard"
    ],
    "spells_cast": [
        r"whenever\s+(a\s+player|you)\s+casts?\s+(a\s+spell|an\s+instant|a\s+sorcery|a\s+noncreature|an\s+artifact)",
        r"magecraft",
        r"prowess",
        r"storm"
    ],
    "land_etb": [
        r"landfall",
        r"whenever\s+a\s+land\s+enters",
        r"sacrifice\s+a\s+(swamp|land|forest|mountain|island|plains)",
        r"whenever\s+a\s+land.*\s+is\s+put\s+into\s+a\s+graveyard"
    ],
    "mana_ramp": [
        r"whenever\s+you\s+tap\s+a\s+land\s+for\s+mana",
        r"whenever\s+you\s+add\s+mana"
    ],
}

# Regex patterns for state changes caused by card (Outputs)
OUTPUT_PATTERNS: dict[str, list[str]] = {
    "creature_etb": [
        r"create\s+(a|two|three|\d+|x)?\s*(tapped\s+)?.*creature\s+token",
        r"return\s+(target\s+)?creature\s+card\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
        r"return\s+.*\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
        r"put\s+a\s+creature\s+card\s+from\s+your\s+hand\s+onto\s+the\s+battlefield"
    ],
    "artifact_etb": [
        r"create\s+.*treasure\s+token",
        r"create\s+.*clue\s+token",
        r"create\s+.*food\s+token",
        r"create\s+.*blood\s+token",
        r"create\s+.*artifact\s+token",
        r"put\s+(?:an?\s+)?artifact[^\n]*onto\s+the\s+battlefield"
    ],
    "creature_dies": [
        r"sacrifice\s+(a|another|one\s+or\s+more|two|\d+|x|a\s+nontoken)\s+creature",
        r"each\s+player\s+sacrifices\s+a\s+creature",
        r"each\s+opponent\s+sacrifices\s+a\s+creature"
    ],
    "artifact_dies": [
        r"sacrifice\s+an\s+artifact",
        r"sacrifice\s+a\s+treasure",
        r"destroy\s+target\s+artifact"
    ],
    "card_draw": [
        r"draw\s+(a|\d+|x)?\s*cards?",
        r"investigate"
    ],
    "card_discard": [
        r"discard\s+(a|\d+|x)?\s*cards?",
        r"each\s+player\s+discards",
        r"each\s+opponent\s+discards"
    ],
    "life_gain": [
        r"you\s+gain\s+(\d+|x)?\s*life",
        r"lifelink",
        r"gains?\s+lifelink"
    ],
    "life_loss": [
        r"each\s+opponent\s+loses\s+(\d+|x)?\s*life",
        r"deals?\s+(\d+|x)?\s*damage\s+to\s+each\s+opponent",
        r"target\s+(player|opponent)\s+loses\s+(\d+|x)?\s*life",
        r"deals?\s+(\d+|x)?\s*damage\s+to\s+(any\s+target|target\s+opponent|target\s+player)"
    ],
    "counter_placed": [
        r"put\s+(a|one|two|\d+|x)?\s*(\+1\/\+1\s+)?counter",
        r"proliferate"
    ],
    "token_created": [
        r"create\s+.*token"
    ],
    "graveyard_fill": [
        r"mill\s+(\d+|x)?\s*cards?",
        r"surveil\s*(\d+|x)?",
        r"put\s+the\s+top\s+.*into\s+your\s+graveyard",
        r"counter\s+(that\s+spell|target\s+spell)"
    ],
    "spells_cast": [
        r"copy\s+target\s+(instant|sorcery)\s+spell",
        r"(you|that\s+player)\s+may\s+cast\s+.*without\s+paying"
    ],
    "land_etb": [
        r"you\s+may\s+play\s+an\s+additional\s+land",
        r"search\s+your\s+library\s+for\s+a\s+(basic\s+)?land.*onto\s+the\s+battlefield",
        r"sacrifice\s+a\s+(swamp|land)"
    ],
    "mana_ramp": [
        r"add\s+\{",
        r"adds\s+\{",
        r"adds?\s+.*mana"
    ],
}


# Mechanical payoff / directionality tags (distinguishes repeatable payoffs from one-shot costs)
MECHANICAL_TAG_PATTERNS: dict[str, list[str]] = {
    "counters_own_spell": [
        r"whenever\s+(?:you|a\s+player)\s+casts?\s+(?:a|an)\s+(?:noncreature|artifact|spell)[^\n]*\bcounter\s+(?:that\s+spell|it)\b",
        r"whenever\s+a\s+player\s+casts?\s+a\s+spell[^\n]*flip\s+a\s+coin[^\n]*\bcounter\s+that\s+spell\b",
        r"whenever\s+the\s+first\s+noncreature\s+spell(?:\s+of\s+a\s+turn)?\s+is\s+cast[^\n]*\bcounter\s+that\s+spell\b",
        r"all\s+spells\s+are\s+countered\s+unless",
        r"whenever\s+a\s+(?:player\s+casts\s+a\s+)?spell\s+is\s+cast[^\n]*any\s+(?:other\s+)?player\s+may\s+pay[^\n]*\bcounter\s+(?:that|the)\s+spell\b",
        r"whenever\s+a\s+player\s+casts\s+a\s+spell[^\n]*any\s+(?:other\s+)?player\s+may\s+pay[^\n]*\bcounter\s+(?:that\s+spell|the\s+spell|it)\b",
    ],
    "exiles_own_spell": [
        r"whenever\s+a\s+player\s+casts?\s+a\s+spell\s+from\s+(?:their\s+)?hand[^\n]*exiles?\s+it",
        r"exiles?\s+it[^\n]*bottom\s+of\s+(?:their\s+)?library",
    ],
    "payoff_on_death": [
        r"whenever\s+(?:[^\n.]+?\s+)?(?:creature|permanent)(?:\s+[^\n.]+?)?\s+dies",
        r"whenever\s+(?:a\s+player|an\s+opponent|you)\s+sacrifices?\s+a\s+(?:permanent|creature|artifact|land)",
        r"whenever\s+a\s+token\s+you\s+control\s+leaves\s+the\s+battlefield",
        r"whenever\s+a\s+creature\s+card\s+is\s+put\s+into\s+(?:a|your)\s+graveyard\s+from\s+anywhere",
    ],
    "payoff_on_discard": [
        r"whenever\s+(?:you|an\s+opponent|a\s+player)\s+discards?\s+(?:a|an)\s+(?:[\w,\s-]+\s+)?card",
        r"whenever\s+you\s+cycle\s+or\s+discard\s+(?:a|an)\s+(?:[\w,\s-]+\s+)?card",
        r"\bmadness\b",
        r"whenever\s+(?:you|an\s+opponent|a\s+player)\s+discards?\s+one\s+or\s+more\s+cards",
        r"whenever\s+an\s+opponent\s+discards\b",
        r"whenever\s+you\s+discard\b",
    ],
    "payoff_on_counter": [
        r"if\s+one\s+or\s+more\s+\+1/\+1\s+counters?\s+would\s+be\s+put",
        r"that\s+many\s+plus\s+one\s+\+1/\+1\s+counters?",
        r"twice\s+that\s+many\s+(?:\+1/\+1\s+)?counters?",
        r"double\s+the\s+number\s+of\s+(?:each\s+kind\s+of\s+)?\+1/\+1\s+counters?",
        r"whenever\s+(?:one\s+or\s+more|\w+)\s+\+1/\+1\s+counters?\s+(?:is|are)\s+put",
        r"each\s+creature\s+you\s+control\s+with\s+a\s+\+1/\+1\s+counter",
        r"\bproliferate\b",
        r"put\s+its\s+counters\s+on\s+(?:the\s+ozolith|target)",
    ],
    "payoff_on_hand_size": [
        r"no\s+maximum\s+hand\s+size",
        r"equal\s+to\s+the\s+number\s+of\s+cards\s+in\s+your\s+hand",
        r"gain\s+life\s+equal\s+to\s+the\s+number\s+of\s+cards\s+in\s+your\s+hand",
        r"whenever\s+you\s+draw\s+a\s+card.*?(?:loses?\s+\d+\s+life|deals?\s+\d+\s+damage|\+1/\+1\s+counter|mill)",
        r"whenever\s+you\s+draw\s+your\s+second\s+card",
    ],
    "payoff_on_lifegain": [
        r"whenever\s+you\s+gain\s+life",
        r"whenever\s+another\s+creature\s+enters.*?you\s+gain\s+1\s+life",
        r"for\s+each\s+1\s+life\s+you\s+gained",
    ],
    "mass_reanimation": [
        r"each\s+player\s+exiles\s+all\s+creature\s+cards\s+from\s+(?:their|his\s+or\s+her)\s+graveyard",
        r"returns?\s+all\s+creature\s+cards\s+of\s+the\s+chosen\s+type",
        r"all\s+creature\s+cards\s+from\s+all\s+graveyards\s+onto\s+the\s+battlefield",
        r"put\s+all\s+creature\s+cards\s+(?:from|in)\s+all\s+graveyards\s+onto\s+the\s+battlefield",
        r"return\s+(?:all|two|three|x)\s+target\s+creature\s+cards\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
        r"return\s+each\s+creature\s+card\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
    ],
    "payoff_on_hellbent": [
        r"\bhellbent\b",
        r"one\s+or\s+fewer\s+cards\s+in\s+hand",
        r"no\s+cards\s+in\s+hand",
        r"whenever\s+you\s+discard\s+a\s+card,\s*you\s+may\s+(?:exile|cast|play)",
        r"creatures?\s+with\s+power\s+greater\s+than\s+the\s+number\s+of\s+cards\s+in\s+hand",
        r"at\s+the\s+beginning\s+of\s+your\s+end\s+step,\s*discard\s+your\s+hand",
    ],
    "payoff_on_tokens": [
        r"if\s+one\s+or\s+more\s+tokens\s+would\s+be\s+created",
        r"twice\s+that\s+many\s+of\s+those\s+tokens",
        r"whenever\s+a\s+creature\s+(?:you\s+control\s+)?enters.*?deals?\s+.*?\s+damage",
        r"creatures\s+you\s+control\s+get\s+\+[1-9]/\+[1-9]",
        r"creatures\s+you\s+control\s+get\s+\+x/\+x",
        r"draw\s+a\s+card\s+for\s+each\s+creature\s+you\s+control",
    ],
    "payoff_on_opponent_draw": [
        r"whenever\s+(?:an\s+opponent|a\s+player)\s+draws\s+a\s+card",
        r"each\s+player\s+discards\s+(?:all\s+the\s+cards\s+in\s+)?their\s+hand.*?draws",
        r"each\s+player\s+discards\s+their\s+hand",
        r"whenever\s+you\s+draw\s+a\s+card[^\n]*(?:loses?\s+\d+\s+life|deals?\s+\d+\s+damage|create\s+a[^\n]*token)",
    ],
    "payoff_on_defender": [
        r"assigns?\s+combat\s+damage\s+equal\s+to\s+(?:its|their)\s+toughness",
        r"toughness\s+rather\s+than\s+(?:its|their)\s+power",
        r"can\s+attack\s+as\s+though\s+(?:they|it)\s+didn'?t\s+have\s+defender",
        r"creatures?\s+you\s+control\s+with\s+defender",
        r"each\s+creature\s+you\s+control\s+with\s+defender",
    ],
    "payoff_on_landfall": [
        r"\blandfall\b",
        r"whenever\s+a\s+land(?:\s+you\s+control)?\s+enters",
        r"you\s+may\s+play\s+an\s+additional\s+land",
        r"you\s+may\s+play\s+lands\s+from\s+your\s+graveyard",
    ],
    "payoff_on_bounce_recast": [
        r"when(?:ever)?\s+[^\n]*enters[^\n]*return\s+(?:a|another|target)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand",
        r"whenever\s+you\s+cast\s+a\s+creature\s+spell[^\n]*draw\s+a\s+card",
    ],
    "payoff_on_evasive_combat": [
        r"\bninjutsu\b",
        r"whenever\s+a\s+ninja\b",
        r"whenever\s+(?:a|one\s+or\s+more)\s+creatures?\s+you\s+control\s+deals?\s+combat\s+damage\s+to\s+a\s+player[^\n]*draw",
    ],
    "payoff_on_attack_trigger": [
        r"whenever\s+(?:one\s+or\s+more|a|an)\s+(?:other\s+)?(?:creatures?|attacking)[^\n]*attacks?",
        r"attacking\s+creatures\s+you\s+control\s+(?:have|gain|get)",
        r"if\s+a\s+source\s+you\s+control\s+would\s+deal\s+damage[^\n]*double",
        r"attacks[^\n]*create[^\n]*tapped\s+and\s+attacking",
    ],
    "payoff_on_enchantress": [
        r"whenever\s+you\s+cast\s+an\s+enchantment",
        r"\bconstellation\b",
        r"whenever\s+an\s+enchantment\s+(?:you\s+control\s+)?enters",
        r"enchantment\s+spells\s+you\s+cast\s+cost\s+\{\d+\}\s+less",
    ],
    "payoff_on_blink_etb": [
        r"exile\s+(?:target|up\s+to|another)[^\n]*return\s+(?:it|that\s+card|them)\s+to\s+the\s+battlefield",
        r"if\s+(?:a\s+permanent|an\s+artifact\s+or\s+creature)\s+entering[^\n]*triggers\s+an\s+additional\s+time",
        r"copy\s+target\s+triggered\s+ability",
    ],
    "payoff_on_exile_cast": [
        r"whenever\s+you\s+(?:cast\s+a\s+spell|play\s+a\s+card)\s+from\s+exile",
        r"whenever\s+an\s+artifact[^\n]*(?:is\s+put\s+into\s+a\s+graveyard|enters|leaves)",
        r"whenever\s+a\s+token[^\n]*leaves",
    ],
    "payoff_on_gy_permanent": [
        r"sacrifice\s+(?:~|this\s+\w+|it)\s*:",
        r"when\s+[^\n]*enters,\s*each\s+player\s+sacrifices",
    ],
}


@dataclass
class CardVector:
    """State transition vector representation of a Magic card."""
    name: str
    type_line: str
    cmc: float
    oracle_text: str
    inputs: dict[str, float] = field(default_factory=dict)
    outputs: dict[str, float] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)
    innate_outputs: set[str] = field(default_factory=set)
    is_permanent: bool = False
    is_repeatable: bool = False


def is_spell_redirect_search_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders like Mishra that search library/graveyard for a same-name cast spell."""
    o = cmd_vec.oracle_text
    return (
        "whenever you cast" in o
        and "same name" in o
        and ("search your graveyard" in o or "search your library" in o)
    )


def has_counter_plan(cmd_text: str) -> bool:
    """Return True when counters are the commander's actual plan rather than an incidental self-reward."""
    o = (cmd_text or "").lower()
    if "proliferate" in o:
        return True
    if re.search(r"\b(?:bolster|support|evolve|adapt|modular|graft|outlast|backup|mentor|training)\b", o):
        return True
    if "+1/+1 counter" not in o:
        return False
    # Counter scaling, removal, enters-with, or cross-creature placement (clause/line-scoped to avoid Yahenni/Grimgrin false positives)
    if any(p in o for p in (
        "number of +1/+1 counters",
        "for each +1/+1 counter",
        "with a +1/+1 counter",
    )):
        return True
    if re.search(r"(?:put|distribute)\b[^.\n]*\+1/\+1\s+counters?[^.\n]*\bon\s+(?:target\s+creature|another\s+creature|each\s+(?:other\s+)?creature|up\s+to\b|all\s+creatures)", o):
        return True
    if re.search(r"distribute\b[^.\n]*\+1/\+1\s+counters?", o):
        return True
    if re.search(r"\bremove\b[^.\n]*\+1/\+1\s+counters?", o):
        return True
    if re.search(r"\+1/\+1\s+counters?\s+(?:is|are)\s+put", o):
        return True
    if re.search(r"\benters\s+(?:the\s+battlefield\s+)?with\b[^.\n]*\+1/\+1\s+counters?", o):
        return True
    return False


def compile_card_vector(card: dict[str, Any]) -> CardVector:
    """Scan card oracle text and metadata to construct state transition input/output vectors and payoff tags."""
    name = str(card.get("name") or "")
    type_line = str(card.get("type_line") or "").lower()
    cmc = float(card.get("cmc") or 0.0)
    oracle = str(card.get("oracle_text") or "").lower()
    keywords = {str(k).lower() for k in (card.get("keywords") or [])}

    is_permanent = any(t in type_line for t in ["creature", "artifact", "enchantment", "planeswalker", "battle", "land"])

    # Determine if repeatable (permanents without once-per-turn limits)
    has_once_limit = "only once each turn" in oracle or "only once per turn" in oracle or "activate only as a sorcery and only once" in oracle
    is_repeatable = is_permanent and not has_once_limit and ("whenever" in oracle or "{" in oracle or "at the beginning" in oracle)

    inputs: dict[str, float] = {}
    outputs: dict[str, float] = {}
    tags: set[str] = set()
    innate_outputs: set[str] = set()

    is_spell_redirect = (
        "whenever you cast" in oracle
        and "same name" in oracle
        and ("search your graveyard" in oracle or "search your library" in oracle)
    )
    is_opponent_ward_trigger = bool(
        re.search(r"becomes?\s+the\s+target\s+of\s+a\s+spell(?:\s+or\s+ability)?\s+an\s+opponent\s+controls", oracle)
    )

    for domain, patterns in INPUT_PATTERNS.items():
        if domain == "creature_etb" and re.search(r"whenever\s+a\s+creature\s+(?:you\s+control\s+)?with\s+defender\s+enters", oracle, re.IGNORECASE):
            # Prevent Arcades-style defender triggers from looping with generic ETB titans
            continue
        if domain == "graveyard_fill" and is_spell_redirect:
            # Mishra searches graveyard/hand/library for a same-name cast spell; not a mill/reanimator commander
            continue
        weight = 0.0
        for pattern in patterns:
            if re.search(pattern, oracle, re.IGNORECASE):
                weight += 1.0
        if weight > 0.0:
            inputs[domain] = min(2.5, weight)

    for domain, patterns in OUTPUT_PATTERNS.items():
        weight = 0.0
        for pattern in patterns:
            if domain == "graveyard_fill" and is_opponent_ward_trigger and "counter" in pattern:
                # Opponent-only ward/hexproof triggers (Frost Titan, Amulet of Safekeeping) do not fill graveyards
                continue
            if re.search(pattern, oracle, re.IGNORECASE):
                weight += 1.0
        if weight > 0.0:
            outputs[domain] = min(2.5, weight)

    # Compile directional mechanical payoff tags
    is_singleton_same_name_counter = (
        "same name as the spell" in oracle
        or "same name as that spell" in oracle
        or ("pays {x}" in oracle and "graveyards" in oracle)
    )
    is_free_cast_hoser = (
        "no mana was spent to cast it" in oracle
        and "counter that spell" in oracle
        and "opponent" not in oracle
    )

    for tag, patterns in MECHANICAL_TAG_PATTERNS.items():
        if tag in {"counters_own_spell", "exiles_own_spell", "payoff_on_death", "payoff_on_gy_permanent"} and not is_permanent:
            # One-shot instants/sorceries are not passive permanent engines
            continue
        if tag == "counters_own_spell" and (is_singleton_same_name_counter or is_free_cast_hoser):
            # Exclude Cephalid Shrine (X=0 in singleton) and Vexing Bauble (nonbos with Possibility Storm)
            continue
        for pattern in patterns:
            if re.search(pattern, oracle, re.IGNORECASE):
                tags.add(tag)
                break

    # Efficient single-target graveyard reanimation (e.g., Reanimate, Animate Dead) counts for mass_reanimation
    if cmc <= 2.0 and re.search(r"return\s+target\s+creature\s+card\s+from\s+(?:a|any|your)\s+graveyard\s+to\s+the\s+battlefield", oracle, re.IGNORECASE):
        tags.add("mass_reanimation")

    # Defender creature tag (for Arcades-style toughness/defender decks)
    if "creature" in type_line and ("defender" in keywords or re.search(r"\bdefender\b", oracle)):
        tags.add("is_defender_creature")

    # Cheap evasive enabler tag (for Yuriko / ninjutsu / combat-damage-trigger decks)
    if "creature" in type_line and cmc <= 2.0:
        is_unblockable = "can't be blocked" in oracle
        is_zero_cost_attacker = cmc == 0.0 and "defender" not in keywords and not re.search(r"\bdefender\b", oracle)
        is_cheap_flier = "flying" in keywords and cmc <= 1.0
        if is_unblockable or is_zero_cost_attacker or is_cheap_flier:
            tags.add("evasive_enabler")

    # Targeted cheap instant/sorcery spells (Feather / heroic spellslinger)
    if ("instant" in type_line or "sorcery" in type_line) and cmc <= 2.0 and "target creature" in oracle:
        if any(k in oracle for k in ("draw a card", "protection from", "indestructible", "double strike", "haste")):
            tags.add("payoff_on_targeted_spell")
    elif is_permanent and re.search(r"whenever\s+you\s+cast\s+an\s+instant\s+or\s+sorcery", oracle):
        tags.add("payoff_on_targeted_spell")

    # Graveyard recursion utility permanents (for Muldrotha-style permanent-recursion decks)
    if is_permanent and "from your graveyard" in oracle and "return" in oracle:
        tags.add("payoff_on_gy_permanent")

    # Inherent type line outputs (tracked separately so they cannot form fake 3.0x closed loops)
    if "instant" in type_line or "sorcery" in type_line:
        if "spells_cast" not in outputs:
            outputs["spells_cast"] = 1.0
            innate_outputs.add("spells_cast")
    if "creature" in type_line:
        if "creature_etb" not in outputs:
            outputs["creature_etb"] = 1.0
            innate_outputs.add("creature_etb")
    if "artifact" in type_line:
        if "artifact_etb" not in outputs:
            outputs["artifact_etb"] = 1.0
            innate_outputs.add("artifact_etb")
    if "land" in type_line:
        if "land_etb" not in outputs:
            outputs["land_etb"] = 1.0
            innate_outputs.add("land_etb")

    return CardVector(
        name=name,
        type_line=type_line,
        cmc=cmc,
        oracle_text=oracle,
        inputs=inputs,
        outputs=outputs,
        tags=tags,
        innate_outputs=innate_outputs,
        is_permanent=is_permanent,
        is_repeatable=is_repeatable
    )


def score_commander_payoff_alignment(
    candidate_card: dict[str, Any],
    commander_card: dict[str, Any] | None,
    cand_vec: CardVector | None = None,
    cmd_vec: CardVector | None = None
) -> tuple[float, list[str]]:
    """Score directional trigger->payoff alignment between a candidate card and the commander."""
    if not commander_card and cmd_vec is None:
        return (0.0, [])
    if not candidate_card and cand_vec is None:
        return (0.0, [])
    if cand_vec is None:
        cand_vec = compile_card_vector(candidate_card)
    if cmd_vec is None:
        cmd_vec = compile_card_vector(commander_card)
    if cand_vec.name.strip().lower() == cmd_vec.name.strip().lower():
        return (0.0, [])

    bonus = 0.0
    notes: list[str] = []
    cmd_o = cmd_vec.oracle_text

    # 1. Spell-redirect / cast-and-search commander (e.g., Mishra, Artificer Prodigy)
    if is_spell_redirect_search_commander(cmd_vec):
        if "exiles_own_spell" in cand_vec.tags:
            bonus += 130.0
            notes.append(f"Exiles and tucks your cast spell back into library for {cmd_vec.name} to search onto the battlefield")
        if "counters_own_spell" in cand_vec.tags:
            bonus += 120.0
            notes.append(f"Passively counters your own spell into the graveyard for {cmd_vec.name} to fetch into play")

    # 2. Death / sacrifice trigger payoff (Blood Artist / Zulaport vs Fleshbag Marauder)
    cmd_cares_death = (
        "creature_dies" in cmd_vec.inputs
        or "creature_dies" in cmd_vec.outputs
        or bool(re.search(r"\b(?:dies|dying)\b", cmd_o))
        or bool(re.search(r"\bsacrifices?\s+(?:a|another|one\s+or\s+more|an)\s+(?:nontoken\s+)?(?:creature|permanent|spirit|zombie|goblin|vampire|elf|token)\b", cmd_o))
    )
    if cmd_cares_death and "payoff_on_death" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Repeatable death/sacrifice payoff triggered by {cmd_vec.name}")

    # 3. Discard payoff (Waste Not, Liliana's Caress, Megrim, Containment Construct)
    # Exclude Kozilek-style counterspell cost and pure self-discard/looting/connive
    cmd_cares_discard = "discard a card with mana value" not in cmd_o and (
        "more cards in hand than each opponent" in cmd_o
        or "one or fewer cards in hand" in cmd_o
        or "madness" in cmd_o
        or bool(re.search(r"\b(?:opponent|each\s+player|that\s+player|target\s+player)\s+discards?\b", cmd_o))
    )
    if cmd_cares_discard and "payoff_on_discard" in cand_vec.tags:
        bonus += 80.0
        notes.append(f"Discard payoff converted directly by {cmd_vec.name}'s hand/discard loop")

    # 4. Hellbent / empty-hand payoff (Hazoret, Neheb)
    cmd_cares_hellbent = (
        "one or fewer cards in hand" in cmd_o
        or "no cards in hand" in cmd_o
        or "discard a card:" in cmd_o
    )
    if cmd_cares_hellbent and "payoff_on_hellbent" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Hellbent/discard-outlet payoff aligned with {cmd_vec.name}")

    # 5. +1/+1 counters / proliferate payoff (only when counters are the commander's actual plan)
    if has_counter_plan(cmd_o) and "payoff_on_counter" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Amplifies or scales counters generated by {cmd_vec.name}")

    # 6. Mass reanimation payoff (Iname as One, graveyard commanders — never spell-redirect-search commanders like Mishra)
    cmd_cares_gy = not is_spell_redirect_search_commander(cmd_vec) and (
        "graveyard_fill" in cmd_vec.inputs
        or "graveyard_fill" in cmd_vec.outputs
        or ("graveyard" in cmd_o and ("spirit" in cmd_o or "creature card" in cmd_o))
    )
    if cmd_cares_gy and "mass_reanimation" in cand_vec.tags:
        bonus += 90.0
        notes.append(f"Mass/efficient reanimation payoff exploiting {cmd_vec.name}'s graveyard engine")

    # 7. Hand-size & draw payoff (Kiyomaro, Soramaro, The Archimandrite)
    cmd_cares_hand = (
        "cards in your hand" in cmd_o
        or "more cards in hand" in cmd_o
        or "hand size" in cmd_o
    )
    if cmd_cares_hand and "payoff_on_hand_size" in cand_vec.tags:
        bonus += 75.0
        notes.append(f"Hand-size / card-draw payoff aligned with {cmd_vec.name}")

    # 8. Lifegain payoff (tightened to real lifegain-payoff commanders)
    cmd_cares_life = (
        "whenever you gain life" in cmd_o
        or "for each 1 life you gained" in cmd_o
        or "life you gained" in cmd_o
        or "you gain x life" in cmd_o
    )
    if cmd_cares_life and "payoff_on_lifegain" in cand_vec.tags:
        bonus += 70.0
        notes.append(f"Repeatable lifegain payoff triggered by {cmd_vec.name}")

    # 9. Token payoff (Sekki, Sek'Kuar, Krenko, Wilhelt, Xyris)
    cmd_cares_tokens = "token_created" in cmd_vec.outputs or ("token" in cmd_o and "create" in cmd_o)
    if cmd_cares_tokens and "payoff_on_tokens" in cand_vec.tags:
        bonus += 75.0
        notes.append(f"Token multiplier/anthem payoff scaling {cmd_vec.name}")

    # 10. Draw-punish / wheels payoff (Nekusar, Queza, Xyris)
    cmd_cares_draw_punish = (
        bool(re.search(r"whenever\s+(?:an\s+opponent|a\s+player)\s+draws\s+a\s+card", cmd_o))
        or "each player draws an additional card" in cmd_o
        or bool(re.search(r"whenever\s+you\s+draw\s+a\s+card[^\n]*(?:loses?\s+\d+\s+life|deals?\s+\d+\s+damage)", cmd_o))
    )
    if cmd_cares_draw_punish and "payoff_on_opponent_draw" in cand_vec.tags:
        bonus += 90.0
        notes.append(f"Draw-punish / wheel engine amplified by {cmd_vec.name}")
    if ("each player draws an additional card" in cmd_o or bool(re.search(r"whenever\s+an\s+opponent\s+draws\s+a\s+card", cmd_o))) and "payoff_on_discard" in cand_vec.tags:
        bonus += 75.0
        notes.append(f"Wheel/discard payoff weaponizing forced draws for {cmd_vec.name}")

    # 11. Defender / toughness-matters payoff (Arcades)
    cmd_cares_defender = (
        bool(re.search(r"\bwith\s+defender\b", cmd_o))
        or bool(re.search(r"toughness\s+rather\s+than\s+(?:its|their)\s+power", cmd_o))
    )
    if cmd_cares_defender:
        if "payoff_on_defender" in cand_vec.tags:
            bonus += 95.0
            notes.append(f"Toughness-as-power / defender engine mirroring {cmd_vec.name}")
        if "is_defender_creature" in cand_vec.tags:
            bonus += 75.0
            notes.append(f"Defender body triggering {cmd_vec.name}")

    # 12. Landfall payoff (Omnath, etc.)
    cmd_cares_landfall = (
        "landfall" in cmd_o
        or bool(re.search(r"whenever\s+a\s+land(?:\s+you\s+control)?\s+enters", cmd_o))
        or "play an additional land" in cmd_o
    )
    if cmd_cares_landfall and "payoff_on_landfall" in cand_vec.tags:
        bonus += 90.0
        notes.append(f"Landfall enabler/payoff scaling {cmd_vec.name}")

    # 13. Bounce / recast & creature-cast draw payoff (Chulane)
    cmd_cares_bounce_recast = (
        "whenever you cast a creature spell" in cmd_o
        or bool(re.search(r"return\s+(?:target|a|another)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand", cmd_o))
    )
    if cmd_cares_bounce_recast and "payoff_on_bounce_recast" in cand_vec.tags:
        bonus += 90.0
        notes.append(f"Self-bounce / creature-cast draw engine looping with {cmd_vec.name}")

    # 14. Evasive / ninjutsu payoff (Yuriko)
    cmd_cares_evasive = "ninjutsu" in cmd_o or "unblocked attacker" in cmd_o
    if cmd_cares_evasive:
        if "payoff_on_evasive_combat" in cand_vec.tags:
            bonus += 90.0
            notes.append(f"Ninjutsu / combat-damage payoff scaled by {cmd_vec.name}")
        if "evasive_enabler" in cand_vec.tags:
            bonus += 85.0
            notes.append(f"Cheap evasive attacker enabling {cmd_vec.name}'s ninjutsu triggers")

    # 15. Attack triggers (Winota)
    cmd_cares_attack = (
        bool(re.search(r"whenever\s+(?:a\s+non-human\s+creature|one\s+or\s+more\s+creatures|a\s+creature|another\s+creature)\s+you\s+control\s+attacks?", cmd_o))
        or "if a creature attacking causes a triggered ability" in cmd_o
    )
    if cmd_cares_attack and "payoff_on_attack_trigger" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Combat/attack multiplier rewarding {cmd_vec.name}'s attack triggers")

    # 16. Enchantress / constellation (Sythis)
    cmd_cares_enchantress = (
        "whenever you cast an enchantment" in cmd_o
        or "constellation" in cmd_o
        or "whenever an enchantment enters" in cmd_o
    )
    if cmd_cares_enchantress and "payoff_on_enchantress" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Enchantress cast/ETB payoff compounding {cmd_vec.name}")

    # 17. Blink / ETB doubling (Brago, Yarok)
    cmd_cares_blink = (
        "if a permanent entering causes a triggered ability" in cmd_o
        or bool(re.search(r"exile\s+(?:any\s+number\s+of\s+|up\s+to\s+\w+\s+|another\s+)?target\s+(?:nonland\s+)?(?:permanents?|creatures?)[^\n]*return[^\n]*battlefield", cmd_o))
    )
    if cmd_cares_blink and "payoff_on_blink_etb" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Flicker/ETB-doubling synergy amplified by {cmd_vec.name}")

    # 18. Targeted heroic spellslinger (Feather)
    cmd_cares_heroic = "whenever you cast an instant or sorcery spell that targets a creature you control" in cmd_o
    if cmd_cares_heroic and "payoff_on_targeted_spell" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Repeatable targeting cantrip/protection loop with {cmd_vec.name}")

    # 19. Exile-cast / treasure artifact sacrifice (Prosper)
    cmd_cares_exile = bool(re.search(r"whenever\s+you\s+(?:play\s+a\s+card|cast\s+a\s+spell)\s+from\s+exile", cmd_o))
    if cmd_cares_exile and "payoff_on_exile_cast" in cand_vec.tags:
        bonus += 85.0
        notes.append(f"Exile-cast / Treasure-exit payoff fueled by {cmd_vec.name}")

    # 20. Permanent graveyard recursion (Muldrotha)
    cmd_cares_gy_perm = bool(re.search(r"cast\s+(?:a\s+permanent\s+spell|creature\s+spells)[^\n]*from\s+your\s+graveyard", cmd_o))
    if cmd_cares_gy_perm and "payoff_on_gy_permanent" in cand_vec.tags:
        bonus += 80.0
        notes.append(f"Self-sacrificing/recurring permanent reusable via {cmd_vec.name}")

    return (bonus, notes)


def evaluate_pairwise_synergy(
    card_a: CardVector,
    card_b: CardVector,
    is_commander: bool = False
) -> tuple[float, list[str], bool]:
    """Calculate mechanical link strength and detect closed feedback loops between two cards.

    Returns:
        (score, interaction_notes, is_closed_loop)
    """
    fwd_matches: list[str] = []
    bwd_matches: list[str] = []

    fwd_link = 0.0
    for domain in ALL_DOMAINS:
        if domain in card_a.innate_outputs:
            continue
        out_a = card_a.outputs.get(domain, 0.0)
        in_b = card_b.inputs.get(domain, 0.0)
        if out_a > 0.0 and in_b > 0.0:
            fwd_link += out_a * in_b
            fwd_matches.append(domain)

    bwd_link = 0.0
    for domain in ALL_DOMAINS:
        if domain in card_b.innate_outputs:
            continue
        out_b = card_b.outputs.get(domain, 0.0)
        in_a = card_a.inputs.get(domain, 0.0)
        if out_b > 0.0 and in_a > 0.0:
            bwd_link += out_b * in_a
            bwd_matches.append(domain)

    total_base = fwd_link + bwd_link

    # Directional trigger->payoff bonus (never flips is_closed_loop to True)
    payoff_bonus = 0.0
    payoff_notes: list[str] = []
    if is_commander:
        payoff_bonus, payoff_notes = score_commander_payoff_alignment(
            candidate_card={}, commander_card={}, cand_vec=card_a, cmd_vec=card_b
        )

    if total_base <= 0.0 and payoff_bonus <= 0.0:
        return (0.0, [], False)

    # Closed loop requires cross-domain state transitions (fwd_domain != bwd_domain)
    # to prevent false cycles between two mutual consumers (e.g. creature_dies <-> creature_dies)
    is_closed_loop = (fwd_link > 0.0 and bwd_link > 0.0 and any(f_d != b_d for f_d in fwd_matches for b_d in bwd_matches))

    # Multiplier: 3.0x for repeatable permanent engine loops, 1.75x for general loops, 1.0x baseline
    if is_closed_loop:
        if card_a.is_repeatable and card_b.is_repeatable:
            loop_multiplier = 3.0
        else:
            loop_multiplier = 1.75
    else:
        loop_multiplier = 1.0

    # Commander Weight: Direct interactions with Commander weighted at 2.5x
    target_multiplier = 2.5 if is_commander else 1.0

    score = (total_base * loop_multiplier * target_multiplier * 20.0) + payoff_bonus

    notes: list[str] = []
    if is_closed_loop:
        fwd_str = fwd_matches[0] if fwd_matches else "fuel"
        bwd_str = bwd_matches[0] if bwd_matches else "trigger"
        notes.append(f"Forms closed feedback loop with {card_b.name}: ({fwd_str} ⇄ {bwd_str})")
    elif payoff_notes:
        notes.extend(payoff_notes[:2])
    elif fwd_matches:
        d_label = DOMAIN_LABELS.get(fwd_matches[0], fwd_matches[0])
        notes.append(f"Generates {d_label} which triggers {card_b.name}")
    elif bwd_matches:
        d_label = DOMAIN_LABELS.get(bwd_matches[0], bwd_matches[0])
        notes.append(f"Fueled by {d_label} produced by {card_b.name}")

    return (score, notes, is_closed_loop)


def evaluate_candidate_in_deck(
    candidate_card: dict[str, Any],
    commander_card: dict[str, Any] | None,
    deck_cards: list[dict[str, Any]] | None = None,
    price: float | None = None,
    beta: float = DEFAULT_BETA
) -> dict[str, Any]:
    """Evaluate candidate card against Commander and 99 using rules-text vectors and logarithmic price drag."""
    cand_vec = compile_card_vector(candidate_card)
    raw_synergy = 0.0
    all_notes: list[str] = []
    has_closed_loop = False

    # 1. Commander Interaction (2.5x weight) - exclude self-evaluation
    cand_name_norm = candidate_card.get("name", "").strip().lower()
    if commander_card and commander_card.get("name", "").strip().lower() != cand_name_norm:
        cmd_vec = compile_card_vector(commander_card)
        cmd_score, cmd_notes, cmd_loop = evaluate_pairwise_synergy(cand_vec, cmd_vec, is_commander=True)
        raw_synergy += cmd_score
        all_notes.extend(cmd_notes)
        if cmd_loop:
            has_closed_loop = True

    # 2. Interactions with the 99 (1.0x weight)
    if deck_cards:
        for d_card in deck_cards:
            if not d_card or d_card.get("name", "").strip().lower() == cand_name_norm:
                continue
            d_vec = compile_card_vector(d_card)
            d_score, d_notes, d_loop = evaluate_pairwise_synergy(cand_vec, d_vec, is_commander=False)
            raw_synergy += d_score
            if d_notes and len(all_notes) < 4:
                all_notes.extend(d_notes)
            if d_loop:
                has_closed_loop = True

    # 3. Calculate Obscurity / Spice Bonus & Price Drag
    # If a card has zero actual mechanical synergy, it receives 0.0 to prevent zero-synergy obscurity inversion
    edhrec_rank = candidate_card.get("edhrec_rank")
    if raw_synergy > 0.0:
        raw_synergy = max(5.0, raw_synergy)
        spice_bonus = calculate_spice_bonus(edhrec_rank)
        price_penalty = calculate_price_penalty(price, beta=beta)
        composite_score = calculate_composite_score(raw_synergy, price, edhrec_rank, beta=beta)
    else:
        raw_synergy = 0.0
        spice_bonus = 1.0
        price_penalty = calculate_price_penalty(price, beta=beta)
        composite_score = 0.0

    # Clean & deduplicate interaction notes
    unique_notes = list(dict.fromkeys(all_notes))[:3]
    if not unique_notes:
        cmc = candidate_card.get("cmc", 0)
        unique_notes.append(f"Curve-efficient {cmc} CMC tactical role player")

    mana_pool_url = get_manapool_affiliate_url(candidate_card.get("name", ""))

    return {
        "name": candidate_card.get("name", ""),
        "price": price if price is not None else DEFAULT_SENTINEL_PRICE,
        "raw_synergy": round(raw_synergy, 2),
        "spice_bonus": round(spice_bonus, 2),
        "price_penalty": round(price_penalty, 2),
        "composite_score": round(composite_score, 2),
        "has_closed_loop": has_closed_loop,
        "interaction_notes": unique_notes,
        "mana_pool_url": mana_pool_url,
    }
