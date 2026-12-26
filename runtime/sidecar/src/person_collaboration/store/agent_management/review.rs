//! Operator-only independent verification. Never exposed through the tool broker.
use super::*;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Review {
    pub operation_id: Uuid,
    pub expected_version: i64,
    pub request: Uuid,
    pub verification_ref: Uuid,
    pub person: Option<Uuid>,
    pub appointment: Option<Uuid>,
    pub revoke: bool,
}

impl Store {
    pub(crate) async fn review_management_request(
        &self,
        actor: &Actor,
        review: &Review,
        apply: bool,
    ) -> Result<Value> {
        ensure!(review.revoke || mounted(REQUEST), "agent_tool_denied");
        ensure!(
            env::var("QINTOPIA_ERHUA_MANAGEMENT_PAUSED").as_deref() != Ok("1") || review.revoke,
            "management_paused"
        );
        let gateway =
            env::var("QINTOPIA_FOUNDATION_GATEWAY_ID").context("management_gateway_unavailable")?;
        self.review_entry(actor, review, apply, &gateway, &source_hash()?)
            .await
    }

    pub(super) async fn review_entry(
        &self,
        actor: &Actor,
        review: &Review,
        apply: bool,
        gateway: &str,
        source: &str,
    ) -> Result<Value> {
        let (mut tx, version, now) = self.begin().await?;
        self.verify(&mut tx, actor).await?;
        let g = Gateway::load(&mut tx, &self.tenant, gateway, source.into()).await?;
        ensure!(review.revoke || g.agent_active, "agent_tool_denied");
        let policy = self.policy(&mut tx, now).await?;
        ensure!(
            actor.work_account.is_none()
                && policy
                    .manager(actor.person, g.scope, "default", "organization", "identity")
                    .is_some()
                && policy
                    .manager(
                        actor.person,
                        g.scope,
                        "erhua",
                        "community_service",
                        "designate"
                    )
                    .is_some(),
            "identity_management_denied"
        );
        ensure!(
            !review.verification_ref.is_nil()
                && review.verification_ref != review.request
                && review.verification_ref != review.operation_id,
            "independent_verification_required"
        );
        let hash = digest(&serde_json::to_vec(
            &json!({"agent_management":review,"gateway":gateway,"source":source}),
        )?);
        if let Some(previous) = sqlx::query(
            "SELECT actor_identity_id,request_hash,result FROM
            qintopia_agent_os.collaboration_commands WHERE tenant_key=$1 AND id=$2",
        )
        .bind(&self.tenant)
        .bind(review.operation_id)
        .fetch_optional(&mut *tx)
        .await?
        {
            ensure!(
                previous.get::<Uuid, _>("actor_identity_id") == actor.link
                    && previous.get::<String, _>("request_hash") == hash,
                "idempotency_conflict"
            );
            return Ok(
                json!({"historical_receipt":previous.get::<Value,_>("result"),"replayed":true}),
            );
        }
        ensure!(
            version == review.expected_version,
            "configuration_version_conflict"
        );
        let row = sqlx::query(
            "SELECT r.*,l.status,l.version,l.person_id AS linked_person,l.namespace,l.subject_type
             FROM qintopia_agent_os.agent_management_requests r
             JOIN qintopia_identity.source_identity_links l ON l.id=r.link_id
             WHERE r.tenant_key=$1 AND r.id=$2 AND r.gateway_key=$3 AND r.revoked_at IS NULL
             FOR UPDATE OF r,l",
        )
        .bind(&self.tenant)
        .bind(review.request)
        .bind(gateway)
        .fetch_optional(&mut *tx)
        .await?
        .context("management_request_unavailable")?;
        let owner: bool = row.get("requested_owner");
        let link: Uuid = row.get("link_id");
        let mut result = json!({"request":review.request,"owner":owner,"revoke":review.revoke,
                               "verification_ref":review.verification_ref,"applied":false});
        if review.revoke {
            ensure!(
                review.person.is_none() && review.appointment.is_none(),
                "invalid_arguments"
            );
            if !apply {
                return Ok(result);
            }
            sqlx::query("UPDATE qintopia_agent_os.agent_management_requests SET revoked_at=clock_timestamp()
                WHERE tenant_key=$1 AND id=$2")
                .bind(&self.tenant).bind(review.request).execute(&mut *tx).await?;
            sqlx::query(
                "UPDATE qintopia_agent_os.agent_management_grants SET revoked_at=clock_timestamp()
                WHERE tenant_key=$1 AND (issuer=$2 OR recipient=$2) AND revoked_at IS NULL",
            )
            .bind(&self.tenant)
            .bind(review.request)
            .execute(&mut *tx)
            .await?;
        } else {
            let person = review.person.context("verified_person_required")?;
            ensure!(person != actor.person, "self_grant_denied");
            ensure!(
                row.get::<Option<Uuid>, _>("person_id").is_none()
                    && row.get::<String, _>("source_hash") == source
                    && row.get::<i64, _>("gateway_version") == g.version
                    && row.get::<String, _>("namespace") == g.namespace
                    && row.get::<String, _>("subject_type") == "qiwe_sender"
                    && row.get::<i64, _>("link_version") == row.get::<i64, _>("version")
                    && row.get::<DateTime<Utc>, _>("created_at") > now - Duration::days(1),
                "management_request_stale"
            );
            let linked: Option<Uuid> = row.get("linked_person");
            let status: String = row.get("status");
            ensure!(
                (status == "pending" && linked.is_none())
                    || (status == "confirmed" && linked == Some(person)),
                "revoke_conflicting_link_first"
            );
            ensure!(
                owner == review.appointment.is_some(),
                "owner_appointment_required"
            );
            let label: String = sqlx::query_scalar(
                "SELECT coalesce(nullif(p.preferred_name,''),p.display_name)
                 FROM qintopia_identity.persons p WHERE p.id=$1 AND p.status='active'
                   AND EXISTS (SELECT 1 FROM qintopia_identity.source_identity_links l
                     WHERE l.person_id=p.id AND l.namespace=$2 AND l.status='confirmed'
                       AND l.confirmed_by IS NOT NULL AND l.evidence_ref IS NOT NULL)
                   AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_ledger e
                     WHERE e.tenant_key=$3 AND e.kind='person' AND e.object_ref=p.id::text AND e.status<>'active')
                 FOR SHARE OF p")
                .bind(person).bind(&self.identity_namespace).bind(&self.tenant)
                .fetch_optional(&mut *tx).await?.context("person_outside_tenant")?;
            if let Some(id) = review.appointment {
                let scope: Uuid = sqlx::query_scalar(
                    "SELECT a.scope_id FROM qintopia_agent_os.collaboration_appointments a
                     JOIN qintopia_agent_os.collaboration_roles r ON r.tenant_key=a.tenant_key AND r.id=a.role_id
                     WHERE a.tenant_key=$1 AND a.person_id=$2 AND a.id=$3 AND a.status='active'
                       AND r.status='active' AND a.valid_from<=$4 AND (a.valid_until IS NULL OR a.valid_until>$4)
                       AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.collaboration_positions pos
                        WHERE pos.tenant_key=$1 AND pos.role_id=a.role_id AND pos.scope_id=a.scope_id
                          AND pos.status<>'active')
                       AND NOT EXISTS (SELECT 1 FROM qintopia_agent_os.agent_management_requests x
                        WHERE x.tenant_key=$1 AND x.owner_appointment IS NOT NULL AND x.revoked_at IS NULL)
                     FOR SHARE OF a,r")
                    .bind(&self.tenant).bind(person).bind(id).bind(now)
                    .fetch_optional(&mut *tx).await?.context("owner_appointment_unavailable")?;
                ensure!(
                    policy.in_scope(g.scope, scope, true),
                    "management_scope_denied"
                );
            }
            result["person_label"] = json!(label);
            result["appointment"] = json!(review.appointment);
            if !apply {
                return Ok(result);
            }
            let link_version: i64 = if status == "pending" {
                crate::resident_welcome::store::invalidate_link(&mut tx, link).await?;
                sqlx::query_scalar(
                    "UPDATE qintopia_identity.source_identity_links
                    SET person_id=$2,status='confirmed',confirmed_by=$3,evidence_ref=$4,
                        version=version+1,updated_at=clock_timestamp()
                    WHERE id=$1 AND status='pending' RETURNING version",
                )
                .bind(link)
                .bind(person)
                .bind(actor.person)
                .bind(review.verification_ref)
                .fetch_one(&mut *tx)
                .await?
            } else {
                row.get("version")
            };
            sqlx::query("UPDATE qintopia_agent_os.agent_management_requests
                SET person_id=$3,verified_by=$4,verification_ref=$5,link_version=$6,owner_appointment=$7
                WHERE tenant_key=$1 AND id=$2")
                .bind(&self.tenant).bind(review.request).bind(person).bind(actor.person)
                .bind(review.verification_ref).bind(link_version).bind(review.appointment).execute(&mut *tx).await?;
        }
        let saved: bool = sqlx::query_scalar(
            "SELECT CASE WHEN $3 THEN revoked_at IS NOT NULL ELSE
                 verified_by=$4 AND verification_ref=$5 AND person_id=$6
                 AND owner_appointment IS NOT DISTINCT FROM $7 END
             FROM qintopia_agent_os.agent_management_requests WHERE tenant_key=$1 AND id=$2",
        )
        .bind(&self.tenant)
        .bind(review.request)
        .bind(review.revoke)
        .bind(actor.person)
        .bind(review.verification_ref)
        .bind(review.person)
        .bind(review.appointment)
        .fetch_one(&mut *tx)
        .await?;
        ensure!(saved, "management_readback_required");
        result["applied"] = json!(true);
        // Names are for the restricted preview only, not the durable receipt.
        result.as_object_mut().unwrap().remove("person_label");
        record(
            &mut tx,
            &self.tenant,
            actor,
            review.operation_id,
            &hash,
            version,
            &result,
        )
        .await?;
        tx.commit().await.context("outcome_unknown")?;
        Ok(result)
    }
}
