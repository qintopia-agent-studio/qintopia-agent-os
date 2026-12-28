//! Wire format and positive evidence only. Callers own permissions and side effects.
use anyhow::{ensure, Result};
use serde_json::{json, Value};

use crate::strict_json::{parse_strict_bounded_slice, registry_json_limits};

pub(crate) const MAX_RESPONSE_BYTES: usize = 64 * 1024;

pub(crate) fn text_request(guid: &str, target: &str, text: &str, group: bool) -> Result<Vec<u8>> {
    ensure!(
        [guid, target]
            .iter()
            .all(|id| !id.is_empty() && id.trim() == *id && !id.chars().any(char::is_control))
            && !text.trim().is_empty()
            && !text
                .chars()
                .any(|c| c.is_control() && !matches!(c, '\n' | '\t')),
        "invalid QiWe text request"
    );
    let (method, content) = if group {
        ("/msg/sendHyperText", json!([{"subtype": 0, "text": text}]))
    } else {
        ("/msg/sendText", json!(text))
    };
    Ok(serde_json::to_vec(&json!({
        "method": method,
        "params": {"guid": guid, "toId": target, "isNoNeedRead": false, "content": content},
    }))?)
}

#[derive(Debug, Default, Eq, PartialEq)]
pub(crate) struct Receipt {
    pub server_id: Option<String>,
    pub unique_id: Option<String>,
}

fn identifier(value: &Value) -> Option<String> {
    value
        .as_u64()
        .map(|n| n.to_string())
        .or_else(|| value.as_str().filter(|s| !s.is_empty()).map(str::to_owned))
}

fn consistent(row: &Value, guid: &str, target: &str) -> bool {
    [
        ("code", 0),
        ("errorCode", 0),
        ("errcode", 0),
        ("isSendSuccess", 1),
    ]
    .iter()
    .all(|(k, v)| row.get(*k).is_none_or(|n| n.as_u64() == Some(*v)))
        && row
            .get("guid")
            .is_none_or(|v| !guid.is_empty() && v.as_str() == Some(guid))
        && row.get("success").is_none_or(|v| v.as_bool() == Some(true))
        && ["dryRun", "skipped", "duplicate"]
            .iter()
            .all(|k| row.get(*k).is_none_or(|v| v.as_bool() == Some(false)))
        && ["toId", "chatId", "chat_id", "roomId", "room_id", "to_id"]
            .iter()
            .all(|k| {
                row.get(*k)
                    .is_none_or(|v| identifier(v).as_deref() == Some(target))
            })
}

fn receipt(envelope: &Value, guid: &str, target: &str) -> Option<Receipt> {
    let item = match envelope.get("data")? {
        Value::Array(rows) if rows.len() == 1 => &rows[0],
        item => item,
    };
    if target.trim().is_empty()
        || envelope.get("code").is_none()
        || item.get("isSendSuccess").is_none()
    {
        return None;
    }
    let mut receipt = Receipt::default();
    for row in [item, envelope] {
        if !consistent(row, guid, target) {
            return None;
        }
        if let Some(value) = row.get("msgServerId") {
            let id = identifier(value)?;
            let n = id.parse::<u64>().ok()?;
            if n == 0
                || n.to_string() != id
                || receipt.server_id.as_ref().is_some_and(|other| other != &id)
            {
                return None;
            }
            receipt.server_id = Some(id);
        }
        if let Some(value) = row.get("msgUniqueIdentifier") {
            let id = value.as_str()?;
            if !(1..=240).contains(&id.len())
                || !id.bytes().all(|b| b.is_ascii_graphic())
                || receipt.unique_id.get_or_insert_with(|| id.to_owned()) != id
            {
                return None;
            }
        }
    }
    Some(receipt)
}

#[derive(Debug, Eq, PartialEq)]
pub(crate) enum Unconfirmed {
    Http,
    Invalid,
    Unverified(Option<i64>),
}

/// Errors denote unknown outcomes after a possible submission, never permission to resend.
pub(crate) fn parse_text_response(
    status: u16,
    body: &[u8],
    guid: &str,
    target: &str,
) -> Result<Receipt, Unconfirmed> {
    if !(200..300).contains(&status) {
        return Err(Unconfirmed::Http);
    }
    let envelope = parse_strict_bounded_slice(body, registry_json_limits(MAX_RESPONSE_BYTES))
        .map_err(|_| Unconfirmed::Invalid)?;
    receipt(&envelope, guid, target)
        .ok_or_else(|| Unconfirmed::Unverified(envelope.get("code").and_then(Value::as_i64)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn replays_shared_text_contract() {
        let cases: Value =
            serde_json::from_str(include_str!("../../../fixtures/qiwe/text-send.json")).unwrap();
        let input = &cases["input"];
        assert_eq!(input["requests"].as_array().unwrap().len(), 2);
        for (index, group) in [false, true].into_iter().enumerate() {
            let request = text_request("sim-account", "42", "早安", group).unwrap();
            assert_eq!(
                serde_json::from_slice::<Value>(&request).unwrap(),
                input["requests"][index]
            );
            let mut results = serde_json::Map::new();
            for case in input["responses"].as_array().unwrap() {
                let mut result = json!({"outcome":"unknown"});
                let mut body = case["body"].as_str().unwrap().to_owned();
                if let Some(unit) = case["repeat"].as_str() {
                    body.push_str(&unit.repeat(case["count"].as_u64().unwrap() as usize));
                }
                let mut body = body.into_bytes();
                if let Some(octets) = case["octets"].as_array() {
                    body.extend(
                        octets
                            .iter()
                            .map(|n| u8::try_from(n.as_u64().unwrap()).unwrap()),
                    );
                }
                body.extend_from_slice(case["tail"].as_str().unwrap_or_default().as_bytes());
                if let Ok(receipt) = parse_text_response(
                    u16::try_from(case["http"].as_u64().unwrap()).unwrap(),
                    &body,
                    "sim-account",
                    case["target"].as_str().unwrap_or("42"),
                ) {
                    result["outcome"] = json!("accepted");
                    if let Some(id) = receipt.server_id {
                        result["server_id"] = json!(id);
                    }
                    if let Some(id) = receipt.unique_id {
                        result["unique_id"] = json!(id);
                    }
                }
                let key = case["id"].as_str().unwrap();
                assert!(results.insert(key.into(), result).is_none());
            }
            assert_eq!(Value::Object(results), cases["expected"]);
        }
    }

    #[test]
    fn preserves_exact_text_and_fails_closed_on_invalid_inputs() {
        let body = text_request("g", "42", " a\nb ", true).unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&body).unwrap()["params"]["content"][0]["text"],
            " a\nb "
        );
        assert!(text_request("g", "42", " \n", true).is_err());
        assert!(text_request("g", "42", "a\0b", true).is_err());
        assert!(text_request("g", " 42", "hello", true).is_err());
        let mut raw = br#"{"code":0,"data":{"isSendSuccess":1}}"#.to_vec();
        raw.resize(MAX_RESPONSE_BYTES + 1, b' ');
        assert_eq!(
            parse_text_response(200, &raw, "g", "42"),
            Err(Unconfirmed::Invalid)
        );
    }
}
