"""Mana Pool Pricing Engine & Logarithmic Budget Friction for Loreweaver.

Provides:
- Asymmetric logarithmic cost penalty: Penalty(P) = [ln(e + P)]^beta (beta ≈ 2.1)
- Obscurity / Spice bonus: up to 2.0x multiplier for underplayed cards (rank > 500)
- Sentinel pricing ($999.00) for unpriced/null cards to prevent budget evasion
- SQLite price caching in card_prices table
- Mana Pool affiliate URL and slug generation (ref=loreweaver&ref_meta=source:loreweaver_swap)
- Scryfall/Mana Pool bulk singles pricing pipeline
"""

from __future__ import annotations

import gzip
import json
import math
import re
import sqlite3
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_SENTINEL_PRICE = 999.00
DEFAULT_BETA = 2.1
DEFAULT_MANAPOOL_REF = "loreweaver"

# Deterministic seed pricing for key format staples & test baseline
SEED_PRICES: dict[str, float] = {
    # High-dollar format staples ($25 - $100+)
    "rhystic study": 42.50,
    "demonic tutor": 45.00,
    "cyclonic rift": 38.00,
    "vampiric tutor": 40.00,
    "mana crypt": 180.00,
    "dockside extortionist": 75.00,
    "fierce guardianship": 48.00,
    "force of will": 65.00,
    "smothering tithe": 22.00,
    "the one ring": 95.00,
    "esika, god of the tree": 14.50,
    "craterhoof behemoth": 35.00,
    "doubling season": 45.00,
    "parallel lives": 32.00,
    "anointed procession": 48.00,
    "the chain veil": 18.00,
    "oath of teferi": 4.50,
    "vorinclex, monstrous raider": 38.00,
    "toxic deluge": 12.00,
    "supreme verdict": 4.00,
    "damnation": 16.00,

    # Moderate staples ($3 - $10)
    "heroic intervention": 8.50,
    "lightning greaves": 6.50,
    "swiftfoot boots": 2.50,
    "skullclamp": 6.00,
    "blood artist": 2.50,
    "zulaport cutthroat": 1.25,
    "dina, soul steeper": 0.75,
    "belbe, corrupted observer": 1.50,
    "sol ring": 1.25,
    "arcane signet": 0.85,
    "fellwar stone": 0.95,
    "thought vessel": 1.50,
    "mind stone": 0.35,
    "commander's sphere": 0.25,
    "wayfarer's bauble": 0.45,
    "rampant growth": 0.35,
    "cultivate": 0.45,
    "kodama's reach": 0.45,
    "farseek": 1.20,
    "sakura-tribe elder": 0.75,

    # Budget high-synergy "Secret Tech" / underplayed gems ($0.15 - $0.75)
    "nadier's nightblade": 0.35,
    "essence warden": 0.65,
    "prosperous innkeeper": 0.45,
    "creeping bloodsucker": 0.30,
    "syr konrad, the grim": 0.65,
    "marionette apprentice": 0.45,
    "night market lookout": 0.20,
    "vitor, thorn of the dusk rose": 3.50,
    "starscape cleric": 0.25,
    "valley rotcaller": 0.35,
    "throne of the god-pharaoh": 3.80,
    "bastion of remembrance": 0.95,
    "mirkwood bats": 0.45,
    "spiteful prankster": 0.25,
    "morbid opportunist": 0.35,
    "falkenrath noble": 0.25,
    "vindictive vampire": 0.25,
    "poison-tip archer": 0.45,
    "grim guardian": 0.30,
    "cruel celebrant": 0.75,
    "corpse knight": 0.35,
    "bloodletter of aclazotz": 16.00,
}


def to_manapool_slug(name: str) -> str:
    """Convert card name to canonical Mana Pool URL slug.

    Examples:
        'Sol Ring' -> 'sol-ring'
        'Dina, Soul Steeper' -> 'dina-soul-steeper'
        'Nadier\'s Nightblade' -> 'nadiers-nightblade'
        'Lim-Dûl\'s Vault' -> 'lim-duls-vault'
        'Æther Vial' -> 'aether-vial'
    """
    if not name:
        return ""
    # Expand Latin ligatures before ascii stripping
    expanded = name.replace("Æ", "Ae").replace("æ", "ae").replace("Œ", "Oe").replace("œ", "oe")
    # Normalize unicode accents
    norm = unicodedata.normalize("NFKD", expanded).encode("ascii", "ignore").decode("utf-8")
    # Strip apostrophes, quotes, punctuation
    cleaned = re.sub(r"['\",()!?.:]", "", norm)
    # Convert non-alphanumeric to hyphens
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", cleaned).strip("-").lower()
    return slug


