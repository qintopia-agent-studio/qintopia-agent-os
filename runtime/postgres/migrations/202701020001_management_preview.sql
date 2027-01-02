-- A management declaration has no callable work item. Only a reviewed registration
-- can add actions. Applying the migration again must not override activation.
INSERT INTO qintopia_agent_os.capabilities
    (capability_key, provider_agent, display_name, allowed_callers, enabled, metadata)
VALUES ('daily_news', 'person_foundation', '每日新闻', ARRAY['erhua'], false,
        '{"delegable_actions":{"view":"查看计划","preview":"试稿","change_time":"调整时间和周期",
            "configure":"修改内容与模板","pause":"暂停","resume":"恢复"}}')
ON CONFLICT (capability_key) DO NOTHING;

-- One projection for both the broker and the grant write guard.
CREATE OR REPLACE VIEW qintopia_agent_os.management_delegations AS
SELECT capability_key, display_name, metadata->'delegable_actions' AS actions, updated_at
FROM qintopia_agent_os.capabilities
WHERE enabled AND provider_agent='person_foundation' AND 'erhua'=ANY(allowed_callers)
  AND cardinality(allowed_work_item_types)=0
  AND capability_key NOT IN ('group_operations','broadcast_plan')
  AND capability_key ~ '^[a-z][a-z0-9_]{0,63}$'
  AND jsonb_typeof(metadata->'delegable_actions')='object'
  AND metadata->'delegable_actions' ? 'view'
  AND btrim(display_name)<>''
  AND NOT EXISTS (
      SELECT 1 FROM jsonb_each(CASE WHEN jsonb_typeof(metadata->'delegable_actions')='object'
           THEN metadata->'delegable_actions' ELSE '{}'::jsonb END) a
      WHERE a.key !~ '^[a-z][a-z0-9_]{0,63}$'
         OR jsonb_typeof(a.value)<>'string' OR btrim(a.value #>> '{}')=''
  )
  AND NOT (metadata->'delegable_actions' ?| ARRAY['grant','revoke','publish','approve_publish']);

ALTER TABLE qintopia_agent_os.agent_management_grants
    DROP CONSTRAINT IF EXISTS agent_management_grants_capability_check,
    DROP CONSTRAINT IF EXISTS agent_management_grants_check1,
    DROP CONSTRAINT IF EXISTS agent_management_grants_scoped_actions,
    ADD CONSTRAINT agent_management_grants_scoped_actions CHECK (
        CASE capability
          WHEN 'group_operations' THEN actions <@ ARRAY['view','history']::text[]
          WHEN 'broadcast_plan' THEN actions <@ ARRAY['view','change_time','pause','resume']::text[]
          ELSE array_position(actions,NULL) IS NULL AND 'view'=ANY(actions)
        END
    );

-- CHECK cannot reference another table. Lock the registration through commit.
CREATE OR REPLACE FUNCTION qintopia_agent_os.check_management_delegation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.capability NOT IN ('group_operations','broadcast_plan') THEN
        PERFORM 1 FROM qintopia_agent_os.management_delegations
          WHERE capability_key=NEW.capability AND actions ?& NEW.actions FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'unregistered management action' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS management_delegation_guard ON qintopia_agent_os.agent_management_grants;
CREATE TRIGGER management_delegation_guard
BEFORE INSERT OR UPDATE OF capability, actions, revoked_at ON qintopia_agent_os.agent_management_grants
FOR EACH ROW WHEN (NEW.revoked_at IS NULL)
EXECUTE FUNCTION qintopia_agent_os.check_management_delegation();

-- Only accepted private previews can support quoted consent.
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
