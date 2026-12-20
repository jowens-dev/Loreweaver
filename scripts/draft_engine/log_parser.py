"""MTG Arena Draft Log Watcher and Parser.

Provides robust real-time watching and parsing of Magic: The Gathering Arena
Player.log streams and payloads, specifically tracking:
- Draft.DraftStatus (bot/quick drafts)
- Event.GetCombinedRequest (premier/traditional/cube drafts & event status)
- GrpId card resolution against canonical card database (SQLite data/cards.db)
- Live and mock draft simulation for offline test automation and verification.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Generator, Iterable, List, Optional, Sequence, Set, Tuple, Union

logger = logging.getLogger(__name__)

# Standard MTG Arena log identifiers
DRAFT_STATUS_EVENT = "Draft.DraftStatus"
GET_COMBINED_REQUEST_EVENT = "Event.GetCombinedRequest"
DRAFT_NOTIFY_EVENT = "Draft.Notify"
MAKE_PICK_EVENT = "EventPlayerDraftMakePick"
BOT_DRAFT_MODULE = "BotDraft"
DRAFT_MODULE = "Draft"

# Regex patterns for MTGA log line prefixes
_UNITY_LOGGER_PREFIX_RE = re.compile(
    r"^\[UnityCrossThreadLogger\](?:[^:<=>\n]+:\s*)?(?:[<=]{2,3}>\s*)?([A-Za-z0-9_.]+)(?:\(\d+\))?\s*(.*)$"
)
_ARROW_PREFIX_RE = re.compile(r"^(?:[<=]{2,3}>\s*)([A-Za-z0-9_.]+)(?:\(\d+\))?\s*(.*)$")
_MAKE_PICK_RESP_RE = re.compile(r"EventPlayerDraftMakePick\(([^)\s]+)\)")


def _find_workspace_root() -> Path:
    """Locate the root directory of the workspace."""
    current = Path(__file__).resolve().parent
    while current.parent != current:
        if (current / "pyproject.toml").exists() or (current / ".git").exists():
            return current
        current = current.parent
    return Path.cwd()


WORKSPACE_ROOT = _find_workspace_root()
DEFAULT_DB_PATH = WORKSPACE_ROOT / "data" / "cards.db"


@dataclass
class DraftState:
    """Represents the parsed snapshot of a draft step from MTGA logs."""

    event_type: str
    pack_number: int  # 0 or 1-indexed as reported by payload
    pick_number: int  # 0 or 1-indexed as reported by payload
    pack_card_ids: List[int] = field(default_factory=list)
    drafted_pool: List[int] = field(default_factory=list)
    draft_status: str = "PickNext"
    event_name: Optional[str] = None
    course_id: Optional[str] = None
    raw_payload: Dict[str, Any] = field(default_factory=dict)
    resolved_pack_names: List[str] = field(default_factory=list)
    resolved_pool_names: List[str] = field(default_factory=list)
    indices_are_1_based: bool = False

    @property
    def pack_num_1_indexed(self) -> int:
        """Normalized 1-indexed pack number (Pack 1, 2, or 3)."""
        if self.indices_are_1_based:
            return max(1, self.pack_number)
        if len(self.drafted_pool) >= 28:
            return 3
        elif len(self.drafted_pool) >= 14:
            return 2
        elif self.pack_number == 0:
            return 1
        elif self.pack_number in (1, 2):
            return self.pack_number + 1
        return self.pack_number

    @property
    def pick_num_1_indexed(self) -> int:
        """Normalized 1-indexed pick number (Pick 1 to 14/15)."""
        if self.indices_are_1_based:
            return max(1, self.pick_number)
        if self.drafted_pool:
            return (len(self.drafted_pool) % 14) + 1
        if 0 <= self.pick_number <= 14:
            return self.pick_number + 1
        return self.pick_number

    @property
    def is_completed(self) -> bool:
        """True if the draft phase is finalized."""
        return self.draft_status.lower() == "completed" or (
            len(self.pack_card_ids) == 0 and len(self.drafted_pool) > 0
        )

    def to_scoring_context(self) -> Dict[str, Any]:
        """Convenience structure ready for consumption by scoring_engine."""
        return {
            "pack_num": self.pack_num_1_indexed,
            "pick_num": self.pick_num_1_indexed,
            "pack_card_ids": list(self.pack_card_ids),
            "drafted_pool_ids": list(self.drafted_pool),
            "pack_card_names": list(self.resolved_pack_names),
            "drafted_pool_names": list(self.resolved_pool_names),
            "event_name": self.event_name,
            "draft_status": self.draft_status,
        }


def get_default_arena_raw_db_path() -> Optional[Path]:
    """Locate MTG Arena's official Raw_CardDatabase_*.mtga SQLite database if present."""
    home = Path.home()
    candidates: List[str] = []
    if sys.platform == "darwin":
        pattern = str(home / "Library/Application Support/com.wizards.mtga/Downloads/Raw/Raw_CardDatabase_*.mtga")
        candidates = glob.glob(pattern)
    elif sys.platform == "win32":
        localappdata = os.environ.get("LOCALAPPDATA")
        if localappdata:
            pattern = os.path.join(localappdata, "Wizards Of The Coast", "MTGA", "Downloads", "Raw", "Raw_CardDatabase_*.mtga")
            candidates = glob.glob(pattern)
        else:
            pattern = str(home / "AppData/LocalLow/Wizards Of The Coast/MTGA/Downloads/Raw/Raw_CardDatabase_*.mtga")
            candidates = glob.glob(pattern)

    if candidates:
        candidates.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return Path(candidates[0])
    return None


