//! Render the precise news decision that will be bound to the private acknowledgement.
//! Names, extracted articles and other presentation text stay out of proposal storage.
use super::*;

// Compare visible labels only for ambiguity. Raw names, exact bindings and
// the accepted body still identify and authorize the actual decision.
fn visible_key(name: &str) -> String {
    static INVISIBLE: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        regex::Regex::new(r"[\p{Default_Ignorable_Code_Point}\p{Cf}\x{2800}]")
            .expect("valid Unicode label classes")
    });
    INVISIBLE
        .replace_all(name, "")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

fn label(value: &Value) -> Result<&str> {
    value
        .as_str()
        .filter(|name| {
            !visible_key(name).is_empty()
                && !name
                    .chars()
                    .any(|c| daily_news::display_control(c) || matches!(c, '「' | '」'))
        })
        .context("management_group_ambiguous")
}

fn grant_details(grant: &Value) -> Result<String> {
    let permissions = grant["permissions"]
        .as_array()
        .context("invalid_arguments")?;
    let mut actions = permissions
        .iter()
        .map(|v| {
            Ok(match v.as_str() {
                Some("view") => "查看计划",
                Some("create") => "新建计划（含时间、发送窗口和内容）",
                Some("change_time") => "调整时间、周期和单次跳过",
                Some("edit_content") => "修改内容和模板",
                Some("pause") => "暂停",
                Some("resume") => "恢复",
                Some("preview") => "预览样稿",
                Some("result") => "查看执行结果",
                _ => bail!("invalid_arguments"),
            })
        })
        .collect::<Result<Vec<_>>>()?;
    let term = if let Some(days) = grant["duration_days"].as_i64() {
        format!("有效期为确认后 {days} 天")
    } else if !grant["expires"].is_null() {
        let until: DateTime<Utc> = serde_json::from_value(grant["expires"].clone())?;
        format!(
            "有效至北京时间 {}",
            until
                .with_timezone(&chrono_tz::Asia::Shanghai)
                .format("%Y-%m-%d %H:%M:%S")
        )
    } else {
        "未单设到期日，受任职和撤权限制".to_owned()
    };
    if permissions.iter().any(|v| v == "change_time")
        && permissions.iter().any(|v| v == "edit_content")
    {
        actions.push("调整发送窗口");
    }
    Ok(format!("{}。{term}", actions.join("、")))
}

fn delegation(p: &Value) -> Result<String> {
    let person = label(&p["applicant_name"])?;
    let before = &p["before"];
    if p["action"] == "revoke" {
        return Ok(format!(
            "撤销「{person}」的每日新闻委派。\n原权限为{}。\n保留计划和历史。依赖该委派的计划将停止播报。",
            grant_details(before)?
        ));
    }
    let old = if before.is_null() {
        String::new()
    } else {
        format!(
            "本次会替换原委派。原权限为{}。依赖原委派的计划将停止播报，保留计划和历史。\n",
            grant_details(before)?
        )
    };
    Ok(format!(
        "向「{person}」委派每日新闻管理。\n{old}拟授予{}。\n仅限此群，不能转授或审批发布。",
        grant_details(&p["after"])?
    ))
}

fn publication(p: &Value) -> Result<String> {
    let before = if p["before"]["publication_allowed"] == true {
        "已允许"
    } else {
        "未生效"
    };
    let action = if p["after"]["publication_allowed"] == true {
        "开通"
    } else {
        "撤销"
    };
    let impact = &p["impact"];
    let active = &impact["active_plans"];
    let paused = &impact["paused_plans"];
    let description = impact["description"]
        .as_str()
        .context("invalid_arguments")?;
    Ok(format!(
        "当前许可{before}，拟{action}本群每日新闻发布许可。\n已启用 {active} 条计划，已暂停 {paused} 条。计划设置保持不变。\n{description}"
    ))
}

