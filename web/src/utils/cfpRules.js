// Official Commander Brackets Beta Update — Dec 14, 2026 Game Changers List (59 cards, 5 categories)
export const PERMANENT_FAST_MANA = new Set([
  "ancient tomb",
  "chrome mox",
  "gaea's cradle",
  "gemstone caverns",
  "grim monolith",
  "lion's eye diamond",
  "mana vault",
  "mishra's workshop",
  "mox amber",
  "mox diamond",
  "mox opal",
  "serra's sanctum"
]);

export const GAME_CHANGERS = new Set([
  // Disruption (17)
  "aura shards", "braids, cabal minion", "cyclonic rift", "drannith magistrate",
  "farewell", "fierce guardianship", "force of will", "glacial chasm",
  "grand arbiter augustin iv", "humility", "narset, parter of veils",
  "notion thief", "opposition agent", "orcish bowmasters",
  "teferi's protection", "tergrid, god of fright", "the tabernacle at pendrell vale",
  // Tutors (15)
  "crop rotation", "demonic consultation", "demonic tutor", "enlightened tutor",
  "entomb", "gamble", "gifts ungiven", "imperial seal", "intuition",
  "mystical tutor", "natural order", "survival of the fittest", "tainted pact",
  "vampiric tutor", "worldly tutor",
  // Resource Advantage (11)
  "bolas's citadel", "field of the dead", "griselbrand", "jeska's will",
  "mana drain", "necropotence", "rhystic study", "seedborn muse",
  "smothering tithe", "sylvan primordial", "the one ring",
  // Permanent Fast Mana (12) — Sol Ring excluded
  ...PERMANENT_FAST_MANA,
  // Combo Pieces (4)
  "ad nauseam", "displacer kitten", "thassa's oracle", "underworld breach"
]);

// Mass Land Denial (hindering 4+ lands per player without replacement; barred B1-B4)
const LAND_DENIAL_NAMES = new Set([
  "armageddon", "ravages of war", "cataclysm", "obliterate", "jokulhaups",
  "decree of annihilation", "ruination", "sunder", "fall of the thran",
  "winter orb", "static orb", "stasis", "winter moon", "blood moon",
  "magus of the moon", "back to basics", "hokori, dust drinker",
  "rising waters", "mana vortex", "devastation", "keldon firebombers",
  "global ruin", "worldslayer", "apocalypse", "wildfire",
  "destructive force", "thoughts of ruin", "contamination"
]);

// Mass Land Denial oracle regex
const LAND_DENIAL_REGEX = /(destroy|exile|sacrifices?|return) all (creatures and (all )?)?(nonbasic )?lands|lands don't untap|nonbasic lands are (swamps|mountains|plains|forests|islands|wastes)/i;

// Non-land tutor oracle regex (informational only; tutor-count gates removed Oct 2025)
const TUTOR_REGEX = /search your library for a (card|creature|artifact|enchantment|instant|sorcery|planeswalker)/i;

// Extra turn oracle regex
const EXTRA_TURN_REGEX = /\btakes?\s+(an|two|three|four|five|\d+|additional)\s+extra\s+turns?\b/i;

const gcKey = (name) => {
  const s = (name || "").toLowerCase().trim();
  const idx = s.indexOf(" // ");
  return idx >= 0 ? s.slice(0, idx).trim() : s;
};

export const isGameChanger = (name) => {
  if (!name) return false;
  return GAME_CHANGERS.has(gcKey(name));
};

export const isPermanentFastMana = (name) => {
  if (!name) return false;
  return PERMANENT_FAST_MANA.has(gcKey(name));
};

export const isMassLandDenial = (card) => {
  if (!card) return false;
  const name = gcKey(card.name || "");
  if (LAND_DENIAL_NAMES.has(name)) return true;
  const text = card.oracle_text || "";
  return LAND_DENIAL_REGEX.test(text);
};

export const isTutor = (card) => {
  if (!card) return false;
  const text = card.oracle_text || "";
  return TUTOR_REGEX.test(text);
};

export const isExtraTurn = (card) => {
  if (!card) return false;
  const text = card.oracle_text || "";
  return EXTRA_TURN_REGEX.test(text);
};
