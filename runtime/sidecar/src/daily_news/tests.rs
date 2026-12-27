use super::*;
use chrono_tz::Asia::Shanghai;
use std::collections::HashSet;

fn now() -> DateTime<Utc> {
    "2026-12-28T00:00:00Z".parse().unwrap()
}

fn day() -> NaiveDate {
    now().with_timezone(&Shanghai).date_naive()
}

fn article(n: usize) -> Value {
    json!({"id":format!("n{n}"),"title":format!("模拟进展：第 {n} 项公共服务"),
        "author_name":"模拟新闻台","url":format!("https://example.invalid/n/{n}"),
        "publish_date":"2026-12-28 07:15:56","summary":"已公布 12 项服务。\n另有 2 项待评估。"})
}

fn pick(n: usize) -> Value {
    json!({"id":format!("n{n}"),"sentences":[0]})
}

#[test]
fn daily_news_schedule_round_trip_and_local_weekdays() -> Result<()> {
    let days = vec![1, 2, 3, 4, 5];
    let mut schedule = Schedule {
        time: "09:00".into(),
        days,
        timezone: "Asia/Shanghai".into(),
    };
    assert_eq!(
        Schedule::read(&schedule.trigger()?, schedule.timezone.clone())?,
        schedule
    );
    assert_eq!(
        schedule.next("2026-12-25T01:00:00Z".parse()?)?,
        now() + Duration::hours(1)
    );
    schedule.days = (1..=7).collect();
    assert_eq!(
        schedule.next("2026-12-25T01:00:00Z".parse()?)?,
        "2026-12-26T01:00:00Z".parse::<DateTime<Utc>>()?
    );
    let fallback = Schedule {
        time: "01:30".into(),
        timezone: "America/New_York".into(),
        days: schedule.days.clone(),
    };
    let first: DateTime<Utc> = "2026-11-01T05:30:00Z".parse()?;
    let second = first + Duration::hours(1);
    let next_day = first + Duration::hours(25);
    let day = first.date_naive();
    assert_eq!(fallback.next(first)?, second);
    assert_eq!(fallback.eligible(second, None, &[])?, second);
    assert_eq!(fallback.eligible(first, Some(day), &[])?, next_day);
    assert_eq!(fallback.eligible(second, None, &[day])?, next_day);
    schedule.time = "25:30".into();
    assert!(schedule.trigger().is_err());
    schedule.time = "09:00".into();
    for d in [vec![], vec![0], vec![8], vec![1, 1]] {
        schedule.days = d;
        assert!(schedule.trigger().is_err());
    }
    schedule.days = vec![1];
    schedule.timezone = "not/a/timezone".into();
    assert!(schedule.trigger().is_err());
    Ok(())
}

#[test]
fn everyday_settings_are_partial_and_bounded() -> Result<()> {
    let s = Settings::default().changed(
        &json!({"category":"ai","limit":10,"template":{"style":"聚焦实用案例","title":"科技速读"}}),
    )?;
    let changed = s.changed(&json!({"template":{"sources":"footer"},"feed":"mobile"}))?;
    assert_eq!(changed.limit, 10);
    assert_eq!(changed.template.style, "聚焦实用案例");
    assert_eq!(changed.template.title, "科技速读");
    for patch in [
        json!({"limit":21}),
        json!({"limit":0}),
        json!({"window_minutes":0}),
        json!({"lookback_hours":169}),
        json!({"template":{"title":"@所有人"}}),
        json!({"provider":"https://example.invalid"}),
        json!({"template":{"sources":"none"}}),
        json!({"template":{"raw":"override"}}),
        json!({"exclude":[""]}),
        json!({"preference":"x\u{202e}y"}),
        json!({"template":{"title":"a\u{2028}b"}}),
        json!({"chat_id":"other"}),
        json!({"feed":"unknown"}),
    ] {
        assert!(s.changed(&patch).is_err(), "{patch}");
    }
    Ok(())
}

