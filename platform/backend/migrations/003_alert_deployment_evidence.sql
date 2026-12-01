-- Apply after migration 002, with API and worker stopped.
BEGIN;
ALTER TABLE alert_events ADD COLUMN deployment_evidence JSONB;
COMMIT;
