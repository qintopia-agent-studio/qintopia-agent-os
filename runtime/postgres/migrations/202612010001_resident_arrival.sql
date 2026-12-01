CREATE TABLE IF NOT EXISTS qintopia_agent_os.resident_arrival_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    target_id uuid NOT NULL UNIQUE REFERENCES qintopia_agent_os.welcome_targets(id),
    tenant_key text NOT NULL REFERENCES qintopia_agent_os.collaboration_tenants(tenant_key),
    profile text NOT NULL CHECK (profile ~ '^[a-z][a-z0-9_-]{0,63}$'),
    authority_person uuid NOT NULL REFERENCES qintopia_identity.persons(id),
    authority_grant uuid NOT NULL,
    resource_ref text NOT NULL,
    resource_sha256 text NOT NULL CHECK (resource_sha256 ~ '^[a-f0-9]{64}$'),
    enabled boolean NOT NULL DEFAULT false,
    activated_at timestamptz NOT NULL,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0)
);

CREATE TABLE IF NOT EXISTS qintopia_agent_os.resident_arrival_scan_cursors (
    tenant_key text NOT NULL REFERENCES qintopia_agent_os.collaboration_tenants(tenant_key),
    profile text NOT NULL,
    after_case uuid,
    PRIMARY KEY (tenant_key, profile)
);

CREATE TABLE IF NOT EXISTS qintopia_agent_os.resident_arrival_runs (
    case_id uuid PRIMARY KEY REFERENCES qintopia_agent_os.welcome_cases(id),
    route_id uuid NOT NULL REFERENCES qintopia_agent_os.resident_arrival_routes(id),
    work_item_id uuid NOT NULL UNIQUE REFERENCES qintopia_agent_os.work_items(id),
    destination_basis jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS qintopia_agent_os.resident_arrival_parts (
    case_id uuid NOT NULL REFERENCES qintopia_agent_os.resident_arrival_runs(case_id),
    part text NOT NULL CHECK (part IN ('text', 'image')),
    status text NOT NULL CHECK (status IN ('prepared', 'sending', 'sent', 'unknown')),
    content_hash text NOT NULL CHECK (content_hash ~ '^[a-f0-9]{64}$'),
    artifact_id uuid REFERENCES qintopia_agent_os.artifacts(id),
    attempt_id uuid NOT NULL UNIQUE,
    profile text NOT NULL,
    receipt_hash text CHECK (receipt_hash ~ '^[a-f0-9]{64}$'),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, part),
    CHECK ((part = 'image') = (artifact_id IS NOT NULL)),
    CHECK (status <> 'sent' OR receipt_hash IS NOT NULL)
);

INSERT INTO qintopia_agent_os.capabilities
    (capability_key, provider_agent, display_name, allowed_callers,
     allowed_work_item_types, risk_level, review_policy, enabled)
VALUES ('resident_arrival.forward', 'erhua', '排房入住预告与补卡',
    ARRAY[]::text[], ARRAY['welcome_delivery'], 'high', 'scoped_standing_authorization', false)
ON CONFLICT (capability_key) DO NOTHING;

INSERT INTO qintopia_agent_os.schema_change_log
    (schema_version, migration_name, summary, design_doc_path, metadata)
VALUES ('2026-12-01.001', '202612010001_resident_arrival.sql',
    'Add disabled building routes and per-stay arrival text/card receipts',
    'docs/data-design/2026-12-01-resident-arrival.md',
    '{"change_type":"additive","external_execution_enabled":false}'::jsonb)
ON CONFLICT (schema_version) DO NOTHING;
