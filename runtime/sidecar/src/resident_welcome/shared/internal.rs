//! Application-only archive for the designated internal operations group.
//! Never registers a formal stay artifact or grants authority to a community target.
use super::*;

pub(super) fn check(r: &Request) -> Result<()> {
    ensure!(
        matches!(r.profile.as_str(), "intake" | "silaoshi")
            && matches!(&r.authorization,Some(ApplicationAuthorization::AssignedWork{owner}) if owner=="silaoshi"),
        "permission_denied"
    );
    Ok(())
}

fn key(scope: &Scope, application: Uuid, r: &Request) -> String {
    format!(
        "internal-card/{}/{application}/{}/{}/{}",
        scope.binding,
        r.resource,
        r.material,
        digest(r.template.as_bytes())
    )
}

// Keep the original key prefix for readback. A changed application or
// consent may have identical material. Preserve preparations and completed
// historical receipts without reopening or overwriting unresolved uploads.
async fn current_archive(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<(Uuid, String, Value)> {
    let application = sqlx::query(
        "SELECT a.id,a.revision,a.consent_version FROM qintopia_agent_os.application_intake_states i
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id
        WHERE i.binding_id=$1 AND i.tenant_key=$2 AND i.resource_alias=$3 AND i.record_ref=$4
        AND a.valid AND a.consent_active AND a.field_hash=$5 FOR SHARE OF i,a",
    )
    .bind(scope.binding)
    .bind(&scope.tenant)
    .bind(&scope.alias)
    .bind(&r.record)
    .bind(&r.field_hash)
    .fetch_optional(&mut **tx)
    .await?
    .ok_or_else(|| anyhow!("source_changed"))?;
    let app: Uuid = application.get("id");
    let source = json!({"revision":application.get::<i64,_>("revision"),"consent_version":application.get::<i64,_>("consent_version"),
        "field_hash":r.field_hash,"material":r.material,"template":r.template});
    let base = key(scope, app, r);
    let current = format!(
        "{base}/{}/{}",
        source["revision"], source["consent_version"]
    );
    // Existing jobs from before versioned keys retain their work and media
    // receipts. Never bypass an unresolved upload by opening another work.
    let prior = sqlx::query(
        "SELECT idempotency_key,status,metadata->'internal_card' AS card
        FROM qintopia_agent_os.work_items WHERE work_item_type='welcome_card'
        AND (idempotency_key=$1 OR starts_with(idempotency_key,$1||'/'))
        AND metadata ? 'internal_card' FOR SHARE",
    )
    .bind(&base)
    .fetch_all(&mut **tx)
    .await?;
    let mut matched = None;
    for row in prior {
        let saved: Value = row.get("card");
        let existing: String = row.get("idempotency_key");
        if saved["status"] == "prepared" && saved["source"] != source && existing != current {
            continue;
        }
        // The pre-version writer recorded the completed attachment under
        // the exact base key. It is readable only at the initial revision
        // and consent, never proof of authorization after either changes.
        let now = (
            application.get::<i64, _>("revision"),
            application.get::<i64, _>("consent_version"),
        );
        let legacy = existing == base && saved.get("source").is_none();
        let completed = saved["status"] == "registered"
            && row.get::<&str, _>("status") == "completed"
            && saved["binding"] == json!(scope.binding)
            && saved["application"] == json!(app)
            && saved["resource"] == r.resource
            && saved["token_hash"].as_str().is_some_and(sha)
            && saved["digest"].as_str().is_some_and(sha);
        if completed && existing != current {
            if legacy && now != (1, 1) {
                continue;
            }
            let prior = &saved["source"];
            if let (Some(revision), Some(consent)) = (
                prior["revision"].as_i64(),
                prior["consent_version"].as_i64(),
            ) {
                if (1..=now.0).contains(&revision)
                    && (1..=now.1).contains(&consent)
                    && (revision, consent) != now
                    && (existing == base || existing == format!("{base}/{revision}/{consent}"))
                {
                    continue;
                }
            }
        }
        ensure!(
            matched.is_none()
                && (existing == base || existing == current)
                && (saved["source"] == source || (legacy && completed && now == (1, 1))),
            "source_changed"
        );
        matched = Some(existing);
    }
    Ok((app, matched.unwrap_or(current), source))
}

pub(super) async fn verify(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    application: Uuid,
    r: &Request,
    part: &str,
) -> Result<()> {
    let (app, key, _) = current_archive(tx, scope, r).await?;
    ensure!(app == application, "source_changed");
    let state:Value=sqlx::query_scalar("SELECT metadata->'internal_card' FROM qintopia_agent_os.work_items WHERE id=$1 AND idempotency_key=$2 AND status='completed' FOR SHARE")
        .bind(r.work).bind(key).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("artifact_conflict"))?;
    ensure!(
        state["status"] == "registered"
            && r.artifact.is_some()
            && state["artifact"] == json!(r.artifact)
            && (part != "image" || state["digest"] == json!(r.content_hash)),
        "artifact_conflict"
    );
    Ok(())
}

