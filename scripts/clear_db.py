import asyncio
import os
import sys
from pathlib import Path

# Add project root to python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings


async def clear_database() -> None:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        print("Supabase credentials not configured in environment; skipping remote database clear.")
        return

    key = settings.supabase_service_role_key.get_secret_value() if hasattr(settings.supabase_service_role_key, "get_secret_value") else str(settings.supabase_service_role_key)
    try:
        from supabase import create_client
        client = create_client(str(settings.supabase_url), key)
        
        # Operational tables in reverse dependency order
        tables_to_clear = [
            "audit_events",
            "webhook_events",
            "escalations",
            "feedback",
            "payments",
            "payment_proofs",
            "order_items",
            "orders",
            "cart_items",
            "sessions",
            "carts",
            "reservations",
            "customers",
        ]

        print("Clearing operational database tables in Supabase...")
        try:
            client.table("sessions").update({"active_cart_id": None}).neq("id", "00000000-0000-0000-0000-000000000000").execute()
        except Exception:
            pass

        for table in tables_to_clear:
            try:
                # Delete all rows where id is not null / neq 0000...
                res = client.table(table).delete().neq("id", "00000000-0000-0000-0000-000000000000").execute()
                print(f"Cleared table '{table}'")
            except Exception as e:
                print(f"Warning clearing table '{table}': {e}")
                
        print("Successfully cleared all operational data tables in database.")
    except Exception as e:
        print(f"Error connecting to Supabase: {e}")

if __name__ == "__main__":
    asyncio.run(clear_database())