fn plan_fields(plan: &Plan) -> Result<Vec<String>> {
    let settings = &plan.settings;
    let template = &settings.template;
    let schedule = &plan.schedule;
    let days = match schedule.days.as_slice() {
        [1, 2, 3, 4, 5, 6, 7] => "每天".to_owned(),
        [1, 2, 3, 4, 5] => "周一至周五".to_owned(),
        days => days
            .iter()
            .map(|d| {
                ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"]
                    .get(usize::from(*d))
                    .copied()
                    .context("news_invalid_schedule")
            })
            .collect::<Result<Vec<_>>>()?
            .join("、"),
    };
    let at = if schedule.timezone == "Asia/Shanghai" {
        "北京时间"
    } else {
        &schedule.timezone
    };
    let category = if settings.category == "ai" {
        "AI"
    } else {
        "综合"
    };
    let source = daily_news::CATALOG
        .iter()
        .find(|provider| provider.id == settings.provider)
        .context("news_provider_unavailable")?;
    let feed = match settings.feed.as_str() {
        "default" if settings.category == "ai" => "默认科技",
        "default" => "默认不限栏目",
        "all" => "不限栏目",
        "tech" => "科技",
        "money" => "财经",
        "ent" => "娱乐",
        "sports" => "体育",
        "war" => "军事",
        "hot" => "热点",
        "auto" => "汽车",
        "game" => "游戏",
        "mobile" => "手机",
        "digi" => "数码",
        other => other,
    };
    let monday = if settings.monday_hours > 0 {
        format!("，周一 {} 小时", settings.monday_hours)
    } else {
        String::new()
    };
    let skip = plan
        .skip_date
        .map_or_else(|| "无跳过日期".to_owned(), |d| format!("跳过 {d}"));
    let sources = if template.sources == "inline" {
        "逐条标源"
    } else {
        "末尾列来源"
    };
    let layout = if template.layout == "spaced" {
        "条间空行"
    } else {
        "紧凑"
    };
    let preference = if settings.preference.is_empty() {
        "无特别偏好".to_owned()
    } else {
        serde_json::to_string(&settings.preference)?
    };
    // Quote and escape individual literals. A delimiter or a literal "无"
    // in the owner's input must remain distinguishable from the list format.
    let excluded = if settings.exclude.is_empty() {
        "无".to_owned()
    } else {
        settings
            .exclude
            .iter()
            .map(serde_json::to_string)
            .collect::<std::result::Result<Vec<_>, _>>()?
            .join("、")
    };
    Ok(vec![
        format!("{}，{days} {}（{at}）", template.title, schedule.time),
        format!(
            "{category}新闻，最多 {} 条，{} · {feed}",
            settings.limit, source.name
        ),
        format!(
            "最近 {} 小时{monday}，发送窗口 {} 分钟，{skip}",
            settings.lookback_hours, settings.window_minutes
        ),
        format!("选题偏好{preference}"),
        format!("排除词（任一命中）{excluded}"),
        format!(
            "{}，每条最多 {} 句摘要，重点 {} 条，{sources}，{layout}",
            template.style, template.sentences, template.highlights
        ),
    ])
}

fn plan_action(op: &str) -> Result<&'static str> {
    Ok(match op {
        "create" => "新建",
        "update" => "修改",
        "pause" => "暂停",
        "resume" => "恢复",
        _ => bail!("invalid_arguments"),
    })
}

fn plan(p: &Value, op: &str) -> Result<String> {
    let after: Plan = serde_json::from_value(p["after"].clone())?;
    let mut fields = plan_fields(&after)?;
    let action = plan_action(op)?;
    if !p["before"].is_null() {
        let before: Plan = serde_json::from_value(p["before"].clone())?;
        for (new, old) in fields.iter_mut().zip(plan_fields(&before)?) {
            if *new != old {
                *new = format!("{old} → {new}")
            }
        }
    }
    let next = if let Some(next) = after.next_run_at {
        format!(
            "下次计划时间 {}",
            next.with_timezone(&after.schedule.zone()?)
                .format("%Y-%m-%d %H:%M %Z")
        )
    } else {
        "计划暂停，恢复后再按时播报".to_owned()
    };
    Ok(format!(
        "{action}计划（第 {} 版）\n{}\n{next}。不立即发群，不改变发布许可。",
        after.version,
        fields.join("\n")
    ))
}

