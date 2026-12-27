//! Receipts for individual operator requests to the original configured WeCom groups.
use super::*;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Turn {
    rule: String,
    platform: String,
    chat_type: String,
    chat_id: String,
    sender_id: String,
    message_id: String,
    native_message: Option<NativeMessage>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct NativeMessage {
    id: Uuid,
    text: String,
    observed: i64,
}

async fn incoming(
    tx: &mut Transaction<'_, Postgres>,
    tenant: &str,
    turn: &Turn,
    since: chrono::DateTime<chrono::Utc>,
) -> Result<(Uuid, String)> {
    // The QiWe capture persists authenticated packets. Native WeCom may instead
    // supply the exact current callback through the credential-bound gateway.
    let stored = sqlx::query("SELECT m.id,m.text,e.ingress_auth_verified AND e.subject=('qintopia.'||m.platform||'.raw.authenticated') AS verified
        FROM qintopia_messages.messages m JOIN qintopia_messages.raw_events e ON e.id=m.raw_event_id
        WHERE m.tenant_id=$1 AND m.platform=$2 AND m.chat_type=$3 AND m.chat_id=$4 AND m.sender_id=$5 AND m.message_id=$6 AND m.sent_at>=$7 AND length(m.text) BETWEEN 1 AND 1000 FOR SHARE OF m,e")
        .bind(tenant).bind(&turn.platform).bind(&turn.chat_type).bind(&turn.chat_id).bind(&turn.sender_id)
        .bind(&turn.message_id).bind(since).fetch_optional(&mut **tx).await?;
    if let Some(row) = stored {
        ensure!(row.get::<bool, _>("verified"), "permission_denied");
        let text: String = row.get("text");
        ensure!(
            turn.native_message
                .as_ref()
                .is_none_or(|native| native.text.trim() == text.trim()),
            "permission_denied"
        );
        return Ok((row.get("id"), text));
    }
    let n = turn
        .native_message
        .as_ref()
        .ok_or_else(|| anyhow!("permission_denied"))?;
    let now = chrono::Utc::now().timestamp();
    ensure!(
        turn.platform == "wecom"
            && n.observed >= since.timestamp()
            && (now - 1800..=now + 5).contains(&n.observed)
            && !n.text.is_empty()
            && n.text.chars().count() <= 1000,
        "permission_denied"
    );
    Ok((n.id, n.text.clone()))
}

fn key(binding: Uuid, application: Uuid, target: Uuid, part: &str) -> String {
    format!("manual-welcome/{binding}/{application}/{target}/{part}")
}

pub(super) async fn existing(
    tx: &mut Transaction<'_, Postgres>,
    binding: Uuid,
    application: Uuid,
    target: Uuid,
    part: &str,
) -> Result<Option<String>> {
    Ok(sqlx::query_scalar("SELECT metadata->'manual_welcome'->>'status' FROM qintopia_agent_os.work_items WHERE idempotency_key=$1 AND metadata ? 'manual_welcome'")
        .bind(key(binding,application,target,part)).fetch_optional(&mut **tx).await?)
}

pub(super) async fn start(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<Value> {
    let turn = r
        .manual
        .as_ref()
        .ok_or_else(|| anyhow!("permission_denied"))?;
    let automatic = turn.rule == "automatic";
    let staff = turn.rule == "operations" || automatic;
    if r.internal_only {
        internal::check(r)?;
        ensure!((r.profile == "intake") == automatic, "permission_denied");
    }
    if automatic {
        ensure!(
            r.internal_only
                && turn.platform == "workflow"
                && turn.chat_type == "task"
                && turn.native_message.is_none()
                && turn.message_id.strip_prefix("intake:").is_some_and(sha),
            "permission_denied"
        );
    } else {
        ensure!(
            matches!(turn.platform.as_str(), "qiwe" | "wecom")
                && matches!(turn.chat_type.as_str(), "direct" | "group")
                && (staff
                    || (turn.rule == "requested_media"
                        && turn.chat_type == "group"
                        && Some(&turn.chat_id) == r.conversation.as_ref()))
                && [&turn.chat_id, &turn.sender_id, &turn.message_id]
                    .iter()
                    .all(|s| !s.is_empty() && s.len() <= 240),
            "permission_denied"
        );
    }
    ensure!(
        authorized_application(tx, scope, r, !staff).await?,
        "permission_denied"
    );
    // Require the actual authenticated human message in this tenant and conversation.
    // Its text stays inside the host while matching the requested item and original row.
    let row = sqlx::query("SELECT a.id AS application, b.scope_id,a.consent_active, t.id AS target, t.kind,
        s.source_instance,s.property_id,s.admission_after,
        (EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_foundation_targets f WHERE f.target_id=t.id)
         OR EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_grants g WHERE g.target_id=t.id)
         OR EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_review_settings v WHERE v.tenant_key=b.tenant_key AND v.scope_id=b.scope_id)) AS governed
        FROM qintopia_agent_os.business_property_bindings b
        JOIN qintopia_agent_os.collaboration_scopes sc ON sc.tenant_key=b.tenant_key AND sc.id=b.scope_id AND sc.status='active'
        JOIN qintopia_agent_os.application_intake_states i ON i.binding_id=b.id AND i.binding_version=b.version AND i.tenant_key=b.tenant_key
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id AND a.source_instance=b.source_instance AND a.resource_ref=i.resource_alias AND a.record_ref=i.record_ref
        JOIN qintopia_agent_os.welcome_sources s ON s.source_instance=b.source_instance AND s.property_id=b.property_id AND s.enabled AND s.mode='live' AND NOT s.rebuilding AND s.execution_epoch>0
        JOIN qintopia_agent_os.welcome_targets t ON t.source_instance=b.source_instance AND t.property_id=b.property_id AND t.enabled
        WHERE b.id=$1 AND b.tenant_key=$2 AND b.active AND i.resource_alias=$3 AND i.record_ref=$4
          AND i.completed_token IS NOT NULL AND i.source_instance=b.source_instance AND i.property_id=b.property_id
          AND t.namespace=$5 AND t.conversation_ref=$6 AND a.valid AND a.field_hash=$7 AND s.admission_after IS NOT NULL
        FOR SHARE OF b,sc,i,a,s,t")
        .bind(scope.binding).bind(&scope.tenant).bind(&scope.alias).bind(&r.record)
        .bind(&r.namespace).bind(&r.conversation).bind(&r.field_hash)
        .fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("permission_denied"))?;
    ensure!(
        !(staff || r.internal_only) || row.get::<&str, _>("kind") == "internal",
        "permission_denied"
    );
    ensure!(
        crate::person_collaboration::Store::current_application_identity_basis(
            tx,
            &scope.tenant,
            row.get("scope_id"),
            row.get("application")
        )
        .await?
        .is_some(),
        "case_not_ready"
    );
    let (message, text) = if automatic {
        (row.get("application"), turn.message_id.clone())
    } else {
        incoming(tx, &scope.tenant, turn, row.get("admission_after")).await?
    };
    let evidence_hash = digest(text.as_bytes());
    if r.internal_only {
        // The internal intake destination cannot double as a formal publication route.
        let formal:bool=sqlx::query_scalar("SELECT EXISTS(SELECT 1 FROM qintopia_agent_os.welcome_foundation_targets WHERE target_id=$1 UNION ALL SELECT 1 FROM qintopia_agent_os.welcome_grants WHERE target_id=$1)")
            .bind(row.get::<Uuid,_>("target")).fetch_one(&mut **tx).await?;
        ensure!(!formal, "permission_denied");
    }
    let governed: bool = !r.internal_only && row.get("governed");
    if r.operation == "manual_context" {
        return Ok(
            json!({"text":text,"evidence":message,"evidence_hash":evidence_hash,"governed":governed}),
        );
    }
    let part = r
        .part
        .as_deref()
        .ok_or_else(|| anyhow!("invalid_request"))?;
    ensure!(
        r.evidence == Some(message)
            && r.evidence_hash.as_deref() == Some(&evidence_hash)
            && r.content_hash.as_deref().is_some_and(sha)
            && (if staff {
                matches!(part, "notice" | "image" | "text")
            } else {
                matches!(part, "image" | "photo")
            }),
        "permission_denied"
    );
    let target: Uuid = row.get("target");
    let application: Uuid = row.get("application");
    let part_key = |part: &str| -> Result<String> {
        if !r.internal_only {
            return Ok(key(scope.binding, application, target, part));
        }
        let event = if automatic {
            "automatic".to_owned()
        } else {
            digest(&serde_json::to_vec(&(
                &turn.platform,
                &turn.chat_id,
                &turn.sender_id,
                &turn.message_id,
            ))?)
        };
        Ok(format!(
            "internal/{}/{application}/{target}/{event}/{part}",
            scope.binding
        ))
    };
    if staff && matches!(part, "image" | "text") && !governed {
        let previous = if part == "image" { "notice" } else { "image" };
        let prior:Option<String>=sqlx::query_scalar("SELECT metadata->'manual_welcome'->>'status' FROM qintopia_agent_os.work_items WHERE idempotency_key=$1")
            .bind(part_key(previous)?).fetch_optional(&mut **tx).await?;
        if prior.as_deref() != Some("sent") {
            return Ok(json!({"status":"needs_review"}));
        }
    }
    let mut case_ref = None;
    if part != "notice" {
        ensure!(row.get::<bool, _>("consent_active"), "permission_denied");
        if governed {
            return Ok(json!({"status":"awaiting_approval"}));
        }
        if r.internal_only {
            if part != "photo" {
                internal::verify(tx, scope, application, r, part).await?;
            }
        } else {
            let cases: Vec<Uuid> = sqlx::query_scalar("SELECT id FROM qintopia_agent_os.welcome_cases WHERE application_id=$1 AND source_instance=$2 AND property_id=$3 ORDER BY id LIMIT 2 FOR UPDATE")
            .bind(application).bind(row.get::<&str,_>("source_instance")).bind(row.get::<&str,_>("property_id")).fetch_all(&mut **tx).await?;
            ensure!(
                cases.len() == 1 && evaluate_tx(tx, cases[0]).await?.card_ready,
                "case_not_ready"
            );
            if matches!(part, "image" | "text") {
                case_ref = Some(cases[0]);
                let card = sqlx::query("SELECT a.content_hash FROM qintopia_agent_os.artifacts a
                JOIN qintopia_agent_os.welcome_artifact_bindings ab ON ab.artifact_id=a.id AND ab.revoked_at IS NULL
                JOIN qintopia_agent_os.welcome_cases c ON c.id=ab.case_id AND c.version=ab.case_version
                JOIN qintopia_agent_os.welcome_applications ap ON ap.id=ab.application_id AND ap.revision=ab.application_revision AND ap.consent_version=ab.consent_version
                JOIN qintopia_agent_os.welcome_upload_intents u ON u.artifact_id=a.id AND u.status='registered' AND u.storage_ref=a.artifact_uri AND u.content_hash=a.content_hash
                WHERE a.id=$1 AND a.work_item_id=$2 AND ab.case_id=$3 AND ab.application_id=$4 AND a.artifact_type='welcome_card' AND a.metadata->>'shared_archive_resource'=$5 FOR SHARE OF a,ab,c,ap,u")
                .bind(r.artifact).bind(r.work).bind(cases[0]).bind(application).bind(&r.resource).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("artifact_conflict"))?;
                ensure!(
                    part != "image"
                        || r.content_hash.as_deref() == Some(card.get::<&str, _>("content_hash")),
                    "artifact_conflict"
                );
                let previous = sqlx::query("SELECT x.status,a.content_hash FROM qintopia_agent_os.welcome_actions x LEFT JOIN qintopia_agent_os.welcome_approvals ap ON ap.id=x.approval_id LEFT JOIN qintopia_agent_os.artifacts a ON a.id=COALESCE(x.artifact_id,ap.artifact_id) WHERE x.case_id=$1 AND x.target_id=$2 AND x.part=$3 AND x.phase=$4 FOR UPDATE OF x")
                .bind(cases[0]).bind(target).bind(part).bind(if row.get::<&str,_>("kind")=="internal" {"internal"} else {"formal"}).fetch_optional(&mut **tx).await?;
                if let Some(prior) = previous {
                    let status = match prior.get::<&str, _>("status") {
                        "succeeded"
                            if prior.get::<Option<String>, _>("content_hash") == r.content_hash =>
                        {
                            "sent"
                        }
                        "sending" | "unknown" | "claimed" => "unknown",
                        _ => "needs_review",
                    };
                    return Ok(json!({"status":status}));
                }
            }
        }
    }
    let delivery_key = part_key(part)?;
    let work = create_profile_work(
        tx,
        &delivery_key,
        "welcome_delivery",
        &r.profile,
        &r.profile,
        "awaiting_publish",
    )
    .await?;
    let prior: Option<Value> = sqlx::query_scalar("SELECT metadata->'manual_welcome' FROM qintopia_agent_os.work_items WHERE id=$1 FOR UPDATE")
        .bind(work).fetch_one(&mut **tx).await?;
    if let Some(p) = prior {
        let status = match p["status"].as_str() {
            Some("sent") if p["digest"] == json!(r.content_hash) => Some("sent"),
            Some("sending" | "unknown") => Some("unknown"),
            Some("not_sent") => None,
            _ => Some("needs_review"),
        };
        if let Some(s) = status {
            return Ok(json!({"status":s}));
        }
    }
    let attempt = Uuid::new_v4();
    let mut claim = json!({"attempt":attempt,"tenant":scope.tenant,"binding":scope.binding,"profile":r.profile,
                       "evidence":message,"digest":r.content_hash,"part":part,"status":"sending"});
    if let Some(case) = case_ref {
        claim["case_ref"] = json!(case);
    }
    sqlx::query("UPDATE qintopia_agent_os.work_items SET status='processing',metadata=jsonb_set(metadata,'{manual_welcome}',$2) WHERE id=$1")
        .bind(work).bind(claim).execute(&mut **tx).await?;
    audit(
        tx,
        Some(work),
        "manual_welcome_part_started",
        None,
        json!({"attempt":attempt,"evidence":message,"part":part,"profile":r.profile}),
    )
    .await?;
    Ok(json!({"status":"started","attempt":attempt,"delivery_work":work}))
}

