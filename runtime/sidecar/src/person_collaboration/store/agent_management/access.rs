use super::*;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Query {
    view: String,
    group: Option<String>,
    receipt: Option<Uuid>,
}

pub(super) struct Member {
    pub id: Uuid,
    pub person: Uuid,
    pub name: String,
    pub owner_scope: Option<Uuid>,
}

#[derive(Serialize)]
pub(super) struct Grant {
    pub id: Uuid,
    pub recipient: Uuid,
    pub capability: String,
    pub permissions: Vec<String>,
    pub expires: Option<DateTime<Utc>>,
}

pub(super) struct Group {
    pub binding: Uuid,
    pub space: Uuid,
    pub version: i64,
    pub name: String,
    pub scope: String,
    pub choice: String,
    pub grants: Vec<Grant>,
}

struct Registration<'a> {
    tenant: &'a str,
    identity_namespace: &'a str,
    gateway: &'a Gateway,
    now: DateTime<Utc>,
    actor_hash: Option<&'a str>,
}

#[derive(Default)]
pub(super) struct Access {
    pub actor: Option<Actor>,
    pub member: Option<Uuid>,
    pub member_person: Option<Uuid>,
    pub issuer: Option<Uuid>,
    pub owner: bool,
    pub applications: Vec<Member>,
    pub groups: Vec<Group>,
    pub simulated: bool,
    pub pending: Option<Uuid>,
    pub link: Option<(Uuid, i64)>,
}