def get_manapool_affiliate_url(
    card_name: str,
    ref: str = DEFAULT_MANAPOOL_REF,
    source: str = "loreweaver_swap"
) -> str:
    """Construct direct single-card Mana Pool affiliate URL."""
    slug = to_manapool_slug(card_name)
    if not slug:
        return f"https://manapool.com/?ref={ref}"
    return f"https://manapool.com/card/{slug}?ref={ref}&ref_meta=source:{source}"


def calculate_price_penalty(price: float | None, beta: float = DEFAULT_BETA) -> float:
    """Calculate steep asymmetric logarithmic drag penalty.

    Formula: Penalty(P) = [ln(e + P)]^beta
    If card lacks price (null/<=0), assign sentinel price ($999.00) so unpriced
    cards never register as free $0.00 budget picks.
    """
    effective_p = float(price) if (price is not None and price > 0.0) else DEFAULT_SENTINEL_PRICE
    return math.pow(math.log(math.e + effective_p), beta)


def calculate_spice_bonus(edhrec_rank: int | None) -> float:
    """Calculate obscurity / secret-tech multiplier based on EDHREC rank.

    - Generic top-500 staples receive a flat 1.0x (no bonus).
    - Underplayed cards (rank > 500) receive up to a 2.0x multiplier.
    - Capped at 2.0x for rank >= 10,000.
    """
    if edhrec_rank is None or edhrec_rank <= 500:
        return 1.0
    return 1.0 + min(1.0, max(0.0, (edhrec_rank - 500) / 9500.0))


def calculate_composite_score(
    synergy_score: float,
    price: float | None,
    edhrec_rank: int | None,
    beta: float = DEFAULT_BETA
) -> float:
    """Calculate Final Composite Score.

    FinalScore(c) = (SynergyScore(c) * SpiceBonus(c)) / PricePenalty(P_c)
    """
    penalty = calculate_price_penalty(price, beta=beta)
    spice = calculate_spice_bonus(edhrec_rank)
    return (float(synergy_score) * spice) / penalty


def init_price_table(conn: sqlite3.Connection) -> None:
    """Ensure the card_prices table exists in cards.db."""
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS card_prices (
            name_lower TEXT PRIMARY KEY,
            price_usd REAL NOT NULL,
            source TEXT DEFAULT 'seed',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()


def seed_default_prices(conn: sqlite3.Connection) -> None:
    """Populate default seed prices into SQLite cache if empty."""
    init_price_table(conn)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM card_prices")
    count = cursor.fetchone()[0]
    if count == 0:
        for name_lower, price in SEED_PRICES.items():
            cursor.execute(
                "INSERT OR REPLACE INTO card_prices (name_lower, price_usd, source) VALUES (?, ?, ?)",
                (name_lower, price, "seed")
            )
        conn.commit()


def _resolve_alias_lower(conn: sqlite3.Connection, name_lower: str) -> str | None:
    """Resolve a card alias (e.g., DFC front face) to its canonical lowercase name."""
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT canonical_name_lower FROM card_aliases WHERE alias_lower = ?",
            (name_lower,)
        )
        row = cursor.fetchone()
        if row and row[0]:
            return str(row[0]).strip().lower()
    except Exception:
        pass
    return None


