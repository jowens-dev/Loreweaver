#!/usr/bin/env python3
"""Refresh Loreweaver card_prices using cheapest legal paper USD printings from Scryfall bulk data."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import db  # noqa: E402
import pricing_engine  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh data/cards.db card_prices with cheapest paper printings.")
    parser.add_argument("--bulk-json", type=str, default=None, help="Optional local path to Scryfall default-cards JSON.")
    parser.add_argument("--db-path", type=str, default=None, help="Optional path to cards.db SQLite file.")
    args = parser.parse_args()

    conn = db.get_connection(args.db_path)
    try:
        updated = pricing_engine.refresh_cheapest_prices_from_bulk(conn, bulk_json_path=args.bulk_json)
        print(f"Updated {updated} card_prices rows with cheapest paper USD printings (source='scryfall_cheapest').")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
