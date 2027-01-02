//! The business defines delegable actions; the host owns identity and receipts.
use super::*;

use std::collections::BTreeMap;

#[derive(Serialize)]
pub(super) struct Declaration {
    pub name: String,
    pub actions: BTreeMap<String, String>,
    #[serde(skip)]
    pub updated: DateTime<Utc>,
}

pub(super) async fn load(tx: &mut Tx<'_>) -> Result<BTreeMap<String, Declaration>> {
    let rows = sqlx::query(
        "SELECT capability_key, display_name, actions, updated_at
        FROM qintopia_agent_os.management_delegations FOR SHARE",
    )
    .fetch_all(&mut **tx)
    .await?;
    let mut registered = BTreeMap::new();
    for row in rows {
        let declaration = Declaration {
            name: row.get("display_name"),
            actions: serde_json::from_value(row.get("actions"))?,
            updated: row.get("updated_at"),
        };
        registered.insert(row.get("capability_key"), declaration);
    }
    Ok(registered)
}

fn details(grant: &Value, business: &Declaration) -> Result<String> {
    let labels = grant["permissions"]
        .as_array()
        .context("invalid_arguments")?
        .iter()
        .map(|key| {
            key.as_str()
                .and_then(|a| business.actions.get(a))
                .map(String::as_str)
                .context("invalid_arguments")
        })
        .collect::<Result<Vec<_>>>()?;
    let term = if let Some(days) = grant["duration_days"].as_i64() {
        format!("确认后 {days} 天")
    } else if let Some(until) = grant["expires"].as_str() {
        format!("截至 {until}")
    } else {
        "未单设到期日".to_owned()
    };
    Ok(format!("{}（{term}）", labels.join("、")))
}

pub(super) fn display(p: &Value, access: &Access, business: &Declaration) -> Result<String> {
    let label = |key: &str| {
        p[key].as_str().filter(|s| !s.trim().is_empty() && !s.chars().any(|c| c.is_control() || matches!(c, '「' | '」' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}'))).context("management_group_ambiguous")
    };
    let (person, group, scope) = (label("applicant_name")?, label("group")?, label("scope")?);
    ensure!(
        access
            .applications
            .iter()
            .filter(|m| m.name.trim() == person.trim())
            .count()
            == 1
            && access
                .groups
                .iter()
                .filter(|g| g.name.trim() == group.trim() && g.scope.trim() == scope.trim())
                .count()
                == 1,
        "management_group_ambiguous"
    );
    let change = if p["action"] == "revoke" {
        format!("收回{}。", details(&p["before"], business)?)
    } else {
        let old = if p["before"].is_null() {
            String::new()
        } else {
            format!("替换原权限{}。", details(&p["before"], business)?)
        };
        format!(
            "{old}授予{}。不能转授或审批发布。",
            details(&p["after"], business)?
        )
    };
    let mode = if access.simulated { "模拟" } else { "" };
    let name = &business.name;
    Ok(format!("{mode}{name}委派 · 「{scope}」的「{group}」\n对象「{person}」\n{change}不改变业务执行或群发布许可。\n如同意，请引用这条预览回复确认。"))
}