class CardResolver:
    """Resolves MTG Arena card IDs (grpId) to canonical card names and metadata

    via MTGA Raw_CardDatabase_*.mtga, SQLite data/cards.db, in-memory caching,
    and mock fallback support.
    """

    def __init__(
        self,
        db_path: Optional[Union[str, Path]] = None,
        arena_db_path: Optional[Union[str, Path]] = None,
    ) -> None:
        if db_path is None:
            self.db_path = DEFAULT_DB_PATH
        else:
            self.db_path = Path(db_path)

        if arena_db_path is not None:
            self.arena_db_path = Path(arena_db_path)
        else:
            self.arena_db_path = get_default_arena_raw_db_path()

        self._name_cache: Dict[int, str] = {}
        self._card_cache: Dict[int, Dict[str, Any]] = {}
        self._name_enrich_cache: Dict[str, Dict[str, Any]] = {}
        self._memory_overrides: Dict[int, Dict[str, Any]] = {}
        self._schema_inspected = False
        self._id_col: Optional[str] = None
        self._name_col: Optional[str] = None
        self._has_cards_table = False
        self._cards_columns: Set[str] = set()
        self._has_card_aliases_table = False

    def register_card(
        self,
        grp_id: int,
        name: str,
        mana_cost: str = "",
        cmc: float = 0.0,
        type_line: str = "",
        colors: Optional[List[str]] = None,
        rarity: str = "common",
        **kwargs: Any,
    ) -> None:
        """Explicitly register a card mapping in-memory for testing or overrides."""
        card_dict: Dict[str, Any] = {
            "grpId": int(grp_id),
            "id": int(grp_id),
            "name": str(name),
            "mana_cost": str(mana_cost),
            "cmc": float(cmc),
            "type_line": str(type_line),
            "colors": list(colors or []),
            "rarity": str(rarity),
            **kwargs,
        }
        self._memory_overrides[int(grp_id)] = card_dict
        self._name_cache[int(grp_id)] = str(name)
        self._card_cache[int(grp_id)] = card_dict

    def register_cards(self, cards: Sequence[Dict[str, Any]]) -> None:
        """Register multiple cards in-memory."""
        for c in cards:
            gid = c.get("grpId") or c.get("id") or c.get("arena_id")
            name = c.get("name")
            if gid is not None and name:
                self.register_card(grp_id=int(gid), name=str(name), **c)

    def _inspect_schema(self, conn: sqlite3.Connection) -> None:
        """Inspect table schema in SQLite database to dynamically bind columns."""
        if self._schema_inspected:
            return
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND (name='cards' OR name='Cards')"
            )
            row = cursor.fetchone()
            if not row:
                self._has_cards_table = False
                self._cards_columns = set()
                self._has_card_aliases_table = False
                self._schema_inspected = True
                return

            table_name = row[0]
            self._has_cards_table = True
            cursor.execute(f"PRAGMA table_info({table_name})")
            columns = [r[1] for r in cursor.fetchall()]
            self._cards_columns = set(columns)

            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='card_aliases'"
            )
            self._has_card_aliases_table = bool(cursor.fetchone())

            # Determine ID column priority
            for col in ("grpId", "grpid", "arena_id", "id"):
                if col in columns:
                    self._id_col = col
                    break
            if not self._id_col and columns:
                self._id_col = columns[0]

            # Determine name column priority
            for col in ("name", "card_name", "canonical_name", "name_lower"):
                if col in columns:
                    self._name_col = col
                    break
            if not self._name_col and len(columns) > 1:
                self._name_col = columns[1]

            self._schema_inspected = True

        except Exception as e:
            logger.debug(f"Schema inspection failed: {e}")
            self._has_cards_table = False
            self._cards_columns = set()
            self._has_card_aliases_table = False

    def _get_connection(self) -> Optional[sqlite3.Connection]:
        """Obtain a SQLite connection if the file exists (handling WAL-mode DBs cleanly)."""
        if not self.db_path.exists():
            return None
        resolved_db = self.db_path.resolve()
        resolved_uri = resolved_db.as_uri()
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(f"{resolved_uri}?mode=ro", uri=True)
            conn.execute("SELECT name FROM sqlite_master LIMIT 1")
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.DatabaseError:
            if conn is not None:
                conn.close()
                conn = None
            # WAL-mode DBs without an existing -shm fail on mode=ro; use immutable=1
            # only when no non-empty WAL sidecar is present, otherwise fall back normally.
            wal_path = Path(f"{resolved_db}-wal")
            try:
                has_active_wal = wal_path.exists() and wal_path.stat().st_size > 0
            except OSError:
                has_active_wal = False
            if not has_active_wal:
                try:
                    conn = sqlite3.connect(f"{resolved_uri}?mode=ro&immutable=1", uri=True)
                    conn.execute("SELECT name FROM sqlite_master LIMIT 1")
                    conn.row_factory = sqlite3.Row
                    return conn
                except sqlite3.DatabaseError:
                    if conn is not None:
                        conn.close()
                        conn = None
            try:
                conn = sqlite3.connect(str(self.db_path))
                conn.row_factory = sqlite3.Row
                return conn
            except Exception as e:
                if conn is not None:
                    conn.close()
                logger.debug(f"Failed to connect to SQLite at {self.db_path}: {e}")
                return None

    @staticmethod
    def _clean_mtga_text(text: str) -> str:
        """Normalize MTGA localization markup (mana symbols and HTML tags)."""
        if not text:
            return ""
        cleaned = re.sub(r"\{o([^}]+)\}", r"{\1}", str(text))
        cleaned = re.sub(r"</?[^>]+>", "", cleaned)
        return cleaned.strip()

    def _enrich_from_cards_db_by_name(self, name: str) -> Dict[str, Any]:
        """Look up supplemental metadata (oracle_text, edhrec_rank, type_line) from cards.db by name."""
        name_clean = self._clean_mtga_text(name)
        if not name_clean:
            return {}
        name_lower = name_clean.lower()
        if name_lower in self._name_enrich_cache:
            return dict(self._name_enrich_cache[name_lower])

        result: Dict[str, Any] = {}
        queried_ok = False
        conn = self._get_connection()
        if conn is not None:
            try:
                self._inspect_schema(conn)
                if self._has_cards_table:
                    cursor = conn.cursor()
                    row = None
                    if "name_lower" in self._cards_columns:
                        cursor.execute(
                            "SELECT * FROM cards WHERE name_lower = ? LIMIT 1",
                            (name_lower,),
                        )
                        row = cursor.fetchone()
                        if row is None and self._has_card_aliases_table:
                            cursor.execute(
                                "SELECT canonical_name_lower FROM card_aliases WHERE alias_lower = ? LIMIT 1",
                                (name_lower,),
                            )
                            alias_row = cursor.fetchone()
                            if alias_row and alias_row[0]:
                                cursor.execute(
                                    "SELECT * FROM cards WHERE name_lower = ? LIMIT 1",
                                    (alias_row[0],),
                                )
                                row = cursor.fetchone()
                    elif self._name_col:
                        cursor.execute(
                            f"SELECT * FROM cards WHERE LOWER({self._name_col}) = ? LIMIT 1",
                            (name_lower,),
                        )
                        row = cursor.fetchone()

                    if row is not None:
                        d = dict(row)
                        if d.get("oracle_text"):
                            result["oracle_text"] = str(d["oracle_text"])
                        if d.get("edhrec_rank") is not None:
                            result["edhrec_rank"] = d["edhrec_rank"]
                        if d.get("type_line"):
                            result["type_line"] = str(d["type_line"])
                queried_ok = self._schema_inspected
            except Exception as e:
                logger.debug(f"Error enriching card metadata for '{name_clean}': {e}")
            finally:
                conn.close()

        if queried_ok:
            self._name_enrich_cache[name_lower] = result
        return dict(result)

    def _resolve_from_arena_raw_db(self, gid: int) -> Optional[Dict[str, Any]]:
        """Query card details from MTGA's Raw_CardDatabase_*.mtga if available."""
        if not self.arena_db_path or not self.arena_db_path.exists():
            return None
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(f"{self.arena_db_path.resolve().as_uri()}?mode=ro", uri=True)
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(Cards)")
            card_cols = {r[1] for r in cursor.fetchall()}
            has_ability_ids = "AbilityIds" in card_cols
            cursor.execute("PRAGMA table_info(Localizations_enUS)")
            loc_cols = {r[1] for r in cursor.fetchall()}
            has_formatted = "Formatted" in loc_cols

            ability_expr = "c.AbilityIds" if has_ability_ids else "NULL"
            query = f"""
                SELECT c.GrpId, c.TitleId, c.OldSchoolManaText, c.Rarity, c.Types, c.Colors, c.ExpansionCode, {ability_expr}
                FROM Cards c
                WHERE c.GrpId = ?
                LIMIT 1
            """
            cursor.execute(query, (gid,))
            row = cursor.fetchone()
            if not row:
                return None

            gid_val, title_id, mana_raw, rarity_int, types_raw, colors_raw, set_code, ability_ids_raw = row

            if has_formatted:
                cursor.execute(
                    """
                    SELECT Loc FROM Localizations_enUS
                    WHERE LocId = ?
                    ORDER BY CASE WHEN Formatted = 0 THEN 0 WHEN Formatted = 2 THEN 1 ELSE 2 END
                    LIMIT 1
                    """,
                    (title_id,),
                )
            else:
                cursor.execute(
                    "SELECT Loc FROM Localizations_enUS WHERE LocId = ? LIMIT 1",
                    (title_id,),
                )
            title_row = cursor.fetchone()
            if not title_row or title_row[0] is None:
                return None
            name = self._clean_mtga_text(str(title_row[0]))

            enrichment = self._enrich_from_cards_db_by_name(name)
            oracle_text = str(enrichment.get("oracle_text") or "")
            edhrec_rank = enrichment.get("edhrec_rank")

            if not oracle_text and ability_ids_raw:
                ability_lines: List[str] = []
                for pair in str(ability_ids_raw).split(","):
                    pair = pair.strip()
                    if not pair:
                        continue
                    parts = pair.split(":")
                    loc_token = parts[1].strip() if len(parts) == 2 else ""
                    if not loc_token.isdigit():
                        continue
                    loc_id = int(loc_token)
                    if has_formatted:
                        cursor.execute(
                            """
                            SELECT Loc FROM Localizations_enUS
                            WHERE LocId = ?
                            ORDER BY CASE WHEN Formatted = 0 THEN 0 WHEN Formatted = 2 THEN 1 ELSE 2 END
                            LIMIT 1
                            """,
                            (loc_id,),
                        )
                    else:
                        cursor.execute(
                            "SELECT Loc FROM Localizations_enUS WHERE LocId = ? LIMIT 1",
                            (loc_id,),
                        )
                    loc_row = cursor.fetchone()
                    if loc_row and loc_row[0]:
                        cleaned_loc = self._clean_mtga_text(str(loc_row[0]))
                        if cleaned_loc:
                            ability_lines.append(cleaned_loc)
                if ability_lines:
                    oracle_text = "\n".join(ability_lines)

            tokens = [t for t in (mana_raw or "").split("o") if t]
            cost_str = "".join(f"{{{t.strip('()')}}}" for t in tokens)
            cmc = 0.0
            for t in tokens:
                clean = t.strip("()")
                if clean.isdigit():
                    cmc += float(clean)
                elif "/" in clean or clean.upper() in "WUBRGC":
                    cmc += 1.0

            color_map = {"1": "W", "2": "U", "3": "B", "4": "R", "5": "G"}
            colors = [color_map[c.strip()] for c in str(colors_raw).split(",") if c.strip() in color_map]

            type_map = {1: "Artifact", 2: "Creature", 3: "Enchantment", 4: "Instant", 5: "Land", 8: "Planeswalker", 10: "Sorcery", 14: "Battle"}
            type_line = " ".join(type_map[int(t.strip())] for t in str(types_raw).split(",") if t.strip().isdigit() and int(t.strip()) in type_map)
            if enrichment.get("type_line"):
                type_line = str(enrichment["type_line"])

            rarity_map = {1: "basic", 2: "common", 3: "uncommon", 4: "rare", 5: "mythic"}
            rarity = rarity_map.get(rarity_int, "common")

            card_dict = {
                "grpId": gid_val,
                "id": gid_val,
                "name": name,
                "mana_cost": cost_str,
                "cmc": cmc,
                "type_line": type_line,
                "colors": colors,
                "color_identity": colors,
                "rarity": rarity,
                "set_code": set_code or "",
                "oracle_text": oracle_text,
                "edhrec_rank": edhrec_rank,
            }
            return card_dict
        except Exception as e:
            logger.debug(f"Failed to query arena raw DB: {e}")
            return None
        finally:
            if conn is not None:
                conn.close()

    def resolve_name(self, grp_id: Union[int, str]) -> str:
        """Resolve a grpId to its canonical card name string."""
        try:
            gid = int(grp_id)
        except (ValueError, TypeError):
            return f"Unknown Card ({grp_id})"

        if gid in self._name_cache:
            return self._name_cache[gid]

        if gid in self._memory_overrides:
            name = self._memory_overrides[gid]["name"]
            self._name_cache[gid] = name
            return name

        arena_card = self._resolve_from_arena_raw_db(gid)
        if arena_card and "name" in arena_card:
            self._card_cache[gid] = arena_card
            self._name_cache[gid] = arena_card["name"]
            return arena_card["name"]

        conn = self._get_connection()
        if conn is not None:
            try:
                self._inspect_schema(conn)
                if self._has_cards_table and self._id_col and self._name_col:
                    cursor = conn.cursor()
                    query = f"SELECT {self._name_col} FROM cards WHERE {self._id_col} = ? LIMIT 1"
                    cursor.execute(query, (gid,))
                    row = cursor.fetchone()
                    if row and row[0]:
                        name = str(row[0])
                        self._name_cache[gid] = name
                        return name
            except Exception as e:
                logger.debug(f"Error querying cards.db for {gid}: {e}")
            finally:
                conn.close()

        fallback = f"Unknown Card ({gid})"
        self._name_cache[gid] = fallback
        return fallback

    def resolve_card(self, grp_id: Union[int, str]) -> Dict[str, Any]:
        """Resolve a grpId to a complete card dictionary."""
        try:
            gid = int(grp_id)
        except (ValueError, TypeError):
            gid = -1

        if gid in self._card_cache:
            return dict(self._card_cache[gid])

        if gid in self._memory_overrides:
            res = dict(self._memory_overrides[gid])
            self._card_cache[gid] = res
            return res

        arena_card = self._resolve_from_arena_raw_db(gid)
        if arena_card:
            self._card_cache[gid] = dict(arena_card)
            self._name_cache[gid] = str(arena_card.get("name", f"Unknown Card ({gid})"))
            return dict(arena_card)

        conn = self._get_connection()
        if conn is not None:
            try:
                self._inspect_schema(conn)
                if self._has_cards_table and self._id_col:
                    cursor = conn.cursor()
                    query = f"SELECT * FROM cards WHERE {self._id_col} = ? LIMIT 1"
                    cursor.execute(query, (gid,))
                    row = cursor.fetchone()
                    if row:
                        d = dict(row)
                        # Normalize common fields
                        colors = d.get("colors")
                        if isinstance(colors, str):
                            try:
                                d["colors"] = json.loads(colors)
                            except Exception:
                                d["colors"] = [c for c in colors if c in "WUBRG"]
                        d["grpId"] = gid
                        d["id"] = gid
                        if "name" not in d and self._name_col and self._name_col in d:
                            d["name"] = d[self._name_col]
                        self._card_cache[gid] = d
                        self._name_cache[gid] = str(d.get("name", f"Unknown Card ({gid})"))
                        return d
            except Exception as e:
                logger.debug(f"Error fetching card dict for {gid}: {e}")
            finally:
                conn.close()

        # Fallback card representation
        name = self.resolve_name(gid)
        fallback = {
            "grpId": gid,
            "id": gid,
            "name": name,
            "mana_cost": "",
            "cmc": 0.0,
            "type_line": "",
            "colors": [],
            "color_identity": [],
            "rarity": "common",
        }
        self._card_cache[gid] = fallback
        return fallback

    def resolve_pack_names(self, pack_card_ids: Sequence[Union[int, str]]) -> List[str]:
        """Resolve all cards in a pack to canonical names."""
        return [self.resolve_name(cid) for cid in pack_card_ids]

    def resolve_pack_cards(self, pack_card_ids: Sequence[Union[int, str]]) -> List[Dict[str, Any]]:
        """Resolve all cards in a pack to full card dictionaries."""
        return [self.resolve_card(cid) for cid in pack_card_ids]

    def resolve_pool_names(self, pool_card_ids: Sequence[Union[int, str]]) -> List[str]:
        """Resolve all cards in drafted pool to canonical names."""
        return [self.resolve_name(cid) for cid in pool_card_ids]

    def resolve_pool_cards(self, pool_card_ids: Sequence[Union[int, str]]) -> List[Dict[str, Any]]:
        """Resolve all cards in drafted pool to full card dictionaries."""
        return [self.resolve_card(cid) for cid in pool_card_ids]


