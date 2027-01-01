//! Group discovery for the trusted private management broker. No live caller
//! or transport is registered. A verified target is only input to a later preview.
mod qiwe;
mod query;

use std::{
    collections::{BTreeMap, HashMap, HashSet, VecDeque},
    time::{Duration, Instant},
};

use crate::person_collaboration::digest;
pub use qiwe::ReadTransport;
use qiwe::{valid_id, Failure, Lead, List, Observation, Reader};
pub use query::{Choice, Coverage, Kind, Page, Search, Selection, Summary};
use uuid::Uuid;

const TTL: Duration = Duration::from_secs(600);
const LOGIN_INTERVAL: Duration = Duration::from_secs(20);
const VERIFICATION_WINDOW: Duration = Duration::from_secs(20);
const MAX_GROUPS: usize = 2_000;
const MAX_PAGES: usize = 32;
const BATCH_SIZE: usize = 10;
const BATCHES_PER_TURN: usize = 4;

/// The trusted channel must declare its wire format. No automatic detection.
#[derive(Clone, Copy, serde::Serialize)]
pub enum NameEncoding {
    Plain,
    Base64Utf8,
}

/// Server-only data, rebuilt from the trusted turn, active access and tool policy
/// on every call. No model-authored role, account, binding or session fields.
pub struct Context<'a> {
    pub tenant: &'a str,
    pub actor_hash: &'a str,
    pub source_hash: &'a str,
    pub owner: bool,
    /// Cover identity, appointment, tool enablement, binding revisions and
    /// observed membership or name changes for this channel.
    pub revision: &'a str,
    pub guid: &'a str,
    pub receiver: &'a str,
    pub name_encoding: NameEncoding,
    pub known: Option<&'a KnownGroups<'a>>,
}

/// Scope-filtered evidence, never a tenant-wide list of conversations.
pub struct KnownGroups<'a> {
    pub tenant: &'a str,
    pub source_hash: &'a str,
    pub observed: &'a [String],
    pub bound: &'a HashSet<String>,
}

