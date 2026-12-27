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
    let current = current_card_key(tx, current).await?;
    // A restart can observe a different photo or template. Recover only the
    // original uploader's in-flight work in this cell, never a new upload.
    // receipt_basis checks the complete old key against the submitted journal.
    if r.operation == "open" {
        let pending: Option<String> = sqlx::query_scalar(
            "SELECT idempotency_key FROM qintopia_agent_os.work_items
             WHERE work_item_type='welcome_card' AND status='processing'
               AND target_agent='silaoshi' AND capability_key='resident_welcome.coordinate'
               AND metadata->'internal_card' @> $1 AND NOT starts_with(idempotency_key,$2)
             LIMIT 1 FOR SHARE",
        )
        .bind(
            json!({"binding":scope.binding,"application":app,"resource":r.resource,
                    "profile":r.profile,"status":"uploading"}),
        )
        .bind(&base)
        .fetch_optional(&mut **tx)
        .await?;
        if let Some(old) = pending {
            ensure!(
                old.starts_with(&format!(
                    "internal-card/{}/{app}/{}/",
                    scope.binding, r.resource
                )),
                "artifact_conflict"
            );
            return Ok((app, old, source));
        }
    }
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
        let prior = &saved["source"];
        let older = match (
            prior["revision"].as_i64(),
            prior["consent_version"].as_i64(),
        ) {
            (Some(revision), Some(consent)) => {
                (1..=now.0).contains(&revision)
                    && (1..=now.1).contains(&consent)
                    && (revision, consent) != now
                    && (existing == base
                        || matches_card_key(&existing, &format!("{base}/{revision}/{consent}")))
            }
            _ => false,
        };
        if completed && (older || saved["receipt_only"] == true || (legacy && now != (1, 1))) {
            continue;
        }
        ensure!(saved["receipt_only"] != true, "source_changed");
        // A restart loses the attempt in memory. The original uploader may
        // recover it only to read back a previously submitted attachment.
        let recover = (legacy
            || (older
                && existing != base
                && prior["material"] == r.material
                && prior["template"] == r.template
                && prior["field_hash"].as_str().is_some_and(sha)))
            && r.operation == "open"
            && saved["status"] == "uploading"
            && row.get::<&str, _>("status") == "processing"
            && saved["binding"] == json!(scope.binding)
            && saved["application"] == json!(app)
            && saved["resource"] == r.resource
            && saved["profile"] == r.profile
            && saved["digest"].as_str().is_some_and(sha)
            && saved["attempt"]
                .as_str()
                .is_some_and(|id| Uuid::parse_str(id).is_ok());
        ensure!(
            matched.is_none()
                && (recover
                    || ((existing == base || existing == current)
                        && (saved["source"] == source || (legacy && completed && now == (1, 1))))),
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

// A verified attachment may arrive after consent was renewed. Only the
// original uploader can settle its existing attempt. The historical source
// stays on the card and cannot become a current approval.
async fn receipt_basis(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<(Uuid, String, Value, bool)> {
    let row = sqlx::query("SELECT a.id, a.revision, a.consent_version, a.field_hash,
            w.idempotency_key, w.metadata->'internal_card' AS card
        FROM qintopia_agent_os.application_intake_states i
        JOIN qintopia_agent_os.welcome_applications a ON a.id=i.application_id
        JOIN qintopia_agent_os.work_items w ON w.id=$5
        WHERE i.binding_id=$1 AND i.tenant_key=$2 AND i.resource_alias=$3 AND i.record_ref=$4
        AND w.work_item_type='welcome_card' AND w.target_agent='silaoshi'
        AND w.capability_key='resident_welcome.coordinate'
        AND w.metadata->'internal_card' @> jsonb_build_object('application',a.id,'binding',i.binding_id,
            'profile',$6::text,'attempt',$7::uuid,'resource',$8::text)
        FOR SHARE OF i,a FOR UPDATE OF w")
        .bind(scope.binding).bind(&scope.tenant).bind(&scope.alias).bind(&r.record)
        .bind(r.work).bind(&r.profile).bind(r.attempt).bind(&r.resource)
        .fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("artifact_conflict"))?;
    let app: Uuid = row.get("id");
    let card: Value = row.get("card");
    let base = key(scope, app, r);
    if card.get("source").is_none() {
        ensure!(
            row.get::<&str, _>("idempotency_key") == base
                && (card["status"] == "uploading"
                    || (card["status"] == "registered" && card["receipt_only"] == true))
                && card["artifact"]
                    .as_str()
                    .is_some_and(|id| Uuid::parse_str(id).is_ok()),
            "artifact_conflict"
        );
        return Ok((app, base, Value::Null, true));
    }
    let source = &card["source"];
    let revision = source["revision"]
        .as_i64()
        .ok_or_else(|| anyhow!("artifact_conflict"))?;
    let consent = source["consent_version"]
        .as_i64()
        .ok_or_else(|| anyhow!("artifact_conflict"))?;
    let now = (
        row.get::<i64, _>("revision"),
        row.get::<i64, _>("consent_version"),
    );
    let key: String = row.get("idempotency_key");
    ensure!(
        matches_card_key(&key, &format!("{base}/{revision}/{consent}"))
            && matches!(card["status"].as_str(), Some("uploading" | "registered"))
            && source["field_hash"] == r.field_hash
            && source["material"] == r.material
            && source["template"] == r.template
            && (1..=now.0).contains(&revision)
            && (1..=now.1).contains(&consent),
        "artifact_conflict"
    );
    ensure!(
        !r.receipt_only || card["status"] == "uploading" || card["receipt_only"] == true,
        "artifact_conflict"
    );
    let historical = r.receipt_only
        || card["receipt_only"] == true
        || (revision, consent) != now
        || row.get::<String, _>("field_hash") != r.field_hash;
    Ok((app, key, source.clone(), historical))
}

pub(super) async fn archive(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    r: &Request,
) -> Result<Value> {
    check(r)?;
    let (app, key, source, historical) = if r.operation == "finish_upload" && r.attempt.is_some() {
        receipt_basis(tx, scope, r).await?
    } else {
        let (app, key, source) = current_archive(tx, scope, r).await?;
        (app, key, source, false)
    };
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
        .bind(work).bind(&key).fetch_optional(&mut **tx).await?.ok_or_else(||anyhow!("source_changed"))?;
    let mut state = row.get::<Option<Value>, _>("state").unwrap_or(Value::Null);
    if r.operation == "open" {
        let known = known_attachments(tx, scope, app, &r.resource).await?;
        let attempt = (state["status"] == "uploading" && state["profile"] == r.profile)
            .then(|| state["attempt"].clone());
        let receipt_only = attempt.is_some() && state["source"] != source;
        let mut original = key.split('/').skip(4);
        let (material, template) = (original.next(), original.next());
        if receipt_only {
            ensure!(
                material.is_some_and(sha)
                    && template.is_some_and(sha)
                    && state["digest"].as_str().is_some_and(sha)
                    && state["attempt"]
                        .as_str()
                        .is_some_and(|id| Uuid::parse_str(id).is_ok()),
                "artifact_conflict"
            );
        }
        return Ok(
            json!({"work":work,"attempt":attempt,"receipt_only":receipt_only,
                   "receipt_material":receipt_only.then_some(material),
                   "receipt_template_hash":receipt_only.then_some(template),
                   "receipt_field_hash":receipt_only.then(|| state["source"]["field_hash"].clone()),
                   "known_attachments":known,"digest":state["digest"],"upload_status":state["status"],"token_hash":state["token_hash"]}),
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
            ensure!(
                state["status"] != "uploading" || r.attempt.is_some(),
                "artifact_conflict"
            );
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
            if historical && (source.is_null() || r.receipt_only) {
                state["receipt_only"] = json!(true);
            }
            state["status"] = json!("registered");
            state["token_hash"] = json!(token_hash);
            json!({"artifact":state["artifact"],"historical":historical})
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