def _decode_json_payload(data: Any) -> Optional[Dict[str, Any]]:
    """Recursively extracts and decodes JSON from strings or dict structures."""
    if isinstance(data, dict):
        # Look for nested escaped JSON in common wrapper keys
        for key in ("Payload", "payload", "params", "request", "result"):
            val = data.get(key)
            if isinstance(val, str) and val.strip().startswith(("{", "[")):
                decoded = _decode_json_payload(val)
                if isinstance(decoded, dict):
                    # Combine outer metadata with inner decoded payload
                    merged = dict(data)
                    merged.update(decoded)
                    return merged
        return data

    if isinstance(data, str):
        cleaned = data.strip()
        if not cleaned:
            return None
        # Attempt direct JSON load
        try:
            parsed = json.loads(cleaned)
            return _decode_json_payload(parsed)
        except json.JSONDecodeError:
            # Fallback: locate JSON object slice between first '{' and last '}'
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end != -1 and start < end:
                try:
                    parsed = json.loads(cleaned[start : end + 1])
                    return _decode_json_payload(parsed)
                except json.JSONDecodeError:
                    return None
            return None

    return None


def _to_int_list(items: Any) -> List[int]:
    """Safely sanitize an arbitrary collection or comma-separated string into a list of integers."""
    if not items:
        return []
    if isinstance(items, str):
        result: List[int] = []
        for token in items.split(","):
            cleaned = token.strip()
            if not cleaned:
                continue
            try:
                result.append(int(cleaned))
            except (ValueError, TypeError):
                pass
        return result
    if not isinstance(items, (list, tuple, set)):
        return []

    result = []
    for item in items:
        if isinstance(item, bool):
            continue
        if isinstance(item, dict):
            cid: Any = None
            for key in ("cardId", "grpId", "id"):
                if key in item and item[key] is not None:
                    cid = item[key]
                    break
            if cid is not None and not isinstance(cid, bool):
                try:
                    result.append(int(cid))
                except (ValueError, TypeError):
                    pass
        elif item is not None:
            try:
                result.append(int(item))
            except (ValueError, TypeError):
                pass
    return result


