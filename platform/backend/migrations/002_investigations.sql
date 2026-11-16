-- Apply after migration 001, with API and worker stopped. All changes are atomic.
BEGIN;
LOCK TABLE incidents, incident_events IN ACCESS EXCLUSIVE MODE;
ALTER TABLE incidents RENAME TO alerts;
ALTER TABLE alerts RENAME COLUMN alert_fingerprint TO fingerprint;
ALTER TABLE alerts RENAME COLUMN alert_started_at TO started_at;
ALTER TABLE alerts RENAME COLUMN alert_ended_at TO ended_at;
ALTER TABLE alerts RENAME COLUMN alert_labels TO labels;
ALTER TABLE alerts RENAME COLUMN alert_annotations TO annotations;
ALTER TABLE alerts RENAME CONSTRAINT uq_incidents_occurrence TO uq_alerts_occurrence;
ALTER TABLE alerts RENAME CONSTRAINT incidents_pkey TO alerts_pkey;
UPDATE alerts SET status = 'firing' WHERE status = 'open';
ALTER TABLE incident_events RENAME TO alert_events;
ALTER TABLE alert_events RENAME COLUMN incident_id TO alert_id;
ALTER TABLE alert_events RENAME COLUMN alert_ended_at TO ended_at;
ALTER TABLE alert_events RENAME COLUMN alert_labels TO labels;
ALTER TABLE alert_events RENAME COLUMN alert_annotations TO annotations;
ALTER TABLE alert_events RENAME CONSTRAINT incident_events_pkey TO alert_events_pkey;
ALTER INDEX ix_incident_events_incident_id RENAME TO ix_alert_events_alert_id;
CREATE TABLE investigations (
	id UUID NOT NULL,
	title VARCHAR(255) NOT NULL,
	window_start TIMESTAMP WITH TIME ZONE NOT NULL,
	window_end TIMESTAMP WITH TIME ZONE NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	request_key UUID NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_investigation_window CHECK (window_end > window_start AND window_end <= window_start + interval '24 hours'),
	UNIQUE (request_key)
);
CREATE TABLE investigation_alerts (
	investigation_id UUID NOT NULL,
	alert_id UUID NOT NULL,
	PRIMARY KEY (investigation_id, alert_id),
	FOREIGN KEY(investigation_id) REFERENCES investigations (id),
	FOREIGN KEY(alert_id) REFERENCES alerts (id)
);
CREATE INDEX ix_investigation_alerts_alert_id ON investigation_alerts (alert_id);
CREATE TABLE investigation_runs (
	id UUID NOT NULL,
	investigation_id UUID NOT NULL,
	number INTEGER NOT NULL,
	status VARCHAR(30) NOT NULL,
	request_key UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	started_at TIMESTAMP WITH TIME ZONE,
	finished_at TIMESTAMP WITH TIME ZONE,
	heartbeat_at TIMESTAMP WITH TIME ZONE,
	worker_token UUID,
	input_snapshot JSONB NOT NULL,
	model VARCHAR,
	usage JSONB,
	analysis VARCHAR,
	error JSONB,
	PRIMARY KEY (id),
	CONSTRAINT uq_investigation_run_number UNIQUE (investigation_id, number),
	CONSTRAINT ck_run_status CHECK (status IN ('queued', 'running', 'completed', 'failed')),
	FOREIGN KEY(investigation_id) REFERENCES investigations (id),
	UNIQUE (request_key)
);
CREATE INDEX ix_investigation_runs_investigation_id ON investigation_runs (investigation_id);
CREATE INDEX ix_runs_queue ON investigation_runs (status, created_at);
CREATE UNIQUE INDEX uq_investigation_active_run ON investigation_runs (investigation_id) WHERE status IN ('queued', 'running');
CREATE TABLE investigation_evidence (
	id UUID NOT NULL,
	run_id UUID NOT NULL,
	sequence INTEGER NOT NULL,
	source VARCHAR(100) NOT NULL,
	name VARCHAR(100) NOT NULL,
	arguments JSONB NOT NULL,
	result JSONB,
	error JSONB,
	started_at TIMESTAMP WITH TIME ZONE NOT NULL,
	finished_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT uq_run_evidence_sequence UNIQUE (run_id, sequence),
	FOREIGN KEY(run_id) REFERENCES investigation_runs (id)
);
CREATE INDEX ix_investigation_evidence_run_id ON investigation_evidence (run_id);
COMMIT;
