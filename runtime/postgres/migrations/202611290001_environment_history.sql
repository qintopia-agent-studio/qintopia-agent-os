-- Design: runtime/postgres/docs/data-design/2026-11-29-sensor-history.md
CREATE SCHEMA IF NOT EXISTS qintopia_environment;
REVOKE ALL ON SCHEMA qintopia_environment FROM PUBLIC;

CREATE TABLE IF NOT EXISTS qintopia_environment.observations (
    device_id text NOT NULL,
    code text NOT NULL CHECK (code IN ('temp_current', 'humidity_value')),
    reported_ms bigint NOT NULL CHECK (reported_ms > 0),
    area text NOT NULL,
    raw_value bigint NOT NULL,
    value numeric,
    unit text,
    source text NOT NULL,
    inserted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, code, reported_ms),
    CHECK ((value IS NULL) = (unit IS NULL))
);
CREATE INDEX IF NOT EXISTS observations_day ON qintopia_environment.observations(area, reported_ms);
CREATE TABLE IF NOT EXISTS qintopia_environment.conflicts (
    device_id text NOT NULL, code text NOT NULL, reported_ms bigint NOT NULL,
    existing_raw bigint NOT NULL, incoming_raw bigint NOT NULL, source text NOT NULL,
    noticed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, code, reported_ms, incoming_raw),
    FOREIGN KEY (device_id, code, reported_ms)
        REFERENCES qintopia_environment.observations(device_id, code, reported_ms)
);
CREATE TABLE IF NOT EXISTS qintopia_environment.unit_reports (
    device_id text NOT NULL, code text NOT NULL, reported_ms bigint NOT NULL, setting text NOT NULL,
    PRIMARY KEY (device_id, code, reported_ms)
);
CREATE TABLE IF NOT EXISTS qintopia_environment.coverage (
    device_id text NOT NULL, area text NOT NULL, start_ms bigint NOT NULL, end_ms bigint NOT NULL,
    source text NOT NULL, checked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, area, start_ms, end_ms, source),
    CHECK (start_ms < end_ms)
);
CREATE INDEX IF NOT EXISTS coverage_day ON qintopia_environment.coverage(area, end_ms);
CREATE TABLE IF NOT EXISTS qintopia_environment.progress (
    device_id text PRIMARY KEY, next_ms bigint NOT NULL, area text NOT NULL, cloud_floor_ms bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS qintopia_environment.sync_failures (
    device_id text PRIMARY KEY, area text NOT NULL, start_ms bigint NOT NULL, end_ms bigint NOT NULL,
    error_code text NOT NULL, observed_at timestamptz NOT NULL DEFAULT now(), CHECK (start_ms < end_ms)
);

INSERT INTO qintopia_agent_os.schema_change_log
    (schema_version, migration_name, summary, design_doc_path, metadata)
VALUES ('2026-11-29.001', '202611290001_environment_history.sql',
        'Store device reports, unit evidence, conflict and per-device coverage.',
        'runtime/postgres/docs/data-design/2026-11-29-sensor-history.md',
        '{"external_sends":false,"bootstrap_grants":false}'::jsonb)
ON CONFLICT (schema_version) DO NOTHING;
