# Production Current Status

Release snapshot: 2026-12-10. Erhua incident follow-up: 2026-11-27.

This page is a sanitized operator-facing status index. It is not production evidence and
must not contain live `jobs.json` content, group ids, prompts, env values, database
URLs, tokens, raw logs, or raw script output.

## November 16 Erhua Incident — QiWe Forwarding Instance

- On November 27 the owner confirmed that the QiWe forwarding instance had failed. The
  team restored forwarding by manually creating a new instance on the QiWe platform.
- On November 16 the owner reported that group replies had resumed. A read-only check at
  23:06 Asia/Shanghai found the provider reporting `code=0`, `errorCode=0` and
  `userOnlineStatus=2`. There were 11 callbacks that day, the latest at 22:49:05 with
  HTTP 200. The Erhua Gateway PID was unchanged.
- November 16 read-only checks found the Erhua process alive on v0.3.12, with fresh
  official runtime status, no drain, healthy loopback HTTP and a reachable public
  callback route. This does not establish a working group-reply channel.
- At the initial check, the latest retained QiWe callback in nginx and the application
  was on November 6 at 12:29:36 Asia/Shanghai, before that day's release switch. The
  device-status query returned HTTP 200 but business code `422100`, with an error
  indicating that the client instance does not exist or is not online; no online status
  was returned.
- The running and persisted device bindings matched. Provider-side device/login recovery
  and group-side acceptance were still pending at that checkpoint. No restart, rebind,
  callback change or historical replay was performed during this diagnosis. See the
  [incident report](../reports/2026-11-16-erhua-qiwe-ingress-unavailable.md).

## Release State

- On December 10 at 17:24 Asia/Shanghai, the production Runner confirmed promotion of
  `v0.3.23` (`1265f0d0abb2bd9d4bc4e782f708df7026bf7c83`), with `v0.3.20` as `previous`.
- At 17:27 the Erhua Gateway resumed intake on the new release. All four activity-table
  mappings were read back, and the existing resident delivery timer was restored. At
  17:59 a real group solitaire follow-up updated the existing Feishu row, and readback
  confirmed the four mapped fields. First-time row creation for a new activity and
  reminder delivery were not verified by this sample. See the
  [cutover report](../reports/2026-12-10-erhua-v0323-production-cutover.md).

### November 30 snapshot

- On November 30 at 10:38:28 Asia/Shanghai the production Runner promoted `v0.3.13`
  (`b9b60c7ddae4983c48083b85d5d5453fb6917486`). The previous release is `v0.3.12`
  (`9c77a51da30211c7183243e37a7225b86bddd122`).
- Nine system services restarted. Erhua, Silaoshi and Anan each reported a fresh running
  heartbeat from their new process. Xiaoman and Huabaosi retained their original gateway
  processes. PostgreSQL recorded all 49 release migrations.
