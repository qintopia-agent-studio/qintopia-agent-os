//! QiWe doApi read operations. The caller owns the endpoint, token, timeouts and
//! response byte ceiling. No network or configuration is accessed in this module.
use std::{collections::HashSet, sync::LazyLock};

use base64ct::{Base64, Base64Unpadded, Encoding};
use regex::Regex;
use serde_json::{json, Value};

use crate::strict_json::{parse_strict_bounded_slice, RAW_EVENT_ENVELOPE_LIMITS};

use super::{Context, Kind, ListedSize, NameEncoding, Summary};

/// POST a JSON request to the single trusted doApi endpoint. Never forward a
/// transport exception, response body or user-provided destination to the model.
pub trait ReadTransport {
    fn post(&mut self, body: &[u8], max_bytes: usize) -> Option<(u16, Vec<u8>)>;
}

pub(super) enum Failure {
    Account,
    Incomplete,
}

#[derive(Clone, Copy)]
pub(super) enum List {
    Created,
    Sessions,
}

pub(super) struct Lead {
    pub id: String,
    pub listed: ListedSize,
}

pub(super) struct Batch {
    pub leads: Vec<Lead>,
    pub next: Option<u64>,
    pub incomplete: bool,
}

#[derive(Clone)]
pub(super) enum Observation {
    Verified(Summary),
    TitleOnly(String),
}

pub(super) struct Reader<'a> {
    pub ctx: &'a Context<'a>,
    pub transport: &'a mut dyn ReadTransport,
}

impl Reader<'_> {
    fn request(&mut self, method: &str, mut params: Value) -> Result<Value, Failure> {
        params["guid"] = json!(self.ctx.guid);
        let body = serde_json::to_vec(&json!({"method": method, "params": params}))
            .map_err(|_| Failure::Incomplete)?;
        let (status, bytes) = self
            .transport
            .post(&body, RAW_EVENT_ENVELOPE_LIMITS.max_bytes)
            .ok_or(Failure::Incomplete)?;
        match status {
            401 | 403 => return Err(Failure::Account),
            200 => (),
            _ => return Err(Failure::Incomplete),
        }
        let mut response = parse_strict_bounded_slice(&bytes, RAW_EVENT_ENVELOPE_LIMITS)
            .map_err(|_| Failure::Incomplete)?;
        // Some gateway responses carry a denial inside an HTTP 200 envelope.
        if matches!(response["code"].as_i64(), Some(401 | 403))
            || matches!(response["data"]["errorCode"].as_i64(), Some(401 | 403))
        {
            return Err(Failure::Account);
        }
        let data = response.get_mut("data").ok_or(Failure::Incomplete)?.take();
        if !matches!(response["code"].as_i64(), Some(0 | 200))
            || !data.is_object()
            || data
                .get("errorCode")
                .is_some_and(|code| code.as_i64() != Some(0))
        {
            return Err(Failure::Incomplete);
        }
        Ok(data)
    }

    pub fn logged_in(&mut self) -> bool {
        self.request("/login/checkLogin", json!({}))
            .is_ok_and(|data| {
                data["userOnlineStatus"].as_i64() == Some(2)
                    && identifier(&data["userId"]).as_deref() == Some(self.ctx.receiver)
            })
    }

    pub fn list(&mut self, list: List, cursor: u64) -> Result<Batch, Failure> {
        let (method, params, rows, count, id, token) = match list {
            List::Created => (
                "/room/getRoomList",
                json!({"limit": 100, "nextStartIndex": cursor}),
                "roomList",
                "roomCount",
                "roomId",
                "nextStartIndex",
            ),
            List::Sessions => (
                "/session/getSessionPage",
                json!({"currentSeq": cursor}),
                "sessionList",
                "sessionCount",
                "sessionId",
                "currentSeq",
            ),
        };
        let data = self.request(method, params)?;
        let page = data[rows].as_array().ok_or(Failure::Incomplete)?;
        let mut incomplete = data[count].as_u64() != Some(page.len() as u64);
        let next = match data["hasMore"].as_i64() {
            Some(0) => None,
            Some(1) if !page.is_empty() && data[token].is_u64() => data[token].as_u64(),
            _ => {
                incomplete = true;
                None
            }
        };
        let mut leads = Vec::new();
        for row in page {
            if matches!(list, List::Sessions) {
                match row["sessionType"].as_u64() {
                    Some(1) => (),
                    Some(_) => continue,
                    None => {
                        incomplete = true;
                        continue;
                    }
                }
            }
            match identifier(&row[id]) {
                Some(id) => leads.push(Lead {
                    id,
                    listed: match row.get("roomMemberCount") {
                        None => ListedSize::Missing,
                        Some(value) => value.as_u64().map_or_else(
                            || {
                                incomplete = true;
                                ListedSize::Unreliable
                            },
                            ListedSize::Reported,
                        ),
                    },
                }),
                None => incomplete = true,
            }
        }
        Ok(Batch {
            leads,
            next,
            incomplete,
        })
    }

    pub fn details(&mut self, requested: &[String]) -> Result<Vec<Option<Summary>>, Failure> {
        self.rooms(requested, |room, ctx, id| summary(room, ctx, ctx.bound(id)))
    }

    pub fn observations(
        &mut self,
        requested: &[String],
    ) -> Result<Vec<Option<Observation>>, Failure> {
        self.rooms(requested, |room, ctx, id| {
            if let Some(group) = summary(room, ctx, ctx.bound(id)) {
                return Some(Observation::Verified(group));
            }
            let title = display_name(&room["roomName"], ctx.name_encoding)?;
            let key = super::query::name_key(&title);
            (!key.is_empty()).then_some(Observation::TitleOnly(key))
        })
    }

    /// Only compare titles for other groups, including unverified leads. No member
    /// fields are projected into the verification state.
    pub fn names(&mut self, requested: &[String]) -> Result<Vec<Option<String>>, Failure> {
        self.rooms(requested, |room, ctx, _| {
            display_name(&room["roomName"], ctx.name_encoding)
                .map(|name| super::query::name_key(&name))
        })
    }

    fn rooms<T: Clone>(
        &mut self,
        requested: &[String],
        project: impl Fn(&Value, &Context<'_>, &str) -> Option<T>,
    ) -> Result<Vec<Option<T>>, Failure> {
        let data = self.request("/room/batchGetRoomDetail", json!({"roomIdList": requested}))?;
        let rows = data["roomList"].as_array().ok_or(Failure::Incomplete)?;
        // Never associate by position, name, aliases or the first row.
        let mut found = vec![None; requested.len()];
        let mut seen = HashSet::new();
        for room in rows {
            let id = identifier(&room["roomId"]).ok_or(Failure::Incomplete)?;
            let i = requested
                .iter()
                .position(|r| r == &id)
                .ok_or(Failure::Incomplete)?;
            if !seen.insert(i) {
                return Err(Failure::Incomplete);
            }
            found[i] = project(room, self.ctx, &id);
        }
        Ok(found)
    }
}

