//! Building-local style samples. This endpoint can neither approve nor deliver a welcome.
use crate::person_collaboration::{
    authorize_current, effective_knowledge_in, put_knowledge_in, KnowledgeWrite,
};
use anyhow::{ensure, Result};
use chrono::{DateTime, Utc};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::PgPool;
use uuid::Uuid;

pub(crate) fn mounted() -> bool {
    std::env::var("QINTOPIA_RESIDENT_ARRIVAL_EDITOR_ENABLE").as_deref() == Ok("1")
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
enum Edit {
    Show {},
    Sample {
        preview: String,
        formal: String,
        expected_version: i64,
    },
    Confirm {
        sample_ref: Uuid,
        expected_version: i64,
    },
}

pub(super) fn valid_copy(text: &str) -> bool {
    // Python's str.isprintable allows ASCII space but rejects format
    // marks (including bidi overrides), private use and other separators.
    static HIDDEN: std::sync::LazyLock<regex::Regex> =
        std::sync::LazyLock::new(|| regex::Regex::new(r"[^\p{L}\p{M}\p{N}\p{P}\p{S} ]").unwrap());
    static NUMBER: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"[零一二三四五六七八九十百千万两][\s.、-]*[零一二三四五六七八九十百千万两栋楼号室年月日点层单元房]").unwrap()
    });
    let rest = text
        .replace("{name}", "")
        .replace("{arrival}", "")
        .replace("{about}", "");
    text.chars().count() <= 240
        && text.matches("{name}").count() == 1
        && text.matches("{arrival}").count() == 1
        && text.matches("{about}").count() <= 1
        && !rest.trim().is_empty()
        && !HIDDEN.is_match(&rest)
        && !NUMBER.is_match(&rest)
        && !rest.chars().any(|c| c.is_numeric() || "{}@:/".contains(c))
        && ![
            "微信", "手机", "电话", "证件", "房号", "http", "www.", "入住", "退房",
        ]
        .iter()
        .any(|s| rest.to_lowercase().contains(s))
}

pub(crate) struct Turn<'a> {
    pub tenant: &'a str,
    pub person: Uuid,
    pub scope: Uuid,
    pub message: Uuid,
    pub sent_at: DateTime<Utc>,
}

pub(crate) async fn edit(pool: &PgPool, turn: Turn<'_>, args: Value) -> Result<Value> {
    let edit: Edit = serde_json::from_value(args)?;
    let Turn {
        tenant,
        person,
        scope,
        message,
        sent_at,
    } = turn;
    let mut tx = pool.begin().await?;
    sqlx::query(
        "SELECT 1 FROM qintopia_agent_os.collaboration_tenants WHERE tenant_key=$1 FOR UPDATE",
    )
    .bind(tenant)
    .fetch_one(&mut *tx)
    .await?;
    let rights = authorize_current(
        &mut tx,
        tenant,
        person,
        scope,
        "erhua",
        "community_service",
        "change_rules",
    )
    .await?;
    ensure!(
        rights.status == "autonomous" && rights.grant_id.is_some(),
        "scope_access_denied"
    );
    let routes: Vec<Uuid>=sqlx::query_scalar("SELECT t.id FROM qintopia_agent_os.welcome_foundation_targets f
        JOIN qintopia_agent_os.welcome_targets t ON t.id=f.target_id
        JOIN qintopia_agent_os.resident_arrival_routes r ON r.target_id=t.id AND r.tenant_key=f.tenant_key
        WHERE f.tenant_key=$1 AND f.scope_id=$2 AND r.authority_person=$3 AND r.authority_grant=$4
        AND t.kind='building' AND t.enabled AND r.enabled AND r.profile='erhua' FOR SHARE OF f,t,r")
        .bind(tenant).bind(scope).bind(person).bind(rights.grant_id).fetch_all(&mut *tx).await?;
    ensure!(routes.len() == 1, "scope_access_denied");
    let target = routes[0];
    let sample = effective_knowledge_in(&mut tx, tenant, scope, "arrival_sample", None).await?;
    let style = effective_knowledge_in(&mut tx, tenant, scope, "arrival_style", None).await?;
    let active_version = style.as_ref().map_or(0, |v| v.version);
    let visible = |v: &crate::person_collaboration::KnowledgeVersion| {
        v.author == person
            && Some(v.authority_grant) == rights.grant_id
            && v.content["target"] == json!(target)
    };
    let (key, expected_version, content) = match edit {
        Edit::Show {} => {
            let render = |v: &crate::person_collaboration::KnowledgeVersion| json!({"ref":v.id,"preview":v.content["preview"],"formal":v.content["formal"]});
            return Ok(
                json!({"sample_version":sample.as_ref().map_or(0,|v|v.version),
                "style_version":active_version,"sample":sample.as_ref().filter(|v|visible(v)).map(render),
                "style":style.as_ref().filter(|v|visible(v)).map(render)}),
            );
        }
        Edit::Sample {
            preview,
            formal,
            expected_version,
        } => {
            ensure!(
                valid_copy(&preview) && valid_copy(&formal),
                "invalid_arguments"
            );
            (
                "arrival_sample",
                expected_version,
                json!({"preview":preview,"formal":formal,"target":target,"message":message,"sent_at":sent_at,"style_version":active_version}),
            )
        }
        Edit::Confirm {
            sample_ref,
            expected_version,
        } => {
            let draft = sample
                .filter(|v| visible(v) && v.id == sample_ref)
                .ok_or_else(|| anyhow::anyhow!("knowledge_version_conflict"))?;
            ensure!(
                draft.content["message"] != json!(message)
                    && sent_at
                        > serde_json::from_value::<DateTime<Utc>>(
                            draft.content["sent_at"].clone()
                        )?
                    && draft.content["style_version"] == expected_version,
                "knowledge_version_conflict"
            );
            (
                "arrival_style",
                expected_version,
                json!({"preview":draft.content["preview"],"formal":draft.content["formal"],"target":target,"sample_ref":sample_ref,"message":message}),
            )
        }
    };
    let saved = put_knowledge_in(
        &mut tx,
        tenant,
        person,
        &KnowledgeWrite {
            operation_id: message,
            expected_version,
            scope,
            key: key.into(),
            kind: "rule".into(),
            shared: false,
            case_ref: None,
            content,
            effective_at: None,
            effective_until: None,
        },
    )
    .await?;
    tx.commit().await?;
    Ok(
        json!({"kind":key,"ref":saved.id,"version":saved.version,"preview":saved.content["preview"],"formal":saved.content["formal"],"sent":false}),
    )
}
