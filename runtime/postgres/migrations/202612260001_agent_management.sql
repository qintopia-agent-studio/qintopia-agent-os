-- No initial privileges, production activation, publishing permission or scheduler.
CREATE TABLE IF NOT EXISTS qintopia_agent_os.agent_management_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key text NOT NULL,
    gateway_key text NOT NULL,
    gateway_version bigint NOT NULL,
    source_hash text NOT NULL CHECK (source_hash ~ '^[a-f0-9]{64}$'),
    link_id uuid NOT NULL REFERENCES qintopia_identity.source_identity_links(id),
    link_version bigint NOT NULL,
    requested_owner boolean NOT NULL,
    message_ref uuid NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    person_id uuid REFERENCES qintopia_identity.persons(id),
    owner_appointment uuid,
    verified_by uuid REFERENCES qintopia_identity.persons(id),
    verification_ref uuid,
    revoked_at timestamptz,
    UNIQUE (tenant_key, id),
    FOREIGN KEY (tenant_key, gateway_key)
        REFERENCES qintopia_identity.person_identity_gateways(tenant_key, gateway_key),
    FOREIGN KEY (tenant_key, owner_appointment)
        REFERENCES qintopia_agent_os.collaboration_appointments(tenant_key, id),
    CHECK ((person_id IS NULL AND verified_by IS NULL AND verification_ref IS NULL AND owner_appointment IS NULL)
        OR (person_id IS NOT NULL AND verified_by IS NOT NULL AND verification_ref IS NOT NULL
            AND requested_owner = (owner_appointment IS NOT NULL)))
);
CREATE UNIQUE INDEX IF NOT EXISTS agent_management_one_owner
    ON qintopia_agent_os.agent_management_requests(tenant_key)
    WHERE owner_appointment IS NOT NULL AND revoked_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS agent_management_current_link
    ON qintopia_agent_os.agent_management_requests(tenant_key, link_id)
    WHERE revoked_at IS NULL;

-- A delegation narrows verified membership to one version of a bound conversation.
CREATE TABLE IF NOT EXISTS qintopia_agent_os.agent_management_grants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key text NOT NULL,
    issuer uuid NOT NULL,
    recipient uuid NOT NULL,
    binding_id uuid NOT NULL REFERENCES qintopia_agent_os.collaboration_scope_bindings(id),
    binding_version bigint NOT NULL,
    capability text NOT NULL CHECK (capability IN ('group_operations','broadcast_plan')),
    actions text[] NOT NULL CHECK (cardinality(actions) > 0),
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_at timestamptz,
    FOREIGN KEY (tenant_key, issuer)
        REFERENCES qintopia_agent_os.agent_management_requests(tenant_key, id),
    FOREIGN KEY (tenant_key, recipient)
        REFERENCES qintopia_agent_os.agent_management_requests(tenant_key, id),
    CHECK (issuer <> recipient),
    CHECK ((capability = 'group_operations' AND actions <@ ARRAY['view','history']::text[])
        OR (capability = 'broadcast_plan' AND actions <@ ARRAY['view','change_time','pause','resume']::text[]))
);
CREATE UNIQUE INDEX IF NOT EXISTS agent_management_one_delegation
    ON qintopia_agent_os.agent_management_grants(tenant_key, recipient, binding_id, capability)
    WHERE revoked_at IS NULL;

-- Only typed changes, opaque references and proof hashes. No chat text or plaintext codes.
CREATE TABLE IF NOT EXISTS qintopia_agent_os.agent_management_proposals (
    operation_id uuid PRIMARY KEY,
    tenant_key text NOT NULL REFERENCES qintopia_agent_os.collaboration_tenants(tenant_key),
    actor_hash text NOT NULL,
    expected_version bigint NOT NULL,
    change jsonb NOT NULL,
    change_hash text NOT NULL,
    proof_hash text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    confirmed_by_message uuid UNIQUE,
    confirmed_at timestamptz,
    result jsonb,
    CHECK ((confirmed_by_message IS NULL AND confirmed_at IS NULL AND result IS NULL)
         OR (confirmed_by_message IS NOT NULL AND confirmed_at IS NOT NULL AND result IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS agent_management_actor_history
    ON qintopia_agent_os.agent_management_proposals(tenant_key, actor_hash, confirmed_at DESC);

INSERT INTO qintopia_agent_os.schema_change_log
    (schema_version,migration_name,summary,design_doc_path,metadata)
VALUES ('2026-12-26.001','202612260001_agent_management.sql',
    'Verified QiWe applications, scoped delegations and single-use private management proposals.',
    'runtime/postgres/docs/data-design/2026-12-26-agent-management.md',
    '{"external_effects":false,"bootstrap_grants":false}')
ON CONFLICT (schema_version) DO NOTHING;