def get_card_price(
    conn: sqlite3.Connection | None,
    card_name: str,
    fallback_to_seed: bool = True
) -> float:
    """Retrieve lowest USD paper price for a card. Returns sentinel $999.00 if unpriced."""
    if not card_name:
        return DEFAULT_SENTINEL_PRICE

    nl = card_name.strip().lower()

    # 1. Check SQLite database if connection provided (with alias resolution for DFC front faces)
    if conn is not None:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT price_usd FROM card_prices WHERE name_lower = ?", (nl,))
            row = cursor.fetchone()
            if row and row[0] is not None and float(row[0]) > 0.0:
                return float(row[0])
            canonical = _resolve_alias_lower(conn, nl)
            if canonical and canonical != nl:
                cursor.execute("SELECT price_usd FROM card_prices WHERE name_lower = ?", (canonical,))
                row = cursor.fetchone()
                if row and row[0] is not None and float(row[0]) > 0.0:
                    return float(row[0])
        except Exception:
            pass

    # 2. Check in-memory seed dictionary (direct or resolved alias)
    if fallback_to_seed:
        if nl in SEED_PRICES:
            return SEED_PRICES[nl]
        if conn is not None:
            canonical = _resolve_alias_lower(conn, nl)
            if canonical and canonical in SEED_PRICES:
                return SEED_PRICES[canonical]

    # 3. Default to sentinel price
    return DEFAULT_SENTINEL_PRICE


def get_bulk_prices(
    conn: sqlite3.Connection | None,
    card_names: list[str]
) -> dict[str, float]:
    """Retrieve prices for a list of card names (resolving DFC front-face aliases)."""
    results: dict[str, float] = {}
    if not card_names:
        return results

    clean_names = [n.strip() for n in card_names if n and n.strip()]
    # Preserve all original casings that map to the same lowercase name
    lower_to_originals: dict[str, list[str]] = {}
    for n in clean_names:
        lower_to_originals.setdefault(n.lower(), []).append(n)

    if conn is not None:
        try:
            keys = list(lower_to_originals.keys())
            cursor = conn.cursor()
            # Chunk IN clauses safely under SQLite variable limits
            found_lower: dict[str, float] = {}
            for i in range(0, len(keys), 500):
                chunk = keys[i:i + 500]
                placeholders = ",".join("?" * len(chunk))
                cursor.execute(
                    f"SELECT name_lower, price_usd FROM card_prices WHERE name_lower IN ({placeholders})",
                    chunk
                )
                for row in cursor.fetchall():
                    if row[1] is not None and float(row[1]) > 0.0:
                        found_lower[row[0]] = float(row[1])

            missing_keys = [k for k in keys if k not in found_lower]
            if missing_keys:
                alias_map: dict[str, str] = {}
                for i in range(0, len(missing_keys), 500):
                    chunk = missing_keys[i:i + 500]
                    placeholders = ",".join("?" * len(chunk))
                    try:
                        cursor.execute(
                            f"SELECT alias_lower, canonical_name_lower FROM card_aliases WHERE alias_lower IN ({placeholders})",
                            chunk
                        )
                        for row in cursor.fetchall():
                            if row[0] and row[1]:
                                alias_map[row[0]] = str(row[1]).strip().lower()
                    except Exception:
                        break
                if alias_map:
                    canon_keys = list(set(alias_map.values()))
                    canon_prices: dict[str, float] = {}
                    for i in range(0, len(canon_keys), 500):
                        chunk = canon_keys[i:i + 500]
                        placeholders = ",".join("?" * len(chunk))
                        cursor.execute(
                            f"SELECT name_lower, price_usd FROM card_prices WHERE name_lower IN ({placeholders})",
                            chunk
                        )
                        for row in cursor.fetchall():
                            if row[1] is not None and float(row[1]) > 0.0:
                                canon_prices[row[0]] = float(row[1])
                    for a_low, c_low in alias_map.items():
                        if c_low in canon_prices:
                            found_lower[a_low] = canon_prices[c_low]

            for nl, p_val in found_lower.items():
                for orig in lower_to_originals.get(nl, []):
                    results[orig] = p_val
        except Exception:
            pass

    # Fill missing from SEED_PRICES or sentinel
    for n in clean_names:
        if n not in results:
            nl = n.lower()
            results[n] = SEED_PRICES.get(nl, DEFAULT_SENTINEL_PRICE)

    return results


