"""Idempotently seed delivery zone data for Huamanga into Supabase."""
import os
import sys
from pathlib import Path

from supabase import Client, create_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.text import normalize_text
from app.repositories.delivery_zone import RAW_ZONES_DATA


def get_client() -> Client:
    from dotenv import load_dotenv
    load_dotenv()
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required to seed delivery zone data.")
    return create_client(url, key)



def seed_delivery_zones(client: Client) -> dict[str, int | bool]:
    # Query existing delivery zones to support idempotent updates by normalized_name
    existing_rows = client.table("delivery_zones").select("id,normalized_name").execute().data or []
    existing_map = {row["normalized_name"]: row["id"] for row in existing_rows}

    to_upsert = []
    for item in RAW_ZONES_DATA:
        norm_name = normalize_text(item["name"])
        fee_val = float(item["fee"]) if item.get("fee") is not None else None
        aliases = [normalize_text(a) for a in item.get("aliases") or []]

        record = {
            "name": item["name"],
            "normalized_name": norm_name,
            "aliases": aliases,
            "fee": fee_val,
            "fee_range_display": item.get("fee_range_display"),
            "requires_staff_quote": bool(item.get("requires_staff_quote", False)),
        }
        if norm_name in existing_map:
            record["id"] = existing_map[norm_name]

        to_upsert.append(record)

    client.table("delivery_zones").upsert(to_upsert).execute()

    # Verification query
    final_rows = client.table("delivery_zones").select("id,normalized_name").execute().data or []
    final_count = len(final_rows)
    processed_count = len(RAW_ZONES_DATA)
    all_present = final_count >= processed_count

    return {
        "processed": processed_count,
        "present_in_supabase": final_count,
        "all_expected_zones_exist": all_present,
    }


if __name__ == "__main__":
    client = get_client()
    stats = seed_delivery_zones(client)
    print(f"Processed zones: {stats['processed']}")
    print(f"Zones in Supabase: {stats['present_in_supabase']}")
    print(f"All expected zones exist: {stats['all_expected_zones_exist']}")