impl Context<'_> {
    fn scope(&self) -> Option<String> {
        if !self.owner
            || self.tenant.trim().is_empty()
            || self.revision.trim().is_empty()
            || self.actor_hash.len() != 64
            || !self.actor_hash.bytes().all(|b| b.is_ascii_hexdigit())
            || !valid_id(self.guid)
            || !valid_id(self.receiver)
            || digest(format!("{}\n{}", self.guid, self.receiver).as_bytes()) != self.source_hash
            || self
                .known
                .is_some_and(|k| k.tenant != self.tenant || k.source_hash != self.source_hash)
        {
            return None;
        }
        Some(digest(
            serde_json::json!([
                self.tenant,
                self.actor_hash,
                self.source_hash,
                self.revision,
                self.name_encoding,
                self.known.is_some()
            ])
            .to_string()
            .as_bytes(),
        ))
    }

    fn bound(&self, room: &str) -> Option<bool> {
        self.known.map(|known| known.bound.contains(room))
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Error {
    Denied,
    InvalidQuery,
    AccountUnavailable,
    Stale,
    Indistinguishable,
    BindingUnavailable,
    DiscoveryIncomplete,
    VerificationFailed,
}

/// Internal only. This is neither a grant nor a send target for a business tool.
pub struct VerifiedTarget {
    pub room_id: String,
    pub group: Summary,
}

pub enum Verification {
    /// Re-submit the same read-only selection. No target is available yet.
    MoreNames,
    Ready(VerifiedTarget),
}

struct NameProgress {
    choice: Uuid,
    checked: usize,
    started: Instant,
}

struct Candidate {
    choice: Uuid,
    room_id: String,
    group: Summary,
}

#[derive(Default)]
struct Cursor {
    next: Option<u64>,
    visited: HashSet<u64>,
}

impl Cursor {
    fn start() -> Self {
        Self {
            next: Some(0),
            ..Self::default()
        }
    }

    fn read(
        &mut self,
        reader: &mut Reader<'_>,
        list: List,
        incomplete: &mut bool,
    ) -> Result<Vec<Lead>, Error> {
        let Some(at) = self.next.take() else {
            return Ok(vec![]);
        };
        self.visited.insert(at);
        match reader.list(list, at) {
            Ok(page) => {
                *incomplete |= page.incomplete;
                if let Some(next) = page.next {
                    if self.visited.len() >= MAX_PAGES || self.visited.contains(&next) {
                        *incomplete = true;
                    } else {
                        self.next = Some(next);
                    }
                }
                Ok(page.leads)
            }
            Err(Failure::Account) => Err(Error::AccountUnavailable),
            Err(Failure::Incomplete) => {
                *incomplete = true;
                Ok(vec![])
            }
        }
    }
}

#[derive(Default)]
struct MissingDetail {
    retried: bool,
    // Only exact detail rows can supply this hint. Never present it as membership.
    title_digest: Option<String>,
}

struct Snapshot {
    id: Uuid,
    scope: String,
    started: Instant,
    created: Cursor,
    sessions: Cursor,
    seen: HashMap<String, ListedSize>,
    missing: BTreeMap<String, MissingDetail>,
    pending: VecDeque<String>,
    verified: Vec<Candidate>,
    presented: HashSet<Uuid>,
    progress: Option<NameProgress>,
    coverage: Coverage,
}

impl Snapshot {
    fn new(scope: String) -> Self {
        Self {
            id: Uuid::new_v4(),
            scope,
            started: Instant::now(),
            created: Cursor::start(),
            sessions: Cursor::start(),
            seen: HashMap::new(),
            missing: BTreeMap::new(),
            pending: VecDeque::new(),
            verified: Vec::new(),
            presented: HashSet::new(),
            progress: None,
            coverage: Coverage::default(),
        }
    }

    fn retire_choices(&mut self, name_key: &str) {
        if self.presented.is_empty() {
            return;
        }
        for room in &mut self.verified {
            if room.group.name_key == name_key && self.presented.remove(&room.choice) {
                room.choice = Uuid::new_v4();
            }
        }
    }

    fn enqueue(&mut self, leads: impl IntoIterator<Item = Lead>) {
        for Lead { id, listed } in leads {
            if !valid_id(&id) {
                self.coverage.unverified += 1;
            } else if let Some(size) = self.seen.get_mut(&id) {
                // Only a later page can supply a new lead after a missing detail.
                // Claim the extra read before processing any further duplicate rows.
                if let Some(state) = self.missing.get_mut(&id).filter(|m| !m.retried) {
                    state.retried = true;
                    self.pending.push_back(id.clone());
                }
                if size.record(listed) {
                    // A later page can contradict a group already shown to the owner.
                    if let Some(room) = self.verified.iter_mut().find(|r| r.room_id == id) {
                        if size.reconcile(&mut room.group) {
                            let key = room.group.name_key.clone();
                            self.retire_choices(&key);
                        }
                    }
                }
            } else {
                if self.seen.len() == MAX_GROUPS {
                    self.coverage.limit_reached = true;
                    self.created.next = None;
                    self.sessions.next = None;
                    // Reconcile later rows already received for existing choices.
                    continue;
                }
                self.seen.insert(id.clone(), listed);
                self.pending.push_back(id);
            }
        }
    }

    fn has_more(&self) -> bool {
        !self.pending.is_empty() || self.created.next.is_some() || self.sessions.next.is_some()
    }

    fn advance(&mut self, reader: &mut Reader<'_>) -> Result<(), Error> {
        if self.pending.is_empty() {
            let initial = self.created.visited.is_empty();
            let created =
                self.created
                    .read(reader, List::Created, &mut self.coverage.created_incomplete)?;
            let sessions = self.sessions.read(
                reader,
                List::Sessions,
                &mut self.coverage.sessions_incomplete,
            )?;
            self.enqueue(created);
            self.enqueue(sessions);
            if initial {
                self.coverage.bindings_unknown = reader.ctx.known.is_none();
                if let Some(known) = reader.ctx.known {
                    self.enqueue(
                        known
                            .observed
                            .iter()
                            .chain(known.bound.iter())
                            .map(|id| Lead {
                                id: id.clone(),
                                listed: ListedSize::Missing,
                            }),
                    );
                }
            }
        }
        for _ in 0..BATCHES_PER_TURN {
            if self.pending.is_empty() {
                break;
            }
            let ids: Vec<_> = self
                .pending
                .drain(..BATCH_SIZE.min(self.pending.len()))
                .collect();
            let rooms = match reader.observations(&ids) {
                Ok(rooms) => rooms,
                Err(Failure::Account) => return Err(Error::AccountUnavailable),
                Err(Failure::Incomplete) => vec![None; ids.len()],
            };
            for (room_id, group) in ids.into_iter().zip(rooms) {
                if let Some(Observation::Verified(mut group)) = group {
                    self.missing.remove(&room_id);
                    self.seen[&room_id].reconcile(&mut group);
                    // A new namesake changes what the user needs to know, even
                    // when that group falls outside the current filters.
                    self.retire_choices(&group.name_key);
                    self.verified.push(Candidate {
                        choice: Uuid::new_v4(),
                        room_id,
                        group,
                    });
                } else if let Some(Observation::TitleOnly(key)) = group {
                    self.retire_choices(&key);
                    self.missing.entry(room_id).or_default().title_digest =
                        Some(digest(key.as_bytes()));
                } else {
                    // An empty retry cannot disprove a previously seen name.
                    self.missing.entry(room_id).or_default();
                }
            }
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Eq, PartialEq)]
enum ListedSize {
    Missing,
    Reported(u64),
    Unreliable,
}

impl ListedSize {
    fn record(&mut self, new: Self) -> bool {
        if new == Self::Missing || *self == new || *self == Self::Unreliable {
            return false;
        }
        *self = if *self == Self::Missing {
            new
        } else {
            Self::Unreliable
        };
        true
    }

    fn reconcile(self, group: &mut Summary) -> bool {
        let Some(n) = group.members else { return false };
        if matches!(self, Self::Missing) || matches!(self, Self::Reported(r) if r == u64::from(n)) {
            return false;
        }
        group.members = None;
        true
    }
}

struct Login {
    source: String,
    checked: Instant,
    online: bool,
}

/// One in-memory slot per trusted account. Discard on unload, revocation,
/// account change or membership invalidation. No background refresh.
#[derive(Default)]
pub struct Directory {
    active: Option<Snapshot>,
    logins: HashMap<String, Login>,
}

impl Directory {
    pub fn invalidate(&mut self) {
        self.active = None;
        for login in self.logins.values_mut() {
            login.online = false;
        }
    }

    fn authorize(&mut self, ctx: &Context<'_>) -> Result<String, Error> {
        let Some(scope) = ctx.scope() else {
            self.invalidate();
            return Err(Error::Denied);
        };
        // Source changes matter even on stale selections and invalid searches.
        for login in self.logins.values_mut() {
            if login.source != ctx.source_hash {
                login.online = false;
            }
        }
        if self
            .active
            .as_ref()
            .is_some_and(|s| s.scope != scope || s.started.elapsed() >= TTL)
        {
            self.active = None;
        }
        Ok(scope)
    }

    fn check_account(&mut self, reader: &mut Reader<'_>) -> Result<(), Error> {
        // The cooldown belongs to a device. An online result only belongs to
        // the exact source and must not survive switching away and back.
        let key = digest(reader.ctx.guid.as_bytes());
        self.logins
            .retain(|_, login| login.checked.elapsed() < LOGIN_INTERVAL);
        let login = self.logins.entry(key).or_insert_with(|| Login {
            source: reader.ctx.source_hash.to_owned(),
            checked: Instant::now(),
            online: reader.logged_in(),
        });
        if login.source == reader.ctx.source_hash && login.online {
            Ok(())
        } else {
            self.invalidate();
            Err(Error::AccountUnavailable)
        }
    }

    pub fn search(
        &mut self,
        ctx: &Context<'_>,
        query: Search,
        transport: &mut dyn ReadTransport,
    ) -> Result<Page, Error> {
        let scope = self.authorize(ctx)?;
        let names = query.validate()?;
        let mut scan = match query.snapshot {
            None => {
                self.active = None;
                Snapshot::new(scope)
            }
            Some(id) => {
                if self.active.as_ref().is_none_or(|s| s.id != id) {
                    return Err(Error::Stale);
                }
                self.active.take().ok_or(Error::Stale)?
            }
        };
        let mut reader = Reader { ctx, transport };
        self.check_account(&mut reader)?;
        if (query.snapshot.is_none() || query.advance) && scan.has_more() {
            if let Err(e) = scan.advance(&mut reader) {
                self.invalidate();
                return Err(e);
            }
            // A slow batch may outlive the cached account check.
            self.check_account(&mut reader)?;
        }
        if scan.started.elapsed() >= TTL {
            return Err(Error::Stale);
        }
        scan.progress = None;
        let page = scan.page(query, &names);
        self.active = Some(scan);
        Ok(page)
    }

    fn accept_batch(
        &mut self,
        reader: &mut Reader<'_>,
        unchanged: Result<bool, Failure>,
        started: Instant,
    ) -> Result<(), Error> {
        if matches!(unchanged, Err(Failure::Account)) {
            self.invalidate();
            return Err(Error::AccountUnavailable);
        }
        self.check_account(reader)?;
        if !matches!(unchanged, Ok(true))
            || started.elapsed() >= VERIFICATION_WINDOW
            || self
                .active
                .as_ref()
                .is_none_or(|s| s.started.elapsed() >= TTL)
        {
            self.active = None;
            return Err(Error::VerificationFailed);
        }
        Ok(())
    }

    pub fn verify(
        &mut self,
        ctx: &Context<'_>,
        selection: Selection,
        transport: &mut dyn ReadTransport,
    ) -> Result<Verification, Error> {
        self.authorize(ctx)?;
        let (checked, started) = self
            .active
            .as_mut()
            .and_then(|s| s.progress.take())
            .filter(|p| p.choice == selection.choice && p.started.elapsed() < VERIFICATION_WINDOW)
            .map_or_else(|| (0, Instant::now()), |p| (p.checked, p.started));
        let scan = self
            .active
            .as_ref()
            .filter(|s| s.id == selection.snapshot && s.presented.contains(&selection.choice))
            .ok_or(Error::Stale)?;
        let selected = scan
            .verified
            .iter()
            .find(|r| r.choice == selection.choice)
            .ok_or(Error::Stale)?;
        if selected.group.bound.is_none() {
            return Err(Error::BindingUnavailable);
        }
        // Pending rows can be drained via search(advance). Dropped rows
        // cannot be checked for collisions, so capped results stay read-only.
        if scan.coverage.limit_reached || !scan.pending.is_empty() {
            return Err(Error::DiscoveryIncomplete);
        }
        let title = digest(selected.group.name_key.as_bytes());
        if scan
            .missing
            .values()
            .any(|m| m.title_digest.as_ref() == Some(&title))
        {
            return Err(Error::VerificationFailed);
        }
        // A namesake hidden by the current filter can change just as the target can.
        // Compare every known namesake against the same evidence the person saw.
        let mut checks = Vec::new();
        for room in &scan.verified {
            if !room.group.same_name(&selected.group) {
                continue;
            }
            if checks.len() == BATCH_SIZE * BATCHES_PER_TURN
                || (room.choice != selected.choice
                    && !room.group.has_distinct_detail(&selected.group))
            {
                return Err(Error::Indistinguishable);
            }
            checks.push((
                room.room_id.clone(),
                room.group.clone(),
                scan.seen[&room.room_id],
            ));
        }
        let target = VerifiedTarget {
            room_id: selected.room_id.clone(),
            group: selected.group.clone(),
        };
        // Check for new collisions without copying the whole directory. A
        // new search or a different choice discards the server-only offset.
        let other_count = scan.verified.len() - checks.len() + scan.missing.len();
        let names: Vec<_> = scan
            .verified
            .iter()
            .filter(|r| !r.group.same_name(&selected.group))
            .map(|r| (&r.room_id, Some(&r.group.name_key)))
            // Even when membership was unknown, the title may have changed.
            // A fresh nonmatching name excludes a collision, never proves access.
            .chain(scan.missing.keys().map(|id| (id, None)))
            .skip(checked)
            .take(BATCH_SIZE * BATCHES_PER_TURN)
            .map(|(id, key)| (id.clone(), key.cloned()))
            .collect();
        let mut reader = Reader { ctx, transport };
        self.check_account(&mut reader)?;
        for batch in names.chunks(BATCH_SIZE) {
            let ids: Vec<_> = batch.iter().map(|(id, _)| id.clone()).collect();
            let unchanged = reader.names(&ids).map(|current| {
                current.iter().zip(batch).all(|(name, (_, key))| {
                    name.as_ref().is_some_and(|value| {
                        !value.is_empty()
                            && value != &target.group.name_key
                            && key.as_ref().is_none_or(|before| before == value)
                    })
                })
            });
            self.accept_batch(&mut reader, unchanged, started)?;
        }
        if checked + names.len() < other_count
            || names.len().div_ceil(BATCH_SIZE) + checks.len().div_ceil(BATCH_SIZE)
                > BATCHES_PER_TURN
        {
            self.active.as_mut().ok_or(Error::Stale)?.progress = Some(NameProgress {
                choice: selection.choice,
                checked: checked + names.len(),
                started,
            });
            return Ok(Verification::MoreNames);
        }
        for batch in checks.chunks(BATCH_SIZE) {
            let ids: Vec<_> = batch.iter().map(|(id, ..)| id.clone()).collect();
            let unchanged = reader.details(&ids).map(|rooms| {
                rooms
                    .into_iter()
                    .zip(batch)
                    .all(|(fresh, (_, old, listed))| {
                        fresh.is_some_and(|mut current| {
                            listed.reconcile(&mut current);
                            current == *old
                        })
                    })
            });
            self.accept_batch(&mut reader, unchanged, started)?;
        }
        Ok(Verification::Ready(target))
    }
}

#[cfg(test)]
mod tests;
