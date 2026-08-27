"""Idempotently seed menu data. Delivery prices deliberately remain NULL until staff configures them."""
import json
import os
import re
import unicodedata
from pathlib import Path

from supabase import Client, create_client

ROOT = Path(__file__).resolve().parents[1]


def normalized_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", value.casefold()).strip()


def get_client() -> Client:
    from dotenv import load_dotenv
    load_dotenv()
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required to seed menu data.")
    return create_client(url, key)



def seed(client: Client, source: dict) -> None:
    client.table("menu_categories").upsert(source["categories"], on_conflict="slug").execute()
    category_rows = client.table("menu_categories").select("id,slug").execute().data
    category_ids = {row["slug"]: row["id"] for row in category_rows}
    items = []
    for rubro, category_slug, name, price, *description in source["items"]:
        items.append({
            "rubro": rubro, "category_id": category_ids[category_slug], "name": name,
            "normalized_name": normalized_name(name), "description": description[0] if description else None,
            "dine_in_price": price, "pickup_price": price,
            # TODO(owner): configure delivery_price per item; PRD prohibits inference.
            "delivery_price": None,
        })
    client.table("menu_items").upsert(items, on_conflict="category_id,normalized_name").execute()
    item_rows = client.table("menu_items").select("id,rubro,name").execute().data
    item_ids = {(row["rubro"], row["name"]): row["id"] for row in item_rows}

    for group in source["option_groups"]:
        group_data = {key: group[key] for key in ("rubro", "name", "required")}
        result = client.table("option_groups").upsert(group_data, on_conflict="rubro,name").execute()
        group_id = result.data[0]["id"]
        valid_option_names = {name for name, _ in group["options"]}

        # Clean out obsolete options for this group in Supabase
        existing_options = client.table("options").select("id, name").eq("option_group_id", group_id).execute().data
        for opt in existing_options:
            if opt["name"] not in valid_option_names:
                client.table("options").delete().eq("id", opt["id"]).execute()

        option_rows = [
            {"option_group_id": group_id, "name": name, "price_delta": price, "display_order": index}
            for index, (name, price) in enumerate(group["options"])
        ]
        client.table("options").upsert(option_rows, on_conflict="option_group_id,name").execute()
        links = [
            {"menu_item_id": item_ids[(group["rubro"], item_name)], "option_group_id": group_id}
            for item_name in group.get("applies_to", [])
        ]
        if links:
            client.table("menu_item_option_groups").upsert(
                links, on_conflict="menu_item_id,option_group_id"
            ).execute()


if __name__ == "__main__":
    data = json.loads((ROOT / "data/menu_seed.json").read_text(encoding="utf-8"))
    seed(get_client(), data)
    print(f"Seeded {len(data['categories'])} categories and {len(data['items'])} menu items.")
