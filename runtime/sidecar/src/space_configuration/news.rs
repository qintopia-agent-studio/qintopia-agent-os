//! Narrow entry after a verified Person proposal. Never fabricate a group session.
use super::*;
use crate::daily_news::{
    plans::{Plan, Tx},
    Input, CAPABILITY,
};
use anyhow::ensure;

fn mentions_news(values: &Value) -> bool {
    values.as_array().is_some_and(|items| {
        items
            .iter()
            .any(|v| v.as_str().is_some_and(|s| s.trim() == CAPABILITY))
    })
}

pub(super) fn reject_generic(value: &Value, materialized: bool) -> Result<()> {
    if let Some(changes) = value["changes"].as_array() {
        for c in changes {
            // A stored, materialized policy may carry an unchanged grant.
            // A new request may never add or remove it via this entry point.
            let policy = &c["policy_config"];
            ensure!(
                (materialized || !mentions_news(&policy["capability_grants"]))
                    && !mentions_news(&policy["capability_revocations"]),
                "news_publication_requires_private_management"
            );
            ensure!(
                c["definition"]["capability_key"] != CAPABILITY
                    && !mentions_news(&c["allowed_capabilities"])
                    && ["definition_key", "business_definition_key"]
                        .into_iter()
                        .all(|key| !c[key]
                            .as_str()
                            .is_some_and(|s| s.starts_with("daily_news."))),
                "news_plan_requires_private_management"
            );
        }
    }
    Ok(())
}

#[cfg(all(test, feature = "postgres-integration-tests"))]
pub(crate) async fn check_generic_policy_isolation(
    tx: &mut Tx<'_>,
    space: Uuid,
    current: &Value,
) -> Result<()> {
    let intent = |policy: Value| {
        json!({"summary":"模拟更新本群说明","changes":[{
            "resource":"space_policy","definition_key":"default","status":"active","policy_config":policy
        }]})
    };
    for key in ["capability_grants", "capability_revocations"] {
        let attempted = intent(json!({(key):[format!(" {CAPABILITY} ")]}));
        assert_eq!(
            parse_and_validate_intent(attempted)
                .unwrap_err()
                .to_string(),
            "news_publication_requires_private_management"
        );
    }
    // Even an unrelated generic business must not add news to its
    // capability list. Parsing normalizes whitespace around each name.
    let mut ordinary_business = json!({"summary":"模拟其他业务","changes":[{
        "resource":"business_definition","definition_key":"ordinary","status":"draft",
        "execution_mode":"deterministic","definition":{"capability_key":"erhua.qiwe_text_template","input":{}},
        "allowed_capabilities":["erhua.qiwe_text_template"],"approval_policy":"space_admin_confirmation"
    }]});
    parse_and_validate_intent(ordinary_business.clone())?;
    ordinary_business["changes"][0]["allowed_capabilities"] =
        json!(["erhua.qiwe_text_template", format!(" {CAPABILITY} ")]);
    for stored in [false, true] {
        let result = if stored {
            parse_and_validate_stored_intent(ordinary_business.clone())
        } else {
            parse_and_validate_intent(ordinary_business.clone())
        };
        assert_eq!(
            result.unwrap_err().to_string(),
            "news_plan_requires_private_management"
        );
    }
    let mut ordinary = parse_and_validate_intent(intent(json!({"identity":"本群新说明"})))?;
    materialize_trusted_intent(tx, space, &mut ordinary).await?;
    let stored = parse_and_validate_stored_intent(serde_json::to_value(ordinary)?)?;
    preserve_publication(tx, space, &stored).await?;
    let mut stale = current.clone();
    stale["capability_grants"] = if has_grant(current) {
        json!([])
    } else {
        json!([CAPABILITY])
    };
    let stale = parse_and_validate_stored_intent(intent(stale))?;
    assert_eq!(
        preserve_publication(tx, space, &stale)
            .await
            .unwrap_err()
            .to_string(),
        "news_publication_requires_private_management"
    );
    Ok(())
}

// Built by the verified management projection, never a model argument.
pub(crate) struct Manager {
    pub space: Uuid,
    pub binding: Uuid,
    pub binding_version: i64,
    pub person: Uuid,
    pub member: Uuid,
    pub issuer: Uuid,
    pub delegation: Option<Uuid>,
}

impl Manager {
    pub fn owner(&self) -> bool {
        self.member == self.issuer && self.delegation.is_none()
    }