// A standalone decision has to name the business, target and action.
// When only the scope or plan details distinguish the target, require a quote.
fn direct_reply(p: &Proposal, access: &Access) -> Result<Option<String>> {
    let v = &p.preview;
    let group = label(&v["group"])?;
    // A quote can identify a specific message but cannot explain which
    // identically labelled room or person that message would affect.
    let scope = label(&v["scope"])?;
    let group_key = visible_key(group);
    let scope_key = visible_key(scope);
    let mut same_name = access
        .groups
        .iter()
        .filter(|g| visible_key(&g.name) == group_key);
    ensure!(
        same_name
            .clone()
            .filter(|g| visible_key(&g.scope) == scope_key)
            .count()
            == 1,
        "management_group_ambiguous"
    );
    if matches!(v["action"].as_str(), Some("grant" | "revoke")) {
        let person = label(&v["applicant_name"])?;
        let person_key = visible_key(person);
        ensure!(
            access
                .applications
                .iter()
                .filter(|m| visible_key(&m.name) == person_key)
                .count()
                == 1,
            "management_verified_applicant_required"
        );
        if person_key != person {
            return Ok(None);
        }
    }
    if p.change["requires_quote"] == true
        || group_key != group
        || same_name.nth(1).is_some()
        || !access
            .group(group)
            .is_ok_and(|g| json!(g.binding) == p.change["binding"])
    {
        return Ok(None);
    }
    let sentence = match v["action"].as_str() {
        Some("grant" | "revoke") => {
            let person = label(&v["applicant_name"])?;
            if v["action"] == "grant" {
                format!("确认把{group}的每日新闻委派给{person}")
            } else {
                format!("确认撤销{person}在{group}的每日新闻委派")
            }
        }
        Some("news") => match p.change["intent"]["operation"]
            .as_str()
            .context("invalid_arguments")?
        {
            "approve_publish" => format!("同意{group}发布每日新闻"),
            "revoke_publish" => format!("确认撤销{group}的每日新闻发布许可"),
            op => {
                let action = plan_action(op)?;
                let at = v["after"]["schedule"]["time"]
                    .as_str()
                    .context("invalid_arguments")?;
                format!("确认{action}{group}{at}的每日新闻")
            }
        },
        _ => bail!("invalid_arguments"),
    };
    Ok(Some(sentence))
}

// A duplicate sample proposal returns its receipt only. The signed digest stays
// bound to the first preview, without storing or fetching the articles again.
pub(in super::super) fn attach_display(
    p: &mut Proposal,
    access: &Access,
    sample: Option<&str>,
    stored: Option<&Value>,
) -> Result<Option<String>> {
    if !natural(&p.change) {
        return Ok(None);
    }
    let direct = direct_reply(p, access)?;
    if let Some(text) = &direct {
        p.change["direct_reply_hash"] = json!(digest(text.as_bytes()));
    }
    if p.change["intent"]["with_sample"] == true && sample.is_none() {
        // Only the article-bearing display is reused. Proposal::new recomputes
        // label_hash from group and scope; the caller checks the entire change.
        let old = stored.context("management_preview_conflict")?;
        ensure!(
            old["display_hash"].is_string(),
            "management_preview_conflict"
        );
        p.change["display_hash"] = old["display_hash"].clone();
        return Ok(None);
    }
    let display = render(p, direct.as_deref(), sample)?;
    ensure!(
        display.chars().count() <= PREVIEW_LIMIT,
        "news_preview_too_long"
    );
    p.change["display_hash"] = json!(digest(display.as_bytes()));
    Ok(Some(display))
}

pub(super) const PREVIEW_LIMIT: usize = 3500;

pub(in super::super) fn sample_budget(p: &Proposal, access: &Access) -> Result<usize> {
    let direct = direct_reply(p, access)?;
    let envelope = render(p, direct.as_deref(), Some(""))?;
    PREVIEW_LIMIT
        .checked_sub(envelope.chars().count())
        .filter(|remaining| *remaining > 0)
        .context("news_preview_too_long")
}

fn render(p: &Proposal, direct: Option<&str>, sample: Option<&str>) -> Result<String> {
    let v = &p.preview;
    let group = label(&v["group"])?;
    let scope = label(&v["scope"])?;
    let op = p.change["intent"]["operation"].as_str().unwrap_or_default();
    let (kind, description) = match p.change["action"].as_str() {
        Some("grant" | "revoke") => ("委派", delegation(v)?),
        Some("news") if daily_news::PUBLICATION_ACTIONS.contains(&op) => ("发布", publication(v)?),
        Some("news") => ("计划", plan(v, op)?),
        _ => bail!("invalid_arguments"),
    };
    let mut display = format!("每日新闻{kind}确认\n群「{group}」 · 范围「{scope}」\n{description}");
    if let Some(text) = sample {
        display.push_str("\n\n以下是本次设置的样稿\n");
        display.push_str(text);
        display.push('\n');
    }
    display.push_str("\n尚未变更。如同意，请在十分钟内引用这条预览回复“可以”。");
    if let Some(text) = direct {
        display.push_str(&format!("如只收到一份这样的预览，也可直接回复「{text}」。"));
    }
    Ok(display)
}
