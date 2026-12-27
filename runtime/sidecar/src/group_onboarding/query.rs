use std::sync::LazyLock;

use regex::{Regex, RegexBuilder};
use serde::{Deserialize, Serialize};
use unicode_normalization::UnicodeNormalization;
use uuid::Uuid;

use super::{Error, Snapshot};

#[derive(Clone, Copy, Deserialize, Serialize, Eq, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    Internal,
    External,
}

/// Only these fields can be supplied by the model. Times are UTC Unix seconds.
/// Omitted snapshot starts a fresh search. A continuation preserves prior ordering.
#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Search {
    pub snapshot: Option<Uuid>,
    pub advance: bool,
    pub offset: usize,
    pub name_contains: Option<String>,
    pub name_excludes: Option<String>,
    pub kind: Option<Kind>,
    pub min_members: Option<u32>,
    pub max_members: Option<u32>,
    pub created_from: Option<i64>,
    pub created_before: Option<i64>,
    pub bound: Option<bool>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Selection {
    pub snapshot: Uuid,
    pub choice: Uuid,
}

#[derive(Clone, Eq, PartialEq, Serialize)]
pub struct Summary {
    pub name: String,
    #[serde(skip)]
    pub(super) name_key: String,
    pub kind: Option<Kind>,
    pub members: Option<u32>,
    pub created_at: Option<i64>,
    pub bound: Option<bool>,
}

// Formatting and emoji variation alone cannot identify a group. Keep this
// comparison separate from the label shown to the person.
pub(super) fn name_key(value: &str) -> String {
    static IGNORABLE: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\p{Default_Ignorable_Code_Point}").unwrap());
    IGNORABLE.replace_all(value, "").trim().nfc().collect()
}

impl Summary {
    pub(super) fn same_name(&self, other: &Self) -> bool {
        self.name_key == other.name_key
    }

    pub(super) fn has_distinct_detail(&self, other: &Self) -> bool {
        fn differs<T: PartialEq>(a: Option<T>, b: Option<T>) -> bool {
            a.zip(b).is_some_and(|(x, y)| x != y)
        }

        differs(self.kind, other.kind)
            || differs(self.members, other.members)
            || differs(self.created_at, other.created_at)
            || differs(self.bound, other.bound)
    }
}

#[derive(Serialize)]
pub struct Choice {
    pub choice: Uuid,
    pub group: Summary,
    pub same_name: bool,
}

#[derive(Serialize)]
#[serde(tag = "scope", rename = "verified_candidates_only")]
pub struct Page {
    pub snapshot: Uuid,
    pub groups: Vec<Choice>,
    pub next_offset: Option<usize>,
    pub can_advance: bool,
    pub coverage: Coverage,
    pub filter_unknown: usize,
}

/// Exhaustion of both cursors still cannot establish that every joined group was listed.
#[derive(Clone, Default, Serialize)]
pub struct Coverage {
    pub created_incomplete: bool,
    pub sessions_incomplete: bool,
    pub limit_reached: bool,
    pub unverified: usize,
    pub bindings_unknown: bool,
}

pub(super) struct NameFilter {
    include: Option<Regex>,
    exclude: Option<Regex>,
}

fn literal(term: &str) -> Result<Regex, Error> {
    if term.chars().count() > 128 || term.chars().any(char::is_control) {
        return Err(Error::InvalidQuery);
    }
    let key = name_key(term);
    if key.is_empty() {
        return Err(Error::InvalidQuery);
    }
    // Compile once per query. Only Unicode simple case folding is requested,
    // never regular expression syntax supplied by a caller.
    RegexBuilder::new(&regex::escape(&key))
        .case_insensitive(true)
        .build()
        .map_err(|_| Error::InvalidQuery)
}

impl Search {
    pub(super) fn validate(&self) -> Result<NameFilter, Error> {
        if self.snapshot.is_none() && (self.offset != 0 || self.advance)
            || self.offset > super::MAX_GROUPS
            || matches!((self.min_members, self.max_members), (Some(a),Some(b)) if a > b)
            || matches!((self.created_from,self.created_before), (Some(a),Some(b)) if a >= b)
            || [self.created_from, self.created_before]
                .into_iter()
                .flatten()
                .any(|t| t < 0 || chrono::DateTime::from_timestamp(t, 0).is_none())
        {
            return Err(Error::InvalidQuery);
        }
        Ok(NameFilter {
            include: self.name_contains.as_deref().map(literal).transpose()?,
            exclude: self.name_excludes.as_deref().map(literal).transpose()?,
        })
    }

    // A definite mismatch takes precedence over a missing field on another axis.
    fn matches(&self, group: &Summary, names: &NameFilter) -> Option<bool> {
        if names
            .include
            .as_ref()
            .is_some_and(|s| !s.is_match(&group.name_key))
            || names
                .exclude
                .as_ref()
                .is_some_and(|s| s.is_match(&group.name_key))
        {
            return Some(false);
        }
        let mut result = Some(true);
        for checked in [
            self.kind.map(|v| group.kind.map(|k| k == v)),
            self.bound.map(|v| group.bound.map(|b| b == v)),
            self.min_members.map(|v| group.members.map(|n| n >= v)),
            self.max_members.map(|v| group.members.map(|n| n <= v)),
            self.created_from.map(|v| group.created_at.map(|t| t >= v)),
            self.created_before.map(|v| group.created_at.map(|t| t < v)),
        ]
        .into_iter()
        .flatten()
        {
            match checked {
                Some(false) => return Some(false),
                None => result = None,
                Some(true) => (),
            }
        }
        result
    }
}

impl Snapshot {
    pub(super) fn page(&mut self, query: Search, names: &NameFilter) -> Page {
        const PAGE_SIZE: usize = 10;
        let mut groups = Vec::new();
        let mut filter_unknown = 0;
        let mut next_offset = None;
        // Positions in this vector never move. Matches can fall out of the
        // filter on a later channel page, so counting matches would skip rows.
        for (position, room) in self.verified.iter().enumerate() {
            match query.matches(&room.group, names) {
                Some(true) if position >= query.offset => {
                    if groups.len() < PAGE_SIZE {
                        self.presented.insert(room.choice);
                        groups.push(Choice {
                            choice: room.choice,
                            group: room.group.clone(),
                            same_name: self.verified.iter().any(|other| {
                                other.choice != room.choice && other.group.same_name(&room.group)
                            }),
                        });
                    } else {
                        next_offset.get_or_insert(position);
                    }
                }
                None => filter_unknown += 1,
                Some(_) => (),
            }
        }
        Page {
            snapshot: self.id,
            groups,
            next_offset,
            can_advance: self.has_more(),
            coverage: Coverage {
                unverified: self.coverage.unverified + self.missing.len(),
                ..self.coverage.clone()
            },
            filter_unknown,
        }
    }
}
