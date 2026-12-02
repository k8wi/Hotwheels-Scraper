"""Import data/castings.csv into the Supabase castings table."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.classify import load_castings_from_csv
from app.config import load_config
from app.db import SupabaseDB


def main() -> int:
    config = load_config()
    if not config.supabase_url or not config.supabase_service_role_key:
        print("ERROR: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in .env", file=sys.stderr)
        return 1

    castings = load_castings_from_csv(config.castings_csv_path)
    if not castings:
        print(f"No castings found in {config.castings_csv_path}", file=sys.stderr)
        return 1

    db = SupabaseDB(config.supabase_url, config.supabase_service_role_key)
    rows = [
        {
            "name": c.name,
            "year": c.year,
            "series": c.series,
            "is_treasure_hunt": c.is_treasure_hunt,
            "is_super_th": c.is_super_th,
            "car_type": c.car_type,
        }
        for c in castings
    ]
    upserted = db.upsert_castings(rows)
    print(f"Imported/updated {len(upserted)} castings into Supabase.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