class ArenaLogParser:
    """Parser for MTG Arena Player.log lines, raw JSON strings, and dict payloads."""

    def __init__(
        self,
        resolver: Optional[CardResolver] = None,
        db_path: Optional[Union[str, Path]] = None,
    ) -> None:
        self.resolver = resolver or CardResolver(db_path=db_path)
        self._draft_pools: Dict[str, List[int]] = {}
        self._seen_picks: Set[Tuple[str, int, int]] = set()
        self._active_draft_id: Optional[str] = None
        self._pending_pick_reqs: Dict[str, Tuple[Tuple[str, int, int], str, List[int]]] = {}
        self._awaiting_pick_response_id: Optional[str] = None

    def reset_draft_state(self) -> None:
        """Clear accumulated Premier Draft pools and pick deduplication state."""
        self._draft_pools.clear()
        self._seen_picks.clear()
        self._active_draft_id = None
        self._pending_pick_reqs.clear()
        self._awaiting_pick_response_id = None

    def get_drafted_pool(self, draft_id: Optional[str] = None) -> List[int]:
        """Return a copy of the drafted pool for draft_id, active draft, or default."""
        key = (
            (draft_id.strip() if isinstance(draft_id, str) else None)
            or self._active_draft_id
            or "default"
        )
        return list(self._draft_pools.get(key, []))

    @property
    def drafted_pool(self) -> List[int]:
        """Return a copy of the active draft's accumulated card pool."""
        return self.get_drafted_pool()

    def is_draft_event(self, text_or_dict: Union[str, Dict[str, Any]]) -> bool:
        """Determines if the payload represents a supported MTGA draft event."""
        if isinstance(text_or_dict, dict):
            # Check explicit method/request keys
            for k in ("method", "request", "EventName", "eventName"):
                val = str(text_or_dict.get(k) or "")
                if (
                    DRAFT_STATUS_EVENT in val
                    or GET_COMBINED_REQUEST_EVENT in val
                    or DRAFT_NOTIFY_EVENT in val
                    or MAKE_PICK_EVENT in val
                    or val in (BOT_DRAFT_MODULE, DRAFT_MODULE)
                ):
                    return True

            # Check module or payload fields
            if text_or_dict.get("CurrentModule") in (BOT_DRAFT_MODULE, DRAFT_MODULE):
                return True
            if (
                "DraftPack" in text_or_dict
                or "DraftStatus" in text_or_dict
                or "Courses" in text_or_dict
                or "PackCards" in text_or_dict
                or "SelfPack" in text_or_dict
                or "SelfPick" in text_or_dict
            ):
                return True
            if "GrpIds" in text_or_dict and "DraftId" in text_or_dict:
                return True
            # Inspect nested string payload
            for k in ("Payload", "payload", "request"):
                sub = text_or_dict.get(k)
                if isinstance(sub, str) and (
                    "DraftPack" in sub
                    or "DraftStatus" in sub
                    or "Courses" in sub
                    or "PackCards" in sub
                    or DRAFT_NOTIFY_EVENT in sub
                    or MAKE_PICK_EVENT in sub
                    or ("GrpIds" in sub and "DraftId" in sub)
                ):
                    return True
            return False

        if isinstance(text_or_dict, str):
            s = text_or_dict
            return (
                DRAFT_STATUS_EVENT in s
                or GET_COMBINED_REQUEST_EVENT in s
                or DRAFT_NOTIFY_EVENT in s
                or MAKE_PICK_EVENT in s
                or "DraftPack" in s
                or "DraftStatus" in s
                or "PackCards" in s
                or "BotDraft" in s
            )

        return False

    def parse_payload(
        self,
        payload: Dict[str, Any],
        event_hint: Optional[str] = None,
    ) -> Optional[DraftState]:
        """Parse a decoded dictionary into a structured DraftState."""
        decoded = _decode_json_payload(payload)
        if not decoded:
            return None

        # Determine event type
        event_type = event_hint or DRAFT_STATUS_EVENT
        method_field = str(
            decoded.get("method")
            or decoded.get("request")
            or decoded.get("EventName")
            or decoded.get("eventName")
            or ""
        )

        if (
            event_hint == MAKE_PICK_EVENT
            or MAKE_PICK_EVENT in method_field
            or (
                "DraftId" in decoded
                and "GrpIds" in decoded
                and "Pack" in decoded
                and "Pick" in decoded
            )
        ):
            return self._parse_make_pick(decoded)

        if (
            event_hint == DRAFT_NOTIFY_EVENT
            or DRAFT_NOTIFY_EVENT in method_field
            or ("SelfPack" in decoded and "SelfPick" in decoded)
        ):
            return self._parse_draft_notify(decoded)

        if GET_COMBINED_REQUEST_EVENT in method_field or "Courses" in decoded:
            return self._parse_combined_request(decoded)

        if (
            DRAFT_STATUS_EVENT in method_field
            or "DraftStatus" in decoded
            or "draftStatus" in decoded
            or "DraftPack" in decoded
            or "draftPack" in decoded
            or "PickedCards" in decoded
        ):
            return self._parse_draft_status(decoded, DRAFT_STATUS_EVENT)

        if "PackCards" in decoded:
            return self._parse_draft_notify(decoded)

        if event_type == GET_COMBINED_REQUEST_EVENT:
            return self._parse_combined_request(decoded)
        return self._parse_draft_status(decoded, event_type)

    def _parse_make_pick(self, data: Dict[str, Any]) -> Optional[DraftState]:
        """Record a Premier Draft pick from EventPlayerDraftMakePick without emitting a DraftState."""
        raw_pack = data.get("Pack")
        raw_pick = data.get("Pick")
        if (
            raw_pack is None
            or raw_pick is None
            or isinstance(raw_pack, bool)
            or isinstance(raw_pick, bool)
            or (isinstance(raw_pack, float) and not raw_pack.is_integer())
            or (isinstance(raw_pick, float) and not raw_pick.is_integer())
        ):
            return None
        try:
            pack_number = int(raw_pack)
            pick_number = int(raw_pick)
        except (ValueError, TypeError):
            return None
        if pack_number < 1 or pick_number < 1:
            return None

        grp_ids = _to_int_list(data.get("GrpIds"))
        if not grp_ids:
            return None

        draft_id = str(data.get("DraftId") or data.get("draftId") or self._active_draft_id or "").strip()
        pool_key = draft_id or "default"
        if draft_id:
            self._active_draft_id = draft_id

        pick_key = (pool_key, pack_number, pick_number)
        if pick_key in self._seen_picks:
            return None
        self._seen_picks.add(pick_key)
        self._draft_pools.setdefault(pool_key, []).extend(grp_ids)
        req_id = str(data.get("id") or "").strip()
        if req_id:
            self._pending_pick_reqs[req_id] = (pick_key, pool_key, list(grp_ids))
        return None

    def _handle_make_pick_response(self, req_id: str, resp_data: Dict[str, Any]) -> None:
        """Rollback a pending EventPlayerDraftMakePick if MTGA reports IsPickSuccessful is False."""
        pending = self._pending_pick_reqs.pop(req_id, None)
        if not pending:
            return
        if resp_data.get("IsPickSuccessful") is not False:
            return
        pick_key, pool_key, appended_ids = pending
        self._seen_picks.discard(pick_key)
        pool = self._draft_pools.get(pool_key)
        if not pool:
            return
        if appended_ids and len(appended_ids) <= len(pool) and pool[-len(appended_ids):] == appended_ids:
            del pool[-len(appended_ids):]
        else:
            for gid in reversed(appended_ids):
                for idx in range(len(pool) - 1, -1, -1):
                    if pool[idx] == gid:
                        del pool[idx]
                        break

    def _parse_draft_notify(self, data: Dict[str, Any]) -> Optional[DraftState]:
        """Extract draft state from a Premier Draft Draft.Notify payload."""
        if "PackCards" not in data and not ("SelfPack" in data and "SelfPick" in data):
            return None

        draft_id = str(data.get("draftId") or data.get("DraftId") or self._active_draft_id or "").strip()
        pool_key = draft_id or "default"
        if draft_id:
            self._active_draft_id = draft_id

        raw_pack = data.get("SelfPack")
        if raw_pack is None:
            raw_pack = data.get("PackNumber", data.get("pack_number", 1))
        try:
            pack_number = int(raw_pack) if not isinstance(raw_pack, bool) else 1
        except (ValueError, TypeError):
            pack_number = 1

        raw_pick = data.get("SelfPick")
        if raw_pick is None:
            raw_pick = data.get("PickNumber", data.get("pick_number", 1))
        try:
            pick_number = int(raw_pick) if not isinstance(raw_pick, bool) else 1
        except (ValueError, TypeError):
            pick_number = 1

        pack_card_ids = _to_int_list(
            data.get("PackCards") or data.get("packCards") or data.get("DraftPack") or []
        )
        if not pack_card_ids:
            return None
        drafted_pool = list(self._draft_pools.get(pool_key, []))
        event_name = (
            data.get("EventName")
            or data.get("eventName")
            or data.get("InternalEventName")
        )

        resolved_pack_names = self.resolver.resolve_pack_names(pack_card_ids)
        resolved_pool_names = self.resolver.resolve_pool_names(drafted_pool)

        return DraftState(
            event_type=DRAFT_NOTIFY_EVENT,
            pack_number=pack_number,
            pick_number=pick_number,
            pack_card_ids=pack_card_ids,
            drafted_pool=drafted_pool,
            draft_status="PickNext",
            event_name=str(event_name) if event_name else None,
            course_id=draft_id or None,
            raw_payload=data,
            resolved_pack_names=resolved_pack_names,
            resolved_pool_names=resolved_pool_names,
            indices_are_1_based=True,
        )

    def _parse_draft_status(
        self,
        data: Dict[str, Any],
        event_type: str = DRAFT_STATUS_EVENT,
    ) -> Optional[DraftState]:
        """Extract draft state from a Draft.DraftStatus payload."""
        # Check if we have draft-specific keys
        has_draft_data = any(
            k in data for k in ("DraftPack", "draftPack", "DraftStatus", "draftStatus", "PackNumber", "PickNumber", "PickedCards")
        )
        if not has_draft_data and data.get("CurrentModule") not in (BOT_DRAFT_MODULE, DRAFT_MODULE):
            return None

        status = str(
            data.get("DraftStatus")
            or data.get("draftStatus")
            or data.get("Status")
            or "PickNext"
        )
        event_name = (
            data.get("EventName")
            or data.get("eventName")
            or data.get("InternalEventName")
        )
        course_id = data.get("CourseId") or data.get("DraftId")

        # Extract pack and pick numbers
        raw_pack = data.get("PackNumber")
        if raw_pack is None:
            raw_pack = data.get("pack_number", data.get("packNumber", data.get("pack_num", data.get("pack", 0))))
        try:
            pack_number = int(raw_pack)
        except (ValueError, TypeError):
            pack_number = 0

        raw_pick = data.get("PickNumber")
        if raw_pick is None:
            raw_pick = data.get("pick_number", data.get("pickNumber", data.get("pick_num", data.get("pick", 0))))
        try:
            pick_number = int(raw_pick)
        except (ValueError, TypeError):
            pick_number = 0

        # Extract current pack cards
        raw_pack_cards = (
            data.get("DraftPack")
            or data.get("draftPack")
            or data.get("PackCards")
            or data.get("Cards")
            or data.get("pack_cards")
            or []
        )
        pack_card_ids = _to_int_list(raw_pack_cards)

        # Extract drafted pool
        raw_picked = (
            data.get("PickedCards")
            or data.get("picked_cards")
            or data.get("CardPool")
            or data.get("card_pool")
            or data.get("DraftedCards")
            or []
        )
        drafted_pool = _to_int_list(raw_picked)

        # Resolve card names
        resolved_pack_names = self.resolver.resolve_pack_names(pack_card_ids)
        resolved_pool_names = self.resolver.resolve_pool_names(drafted_pool)

        return DraftState(
            event_type=event_type,
            pack_number=pack_number,
            pick_number=pick_number,
            pack_card_ids=pack_card_ids,
            drafted_pool=drafted_pool,
            draft_status=status,
            event_name=str(event_name) if event_name else None,
            course_id=str(course_id) if course_id else None,
            raw_payload=data,
            resolved_pack_names=resolved_pack_names,
            resolved_pool_names=resolved_pool_names,
        )

    def _parse_combined_request(self, data: Dict[str, Any]) -> Optional[DraftState]:
        """Extract draft state from an Event.GetCombinedRequest payload."""
        courses = data.get("Courses")
        if not courses or not isinstance(courses, list):
            # Fallback if payload is formatted directly as course dict
            if "DraftPack" in data or "CardPool" in data:
                courses = [data]
            else:
                return None

        # Find active draft course (exclude Constructed and non-active draft courses)
        target_course: Optional[Dict[str, Any]] = None
        target_progress: Dict[str, Any] = {}
        for course in courses:
            if not isinstance(course, dict):
                continue
            ename = str(course.get("InternalEventName") or "").lower()
            mod = str(course.get("CurrentModule") or "").lower()
            draft_progress = course.get("DraftProgress") if isinstance(course.get("DraftProgress"), dict) else {}
            has_draft_pack = bool(course.get("DraftPack") or draft_progress.get("DraftPack"))
            has_explicit_draft_status = bool(course.get("DraftStatus")) and (
                "draft" in ename or not ename or mod in ("draft", "botdraft", "playerdraft")
            )
            is_draft_course = (
                ("draft" in ename)
                or (mod in ("draft", "botdraft", "playerdraft"))
                or has_draft_pack
                or has_explicit_draft_status
            )
            if not is_draft_course:
                continue
            draft_status_lower = str(course.get("DraftStatus") or "").strip().lower()
            if (
                mod in ("complete", "creatematch", "claimprize", "eventcomplete", "results", "rewards", "deckbuild")
                or draft_status_lower in ("complete", "completed")
            ):
                continue
            target_course = course
            target_progress = draft_progress
            break

        if not target_course:
            return None

        event_name = target_course.get("InternalEventName")
        course_id = target_course.get("CourseId")

        # Extract pack & pick
        progress = target_progress
        raw_pack = (
            target_course.get("PackNumber")
            or progress.get("PackNumber")
            or target_course.get("pack_number")
            or 0
        )
        raw_pick = (
            target_course.get("PickNumber")
            or progress.get("PickNumber")
            or target_course.get("pick_number")
            or 0
        )

        try:
            pack_number = int(raw_pack)
        except (ValueError, TypeError):
            pack_number = 0

        try:
            pick_number = int(raw_pick)
        except (ValueError, TypeError):
            pick_number = 0

        # Pack cards
        raw_pack_cards = (
            target_course.get("DraftPack")
            or progress.get("DraftPack")
            or target_course.get("Cards")
            or []
        )
        pack_card_ids = _to_int_list(raw_pack_cards)

        # Card pool
        raw_pool = target_course.get("CardPool") or progress.get("CardPool") or []
        if not raw_pool:
            deck_info = target_course.get("CourseDeck") or {}
            main_deck = deck_info.get("MainDeck") or []
            sideboard = deck_info.get("Sideboard") or []
            combined_deck = list(main_deck) + list(sideboard)
            raw_pool = combined_deck

        drafted_pool = _to_int_list(raw_pool)

        status = str(
            target_course.get("DraftStatus")
            or ("Completed" if not pack_card_ids and drafted_pool else "PickNext")
        )

        resolved_pack_names = self.resolver.resolve_pack_names(pack_card_ids)
        resolved_pool_names = self.resolver.resolve_pool_names(drafted_pool)

        return DraftState(
            event_type=GET_COMBINED_REQUEST_EVENT,
            pack_number=pack_number,
            pick_number=pick_number,
            pack_card_ids=pack_card_ids,
            drafted_pool=drafted_pool,
            draft_status=status,
            event_name=str(event_name) if event_name else None,
            course_id=str(course_id) if course_id else None,
            raw_payload=target_course,
            resolved_pack_names=resolved_pack_names,
            resolved_pool_names=resolved_pool_names,
        )

    def parse_line(self, line: str) -> Optional[DraftState]:
        """Parse a single raw log string line."""
        if not line or not line.strip():
            return None

        stripped = line.strip()

        if self._awaiting_pick_response_id is not None:
            pending_id = self._awaiting_pick_response_id
            if (
                stripped.startswith("[UnityCrossThreadLogger]")
                or stripped.startswith("<==")
                or stripped.startswith("==>")
            ):
                self._awaiting_pick_response_id = None
            else:
                resp_decoded = _decode_json_payload(stripped)
                if isinstance(resp_decoded, dict) and "IsPickSuccessful" in resp_decoded:
                    self._handle_make_pick_response(pending_id, resp_decoded)
                    self._awaiting_pick_response_id = None
                    return None
                self._awaiting_pick_response_id = None

        if "<==" in stripped and MAKE_PICK_EVENT in stripped:
            resp_match = _MAKE_PICK_RESP_RE.search(stripped)
            if resp_match:
                req_id = resp_match.group(1).strip()
                trailing = stripped[resp_match.end():].strip()
                if trailing:
                    resp_decoded = _decode_json_payload(trailing)
                    if isinstance(resp_decoded, dict) and "IsPickSuccessful" in resp_decoded:
                        self._handle_make_pick_response(req_id, resp_decoded)
                        return None
                self._awaiting_pick_response_id = req_id
                return None

        # Check UnityCrossThreadLogger prefix
        event_hint: Optional[str] = None
        json_content = stripped

        match = _UNITY_LOGGER_PREFIX_RE.match(stripped)
        if match:
            event_hint = match.group(1).strip()
            json_content = match.group(2).strip()
        else:
            match_arrow = _ARROW_PREFIX_RE.match(stripped)
            if match_arrow:
                event_hint = match_arrow.group(1).strip()
                json_content = match_arrow.group(2).strip()

        # Filter out lines that clearly do not relate to draft
        if event_hint and not self.is_draft_event(event_hint) and not self.is_draft_event(json_content):
            return None

        decoded = _decode_json_payload(json_content)
        if decoded:
            return self.parse_payload(decoded, event_hint=event_hint)

        # Try parsing the whole stripped string if prefix matching missed
        fallback_decoded = _decode_json_payload(stripped)
        if fallback_decoded and self.is_draft_event(fallback_decoded):
            return self.parse_payload(fallback_decoded, event_hint=event_hint)

        return None

    def parse_raw(self, raw_input: Union[str, Dict[str, Any]]) -> Optional[DraftState]:
        """Unified entrypoint handling raw line strings, JSON strings, or dict payloads."""
        if isinstance(raw_input, dict):
            return self.parse_payload(raw_input)
        if isinstance(raw_input, str):
            return self.parse_line(raw_input)
        return None

    def parse_log_text(self, text: str) -> List[DraftState]:
        """Parse a complete multi-line log string, returning all discovered DraftStates."""
        events: List[DraftState] = []
        for line in text.splitlines():
            state = self.parse_line(line)
            if state:
                events.append(state)
        return events

    def parse_file(self, file_path: Union[str, Path]) -> List[DraftState]:
        """Parse an entire Player.log file on disk."""
        path = Path(file_path)
        if not path.exists():
            return []
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return self.parse_log_text(f.read())
        except Exception as e:
            logger.error(f"Failed to read file {path}: {e}")
            return []


