-- Extend the existing grant vocabulary without promoting any simulated grant.
ALTER TABLE qintopia_agent_os.agent_management_grants
    DROP CONSTRAINT IF EXISTS agent_management_grants_capability_check,
    DROP CONSTRAINT IF EXISTS agent_management_grants_check1,
    DROP CONSTRAINT IF EXISTS agent_management_grants_scoped_actions,
    ADD CONSTRAINT agent_management_grants_scoped_actions CHECK (
        (capability = 'group_operations' AND actions <@ ARRAY['view','history']::text[])
        OR (capability = 'broadcast_plan' AND actions <@ ARRAY['view','change_time','pause','resume']::text[])
        OR (capability = 'daily_news' AND 'view' = ANY(actions)
            AND actions <@ ARRAY['view','create','change_time','edit_content','pause','resume','preview','result']::text[])
    );

-- Natural consent is limited to news proposals with an accepted private preview.
-- Retain no raw delivery identifiers, private message bodies or sample articles.
ALTER TABLE qintopia_agent_os.agent_management_proposals
    ADD COLUMN IF NOT EXISTS news_preview_accepted_at timestamptz,
    ADD COLUMN IF NOT EXISTS news_delivery_hash text,
    ADD COLUMN IF NOT EXISTS news_delivery_alias_hash text,
    DROP CONSTRAINT IF EXISTS agent_management_news_preview_ack,
    ADD CONSTRAINT agent_management_news_preview_ack CHECK (
        (news_preview_accepted_at IS NULL AND news_delivery_hash IS NULL AND news_delivery_alias_hash IS NULL)
        OR (news_preview_accepted_at IS NOT NULL AND news_delivery_hash IS NOT NULL
            AND news_delivery_hash ~ '^[0-9a-f]{64}$'
            AND (news_delivery_alias_hash IS NULL OR
                (news_delivery_alias_hash ~ '^[0-9a-f]{64}$' AND news_delivery_alias_hash <> news_delivery_hash))
            AND news_preview_accepted_at >= created_at AND news_preview_accepted_at < expires_at
            AND (confirmed_at IS NULL OR news_preview_accepted_at < confirmed_at)
            AND coalesce((change->>'action' = 'news'
                OR (change->>'action' = 'grant' AND change#>>'{intent,capability}' = 'daily_news')
                OR (change->>'action' = 'revoke' AND change#>>'{before,capability}' = 'daily_news'))
                AND (change->>'display_hash') ~ '^[0-9a-f]{64}$', false))
    );
CREATE UNIQUE INDEX IF NOT EXISTS agent_management_news_delivery
    ON qintopia_agent_os.agent_management_proposals (tenant_key, news_delivery_hash)
    WHERE news_delivery_hash IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS agent_management_news_delivery_alias
    ON qintopia_agent_os.agent_management_proposals (tenant_key, news_delivery_alias_hash)
    WHERE news_delivery_alias_hash IS NOT NULL;

INSERT INTO qintopia_agent_os.capabilities
    (capability_key,provider_agent,display_name,description,allowed_callers,allowed_work_item_types,
     risk_level,review_policy,input_schema,output_schema,enabled,metadata)
VALUES ('erhua.daily_news','erhua','每日新闻','One version-bound, source-checked news edition per scheduled plan.',
    ARRAY['system'],ARRAY['space_automation_run'],'high','space_admin_confirmation',
    '{"type":"object","required":["settings","binding","binding_version"]}',
    '{"external_send":true,"target":"derived_from_space","ambiguous_retry":false}',false,
    '{"space_invocable":true,"space_scope_binding":"work_item_space_id","invocation_boundary":"erhua.execute_space_business",
      "space_execution_recipe":"daily_news_v1","direct_chat_invocation":false,"enablement":"owner_review_required"}')
ON CONFLICT (capability_key) DO NOTHING;

-- Durable reservation before any send. The existing work item events own the outcome.
CREATE TABLE IF NOT EXISTS qintopia_agent_os.daily_news_editions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key text NOT NULL REFERENCES qintopia_agent_os.collaboration_tenants(tenant_key),
    space_id uuid NOT NULL REFERENCES qintopia_messages.conversations(id),
    plan_key text NOT NULL CHECK (plan_key ~ '^daily_news[.][a-f0-9]{32}$'),
    business_date date NOT NULL,
    work_item_id uuid NOT NULL UNIQUE,
    artifact_id uuid NOT NULL UNIQUE REFERENCES qintopia_agent_os.artifacts(id),
    attempt_id uuid NOT NULL UNIQUE,
    item_keys text[] NOT NULL CHECK (cardinality(item_keys) > 0),
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (work_item_id,space_id) REFERENCES qintopia_agent_os.work_items(id,space_id),
    UNIQUE (space_id,plan_key,business_date)
);

INSERT INTO qintopia_agent_os.schema_change_log
    (schema_version,migration_name,summary,design_doc_path,metadata)
VALUES ('2026-12-26.002','202612260002_daily_news.sql','Scoped news plans and one-shot group edition reservations.',
    'runtime/postgres/docs/data-design/2026-12-26-daily-news.md',
    '{"external_effects":false,"bootstrap_grants":false}')
ON CONFLICT (schema_version) DO NOTHING;
