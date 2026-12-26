# Workflow: Silaoshi Daily Ops

`workflows/silaoshi-daily-ops` defines the daily operations loop for Si Laoshi. It
covers SOP follow-up, activity review, service follow-up, and operating summaries.

## Responsibility

- Read approved operational state and evidence.
- Produce daily review or follow-up tasks for human operators.
- Keep service follow-up within approved workbench boundaries.
- Avoid direct production sends until the external adapter allowlist is reviewed.

## Hermes Script Action Bridge

`bin/script_action_bridge.py` replaces the local Hermes core `script_action` patch for
the single `silaoshi-base-notify` route. The official Hermes `script` transform invokes
`bin/hermes_script_transform.py`, which submits a signed bounded payload to a local Unix
socket and returns `[SILENT]` after the runner durably accepts it.

The runner stores one row per delivery ID in a mode-0600 SQLite database. It executes
only the server-local action script whose SHA-256 is pinned in the root-owned config,
uses a maximum 900-second timeout, retries failures at most twice, and never replays a
successful action when its final status notification fails. Logs contain only the
delivery hash, attempt, return code, status, and notification status.

Real script paths, destination IDs, templates, and the HMAC key remain in
`/etc/qintopia`. `bin/migrate_script_action.py` derives those bindings from the current
server-local route and scripts without printing their values. Dry-run is the default;
`--apply` writes an atomic subscription update and a mode-0600 `.pre-bridge` backup;
`--rollback` restores that backup byte for byte.

The production service template is `systemd/qintopia-silaoshi-script-action.service`.
Obtain server access details from an administrator. Before applying the subscription
migration, install the reviewed service unit, start the runner, and confirm its Unix
socket is mode 0600.

## Production Boundary

### Application readback branch

The optional `application_intake` config uses the existing signed Unix ingress. It
accepts either `local_only: true` with both Application/Foundation LOCAL gates, or
`production_only: true` with both PRODUCTION gates and no LOCAL gate. Both require a
fixed `resource_alias` matching `QINTOPIA_APPLICATION_RESOURCE_ALIAS` and an exact
`record_path` array. Production also requires `QINTOPIA_APPLICATION_PRODUCTION_CONFIG`
under `/etc/qintopia/`; the adapter validates the owner-only file before reading it.
Without this config the old route is unchanged. With it, callbacks durably wake readback
by resource/record; a repeated record-only delivery is not swallowed by the legacy jobs
table. The branch never runs the legacy action or notification command, including
previously queued legacy jobs.

The fixed `skills/pms-operations/application_intake.py` host adapter reads an
allowlisted source and commits through the independently authenticated foundation host
broker. Production uses fixed Feishu HTTPS tenant-token and single-record GET endpoints;
credentials stay in the private host config and never enter the callback or SQLite.
Failed readback keeps the wake pending with bounded backoff; a newer wake during
processing remains pending. Only references and counters enter this queue. Content
dedupe and revision fencing belong to the shared PostgreSQL service.

An accepted/duplicate source save can still have an unconfirmed candidate projection or
welcome handoff. The two explicit technical states `projection_unconfirmed` and
`handoff_unconfirmed` retain the existing wake and backoff as `followup_pending`; they
do not relabel the committed source as failed. A fresh readback resumes that same
source. Ineligible candidates, missing reliable stay links and human review waits are
business states, not technical retries. No private fields enter this queue.

Production mode is an implementation path, not an installed replacement for the real
Feishu Workflow or evidence of live acceptance. Source callbacks do not authorize
booking, payment, identity linking or welcome sends. Silaoshi's `application_review` is
an operating follow-up, not mandatory order approval. Keep queued state when disabling;
do not replay it through the old card/send script.

See the
[source/version design](../../runtime/postgres/docs/data-design/2026-09-24-application-event-intake.md).

### Shared welcome card routing

After the application readback and reliable case handoff, the optional
`QINTOPIA_WELCOME_WORKFLOW_CONFIG` binds this authenticated worker to the shared
welcome-card service. Its private client config fixes the application workflow identity
and approved logical target. The bridge stores the disposition of pending approvals or
uncertain deliveries alongside the wake. Installed routes and historical queue state
must be reconciled during cutover. See the
[welcome-card cutover guide](../../skills/resident-welcome-card/cutover.md).

### Existing production route

- The bridge may invoke only the pinned server-local resident action and notification
  adapter.
- The service runs as the unprivileged Hermes owner and writes only its socket, job
  database, and existing Silaoshi profile runtime paths.
- Hermes profile state changes only through the reviewed migration or rollback command.

## Acceptance Scenarios

- Daily operating state can be summarized from approved sources.
- Missing source evidence is reported as a review gap.
- Service follow-up creates a controlled work item instead of direct external action.
- Activity review links back to source records and owner.

## Validation

```bash
pnpm workflows:check
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s workflows/silaoshi-daily-ops/tests -v
```

## 四老师制卡切换

使用 application_intake 取代原命令执行路径，禁用独立连接的通知脚本。切换后由受管服务读取申请、登记和投递。参阅[故障与验证](../../docs/reports/2026-12-26-silaoshi-card.md)和[切换说明](../../skills/resident-welcome-card/cutover.md)。

切换时保留签名订阅，申请桥配置的 action 仅保留 name 为 silaoshi-base-notify，同时设置 application_intake。移除 command 和 notification_command，缺少接入配置时拒绝启动。

QINTOPIA_INTERNAL_CARD_ENABLE 仅在正式开放内部办理后设为 1。接入方与运行方使用同一资源别名。未关联住宿时仍可按四老师的内部指派处理，正式欢迎继续按原条件运行。

后台日志中的 welcome_delivery_review 表示投递需核对，welcome_archive_review 表示附件需核对。使用原群和原申请核实，不能按失败重新群发。已完成申请再次更新时只做权威回读。

本机验收使用 Python
3.12，解释器路径不含空格，临时目录使用真实绝对路径。仓库级数据库冒烟检查使用[隔离测试指南](../../docs/testing/agent-guide.md)指定的独占测试实例。
