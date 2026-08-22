-- Phase 8 Durable Feedback Recovery Schema Extension

ALTER TABLE customer_feedback ADD COLUMN IF NOT EXISTS customer_phone text;
ALTER TABLE customer_feedback ADD COLUMN IF NOT EXISTS scheduled_for timestamptz DEFAULT now();

CREATE INDEX IF NOT EXISTS customer_feedback_due_idx ON customer_feedback (status, scheduled_for) WHERE status = 'pending';