pub(super) async fn finish(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<Value> {
    let outcome = r.outcome.as_deref();
    ensure!(
        match outcome {
            Some("sent") => r.receipt.as_deref().is_some_and(sha),
            Some("unknown" | "not_sent") => r.receipt.is_none(),
            _ => false,
        },
        "invalid_request"
    );
    let work = r.delivery_work.ok_or_else(|| anyhow!("invalid_request"))?;
    let row: Value = sqlx::query_scalar("SELECT metadata->'manual_welcome' FROM qintopia_agent_os.work_items WHERE id=$1 AND work_item_type='welcome_delivery' AND metadata->'manual_welcome' @> $2 FOR UPDATE")
        .bind(work).bind(json!({"attempt":r.attempt,"profile":r.profile,"binding":scope.binding,"tenant":scope.tenant,"part":r.part,"digest":r.content_hash,"evidence":r.evidence})).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("artifact_conflict"))?;
    if row["status"] == json!(outcome) {
        ensure!(row["receipt"] == json!(r.receipt), "artifact_conflict");
        return Ok(json!({"status":outcome}));
    }
    ensure!(row["status"] == "sending", "artifact_conflict");
    let work_status = match outcome {
        Some("sent") => "completed",
        Some("not_sent") => "awaiting_publish",
        _ => "awaiting_review",
    };
    sqlx::query("UPDATE qintopia_agent_os.work_items SET status=$2,metadata=jsonb_set(metadata,'{manual_welcome}',(metadata->'manual_welcome')||$3) WHERE id=$1")
        .bind(work).bind(work_status).bind(json!({"status":outcome,"receipt":r.receipt})).execute(&mut **tx).await?;
    audit(
        tx,
        Some(work),
        "manual_welcome_part_result",
        None,
        json!({"attempt":r.attempt,"outcome":outcome}),
    )
    .await?;
    Ok(json!({"status":outcome}))
}