class DraftLogWatcher:
    """Watches and tails MTG Arena Player.log in real-time, accumulating state."""

    def __init__(
        self,
        log_path: Union[str, Path],
        parser: Optional[ArenaLogParser] = None,
        auto_seek_end: bool = False,
    ) -> None:
        self.log_path = Path(log_path)
        self.parser = parser or ArenaLogParser()
        self._last_position = 0
        self._last_inode: Optional[int] = None
        self._last_first_line: Optional[str] = None
        self.current_state: Optional[DraftState] = None
        self.draft_history: List[DraftState] = []
        self.accumulated_pool: List[int] = []

        if self.log_path.exists():
            stat = self.log_path.stat()
            self._last_inode = getattr(stat, "st_ino", None)
            if auto_seek_end:
                self._last_position = stat.st_size
                try:
                    with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                        first_line = f.readline()
                        if first_line:
                            self._last_first_line = first_line
                except Exception:
                    pass

    def reset(self) -> None:
        """Reset watcher state and position back to beginning of log."""
        self._last_position = 0
        self._last_first_line = None
        self.current_state = None
        self.draft_history.clear()
        self.accumulated_pool.clear()

    def check_for_updates(self) -> List[DraftState]:
        """Read any new lines appended to the log file since the last check."""
        if not self.log_path.exists():
            return []

        stat = self.log_path.stat()
        current_inode = getattr(stat, "st_ino", None)
        current_size = stat.st_size

        # Detect inode change (log rotation) or file size shrinkage (in-place truncation)
        if self._last_inode is not None and current_inode != self._last_inode:
            self._last_position = 0
            self._last_inode = current_inode
        elif current_size < self._last_position:
            self._last_position = 0

        if self._last_inode is None and current_inode is not None:
            self._last_inode = current_inode

        new_states: List[DraftState] = []
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                first_line = f.readline()
                if (
                    self._last_position > 0
                    and self._last_first_line is not None
                    and first_line != self._last_first_line
                ):
                    self._last_position = 0
                if first_line:
                    self._last_first_line = first_line
                f.seek(self._last_position)
                for line in f:
                    state = self.parser.parse_line(line)
                    if state:
                        self.current_state = state
                        self.draft_history.append(state)
                        # Merge newly reported cards into pool
                        for cid in state.drafted_pool:
                            if cid not in self.accumulated_pool:
                                self.accumulated_pool.append(cid)
                        new_states.append(state)
                self._last_position = f.tell()
        except Exception as e:
            logger.debug(f"Error checking log updates: {e}")

        return new_states

    def tail(
        self,
        poll_interval: float = 0.5,
        max_iterations: Optional[int] = None,
    ) -> Generator[DraftState, None, None]:
        """Yield draft states as they appear in the log file."""
        iterations = 0
        while max_iterations is None or iterations < max_iterations:
            updates = self.check_for_updates()
            for state in updates:
                yield state
            iterations += 1
            time.sleep(poll_interval)


