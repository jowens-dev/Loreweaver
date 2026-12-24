/**
 * Date-based featured episode selector using America/New_York calendar dates.
 * Flips cleanly at 00:00 EST/EDT on each episode's releaseDate (YYYY-MM-DD).
 */

export function getNewYorkDateString(date = new Date()) {
  const safeDate = date instanceof Date && !Number.isNaN(date.getTime()) ? date : new Date();
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(safeDate);
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${map.year}-${map.month}-${map.day}`;
}

export function getFeaturedDeck(decks, now = new Date()) {
  if (!Array.isArray(decks) || decks.length === 0) return null;
  const todayNY = getNewYorkDateString(now);
  const released = decks.filter(
    (d) => typeof d?.releaseDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d.releaseDate) && d.releaseDate <= todayNY
  );
  if (released.length === 0) return decks[0];
  return [...released].sort((a, b) => b.releaseDate.localeCompare(a.releaseDate))[0];
}