- Welcome card backend installation, individual grants and intake cutover are pending.
  The
  [deployment record](../reports/2026-11-30-welcome-card-runner-validation.md#v0313-生产切换)
  links the signed deployment run and records the scope and rollback inputs.

### Previous release

- Production release verified in the November 16 snapshot:
  [v0.3.12](https://github.com/qintopia-agent-studio/qintopia-agent-os/releases/tag/v0.3.12),
  `9c77a51da30211c7183243e37a7225b86bddd122`, published at `2026-11-06T05:58:24Z`.
- [Deploy Production run 42173811323](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/42173811323)
  succeeded at 14:24:18 Asia/Shanghai, with all four artifact identities matching that
  SHA. Previous release is `c71f68da1ff3e4472623be7c6f30a3aeb4598e95` / v0.3.11.
- Erhua was cleanly drained and stopped. The activity and reminder ledgers were backed
  up privately. After the release-local helper restarted `hermes-erhua`, the operator
  verified the new process, fresh heartbeat, local QiWe health, installed plugin and
  preservation of existing ledger records before clearing the owned drain marker. Hermes
  core remained at `v2026.9.21`.
- The change resolves an explicit clock without a date against the original solitaire
  creation day and explains that date in the acknowledgement. Final source, release and
  installed-code checks passed. New real group acknowledgements remain for human
  acceptance; no live test message was sent. See the
  [dated report](../reports/2026-11-06-erhua-clock-default-date.md) for run links,
  retained failure evidence and the separately authorized single-record correction.

## Current Cron Override

- The owner explicitly requested pausing only `小满·每日案例日报`. The official cron
  pause operation has completed, and `enabled=false`, `state=paused` were confirmed in
  this session; the pause record reports `09:18:25` on 2026-11-06.
- This pause was verified before and after the v0.3.12 switch. Preserve it. Do not
  enable the job, backfill it, or wait for a new scheduled daily report as an acceptance
  requirement while the pause remains in force.
- The August activation and next-action entries below are retained historical evidence.
  They do not override this decision or authorize new task activation.

## Historical Release Observations — 2026-08-31

- The latest published release recorded at that historical checkpoint was `v0.2.173`.
- Production `Deploy Production` for `v0.2.173`
  (`9f9423a7fa93fc802b17bcdd3c42cb628ee23ee8`) completed successfully on 2026-08-28.
- Earlier `v0.2.134` through `v0.2.137` production deploy attempts failed during
  release-smoke/bootstrap windows and rolled back to the previous production release.
  They are superseded by the successful `v0.2.173` deploy; keep their detailed evidence
  in the corresponding workflow runs rather than expanding this status index with raw
  logs.
- Hermes cron live apply against `v0.2.173` completed successfully on 2026-08-28. The
  follow-up live-parity observation reported `reviewed_count=8`, `live_count=8`, and
  `enabled_count=3`.
- Xiaoman daily case-report `2026-08-28` was backfilled successfully through the
  reviewed runtime one-shot path after the 09:00 scheduled run had already been missed.
  The scheduled-run freshness observation still reports `scheduled_run_missing` for
  2026-08-28 because it checks the normal 09:00 Hermes sentinel, not backfill success.
- As of 2026-08-31, the latest `Observe Production Runtime` workflow run remains the
  successful 2026-08-28 observation. No retained observation after the 2026-08-29,
  2026-08-30, or 2026-08-31 09:00 Asia/Shanghai scheduled windows is recorded in GitHub
  Actions, so the Xiaoman daily case-report Rust cleanup boundary is still open.
- Repository-local Xiaoman production evidence chain check passed on 2026-08-11 with
  `node tools/deploy/check-xiaoman-production-evidence-chain-local.mjs`. This proves
  local contracts, fixtures, and the character-universe daily-report PR body only; it is
  not production deployment evidence.

## Historical Hermes Cron Migration State — 2026-08-31

These implementation and observation entries describe the August checkpoint. They are
not a current enablement inventory; the current daily-report pause above takes priority.

- Reviewed registry: implemented. Eight reviewed jobs live in
  `runtime/hermes/cron/reviewed-cron-jobs.json`.
- Reviewed wrappers: implemented. Reviewed wrappers live in `runtime/hermes/scripts/`
  and bind workers to `release/current`.
- Apply workflow: implemented. `Apply Production Hermes Crons` accepts only fixed
  targets and `install` or `enable`.
- Apply runner: implemented and deployed in `v0.2.173`.
- Live `jobs.json` install: completed for the reviewed registry through the production
  apply workflow.
- Live enablement: partially enabled. As of 2026-08-28, three reviewed jobs are enabled;
  Xiaoman daily case-report is enabled on the Hermes path, while the retired Xiaoman
  systemd timer remains disabled by design.
- Snapshot sync: implemented in code. Use the `hermes-cron-snapshot` observation target
  after the release containing it is deployed.
- Live declaration parity observation: passed against `v0.2.173` with eight reviewed
  jobs and eight live jobs.
- Worker-run observation: implemented. Use `Observe Production Runtime` worker-run
  targets after scheduled triggers. The Xiaoman daily case-report completion path now
  requires the retained production observation deploy result so the final checker can
  verify `xiaoman-character-universe-v1`, `daily_case_report_second_pass`,
  `raw_messages_included=false`, `profile_fact_text_included=false`,
  `raw_message_payload_read=false`, and `attachment_public_surface_allowed=false`.

## Reviewed Recurring Jobs

This is the reviewed declaration catalog, not a statement that each job is currently
enabled. In particular, `xiaoman-daily-case-report` is now paused.

- `xiaoman` / `xiaoman-weekly-preview`: `30 9 * * 1`,
  `qintopia_xiaoman_weekly_preview.sh`.
- `xiaoman` / `xiaoman-weekly-recruitment`: `0 10 * * 6`,
  `qintopia_xiaoman_weekly_recruitment.sh`.
- `xiaoman` / `xiaoman-weekly-plan-confirmation`: `0 20 * * 0`,
  `qintopia_xiaoman_weekly_plan_confirmation.sh`.
- `xiaoman` / `xiaoman-daily-case-report`: `0 9 * * *`,
  `qintopia_xiaoman_daily_case_report.sh`.
- `erhua` / `erhua-morning-brief`: `10 8 * * *`, `qintopia_erhua_morning_brief.sh`.
- `erhua` / `erhua-activity-recruitment-sat-noon`: `0 12 * * 6`,
  `qintopia_erhua_activity_recruitment.sh`.
- `erhua` / `erhua-activity-recruitment-sat-evening`: `0 21 * * 6`,
  `qintopia_erhua_activity_recruitment.sh`.
- `erhua` / `erhua-activity-recruitment-sun-noon`: `0 12 * * 0`,
  `qintopia_erhua_activity_recruitment.sh`.

## Historical Follow-up State — November 6

These items record the November 6 checkpoint. The current incident above takes
precedence; a pending reminder recorded then is not a fresh delivery observation.

1. The separately authorized record correction is complete: one existing activity now
   starts on November 6 at 19:30, with one pending reminder due at 19:00 Asia/Shanghai.
   Existing reminders are unchanged; transaction evidence is server-private. Actual
   reminder delivery remains pending and must not be inferred from creation.
2. Keep Xiaoman daily case-report paused unless the owner separately asks to resume it.
3. Observe real new-solitaire recognition and acknowledgements for human acceptance.
   Deployment health and reminder creation do not prove later group delivery. Do not
   create live test activities or send test messages for this check.

## Historical Next Actions — Superseded Where Inconsistent with Current Pause

The following August checklist remains for historical context. The daily-report
scheduled-run and completion observations are deferred while the owner-requested pause
is active. None of these items authorizes resuming or replaying the daily report.

1. Observe the next normal Xiaoman daily case-report Hermes scheduled run with the
   `xiaoman-daily-case-report-worker-run` target, then retain the successful observation
   result before treating the Rust migration as complete.
2. For Xiaoman daily case-report completion, retain the production observation deploy
   result that includes `xiaoman-daily-case-report-worker-run` and pass it as
   `--daily-case-report-observation` to the final production completion evidence
   builder/checker.
3. Keep the old Xiaoman daily case-report systemd timer disabled while the Hermes job is
   enabled; do not re-enable both scheduling paths.
4. Enable remaining reviewed Hermes jobs only through `Apply Production Hermes Crons`
   after their owner-reviewed activation criteria are satisfied.

## Improvement Backlog

- Run the read-only snapshot timer observation target after the release containing it is
  deployed.
- Keep Hermes cron apply script boundary checks centralized in
  `tools/deploy/check-deploy-contracts.mjs` so apply scripts cannot drift silently.