impl Access {
    pub async fn load(store: &Store, tx: &mut Tx<'_>, turn: &Turn) -> Result<Self> {
        let g = &turn.gateway;
        let link = sqlx::query(
            "SELECT l.id,l.version,l.person_id,l.status,l.confirmed_by,r.id AS application,r.verified_by
             FROM qintopia_identity.source_identity_links l
             LEFT JOIN qintopia_agent_os.agent_management_requests r ON r.link_id=l.id
              AND r.tenant_key=$1 AND r.gateway_key=$2 AND r.gateway_version=$3 AND r.source_hash=$4
              AND r.revoked_at IS NULL AND r.link_version=l.version
              AND (r.person_id IS NOT NULL OR r.created_at>clock_timestamp()-interval '1 day')
             WHERE l.namespace=$5 AND l.subject_type='qiwe_sender' AND l.source_ref=$6 FOR SHARE OF l")
            .bind(&store.tenant).bind(&g.key).bind(g.version).bind(&g.source)
            .bind(&g.namespace).bind(&turn.sender).fetch_optional(&mut **tx).await?;
        let mut access = Self {
            simulated: !store.is_live(),
            ..Self::default()
        };
        let Some(link) = link else { return Ok(access) };
        access.link = Some((link.get("id"), link.get("version")));
        let application = link.get::<Option<Uuid>, _>("application");
        if link.get::<Option<Uuid>, _>("verified_by").is_none() {
            access.pending = application;
        }
        let status: String = link.get("status");
        if status != "confirmed" {
            ensure!(status == "pending", "identity_changed_or_revoked");
            return Ok(access);
        }
        ensure!(
            link.get::<Option<Uuid>, _>("confirmed_by").is_some(),
            "verified_identity_required"
        );
        let actor = Actor {
            link: link.get("id"),
            person: link.get("person_id"),
            identity_version: link.get("version"),
            identity_namespace: g.namespace.clone(),
            gateway: Some((g.key.clone(), g.version, g.scope)),
            session_hash: None,
            work_account: None,
            tenant: store.tenant.clone(),
            foundation_turn_scope: None,
        };
        store.verify(tx, &actor).await?;
        access.actor = Some(actor);
        let Some(application) = application else {
            return Ok(access);
        };
        access
            .registered(
                tx,
                application,
                Registration {
                    tenant: &store.tenant,
                    identity_namespace: &store.identity_namespace,
                    gateway: g,
                    now: turn.now,
                    actor_hash: Some(&turn.actor_hash),
                },
            )
            .await
    }

    // Reuse live identity, appointment and scope checks without constructing a
    // private session or requiring a management tool on the scheduled worker.
    #[cfg(any(
        feature = "qiwe-staging-adapter",
        feature = "qiwe-production-adapter",
        all(test, feature = "postgres-integration-tests")
    ))]
    pub(super) async fn for_news_execution(
        tx: &mut Tx<'_>,
        tenant: &str,
        application: Uuid,
    ) -> Result<Self> {
        let row = sqlx::query(
            "SELECT t.identity_namespace,t.mode,r.gateway_key,r.source_hash,clock_timestamp() AS at_time
             FROM qintopia_agent_os.collaboration_tenants t
             JOIN qintopia_agent_os.agent_management_requests r ON r.tenant_key=t.tenant_key
             WHERE t.tenant_key=$1 AND t.initialized AND r.id=$2 AND r.revoked_at IS NULL
               AND r.verified_by IS NOT NULL FOR SHARE OF t,r")
            .bind(tenant).bind(application).fetch_optional(&mut **tx).await?
            .context("management_scope_denied")?;
        let simulated = crate::daily_news::simulated();
        ensure!(
            row.get::<String, _>("mode") == if simulated { "synthetic" } else { "live" },
            "management_scope_denied"
        );
        let gateway =
            Gateway::load(tx, tenant, row.get("gateway_key"), row.get("source_hash")).await?;
        ensure!(gateway.agent_active, "management_scope_denied");
        Self {
            simulated,
            ..Self::default()
        }
        .registered(
            tx,
            application,
            Registration {
                tenant,
                identity_namespace: row.get("identity_namespace"),
                gateway: &gateway,
                now: row.get("at_time"),
                actor_hash: None,
            },
        )
        .await
    }

    async fn registered(
        mut self,
        tx: &mut Tx<'_>,
        application: Uuid,
        source: Registration<'_>,
    ) -> Result<Self> {
        let Registration {
            tenant,
            identity_namespace,
            gateway: g,
            now,
            actor_hash,
        } = source;
        let policy =
            super::super::foundation::load_policy(tx, tenant, identity_namespace, now).await?;
        let members = sqlx::query(
            "SELECT r.id,r.person_id,coalesce(nullif(p.preferred_name,''),p.display_name) AS label,
                    a.scope_id AS owner_scope
             FROM qintopia_agent_os.agent_management_requests r
             JOIN qintopia_identity.source_identity_links l ON l.id=r.link_id AND l.version=r.link_version
               AND l.status='confirmed' AND l.person_id=r.person_id AND l.namespace=$5 AND l.subject_type='qiwe_sender'
               AND l.evidence_ref IS NOT NULL AND l.confirmed_by IS NOT NULL
             JOIN qintopia_identity.persons p ON p.id=r.person_id AND p.status='active'
             LEFT JOIN qintopia_agent_os.collaboration_appointments a ON a.tenant_key=r.tenant_key
               AND a.id=r.owner_appointment AND a.person_id=r.person_id AND a.status='active'
               AND a.valid_from<=$6 AND (a.valid_until IS NULL OR a.valid_until>$6)
             LEFT JOIN qintopia_agent_os.collaboration_roles role ON role.tenant_key=r.tenant_key
               AND role.id=a.role_id AND role.status='active'
             WHERE r.tenant_key=$1 AND r.gateway_key=$2 AND r.gateway_version=$3 AND r.source_hash=$4
               AND r.revoked_at IS NULL AND (NOT r.requested_owner OR role.id IS NOT NULL)
               AND EXISTS (SELECT 1 FROM qintopia_identity.source_identity_links origin
                    WHERE origin.person_id=r.person_id AND origin.namespace=$7 AND origin.status='confirmed'
                      AND origin.confirmed_by IS NOT NULL AND origin.evidence_ref IS NOT NULL)
               AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_positions pos
                    WHERE pos.tenant_key=r.tenant_key AND pos.role_id=a.role_id
                      AND pos.scope_id=a.scope_id AND pos.status<>'active')
               AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_ledger e
                    WHERE e.tenant_key=$1 AND e.kind='person' AND e.object_ref=r.person_id::text AND e.status<>'active')
             ORDER BY r.id FOR SHARE OF r,l,p")
            .bind(tenant).bind(&g.key).bind(g.version).bind(&g.source).bind(&g.namespace)
            .bind(now).bind(identity_namespace).fetch_all(&mut **tx).await?
            .iter().map(|r| Member {id:r.get("id"),person:r.get("person_id"),name:r.get("label"),owner_scope:r.get("owner_scope")})
            .collect::<Vec<_>>();
        let Some(current) = members.iter().find(|m| m.id == application) else {
            return Ok(self);
        };
        self.member = Some(current.id);
        self.member_person = Some(current.person);
        self.pending = None;
        let Some(owner) = members.iter().find(|m| m.owner_scope.is_some()) else {
            return Ok(self);
        };
        let owner_scope = owner.owner_scope.context("management_denied")?;
        if !policy.in_scope(g.scope, owner_scope, true) {
            return Ok(self);
        }
        self.owner = current.id == owner.id;
        self.issuer = Some(owner.id);

        // A scope can contain several rooms. Always intersect with an exact,
        // unambiguous active binding and the original issuer's current authority.
        let rows = sqlx::query(
            "SELECT b.id,b.conversation_id,b.scope_id,b.version,c.display_name,s.label AS scope_label,d.id AS grant_id,d.recipient,
                    d.capability,d.actions,d.expires_at
             FROM qintopia_agent_os.collaboration_scope_bindings b
             JOIN qintopia_agent_os.collaboration_scopes s ON s.id=b.scope_id AND s.tenant_key=b.tenant_key
               AND s.status='active'
             JOIN qintopia_messages.conversations c ON c.id=b.conversation_id AND c.tenant_id=b.tenant_key
               AND c.platform='qiwe' AND c.chat_type='group' AND c.status='active' AND trim(c.display_name)<>''
             LEFT JOIN qintopia_agent_os.agent_management_grants d ON d.tenant_key=b.tenant_key
               AND d.binding_id=b.id AND d.binding_version=b.version AND d.revoked_at IS NULL
               AND d.issuer=$2 AND (d.expires_at IS NULL OR d.expires_at>$3)
               AND ($4 OR d.recipient=$5) AND (d.capability='group_operations' OR ($6 AND d.capability='broadcast_plan') OR ($7 AND d.capability='daily_news'))
             WHERE b.tenant_key=$1 AND b.revoked_at IS NULL
               AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_ledger ledger
                 WHERE ledger.tenant_key=b.tenant_key AND ledger.kind='group'
                   AND ledger.object_ref=c.id::text AND ledger.status<>'active')
               AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_scope_bindings x
                 WHERE x.tenant_key=$1 AND x.conversation_id=b.conversation_id AND x.id<>b.id AND x.revoked_at IS NULL)
             ORDER BY c.display_name,b.id,d.id FOR SHARE OF b,c,s")
            .bind(tenant).bind(owner.id).bind(now).bind(self.owner).bind(current.id)
            .bind(self.simulated).bind(actor_hash.is_none() || crate::daily_news::management_enabled()).fetch_all(&mut **tx).await?;
        for row in rows {
            let binding: Uuid = row.get("id");
            if !policy.in_scope(row.get("scope_id"), g.scope, true) {
                continue;
            }
            let version = row.get("version");
            if self
                .groups
                .last()
                .is_none_or(|group| group.binding != binding)
            {
                self.groups.push(Group {
                    binding,
                    space: row.get("conversation_id"),
                    version,
                    name: row.get("display_name"),
                    scope: row.get("scope_label"),
                    choice: actor_hash
                        .map(|hash| {
                            format!(
                                "group-{}",
                                &digest(format!("{hash}:{binding}:{version}").as_bytes())[..16]
                            )
                        })
                        .unwrap_or_default(),
                    grants: vec![],
                });
            }
            if let Some(id) = row.get::<Option<Uuid>, _>("grant_id") {
                let recipient = row.get("recipient");
                if members.iter().any(|m| {
                    m.id == recipient && m.owner_scope.is_none() && m.person != owner.person
                }) {
                    self.groups
                        .last_mut()
                        .context("management_denied")?
                        .grants
                        .push(Grant {
                            id,
                            recipient,
                            capability: row.get("capability"),
                            permissions: row.get("actions"),
                            expires: row.get("expires_at"),
                        });
                }
            }
        }
        if self.owner {
            self.applications = members
                .into_iter()
                .filter(|m| m.owner_scope.is_none())
                .collect();
        } else {
            self.groups.retain(|group| !group.grants.is_empty());
        }
        Ok(self)
    }

    pub fn group(&self, target: &str) -> Result<&Group> {
        let mut choices = self
            .groups
            .iter()
            .filter(|g| g.name == target || g.choice == target);
        let found = choices.next().context("management_scope_denied")?;
        ensure!(choices.next().is_none(), "management_group_ambiguous");
        Ok(found)
    }

    pub fn allowed(&self, group: &Group, capability: &str, action: &str) -> bool {
        self.owner
            || group
                .grants
                .iter()
                .any(|g| g.capability == capability && g.permissions.iter().any(|a| a == action))
    }

    pub fn grant(&self, grant: Uuid) -> Result<(&Group, &Grant)> {
        ensure!(self.owner, "management_denied");
        self.groups
            .iter()
            .find_map(|group| {
                group
                    .grants
                    .iter()
                    .find(|g| g.id == grant)
                    .map(|g| (group, g))
            })
            .context("management_grant_unavailable")
    }

    fn summary(&self, group: &Group) -> Value {
        let rights = if self.owner {
            let mut rights = json!({"group_operations":["view","history"]});
            if crate::daily_news::management_enabled() {
                let mut actions = crate::daily_news::RIGHTS.to_vec();
                actions.extend(crate::daily_news::PUBLICATION_ACTIONS);
                rights["daily_news"] = json!(actions);
            }
            if self.simulated {
                rights["broadcast_plan"] = json!(["view", "change_time", "pause", "resume"]);
            }
            rights
        } else {
            Value::Object(
                group
                    .grants
                    .iter()
                    .map(|g| (g.capability.clone(), json!(g.permissions)))
                    .collect(),
            )
        };
        json!({"name":group.name,"scope":group.scope,"choice":group.choice,"permissions":rights})
    }

    pub async fn query(
        &self,
        store: &Store,
        tx: &mut Tx<'_>,
        turn: &Turn,
        args: Value,
    ) -> Result<Value> {
        let q: Query =
            serde_json::from_value(args).map_err(|_| anyhow::anyhow!("invalid_arguments"))?;
        let view = q.view.as_str();
        ensure!(
            (q.group.is_none() || matches!(view, "plan" | "history"))
                && (q.receipt.is_some() == (view == "receipt")),
            "invalid_arguments"
        );
        if let Some(id) = q.receipt {
            return changes::receipt(store, tx, turn, self, id).await;
        }
        if view == "self" {
            let role = if self.owner {
                "owner"
            } else if self.groups.iter().any(|group| {
                group
                    .grants
                    .iter()
                    .any(|g| g.capability == "group_operations")
            }) {
                "group_admin"
            } else if !self.groups.is_empty() {
                "capability_admin"
            } else {
                "resident"
            };
            return Ok(json!({"role":role,"identity_verified":self.actor.is_some(),
                "application":self.pending.or(self.member),"pending":self.pending.is_some(),
                "can_delegate":self.owner,"simulated":self.simulated}));
        }
        ensure!(self.member.is_some(), "management_verification_required");
        match view {
            "groups" => Ok(
                json!({"groups":self.groups.iter().map(|g|self.summary(g)).collect::<Vec<_>>(),
                                  "simulated":self.simulated}),
            ),
            "applications" => {
                ensure!(self.owner, "management_denied");
                Ok(json!({"applications":self.applications.iter()
                    .map(|m|json!({"application":m.id,"name":m.name})).collect::<Vec<_>>() }))
            }
            "grants" => {
                ensure!(self.owner, "management_denied");
                Ok(
                    json!({"grants":self.groups.iter().flat_map(|g|g.grants.iter()
                    .map(|grant|json!({"group":g.name,"scope":g.scope,"choice":g.choice,"grant":grant}))).collect::<Vec<_>>() }),
                )
            }
            "plan" => {
                ensure!(self.simulated, "management_not_supported");
                let group = self.group(q.group.as_deref().context("management_group_required")?)?;
                ensure!(
                    self.allowed(group, "broadcast_plan", "view"),
                    "management_scope_denied"
                );
                Ok(
                    json!({"simulated":true, "group":group.name, "plan":simulated_plan(tx,&store.tenant,group).await?,
                          "last_execution":"no_execution_evidence"}),
                )
            }
            "history" => {
                // Do not reveal recipient references, chat text or other people's
                // receipts. Only the currently permitted group's outcome is visible.
                let group = self.group(q.group.as_deref().context("management_group_required")?)?;
                ensure!(
                    self.allowed(group, "group_operations", "history"),
                    "management_scope_denied"
                );
                let last: Option<Value> = sqlx::query_scalar(
                    "SELECT jsonb_build_object('action',change->'action','status',result->'status',
                          'confirmed_at',confirmed_at,'simulated',result->'simulated')
                     FROM qintopia_agent_os.agent_management_proposals
                     WHERE tenant_key=$1 AND change->>'binding'=$2 AND change->>'binding_version'=$3
                       AND confirmed_at IS NOT NULL AND change->>'action'<>'news' AND ($4 OR change->>'action'<>'plan')
                     ORDER BY confirmed_at DESC LIMIT 1",
                )
                .bind(&store.tenant)
                .bind(group.binding.to_string())
                .bind(group.version.to_string())
                .bind(self.simulated && self.allowed(group, "broadcast_plan", "view"))
                .fetch_optional(&mut **tx)
                .await?;
                Ok(
                    json!({"group":group.name,"last_management_change":last,"delivery":"not_supported"}),
                )
            }
            _ => bail!("invalid_arguments"),
        }
    }
}

// A disposable test fixture projected from its last receipt. No plan table,
// publisher, worker, or scheduler. Callers must first check the synthetic tenant.
pub(super) async fn simulated_plan(tx: &mut Tx<'_>, tenant: &str, group: &Group) -> Result<Value> {
    let last: Option<Value> = sqlx::query_scalar(
        "SELECT result->'plan' FROM qintopia_agent_os.agent_management_proposals
         WHERE tenant_key=$1 AND change->>'binding'=$2 AND change->>'binding_version'=$3
           AND change->>'action'='plan' AND confirmed_at IS NOT NULL AND result->>'simulated'='true'
         ORDER BY confirmed_at DESC LIMIT 1",
    )
    .bind(tenant)
    .bind(group.binding.to_string())
    .bind(group.version.to_string())
    .fetch_optional(&mut **tx)
    .await?;
    Ok(last.unwrap_or_else(|| json!({"version":1,"time":"08:00","paused":false})))
}