pub(super) fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id != "0"
        && id.len() <= 128
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b'@' | b'.'))
}

fn identifier(value: &Value) -> Option<String> {
    match value {
        Value::String(s) if valid_id(s) => Some(s.clone()),
        Value::Number(n) => n.as_u64().filter(|v| *v > 0).map(|v| v.to_string()),
        _ => None,
    }
}

fn display_name(value: &Value, encoding: NameEncoding) -> Option<String> {
    let raw = value.as_str()?;
    if raw.len() > 1024 {
        return None;
    }
    let decoded;
    let name = match encoding {
        NameEncoding::Plain => raw,
        NameEncoding::Base64Utf8 => {
            decoded = Base64::decode_vec(raw)
                .or_else(|_| Base64Unpadded::decode_vec(raw))
                .ok()?;
            std::str::from_utf8(&decoded).ok()?
        }
    };
    static UNSAFE: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"[\p{Cc}\p{Bidi_Control}\u{2028}\u{2029}]").unwrap());
    // Preserve joiners, selectors and emoji tag sequences in the visible
    // label. These still do not count as differences for identification.
    static HIDDEN: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"[\p{Default_Ignorable_Code_Point}--[\p{Join_Control}\p{Variation_Selector}\u{E0020}-\u{E007F}]]").unwrap()
    });
    if name.chars().count() > 128 || UNSAFE.is_match(name) {
        return None;
    }
    Some(HIDDEN.replace_all(name, "").trim().to_owned())
}

fn summary(room: &Value, ctx: &Context<'_>, bound: Option<bool>) -> Option<Summary> {
    let receiver = ctx.receiver;
    let members = room["memberList"].as_array()?;
    let mut identities = HashSet::new();
    let mut counted = true;
    for member in members {
        let Some(id) = identifier(&member["userId"]) else {
            counted = false;
            continue;
        };
        let active = member
            .get("memberFlag")
            .is_none_or(|flag| flag.as_i64() == Some(0));
        if !identities.insert(id.clone()) || !active {
            if id == receiver {
                return None;
            }
            counted = false;
        }
    }
    if !identities.contains(receiver) {
        return None;
    }
    let count = identities.len() as u64;
    counted &= room
        .get("roomMemberCount")
        .is_none_or(|v| v.as_u64() == Some(count));
    let created = &room["roomCreateTime"];
    let created_at = created
        .as_i64()
        .or_else(|| created.as_str()?.parse().ok())
        .filter(|&t| t > 0 && chrono::DateTime::from_timestamp(t, 0).is_some());
    let name = display_name(&room["roomName"], ctx.name_encoding)?;
    let name_key = super::query::name_key(&name);
    if name_key.is_empty() {
        return None;
    }
    Some(Summary {
        name,
        name_key,
        kind: match room["roomExtType"].as_i64() {
            Some(0) => Some(Kind::Internal),
            Some(2) => Some(Kind::External),
            _ => None,
        },
        created_at,
        members: counted.then_some(count as u32),
        bound,
    })
}