pub(super) async fn archive(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<Value> {
    check(r)?;
    let (app, key, source) = current_archive(tx, scope, r).await?;
    check_pending_upload(tx, scope, app, r, &key).await?;
    let work = if r.operation == "open" {
        create_profile_work(
            tx,
            &key,
            "welcome_card",
            &r.profile,
            "silaoshi",
            "processing",
        )
        .await?
    } else {
        r.work.ok_or_else(|| anyhow!("invalid_request"))?
    };
    let row=sqlx::query("SELECT metadata->'internal_card' AS state FROM qintopia_agent_os.work_items
        WHERE id=$1 AND idempotency_key=$2 AND work_item_type='welcome_card' AND status IN ('processing','completed') FOR UPDATE")
        .bind(work).bind(key).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("source_changed"))?;
    let mut state = row.get::<Option<Value>, _>("state").unwrap_or(Value::Null);
    if r.operation == "open" {
        let known = known_attachments(tx, scope, app, &r.resource).await?;
        return Ok(
            json!({"work":work,"known_attachments":known,"digest":state["digest"],"upload_status":state["status"],"token_hash":state["token_hash"]}),
        );
    }
    let hash = r
        .digest
        .as_deref()
        .filter(|v| sha(v))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    ensure!(
        state.is_null() || state["digest"] == hash,
        "artifact_conflict"
    );
    let result = match r.operation.as_str() {
        "register" if state.is_null() => {
            state = json!({"binding":scope.binding,"application":app,"resource":r.resource,"source":source,"artifact":Uuid::new_v4(),"status":"prepared","digest":hash});
            json!({"upload_status":"prepared"})
        }
        "begin_upload" if state["status"] == "prepared" => {
            let attempt = Uuid::new_v4();
            state["status"] = json!("uploading");
            state["attempt"] = json!(attempt);
            state["profile"] = json!(r.profile);
            json!({"started":true,"attempt":attempt})
        }
        "finish_upload"
            if matches!(
                state["status"].as_str(),
                Some("prepared" | "uploading" | "registered")
            ) =>
        {
            let token = r
                .attachment
                .as_deref()
                .filter(|v| !v.is_empty() && v.len() <= 200)
                .ok_or_else(|| anyhow!("invalid_request"))?;
            let token_hash = digest(token.as_bytes());
            ensure!(
                state["token_hash"].is_null() || state["token_hash"] == token_hash,
                "artifact_conflict"
            );
            state["status"] = json!("registered");
            state["token_hash"] = json!(token_hash);
            json!({"artifact":state["artifact"]})
        }
        _ => return Err(anyhow!("artifact_conflict")),
    };
    sqlx::query("UPDATE qintopia_agent_os.work_items SET metadata=jsonb_set(metadata,'{internal_card}',$2),status=$3 WHERE id=$1")
        .bind(work).bind(&state).bind(if state["status"]=="registered"{"completed"}else{"processing"}).execute(&mut **tx).await?;
    audit(
        tx,
        Some(work),
        "internal_card_step",
        None,
        json!({"profile":r.profile,"operation":r.operation}),
    )
    .await?;
    Ok(result)
}
