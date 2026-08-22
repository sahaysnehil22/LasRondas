# Las Rondas WhatsApp Restaurant System - Production & Deployment Guide

This guide covers deployment, environment configuration, database migrations, webhook setup, testing, and production security checklists for Las Rondas.

---

## 1. Required Environment Variables

The application expects key configuration variables. Define these in your environment or `.env` file:

```env
APP_ENV=production
LOG_LEVEL=INFO
TIMEZONE=America/Lima

# Supabase PostgreSQL Database (Required for production persistence)
SUPABASE_URL=https://your-supabase-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-supabase-service-role-key

# Meta WhatsApp Cloud API Integration
META_VERIFY_TOKEN=your_custom_webhook_verify_token
META_APP_SECRET=your_meta_app_secret
META_ACCESS_TOKEN=your_meta_system_user_access_token
META_PHONE_NUMBER_ID=your_whatsapp_phone_number_id
META_GRAPH_API_VERSION=v22.0

# Groq LLM Agent Integration
GROQ_API_KEY=gsk_your_groq_api_key_here
GROQ_MODEL=llama-3.3-70b-versatile

# Staff API Authentication (Required for staff operations)
STAFF_API_KEY=a-strong-random-secret-key
```

> **IMPORTANT**: `META_APP_SECRET` is required in production/staging for webhook signature validation. Without it, webhook requests will be rejected.

---

## 2. Optional Environment Variables

```env
# Operational & Business Pricing Defaults
ORDER_CHANGE_WINDOW_MINUTES=5
MAX_CART_ITEM_QUANTITY=20
YAPE_NUMBER=912057138
BANK_TRANSFER_DETAILS=BCP Soles: 193-12345678-0-12 (CCI: 00219300123456780123)

# Delivery Fee (PEN) — required for delivery checkout
DELIVERY_FEE=5.00

# Staff WhatsApp notification recipient
WHATSAPP_ADMIN_RECIPIENT=+51912345678

# Optional Google Sheets Reporting Layer (Phase 7B — placeholder, not yet implemented)
GOOGLE_SHEETS_SPREADSHEET_ID=your_spreadsheet_id_here
GOOGLE_SERVICE_ACCOUNT_JSON={"type":"service_account","project_id":"..."}
```

---

## 3. Supabase Setup & Database Migrations

Deploy database migrations in sequential order against your Supabase PostgreSQL database:

```bash
# Apply migrations sequentially:
migrations/0001_initial_schema.sql
migrations/0002_session_explicit_rubro.sql
migrations/0003_cart_price_snapshots.sql
migrations/0004_phase5b_orders.sql
migrations/0005_phase5c_payments.sql
migrations/0006_phase6_reservations.sql
migrations/0007_phase7_operational_controls.sql
migrations/0008_phase7b_reporting.sql
migrations/0009_phase8_feedback.sql
migrations/0010_feedback_recovery.sql
```

Using Supabase CLI:
```bash
npx supabase migration up
```

---

## 4. Menu Seeding

Seed the initial menu data (Rubros: Cevicheria and Carnes y Parrillas):

```bash
python3 -m scripts.seed_menu
```

---

## 5. Meta WhatsApp Webhook Configuration

1. In the Meta Developer Portal under your WhatsApp App -> Webhook:
   - **Callback URL**: `https://api.yourdomain.com/webhooks/whatsapp`
   - **Verify Token**: Must match `META_VERIFY_TOKEN`.
2. Subscribe to the `messages` webhook field.
3. Set `META_APP_SECRET` to your app's secret key for `X-Hub-Signature-256` validation (mandatory in production).

---

## 6. Groq LLM Configuration

Ensure your `GROQ_API_KEY` has active quota for `llama-3.3-70b-versatile`. Tool calling and conversational bounds are pre-configured in `app/services/groq.py` and `app/tools/registry.py`.

---

## 7. Staff API

The `/staff/` API provides authenticated endpoints for operational actions:

- `POST /staff/payments/review` — Approve or reject payments
- `GET /staff/payments/pending` — List pending payment reviews
- `POST /staff/reservations/review` — Confirm or reject reservations
- `GET /staff/reservations/pending` — List pending reservation reviews
- `POST /staff/menu/availability` — Mark items available/unavailable
- `POST /staff/busy-mode` — Enable/disable busy mode
- `POST /staff/orders/transition` — Transition order status
- `POST /staff/escalations/action` — Acknowledge or resolve escalations
- `GET /staff/escalations` — List escalations (optional status filter)

All staff endpoints require `Authorization: Bearer <STAFF_API_KEY>`.

---

## 8. Google Sheets Reporting

`GoogleSheetsReportingProvider` uses `gspread` to export orders to an "Orders" worksheet and reservations to a "Reservations" worksheet in real-time.

- **Idempotency**: Lookup by Order ID / Reservation ID in Column A prevents duplicate rows on sync retries.
- **Graceful Degradation**: If `GOOGLE_SHEETS_SPREADSHEET_ID` or `GOOGLE_SERVICE_ACCOUNT_JSON` is missing, export calls degrade safely without raising exceptions or rolling back database transactions.

---

## 9. Durable Feedback Recovery

- **Scheduling**: Triggered when an order reaches `DELIVERED`, `PICKED_UP`, or `COMPLETED`. A record is persisted in `customer_feedback` with status `PENDING` and a `scheduled_for` timestamp.
- **Durable Recovery**: An automated background recovery loop polls for due pending feedback across application restarts. Atomic database claims ensure multi-instance execution safety without duplicate WhatsApp messages.
- **Low-Rating Escalation**: Ratings 1 or 2 automatically create a staff escalation.

---

## 10. Local Development & Testing

Run automated tests and quality checks:

```bash
# Run ruff code linter & formatter checks
python3 -m ruff check .

# Run complete pytest suite
python3 -m pytest

# Run Python compilation check
python3 -m compileall -q app scripts
```

Start the FastAPI application locally:
```bash
uvicorn app.main:app --reload --port 8000
```

---

## 11. Production Deployment & Security Checklist

- [x] **No Hardcoded Credentials**: Verify `.env` is listed in `.gitignore`.
- [x] **HTTPS TLS Encryption**: Ensure reverse proxy (Nginx / Cloudflare / AWS ALB) forces HTTPS.
- [x] **Webhook Signature Validation**: `META_APP_SECRET` is required in production. Without it, webhook POSTs are rejected.
- [x] **Staff API Authentication**: `STAFF_API_KEY` required for all staff operational endpoints.
- [x] **Webhook Idempotency**: Handled via event claiming in Supabase.
- [x] **Database Constraints**: `unique(order_id)` on `customer_feedback`, idempotency keys on orders and reservations.
- [x] **Readiness Check**: `/health` endpoint reports `not_ready` in production when core dependencies are missing.
- [x] **Log Sanitization**: Structured logs exclude API keys, credentials, and access tokens.