#[test]
fn candidate_checks_time_origin_ai_and_exclusions() -> Result<()> {
    let base = Settings::default();
    let history = HashSet::new();
    let valid = |v: &Value, s: &Settings| {
        editor::select(std::slice::from_ref(v), s, now(), day(), &history).is_ok()
    };
    for (key, value) in [
        ("url", "http://example.invalid"),
        ("url", "https://127.0.0.1/x"),
        ("url", "https://a:b@example.invalid"),
        ("publish_date", "2026-12-28 08:00:01"),
        ("publish_date", "2026-12-27 07:59:59"),
        ("publish_date", "invalid"),
        ("title", ""),
        ("author_name", ""),
        ("summary", "@所有人"),
        ("author_name", "来源\u{2067}伪装"),
        ("title", "模拟\u{202e}来源与标题"),
        ("id", "n/1"),
    ] {
        let mut row = article(1);
        row[key] = json!(value);
        assert!(!valid(&row, &base), "{key}={value}");
    }
    let mut row = article(2);
    let money = base.changed(&json!({"feed":"money"}))?;
    assert!(!valid(&row, &money));
    row["type"] = json!("money");
    assert!(valid(&row, &money));
    row["publish_date"] = json!("2026-12-27 08:00:00");
    assert!(valid(&row, &base));
    row["publish_date"] = json!("2026-12-26 08:00:00");
    assert!(valid(&row, &base.changed(&json!({"monday_hours":72}))?));
    let ai = base.changed(&json!({"category":"ai","exclude":["娱乐"]}))?;
    // Simulate semantic selection over eligible articles. No topic keyword,
    // fallback enumeration, or incidental substring should decide the edition.
    let mut batch = [article(1), article(2), article(3)];
    batch[0]["title"] = json!("模拟 railway 交通资讯");
    batch[1]["title"] = json!("New reagent for water sampling");
    batch[2]["title"] = json!("稀疏专家网络量化后可在手机上离线作答");
    let choices = editor::select(&batch, &ai, now(), day(), &HashSet::new())?;
    let edited = editor::render(None, &ai, day(), &choices, json!({"items":[pick(3)]}))?;
    assert!(edited.text.contains("稀疏专家网络"));
    assert!(!edited.text.contains("railway") && !edited.text.contains("reagent"));
    assert!(
        matches!(editor::render(None, &ai,day(),&choices,json!({"items":[]})),
             Err(e) if e.to_string()=="news_editor_empty")
    );
    let mut row = article(1);
    for headline in [
        "开源小模型公布端侧推理配置",
        "小语言模型发布本地运行指南",
        "AI Agent 评测加入撤权场景",
    ] {
        row["title"] = json!(headline);
        assert!(valid(&row, &ai), "{headline}");
    }
    row["title"] = json!("模拟开源 AI 工具发布");
    assert!(valid(&row, &ai));
    row["summary"] = json!("娱乐游戏专用。");
    assert!(!valid(&row, &ai));
    let phrase = base.changed(&json!({"exclude":["Open Source"]}))?;
    let spaced = base.changed(&json!({"exclude":["Open  Source"]}))?;
    row["title"] = json!("模拟项目 Open");
    row["summary"] = json!("source materials available.");
    assert!(valid(&row, &phrase), "phrase crossed a field boundary");
    row["summary"] = json!("An open  source release.");
    assert!(!valid(&row, &spaced));
    assert!(valid(&row, &phrase));
    row["summary"] = json!("An OPEN SOURCE release.");
    assert!(!valid(&row, &phrase));
    assert!(valid(&row, &spaced));
    row["title"] = json!("模拟 Open Source 项目");
    row["summary"] = json!("正常发布。");
    assert!(!valid(&row, &phrase));
    Ok(())
}

