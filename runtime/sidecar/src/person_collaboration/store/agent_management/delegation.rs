//! The business defines delegable actions; the host owns identity and receipts.
use super::*;

pub(super) const ACTIONS: &[&str] = &[
    "view",
    "preview",
    "change_time",
    "configure",
    "pause",
    "resume",
];

fn details(grant: &Value) -> Result<String> {
    let labels = grant["permissions"]
        .as_array()
        .context("invalid_arguments")?
        .iter()
        .map(|a| {
            Ok(match a.as_str() {
                Some("view") => "查看计划",
                Some("preview") => "试稿",
                Some("change_time") => "调整时间和周期",
                Some("configure") => "修改内容与模板",
                Some("pause") => "暂停",
                Some("resume") => "恢复",
                _ => bail!("invalid_arguments"),
            })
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

pub(super) fn display(p: &Value, access: &Access) -> Result<String> {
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
        format!("收回{}。", details(&p["before"])?)
    } else {
        let old = if p["before"].is_null() {
            String::new()
        } else {
            format!("替换原权限{}。", details(&p["before"])?)
        };
        format!("{old}授予{}。不能转授或审批发布。", details(&p["after"])?)
    };
    let mode = if access.simulated { "模拟" } else { "" };
    Ok(format!("{mode}每日新闻委派 · 「{scope}」的「{group}」\n对象「{person}」\n{change}不更改计划或群发布许可。\n确认这项变更吗？"))
}
