# Current Roadmap

Updated: 2026-09-25

2026-11-29 欢迎卡成品归档到飞书入住申请。首批共享入口覆盖四老师与岸岸，两位分别授权。历史回填已核验，生产安装按负责人决定暂缓。
[共享入口](shared-resident-welcome-card.md) ·
[历史回填结果](../../reports/2026-11-29-resident-welcome-card-backfill.md)

Foundation/welcome, Anan/PMS and Green PMS have completed the agreed local integration.
Agent OS is closing its single PR #721; Green PMS feature and acceptance docs are
merged. See the [coordination plan](agent-os-dual-track-coordination.md) for exact
versions, review gates, archive ownership and outstanding external acceptance. Local
completion does not mean production deployment or real-channel acceptance.

Command handoff checkpoint (2026-09-22): the new decision conversation inherits the full
project scope. Read the
[handoff review](../../reports/2026-09-22-agent-os-command-handoff-review.md) for
confirmed decisions, superseded status, and open work across streams. The current
person/permission/memory and welcome sequence is in the
[foundation execution plan](person-agent-foundation-execution-plan.md). The historical
snapshots below and the production status index are not a fresh production observation;
use dated evidence before assigning recovery work.

The owner-authorized first batch combines baseline preparation, C, and D into one local
development batch with one combined product acceptance. Engineering dependencies and
checks remain sequential where required. Use the
[combined handoff](person-agent-foundation-parallel-handoff.md#8-合并交接共同底座二花接入与欢迎闭环);
the local implementation is on `codex/person-foundation-welcome-batch1`. The
[batch report](../../reports/2026-09-22-foundation-welcome-batch1.md) records consumer,
memory, welcome, browser and integration evidence for combined manual acceptance. Real
model/channel acceptance and the unavailable legacy card script remain explicit
follow-ups. The owner corrected the UI boundary during local acceptance: keep the
existing organization page for managers, use Erhua conversation for house-leader work,
and keep the local dialogue harness outside business navigation. Welcome is an
individual authorized matter, with no dedicated product page or permission category.
This authorization does not enable production actions.

The owner then authorized ontology UI completion inside the preserved organization
framework. See the
[UI acceptance record](../../reports/2026-09-23-ontology-ui-local-acceptance.md) for
inherited constraints, reviewed identity links, future terms, capability states, actual
resident audiences, readable history and accessible help icons. The earlier batch
report's UI gap table is historical.

Engineering closeout (2026-09-23): foundation/welcome implementation is committed in
`19957ef`, and the completed ontology UI is committed in `70abd52`. The owner requested
local commits without waiting for manual acceptance. A new development conversation owns
front-desk interaction collection; both parts will receive joint manual acceptance on
the morning of 2026-09-24 (Asia/Shanghai). Follow the
[closeout handoff](../../reports/2026-09-23-ontology-ui-local-acceptance.md#工程交付与次日验收2026-09-23)
for the fixed code, preserved local evidence and outstanding real integrations.

Front-desk scope clarification (2026-09-23): the owner defines community life experience
and community co-creation as broad domains. Nearby recommendations and issue follow-up
are examples, not the model boundary. Preserve member initiative and connect shared
memory back to useful service, voluntary participation and actual outcomes. Read the
[updated business model](../../agent-os/community-business-model.md#11-二花通过互动收集信息与积累社区记忆)
before continuing the draft implementation. Member-facing UI organization remains a
proposal; this documentation update does not establish implemented features.

The
[Erhua and Anan history review](../../reports/2026-09-22-erhua-anan-history-review.md)
also preserves the full room-booking collaboration goal and the deferred evaluation of
Erhua's answer-quality improvement. They are not new prerequisites for C/D. Future
payment integration reuses PMS-owned synchronization and matching.

Latest Anan/PMS clarification (2026-09-24): implement conversational PMS operations
first as Anan-owned Skill/plugin tools with a PMS client, reusing Agent OS identity,
authorization, tasks and execution records. Events and a new shared Adapter service are
not prerequisites. Green PMS supplies payment events from its worker; move-in
applications originate in Feishu Base and enter through the existing Workflow/Bridge.
Link sources into a case only with reliable evidence; preserve Silaoshi's
responsibilities when adding Anan's application consumer. The current local welcome
package and a connected Hermes Gateway do not prove PMS access. Follow the
[Anan room collaboration development plan](anan-pms-event-integration.md) and
[new development conversation handoff](anan-pms-development-handoff.md) for phased work,
recovery requirements and acceptance gates.

The monorepo migration and server cleanup phases are complete. The historical execution
log is archived at
[../completed/monorepo-migration.md](../completed/monorepo-migration.md).

Use this document for current and future work. Do not reopen the completed migration log
unless correcting historical evidence.

## Current State

- The monorepo is the collaboration source of truth.
- Production Agent OS sidecar, workers, release-managed MCP commands, and reviewed
  Hermes plugins run from `/home/ubuntu/qintopia-agent-os-releases/current`.
- Use [Production current status](../../operations/production-current-status.md) as the
  short sanitized index for current Release, Hermes cron live apply, enablement,
  snapshot sync, and immediate operator actions.
- Xiaoman's AgentOS-only activity workflow passed the `v0.2.9` aggregate production
  preflight on 2026-07-15. Its plugin and workers are release-managed; its live profile
  files still require a reviewed bundle migration. Internal intake, evidence, visual
  brief, image-generation request, and awaiting-publish request paths are production
  schedulable; Huabaosi image generation plus Feishu artifact mirroring move to explicit
  production activation in the next release, while QiWe final group send remains
  disabled.
- Hermes remains the Agent runtime under `/home/ubuntu/.hermes`.
- Hermes profile live state, including `.env`, sessions, logs, cache, memory, auth, and
  local config overrides, stays outside git.
- `v0.2.10` is the first Release containing the new deploy-runner behavior. Its
  corrected same-SHA follow-up deploy for runner/bootstrap continuity succeeded and
  installed the three Huabaosi production image units. The worker timer remains disabled
  until the owner supplies reviewed provider and Feishu-backed generated-image table
  configuration, runs production preflight, and activates the timer through the guarded
  script. The generated-image table id comes from the owner-provided Feishu URL's
  `table` query parameter and must not be committed to git.
- Xiaoman production completion is gated separately from infrastructure releases. A
  Release may ship staging/provisioning or activation tooling without being a usable
  Xiaoman completion. Use the
  [Xiaoman production completion gate](xiaoman-production-completion-gate.md) before
  describing any Release as fully usable for the real Xiaoman activity-to-group-send
  workflow.
- As of 2026-08-02, the known Xiaoman repository-local closeouts for V3 direct poster
  configuration and T+24/T+48/T+72 material follow-up escalation are merged in `#358`
  and `#359`. They are code readiness only: production still requires owner-controlled
  Release publication, protected configuration, activation, real direct acceptance,
  group canary, and retained sanitized evidence before the workflow is complete.
- WorkTool, OpenClaw, and the current WorkTool-bound Xiaoqin runtime are archived and
  deprecated. Future Xiaoqin work requires a new non-WorkTool Agent design.

## Active Directions

1. Hermes cron source of truth
   - Recurring Hermes Profile timers follow the
     [Hermes Cron change rules](../../operations/hermes-cron-source-of-truth.md#rule).
     [Space automation](../../operations/space-automation-runtime-production-runbook.md)
     owns its own plans. For Hermes jobs, the repository keeps sanitized declarations
     plus a copy-based snapshot sync for version history.
   - Execute the migration through the task breakdown in
     [hermes-cron-migration](hermes-cron-migration/README.md): task 0 builds the shared
     registry, wrapper template, snapshot sync, and smoke redesign; tasks 1-5 migrate
     the five production timers in parallel.
   - After release, repository-reviewed Hermes cron templates are applied to live
     production `jobs.json` through the signed `Apply Production Hermes Crons` workflow,
     first `install` disabled and then `enable` through a later explicit request.
   - Operator contract:
     [Hermes cron as source of truth](../../operations/hermes-cron-source-of-truth.md).

2. Profile distribution and bundle design
   - Align with Hermes profile distribution behavior.
   - Treat `SOUL.md`, skills, cron, and MCP declarations as reviewed distribution-owned
     files.
   - Preserve runtime data and local secrets on the server.
   - Complete the one-time Hermes core detachment described in
     [Hermes core detachment](hermes-core-detachment.md) before enabling direct upstream
     core updates. Qintopia behavior must remain in release-managed plugins, workflows,
     runtime packages, or accepted upstream changes.
   - Implement the independent artifact, receipt, transaction, rollback, and retention
     work packages in the
     [Hermes core release manager design](hermes-core-release-manager.md). Do not add
     the production `hermes-core-release` request scope until its local fault-injection
     rollback suite passes.
   - HC-1 provides strict core manifest/receipt schemas and a dependency-free
     fail-closed artifact verifier. HC-2 now vendors the required YAML runtime in the
     deploy bundle and has a root-owned `/var/lib/qintopia-hermes-core` dry-run planner
     with a single atomic `lineage/active` generation pointer. Candidate staging from a
     fixed root-owned ingress now has copy-before/copy-after verification, atomic
     rename, fsync, and failure quarantine. Fixed-key ingress download, bounded
     streaming extraction, two-release bootstrap, immutable generation commit, and
     crash-recovery fault injection are also complete in repository fixtures. No real
     clean artifact has been downloaded and no production root, runner request,
     signature scope, or systemd integration has changed. HC-3 through HC-5 remain
     required, so do not treat these HC-2 primitives as a production update path.
     Readers must resolve `lineage/active` once and read all three roles from that same
     generation.
   - Start with one low-risk profile before touching group-facing behavior.
   - Migrate Xiaoman's reviewed non-secret profile behavior through the phased
     [Xiaoman profile bundle migration](xiaoman-profile-bundle-migration.md). The first
     PR packages a strict renderer and read-only parity smoke only; live profile
     symlinks require later parity and rollback evidence.
   - Preserve the current Hermes WeCom profile configurations and migrate their behavior
     through the reviewed [Hermes core detachment](hermes-core-detachment.md) plan. The
     2026-09-09 read-only review found no successful connection in the retained 30-day
     journal window, but usage is not a reason to disable or delete configuration. The
     [Huabaosi WeCom migration](huabaosi-wecom-migration.md) remains the detailed
     production compatibility path, alongside the active `qiwe-platform` path.
   - Use `runtime/hermes/profile-registry.yaml` as the single seven-profile source for
     core readiness, WeCom enabled-state preservation, staging parity, service
     switching, and rollback. Erhua's separately managed `qiwe-platform` stays declared
     as preserved and must not be changed by Hermes core promotion.
   - PR #140 and PR #141 completed Xiaoman profile bundle and values migration work, but
     the live profile symlink cutover still requires a separate reviewed PR.

3. External adapter allowlists
   - Keep real external send paths disabled until allowlists, runtime config, smoke, and
     rollback are reviewed. Feishu-backed Huabaosi image storage and artifact mirroring
     are production canary workbench paths, not approval or send paths.
   - Do not broaden Feishu, QiWe, or workbench permissions in the same PR as unrelated
     feature work.
   - Mirror Huabaosi generated images into the design Base through the dedicated
     [artifact mirror plan](huabaosi-feishu-artifact-mirror.md). The first PR defines a
     fixed image-version schema and a feature-gated writer. The production enablement PR
     adds the feature to immutable release artifacts, installs a dedicated timer without
     auto-enabling it, and provides guarded activation/rollback. Remaining work is
     merge, manual Release publication, production configuration, explicit activation,
     and first-record evidence.
   - The owner selected the fixed Feishu image-version table as the first production
     storage boundary for the Huabaosi canary. The
     [Feishu primary-storage plan](huabaosi-feishu-primary-storage.md) reuses the
     activity-ledger Base API upsert pattern, requires authenticated attachment readback
     before a pending AgentOS artifact is created, and leaves Feishu automation limited
     to later notification/review coordination.
   - The proposed
     [Aliang image-generation adapter](aliang-production-image-generation.md) uses the
     historically observed OpenAI-compatible `gpt-image-2` path as its implementation
     target. The `v0.2.7` production release installed the internal Xiaoman
     image-generation request starter timer, but real image generation, user-media
     storage, human review, and publication remain separate gates; Huabaosi provider
     execution is moving through an owner-approved production enablement PR. The
     production worker remains inactive until the owner manually publishes the Release,
     the release binary passes production preflight, and the dedicated timer is
     explicitly activated for canary generation. Image review and publication remain
     separate gates. As of 2026-07-15, the same-SHA follow-up deploy for
     runner/bootstrap continuity and systemd installation evidence are complete. Final
     activation still requires reviewed provider/media configuration, a successful
     production preflight, Huabaosi timer activation, and the first real pending
     `generated_image` review evidence. The production artifact can also compile the
     guarded Feishu mirror adapter so the reviewed generated-image workbench row can be
     activated in the same release boundary; approval and publishing still stay
     separate. A first real canary on 2026-07-19 proved brief approval, starter intake,
     production claims, bounded retries, and rollback, but all three provider calls
     reached the fixed 60-second socket timeout before an image response. The timer is
     disabled and no artifact was created. Production completion now requires the
     reviewed image-specific timeout remediation, a new Release deployment, and a newly
     approved canary that reaches one pending Feishu-backed JPEG. Release `v0.2.16`
     deployed the timeout remediation, but production acceptance found that the first
     assembly retained the previous runner's owner and metadata modes. A same-SHA
     follow-up reported success without replacing the existing immutable tree and also
     collapsed `previous` onto `current`. Keep the generation timer disabled until a
     distinct Release includes existing-tree validation, is assembled by the corrected
     runner, and passes release-local observation. The final Release also includes a
     release-local one-shot runner so the next production attempt can approve one
     pending brief as `trainer`, create one new request, generate one pending
     Feishu-backed JPEG, and authenticate the same bytes without first enabling the
     long-running timer. Generated-image approval, mirror scheduling, publishing, QiWe,
     and sending remain separate gates.
   - The final Xiaoman image-send boundary is tracked in
     [Xiaoman QiWe image send](xiaoman-qiwe-image-send.md). The reviewed contract uses
     QiWe async URL upload plus a correlated Webhook before `/msg/sendImage`. The
     deterministic provider-PNG-to-final-JPEG path resolves the code-level format gap;
     the additive Postgres state stores only hashed correlation/idempotency and
     sanitized claim/audit facts. A guarded upload worker, bounded callback command,
     disabled-by-default staging webhook bridge, production worker activation, and
     production callback bridge activation boundary now exist, but sending remains
     disabled until owner-approved evidence and persistent runtime enablement prove the
     full route. The staging webhook bridge accepts only a digest-pinned sidecar under
     the fixed immutable staging release root; the provider/storage/readback path plus
     callback credential shape still require owner-approved staging evidence.
     Feishu-backed generated images use a separately gated staging bridge: authenticated
     Feishu bytes are uploaded to the non-deprecated QiWe SDK temporary-storage
     endpoint, its memory-only URL is allowlisted and read back for complete JPEG
     identity, and only then enters the existing asynchronous URL upload path. Track
     this reviewed boundary in
     [Xiaoman Feishu-To-QiWe Delivery Boundary](xiaoman-feishu-qiwe-delivery-boundary.md).
     Only the matched Huabaosi/QiWe staging live feature pair may claim this storage
     type: staging requires `huabaosi-staging-adapter` plus `qiwe-staging-adapter`.
     Huabaosi production artifacts must contain only `huabaosi-production-adapter`, the
     guarded `huabaosi-feishu-mirror-adapter`, and the default-disabled
     `xiaoman-feishu-poster-adapter`, and must not bundle `qiwe-production-adapter`.
     Single-feature builds still fail closed. This is code-level implementation
     evidence, not real staging or send evidence. A read-only 2026-07-16 Asia/Shanghai
     observation of the production host recorded in
     `docs/operations/inventory/server-sources.yaml` confirmed that it still lacks the
     fixed staging env file and immutable staging release root, so real staging must
     first provision those owner-reviewed inputs instead of treating local fake smokes
     as runtime evidence.
   - As of Friday, July 24, 2026, the repository-local implementation for the reviewed
     Xiaoman production evidence chain has been re-verified: deploy contracts, deploy
     runner checks, Huabaosi production canary evidence checks, QiWe production
     observation/activation checks, real-activity evidence checks, and completion
     manifest/evidence checks pass locally. See
     [2026-07-24 Xiaoman production evidence chain local verification](../../reports/2026-07-24-xiaoman-production-evidence-chain-local-verification.md).
     This means the remaining work is primarily owner-operated external evidence
     capture, not a large remaining repository implementation gap.
   - The guarded [QiWe image-send adapter worker](qiwe-image-send-adapter-worker.md)
     merged in `#119` with shared bounded Rust HTTP, one upload worker, one bounded
     callback command, fake-server coverage, and disposable PostgreSQL integration
     tests. The next boundary is owner-approved isolated staging evidence for the final
     JPEG and callback credential shape before production worker or callback bridge
     activation is used for a real send.
   - The Huabaosi live provider/media entrypoint is being moved behind the non-default
     `huabaosi-staging-adapter` Cargo feature. Its Rust command gate binds an exact
     owner phrase and repository-reviewed database URL hash allowlist before Postgres.
     This is production misuse prevention, not provider/storage approval or staging
     evidence.
   - Real end-to-end acceptance is still incomplete. The acceptance bar is one real
     activity observed from Xiaoman signal intake through image generation, human
     approval, and QiWe group-send arrival. A Release remains infrastructure-only or
     activation-ready until the [completion gate](xiaoman-production-completion-gate.md)
     records the required staging, production enablement, activation, and real activity
     evidence. Follow the reviewed production evidence sequence in
     [Xiaoman production evidence runbook](../../operations/xiaoman-production-evidence-runbook.md):
     retain the Huabaosi first-record canary, deploy the reviewed `qiwe-production`
     artifact if needed, export real Xiaoman/QiWe production evidence, retain group
     arrival confirmation, then build the final completion manifest. The reviewed
     one-shot helper `tools/deploy/finalize-xiaoman-production-completion-evidence.mjs`
     may be used for that last retained-evidence step after all sanitized files exist.

4. Product feature packages
   - New Agent behavior belongs in `agents/`, `skills/`, `workflows/`, `mcp/`,
     `runtime/`, or `deploy/` according to ownership.
   - Every new package needs documentation, manifest metadata, validation, and a
     production-boundary note before implementation is considered complete.
   - Priority package boundaries now exist for weather, knowledge retrieval, Postgres
     context, Erhua consultation, Xiaoman activity signal, visual asset request, Si
     Laoshi daily operations, Feishu MCP, Postgres MCP, Hermes bundles, systemd, nginx,
     release manifests, rollback, smoke, fixtures, inventory, and CI helpers.
   - `skills/qintopia-tools` remains a compatibility package. Do not add unrelated new
     capabilities there; create or extend a capability package instead.
   - Xiaoman activity lifecycle routing uses the Postgres-owned `pre_event`, `in_event`,
     and `post_event` phases. Keep phase transitions forward-only and route only to the
     fixed internal capability sets documented in
     [Xiaoman activity lifecycle phases](xiaoman-activity-lifecycle-phases.md).
   - Package scaffolding is not production enablement. Runtime behavior still needs
     package-level tests, replay fixtures, reviewed manifests, and owner approval before
     any server repoint or external adapter change.

5. Archive retention cleanup
   - Permanent deletion of M12 archives is not approved.
   - Retention cleanup requires a separate owner-approved window and a new plan.

6. Documentation system hygiene
   - Keep current-state docs aligned with the release/current runtime model.
   - Keep M9/M10/M12 execution records as historical evidence rather than active plans.
   - Do not delete required deploy evidence docs while `pnpm deploy:preflight` and
     `pnpm deploy:release-model:check` still use them as validation inputs.

## Rules For New Work

- Create a branch from `master` before development.
- Start with a short design or task note in `docs/plans/active/`, the target package
  README, or the package manifest.
- Keep code organized by Agent OS capability, not by implementation language.
- Use only the existing implementation languages and tooling families: TypeScript or
  JavaScript, Python, Rust, shell, SQL, YAML, JSON, and Markdown.
- Do not introduce Java, Gradle, Maven, Kotlin, Go, Swift, C#, PHP, Ruby, Elixir, or
  other new language/toolchain stacks without an explicit architecture decision from the
  owner.
- Do not add a top-level language bucket such as `python/`, `rust/`, `typescript/`, or
  `java/`.
- Do not copy live Hermes profile state or production secrets into git.
- Do not edit production servers directly. Server changes must use reviewed artifacts,
  release directories, runbooks, smoke checks, and rollback notes.

## Required PR Evidence

Every PR should include:

- branch name and affected domain
- document or manifest updated before implementation
- validation commands and results
- production boundary touched or not touched
- rollback or decommission note when runtime behavior changes
- owner decision link or note for architecture, language, external adapter, or profile
  distribution changes