class MockDraftGenerator:
    """Generates realistic MTG Arena Player.log events and simulated draft sessions

    for testing and local development without requiring the MTGA client.
    """

    def __init__(
        self,
        card_pool: Optional[Sequence[int]] = None,
        resolver: Optional[CardResolver] = None,
    ) -> None:
        self.resolver = resolver or CardResolver()
        if card_pool:
            self.card_pool = [int(x) for x in card_pool]
        else:
            self.card_pool = self._load_default_card_pool()

    def _load_default_card_pool(self) -> List[int]:
        """Extract available card IDs from data/cards.db or build default pool."""
        conn = self.resolver._get_connection()
        if conn is not None:
            try:
                self.resolver._inspect_schema(conn)
                if self.resolver._has_cards_table and self.resolver._id_col:
                    cursor = conn.cursor()
                    cursor.execute(f"SELECT {self.resolver._id_col} FROM cards LIMIT 200")
                    rows = cursor.fetchall()
                    if rows:
                        return [int(r[0]) for r in rows if r[0] is not None]
            except Exception:
                pass
            finally:
                conn.close()

        # Synthetic fallback IDs if DB is empty
        return list(range(1001, 1150))

    def create_draft_status_payload(
        self,
        pack_number: int,
        pick_number: int,
        draft_pack: Sequence[int],
        picked_cards: Sequence[int],
        draft_status: str = "PickNext",
        event_name: str = "QuickDraft_MOCK",
        num_cards_to_pick: int = 1,
    ) -> Dict[str, Any]:
        """Generate a realistic BotDraft Draft.DraftStatus payload dictionary."""
        inner_payload = {
            "Result": "Success",
            "EventName": str(event_name),
            "DraftStatus": str(draft_status),
            "PackNumber": int(pack_number),
            "PickNumber": int(pick_number),
            "NumCardsToPick": int(num_cards_to_pick),
            "DraftPack": [str(cid) for cid in draft_pack],
            "PickedCards": [str(cid) for cid in picked_cards],
        }

        # Return MTGA outer envelope with serialized JSON Payload
        return {
            "CurrentModule": BOT_DRAFT_MODULE,
            "Payload": json.dumps(inner_payload),
        }

    def create_combined_request_payload(
        self,
        pack_number: int,
        pick_number: int,
        draft_pack: Sequence[int],
        picked_cards: Sequence[int],
        draft_status: str = "PickNext",
        event_name: str = "PremierDraft_MOCK",
        course_id: str = "mock-course-uuid-1234",
    ) -> Dict[str, Any]:
        """Generate a realistic Event.GetCombinedRequest payload dictionary."""
        course_dict = {
            "CourseId": str(course_id),
            "InternalEventName": str(event_name),
            "CurrentModule": DRAFT_MODULE,
            "DraftStatus": str(draft_status),
            "PackNumber": int(pack_number),
            "PickNumber": int(pick_number),
            "DraftPack": [int(cid) for cid in draft_pack],
            "CardPool": [int(cid) for cid in picked_cards],
            "CourseDeck": {
                "MainDeck": [{"cardId": int(cid), "quantity": 1} for cid in picked_cards[:23]],
                "Sideboard": [{"cardId": int(cid), "quantity": 1} for cid in picked_cards[23:]],
            },
        }
        return {
            "id": 1,
            "jsonrpc": "2.0",
            "method": GET_COMBINED_REQUEST_EVENT,
            "payload": json.dumps({"Courses": [course_dict]}),
        }

    def format_log_line(
        self,
        payload: Dict[str, Any],
        event_type: str = DRAFT_STATUS_EVENT,
        timestamp: Optional[str] = None,
    ) -> str:
        """Format a payload dictionary into a standard UnityCrossThreadLogger log line."""
        ts = timestamp or "11/12/2026 8:30:00 PM"
        payload_str = json.dumps(payload)
        return f"[UnityCrossThreadLogger]{ts}: <== {event_type} {payload_str}"

    def simulate_draft(
        self,
        packs: int = 3,
        picks_per_pack: int = 14,
        strategy: str = "first",  # 'first', 'random'
        event_type: str = DRAFT_STATUS_EVENT,
        event_name: str = "QuickDraft_MOCK",
    ) -> List[Dict[str, Any]]:
        """Simulate a complete 3-pack draft session, returning sequential event payloads."""
        import random

        pool = list(self.card_pool)
        if len(pool) < packs * picks_per_pack:
            # Replicate pool if insufficient unique cards
            multiplier = (packs * picks_per_pack // len(pool)) + 2
            pool = (pool * multiplier)[: packs * picks_per_pack * 2]

        events: List[Dict[str, Any]] = []
        accumulated_picks: List[int] = []

        for p_idx in range(packs):
            # Form initial booster pack
            pack_cards = pool[p_idx * picks_per_pack : (p_idx + 1) * picks_per_pack]
            remaining = list(pack_cards)

            for pick_idx in range(picks_per_pack):
                # Build payload
                if event_type == GET_COMBINED_REQUEST_EVENT:
                    payload = self.create_combined_request_payload(
                        pack_number=p_idx,
                        pick_number=pick_idx,
                        draft_pack=remaining,
                        picked_cards=accumulated_picks,
                        draft_status="PickNext",
                        event_name=event_name,
                    )
                else:
                    payload = self.create_draft_status_payload(
                        pack_number=p_idx,
                        pick_number=pick_idx,
                        draft_pack=remaining,
                        picked_cards=accumulated_picks,
                        draft_status="PickNext",
                        event_name=event_name,
                    )
                events.append(payload)

                # Make pick
                if strategy == "random" and remaining:
                    chosen = random.choice(remaining)
                else:
                    chosen = remaining[0] if remaining else 0

                if chosen in remaining:
                    remaining.remove(chosen)
                accumulated_picks.append(chosen)

        # Final completed payload
        if event_type == GET_COMBINED_REQUEST_EVENT:
            completed_payload = self.create_combined_request_payload(
                pack_number=packs - 1,
                pick_number=picks_per_pack - 1,
                draft_pack=[],
                picked_cards=accumulated_picks,
                draft_status="Completed",
                event_name=event_name,
            )
        else:
            completed_payload = self.create_draft_status_payload(
                pack_number=packs - 1,
                pick_number=picks_per_pack - 1,
                draft_pack=[],
                picked_cards=accumulated_picks,
                draft_status="Completed",
                event_name=event_name,
            )
        events.append(completed_payload)
        return events

    def write_mock_log(
        self,
        output_path: Union[str, Path],
        packs: int = 3,
        picks_per_pack: int = 14,
        event_type: str = DRAFT_STATUS_EVENT,
        include_noise: bool = True,
        event_name: str = "QuickDraft_MOCK",
    ) -> List[Dict[str, Any]]:
        """Simulate and write a mock Player.log file to disk with optional noise lines."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        payloads = self.simulate_draft(
            packs=packs,
            picks_per_pack=picks_per_pack,
            event_type=event_type,
            event_name=event_name,
        )

        lines: List[str] = []
        if include_noise:
            lines.append("[UnityCrossThreadLogger]11/12/2026 8:00:00 PM: Client.Connected")
            lines.append("[UnityCrossThreadLogger]11/12/2026 8:01:00 PM: Event.GetActiveEventsV2 {}")
            lines.append("General log trace: Audio system initialized.")

        for p in payloads:
            lines.append(self.format_log_line(p, event_type=event_type))
            if include_noise:
                lines.append("[UnityCrossThreadLogger]Heartbeat ping ack.")

        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return payloads
