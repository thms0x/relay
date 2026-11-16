-- Stop webhook writers and back up the database before applying this migration.
-- A failure rolls back every change, including the old uniqueness rule.
BEGIN;
LOCK TABLE incidents IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM incidents
        WHERE alert_started_at IS NOT NULL
        GROUP BY alert_fingerprint, alert_started_at
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Duplicate alert occurrences exist; reconcile their history before retrying migration 001';
    END IF;
END $$;

ALTER TABLE incidents
    ADD COLUMN alert_ended_at timestamptz,
    ADD COLUMN resolved_at timestamptz,
    ADD COLUMN first_received_at timestamptz,
    ADD COLUMN last_received_at timestamptz;

-- Only the creation timestamp survives for legacy receipts. Do not invent
-- historical end/resolution times or occurrence identities for NULL starts.
UPDATE incidents SET first_received_at = created_at, last_received_at = created_at;
ALTER TABLE incidents
    ALTER COLUMN first_received_at SET NOT NULL,
    ALTER COLUMN first_received_at SET DEFAULT now(),
    ALTER COLUMN last_received_at SET NOT NULL,
    ALTER COLUMN last_received_at SET DEFAULT now(),
    ADD CONSTRAINT uq_incidents_occurrence UNIQUE (alert_fingerprint, alert_started_at);
DROP INDEX uq_incidents_active_fingerprint;

CREATE TABLE incident_events (
    id uuid PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES incidents(id),
    status varchar(30) NOT NULL,
    outcome varchar(30) NOT NULL,
    alert_ended_at timestamptz,
    received_at timestamptz NOT NULL,
    alert_labels jsonb NOT NULL,
    alert_annotations jsonb NOT NULL
);
CREATE INDEX ix_incident_events_incident_id ON incident_events(incident_id);
COMMIT;