def fetch_and_cache_scryfall_batch(
    conn: sqlite3.Connection | None,
    card_names: list[str]
) -> dict[str, float]:
    """Fetch live market prices via Scryfall collection API in batches of up to 75 cards."""
    results: dict[str, float] = {}
    if not card_names:
        return results

    unique_names = list(dict.fromkeys(n.strip() for n in card_names if n and n.strip()))

    # Process in chunks of 75
    chunk_size = 75
    for i in range(0, len(unique_names), chunk_size):
        chunk = unique_names[i:i + chunk_size]
        payload = {"identifiers": [{"name": name} for name in chunk]}
        req = urllib.request.Request(
            "https://api.scryfall.com/cards/collection",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Loreweaver/2.0 (lore-weaver.app)"
            }
        )

        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                data = json.loads(res.read().decode("utf-8"))
                for card in data.get("data", []):
                    if not isinstance(card, dict):
                        continue
                    cname = card.get("name")
                    if not isinstance(cname, str) or not cname.strip():
                        continue
                    # Single-printing endpoint: never allow EUR-only fallback to clobber cached paper USD prices
                    price_val = _extract_paper_usd_price(card, allow_eur_fallback=False)

                    if price_val is not None and 0.0 < price_val < DEFAULT_SENTINEL_PRICE:
                        results[cname] = price_val
                        if conn is not None:
                            try:
                                cursor = conn.cursor()
                                cursor.execute(
                                    "INSERT OR REPLACE INTO card_prices (name_lower, price_usd, source) VALUES (?, ?, ?)",
                                    (cname.lower(), price_val, "scryfall")
                                )
                            except Exception:
                                pass
                if conn is not None:
                    try:
                        conn.commit()
                    except Exception:
                        pass
        except Exception:
            # On network timeout/error, fallback gracefully
            for name in chunk:
                results[name] = get_card_price(conn, name)

    return results


def _safe_lower_str(value: Any) -> str:
    return value.lower() if isinstance(value, str) else ""


def _is_tournament_paper_printing(card: dict[str, Any]) -> bool:
    """Reject digital-only, non-paper, tokens, memorabilia, art series, oversized, silver/gold-border, acorn, and playtest printings."""
    if not isinstance(card, dict):
        return False
    if card.get("digital"):
        return False
    games = card.get("games")
    if not isinstance(games, list) or "paper" not in {str(g).lower() for g in games}:
        return False
    layout = _safe_lower_str(card.get("layout"))
    set_type = _safe_lower_str(card.get("set_type"))
    if layout in {"token", "double_faced_token", "art_series", "emblem", "vanguard", "planar", "scheme"}:
        return False
    if set_type in {"token", "memorabilia", "funny", "alchemy"}:
        return False
    type_line = _safe_lower_str(card.get("type_line"))
    if "token" in type_line and layout not in {"transform", "modal_dfc", "split", "adventure"}:
        return False
    if card.get("oversized"):
        return False
    if _safe_lower_str(card.get("border_color")) in {"silver", "gold"}:
        return False
    if _safe_lower_str(card.get("security_stamp")) == "acorn":
        return False
    promo_types = card.get("promo_types") or []
    if isinstance(promo_types, list) and "playtest" in {str(p).lower() for p in promo_types}:
        return False
    return True


def _has_any_valid_paper_usd(card: dict[str, Any]) -> bool:
    """Return True if a tournament paper printing carries ANY finite positive USD price (even >= $999)."""
    if not _is_tournament_paper_printing(card):
        return False
    prices = card.get("prices")
    if not isinstance(prices, dict):
        return False
    for key in ("usd", "usd_foil", "usd_etched"):
        raw = prices.get(key)
        if raw is None or raw == "" or isinstance(raw, bool):
            continue
        try:
            val = float(raw)
            if math.isfinite(val) and val > 0.0:
                return True
        except (TypeError, ValueError):
            pass
    return False


