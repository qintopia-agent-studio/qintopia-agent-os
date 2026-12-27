use super::{context, Request, Scope};
use crate::resident_welcome::{projection, state::Snapshot};
use anyhow::{ensure, Result};
use chrono::{Duration, Utc};
use serde_json::{json, Value};
use sqlx::PgPool;

// Keep network I/O outside locks. Nothing from the stale basis authorizes a send.
pub(super) async fn reobserve<F>(
    pool: &PgPool,
    scope: &Scope,
    req: &Request,
    get: F,
) -> Result<Value>
where
    F: FnOnce(String, String, String) -> Result<Value> + Send + 'static,
{
    let mut tx = pool.begin().await?;
    let basis = context::resolve(&mut tx, scope, req, true).await?;
    // In-flight reads carry the original send basis, validated by resolve.
    // Pre-claim reads use the route proof from the preceding lookup.
    if req.attempt.is_none() {
        ensure!(
            req.basis_hash.as_ref()
                == Some(&crate::resident_welcome::digest(&serde_json::to_vec(
                    &basis
                )?)),
            "source_changed"
        );
    }
    tx.commit().await?;
    let old: Snapshot = serde_json::from_value(basis["snapshot"].clone())?;
    let (source, property, order) = (old.source.clone(), old.property.clone(), old.order.clone());
    let raw = tokio::task::spawn_blocking(move || get(source, property, order))
        .await?
        .map_err(|_| anyhow::anyhow!("pms_refresh_required"))?;
    let wire = projection::order(&raw, &old.source, &old.property, Some(&old.order))?;
    let fresh = projection::normalize(&wire)?;
    let now = Utc::now();
    ensure!(
        fresh.observed_at >= now - Duration::seconds(60)
            && fresh.observed_at <= now + Duration::seconds(5)
            && fresh.observed_at > old.observed_at,
        "pms_refresh_required"
    );
    let mut expected = basis["snapshot"].clone();
    expected["observed_at"] = json!(fresh.observed_at);
    expected["business_date"] = json!(fresh.business_date);
    ensure!(serde_json::to_value(&fresh)? == expected, "source_changed");
    let mut tx = pool.begin().await?;
    // Serialize with claims after the GET and before locking the order or its actions.
    super::lock_case(&mut tx, req).await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1,0))")
        .bind(format!(
            "welcome-order/{}/{}/{}",
            old.source, old.property, old.order
        ))
        .execute(&mut *tx)
        .await?;
    ensure!(
        context::resolve(&mut tx, scope, req, true).await? == basis,
        "source_changed"
    );
    // Preserve the local check-in proof. A GET may refresh only these two fields.
    let times = json!({"observed_at":fresh.observed_at,"business_date":fresh.business_date});
    let updated = sqlx::query("UPDATE qintopia_agent_os.welcome_source_versions SET projection=projection || $4 WHERE source_instance=$1 AND property_id=$2 AND aggregate_type='order' AND aggregate_id=$3 AND revision=$5::numeric AND projection_hash=$6 AND NOT invalidated AND NOT conflicted")
        .bind(&old.source).bind(&old.property).bind(&old.order).bind(times).bind(&fresh.revision).bind(&fresh.source_hash).execute(&mut *tx).await?;
    ensure!(updated.rows_affected() == 1, "source_changed");
    let current = context::current(&mut tx, scope, req).await?;
    if req.attempt.is_some() {
        ensure!(
            current["basis_hash"] == basis["basis_hash"],
            "source_changed"
        );
    }
    tx.commit().await?;
    Ok(json!({"refreshed":true,"basis_hash":current["basis_hash"]}))
}
