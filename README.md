# Las Rondas backend

FastAPI backend for the Las Rondas WhatsApp ordering and operations system. Supabase PostgreSQL is the source of truth; the Groq integration is limited to conversation and approved tool selection.

## Setup

1. Use Python 3.12+ and install the project dependencies:

   ```bash
   uv sync --all-groups
   ```

2. Copy `.env.example` to `.env` and configure secrets. Never commit `.env`.

3. Apply database migrations sequentially to the Supabase PostgreSQL database:

   - `migrations/0001_initial_schema.sql`
   - `migrations/0002_session_explicit_rubro.sql`
   - `migrations/0003_cart_price_snapshots.sql`
   - `migrations/0004_phase5b_orders.sql`
   - `migrations/0005_phase5c_payments.sql`
   - `migrations/0006_phase6_reservations.sql`
   - `migrations/0007_phase7_operational_controls.sql`
   - `migrations/0008_phase7b_reporting.sql`
   - `migrations/0009_phase8_feedback.sql`
   - `migrations/0010_feedback_recovery.sql`

4. Seed both supplied menus:

   ```bash
   uv run python scripts/seed_menu.py
   ```

5. Start the API:

   ```bash
   uv run uvicorn app.main:app --reload
   ```

6. Run automated tests:

   ```bash
   uv run pytest
   ```

`delivery_price` is intentionally left null for every menu item until the owner provides delivery-specific values. Bank details, delivery-fee policy, and the staff WhatsApp recipient are configuration placeholders. Set `DELIVERY_FEE` to configure a flat delivery fee for checkout.

## WhatsApp webhook

Configure Meta's callback URL as `/webhooks/whatsapp`. `META_VERIFY_TOKEN` is required for the GET subscription challenge. Set `META_APP_SECRET` to require `X-Hub-Signature-256` validation on POST callbacks (mandatory in production). `META_ACCESS_TOKEN` and `META_PHONE_NUMBER_ID` are required for outbound WhatsApp messages.

## Groq conversation layer

Set `GROQ_API_KEY` and `GROQ_MODEL` to enable text-message conversation processing. `GROQ_TIMEOUT_SECONDS`, `MAX_TOOL_ROUNDS`, and `MAX_CONVERSATION_HISTORY_MESSAGES` bound provider requests and session context. Without Groq configuration, webhook ingestion remains active but does not generate an AI response.

## Staff API

Set `STAFF_API_KEY` to enable the `/staff` operational management endpoints (payment review, reservation review, menu availability toggle, busy mode control, escalation management). Requests must supply `Authorization: Bearer <STAFF_API_KEY>`.

## Durable Feedback Recovery

Customer feedback requests are persisted in `customer_feedback` with a `scheduled_for` timestamp. A background recovery loop processes due pending feedback across application restarts. Atomic database claims ensure multi-instance execution safety without duplicate messages.

## Google Sheets Reporting

Set `GOOGLE_SHEETS_SPREADSHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_JSON` to enable real-time export of orders and reservations via `gspread`. Idempotent row lookup by entity ID prevents duplicate rows on retry. Unconfigured deployments degrade gracefully without affecting order or reservation state.


