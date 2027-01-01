//! The model sees only a style sample and holes. The private host fills them
//! once. Store the wording and final digest without copying the Feishu row.
use super::{context, formal, Request, Scope};
use crate::person_collaboration::effective_knowledge_in;
use crate::resident_welcome::{digest, editor, store::create_profile_work};
use anyhow::{anyhow, ensure, Result};
use serde_json::{json, Value};
use sqlx::{Postgres, Transaction};
use uuid::Uuid;

pub(super) async fn plan(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    case: Uuid,
    space: Uuid,
    basis: &Value,
) -> Result<Value> {
    // Reobservations, new attempts and a renewed execution epoch never
    // change the wording for this published version of a stay.
    let d = &basis["destination"];
    let phase = basis["phase"].as_str().unwrap();
    let version = digest(&serde_json::to_vec(&json!([
        case,
        phase,
        d["target"],
        d["application"],
        d["arrival_date"],
        basis["case_version"],
        basis["field_hash"],
        basis["application_revision"],
        basis["consent_version"]
    ]))?);
    let key = format!("arrival-draft/{version}");
    let saved: Option<Value> = sqlx::query_scalar("SELECT payload FROM qintopia_agent_os.work_items WHERE idempotency_key=$1 AND work_item_type='welcome_card' AND target_agent='erhua' AND status='completed'")
        .bind(&key).fetch_optional(&mut **tx).await?;
    if let Some(mut saved) = saved {
        saved["key"] = json!(key);
        return Ok(saved);
    }
    let style = effective_knowledge_in(tx, &scope.tenant, space, "arrival_style", None).await?;
    // Preserve the established deterministic workbench fixtures only.
    if scope.mode == "synthetic" && style.is_none() {
        return Ok(Value::Null);
    }
    let mut result = json!({"key":key});
    if let Some(style) = style {
        ensure!(
            json!(style.authority_grant) == basis["authority"]
                && style.content["target"] == d["target"]
                && style.content["sample_ref"].is_string()
                && style.content[phase]
                    .as_str()
                    .is_some_and(editor::valid_copy),
            "welcome_rule_required"
        );
        result["style"] = json!(style.id);
        result["sample"] = style.content[phase].clone();
    }
    Ok(result)
}

pub(super) async fn save(
    tx: &mut Transaction<'_, Postgres>,
    scope: &Scope,
    req: &Request,
) -> Result<Value> {
    let current = context::current(tx, scope, req).await?;
    let plan = &current["writing"];
    let key = plan["key"]
        .as_str()
        .ok_or_else(|| anyhow!("invalid_request"))?;
    let template = req
        .draft
        .as_deref()
        .filter(|s| editor::valid_copy(s))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    let hash = req
        .content_hash
        .as_deref()
        .filter(|s| super::sha(s))
        .ok_or_else(|| anyhow!("invalid_request"))?;
    ensure!(
        req.phase.as_deref() == current["phase"].as_str()
            && req.basis_hash.as_deref() == current["basis_hash"].as_str()
            && current["parts"]["text"] != "sent"
            && !current["parts"]
                .as_object()
                .unwrap()
                .values()
                .any(|v| v == "sending" || v == "unknown"),
        "source_changed"
    );
    let name = formal::verified_name(req, &current)?;
    if current["phase"] == "formal" {
        ensure!(
            current["card"]["artifact"].is_string()
                && !template.contains("{about}")
                && digest(
                    template
                        .replace("{arrival}", "已经入住")
                        .replace("{name}", name)
                        .as_bytes()
                ) == hash,
            "source_changed"
        );
    }
    if !plan["template"].is_null() {
        ensure!(
            plan["template"] == template && plan["hash"] == hash,
            "source_changed"
        );
    } else {
        let work =
            create_profile_work(tx, key, "welcome_card", "erhua", "erhua", "completed").await?;
        let payload = json!({"template":template,"hash":hash,"style":plan["style"]});
        let changed=sqlx::query("UPDATE qintopia_agent_os.work_items SET payload=$2 WHERE id=$1 AND NOT (payload ? 'template')")
            .bind(work).bind(payload).execute(&mut **tx).await?.rows_affected();
        ensure!(changed == 1, "source_changed");
    }
    Ok(json!({"hash":hash}))
}
