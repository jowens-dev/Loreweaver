"""Intrinsic Synergy Graph & Verb-Matching Engine for Loreweaver.

Evaluates cards through mechanical rules-text state transitions (Inputs / Triggers and Outputs / State Changes).
Identifies closed feedback loops (engines), weights direct Commander synergies at 2.5x,
and calculates composite scores using logarithmic budget drag and obscurity (spice) bonuses.
"""

from __future__ import annotations

import math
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
        r"if\s+you\s+gained\s+life\s+this\s+turn",
    ],
    "copy_clone_producer": [
        r"tokens?\s+that(?:'s\s+a|\s+are)\s+cop(?:y|ies)\s+of\b",
        r"\benter[s]?\s+(?:the\s+battlefield\s+)?as\s+a\s+copy\s+of\b",
        r"\bbecome[s]?\s+a\s+copy\s+of\b",
        r"\bcopy\s+target\s+(?:instant|sorcery|spell|permanent|creature|artifact|enchantment)\b",
        r"\bcopy\s+that\s+(?:instant|sorcery|spell|permanent|creature|artifact|enchantment)\b",
        r"\bconspire\b",
        r"\bpopulate\b",
    ],
    "experience_enabler": [
        r"\bget\s+an?\s+experience\s+counter\b",
        r"\bproliferate\b",
        r"would\s+put\s+(?:one\s+or\s+more|[a-z]+)\s+counters?\s+on\s+(?:a\s+(?:permanent\s+or\s+)?player|[^\n.]{0,40}\bor\s+on\s+yourself)\b",
    ],
    "payoff_on_experience": [
        r"for\s+each\s+experience\s+counter\s+you\s+have",
        r"number\s+of\s+experience\s+counters\s+you\s+have",
        r"experience\s+counters?\s+you\s+have",
    ],
    "legendary_historic_enabler": [
        r"search\s+your\s+library\s+for\s+(?:a|an)\s+(?<!non)(?<!non-)(?:legendary|historic)\s+(?:(?:creature|permanent|artifact|enchantment|planeswalker|land|sorcery|instant)\s+)?card",
        r"create\s+(?:a|an|two|\d+)\s+(?!nonlegendary\b)[^\n.]{0,30}(?<!non)(?<!non-)legendary\s+[^\n.]{0,25}token",
        r"return\s+(?!target\s+nonlegendary\b)[^\n.]{0,30}(?<!non)(?<!non-)legendary\s+(?:(?:creature|permanent)\s+)?cards?\s+from\s+your\s+graveyard",
        r"(?:reveal|look\s+at)\s+the\s+top\s+[^\n.]{0,20}cards?[^\n.]{0,40}\.\s*(?:you\s+may\s+)?put\s+[^\n.]{0,35}(?<!non)(?<!non-)(?:legendary|historic)\s+cards?",
        r"add\s+[^\n.]{0,30}spend\s+this\s+mana\s+only\s+to\s+cast\s+(?:a\s+)?(?<!non)(?<!non-)(?:legendary|historic)",
    ],
    "payoff_on_legendary_historic": [
        r"whenever\s+you\s+(?:cast|play)\s+(?:a|an|another)\s+(?<!non)(?<!non-)(?:legendary|historic)\s+(?:spell|card|permanent|creature|land)",
        r"whenever\s+you\s+play\s+a\s+legendary\s+land\s+or\s+cast\s+a\s+legendary\s+spell",
        r"(?:other\s+)?(?<!non)(?<!non-)legendary\s+(?:creatures?|permanents?|spells?)\s+you\s+(?:control|cast)\s+(?:get|have|cost)",
        r"(?<!non)(?<!non-)historic\s+(?:permanents?|spells?|creatures?)\s+you\s+(?:control|cast)\s+(?:get|have|cost)",
        r"search\s+your\s+library\s+for\s+(?:a|an)\s+(?<!non)(?<!non-)(?:legendary|historic)\s+(?:(?:creature|permanent|artifact|enchantment|planeswalker|land|sorcery|instant)\s+)?card",
        r"(?:reveal|look\s+at)\s+the\s+top\s+[^\n.]{0,20}cards?[^\n.]{0,40}\.\s*(?:you\s+may\s+)?put\s+[^\n.]{0,35}(?<!non)(?<!non-)(?:legendary|historic)\s+cards?",
        r"(?:exile|return)\s+(?!target\s+nonlegendary\b)[^\n.]{0,30}(?<!non)(?<!non-)legendary\s+(?:(?:creature|permanent)\s+)?cards?\s+from\s+your\s+graveyard",
        r"for\s+each\s+(?:other\s+)?(?<!non)(?<!non-)(?:legendary|historic)\s+(?:creature|permanent|spell)\s+you\s+control",
        r"whenever\s+(?:a|another)\s+(?<!non)(?<!non-)(?:legendary|historic)\s+(?:creature|permanent)\s+you\s+control\s+(?:enters|dies|attacks)",
        r"(?<!non)(?<!non-)legendary\s+permanent\s+you\s+control\s+enters",
        r"(?<!non)(?<!non-)legendary\s+cards?\s+in\s+your\s+graveyard",
    ],
    "kicker_producer": [
        r"\b(?:multi)?kicker\s*(?:—|\{)",
        r"creature\s+spells\s+you\s+cast\s+have\s+(?:[a-z]+\s+)?kicker\b",
    ],
    "payoff_on_kicker": [
        r"whenever\s+you\s+cast\s+a\s+spell,\s*if\s+that\s+spell\s+was\s+kicked\b",
        r"whenever\s+(?:you\s+cast\s+a|a)\s+kicked\s+spell\b",
        r"the\s+first\s+kicked\s+spell\s+you\s+cast\b",
        r"kicked\s+spells?\s+you\s+cast\s+cost\b",
        r"spend\s+this\s+mana\s+only\s+to\s+cast\s+[^\n.]{0,35}\bkicked\s+spells?\b",
        r"reveal\s+a\s+card\s+with\s+a\s+kicker\s+cost\b",
    ],
    "payoff_on_copy_clone": [
        r"the\s+\"legend\s+rule\"\s+doesn'?t\s+apply",
        r"except\s+it\s+isn'?t\s+legendary|except\s+it'?s\s+not\s+legendary|isn'?t\s+legendary\s+if",
        r"whenever\s+you\s+(?:cast\s+or\s+)?copy\s+(?:an?\s+|one\s+or\s+more\s+)?(?:instant|sorcery|spell)",
        r"\bmagecraft\b",
        r"if\s+you\s+(?:would\s+copy\s+a\s+spell|casting\s+or\s+copying\s+an\s+instant\s+or\s+sorcery)",
        r"each\s+token\s+you\s+control\s+becomes\s+a\s+copy",
    ],
    "payoff_on_aura": [
        r"whenever\s+an\s+aura\s+(?:you\s+control\s+)?(?:enters|is\s+put\s+into\s+your\s+graveyard)",
        r"whenever\s+you\s+cast\s+an?\s+(?:aura|enchantment)\s+spell",
        r"\bconstellation\b",
        r"for\s+each\s+(?:aura|enchantment)\s+(?:you\s+control|attached\s+to)",
        r"aura\s+spells?\s+you\s+cast\s+cost\s+\{\d+\}\s+less",
        r"aura\s+and\s+equipment\s+spells?\s+you\s+cast\s+cost\s+\{\d+\}\s+less",
        r"return\s+[^\n.]{0,35}\baura\s+cards?\s+from\s+your\s+graveyard",
        r"search\s+your\s+library\s+for\s+[^\n.]{0,30}\baura\s+card",
        r"enchanted\s+creature",
    ],
    "payoff_on_topdeck": [
        r"(?:play|cast)\s+[^\n.]{0,45}\bfrom\s+the\s+top\s+of\s+your\s+library",
        r"whenever\s+you\s+scry\b",
        r"whenever\s+you\s+surveil\b",
        r"whenever\s+you\s+reveal\s+(?:a|an|the\s+top|one\s+or\s+more)\s+[^\n.]{0,35}\bfrom\s+(?:the\s+top\s+of\s+)?your\s+library",
        r"\bmiracle\s*(?:\{|—)",
        r"when(?:ever)?\s+you\s+put\s+(?:a|one\s+or\s+more)\s+cards?\s+on\s+top\s+of\s+your\s+library",
    ],
    "topdeck_enabler": [
        r"\bscry\s*(?:\d+|x)\b",
        r"\bsurveil\s*(?:\d+|x)\b",
        r"put\s+(?:a|an|it|them|those|target|up\s+to\s+\w+|that|one|two|three|any\s+number\s+of|the\s+rest)[^\n.]{0,55}\bon\s+top\s+of\s+your\s+library",
        r"(?:look\s+at\s+the\s+top\s+(?:card|(?:\w+|\d+)\s+cards)|reorder\s+the\s+top\s+[^\n.]{0,20}cards?)\s+of\s+your\s+library[^\n.]{0,45}(?:any\s+order|put\s+(?:it|them)\s+back)",
        r"look\s+at\s+the\s+top\s+card\s+of\s+your\s+library\s+any\s+time",
        r"reveal\s+the\s+top\s+card\s+of\s+your\s+library",
    ],
    "payoff_on_saboteur": [
        r"(?:equipped|enchanted|target)\s+creature[^\n.]{0,55}can'?t\s+be\s+blocked\b",
        r"(?:equipped|enchanted|target)\s+creature[^\n.]{0,55}\b(?:has|gains?)\s+(?:[a-z]+\s+and\s+)?(?:flying|menace|shadow|fear|intimidate|horsemanship|skulk)\b",
        r"(?:equipped|enchanted|target)\s+creature\s+(?:has|gains?)\s+(?:[a-z]+\s+)*landwalk\b",
        r"(?:equipped|enchanted|target)\s+creature\s+(?:has|gains?)\s+protection\s+from\s+creatures\b",
        r"(?:other\s+|attacking\s+)?creatures\s+you\s+control\s+(?:can'?t\s+be\s+blocked|(?:have|gain)\s+(?:[a-z]+\s+and\s+)?(?:flying|menace|shadow|fear|intimidate|horsemanship|skulk)\b)",
        r"(?:equipped|enchanted|target|up\s+to\s+\w+\s+target)(?:\s+attacking|\s+blocking)?\s+creature[^\n.]{0,45}\b(?:has|have|gains?)\s+(?:[a-z]+\s+and\s+)?double\s+strike\b",
        r"target\s+attacking\s+creature\.\s*if\s+you\s+do,\s*it\s+gains\s+(?:[a-z]+\s+and\s+)?double\s+strike\b",
        r"commander\s+creatures?\s+you\s+own[^\n]{0,75}\bgains?\s+(?:[a-z]+\s+and\s+)?double\s+strike\b",
        r"paired\s+with\s+another\s+creature[^\n.]{0,35}\bdouble\s+strike\b",
        r"(?:other\s+|attacking\s+)?creatures\s+you\s+control[^\n.]{0,35}\b(?:have|gain)\s+(?:[a-z]+\s+and\s+)?double\s+strike\b",
        r"\b(?:additional|extra)\s+combat\s+phase\b",
        r"if\s+a\s+(?:source|red\s+source|creature)[^\n.]{0,60}would\s+deal\s+(?:combat\s+)?damage\s+to\s+(?:an?\s+opponent|a\s+player|a\s+permanent)[^\n.]{0,45}(?:double\s+that\s+damage|deals?\s+double\s+that\s+damage|deals?\s+twice\s+that\s+much\s+damage)",
        r"if\s+a\s+creature\s+you\s+control\s+would\s+deal\s+combat\s+damage[^\n.]{0,45}(?:double|twice\s+that\s+much)",
    ],
    "payoff_on_cmd_damage_death": [
        r"(?:equipped|enchanted)\s+(?:creature|permanent)[^\n.]*\b(?:have|has|gains?)\s+(?:[a-z]+\s+and\s+)?deathtouch\b",
        r"(?:commanders?|commander\s+creatures?|other\s+(?:tapped\s+|attacking\s+)?creatures|(?:tapped\s+|attacking\s+)?creatures)\s+you\s+(?:control|own)[^\n.]*\b(?:have|has|gains?)\s+(?:[a-z]+\s+and\s+)?deathtouch\b",
        r"commander\s+creatures?\s+you\s+own\s+have\s+\"[^\"]*\.?\s*it\s+gains\s+deathtouch\b",
        r"as\s+long\s+as\s+enchanted\s+permanent\s+is\s+a\s+creature,\s*it\s+has\s+deathtouch\b",
        r"target\s+creature\s+you\s+control\s+gains?\s+deathtouch",
        r"whenever\s+a\s+creature\s+is\s+dealt\s+damage,\s*destroy\s+it",
        r"all\s+creatures\s+able\s+to\s+block\s+(?:equipped|enchanted|target)\s+creature(?:\s+this\s+turn)?\s+do\s+so",
        r"(?:equipped|enchanted)\s+creature[^\n.]*must\s+be\s+blocked",
        r"all\s+creatures\s+block\s+each\s+combat\s+if\s+able",
        r"have\s+target\s+creature\s+block\s+it\s+this\s+turn\s+if\s+able",
        r"(?:equipped|enchanted)\s+creature\s+has\s+\"[^\"]*deals?\s+\d+\s+damage\s+to\s+(?:any\s+target|target\s+creature)",
        r"(?:target\s+creature\s+you\s+control|choose\s+target\s+creature\s+you\s+control\.\s*it)\s+deals?\s+damage\s+equal\s+to\s+its\s+power\s+to\s+each\s+other\s+creature",
        r"whenever\s+that\s+creature\s+is\s+dealt\s+damage\s+this\s+turn,\s*it\s+deals\s+that\s+much\s+damage\s+to\s+each\s+other\s+creature",
        r"\b(?:additional|extra)\s+combat\s+phase\b",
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
        r"(?<!legendary )(?<!historic )creatures\s+you\s+control\s+get\s+\+[1-9]/\+[1-9]",
        r"(?<!legendary )(?<!historic )creatures\s+you\s+control\s+get\s+\+x/\+x",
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
    # v2 Producer/Consumer Graph Ontology fields (52 structured event types)
    produces: dict[str, float] = field(default_factory=dict)
    consumes: dict[str, float] = field(default_factory=dict)
    innate_produces: set[str] = field(default_factory=set)
    tribes: set[str] = field(default_factory=set)
    is_commander_vec: bool = False


# =============================================================================
# Loreweaver Synergy Engine v2: 52-Event Producer / Consumer Tag Ontology
# =============================================================================

ONTOLOGY_EVENTS: list[str] = [
    "creature_etb",
    "artifact_etb",
    "enchantment_etb",
    "land_etb",
    "extra_land_drop",
    "land_sacrifice",
    "creature_dies",
    "death_trigger_double",
    "artifact_dies",
    "sacrifice_outlet",
    "sacrifice_fodder",
    "token_created",
    "treasure_token",
    "non_treasure_artifact_token",
    "card_draw_self",
    "card_draw_opponent",
    "card_discard_self",
    "card_discard_opponent",
    "madness_cast",
    "empty_hand_hellbent",
    "hand_size_high",
    "life_gain",
    "life_loss_opponent",
    "counter_placed",
    "counter_amplification",
    "proliferate",
    "graveyard_fill",
    "graveyard_reanimate",
    "graveyard_permanent_cast",
    "spell_cast_any",
    "instant_sorcery_cast",
    "creature_cast",
    "artifact_cast",
    "enchantment_cast",
    "own_spell_redirected",
    "spell_from_exile",
    "targeted_creature_spell",
    "blink_flicker",
    "self_bounce",
    "attack_trigger",
    "combat_damage_evasion",
    "defender_toughness",
    "mana_ramp",
    "planeswalker_loyalty",
    "equipment_attach",
    "commander_damage_death",
    "topdeck_library_manip",
    "combat_damage_to_player",
    "copy_clone_effects",
    "experience_counters",
    "legendary_historic_matters",
    "kicked_spell_cast",
]

EVENT_LABELS: dict[str, str] = {
    "creature_etb": "creature ETB",
    "artifact_etb": "artifact ETB",
    "enchantment_etb": "enchantment ETB",
    "land_etb": "landfall",
    "extra_land_drop": "extra land drop",
    "land_sacrifice": "land sacrifice",
    "creature_dies": "death",
    "death_trigger_double": "death-trigger doubling",
    "artifact_dies": "artifact sacrifice/death",
    "sacrifice_outlet": "sacrifice outlet",
    "sacrifice_fodder": "sacrifice fodder",
    "token_created": "token",
    "treasure_token": "Treasure token",
    "non_treasure_artifact_token": "artifact token",
    "card_draw_self": "card draw",
    "card_draw_opponent": "opponent draw",
    "card_discard_self": "self-discard",
    "card_discard_opponent": "opponent discard",
    "madness_cast": "madness",
    "empty_hand_hellbent": "empty hand/hellbent",
    "hand_size_high": "hand-size",
    "life_gain": "lifegain",
    "life_loss_opponent": "opponent life loss",
    "counter_placed": "+1/+1 counter",
    "counter_amplification": "counter amplification",
    "proliferate": "proliferate",
    "graveyard_fill": "graveyard fill",
    "graveyard_reanimate": "reanimation",
    "graveyard_permanent_cast": "graveyard cast",
    "spell_cast_any": "spell cast",
    "instant_sorcery_cast": "instant/sorcery cast",
    "creature_cast": "creature cast",
    "artifact_cast": "artifact cast",
    "enchantment_cast": "enchantment cast",
    "own_spell_redirected": "own-spell redirect",
    "spell_from_exile": "cast from exile",
    "targeted_creature_spell": "targeted creature spell",
    "blink_flicker": "blink/flicker",
    "self_bounce": "self-bounce/recast",
    "attack_trigger": "attack trigger",
    "combat_damage_evasion": "evasive combat damage",
    "defender_toughness": "defender/toughness",
    "mana_ramp": "mana ramp",
    "planeswalker_loyalty": "planeswalker loyalty",
    "equipment_attach": "equipment/aura attach",
    "commander_damage_death": "commander-damage death",
    "topdeck_library_manip": "topdeck/library manipulation",
    "combat_damage_to_player": "combat-damage-to-player (saboteur)",
    "copy_clone_effects": "copy/clone effects",
    "experience_counters": "experience counters",
    "legendary_historic_matters": "legendary/historic matters",
    "kicked_spell_cast": "kicked spell cast",
}

# Generic subtypes that should NOT auto-form tribal edges unless commander explicitly cares
GENERIC_TRIBAL_EXCLUDES: set[str] = {
    "human", "warrior", "soldier", "wizard", "rogue", "knight", "cleric",
    "shaman", "druid", "scout", "advisor", "artificer", "monk", "noble",
    "mercenary", "peasant", "citizen", "pilot", "legendary", "creature",
    "artifact", "enchantment", "snow", "token",
}

# Structured PRODUCES patterns: card creates/causes this event
PRODUCES_PATTERNS: dict[str, list[str]] = {
    "creature_etb": [
        r"create\s+(?:a|two|three|four|five|\d+|x)\s+(?:tapped\s+)?[^\n.]{0,40}creature\s+token",
        r"return\s+[^\n.]{0,40}creature\s+card\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
        r"put\s+(?:a|an)\s+creature\s+card\s+from\s+your\s+hand\s+onto\s+the\s+battlefield",
    ],
    "artifact_etb": [
        r"create\s+[^\n.]{0,30}(?:treasure|clue|food|blood|thopter|servo|myr|artifact)\s+token",
        r"put\s+(?:an?\s+)?artifact[^\n.]{0,35}onto\s+the\s+battlefield",
    ],
    "enchantment_etb": [
        r"create\s+[^\n.]{0,30}enchantment\s+token",
        r"return\s+[^\n.]{0,30}enchantment\s+card\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
    ],
    "land_etb": [
        r"search\s+your\s+library\s+for\s+(?:up\s+to\s+\w+\s+|a\s+|an\s+)?(?:basic\s+)?(?:land|plains|island|swamp|mountain|forest)[^\n.]{0,45}onto\s+the\s+battlefield",
        r"put\s+(?:a|any\s+number\s+of)\s+land\s+cards?\s+from\s+your\s+hand\s+onto\s+the\s+battlefield",
    ],
    "extra_land_drop": [
        r"you\s+may\s+play\s+(?:an\s+additional|additional|two\s+additional)\s+lands?",
        r"you\s+may\s+play\s+lands\s+from\s+your\s+graveyard",
    ],
    "land_sacrifice": [
        r"sacrifice\s+(?:a|an|two|\d+)\s+(?:land|plains|island|swamp|mountain|forest)",
    ],
    "creature_dies": [
        r"sacrifice\s+(?:a|an|another|one\s+or\s+more|two|\d+|x|a\s+nontoken)\s+(?:creature|permanent)",
        r"each\s+(?:player|opponent)\s+sacrifices?\s+(?:a|an)\s+(?:creature|permanent)",
    ],
    "death_trigger_double": [
        r"if\s+a\s+creature\s+dying\s+causes\s+a\s+triggered\s+ability[^\n.]*triggers?\s+an\s+additional\s+time",
        r"if\s+a\s+permanent\s+dying\s+causes\s+a\s+triggered\s+ability[^\n.]*triggers?\s+an\s+additional\s+time",
    ],
    "artifact_dies": [
        r"sacrifice\s+(?:a|an|another)\s+(?:artifact|treasure|clue|food|blood)",
        r"sacrifice\s+(?:~|this\s+artifact)\s*:",
    ],
    "sacrifice_outlet": [
        r"sacrifice\s+(?:a|an|another|any\s+number\s+of)\s+(?:nontoken\s+)?(?:creature|permanent|artifact|token)[^\n:]*:",
        r"whenever\s+you\s+attack[^\n.]*sacrifice\s+(?:a|another)\s+creature",
        r"at\s+the\s+beginning\s+of\s+[^\n.]*sacrifice\s+(?:a|another)\s+(?:creature|permanent)",
    ],
    "sacrifice_fodder": [
        r"create\s+(?:a|two|three|\d+|x)\s+[^\n.]{0,35}(?:creature|treasure|clue|food|blood|pest|saproling|goblin|zombie|vampire|spirit|elf|soldier|thopter|servo|myr|squirrel)\s+token",
        r"return\s+(?:~|this\s+card|this\s+creature)\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
        r"you\s+may\s+cast\s+(?:~|this\s+card)\s+from\s+your\s+graveyard",
        r"\b(?:undying|persist|afterlife|decayed|rebound)\b",
    ],
    "token_created": [
        r"create\s+(?:a|an|two|three|four|x|\d+)\s+[^\n.]{0,45}token",
        r"populate",
    ],
    "treasure_token": [
        r"create\s+[^\n.]{0,30}treasure\s+token",
    ],
    "non_treasure_artifact_token": [
        r"create\s+[^\n.]{0,30}(?:clue|food|blood|thopter|servo|myr|construct|gnome|powerstone)\s+token",
        r"\binvestigate\b",
    ],
    "card_draw_self": [
        r"draw\s+(?:a|two|three|four|seven|\d+|x)?\s*cards?",
        r"\binvestigate\b",
    ],
    "card_draw_opponent": [
        r"each\s+player\s+draws?\s+(?:a|an|two|three|four|seven|\d+|x)?\s*(?:additional\s+)?cards?",
        r"that\s+player\s+draws?\s+(?:a|an|two|three|four|seven|\d+|x)?\s*(?:additional\s+)?cards?",
        r"each\s+opponent\s+draws?\s+(?:a|an|two|three|four|seven|\d+|x)?\s*(?:additional\s+)?cards?",
        r"target\s+player\s+draws?\s+(?:a|an|two|three|four|seven|\d+|x)?\s*(?:additional\s+)?cards?",
        r"each\s+player\s+discards?\s+their\s+hand[^\n.]*draws?",
        r"each\s+player\s+shuffles?\s+[^\n.]*then\s+draws?",
        r"each\s+player\s+[^\n.]*then\s+draws?\s+cards?\s+equal\s+to",
    ],
    "card_discard_self": [
        r"(?<!unless\s)(?<!opponent\s)(?<!player\s)\bdiscard\s+(?:a|an|two|three|\d+|x|your\s+hand)\s*(?:cards?)?",
        r"\bcycling\b",
    ],
    "card_discard_opponent": [
        r"each\s+(?:player|opponent)\s+discards?\s+(?:a|an|two|three|\d+|x|all\s+the\s+cards|their\s+hand)",
        r"target\s+(?:player|opponent)\s+discards?\s+",
    ],
    "madness_cast": [
        r"\bmadness\b",
    ],
    "empty_hand_hellbent": [
        r"at\s+the\s+beginning\s+of\s+your\s+end\s+step,\s*discard\s+your\s+hand",
        r"discard\s+(?:a|your\s+hand)\s*:",
    ],
    "hand_size_high": [
        r"no\s+maximum\s+hand\s+size",
        r"draw\s+(?:two|three|four|seven|\d+|x)\s+cards?",
        r"draw\s+cards\s+equal\s+to",
    ],
    "life_gain": [
        r"you\s+gain\s+(?:\d+|x)\s+life",
        r"\blifelink\b",
    ],
    "life_loss_opponent": [
        r"each\s+opponent\s+loses\s+(?:\d+|x)\s+life",
        r"deals?\s+(?:\d+|x)\s+damage\s+to\s+each\s+opponent",
        r"target\s+(?:player|opponent)\s+loses\s+(?:\d+|x)\s+life",
        r"deals?\s+(?:\d+|x)\s+damage\s+to\s+(?:any\s+target|target\s+opponent|target\s+player)",
    ],
    "counter_placed": [
        r"put\s+(?:a|an|one|two|three|\d+|x)\s+(?:\+1/\+1|loyalty|stun|poison|experience|lore|charge)\s+counter",
        r"distribute\b[^\n.]*\+1/\+1\s+counters?",
        r"\bproliferate\b",
        r"\b(?:bolster|support|evolve|adapt|modular|graft|outlast|backup|mentor|training)\b",
    ],
    "counter_amplification": [
        r"if\s+one\s+or\s+more\s+(?:\+1/\+1\s+)?counters?\s+would\s+be\s+put",
        r"that\s+many\s+plus\s+one\s+\+1/\+1\s+counters?",
        r"twice\s+that\s+many\s+(?:\+1/\+1\s+)?counters?",
        r"double\s+the\s+number\s+of\s+(?:each\s+kind\s+of\s+)?(?:\+1/\+1\s+)?counters?",
        r"put\s+its\s+counters\s+on\s+(?:the\s+ozolith|target)",
    ],
    "proliferate": [
        r"\bproliferate\b",
    ],
    "graveyard_fill": [
        r"\bmill\s+(?:\d+|x)?\s*cards?",
        r"\bsurveil\s*(?:\d+|x)?",
        r"put\s+the\s+top\s+[^\n.]{0,35}into\s+your\s+graveyard",
        r"put\s+[^\n.]{0,40}from\s+your\s+library\s+into\s+your\s+graveyard",
        r"\bdredge\s+\d+",
    ],
    "graveyard_reanimate": [
        r"each\s+player\s+exiles\s+all\s+creature\s+cards\s+from\s+(?:their|his\s+or\s+her)\s+graveyard",
        r"returns?\s+all\s+creature\s+cards\s+of\s+the\s+chosen\s+type",
        r"(?:all|each)\s+creature\s+cards?\s+(?:from|in)\s+(?:all|your)\s+graveyards?\s+onto\s+the\s+battlefield",
        r"return\s+target\s+creature\s+card\s+from\s+(?:a|any|your)\s+graveyard\s+to\s+the\s+battlefield",
    ],
    "graveyard_permanent_cast": [
        r"(?:play|cast)[^\n.]{0,70}(?:permanent|creature|artifact|enchantment)[^\n.]{0,50}from\s+your\s+graveyard",
    ],
    "spell_cast_any": [
        r"you\s+may\s+cast\s+[^\n.]{0,45}without\s+paying\s+its\s+mana\s+cost",
        r"\bcascade\b|\bdiscover\b|\bstorm\b",
    ],
    "instant_sorcery_cast": [
        r"copy\s+target\s+(?:instant|sorcery)\s+spell",
        r"\bflashback\b|\brebound\b|\boverload\b",
    ],
    "creature_cast": [
        r"cast\s+(?:a|an)\s+creature\s+spell",
        r"return\s+(?:a|another|target)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand",
    ],
    "artifact_cast": [
        r"artifact\s+spells?\s+you\s+cast\s+cost\s+\{\d+\}\s+less",
        r"whenever\s+you\s+cast\s+an\s+artifact\s+spell",
    ],
    "enchantment_cast": [
        r"enchantment\s+spells?\s+you\s+cast\s+cost\s+\{\d+\}\s+less",
    ],
    "own_spell_redirected": [
        # Populated via MECHANICAL_TAG_PATTERNS['counters_own_spell'/'exiles_own_spell'] with safety guards
    ],
    "spell_from_exile": [
        r"exile\s+the\s+top\s+(?:card|\d+\s+cards?)\s+of\s+your\s+library[^\n.]*(?:may\s+play|may\s+cast)",
        r"\bcascade\b|\bdiscover\b|\bforetell\b|\bsuspend\b|\brebound\b|\bplot\b|\badventure\b",
    ],
    "targeted_creature_spell": [
        # Populated via cheap instant/sorcery targeting logic in compile_card_vector
    ],
    "blink_flicker": [
        r"exile\s+[^\n.]{0,70}return\s+(?:it|that\s+card|that\s+permanent|them|those\s+cards|those\s+permanents)\s+to\s+the\s+battlefield(?!\s+transformed)",
    ],
    "self_bounce": [
        r"when(?:ever)?\s+[^\n.]{0,40}enters[^\n.]{0,40}return\s+(?:a|another|target)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand",
        r"return\s+(?:target|another)\s+creature\s+you\s+control\s+to\s+its\s+owner'?s\s+hand",
    ],
    "attack_trigger": [
        r"create\s+[^\n.]{0,45}tapped\s+and\s+attacking",
        r"put\s+[^\n.]{0,45}onto\s+the\s+battlefield\s+tapped\s+and\s+attacking",
        r"additional\s+combat\s+phase",
        r"attacking\s+creatures\s+you\s+control\s+(?:get|have|gain)",
    ],
    "combat_damage_evasion": [
        r"can'?t\s+be\s+blocked",
        r"creatures\s+you\s+control[^\n.]*can'?t\s+be\s+blocked",
    ],
    "defender_toughness": [
        r"assigns?\s+combat\s+damage\s+equal\s+to\s+(?:its|their)\s+toughness",
        r"toughness\s+rather\s+than\s+(?:its|their)\s+power",
        r"can\s+attack\s+as\s+though\s+(?:they|it)\s+didn'?t\s+have\s+defender",
        r"power\s+or\s+toughness\s+1\s+or\s+less",
    ],
    "mana_ramp": [
        r"\badd\s+\{[wubrgc0-9x]",
        r"\badds?\s+[^\n.]{0,25}mana",
        r"search\s+your\s+library\s+for\s+a\s+(?:basic\s+)?land[^\n.]*onto\s+the\s+battlefield",
    ],
    "planeswalker_loyalty": [
        r"\bproliferate\b",
        r"activate\s+loyalty\s+abilities",
        r"loyalty\s+counters?",
    ],
    "equipment_attach": [
        r"\bequip\b",
        r"attach\s+[^\n.]{0,30}to\s+target\s+creature",
    ],
    "commander_damage_death": MECHANICAL_TAG_PATTERNS["payoff_on_cmd_damage_death"],
    "topdeck_library_manip": MECHANICAL_TAG_PATTERNS["topdeck_enabler"],
    "combat_damage_to_player": MECHANICAL_TAG_PATTERNS["payoff_on_saboteur"],
    "copy_clone_effects": MECHANICAL_TAG_PATTERNS["copy_clone_producer"],
    "experience_counters": MECHANICAL_TAG_PATTERNS["experience_enabler"],
    "legendary_historic_matters": MECHANICAL_TAG_PATTERNS["legendary_historic_enabler"],
    "kicked_spell_cast": MECHANICAL_TAG_PATTERNS["kicker_producer"],
}

# Structured CONSUMES patterns: card triggers on / pays off / needs this event
CONSUMES_PATTERNS: dict[str, list[str]] = {
    "creature_etb": [
        r"whenever\s+(?:a|an|another)\s+creature(?:\s+you\s+control)?\s+enters",
        r"if\s+(?:a\s+permanent|a\s+creature|an\s+artifact\s+or\s+creature)\s+entering[^\n.]*triggers?\s+an\s+additional\s+time",
    ],
    "artifact_etb": [
        r"whenever\s+(?:a|an|another)\s+artifact(?:\s+you\s+control)?\s+enters",
        r"whenever\s+an\s+artifact\s+or\s+creature[^\n.]*enters",
        r"if\s+a\s+permanent\s+entering\s+causes\s+a\s+triggered\s+ability",
        r"artifacts?\s+you\s+control\s+have\s+hexproof",
        r"highest\s+mana\s+value\s+among\s+artifacts",
        r"\baffinity\s+for\s+artifacts\b|\bimprovise\b",
    ],
    "enchantment_etb": [
        r"\bconstellation\b",
        r"whenever\s+(?:a|an|another)\s+enchantment(?:\s+you\s+control)?\s+enters",
        r"if\s+a\s+permanent\s+entering\s+causes\s+a\s+triggered\s+ability",
    ],
    "land_etb": [
        r"\blandfall\b",
        r"whenever\s+a\s+land(?:\s+you\s+control)?\s+enters",
        r"if\s+a\s+permanent\s+entering\s+causes\s+a\s+triggered\s+ability",
    ],
    "extra_land_drop": [
        r"\blandfall\b",
        r"whenever\s+a\s+land(?:\s+you\s+control)?\s+enters",
    ],
    "land_sacrifice": [
        r"whenever\s+a\s+land[^\n.]*(?:is\s+put\s+into\s+a\s+graveyard|is\s+sacrificed)",
        r"you\s+may\s+play\s+lands\s+from\s+your\s+graveyard",
    ],
    "creature_dies": [
        r"whenever\s+(?:[^\n.]{0,40}\s+)?(?:creature|permanent)(?:\s+[^\n.]{0,30})?\s+dies",
        r"whenever\s+(?:a\s+player|an\s+opponent|you)\s+sacrifices?\s+a\s+(?:creature|permanent)",
        r"whenever\s+a\s+creature\s+card\s+is\s+put\s+into\s+(?:a|your)\s+graveyard\s+from\s+anywhere",
        r"if\s+a\s+creature\s+dying\s+causes\s+a\s+triggered\s+ability",
    ],
    "death_trigger_double": [
        r"whenever\s+(?:[^\n.]{0,40}\s+)?(?:creature|permanent)(?:\s+[^\n.]{0,30})?\s+dies",
    ],
    "artifact_dies": [
        r"whenever\s+(?:an\s+artifact|a\s+treasure|a\s+clue|a\s+food)\s+(?:you\s+control\s+)?(?:is\s+put\s+into\s+a\s+graveyard|is\s+sacrificed|leaves)",
        r"whenever\s+you\s+sacrifice\s+an\s+artifact",
    ],
    "sacrifice_outlet": [
        r"create\s+(?:a|an|two|three|\d+|x)\s+[^\n.]{0,35}(?:creature|treasure|clue|food|blood|token)",
        r"when(?:ever)?\s+(?:~|this\s+creature)\s+dies",
        r"return\s+(?:~|this\s+card)\s+from\s+your\s+graveyard\s+to\s+the\s+battlefield",
    ],
    "sacrifice_fodder": [
        r"sacrifice\s+(?:a|an|another|one\s+or\s+more)\s+(?:nontoken\s+)?(?:creature|permanent|token)[^\n:]*:",
        r"whenever\s+you\s+sacrifice\s+(?:a|an|another)\s+(?:creature|permanent)",
    ],
    "token_created": [
        r"if\s+one\s+or\s+more\s+(?:[a-z]+\s+){0,2}tokens?\s+would\s+be\s+created(?!\s+under\s+an\s+opponent'?s\s+control)",
        r"(?:if\s+(?:an\s+effect(?:\s+you\s+control)?|you)\s+|first\s+time\s+you\s+)would\s+create\s+(?![^\n.]*under\s+an\s+opponent'?s\s+control)[^\n.]{0,60}?\btokens?\b[^\n.]{0,110}\binstead\b",
        r"twice\s+that\s+many\s+of\s+those\s+tokens",
        r"whenever\s+you\s+create\s+[^\n.]{0,30}token",
        r"whenever\s+(?:a|another)\s+creature\s+you\s+control\s+enters(?![^\n.]{0,25}if\s+(?:you\s+cast|it\s+wasn'?t\s+a\s+token))[^\n.]{0,40}deals?\s+\d+\s+damage\s+to\s+each\s+opponent",
        r"equipped\s+creature\s+gets?\s+\+\d+/-1\b[\s\S]{0,80}whenever\s+equipped\s+creature\s+dies,\s*(?:you\s+may\s+)?draw\s+(?:a|two|\d+)\s+cards?",
        r"(?<!legendary )creatures\s+you\s+control\s+get\s+\+[1-9]/\+[1-9]",
        r"draw\s+a\s+card\s+for\s+each\s+creature\s+you\s+control",
    ],
    "treasure_token": [
        r"whenever\s+(?:you\s+sacrifice\s+a\s+treasure|a\s+treasure\s+is\s+sacrificed|a\s+token\s+you\s+control\s+leaves)",
        r"whenever\s+an\s+artifact\s+(?:you\s+control\s+)?(?:enters|is\s+put\s+into\s+a\s+graveyard|leaves)",
    ],
    "non_treasure_artifact_token": [
        r"whenever\s+(?:an\s+artifact|a\s+token)\s+(?:you\s+control\s+)?(?:enters|is\s+put\s+into\s+a\s+graveyard|leaves)",
        r"\baffinity\s+for\s+artifacts\b|\bimprovise\b",
    ],
    "card_draw_self": [
        r"whenever\s+you\s+draw\s+(?:a\s+card|your\s+second\s+card)",
        r"no\s+maximum\s+hand\s+size",
        r"equal\s+to\s+the\s+number\s+of\s+cards\s+in\s+your\s+hand",
    ],
    "card_draw_opponent": [
        r"whenever\s+(?:an\s+opponent|a\s+player)\s+draws\s+a\s+card",
    ],
    "card_discard_self": [
        r"whenever\s+you\s+(?:cycle\s+or\s+)?discard\s+",
        r"\bmadness\b",
        r"\bhellbent\b|one\s+or\s+fewer\s+cards\s+in\s+hand",
    ],
    "card_discard_opponent": [
        r"whenever\s+(?:an\s+opponent|a\s+player)\s+discards?\s+",
    ],
    "madness_cast": [
        r"discard\s+(?:a|an|two|\d+|your\s+hand)\s*:",
        r"whenever\s+you\s+discard\s+a\s+card",
    ],
    "empty_hand_hellbent": [
        r"\bhellbent\b",
        r"one\s+or\s+fewer\s+cards\s+in\s+hand",
        r"no\s+cards\s+in\s+hand",
        r"if\s+you\s+have\s+no\s+cards\s+in\s+hand",
    ],
    "hand_size_high": [
        r"equal\s+to\s+the\s+number\s+of\s+cards\s+in\s+your\s+hand",
        r"more\s+cards\s+in\s+hand",
        r"hand\s+size",
        r"for\s+each\s+card\s+in\s+your\s+hand",
    ],
    "life_gain": [
        r"whenever\s+you\s+gain\s+life",
        r"for\s+each\s+1\s+life\s+you\s+gained",
        r"if\s+you\s+gained\s+life\s+this\s+turn",
        r"life\s+you\s+gained",
    ],
    "life_loss_opponent": [
        r"whenever\s+an\s+opponent\s+loses\s+life",
        r"lost\s+life\s+this\s+turn",
        r"whenever\s+a\s+(?:player|opponent)\s+is\s+dealt\s+damage",
    ],
    "counter_placed": [
        r"whenever\s+[^\n.]{0,35}counters?\s+(?:is|are)\s+put",
        r"if\s+one\s+or\s+more\s+(?:\+1/\+1\s+)?counters?\s+would\s+be\s+put",
        r"\bproliferate\b",
        r"each\s+creature\s+you\s+control\s+with\s+a\s+\+1/\+1\s+counter",
    ],
    "counter_amplification": [
        r"put\s+(?:a|an|one|two|\d+|x)\s+\+1/\+1\s+counter",
        r"\bproliferate\b",
        r"enters\s+(?:the\s+battlefield\s+)?with\b[^\n.]*\+1/\+1\s+counters?",
    ],
    "proliferate": [
        r"put\s+(?:a|an|one|two|\d+|x)\s+(?:\+1/\+1|loyalty|poison|experience|charge)\s+counter",
        r"enters\s+(?:the\s+battlefield\s+)?with\b[^\n.]*\+1/\+1\s+counters?",
        r"if\s+one\s+or\s+more\s+(?:\+1/\+1\s+)?counters?\s+would\s+be\s+put",
    ],
    "graveyard_fill": [
        r"cards?\s+in\s+your\s+graveyard",
        r"return\s+[^\n.]{0,40}from\s+your\s+graveyard",
        r"whenever\s+a\s+card\s+is\s+put\s+into\s+your\s+graveyard",
        r"leaves?\s+(?:your\s+)?graveyard",
        r"(?:play|cast)\s+[^\n.]{0,30}from\s+your\s+graveyard",
    ],
    "graveyard_reanimate": [
        r"\bmill\s+(?:\d+|x)?\s*cards?",
        r"\bsurveil\s*(?:\d+|x)?",
        r"discard\s+(?:a|two|\d+|your\s+hand)",
    ],
    "graveyard_permanent_cast": [
        r"sacrifice\s+(?:~|this\s+\w+|it)\s*:",
        r"when(?:ever)?\s+[^\n.]{0,35}enters,\s*each\s+player\s+sacrifices",
    ],
    "spell_cast_any": [
        r"whenever\s+(?:you|a\s+player)\s+casts?\s+a\s+spell",
        r"\bstorm\b",
    ],
    "instant_sorcery_cast": [
        r"whenever\s+you\s+cast\s+an\s+instant\s+or\s+sorcery",
        r"instant\s+or\s+sorcery\s+spell\s+you\s+cast\s+has\s+conspire",
        r"\bmagecraft\b|\bprowess\b",
    ],
    "creature_cast": [
        r"whenever\s+you\s+cast\s+a\s+creature\s+spell",
    ],
    "artifact_cast": [
        r"whenever\s+you\s+cast\s+an?\s+(?:artifact|historic)",
        r"whenever\s+you\s+cast\s+a\s+historic\s+spell",
    ],
    "enchantment_cast": [
        r"whenever\s+you\s+cast\s+an?\s+enchantment",
    ],
    "own_spell_redirected": [
        # Populated for spell-redirect-search commanders like Mishra
    ],
    "spell_from_exile": [
        r"whenever\s+you\s+(?:cast\s+a\s+spell|play\s+a\s+card)\s+from\s+exile",
    ],
    "targeted_creature_spell": [
        r"whenever\s+you\s+cast\s+an\s+instant\s+or\s+sorcery\s+spell\s+that\s+targets\s+a\s+creature",
        r"\bheroic\b",
    ],
    "blink_flicker": [
        r"when(?:ever)?\s+(?:~|this\s+creature|this\s+permanent)\s+enters",
        r"if\s+(?:a\s+permanent|an\s+artifact\s+or\s+creature)\s+entering[^\n.]*triggers?\s+an\s+additional\s+time",
    ],
    "self_bounce": [
        r"whenever\s+you\s+cast\s+a\s+creature\s+spell",
        r"when(?:ever)?\s+(?:~|this\s+creature)\s+enters",
    ],
    "attack_trigger": [
        r"whenever\s+(?:one\s+or\s+more|a|an|another|a\s+non-human)\s+creatures?\s+you\s+control\s+attacks?",
        r"if\s+a\s+source\s+you\s+control\s+would\s+deal\s+damage[^\n.]*double",
        r"if\s+a\s+creature\s+attacking\s+causes\s+a\s+triggered\s+ability",
    ],
    "combat_damage_evasion": [
        r"\bninjutsu\b",
        r"whenever\s+(?:a|one\s+or\s+more)\s+creatures?\s+you\s+control\s+deals?\s+combat\s+damage\s+to\s+a\s+player",
        r"whenever\s+a\s+ninja\b",
    ],
    "defender_toughness": [
        r"creatures?\s+you\s+control\s+with\s+defender",
        r"whenever\s+a\s+creature\s+(?:you\s+control\s+)?with\s+defender\s+enters",
    ],
    "mana_ramp": [
        r"whenever\s+you\s+tap\s+a\s+land\s+for\s+mana",
        r"whenever\s+you\s+add\s+mana",
    ],
    "planeswalker_loyalty": [
        r"activate\s+loyalty\s+abilities",
        r"planeswalker\s+you\s+control",
    ],
    "equipment_attach": [
        r"whenever\s+an?\s+(?:equipment|aura)\s+(?:enters|is\s+attached)",
        r"equipped\s+creature",
    ],
    "commander_damage_death": [
        r"whenever\s+a\s+creature\s+(?:dealt\s+damage|damaged)\s+by\s+(?:~|this\s+creature)\s+this\s+turn\s+dies",
        r"deals?\s+(?:\d+|x)\s+damage\s+to\s+(?:target|any|each)[^.\n]{0,40}\.\s*when\s+that\s+creature\s+dies\s+this\s+turn",
    ],
    "topdeck_library_manip": MECHANICAL_TAG_PATTERNS["payoff_on_topdeck"],
    "combat_damage_to_player": [
        r"whenever\s+(?:~|this\s+creature|your\s+commander|a\s+commander\s+you\s+control|equipped\s+creature|enchanted\s+creature)\s+deals?\s+combat\s+damage\s+to\s+(?:a\s+player|an\s+opponent)",
        r"whenever\s+(?:one\s+or\s+more|a)\s+(?:[a-z]+\s+)?(?:creatures?|[a-z]+)\s+you\s+control\s+deals?\s+combat\s+damage\s+to\s+(?:a\s+player|an\s+opponent)",
        r"whenever\s+a\s+creature\s+deals?\s+combat\s+damage\s+to\s+one\s+of\s+your\s+opponents",
        r"\bopponents?\s+(?:that|who)\s+were\s+dealt\s+combat\s+damage(?:\s+this\s+turn)?",
        r"\beach\s+opponent\s+(?:that\s+was\s+|who\s+was\s+)?dealt\s+combat\s+damage\b",
        r"\bconnected\s+with\s+(?:a\s+player|an\s+opponent)\b",
    ],
    "copy_clone_effects": MECHANICAL_TAG_PATTERNS["payoff_on_copy_clone"],
    "experience_counters": MECHANICAL_TAG_PATTERNS["payoff_on_experience"],
    "legendary_historic_matters": MECHANICAL_TAG_PATTERNS["payoff_on_legendary_historic"],
    "kicked_spell_cast": MECHANICAL_TAG_PATTERNS["payoff_on_kicker"],
}

# Precompile ontology regexes once at module import for speed
_COMPILED_PRODUCES: dict[str, list[re.Pattern[str]]] = {
    ev: [re.compile(p, re.IGNORECASE) for p in pats] for ev, pats in PRODUCES_PATTERNS.items()
}
_COMPILED_CONSUMES: dict[str, list[re.Pattern[str]]] = {
    ev: [re.compile(p, re.IGNORECASE) for p in pats] for ev, pats in CONSUMES_PATTERNS.items()
}
_COMPILED_INPUTS: dict[str, list[re.Pattern[str]]] = {
    d: [re.compile(p, re.IGNORECASE) for p in pats] for d, pats in INPUT_PATTERNS.items()
}
_COMPILED_OUTPUTS: dict[str, list[re.Pattern[str]]] = {
    d: [re.compile(p, re.IGNORECASE) for p in pats] for d, pats in OUTPUT_PATTERNS.items()
}
_COMPILED_TAGS: dict[str, list[re.Pattern[str]]] = {
    t: [re.compile(p, re.IGNORECASE) for p in pats] for t, pats in MECHANICAL_TAG_PATTERNS.items()
}


def _singularize_subtype(word: str) -> str:
    w = word.lower()
    if w == "elves":
        return "elf"
    if w == "wolves":
        return "wolf"
    if w == "dwarves":
        return "dwarf"
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ves") and len(w) > 4:
        return w[:-3] + "f"
    if w.endswith(("ses", "xes", "zes", "ches", "shes")) and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and len(w) > 3 and not w.endswith(("ss", "us", "is")) and w not in {"uses", "dies", "goes", "does", "this", "thus"}:
        return w[:-1]
    return w


def _pluralize_subtype(subtype: str) -> str:
    s = subtype.lower()
    if s.endswith(("s", "x", "z", "ch", "sh")):
        return s + "es"
    if s.endswith("y") and len(s) > 1 and s[-2] not in "aeiou":
        return s[:-1] + "ies"
    if s == "elf":
        return "elves"
    if s == "wolf":
        return "wolves"
    if s == "dwarf":
        return "dwarves"
    return s + "s"


def is_spell_redirect_search_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders like Mishra that search library/graveyard for a same-name cast spell."""
    o = cmd_vec.oracle_text
    return (
        "whenever you cast" in o
        and "same name" in o
        and ("search your graveyard" in o or "search your library" in o)
    )


_SELF_RETURN_DEATH_RE = re.compile(
    r"when\s+(?:~|this\s+creature|this\s+permanent|this\s+god)\s+dies,\s*return\s+(?:it|~|this\s+creature|this\s+permanent|this\s+god)\s+to\s+its\s+owner'?s\s+hand[^\n.]*\.?",
    re.IGNORECASE,
)

_CREATURE_TOKEN_PRODUCER_RE = re.compile(
    r"\b(?:creature|spirit|goblin|zombie|elf|soldier|insect|snake|saproling|squirrel|vampire|thopter|servo|myr|pest|illusion|cat|dog|bird|human|knight|angel|demon|dragon|wizard|elemental|shark|octopus|fish|beast|wolf|copy)\s+tokens?\b"
    r"|token\s+that(?:'s\s+a|\s+are)\s+cop(?:y|ies)\s+of\s+(?:that|target|a)\s+creature",
    re.IGNORECASE,
)


def strip_self_return_death_clauses(oracle_text: str) -> str:
    """Strip ONLY self-anchored 'When ~ dies, return it to its owner's hand' clauses."""
    return _SELF_RETURN_DEATH_RE.sub("", oracle_text or "")


def is_cmd_damage_death_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders that trigger when a creature dealt damage by them dies."""
    return "commander_damage_death" in cmd_vec.consumes


def is_topdeck_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders that manipulate or cast from the top of the library."""
    return (
        "topdeck_library_manip" in cmd_vec.consumes
        or (
            "topdeck_library_manip" in cmd_vec.produces
            and bool(re.search(
                r"(?:scry\s*(?:\d+|x)|surveil\s*(?:\d+|x)|top\s+(?:card|\w+\s+cards)\s+of\s+your\s+library|on\s+top\s+of\s+your\s+library)",
                cmd_vec.oracle_text,
            ))
        )
    )


def is_saboteur_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders with saboteur ('deals combat damage to a player/opponent') triggers."""
    return "combat_damage_to_player" in cmd_vec.consumes


def is_experience_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders that explicitly generate or scale off experience counters."""
    return (
        "experience counter" in cmd_vec.oracle_text
        and ("experience_counters" in cmd_vec.produces or "experience_counters" in cmd_vec.consumes)
    )


def is_legendary_historic_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders whose payoff requires legendary or historic spell/permanent density."""
    return "legendary_historic_matters" in cmd_vec.consumes


_MULTIKICKER_PRODUCE_WEIGHT = 1.6
_KICKER_PRODUCE_WEIGHT = 1.4
_KICKER_SELF_ORACLE_RE = re.compile(
    r"(?:^|\n|,)\s*(?:multi)?kicker\s*(?:—|\{)",
    re.IGNORECASE,
)
_KICKER_ORACLE_RE = re.compile(
    r"\b(?:multi)?kicker\s*(?:—|\{)|\bcreature\s+spells\s+you\s+cast\s+have\s+(?:[a-z]+\s+)?kicker\b",
    re.IGNORECASE,
)


def is_kicker_card(card: dict[str, Any]) -> bool:
    """Return True strictly for cards that carry Kicker/Multikicker themselves (excludes kicker-granters)."""
    kws = card.get("keywords") or []
    if isinstance(kws, str):
        kws_lc = {kws.strip().lower()}
    else:
        kws_lc = {str(k).strip().lower() for k in kws if k}
    if "kicker" in kws_lc or "multikicker" in kws_lc:
        return True
    raw_o = str(card.get("oracle_text") or "")
    clean_o = re.sub(r"\([^)]*\)", "", raw_o)
    return bool(_KICKER_SELF_ORACLE_RE.search(clean_o))


def is_kicker_payoff_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders whose payoff specifically requires casting kicked spells (not self-kicker)."""
    return "kicked_spell_cast" in cmd_vec.consumes


def is_tap_ping_death_commander(cmd_vec: CardVector) -> bool:
    """Return True for repeatable tap-pingers that trigger when the targeted creature dies this turn."""
    o = cmd_vec.oracle_text
    return bool(
        re.search(
            r"\{t\}[^:\n]*:\s*(?:~|this\s+creature|[a-z' ,.-]{2,40})\s+deals?\s+(?:\d+|x)\s+damage\s+to\s+target\s+creature[^\n.]{0,30}\.\s*when\s+that\s+creature\s+dies\s+this\s+turn",
            o,
        )
    )


def is_copy_clone_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders that clone permanents, create token copies, copy spells, conspire, or bypass the legend rule."""
    return (
        "copy_clone_effects" in cmd_vec.produces
        or (
            "copy_clone_effects" in cmd_vec.consumes
            and bool(re.search(
                r"(?:legend\s+rule|isn'?t\s+legendary|not\s+legendary|copy\s+target|copying\s+an\s+instant|becomes?\s+a\s+copy|tokens?\s+that(?:'s\s+a|\s+are)\s+cop(?:y|ies)|populate|\bconspire\b)",
                cmd_vec.oracle_text,
            ))
        )
    )


def is_aura_commander(cmd_vec: CardVector) -> bool:
    """Return True for commanders whose rules text specifically centers on Auras or enchanted creatures."""
    o = cmd_vec.oracle_text
    if re.search(r"\bnot\s+an?\s+aura\b", o) and not re.search(r"\baura\s+(?:card|spell|you\s+control|on\s+the\s+battlefield|attached)", o):
        return False
    return bool(re.search(r"(?<!non-)\bauras?\b|\benchanted\s+creature\b", o))


def is_positive_aura(card: dict[str, Any]) -> bool:
    """Return True for constructive Aura cards (excludes Curses, land ramp Auras, graveyard Auras, and Pacifism-style removal)."""
    tl = str(card.get("type_line") or "").lower()
    subtypes = [str(s).lower() for s in (card.get("subtypes") or [])]
    if "aura" not in subtypes and "aura" not in tl:
        return False
    if "curse" in subtypes or "curse" in tl:
        return False
    o = re.sub(r"\([^)]*\)", "", str(card.get("oracle_text") or "").lower())
    if not re.search(r"\benchant\s+(?:creature|permanent|artifact\s+or\s+creature|nonland\s+permanent)\b", o):
        return False
    if re.search(r"\benchant\s+creature\s+card\s+in\s+a\s+graveyard\b", o):
        return False
    if re.search(
        r"(?:can'?t\s+attack\s+or\s+block|can'?t\s+attack\b|doesn'?t\s+untap|loses?\s+all\s+abilities|"
        r"is\s+a\s+colorless\s+[^\n.]{0,25}land|base\s+power\s+and\s+toughness\s+0/1|base\s+power\s+and\s+toughness\s+1/1\b)",
        o,
    ):
        return False
    return True


def has_triggered_lifegain_output(cmd_vec: CardVector) -> bool:
    """Return True when a card has a repeatable triggered lifegain output (excludes keyword-only lifelink and once-per-turn triggers)."""
    o = cmd_vec.oracle_text
    if "life_gain" not in cmd_vec.produces:
        return False
    if not re.search(
        r"(?:whenever|at\s+the\s+beginning)[^\n.]*you\s+gain\s+(?:(?:\d+|x)\s+life|life\s+equal\s+to|that\s+much\s+life)",
        o,
    ):
        return False
    return not any(
        lim in o
        for lim in ("first time this ability", "first time each turn", "triggers only once each turn", "once each turn", "once per turn")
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

    for domain, patterns in _COMPILED_INPUTS.items():
        if domain == "creature_etb" and re.search(r"whenever\s+a\s+creature\s+(?:you\s+control\s+)?with\s+defender\s+enters", oracle):
            # Prevent Arcades-style defender triggers from looping with generic ETB titans
            continue
        if domain == "graveyard_fill" and is_spell_redirect:
            # Mishra searches graveyard/hand/library for a same-name cast spell; not a mill/reanimator commander
            continue
        weight = 0.0
        for pat in patterns:
            if pat.search(oracle):
                weight += 1.0
        if weight > 0.0:
            inputs[domain] = min(2.5, weight)

    for domain, patterns in _COMPILED_OUTPUTS.items():
        weight = 0.0
        for pat in patterns:
            if domain == "graveyard_fill" and is_opponent_ward_trigger and "counter" in pat.pattern:
                # Opponent-only ward/hexproof triggers (Frost Titan, Amulet of Safekeeping) do not fill graveyards
                continue
            if pat.search(oracle):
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

    for tag, patterns in _COMPILED_TAGS.items():
        if tag in {"counters_own_spell", "exiles_own_spell", "payoff_on_death", "payoff_on_gy_permanent"} and not is_permanent:
            # One-shot instants/sorceries are not passive permanent engines
            continue
        if tag == "counters_own_spell" and (is_singleton_same_name_counter or is_free_cast_hoser):
            # Exclude Cephalid Shrine (X=0 in singleton) and Vexing Bauble (nonbos with Possibility Storm)
            continue
        for pat in patterns:
            if pat.search(oracle):
                tags.add(tag)
                break

    # Efficient single-target graveyard reanimation (e.g., Reanimate, Animate Dead) counts for mass_reanimation
    if cmc <= 2.0 and re.search(r"return\s+target\s+creature\s+card\s+from\s+(?:a|any|your)\s+graveyard\s+to\s+the\s+battlefield", oracle):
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

    # =========================================================================
    # v2 Producer / Consumer Graph Ontology Compilation (45+ events + tribal)
    # =========================================================================
    produces: dict[str, float] = {}
    consumes: dict[str, float] = {}
    innate_produces: set[str] = set()
    raw_subtypes = {str(s).lower() for s in (card.get("subtypes") or []) if s}
    tribes: set[str] = {s for s in raw_subtypes if s not in GENERIC_TRIBAL_EXCLUDES and len(s) > 2}

    # Normalize self-references with word boundaries (e.g. "When Junji, the Midnight Sky dies" -> "When ~ dies",
    # and legendary first-word references without commas like "Zurgo Helmsmasher" -> "Zurgo")
    clean_oracle = re.sub(r"\([^)]*\)", "", oracle)
    norm_oracle = clean_oracle
    if name:
        name_lc = name.lower()
        if len(name_lc) >= 3:
            norm_oracle = re.sub(r"\b" + re.escape(name_lc) + r"\b", "~", norm_oracle)
        if "," in name_lc:
            short_name = name_lc.split(",", 1)[0].strip()
            if len(short_name) >= 4:
                norm_oracle = re.sub(r"\b" + re.escape(short_name) + r"\b", "~", norm_oracle)
        elif "legendary" in type_line and ("creature" in type_line or "planeswalker" in type_line):
            parts = name_lc.split()
            first_word = parts[0].strip(" ,") if parts else ""
            if (
                len(first_word) >= 4
                and first_word not in raw_subtypes
                and first_word not in {
                    "the", "lord", "lady", "king", "queen", "master", "captain",
                    "doctor", "general", "grand", "high", "dark", "iron", "blood",
                    "shadow", "elder", "great", "first", "saint", "arch",
                    "hand", "life", "mana", "land", "card", "turn", "draw",
                    "sliver", "commander", "token", "spell", "grave", "target",
                    "damage", "creature", "artifact", "counter", "exile", "ancient",
                }
            ):
                norm_oracle = re.sub(
                    r"(?<!\ba )(?<!\ban )(?<!\ball )(?<!\beach )(?<!\bother )(?<!\btarget )\b"
                    + re.escape(first_word)
                    + r"\b(?!\s+(?:creature|card|spell|permanent|token)s?\b)",
                    "~",
                    norm_oracle,
                )

    is_opponent_only_mill = bool(
        re.search(r"\b(?:target\s+opponent|each\s+opponent|opponents?)\s+mills?\b", clean_oracle)
        and not re.search(r"\b(?:you|each\s+player|target\s+player)\s+mills?\b", clean_oracle)
    )
    is_opponent_only_discard = bool(
        re.search(r"\b(?:unless\s+(?:that\s+player|an\s+opponent|they)|opponent\s+discards?|each\s+opponent\s+discards?)\b", clean_oracle)
        and not re.search(r"\b(?:you\s+discard|discard\s+a\s+card,\s*draw|each\s+player\s+discards?|cycling)\b", clean_oracle)
    )
    for ev, pats in _COMPILED_PRODUCES.items():
        if ev == "graveyard_fill" and (is_opponent_ward_trigger or is_opponent_only_mill):
            continue
        if ev == "card_discard_self" and is_opponent_only_discard:
            continue
        if ev == "counter_amplification" and not is_permanent:
            continue
        w = 0.0
        for pat in pats:
            if pat.search(norm_oracle):
                w += 1.0
        if w > 0.0:
            produces[ev] = min(2.5, w)

    card_has_counter_plan = has_counter_plan(oracle)
    has_non_p1p1_counter_type = bool(
        re.search(r"\b(?:loyalty|poison|experience|charge)\s+counters?\b", clean_oracle)
    )
    is_legendary_card = "legendary" in type_line
    sac_check_oracle = strip_self_return_death_clauses(norm_oracle) if is_legendary_card else norm_oracle
    for ev, pats in _COMPILED_CONSUMES.items():
        if ev in {"graveyard_fill", "graveyard_reanimate"} and is_spell_redirect:
            continue
        if ev == "creature_etb" and re.search(r"whenever\s+a\s+creature\s+(?:you\s+control\s+)?with\s+defender\s+enters", norm_oracle):
            continue
        if ev == "proliferate" and not (card_has_counter_plan or has_non_p1p1_counter_type):
            continue
        if ev in {"counter_placed", "counter_amplification"} and not card_has_counter_plan:
            # Incidental self-counter rewards (Korvold/Yahenni/Grimgrin) must not consume counter engines
            continue
        target_text = sac_check_oracle if ev == "sacrifice_outlet" else norm_oracle
        w = 0.0
        for pat in pats:
            if pat.search(target_text):
                w += 1.0
        if w > 0.0:
            consumes[ev] = min(2.5, w)

    # Special directional ontology mappings matching mechanical tag guards
    if is_spell_redirect:
        consumes["own_spell_redirected"] = 2.5
        if "artifact" in oracle:
            consumes["artifact_cast"] = max(consumes.get("artifact_cast", 0.0), 1.5)
    if "counters_own_spell" in tags:
        produces["own_spell_redirected"] = max(produces.get("own_spell_redirected", 0.0), 2.0)
    if "exiles_own_spell" in tags:
        produces["own_spell_redirected"] = max(produces.get("own_spell_redirected", 0.0), 2.5)
    if "is_defender_creature" in tags:
        produces["defender_toughness"] = max(produces.get("defender_toughness", 0.0), 1.5)
    if "evasive_enabler" in tags:
        produces["combat_damage_evasion"] = max(produces.get("combat_damage_evasion", 0.0), 1.5)
    if "payoff_on_targeted_spell" in tags:
        if "instant" in type_line or "sorcery" in type_line:
            produces["targeted_creature_spell"] = max(produces.get("targeted_creature_spell", 0.0), 1.5)
        else:
            consumes["targeted_creature_spell"] = max(consumes.get("targeted_creature_spell", 0.0), 1.5)
    if "payoff_on_gy_permanent" in tags:
        produces["graveyard_permanent_cast"] = max(produces.get("graveyard_permanent_cast", 0.0), 1.0)
    if "mass_reanimation" in tags:
        produces["graveyard_reanimate"] = max(produces.get("graveyard_reanimate", 0.0), 2.0)
    if "payoff_on_death" in tags:
        consumes["creature_dies"] = max(consumes.get("creature_dies", 0.0), 2.0)
    if "commander_damage_death" in consumes:
        consumes["commander_damage_death"] = 1.5
    if "combat_damage_to_player" in produces:
        # Exclude defensive/removal clauses that say "loses flying/double strike" without granting evasion/double strike
        if (
            re.search(r"\bloses?\s+(?:flying|menace|shadow|fear|intimidate|horsemanship|skulk|double\s+strike)\b", norm_oracle)
            and not re.search(
                r"\b(?:can'?t\s+be\s+blocked|landwalk|protection\s+from\s+creatures|"
                r"(?:has|have|gains?)\s+(?:[a-z]+\s+and\s+)?(?:flying|menace|shadow|fear|intimidate|horsemanship|skulk|double\s+strike)|"
                r"additional\s+combat|extra\s+combat|double\s+that\s+damage)\b",
                norm_oracle,
            )
        ):
            produces.pop("combat_damage_to_player", None)
    if "combat_damage_to_player" in consumes:
        consumes["combat_damage_to_player"] = 1.5
    if "topdeck_library_manip" in produces:
        # Exclude opponent-only reveals that have no scry/surveil/self-topdeck setup
        if "opponent reveals" in norm_oracle and not re.search(r"\b(?:scry|surveil|top\s+(?:card|(?:\w+|\d+)\s+cards)\s+of\s+your\s+library|on\s+top\s+of\s+your\s+library)\b", norm_oracle):
            produces.pop("topdeck_library_manip", None)
    if "topdeck_library_manip" in consumes:
        consumes["topdeck_library_manip"] = max(consumes.get("topdeck_library_manip", 0.0), 1.5)
    # Keep directional tags strictly aligned with stripped-reminder produces/consumes
    # Copy/clone exclusions: exclude copy-ability-only cards and opponent-only copy theft
    if "copy_clone_effects" in produces:
        is_ability_copy_only = bool(
            re.search(r"\bcopy\s+(?:that|target)\s+(?:activated\s+|triggered\s+)?(?:activated\s+or\s+triggered\s+)?abilit(?:y|ies)\b", norm_oracle)
        ) and not re.search(
            r"\b(?:copy\s+(?:target|that)\s+(?:instant|sorcery|spell|permanent|creature|artifact|enchantment)|tokens?\s+that(?:'s\s+a|\s+are)\s+cop(?:y|ies)|enter[s]?\s+(?:the\s+battlefield\s+)?as\s+a\s+copy|become[s]?\s+a\s+copy|\bconspire\b|\bpopulate\b)",
            norm_oracle,
        )
        is_opponent_copy_theft = bool(
            re.search(
                r"\bcopy\s+of\s+(?:a|an|target)\s+(?:(?:non\w+|other|legendary|instant\s+or\s+sorcery)\s+)*"
                r"(?:creature|permanent|artifact|enchantment|spell)\s+"
                r"(?:an\s+opponent|your\s+opponents?|opponents?|that\s+player)\s+(?:controls?|owns?)",
                norm_oracle,
            )
        ) and not re.search(
            r"\bcopy\s+of\s+(?:any|a|an|target)\s+(?:(?:non\w+|other|legendary)\s+)*(?:creature|permanent|artifact|enchantment|spell)"
            r"(?!\s+(?:an\s+opponent|your\s+opponents?|opponents?|that\s+player)\s+(?:controls?|owns?))",
            norm_oracle,
        )
        if is_ability_copy_only or is_opponent_copy_theft:
            produces.pop("copy_clone_effects", None)
    if "copy_clone_effects" in produces:
        produces["copy_clone_effects"] = max(produces["copy_clone_effects"], 1.4)
    if "copy_clone_effects" in consumes:
        consumes["copy_clone_effects"] = max(consumes["copy_clone_effects"], 1.3)
    if "experience_counters" in produces:
        # Real "experience counter" generators stay strong (>= 1.8).
        # Proliferate-only and player-counter replacement/doubler cards (e.g. Vorinclex, Lae'zel)
        # remain secondary producers (1.0 / 1.2) without claiming primary experience_enabler identity.
        if "experience counter" in norm_oracle:
            produces["experience_counters"] = max(produces["experience_counters"], 1.8)
        elif "proliferate" in norm_oracle:
            produces["experience_counters"] = 1.0
            tags.discard("experience_enabler")
        elif re.search(
            r"would\s+put\s+(?:one\s+or\s+more|[a-z]+)\s+counters?\s+on\s+(?:a\s+(?:permanent\s+or\s+)?player|[^\n.]{0,40}\bor\s+on\s+yourself)\b",
            norm_oracle,
        ):
            produces["experience_counters"] = 1.2
            tags.discard("experience_enabler")
        else:
            produces.pop("experience_counters", None)
            tags.discard("experience_enabler")
    elif "proliferate" in produces and "proliferate" in norm_oracle:
        produces["experience_counters"] = 1.0
    if "experience_counters" in consumes:
        consumes["experience_counters"] = max(consumes["experience_counters"], 1.8)
    # Distinguish legendary/historic cast triggers from generic spell_cast_any / tokens anthem false positives
    if "legendary_historic_matters" in consumes:
        consumes["legendary_historic_matters"] = max(consumes["legendary_historic_matters"], 1.8)
        if not re.search(r"whenever\s+you\s+cast\s+(?:a|an)\s+(?:instant|sorcery|noncreature)\s+spell|whenever\s+you\s+cast\s+a\s+spell\b", norm_oracle):
            produces.pop("spell_cast_any", None)
            consumes.pop("spell_cast_any", None)
        if not re.search(r"(?:create|tokens?\s+you\s+control|(?<!legendary )creatures\s+you\s+control\s+get\s+\+)", norm_oracle):
            tags.discard("payoff_on_tokens")
            consumes.pop("token_created", None)
    if re.search(r"(?<!\w)(?:other\s+)?legendary\s+creatures\s+you\s+control\s+get\s+\+", norm_oracle) and not re.search(
        r"(?:create|tokens?\s+you\s+control|(?<!legendary )(?<!other )creatures\s+you\s+control\s+get\s+\+)",
        norm_oracle,
    ):
        tags.discard("payoff_on_tokens")
        consumes.pop("token_created", None)

    # Kicker / Multikicker producer vs kicked-cast payoff distinction
    kws_raw = card.get("keywords") or []
    kws_lc = {kws_raw.strip().lower()} if isinstance(kws_raw, str) else {str(k).strip().lower() for k in kws_raw if k}
    has_multikicker = "multikicker" in kws_lc or bool(re.search(r"\bmultikicker\s*(?:—|\{)", norm_oracle))
    has_kicker_kw = has_multikicker or "kicker" in kws_lc or bool(_KICKER_ORACLE_RE.search(norm_oracle))
    if has_kicker_kw:
        produces["kicked_spell_cast"] = max(
            produces.get("kicked_spell_cast", 0.0),
            _MULTIKICKER_PRODUCE_WEIGHT if has_multikicker else _KICKER_PRODUCE_WEIGHT,
        )
        tags.add("kicker_producer")
    else:
        produces.pop("kicked_spell_cast", None)
        tags.discard("kicker_producer")

    # Guard against opponent-kicker hate (e.g. Ertai's Trickery: "Counter target spell if it was kicked.")
    is_kicker_hate = bool(
        re.search(r"\bcounter\s+target\s+spell\s+if\s+it\s+was\s+kicked\b", norm_oracle)
        and not re.search(r"whenever\s+you\s+cast\s+a\s+(?:kicked\s+spell|spell,?\s*if\s+that\s+spell\s+was\s+kicked)", norm_oracle)
    )
    if is_kicker_hate:
        consumes.pop("kicked_spell_cast", None)
        tags.discard("payoff_on_kicker")
    elif "kicked_spell_cast" in consumes:
        # Distinguish kicked-cast triggers from generic spell_cast_any and counter-only plans
        has_triggered_kicker_payoff = bool(
            re.search(
                r"whenever\s+you\s+cast\s+a\s+spell,?\s*if\s+that\s+spell\s+was\s+kicked\b|whenever\s+(?:you\s+cast\s+a|a)\s+kicked\s+spell\b",
                norm_oracle,
            )
        )
        consumes["kicked_spell_cast"] = max(consumes["kicked_spell_cast"], 2.0 if has_triggered_kicker_payoff else 1.6)
        tags.add("payoff_on_kicker")
        # Remove unconditional spell_cast_any unless card also has a non-kicked cast trigger
        has_unconditional_spell_cast = bool(
            re.search(r"whenever\s+(?:you|a\s+player)\s+casts?\s+a\s+spell(?!,?\s*if\s+that\s+spell\s+was\s+kicked\b)", norm_oracle)
            or re.search(r"\bstorm\b", norm_oracle)
        )
        if not has_unconditional_spell_cast:
            consumes.pop("spell_cast_any", None)
        # If +1/+1 counters ONLY appear inside a kicked-spell trigger (not ETB/mana counters like Verazol),
        # keep counter_amplification/proliferate secondary so kicked_spell_cast drives deckbuilding.
        if has_triggered_kicker_payoff and not re.search(
            r"enters\s+with\s+[^\n.]{0,40}counter|whenever\s+(?!you\s+cast\s+a\s+(?:kicked\s+spell|spell,\s*if\s+that\s+spell\s+was\s+kicked))",
            norm_oracle,
        ):
            if "counter_amplification" in consumes:
                consumes["counter_amplification"] = min(consumes["counter_amplification"], 0.5)
            if "proliferate" in consumes:
                consumes["proliferate"] = min(consumes["proliferate"], 0.5)
    else:
        tags.discard("payoff_on_kicker")

    if "copy_clone_effects" not in produces:
        tags.discard("copy_clone_producer")
    if "copy_clone_effects" not in consumes:
        tags.discard("payoff_on_copy_clone")
    # Only constructive creature-buff Auras produce equipment_attach (excludes Curses, land Auras, and Pacifism removal)
    if is_positive_aura(card):
        produces["equipment_attach"] = max(produces.get("equipment_attach", 0.0), 1.2)
    if bool(re.search(r"(?<!non-)\bauras?\b|\benchanted\s+creature\b", norm_oracle)) and not (
        re.search(r"\bnot\s+an?\s+aura\b", norm_oracle)
        and not re.search(r"\baura\s+(?:card|spell|you\s+control|on\s+the\s+battlefield|attached)", norm_oracle)
    ):
        if "enchantment" not in type_line or "aura" not in raw_subtypes:
            consumes["equipment_attach"] = max(consumes.get("equipment_attach", 0.0), 1.5)
            if re.search(r"whenever\s+you\s+cast|aura\s+spells?\s+you\s+cast", norm_oracle):
                consumes["enchantment_cast"] = max(consumes.get("enchantment_cast", 0.0), 1.2)
    if "combat_damage_to_player" not in produces:
        tags.discard("payoff_on_saboteur")
    if "topdeck_library_manip" not in produces:
        tags.discard("topdeck_enabler")
    if "topdeck_library_manip" not in consumes:
        tags.discard("payoff_on_topdeck")
    if "payoff_on_lifegain" in tags:
        # Exclude draft-chaff temporary combat-keyword/stat triggers until end of turn
        # unless the card also carries a genuine lifegain payoff clause.
        has_only_temp_kw = bool(
            re.search(
                r"whenever\s+you\s+gain\s+life,\s*(?:~|this\s+creature)\s+"
                r"(?:gains?\s+(?:flying|deathtouch|menace|first\s+strike|double\s+strike|vigilance|lifelink|trample|haste|indestructible|reach|hexproof|ward)"
                r"(?:\s+and\s+(?:flying|deathtouch|menace|first\s+strike|double\s+strike|vigilance|lifelink|trample|haste|indestructible|reach|hexproof|ward))?"
                r"|gets\s+\+\d+/\+\d+)\s+until\s+end\s+of\s+turn",
                norm_oracle,
            )
        )
        has_real_lg_clause = bool(
            re.search(
                r"(?:\+1/\+1\s+counters?|add\s+\{|\b(?:loses?|damage|draws?|tokens?|return|exile|sacrifice|win\s+the\s+game|scry|surveil|proliferate|untap|clue|food|treasure|counters?|mana)\b)",
                norm_oracle,
            )
        )
        if has_only_temp_kw and not has_real_lg_clause:
            tags.discard("payoff_on_lifegain")
            consumes.pop("life_gain", None)
        else:
            consumes["life_gain"] = max(consumes.get("life_gain", 0.0), 1.5)
    if "payoff_on_discard" in tags:
        consumes["card_discard_opponent"] = max(consumes.get("card_discard_opponent", 0.0), 1.5)
        if "you discard" in oracle or "madness" in oracle or "you cycle" in oracle:
            consumes["card_discard_self"] = max(consumes.get("card_discard_self", 0.0), 1.5)
    if "payoff_on_hellbent" in tags:
        consumes["empty_hand_hellbent"] = max(consumes.get("empty_hand_hellbent", 0.0), 2.0)
    if "payoff_on_opponent_draw" in tags:
        # Wheel spells (discard hand + draw) PRODUCE opponent draw/discard rather than consuming opponent draw
        # Use reminder-text-stripped clean_oracle so Cipher reminder text (Whispering Madness) never breaks detection
        is_wheel_spell = (
            "each player discards" in clean_oracle
            and "draws" in clean_oracle
            and "whenever" not in clean_oracle
        )
        if is_wheel_spell:
            produces["card_draw_opponent"] = max(produces.get("card_draw_opponent", 0.0), 2.0)
            produces["card_discard_opponent"] = max(produces.get("card_discard_opponent", 0.0), 2.0)
            consumes.pop("card_draw_opponent", None)
        else:
            consumes["card_draw_opponent"] = max(consumes.get("card_draw_opponent", 0.0), 2.0)
    if "payoff_on_landfall" in tags:
        consumes["land_etb"] = max(consumes.get("land_etb", 0.0), 1.5)
    if "payoff_on_counter" in tags and is_permanent:
        consumes["counter_placed"] = max(consumes.get("counter_placed", 0.0), 1.5)
    if "payoff_on_enchantress" in tags:
        consumes["enchantment_cast"] = max(consumes.get("enchantment_cast", 0.0), 1.5)
    if "payoff_on_evasive_combat" in tags:
        consumes["combat_damage_evasion"] = max(consumes.get("combat_damage_evasion", 0.0), 2.0)
    if "payoff_on_attack_trigger" in tags:
        consumes["attack_trigger"] = max(consumes.get("attack_trigger", 0.0), 1.5)
    if "payoff_on_bounce_recast" in tags:
        if "return" in oracle and "owner's hand" in oracle:
            produces["self_bounce"] = max(produces.get("self_bounce", 0.0), 1.5)
        if "cast a creature spell" in oracle:
            consumes["creature_cast"] = max(consumes.get("creature_cast", 0.0), 1.5)
    if "planeswalker" in type_line:
        produces["planeswalker_loyalty"] = max(produces.get("planeswalker_loyalty", 0.0), 1.5)
    if "equipment" in type_line:
        produces["equipment_attach"] = max(produces.get("equipment_attach", 0.0), 1.0)
    # Tribal complementarity: creature subtypes produce tribal:<t> ONLY for explicit tribal consumers
    # (never forms similarity loops between two vanilla creatures of the same type)
    for tr in tribes:
        tr_key = f"tribal:{tr}"
        if "creature" in type_line:
            produces[tr_key] = 1.0
            innate_produces.add(tr_key)
        pl = _pluralize_subtype(tr)
        if (
            f"other {tr}" in oracle
            or f"other {pl}" in oracle
            or f"{pl} you control" in oracle
            or f"whenever a {tr}" in oracle
            or f"whenever an {tr}" in oracle
            or f"whenever another {tr}" in oracle
            or f"for each {tr}" in oracle
            or f"{tr} spells you cast" in oracle
            or f"{tr} spells" in oracle
            or f"{tr} creature card" in oracle
            or f"{tr} card" in oracle
        ):
            consumes[tr_key] = 2.0

    # Also record tribal consumer references to subtypes NOT on the card itself (e.g., enchantments/artifacts/cost reducers that care about a tribe)
    _tribal_non_subtypes = {
        "time", "turn", "player", "opponent", "card", "spell", "permanent",
        "nonland", "nontoken", "instant", "sorcery", "land", "nonhuman", "non",
        "creature", "artifact", "enchantment", "planeswalker", "historic", "legendary",
        "colorless", "multicolored", "multicolor", "monocolored", "arcane", "snow", "battle", "aura",
        "equipment", "saga", "vehicle", "kindred", "tribal", "basic", "common", "mana",
        "white", "blue", "black", "red", "green", "all", "any", "each", "your", "this",
        "plains", "island", "swamp", "mountain", "forest", "wastes", "desert",
        "noncreature", "commander", "tapped", "untapped", "attacking", "blocking",
        "modified", "equipped", "enchanted", "flash", "flying", "deathtouch", "trample",
        "haste", "vigilance", "lifelink", "defender", "token", "other", "power", "toughness",
    }
    def _record_tribal_consumer(raw_word: str, weight: float = 1.8) -> None:
        w = raw_word.lower()
        if w in GENERIC_TRIBAL_EXCLUDES or w in _tribal_non_subtypes or len(w) < 3:
            return
        tr_norm = _singularize_subtype(w)
        if tr_norm not in GENERIC_TRIBAL_EXCLUDES and tr_norm not in _tribal_non_subtypes:
            consumes[f"tribal:{tr_norm}"] = max(consumes.get(f"tribal:{tr_norm}", 0.0), weight)

    if re.search(r"\b(?:other|whenever\s+a|whenever\s+an|for\s+each|spells?\s+you\s+cast|as\s+long\s+as\s+you\s+control)\b", clean_oracle):
        for tr_m in re.finditer(r"(?:other|whenever\s+an?|whenever\s+another|for\s+each)\s+([a-z]{3,16})\s+(?:you\s+control|enters|dies|attacks|deals|card|spell|creature)", clean_oracle):
            _record_tribal_consumer(tr_m.group(1), 1.8)
        for tr_m in re.finditer(r"\b([a-z]{3,16})\s+spells?\s+you\s+cast\s+cost\s+\{\d+\}\s+less", clean_oracle):
            _record_tribal_consumer(tr_m.group(1), 2.0)
        for tr_m in re.finditer(r"as\s+long\s+as\s+you\s+control\s+an?\s+([a-z]{3,16})\b", clean_oracle):
            _record_tribal_consumer(tr_m.group(1), 1.6)

    # Track innate type-line produces separately (ONLY when not already actively produced by oracle text)
    if "instant" in type_line or "sorcery" in type_line:
        if "instant_sorcery_cast" not in produces:
            produces["instant_sorcery_cast"] = 0.8
            innate_produces.add("instant_sorcery_cast")
        if "spell_cast_any" not in produces:
            produces["spell_cast_any"] = 0.8
            innate_produces.add("spell_cast_any")
    if "creature" in type_line:
        if "creature_etb" not in produces:
            produces["creature_etb"] = 0.8
            innate_produces.add("creature_etb")
        if "creature_cast" not in produces:
            produces["creature_cast"] = 0.8
            innate_produces.add("creature_cast")
    if "artifact" in type_line:
        if "artifact_etb" not in produces:
            produces["artifact_etb"] = 0.8
            innate_produces.add("artifact_etb")
        if "artifact_cast" not in produces:
            produces["artifact_cast"] = 0.8
            innate_produces.add("artifact_cast")
    if "enchantment" in type_line:
        if "enchantment_etb" not in produces:
            produces["enchantment_etb"] = 0.8
            innate_produces.add("enchantment_etb")
        if "enchantment_cast" not in produces:
            produces["enchantment_cast"] = 0.8
            innate_produces.add("enchantment_cast")
    if "land" in type_line:
        if "land_etb" not in produces:
            produces["land_etb"] = 0.8
            innate_produces.add("land_etb")
    # Innate legendary / historic nonland card producer (feeds legendary_historic_matters consumers)
    if "land" not in type_line and (
        "legendary" in type_line or "artifact" in type_line or "saga" in raw_subtypes
    ):
        if "legendary" in type_line:
            if "legendary_historic_matters" not in produces:
                produces["legendary_historic_matters"] = 1.2
                innate_produces.add("legendary_historic_matters")
        elif "legendary_historic_matters" not in produces:
            # Artifacts & Sagas are historic (secondary weight; legendary cards remain stronger)
            produces["legendary_historic_matters"] = 0.7
            innate_produces.add("legendary_historic_matters")

    # Down-weight incidental self-counters (Korvold/Yahenni/Grimgrin) so they stay secondary
    if "counter_placed" in produces and not has_counter_plan(oracle):
        produces["counter_placed"] = min(produces["counter_placed"], 0.4)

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
        is_repeatable=is_repeatable,
        produces=produces,
        consumes=consumes,
        innate_produces=innate_produces,
        tribes=tribes,
        is_commander_vec=bool(card.get("is_commander")),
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

    # 8. Lifegain payoff (real lifegain-payoff commanders or commanders with repeatable triggered lifegain output)
    cmd_cares_life = (
        "whenever you gain life" in cmd_o
        or "for each 1 life you gained" in cmd_o
        or "life you gained" in cmd_o
        or "you gain x life" in cmd_o
    )
    if cmd_cares_life and "payoff_on_lifegain" in cand_vec.tags:
        bonus += 70.0
        notes.append(f"Repeatable lifegain payoff triggered by {cmd_vec.name}")
    elif has_triggered_lifegain_output(cmd_vec) and "payoff_on_lifegain" in cand_vec.tags:
        bonus += 20.0
        notes.append(f"Secondary lifegain payoff triggered by {cmd_vec.name}")

    # 8b. Commander-dealt-damage death trigger enablers (deathtouch grants, lure, commander-damages-creatures, extra combats)
    if is_cmd_damage_death_commander(cmd_vec) and "payoff_on_cmd_damage_death" in cand_vec.tags:
        bonus += 40.0
        notes.append(f"Enables creatures dealt damage by {cmd_vec.name} to die and fire its trigger")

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

    # 21. Topdeck / library manipulation (directional: setup feeds cast-from-top; payoffs reward scry/surveil)
    if is_topdeck_commander(cmd_vec):
        if "topdeck_library_manip" in cmd_vec.consumes and "topdeck_enabler" in cand_vec.tags:
            bonus += 35.0
            notes.append(f"Sets up the top of your library for {cmd_vec.name}")
        if "topdeck_library_manip" in cmd_vec.produces and "payoff_on_topdeck" in cand_vec.tags:
            bonus += 35.0
            notes.append(f"Pays off topdeck manipulation from {cmd_vec.name}")

    # 22. Saboteur / combat-damage-to-player triggers (enablers specifically help commander connect)
    if is_saboteur_commander(cmd_vec) and "payoff_on_saboteur" in cand_vec.tags:
        bonus += 30.0
        notes.append(f"Helps {cmd_vec.name} connect for combat-damage triggers")

    # 23. Copy / clone synergy (directional between copy/clone producers & legend-rule/token/magecraft payoffs)
    if is_copy_clone_commander(cmd_vec):
        if "copy_clone_effects" in cand_vec.produces and "copy_clone_producer" in cand_vec.tags:
            bonus += 35.0
            notes.append(f"Copies/clones permanents or spells to amplify {cmd_vec.name}")
        if "copy_clone_effects" in cand_vec.consumes and "payoff_on_copy_clone" in cand_vec.tags:
            bonus += 30.0
            notes.append(f"Pays off copy/clone triggers from {cmd_vec.name}")

    # 24. Aura / Voltron commander alignment (actual Auras & Aura payoffs)
    if is_aura_commander(cmd_vec):
        if "aura" in (cand_vec.type_line or "").lower() or "payoff_on_aura" in cand_vec.tags:
            bonus += 40.0
            notes.append(f"Aura/enchantment synergy fueling {cmd_vec.name}")

    # 25. Experience counter commanders (proliferate & untap support for tap-ping experience commanders)
    if is_experience_commander(cmd_vec):
        if "proliferate" in cand_vec.produces or "experience_counters" in cand_vec.produces:
            bonus += 35.0
            notes.append(f"Scales experience counters for {cmd_vec.name}")
        if is_tap_ping_death_commander(cmd_vec) and (
            "payoff_on_cmd_damage_death" in cand_vec.tags
            or bool(re.search(r"untap\s+(?:target|equipped)\s+creature|each\s+other\s+player'?s\s+untap\s+step", cand_vec.oracle_text))
        ):
            bonus += 45.0
            notes.append(f"Deathtouch/untap enabler accelerating {cmd_vec.name}'s targeted kills")

    # 26. Legendary / historic matters commanders (legendary nonlands & historic/legendary payoffs)
    if is_legendary_historic_commander(cmd_vec):
        tl = (cand_vec.type_line or "").lower()
        cmd_cares_historic = "historic" in cmd_vec.oracle_text
        if "legendary" in tl and "land" not in tl:
            bonus += 35.0
            notes.append(f"Legendary spell triggering {cmd_vec.name}")
        elif cmd_cares_historic and ("artifact" in tl or "saga" in tl) and "land" not in tl:
            bonus += 25.0
            notes.append(f"Historic spell triggering {cmd_vec.name}")
        if "payoff_on_legendary_historic" in cand_vec.tags:
            bonus += 40.0
            notes.append(f"Legendary/historic payoff scaling with {cmd_vec.name}")

    # 27. Kicked-spell payoff commanders (Kicker/Multikicker producers & kicked-cast payoffs)
    if is_kicker_payoff_commander(cmd_vec):
        if "payoff_on_kicker" in cand_vec.tags:
            bonus += 45.0
            notes.append(f"Kicked-spell payoff/enabler scaling with {cmd_vec.name}")
        elif "kicker_producer" in cand_vec.tags:
            is_multi = (cand_vec.produces.get("kicked_spell_cast", 0.0) >= _MULTIKICKER_PRODUCE_WEIGHT)
            bonus += 44.0 if is_multi else 38.0
            notes.append(f"{'Multikicker' if is_multi else 'Kicker'} spell triggering {cmd_vec.name}")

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


# =============================================================================
# Loreweaver Synergy Engine v2: Directed Graph Scoring, Marginal Gain & Coherence
# =============================================================================

_INNATE_TYPE_EVENTS: frozenset[str] = frozenset({
    "creature_etb",
    "artifact_etb",
    "enchantment_etb",
    "land_etb",
    "instant_sorcery_cast",
    "spell_cast_any",
    "creature_cast",
    "artifact_cast",
    "enchantment_cast",
})

# High-value complementarity event weights (directionally amplifies true payoffs)
_EVENT_EDGE_WEIGHTS: dict[str, float] = {
    "own_spell_redirected": 4.0,
    "death_trigger_double": 3.0,
    "creature_dies": 2.4,
    "artifact_dies": 2.0,
    "card_draw_opponent": 2.6,
    "card_discard_opponent": 2.4,
    "empty_hand_hellbent": 2.4,
    "madness_cast": 2.2,
    "counter_amplification": 2.6,
    "proliferate": 2.4,
    "defender_toughness": 2.6,
    "combat_damage_evasion": 2.6,
    "extra_land_drop": 2.4,
    "land_etb": 2.0,
    "self_bounce": 2.4,
    "targeted_creature_spell": 2.4,
    "spell_from_exile": 2.3,
    "blink_flicker": 2.3,
    "graveyard_reanimate": 2.3,
    "graveyard_permanent_cast": 2.1,
    "attack_trigger": 2.2,
    "enchantment_cast": 2.1,
    "artifact_cast": 2.0,
    "creature_cast": 2.0,
    "treasure_token": 1.9,
    "token_created": 1.8,
    "sacrifice_outlet": 1.9,
    "sacrifice_fodder": 1.8,
    "life_gain": 1.6,
    "life_loss_opponent": 1.7,
    "hand_size_high": 1.9,
    "planeswalker_loyalty": 2.0,
    "equipment_attach": 1.8,
    "mana_ramp": 0.9,
    "commander_damage_death": 1.9,
    "topdeck_library_manip": 1.9,
    "combat_damage_to_player": 1.9,
    "copy_clone_effects": 2.0,
    "experience_counters": 2.0,
    "legendary_historic_matters": 2.1,
    "kicked_spell_cast": 2.2,
}


def _event_label(ev: str) -> str:
    if ev.startswith("tribal:"):
        return f"{ev.split(':', 1)[1].capitalize()} tribal"
    return EVENT_LABELS.get(ev, ev.replace("_", " "))


def _event_weight(ev: str) -> float:
    if ev.startswith("tribal:"):
        return 2.4
    return _EVENT_EDGE_WEIGHTS.get(ev, 1.3)


def evaluate_directed_edges(
    cand_vec: CardVector | None,
    target_vec: CardVector | None,
    is_commander: bool = False,
) -> tuple[float, list[tuple[str, float]], list[tuple[str, float]], bool, list[str]]:
    """Evaluate directed producer->consumer ontology edges between two CardVectors.

    Strictly suppresses innate type-line self-loops so generic goodstuff never scores from
    card type alone. Allows innate type-line produces ONLY when the target is an explicit
    commander/consumer trigger for tribal complementarity or explicit cast/ETB triggers
    (never forming closed loops from innate produces).
    """
    if cand_vec is None or target_vec is None:
        return (0.0, [], [], False, [])

    # Suppress innate artifact_cast credit on spell-redirect commanders for nonbos / opponent-only ward cards
    suppress_innate_redirect_nonbo = False
    if is_commander and is_spell_redirect_search_commander(target_vec):
        cand_o = cand_vec.oracle_text
        is_free_hoser = (
            "no mana was spent to cast it" in cand_o
            and "counter that spell" in cand_o
            and "opponent" not in cand_o
        )
        is_opp_ward = bool(
            re.search(r"becomes?\s+the\s+target\s+of\s+a\s+spell(?:\s+or\s+ability)?\s+an\s+opponent\s+controls", cand_o)
        )
        if is_free_hoser or is_opp_ward:
            suppress_innate_redirect_nonbo = True

    # Non-aristocrats draw-trigger token commanders (e.g. Locust God, Xyris) shouldn't form
    # inflated sacrifice_outlet <-> sacrifice_fodder closed loops with random sac-draw artifacts.
    # Protect subtype-specific death-trigger commanders (e.g. Minn, Wily Illusionist) by checking raw oracle.
    _target_death_stripped = strip_self_return_death_clauses(target_vec.oracle_text)
    if target_vec.name:
        _tw = target_vec.name.lower().split(",")[0].strip()
        if _tw:
            _target_death_stripped = re.sub(
                r"when\s+" + re.escape(target_vec.name.lower()) + r"\s+dies,\s*return\s+(?:it|" + re.escape(target_vec.name.lower()) + r")\s+to\s+its\s+owner'?s\s+hand[^\n.]*\.?",
                "",
                _target_death_stripped,
                flags=re.IGNORECASE,
            )
    suppress_sac_loop = (
        is_commander
        and "token_created" in target_vec.produces
        and ("card_draw_self" in target_vec.consumes or "card_draw_opponent" in target_vec.consumes)
        and "creature_dies" not in target_vec.consumes
        and "sacrifice_outlet" not in target_vec.produces
        and not bool(re.search(r"\b(?:dies|dying)\b", _target_death_stripped))
    )

    death_doubled = (
        "death_trigger_double" in cand_vec.produces
        or "death_trigger_double" in target_vec.produces
    )

    fwd_edges: list[tuple[str, float]] = []
    bwd_edges: list[tuple[str, float]] = []
    fwd_non_innate: set[str] = set()
    bwd_non_innate: set[str] = set()

    # Forward: cand PRODUCES e -> target CONSUMES e
    for ev, prod_w in cand_vec.produces.items():
        if suppress_sac_loop and ev in {"sacrifice_outlet", "sacrifice_fodder"}:
            continue
        cons_w = target_vec.consumes.get(ev, 0.0)
        if cons_w <= 0.0:
            continue
        is_innate = ev in cand_vec.innate_produces
        if is_innate:
            if suppress_innate_redirect_nonbo and ev == "artifact_cast":
                continue
            if not (ev.startswith("tribal:") or ev == "legendary_historic_matters" or (is_commander and ev in {"artifact_cast", "creature_cast", "enchantment_cast", "instant_sorcery_cast", "land_etb"})):
                continue
        ew = _event_weight(ev)
        if ev == "creature_dies" and death_doubled:
            ew *= 1.8
        # Only boost historic artifacts/sagas when target actually says "historic"
        if ev == "legendary_historic_matters" and is_innate:
            cand_is_leg = "legendary" in (cand_vec.type_line or "").lower()
            if not cand_is_leg and "historic" not in (target_vec.oracle_text or "").lower():
                continue
        edge_score = prod_w * cons_w * ew * (0.45 if is_innate and ev not in {"legendary_historic_matters"} and not ev.startswith("tribal:") else 1.0)
        fwd_edges.append((ev, edge_score))
        if not is_innate:
            fwd_non_innate.add(ev)

    # Backward: target PRODUCES e -> cand CONSUMES e
    for ev, prod_w in target_vec.produces.items():
        if suppress_sac_loop and ev in {"sacrifice_outlet", "sacrifice_fodder"}:
            continue
        cons_w = cand_vec.consumes.get(ev, 0.0)
        if cons_w <= 0.0:
            continue
        # Do not grant creature-token-only payoff edges (Impact Tremors, Skullclamp, Warleader's Call)
        # to non-creature artifact-token producers (Treasure, Clue, Food, Blood, Rock).
        if ev == "token_created" and not _CREATURE_TOKEN_PRODUCER_RE.search(target_vec.oracle_text):
            if (
                "creature_etb" in cand_vec.consumes
                or "equipped creature dies" in cand_vec.oracle_text
                or "creatures you control get +" in cand_vec.oracle_text
            ):
                continue
        is_innate = ev in target_vec.innate_produces
        if is_innate:
            if not (ev.startswith("tribal:") or ev == "legendary_historic_matters"):
                continue
        if ev == "legendary_historic_matters" and is_innate:
            target_is_leg = "legendary" in (target_vec.type_line or "").lower()
            if not target_is_leg and "historic" not in (cand_vec.oracle_text or "").lower():
                continue
        ew = _event_weight(ev)
        if ev == "creature_dies" and death_doubled:
            ew *= 1.8
        edge_score = prod_w * cons_w * ew
        bwd_edges.append((ev, edge_score))
        if not is_innate:
            bwd_non_innate.add(ev)

    if not fwd_edges and not bwd_edges:
        return (0.0, [], [], False, [])

    fwd_edges.sort(key=lambda item: item[1], reverse=True)
    bwd_edges.sort(key=lambda item: item[1], reverse=True)

    is_closed_loop = bool(
        fwd_non_innate and bwd_non_innate and any(f != b for f in fwd_non_innate for b in bwd_non_innate)
    )
    loop_mult = 1.65 if (is_closed_loop and cand_vec.is_repeatable and target_vec.is_repeatable) else (1.25 if is_closed_loop else 1.0)
    cmd_mult = 2.5 if is_commander else 1.0

    raw_sum = sum(w for _, w in fwd_edges) + sum(w for _, w in bwd_edges)
    score = raw_sum * loop_mult * cmd_mult * 8.0

    notes: list[str] = []
    if is_commander:
        best_fwd_w = fwd_edges[0][1] if fwd_edges else -1.0
        best_bwd_w = bwd_edges[0][1] if bwd_edges else -1.0
        if best_fwd_w >= best_bwd_w and fwd_edges:
            top_ev = fwd_edges[0][0]
            if top_ev == "own_spell_redirected":
                notes.append(f"Redirects your cast spell into library/graveyard for {target_vec.name}")
            else:
                notes.append(f"Feeds {target_vec.name}'s {_event_label(top_ev)} trigger")
        elif bwd_edges:
            top_ev = bwd_edges[0][0]
            notes.append(f"Pays off {target_vec.name}'s {_event_label(top_ev)} output")

    return (score, fwd_edges, bwd_edges, is_closed_loop, notes)


def _format_marginal_reason(
    cand_vec: CardVector,
    cmd_vec: CardVector,
    top_cmd_ev: tuple[str, str] | None,
    top_deck_ev: tuple[str, str, int] | None,
    role: str,
    death_doubled: bool,
    has_mech_signal: bool,
) -> str:
    """Build a crisp, deterministic explanation for why a card was picked."""
    parts: list[str] = []
    if top_cmd_ev:
        direction, ev = top_cmd_ev
        lbl = _event_label(ev)
        if ev == "own_spell_redirected":
            parts.append(f"Redirects your cast spell for {cmd_vec.name}")
        elif direction == "fwd":
            parts.append(f"Feeds {cmd_vec.name}'s {lbl} plan")
        else:
            suffix = " (doubled)" if (ev == "creature_dies" and death_doubled) else ""
            parts.append(f"Pays off {cmd_vec.name}'s {lbl}{suffix}")
    if top_deck_ev:
        direction, ev, cnt = top_deck_ev
        lbl = _event_label(ev)
        if direction == "bwd":
            suffix = f", doubled by {cmd_vec.name}" if (ev == "creature_dies" and death_doubled) else ""
            parts.append(f"pays off {cnt} {lbl} producer{'s' if cnt != 1 else ''} in this deck{suffix}")
        else:
            parts.append(f"feeds {cnt} {lbl} consumer{'s' if cnt != 1 else ''} in this deck")
    if parts:
        text = "; ".join(parts)
        return text[0].upper() + text[1:]
    if has_mech_signal:
        return f"On-archetype {role} pick matching {cmd_vec.name}'s plan"
    cmc_str = int(cand_vec.cmc) if float(cand_vec.cmc).is_integer() else round(float(cand_vec.cmc), 1)
    return f"Curve-efficient {cmc_str} CMC {role} slot (standalone role card)"


def compute_marginal_graph_gain(
    cand_vec: CardVector | None,
    cmd_vec: CardVector | None,
    deck_produces: dict[str, float] | None,
    deck_consumes: dict[str, float] | None,
    role: str = "synergy",
    has_mech_signal: bool = False,
    redundancy_weight: float = 0.55,
    orphan_penalty: float = 120.0,
    apply_orphan_penalty: bool = True,
    deck_prod_counts: dict[str, int] | None = None,
    deck_cons_counts: dict[str, int] | None = None,
    cmd_edge_result: tuple[float, list[tuple[str, float]], list[tuple[str, float]], bool, list[str]] | None = None,
    compute_reason: bool = True,
    core_events: set[str] | None = None,
) -> dict[str, Any]:
    """Score a candidate's marginal graph gain against commander + currently selected deck."""
    if cand_vec is None or cmd_vec is None:
        return {
            "marginal_score": 0.0,
            "cmd_score": 0.0,
            "deck_score": 0.0,
            "redundancy_drag": 0.0,
            "orphan_drag": 0.0,
            "has_cmd_edge": False,
            "has_deck_edge": False,
            "is_closed_loop": False,
            "is_orphan": True,
            "matched_events": [],
            "reason": "",
        }
    deck_produces = deck_produces or {}
    deck_consumes = deck_consumes or {}

    if cmd_edge_result is None:
        cmd_score, cmd_fwd, cmd_bwd, cmd_loop, _ = evaluate_directed_edges(cand_vec, cmd_vec, is_commander=True)
    else:
        cmd_score, cmd_fwd, cmd_bwd, cmd_loop, _ = cmd_edge_result
    death_doubled = "death_trigger_double" in cmd_vec.produces

    top_cmd_ev: tuple[str, str] | None = None
    if cmd_fwd or cmd_bwd:
        best_fwd = cmd_fwd[0] if cmd_fwd else ("", -1.0)
        best_bwd = cmd_bwd[0] if cmd_bwd else ("", -1.0)
        top_cmd_ev = ("fwd", best_fwd[0]) if best_fwd[1] >= best_bwd[1] else ("bwd", best_bwd[0])

    # Deck-level marginal edge gain (concave log1p scaling rewards balanced producer/consumer ecosystems)
    deck_gain = 0.0
    matched_events: dict[str, float] = {}
    top_deck_ev: tuple[str, str, int] | None = None
    top_deck_gain = 0.0
    has_deck_edge = False

    # Candidate CONSUMES event e that deck PRODUCES
    for ev, cons_w in cand_vec.consumes.items():
        if ev == "mana_ramp":
            continue
        supply = deck_produces.get(ev, 0.0)
        if supply <= 0.0:
            continue
        ew = _event_weight(ev)
        if ev == "creature_dies" and death_doubled:
            ew *= 1.5
        # Balanced bonus when consumers are rarer than producers (stronger once heavily imbalanced)
        demand = deck_consumes.get(ev, 0.0)
        if supply > demand + 3.0:
            scarcity_mult = 1.6
        elif supply > demand + 1.0:
            scarcity_mult = 1.25
        elif demand > supply + 3.0:
            scarcity_mult = 0.85
        else:
            scarcity_mult = 1.0
        g = cons_w * math.log1p(supply) * ew * scarcity_mult * 4.5
        deck_gain += g
        matched_events[ev] = matched_events.get(ev, 0.0) + g
        has_deck_edge = True
        if g > top_deck_gain:
            top_deck_gain = g
            exact_cnt = deck_prod_counts.get(ev, 0) if deck_prod_counts is not None else int(round(supply))
            top_deck_ev = ("bwd", ev, max(1, exact_cnt))

    # Candidate PRODUCES event e that deck CONSUMES (excluding generic innate type-lines except tribal)
    for ev, prod_w in cand_vec.produces.items():
        if ev == "mana_ramp":
            continue
        if ev in cand_vec.innate_produces and not ev.startswith("tribal:"):
            continue
        demand = deck_consumes.get(ev, 0.0)
        if demand <= 0.0:
            continue
        ew = _event_weight(ev)
        if ev == "creature_dies" and death_doubled:
            ew *= 1.5
        supply = deck_produces.get(ev, 0.0)
        scarcity_mult = 1.25 if demand > supply + 1.0 else (0.85 if supply > demand + 3.0 else 1.0)
        g = prod_w * math.log1p(demand) * ew * scarcity_mult * 4.0
        deck_gain += g
        matched_events[ev] = matched_events.get(ev, 0.0) + g
        has_deck_edge = True
        if g > top_deck_gain:
            top_deck_gain = g
            exact_cnt = deck_cons_counts.get(ev, 0) if deck_cons_counts is not None else int(round(demand))
            top_deck_ev = ("fwd", ev, max(1, exact_cnt))

    # Redundancy penalty: gently discourages oversaturating a single non-tribal, non-core event
    if core_events is None:
        core_events = set(cmd_vec.consumes.keys()) | (set(cmd_vec.produces.keys()) - cmd_vec.innate_produces)
    base_drag = 0.0
    extra_drag = 0.0
    red_scale = (redundancy_weight / 0.55) if redundancy_weight > 0.0 else 0.0
    is_secondary_lg_cmd = (
        "life_gain" not in cmd_vec.consumes
        and has_triggered_lifegain_output(cmd_vec)
    )
    for ev, prod_w in cand_vec.produces.items():
        if ev in cand_vec.innate_produces or ev == "mana_ramp" or ev.startswith("tribal:"):
            continue
        sat = deck_produces.get(ev, 0.0)
        if ev == "commander_damage_death":
            if sat > 4.5:
                extra_drag += min(1.5, prod_w) * (sat - 4.5) * 12.0 * red_scale
        elif ev == "combat_damage_to_player":
            if sat > 5.0:
                extra_drag += min(1.5, prod_w) * (sat - 5.0) * 10.0 * red_scale
        elif ev == "topdeck_library_manip":
            if sat > 6.5:
                extra_drag += min(1.5, prod_w) * (sat - 6.5) * 8.0 * red_scale
        else:
            thresh = 14.0 if ev in core_events else 8.0
            if sat > thresh:
                base_drag += min(1.0, prod_w) * (sat - thresh) * redundancy_weight
    for ev, cons_w in cand_vec.consumes.items():
        if ev == "mana_ramp" or ev.startswith("tribal:"):
            continue
        sat = deck_consumes.get(ev, 0.0)
        if ev == "life_gain" and is_secondary_lg_cmd:
            if sat > 2.5:
                extra_drag += min(1.5, cons_w) * (sat - 2.5) * 18.0 * red_scale
        else:
            thresh = 14.0 if ev in core_events else 8.0
            if sat > thresh:
                base_drag += min(1.0, cons_w) * (sat - thresh) * redundancy_weight
    redundancy_drag = min(18.0, base_drag) + min(95.0, extra_drag)

    # Cap deck_gain so commander-directed plan always stays primary over generic deck echo
    deck_gain = min(90.0, deck_gain)
    has_cmd_edge = bool(cmd_fwd or cmd_bwd)
    is_connected = has_cmd_edge or has_deck_edge or has_mech_signal
    orphan_drag = orphan_penalty if (apply_orphan_penalty and role == "synergy" and not is_connected) else 0.0

    if compute_reason:
        # Keep top 3 matched event IDs for lightweight explainability
        top_events = [
            ev for ev, _ in sorted(
                {**{ev: v for ev, v in matched_events.items()},
                 **({top_cmd_ev[1]: 999.0} if top_cmd_ev else {})}.items(),
                key=lambda item: item[1],
                reverse=True,
            )[:3]
        ]
        reason = _format_marginal_reason(
            cand_vec=cand_vec,
            cmd_vec=cmd_vec,
            top_cmd_ev=top_cmd_ev,
            top_deck_ev=top_deck_ev,
            role=role,
            death_doubled=death_doubled,
            has_mech_signal=has_mech_signal,
        )
    else:
        top_events = []
        reason = ""

    return {
        "marginal_score": round(cmd_score + deck_gain - redundancy_drag - orphan_drag, 4),
        "cmd_score": round(cmd_score, 4),
        "deck_score": round(deck_gain, 4),
        "redundancy_drag": round(redundancy_drag, 4),
        "orphan_drag": round(orphan_drag, 4),
        "has_cmd_edge": has_cmd_edge,
        "has_deck_edge": has_deck_edge,
        "is_closed_loop": cmd_loop,
        "is_orphan": not is_connected,
        "matched_events": top_events,
        "reason": reason,
    }


def _primary_plan_events(cmd_vec: CardVector, detected_archetypes: set[str] | None = None) -> set[str]:
    """Identify the commander's primary mechanical plan events for plan-coherence scoring."""
    plan: set[str] = set()
    for ev in cmd_vec.produces:
        if ev not in cmd_vec.innate_produces and ev != "mana_ramp":
            plan.add(ev)
    for ev in cmd_vec.consumes:
        if ev != "mana_ramp":
            plan.add(ev)
    if "death_trigger_double" in plan:
        plan.add("creature_dies")
    if "own_spell_redirected" in plan:
        plan.add("artifact_cast")
    if "proliferate" in plan:
        plan.add("counter_placed")
    # Pull tribal:<tribe> only when tribal archetype is active (avoiding human/wizard noise)
    if detected_archetypes:
        for arch in detected_archetypes:
            if arch.startswith("tribal:"):
                plan.add(arch)
    return plan


def compute_plan_coherence(
    commander: dict[str, Any] | None,
    categorized_or_cards: dict[str, list[dict[str, Any]]] | list[dict[str, Any]] | None,
    detected_archetypes: set[str] | list[str] | None = None,
    vec_cache: dict[str, CardVector] | None = None,
    partner_commanders: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute deck-wide Plan Coherence % and orphan list using the producer/consumer graph.

    A nonland card is:
      - directly connected: has >=1 directed produce/consume edge with a commander (or shares a non-innate plan event complement)
      - plan-connected (2-hop): directly connected OR has >=1 real directed edge with a directly connected card
      - orphan: zero real directed produce/consume edges to the commander's primary plan
    """
    if not commander:
        return {
            "coherence_pct": 0.0,
            "coherence_status": "normal",
            "is_generic_commander": False,
            "direct_commander_edges_pct": 0.0,
            "connected_count": 0,
            "nonland_count": 0,
            "orphan_count": 0,
            "orphans": [],
            "synergy_coherence_pct": 0.0,
            "synergy_orphan_count": 0,
            "synergy_orphans": [],
            "primary_plan_events": [],
            "event_balance": {},
        }

    def _get_cached_vec(card_obj: dict[str, Any]) -> CardVector:
        if vec_cache is not None:
            nl_k = str(card_obj.get("name") or "").strip().lower()
            v = vec_cache.get(nl_k)
            if v is not None:
                return v
            v = compile_card_vector(card_obj)
            if nl_k:
                vec_cache[nl_k] = v
            return v
        return compile_card_vector(card_obj)

    all_cmd_objs = [commander] + [p for p in (partner_commanders or []) if p and str(p.get("name") or "").strip().lower() != str(commander.get("name") or "").strip().lower()]
    cmd_names_lc = {str(c.get("name") or "").strip().lower() for c in all_cmd_objs if c.get("name")}
    cmd_vecs = [_get_cached_vec(c) for c in all_cmd_objs]
    arch_set = set(detected_archetypes) if detected_archetypes else set()
    primary_events: set[str] = set()
    for cv in cmd_vecs:
        primary_events.update(_primary_plan_events(cv, arch_set))
        if not detected_archetypes:
            for ev in cv.consumes:
                if ev.startswith("tribal:"):
                    primary_events.add(ev)

    # Collect unique nonland cards & track synergy-slot subset
    nonlands: list[tuple[str, dict[str, Any], CardVector]] = []
    seen_nonlands: set[str] = set()
    if isinstance(categorized_or_cards, dict):
        for role, cards in categorized_or_cards.items():
            if role in {"commander", "lands"}:
                continue
            for c in (cards or []):
                if not c:
                    continue
                tl = (c.get("type_line") or "").lower()
                c_nl = str(c.get("name") or "").strip().lower()
                if "land" in tl or c_nl in cmd_names_lc or (c_nl and c_nl in seen_nonlands):
                    continue
                if c_nl:
                    seen_nonlands.add(c_nl)
                nonlands.append((role, c, _get_cached_vec(c)))
    else:
        for c in (categorized_or_cards or []):
            if not c:
                continue
            tl = (c.get("type_line") or "").lower()
            c_nl = str(c.get("name") or "").strip().lower()
            if "land" in tl or c_nl in cmd_names_lc or (c_nl and c_nl in seen_nonlands):
                continue
            if c_nl:
                seen_nonlands.add(c_nl)
            nonlands.append(("mainboard", c, _get_cached_vec(c)))

    if not nonlands:
        return {
            "coherence_pct": 0.0,
            "coherence_status": "normal",
            "is_generic_commander": False,
            "direct_commander_edges_pct": 0.0,
            "connected_count": 0,
            "nonland_count": 0,
            "orphan_count": 0,
            "orphans": [],
            "synergy_coherence_pct": 0.0,
            "synergy_orphan_count": 0,
            "synergy_orphans": [],
            "primary_plan_events": sorted(primary_events),
            "event_balance": {},
        }

    # Hop 1: Direct edges to any commander's real produces/consumes (or explicit tribal/plan match)
    direct_idx: set[int] = set()
    direct_prod_evs: set[str] = set()
    direct_cons_evs: set[str] = set()
    for i, (_, _, cvec) in enumerate(nonlands):
        is_direct = False
        for cv in cmd_vecs:
            score, fwd, bwd, _, _ = evaluate_directed_edges(cvec, cv, is_commander=True)
            if score > 0.0 and (fwd or bwd):
                is_direct = True
                break
        if not is_direct and any(ev.startswith("tribal:") and ev in cvec.produces for ev in primary_events):
            is_direct = True
        if is_direct:
            direct_idx.add(i)
            for ev in cvec.produces:
                if ev not in cvec.innate_produces or ev.startswith("tribal:"):
                    direct_prod_evs.add(ev)
            for ev in cvec.consumes:
                direct_cons_evs.add(ev)

    # Hop 2: O(N * E) inverted event index lookup against directly-connected plan cards
    connected_idx: set[int] = set(direct_idx)
    for i, (_, _, cvec) in enumerate(nonlands):
        if i in connected_idx:
            continue
        if any(ev in direct_prod_evs for ev in cvec.consumes):
            connected_idx.add(i)
            continue
        if any((ev not in cvec.innate_produces or ev.startswith("tribal:")) and ev in direct_cons_evs for ev in cvec.produces):
            connected_idx.add(i)

    orphans: list[str] = []
    synergy_total = 0
    synergy_orphans: list[str] = []
    for i, (role, card, _) in enumerate(nonlands):
        c_display_name = str(card.get("name") or "")
        if role == "synergy":
            synergy_total += 1
        if i not in connected_idx:
            orphans.append(c_display_name)
            if role == "synergy":
                synergy_orphans.append(c_display_name)

    # Producer/consumer event balance across commander(s) + nonlands
    prod_counts: dict[str, int] = {}
    cons_counts: dict[str, int] = {}
    for v in cmd_vecs + [cv for _, _, cv in nonlands]:
        for ev in v.produces:
            if ev in v.innate_produces or ev == "mana_ramp":
                continue
            prod_counts[ev] = prod_counts.get(ev, 0) + 1
        for ev in v.consumes:
            if ev == "mana_ramp":
                continue
            cons_counts[ev] = cons_counts.get(ev, 0) + 1

    active_evs = sorted(
        set(prod_counts.keys()) | set(cons_counts.keys()),
        key=lambda e: prod_counts.get(e, 0) + cons_counts.get(e, 0),
        reverse=True,
    )[:12]
    event_balance = {
        e: {"producers": prod_counts.get(e, 0), "consumers": cons_counts.get(e, 0)}
        for e in active_evs
    }

    total_n = len(nonlands)
    conn_n = len(connected_idx)
    direct_n = len(direct_idx)
    # Classify commander plan status so vanilla / zero-event commanders don't look like broken 0.0% builds
    cmd_has_text = any(bool(str(c.get("oracle_text") or "").strip()) for c in all_cmd_objs)
    cmd_has_events = any(
        bool(set(cv.produces.keys()) - cv.innate_produces) or bool(cv.consumes)
        for cv in cmd_vecs
    )
    if not cmd_has_text:
        coherence_status = "vanilla_generic"
        is_generic_cmd = True
    elif not cmd_has_events:
        coherence_status = "unmodeled_commander"
        is_generic_cmd = True
    else:
        coherence_status = "normal"
        is_generic_cmd = False
    return {
        "coherence_pct": round(100.0 * conn_n / total_n, 1),
        "coherence_status": coherence_status,
        "is_generic_commander": is_generic_cmd,
        "direct_commander_edges_pct": round(100.0 * direct_n / total_n, 1),
        "connected_count": conn_n,
        "nonland_count": total_n,
        "orphan_count": len(orphans),
        "orphans": orphans,
        "synergy_coherence_pct": round(100.0 * (synergy_total - len(synergy_orphans)) / synergy_total, 1) if synergy_total else 100.0,
        "synergy_orphan_count": len(synergy_orphans),
        "synergy_orphans": synergy_orphans,
        "primary_plan_events": sorted(primary_events),
        "event_balance": event_balance,
    }
