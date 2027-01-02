-- Extend the existing grant vocabulary without promoting any simulated grant.
ALTER TABLE qintopia_agent_os.agent_management_grants
    DROP CONSTRAINT IF EXISTS agent_management_grants_capability_check,
    DROP CONSTRAINT IF EXISTS agent_management_grants_check1,
    DROP CONSTRAINT IF EXISTS agent_management_grants_scoped_actions,
    ADD CONSTRAINT agent_management_grants_scoped_actions CHECK (
        (capability = 'group_operations' AND actions <@ ARRAY['view','history']::text[])
        OR (capability = 'broadcast_plan' AND actions <@ ARRAY['view','change_time','pause','resume']::text[])
        OR (capability = 'daily_news' AND 'view' = ANY(actions)
            AND actions <@ ARRAY['view','change_time','configure','pause','resume','preview']::text[])
    );

-- Natural consent is limited to news proposals with an accepted private preview.
-- Retain no raw delivery identifiers, private message bodies or sample articles.
ALTER TABLE qintopia_agent_os.agent_management_proposals
    ADD COLUMN IF NOT EXISTS management_preview_accepted_at timestamptz,
    ADD COLUMN IF NOT EXISTS management_delivery_hash text,
    ADD COLUMN IF NOT EXISTS management_delivery_alias_hash text,
    DROP CONSTRAINT IF EXISTS agent_management_preview_ack,
    ADD CONSTRAINT agent_management_preview_ack CHECK (
        (management_preview_accepted_at IS NULL AND management_delivery_hash IS NULL AND management_delivery_alias_hash IS NULL)
        OR (management_preview_accepted_at IS NOT NULL AND management_delivery_hash IS NOT NULL
            AND management_delivery_hash ~ '^[0-9a-f]{64}$'
            AND (management_delivery_alias_hash IS NULL OR
                (management_delivery_alias_hash ~ '^[0-9a-f]{64}$' AND management_delivery_alias_hash <> management_delivery_hash))
            AND management_preview_accepted_at >= created_at AND management_preview_accepted_at < expires_at
            AND (confirmed_at IS NULL OR management_preview_accepted_at < confirmed_at)
            AND coalesce((change->>'display_hash') ~ '^[0-9a-f]{64}$', false))
    );

ALTER TABLE qintopia_messages.raw_events
    ADD COLUMN IF NOT EXISTS management_turn_id uuid,
    ADD COLUMN IF NOT EXISTS management_previous_turn_id uuid;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'qintopia_messages.raw_events'::regclass
          AND conname = 'raw_events_management_turn_check'
    ) THEN
        ALTER TABLE qintopia_messages.raw_events
            ADD CONSTRAINT raw_events_management_turn_check CHECK (
                (management_turn_id IS NULL AND management_previous_turn_id IS NULL)
                OR (
                    ingress_auth_verified IS TRUE
                    AND management_turn_id IS NOT NULL
                    AND management_turn_id::text ~ '^.{14}4...-[89ab]'
                    AND (
                        management_previous_turn_id IS NULL
                        OR (
                            management_previous_turn_id <> management_turn_id
                            AND management_previous_turn_id::text ~ '^.{14}4...-[89ab]'
                        )
                    )
                )
            ) NOT VALID;
    END IF;
END;
$$;

INSERT INTO qintopia_agent_os.schema_change_log
    (schema_version, migration_name, summary, design_doc_path, metadata)
VALUES ('2027-01-02.001', '202701020001_management_preview.sql',
    'Bind management delegation previews to trusted private messages and receipts.',
    'runtime/postgres/docs/data-design/2027-01-02-management-preview.md',
    '{"external_effects":false,"bootstrap_grants":false}')
ON CONFLICT (schema_version) DO NOTHING;