#[test]
fn source_identity_title_and_history_are_independent() -> Result<()> {
    let s = Settings::default();
    let mut id = article(2);
    id["id"] = json!("n1");
    let mut title = article(3);
    title["title"] = json!("模拟进展！第1项公共服务");
    let mut url = article(4);
    url["url"] = json!("https://example.invalid/n/1?utm_source=sim#fragment");
    let choices = editor::select(
        &[article(1), id, title, url],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    assert_eq!(choices.len(), 1);
    let edition = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    assert_eq!(edition.keys.len(), 3);
    let history = edition.keys.into_iter().collect();
    assert!(
        matches!(editor::select(&[article(1)],&s,now(),day(),&history),Err(e) if e.to_string()=="news_edition_duplicate")
    );
    assert!(editor::select(&[article(2)], &s, now(), day(), &history).is_ok());
    Ok(())
}

#[test]
fn syndicated_articles_match_across_titles_and_editions_without_merging_corrections() -> Result<()>
{
    let s = Settings::default();
    let summary =
        "模拟科技馆周末开放时间将延长两小时，新增三场科普讲座。每一场暂定开放 120 个预约名额。";
    let mut original = article(1);
    original["summary"] = json!(summary);
    let mut reprint = article(2);
    reprint["summary"] = json!(summary.replace("。每", "。\n每"));
    reprint["author_name"] = json!("模拟地方报");
    let mut corrected = article(3);
    corrected["summary"] = json!(summary.replace("120", "102"));
    let choices = editor::select(
        &[original, reprint.clone(), corrected.clone()],
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    let edition = editor::render(
        None,
        &s,
        day(),
        &choices,
        json!({"items":[pick(1),pick(3)]}),
    )?;
    assert_eq!(choices.len(), 2);
    assert!(edition.text.contains("第 3 项"));
    assert!(!edition.text.contains("模拟地方报"));
    let first = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    let history = first.keys.into_iter().collect();
    assert!(
        matches!(editor::select(&[reprint], &s, now(), day(), &history), Err(e) if e.to_string()=="news_edition_duplicate")
    );
    assert!(editor::select(&[corrected], &s, now(), day(), &history).is_ok());

    let numeric = |index, value: &str| {
        let mut row = article(index);
        row["title"] = json!(format!("模拟本月变化 {value}"));
        row["summary"] = json!(format!("本次修订为 {value}。"));
        row
    };
    let revisions = [
        numeric(1, "+5%"),
        numeric(2, "-5%"),
        numeric(3, "＋5％"),
        numeric(4, "−5%"),
        numeric(5, "1.5%"),
        numeric(6, "15%"),
    ];
    let same = editor::select(&revisions, &s, now(), day(), &HashSet::new())?;
    assert_eq!(same.len(), 4);
    let first = editor::render(None, &s, day(), &same, json!({"items":[pick(1),pick(5)]}))?;
    let history = first.keys.into_iter().collect();
    let next = editor::select(&revisions[1..], &s, now(), day(), &history)?;
    assert_eq!(next.len(), 2);
    let next = editor::render(None, &s, day(), &next, json!({"items":[pick(2),pick(6)]}))?;
    assert!(next.text.contains("-5%") && next.text.contains("15%"));
    Ok(())
}

#[test]
fn english_summary_keeps_complete_sentences() -> Result<()> {
    let first =
        "Dr. Lee measured a 3.14 percent change during the trial at the U.S. research center.";
    let second = "The researchers used an AI model to check the results against independent field measurements.";
    let mut a = article(1);
    a["summary"] = json!(format!("{first} {second} Is it final? No!"));
    let s = Settings::default().changed(&json!({"category":"ai","template":{"sentences":3}}))?;
    a["type"] = json!(s.feed);
    let c = editor::select(&[a], &s, now(), day(), &HashSet::new())?;
    assert_eq!(
        json!(c)[0]["sentences"],
        json!([first, second, "Is it final?", "No!"])
    );
    let selected = json!({"items":[{"id":"n1","sentences":[0,1,2]}]});
    let edition = editor::render(None, &s, day(), &c, selected)?;
    assert!(edition
        .text
        .contains(&format!("{first} {second} Is it final?")));
    assert!(!edition.text.contains("No!"));
    Ok(())
}

#[test]
fn editor_cannot_add_words_numbers_links_or_targets() -> Result<()> {
    let s = Settings::default();
    let choices = editor::select(&[article(1)], &s, now(), day(), &HashSet::new())?;
    for selection in [
        json!({"items":[]}),
        json!({"items":[pick(2)]}),
        json!({"items":[pick(1),pick(1)]}),
        json!({"items":[pick(1)],"group":"other"}),
        json!({"items":[{"id":"n1","sentences":[2]}]}),
        json!({"items":[{"id":"n1","sentences":[0],"text":"变成 99 项"}]}),
        json!({"items":[{"id":"n1","sentences":[1,0]}]}),
    ] {
        assert!(editor::render(None, &s, day(), &choices, selection).is_err());
    }
    let edition = editor::render(None, &s, day(), &choices, json!({"items":[pick(1)]}))?;
    assert!(edition.text.contains("已公布 12 项服务。"));
    assert!(!edition.text.contains("另有"));
    assert!(edition
        .text
        .contains("来源：模拟新闻台 https://example.invalid/n/1"));
    let external = serde_json::to_string(&choices)?;
    assert!(!external.contains("example.invalid") && !external.contains("模拟新闻台"));
    Ok(())
}

#[test]
fn full_fifteen_item_template_and_short_edition() -> Result<()> {
    let s = Settings::default()
        .changed(&json!({"template":{"highlights":3,"layout":"spaced","sources":"footer"}}))?;
    let choices = editor::select(
        &(1..=16).map(article).collect::<Vec<_>>(),
        &s,
        now(),
        day(),
        &HashSet::new(),
    )?;
    let render = |n| {
        editor::render(
            None,
            &s,
            day(),
            &choices,
            json!({"items":(1..=n).map(pick).collect::<Vec<_>>()}),
        )
    };
    let edition = render(15)?;
    assert_eq!(edition.text.matches("https://example.invalid/").count(), 15);
    assert!(
        edition.text.contains("重点新闻")
            && edition.text.contains("其他新闻")
            && edition.text.contains("\n\n来源\n01 ")
    );
    assert!(render(16).is_err());
    assert_eq!(render(3)?.text.matches("模拟新闻台").count(), 3);

    let long = (1..=15)
        .map(|i| {
            let mut row = article(i);
            row["url"] = json!(format!("https://example.invalid/{}/{i}", "a".repeat(150)));
            row["summary"] = json!(format!("第{i}项{}。", "好".repeat(140)));
            row["publish_date"] = json!(format!("2026-12-28 07:{:02}:00", 30 - i));
            row
        })
        .collect::<Vec<_>>();
    let choices = editor::select(&long, &s, now(), day(), &HashSet::new())?;
    let selection = json!({"items": (1..=15).map(pick).collect::<Vec<_>>()});
    for sources in ["inline", "footer"] {
        let settings = s.changed(&json!({"template":{"sources":sources}}))?;
        let edited = editor::render(None, &settings, day(), &choices, selection.clone())?;
        let count = edited.text.matches("模拟新闻台").count();
        assert!((1..15).contains(&count));
        assert!(edited.text.chars().count() <= 4000);
        let expected = editor::render(
            None,
            &settings,
            day(),
            &choices,
            json!({"items":(1..=count).map(pick).collect::<Vec<_>>()}),
        )?;
        assert_eq!(edited.text, expected.text);
        assert_eq!(edited.keys, expected.keys);
        assert_eq!(edited.oldest, expected.oldest);
        let remaining = editor::select(
            &long,
            &settings,
            now(),
            day(),
            &edited.keys.into_iter().collect(),
        )?;
        assert_eq!(remaining.len(), 15 - count);
        assert!(edited
            .text
            .contains(long[count - 1]["url"].as_str().unwrap()));
        assert!(edited
            .text
            .contains(long[count - 1]["summary"].as_str().unwrap()));
        assert!(!edited.text.contains(long[count]["url"].as_str().unwrap()));
        let exact = edited.text.chars().count();
        let same = editor::render(Some(exact), &settings, day(), &choices, selection.clone())?;
        assert_eq!(same.text, edited.text);
        let less = editor::render(
            Some(exact - 1),
            &settings,
            day(),
            &choices,
            selection.clone(),
        )?;
        assert_eq!(less.text.matches("模拟新闻台").count(), count - 1);
        assert!(
            matches!(editor::render(Some(1), &settings, day(), &choices, selection.clone()),
            Err(e) if e.to_string()=="news_preview_too_long")
        );
        let mut invalid = selection.clone();
        invalid["items"][14]["sentences"] = json!([99]);
        assert!(
            matches!(editor::render(None, &settings, day(), &choices, invalid),
            Err(e) if e.to_string()=="news_editor_invalid")
        );
    }
    Ok(())
}