def _extract_paper_usd_price(card: dict[str, Any], allow_eur_fallback: bool = False) -> float | None:
    """Extract lowest valid paper USD price (usd -> usd_foil -> usd_etched; never tix/zero/null/bool/NaN/inf).

    Rounds BEFORE checking 0.0 < val < DEFAULT_SENTINEL_PRICE so sub-cent strings like '0.004'
    never round down to 0.0 and '998.999' never rounds up to sentinel 999.0.
    EUR fallback (eur * 1.1) is disabled by default so obscure/recalled European or
    magazine printings (e.g. Summer Magic 'sum' eur=0.02, Salvat 'ps11'/'psal') never
    undercut real US paper USD prices. Callers should only consult EUR fallback when
    a card has zero valid paper USD printings (including >= $999) across its print history.
    """
    if not _is_tournament_paper_printing(card):
        return None
    prices = card.get("prices")
    if not isinstance(prices, dict):
        return None
    candidates: list[float] = []
    for key in ("usd", "usd_foil", "usd_etched"):
        raw = prices.get(key)
        if raw is None or raw == "" or isinstance(raw, bool):
            continue
        try:
            raw_val = float(raw)
            if not math.isfinite(raw_val) or raw_val <= 0.0:
                continue
            val = round(raw_val, 2)
            if 0.0 < val < DEFAULT_SENTINEL_PRICE:
                candidates.append(val)
        except (TypeError, ValueError):
            pass
    if candidates:
        return min(candidates)
    if allow_eur_fallback:
        # Never fall back to EUR on a printing that actually has a high (>= $999) real paper USD price
        if _has_any_valid_paper_usd(card):
            return None
        raw_eur = prices.get("eur")
        if raw_eur is not None and raw_eur != "" and not isinstance(raw_eur, bool):
            try:
                raw_val = float(raw_eur)
                if math.isfinite(raw_val) and raw_val > 0.0:
                    val = round(raw_val * 1.1, 2)
                    if 0.0 < val < DEFAULT_SENTINEL_PRICE:
                        return val
            except (TypeError, ValueError):
                pass
    return None


def fetch_cheapest_scryfall_price(card_name: str, timeout: int = 10) -> float | None:
    """Query Scryfall prints search for the cheapest legal paper USD printing of a card.

    Real paper USD prices (including >= $999 printings) always suppress EUR-only fallback.
    """
    if not card_name or not card_name.strip():
        return None
    q = urllib.parse.quote(f'!"{card_name.strip()}" game:paper')
    url = f"https://api.scryfall.com/cards/search?q={q}&unique=prints&order=usd&dir=asc"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Loreweaver/2.0 (lore-weaver.app)"
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8"))
            cheapest_usd: float | None = None
            cheapest_eur: float | None = None
            saw_any_usd = False
            for printing in data.get("data", []):
                if _has_any_valid_paper_usd(printing):
                    saw_any_usd = True
                p_usd = _extract_paper_usd_price(printing, allow_eur_fallback=False)
                if p_usd is not None and (cheapest_usd is None or p_usd < cheapest_usd):
                    cheapest_usd = p_usd
                elif not saw_any_usd and p_usd is None:
                    p_eur = _extract_paper_usd_price(printing, allow_eur_fallback=True)
                    if p_eur is not None and (cheapest_eur is None or p_eur < cheapest_eur):
                        cheapest_eur = p_eur
            if saw_any_usd:
                return cheapest_usd
            return cheapest_eur
    except Exception:
        return None