    // The verified owner is the final business approver in scope. A delegate
    // must still be a current local confirmer. Never use bootstrap fallback.
    pub async fn qualification(&self, tx: &mut Tx<'_>) -> Result<Value> {
        if self.owner() {
            return Ok(json!({"owner":self.issuer}));
        }
        ensure!(
            self.member != self.issuer && self.delegation.is_some(),
            "management_scope_denied"
        );
        let Self { person, space, .. } = *self;
        let membership:Uuid=sqlx::query_scalar(
        "SELECT id FROM qintopia_identity.person_memberships WHERE person_id=$1 AND community_key=$2
         AND role IN ('space_admin','business_admin') AND status='active'
         AND (started_at IS NULL OR started_at<=clock_timestamp()) AND (ended_at IS NULL OR ended_at>clock_timestamp())
         ORDER BY id LIMIT 1 FOR SHARE")
        .bind(person).bind(format!("space:{space}")).fetch_optional(&mut **tx).await?.context("news_space_approval_required")?;
        // Preserve the shared confirmer ceiling. Only an active local membership
        // above can reach this point, so the bootstrap fallback is never used.
        ensure!(
            authorized_confirmer_ids(tx, space, false)
                .await?
                .contains(&person),
            "news_space_approval_required"
        );
        Ok(json!({"issuer":self.issuer,"membership":membership}))
    }
}

// A generic proposal can include an inherited grant. Under the same lock as
// policy writes, prevent an older proposal from undoing a private decision.
pub(super) async fn preserve_publication(
    tx: &mut Tx<'_>,
    space: Uuid,
    intent: &SpaceChangeIntent,
) -> Result<()> {
    for change in &intent.changes {
        let SpaceChange::SpacePolicy {
            status,
            policy_config,
            ..
        } = change
        else {
            continue;
        };
        if status != "active" {
            continue;
        }
        lock_definition_stream(tx, &format!("space-policy:{space}:default")).await?;
        let current: Option<Value> = sqlx::query_scalar(
            "SELECT policy_config FROM qintopia_agent_os.space_policy_versions
             WHERE space_id=$1 AND definition_key='default' AND status='active'",
        )
        .bind(space)
        .fetch_optional(&mut **tx)
        .await?;
        ensure!(
            current.as_ref().is_some_and(has_grant) == has_grant(policy_config),
            "news_publication_requires_private_management"
        );
    }
    Ok(())
}

fn has_grant(config: &Value) -> bool {
    !mentions_news(&config["capability_revocations"])
        && config["capability_grants"]
            .as_array()
            .is_some_and(|items| items.iter().any(|v| v == CAPABILITY))
}

pub(crate) struct Publication {
    pub allowed: bool,
    pub listed: bool,
    pub basis: Value,
}

pub(crate) async fn publication(tx: &mut Tx<'_>, manager: &Manager) -> Result<Publication> {
    // The Space policy is the grant. The private receipt proves that the
    // current owner explicitly authorized this exact binding and business.
    let row = sqlx::query(
        "SELECT p.id,p.version,p.policy_config,p.definition_digest,
            decision.operation_id,decision.change,decision.preview_accepted
         FROM qintopia_messages.conversations c
         LEFT JOIN qintopia_agent_os.space_policy_versions p ON p.space_id=c.id
              AND p.definition_key='default' AND p.status='active'
         LEFT JOIN LATERAL (
             SELECT operation_id,change,
                news_preview_accepted_at IS NOT NULL AND news_delivery_hash IS NOT NULL AS preview_accepted
             FROM qintopia_agent_os.agent_management_proposals
              WHERE tenant_key=c.tenant_id AND confirmed_at IS NOT NULL
                AND change->>'action'='news' AND change->>'space'=c.id::text
                AND change#>>'{intent,operation}' IN ('approve_publish','revoke_publish')
              ORDER BY confirmed_at DESC,operation_id DESC LIMIT 1
         ) decision ON true WHERE c.id=$1",
    )
    .bind(manager.space)
    .fetch_one(&mut **tx)
    .await?;
    let config = row
        .get::<Option<Value>, _>("policy_config")
        .unwrap_or(Value::Null);
    let receipt = row.get::<Option<Value>, _>("change").unwrap_or(Value::Null);
    let listed = has_grant(&config);
    let allowed = listed
        && row.get::<Option<bool>, _>("preview_accepted") == Some(true)
        && receipt["intent"]["operation"] == "approve_publish"
        && receipt["member"] == json!(manager.issuer)
        && receipt["binding"] == json!(manager.binding)
        && receipt["binding_version"] == json!(manager.binding_version)
        && receipt["after"]["publication_allowed"] == true;
    Ok(Publication {
        allowed,
        listed,
        basis: json!({
            "policy":row.get::<Option<Uuid>,_>("id"),
            "version":row.get::<Option<i32>,_>("version"),
            "digest":row.get::<Option<String>,_>("definition_digest"),
            "decision":row.get::<Option<Uuid>,_>("operation_id")
        }),
    })
}

async fn require_configuration(tx: &mut Tx<'_>) -> Result<()> {
    let enabled:bool=sqlx::query_scalar(
        "SELECT enabled AND 'erhua'=ANY(allowed_callers) AND 'space_change_request'=ANY(allowed_work_item_types)
         AND provider_agent='erhua' AND review_policy='space_admin_confirmation'
         FROM qintopia_agent_os.capabilities WHERE capability_key=$1 FOR SHARE")
        .bind(CAPABILITY_KEY).fetch_one(&mut **tx).await?;
    ensure!(enabled, "news_space_approval_required");
    Ok(())
}

pub(crate) async fn publication_change(
    tx: &mut Tx<'_>,
    manager: &Manager,
    approve: bool,
) -> Result<Publication> {
    ensure!(manager.owner(), "management_scope_denied");
    require_configuration(tx).await?;
    lock_definition_stream(tx, &format!("space-policy:{}:default", manager.space)).await?;
    let current = publication(tx, manager).await?;
    ensure!(
        if approve {
            !current.allowed
        } else {
            current.listed
        },
        "management_no_change"
    );
    if current.basis["policy"].is_null() {
        // A first explicit grant may initialize a policy. Do not silently
        // reactivate a suspended or retired policy.
        ensure!(
            next_space_version(tx, "space_policy_versions", manager.space, "default").await? == 1,
            "news_space_approval_required"
        );
    }
    Ok(current)
}

pub(crate) async fn authorize(tx: &mut Tx<'_>, manager: &Manager, plan: &Plan) -> Result<Value> {
    let qualification = manager.qualification(tx).await?;
    require_configuration(tx).await?;
    if plan.paused {
        return Ok(qualification);
    }
    let active = publication(tx, manager).await?;
    ensure!(active.allowed, "news_publish_not_authorized");
    let space = manager.space;
    let policy: Uuid = sqlx::query_scalar(
        "SELECT p.id FROM qintopia_agent_os.space_policy_versions p
         JOIN qintopia_agent_os.capabilities c ON c.capability_key=$2 AND c.enabled
         JOIN qintopia_agent_os.capabilities e ON e.capability_key=$3 AND e.enabled
         WHERE p.space_id=$1 AND p.definition_key='default' AND p.status='active'
         AND (p.policy_config->'capability_grants') ? $2
         AND jsonb_typeof(p.policy_config->'capability_grants')='array'
         AND c.provider_agent='erhua' AND c.review_policy='space_admin_confirmation'
         AND 'system'=ANY(c.allowed_callers) AND 'space_automation_run'=ANY(c.allowed_work_item_types)
         AND c.metadata->>'space_invocable'='true' AND c.metadata->>'space_scope_binding'='work_item_space_id'
         AND c.metadata->>'invocation_boundary'=$3
         AND c.metadata->>'space_execution_recipe'=$4 AND 'system'=ANY(e.allowed_callers)
         AND 'space_automation_run'=ANY(e.allowed_work_item_types) FOR SHARE OF p,c,e",
    )
    .bind(space)
    .bind(CAPABILITY)
    .bind(EXECUTION_CAPABILITY_KEY)
    .bind(crate::daily_news::RECIPE)
    .fetch_optional(&mut **tx)
    .await?
    .context("news_not_ready")?;
    ensure!(
        json!(policy) == active.basis["policy"],
        "management_preview_conflict"
    );
    ensure!(crate::daily_news::ready(&plan.settings), "news_not_ready");
    Ok(json!({"qualification":qualification,"publication":active.basis}))
}

async fn record_change(
    tx: &mut Tx<'_>,
    space: Uuid,
    person: Uuid,
    operation: Uuid,
    payload: Value,
) -> Result<Uuid> {
    let item:Uuid=sqlx::query_scalar(
        "INSERT INTO qintopia_agent_os.work_items
          (space_id,work_item_type,status,requester_agent,target_agent,capability_key,human_owner,
           priority,brief_summary,purpose,source_type,source_refs,dedupe_key,idempotency_key,risk_level,
           information_class,payload,payload_redaction_policy,review_policy,metadata)
         VALUES($1,'space_change_request','completed','erhua','erhua',$2,$3,'normal','每日新闻配置',
           'daily_news','trusted_conversation',$4,$5,$5,'high','internal_ops',$6,'summary_only',
           'space_admin_confirmation',jsonb_build_object('external_send_executed',false)) RETURNING id")
        .bind(space).bind(CAPABILITY_KEY).bind(person.to_string()).bind(json!({"management_operation":operation}))
        .bind(format!("news-plan:{operation}")).bind(payload)
        .fetch_one(&mut **tx).await?;
    Ok(item)
}

pub(crate) async fn change_publication(
    tx: &mut Tx<'_>,
    manager: &Manager,
    operation: Uuid,
    approve: bool,
    expected: &Value,
) -> Result<Value> {
    let current = publication_change(tx, manager, approve).await?;
    ensure!(current.basis == *expected, "management_preview_conflict");
    let config = if approve {
        json!({"capability_grants":[CAPABILITY]})
    } else {
        json!({"capability_revocations":[CAPABILITY]})
    };
    // Only this delta is allowed. The normal Space merger keeps all other
    // capabilities, identity, quotas and knowledge scopes in the policy.
    let mut intent = parse_and_validate_intent_with_bindings(
        json!({
            "summary":"每日新闻发布许可",
            "changes":[{"resource":"space_policy","definition_key":"default","status":"active","policy_config":config}]
        }),
        false,
    )?;
    let Manager { space, person, .. } = *manager;
    materialize_trusted_intent(tx, space, &mut intent).await?;
    let item = record_change(
        tx,
        space,
        person,
        operation,
        json!({"capability":CAPABILITY,"publication_allowed":approve}),
    )
    .await?;
    let applied = apply_intent(tx, space, person, item, None, &intent).await?;
    let actual = publication(tx, manager).await?;
    let version = applied
        .first()
        .context("management_readback_required")?
        .version;
    ensure!(
        applied.len() == 1 && actual.listed == approve && actual.basis["version"] == version,
        "management_readback_required"
    );
    Ok(
        json!({"status":if approve {"publication_approved"}else{"publication_revoked"},
        "business":"daily_news","publication_allowed":approve,"policy_version":version,
        "external_send_executed":false}),
    )
}

pub(crate) struct Approved<'a> {
    pub space: Uuid,
    pub person: Uuid,
    pub operation: Uuid,
    pub plan: &'a Plan,
    pub input: Input,
    pub replace_business: bool,
    pub delegation: Option<Uuid>,
}

pub(crate) async fn save(tx: &mut Tx<'_>, approved: Approved<'_>) -> Result<()> {
    let Approved {
        space,
        person,
        operation,
        plan,
        input,
        replace_business,
        delegation,
    } = approved;
    let key = &plan.key;
    ensure!(
        key.starts_with("daily_news.") && input.settings == plan.settings,
        "news_plan_unavailable"
    );
    lock_definition_stream(tx, &format!("business:{space}:{key}")).await?;
    lock_definition_stream(tx, &format!("automation:{space}:{key}")).await?;
    ensure!(
        next_space_version(tx, "automation_definition_versions", space, key).await? == plan.version,
        "management_preview_conflict"
    );
    let mut changes = Vec::new();
    if replace_business {
        changes.push(json!({"resource":"business_definition","definition_key":key,"status":"active",
            "execution_mode":"deterministic","definition":{"capability_key":CAPABILITY,"input":input},
            "allowed_capabilities":[CAPABILITY],"approval_policy":"space_admin_confirmation"}));
    }
    let mut trigger = plan.schedule.trigger()?;
    trigger["skip_date"] = json!(plan.skip_date);
    trigger["delegation"] = json!(delegation);
    changes.push(json!({"resource":"automation_definition","definition_key":key,
        "status":if plan.paused{"paused"}else{"active"},"business_definition_key":key,
        "trigger_kind":"schedule","trigger_config":trigger,"timezone":plan.schedule.timezone,"misfire_policy":"run_once"}));
    let mut intent = parse_and_validate_intent_with_bindings(
        json!({"summary":"每日新闻计划","changes":changes}),
        false,
    )?;
    materialize_trusted_intent(tx, space, &mut intent).await?;
    let item = record_change(
        tx,
        space,
        person,
        operation,
        json!({"plan":key,"version":plan.version}),
    )
    .await?;
    apply_intent(tx, space, person, item, None, &intent).await?;
    // Only advance the just-created cursor for skipped or already reserved local dates.
    if let Some(next) = plan.next_run_at {
        let saved=sqlx::query("UPDATE qintopia_agent_os.automation_definition_versions
            SET next_run_at=$4 WHERE space_id=$1 AND definition_key=$2 AND version=$3 AND status='active'
            AND next_run_at<=$4 AND $4>clock_timestamp()")
            .bind(space).bind(key).bind(plan.version).bind(next).execute(&mut **tx).await?;
        ensure!(saved.rows_affected() == 1, "management_preview_conflict");
    }
    Ok(())
}