def refresh_cheapest_prices_from_bulk(
    conn: sqlite3.Connection,
    bulk_json_path: str | Path | None = None,
    timeout: int = 120
) -> int:
    """Compute cheapest paper USD printing per card from Scryfall default-cards bulk JSON and update card_prices."""
    init_price_table(conn)
    cursor = conn.cursor()
    valid_names = {row[0] for row in cursor.execute("SELECT name_lower FROM cards").fetchall()}
    alias_to_canon: dict[str, str] = {}
    try:
        for row in cursor.execute("SELECT alias_lower, canonical_name_lower FROM card_aliases").fetchall():
            if row[0] and row[1]:
                alias_to_canon[row[0]] = row[1]
    except Exception:
        pass

    def process_file(data_path: Path) -> tuple[dict[str, float], dict[str, float]]:
        min_usd_prices: dict[str, float] = {}
        min_eur_fallback: dict[str, float] = {}
        saw_any_usd_names: set[str] = set()

        def handle_card(card: dict[str, Any]) -> None:
            if not isinstance(card, dict):
                return
            if not _is_tournament_paper_printing(card):
                return
            raw_name_val = card.get("name")
            if not isinstance(raw_name_val, str):
                return
            raw_name = raw_name_val.strip().lower()
            if not raw_name:
                return

            target_key: str | None = None
            if raw_name in valid_names:
                target_key = raw_name
            elif raw_name in alias_to_canon and alias_to_canon[raw_name] in valid_names:
                target_key = alias_to_canon[raw_name]
            elif " // " in raw_name:
                front = raw_name.split(" // ", 1)[0].strip()
                if front in valid_names:
                    target_key = front
                elif front in alias_to_canon and alias_to_canon[front] in valid_names:
                    target_key = alias_to_canon[front]

            if target_key is None:
                return

            if _has_any_valid_paper_usd(card):
                saw_any_usd_names.add(target_key)
                p_usd = _extract_paper_usd_price(card, allow_eur_fallback=False)
                if p_usd is not None:
                    prev = min_usd_prices.get(target_key)
                    if prev is None or p_usd < prev:
                        min_usd_prices[target_key] = p_usd
            elif target_key not in saw_any_usd_names:
                p_eur = _extract_paper_usd_price(card, allow_eur_fallback=True)
                if p_eur is not None:
                    prev_e = min_eur_fallback.get(target_key)
                    if prev_e is None or p_eur < prev_e:
                        min_eur_fallback[target_key] = p_eur

        suffix = data_path.name.lower()
        if suffix.endswith(".jsonl.gz") or suffix.endswith(".gz"):
            with gzip.open(data_path, "rt", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        handle_card(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        elif suffix.endswith(".jsonl"):
            with data_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        handle_card(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        else:
            with data_path.open("r", encoding="utf-8") as fh:
                cards = json.load(fh)
            if isinstance(cards, list):
                for card in cards:
                    handle_card(card)
        # Drop EUR fallback for any card that has ANY valid paper USD printing (even >= $999)
        filtered_eur = {k: v for k, v in min_eur_fallback.items() if k not in saw_any_usd_names}
        return (min_usd_prices, filtered_eur)

    if bulk_json_path is not None:
        min_usd_prices, min_eur_fallback = process_file(Path(bulk_json_path))
    else:
        meta_req = urllib.request.Request(
            "https://api.scryfall.com/bulk-data/default-cards",
            headers={
                "Accept": "application/json",
                "User-Agent": "Loreweaver/2.0 (lore-weaver.app)"
            }
        )
        with urllib.request.urlopen(meta_req, timeout=30) as meta_res:
            meta = json.loads(meta_res.read().decode("utf-8"))
        download_uri = meta.get("jsonl_download_uri") or meta.get("download_uri")
        if not download_uri:
            raise ValueError(f"Scryfall bulk metadata missing download URI: keys={sorted(meta.keys())}")
        uri_path = urllib.parse.urlparse(download_uri).path.lower()
        tmp_filename = "default-cards.jsonl.gz" if uri_path.endswith(".jsonl.gz") else (
            "default-cards.jsonl" if uri_path.endswith(".jsonl") else "default-cards.json"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir) / tmp_filename
            dl_req = urllib.request.Request(
                download_uri,
                headers={"User-Agent": "Loreweaver/2.0 (lore-weaver.app)"}
            )
            with urllib.request.urlopen(dl_req, timeout=timeout) as dl_res, tmp_path.open("wb") as out_fh:
                while True:
                    chunk = dl_res.read(1024 * 1024)
                    if not chunk:
                        break
                    out_fh.write(chunk)
            min_usd_prices, min_eur_fallback = process_file(tmp_path)

    existing_sources = {
        r[0]: r[1] for r in cursor.execute("SELECT name_lower, source FROM card_prices").fetchall()
    }
    rows: list[tuple[str, float, str]] = [
        (nl, round(float(p), 2), "scryfall_cheapest")
        for nl, p in min_usd_prices.items()
        if 0.0 < p < DEFAULT_SENTINEL_PRICE
    ]
    for nl, p in min_eur_fallback.items():
        if not (0.0 < p < DEFAULT_SENTINEL_PRICE):
            continue
        # Never overwrite curated reserved_estimate rows with EUR-only fallback
        if existing_sources.get(nl) == "reserved_estimate":
            continue
        rows.append((nl, round(float(p), 2), "scryfall_eur_fallback"))
    if rows:
        cursor.executemany(
            "INSERT OR REPLACE INTO card_prices (name_lower, price_usd, source, updated_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            rows
        )
        conn.commit()
    return len(rows)
