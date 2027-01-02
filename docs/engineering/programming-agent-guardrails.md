# Programming Agent Guardrails

This document tells Codex, Claude Code, and similar programming agents how to work in
this repository without drifting away from the Agent OS architecture.

## Start Protocol

Before editing, an agent must read:

1. `README.md` or `README.zh-CN.md`
2. `AGENTS.md` or `AGENTS.zh-CN.md`
3. `docs/README.md` or `docs/README.zh-CN.md`
4. `docs/plans/active/current-roadmap.md`
5. `docs/engineering/change-routing-index.md`
6. the target package README or manifest

For runtime, server, deployment, Hermes profile, Feishu, QiWe, or database work, also
read the relevant document under `docs/operations/` or `docs/engineering/`.

## Minimum Necessary Complexity

以负责人当前确认的用户结果和业务底线为准。先看删除、合并、复用、配置或调整提示词能否满足需求。新增状态、分支、接口、依赖或校验前，能说明省掉它会发生什么具体后果、现有机制为什么不够即可。依据不足就暂缓，无需另建清单或评分。

需求变更时，沿受影响路径区分仍有效的约束、已取消的行为和旧实现细节。同步检查代码、配置、接口、文档和[测试](../testing/agent-guide.md#2-发现已有测试)。已取消的职责不通过解析器、兼容层或兜底逻辑重新引入。确有独立依据时，只保留满足该依据的最小机制。历史数据兼容、授权及事故防护仍须逐项核实。

模型负责语义理解、取舍与表达。程序独立保证可信身份、权限、隐私、数据范围、明确的业务限制、执行预算、外部动作及结果一致性。风格、语义忠实度等用有代表性的实际输出验收，模拟响应只证明程序行为。例如取消程序排版后，仍核验引用和总长度，无需从终稿还原每个排版开关。

按[评审处置规则](pr-agent-review.md#评审处置与收口)判断是否改动。精简不降低必要验证、资金安全、防重、撤权、恢复或发布要求。

## Branch Rule

Do not develop directly on `master`.

- Create a branch before editing.
- Keep each branch scoped to one package, domain, or documented plan.
- CI may run on `master` after merge, but local feature work should not happen there.

## Commit Message Rule

Use Conventional Commits for every commit. Allowed types are:

```text
build chore ci docs feat fix perf refactor revert style test
```

Use `feat` for new capabilities, `fix` for bug fixes, `docs` for documentation-only
changes, `ci` for CI/check gates, `test` for tests or fixtures, `refactor` for
behavior-preserving code movement, `build` for dependency or artifact tooling, and
`chore` for maintenance. Do not invent custom types. Commit messages are checked by the
local `commit-msg` hook and by CI.

## Documentation-First Rule

For new features, behavior changes, migrations, or runtime changes:

1. Write or update the relevant doc first.
2. State the domain, goal, scope, production boundary, and validation path.
3. Then implement code.
4. Update the doc again if implementation changes the design.

Small typo fixes and purely mechanical formatting do not need a design note.

## Language And Toolchain Rule

Allowed implementation families are the ones already used by this repository:

- TypeScript or JavaScript
- Python
- Rust
- shell scripts
- SQL
- YAML, JSON, and Markdown for configuration and docs

Do not introduce Java, Gradle, Maven, Kotlin, Go, Swift, C#, PHP, Ruby, Elixir, or
another new language/toolchain stack without an explicit owner-approved architecture
decision.

Implementation language is always package-internal. Do not create top-level language
directories.

## Package Rule

New behavior belongs in a package:

- Agent profile behavior: `agents/<agent>/`
- reusable capability: `skills/<capability>/`
- cross-Agent process: `workflows/<workflow>/`
- MCP adapter/server: `mcp/<adapter>/`
- runtime templates/checks: `runtime/<area>/`
- release/smoke/rollback: `deploy/<area>/`
- historical or retired material: `deprecated/<topic>/`

Every package should have a README, manifest, validation command, owner/risk metadata,
and production-boundary note.

## Development delivery inventory

新增、扩展或复用业务能力时，先按[能力开发规范 V1.0](capability-development-standard.md)查重，引用所属包或工作流的能力卡。方案阶段用下表写拟议变化和预期结果，确认实施后按实际情况回填，说明与方案的差异。

涉及模型时，在对应模组中说明[模型能自主决定什么、用户能通过对话调整什么、哪些步骤必须由程序保证及原因](capability-development-standard.md#让模型理解目标让程序守住边界)。用未列举的问法和追问验灵活性，用错误模型输出和接口失败验程序约束。除必要业务顺序外，验结果而不限定唯一调用路径。模拟验证与真实模型效果分开记录。

每次开发交付，先用一句话说明用户在什么入口能得到什么结果，再在交付回复里给负责人一张「本次模组清单」。有开发或验收文档时可链接其中的明细。只列实际改动和理解这项功能所需的关键复用项。纯文档变更写明更新了哪条约定、到哪里核验，一句话即可。

| 类型和实际名称（附源码或配置入口） | 本次变化               | 做什么、谁触发或调用、运行在哪里                         | 负责人怎样验、应看到什么、已有哪份证据               |
| ---------------------------------- | ---------------------- | -------------------------------------------------------- | ---------------------------------------------------- |
| 填仓库中的工具名、包名或服务名     | 新增、修改、复用或移除 | 用一句日常用语说明职责，涉及智能体时写明获准的动作和范围 | 给具体入口、示例问题或操作，标明最新已验环节和待验项 |

识别模组时，从这次业务实际经过的环节选用以下类型。

- **Tool、Skill、MCP、Plugin。**
  Tool 是可调用的动作。Skill 提供完成工作的规则和用法。MCP 服务向调用方提供工具。Plugin（插件）把工具、渠道或其他功能接入运行时。例如在已有 MCP 里加一个 Tool，分别记作「修改服务」和「新增工具」，两行共同支撑同一项业务能力。
- **Workflow、触发和后台执行。**
  Workflow 规定一件事怎样完成。定时器或事件决定何时开始，脚本、Worker 或 Sidecar 服务负责实际执行。涉及队列或待办时，写清谁登记、谁领取。
- **数据、渠道、智能体绑定。**
  说明数据库表或迁移保存什么事实，渠道适配器或 UI 从哪里接收请求、交回结果，Agent 的 Profile 在什么范围获准调用。
- **工程与发布。** 涉及工程 CLI、测试与样本、部署包或运行配置时标出用途。仓库 `tools/`
  中的打包或检查脚本归工程工具，智能体会话里可调用的动作归 Tool。

按证据分别写清「代码已实现」「隔离环境已验」「生产已部署」「用户从真实入口已验」。尚无对应证据的环节标「待验」。

业务规定由指定岗位执行的动作，要注明岗位和执行时核对的授权范围。

对新增或修改的可分配能力，在隔离环境用同一 Profile 验证以下控制。按实际入口逐项记录，后台流程用对应触发入口验证。

1. 挂载指定工具，核对实际可见范围，从入口完成一次获准操作。需要重载或重启时注明生效条件。
2. 有暂停控制时，单独暂停目标业务，核对在途任务处置。恢复后确认获准的新请求仍能执行。
3. 保持入口挂载，单独撤权。验证旧请求、旧确认和受保护的产物领取不能越权，并核对拒绝原因。
4. 卸载后确认入口消失且旧调用失效。分别验证隐藏入口和拒绝执行，不能只看工具列表。
5. 重新挂载，先确认已撤权限未恢复，再按当前有效授权用新请求验证。不得重放旧动作。记录恢复或回退办法。

全过程核对同包其他工具、同一 Profile 的其他授权、另一已授权 Agent 和共享后台。分别检查手动、定时、事件等相关入口。

涉及外发时另测重复触发、超时或回执丢失、重启及执行前撤权，核对无重复发送、无越权和无误报成功。没有实测的环节写明待验原因。

## Production Boundary Rule

Do not change production behavior casually. Explicitly call out whether the PR touches:

- external message sends
- database writes or migrations
- Hermes profile runtime
- systemd, nginx, deploy scripts, or release promotion
- Feishu, QiWe, Tencent COS, GitHub Actions, or other external integrations
- secrets or runtime config

Server edits must go through reviewed artifacts and runbooks. Do not hot-edit server
code, docs, `.hermes` files, or systemd units.

## CI Change Approval Rule

负责人于 2026-09-24 确认：CI 可以演进，但不能由智能体自行修改。修改前必须逐项评审以下原则，向负责人汇报结论、具体改动及影响，并给出建议；获得明确同意后才能实施。

1. 为什么要加或修改，解决什么实际问题？
2. 加几个：明确新增或修改的 job、步骤、规则、依赖和配置数量。
3. 依据是什么：提供现有代码、失败证据或已确认需求。
4. 有没有过度设计，是否引入不必要的机制与维护成本？
5. 现有 CI 为什么不满足需求，能否通过业务代码或测试自身适配解决？
6. 是否满足最小可用原则，能否缩小修改范围？
7. 不增加针对单项业务、智能体、测试或迁移的门禁特例。
8. 不把非部署相关的任务引入生产部署流程。
9. 如果确需增加，新增机制能否在后续流程中继续复用？

范围包括 CI
workflow、检查入口和条件、契约检查器、共享测试框架，以及影响 CI 或生产发布的部署归属与门禁。沿用现有契约的业务实现和测试用例不因此变成修改 CI 的授权请求。

“开始开发”“修好检查”“合并 PR”不代替对具体 CI 调整的同意。已明确批准的对象、范围和影响未变时沿用原授权，不重复询问；若需要扩大范围，先说明新增差异并再次取得同意。不得通过改名、迁移检查位置或降低断言绕过此规则。

记录批准内容、理由、验证结果及剩余影响。CI 通过不等于已经获得修改 CI 的授权，也不等于获得发布或部署授权。

## PR Review Automation Rule

PR-Agent is an advisory reviewer only.

- Treat PR-Agent comments as review input, not approval.
- Do not use PR-Agent output to bypass CI, CODEOWNERS, branch protection, or owner
  review.
- If PR-Agent suggests an architecture direction that conflicts with repository docs,
  follow the repository docs and update the docs only through a normal PR.
- See `docs/engineering/pr-agent-review.md` for the workflow boundary.

## PR Creation Rule

Programming agents must create PRs through the repository-owned GitHub CLI flow, not by
handing a human a prefilled GitHub compare URL.

Use:

```bash
pnpm pr:doctor
pnpm pr:create -- --body-file <completed-pr-body.md>
```

The body file must start from `.github/PULL_REQUEST_TEMPLATE.md` and fill every required
section. CI runs `pnpm pr:check-body` on pull requests and rejects empty template
bodies.

If `gh` is missing, run `pnpm pr:bootstrap` to print supported installation commands. On
supported environments, `pnpm pr:bootstrap -- --install` may install GitHub CLI.
Authentication still requires `gh auth login` only when the actual PR flow reports an
authentication failure.

In the Codex desktop environment, do not run extra GitHub authentication checks before
creating a PR. Use `pnpm pr:create` directly after PR readiness checks; only handle
authentication when the actual push or PR creation command fails.

### Conversational QiWe extension runner

The default-disabled Space programming-extension runner is narrower than an ordinary
interactive programming session:

- it claims only `space_programming_extension_request` work assigned to
  `programming_agent` through the local operations-intake socket;
- its claim and Codex child environment contain no Space, room, member, actor or message
  identifiers and no production, database, channel, deployment, COS, or GitHub
  credentials;
- it works from exact `origin/master` in a disposable worktree and accepts only the
  append-only QiWe event-mapping paths enforced by the repository low-risk classifier;
- when the existing mapping DSL is insufficient, it may add one declarative
  `*.primitive.json` recipe that composes only the fixed parser kernel, alongside the
  mapping, synthetic fixture, and canonical expectation; it may never add executable
  parser source or a new kernel operation;
- it may add one fixed-format `*.mapping.md` summary that references only the same
  mapping, fixture, expectation, definition key, and declarative scope;
- the complete append-only bundle is capped at five files;
- it runs the repository-owned fixed validation set and uses `pnpm pr:create` for a
  PR-only handoff;
- its parent startup environment must not contain a GitHub token; only after Codex has
  exited and the allowed paths, complete committed diff, fixed validation, low-risk
  classification, and clean worktree state pass may it invoke the fixed short-lived
  token helper, authenticate the first remote fetch, and continue only if fetched
  `origin/master` still equals the audited local base;
- it uses the `qintopia-programming-agent/` branch prefix and a `feat(qiwe):` commit and
  PR title, then stops after creating the ordinary PR.

A successful PR handoff leaves the originating work item in `awaiting_publish` with
phase `pr_created`; PR creation is not extension completion. The broker binds the
original work-item Space and request digest to the generated mapping key, exact mapping
source digest, candidate commit, and PR number. Current-Space status exposes only the PR
number and short candidate/mapping fingerprints, never the PR URL, branch, complete
commit SHA, or external response.

After a Release is active, the trusted status path advances the request only when the
current sidecar's embedded registry contains that exact mapping source digest and the
service has a valid deploy-injected `QINTOPIA_DEPLOYED_COMMIT_SHA`. It then reports
`release_phase=released` and `phase=ready_to_replan`. The trusted public status wrapper
uses an internal same-Space operation to retrieve the retained intent, reruns the
bounded planner, and idempotently creates the ordinary shadow proposal. The original
intent is not included in the model-facing status response, the original request id
cannot continue from another Space, and administrator confirmation remains mandatory.

The runner must not merge any PR, publish a Release, deploy, send, retry an expired
claim or accept caller-supplied commands, paths, URLs, labels, branches or validation
steps. Separate child-process environments alone do not isolate credentials from code
running under the same Unix UID. Production dispatch must remain disabled until Codex
runs under a dedicated OS identity or equivalent container with no read access to
production env, Hermes, COS, database, server, or GitHub credentials; the PR
orchestration boundary must hold the GitHub token outside that sandbox.

Manual owner review is mandatory after this handoff. Low-risk classification constrains
the generated diff but never authorizes merge or publication. Any new permission,
dependency, migration, authentication, encryption, send path, deployment change, or file
outside the mapping/fixture/expectation/optional primitive/optional mapping-summary
allowlist stops for owner review.

The restricted recipe contract is documented in `qiwe-restricted-parser-primitives.md`.
A provider encoding outside that fixed kernel is an owner-reviewed runtime extension,
not an automatic exception.

## Hermes Profile Rule

Hermes profile live state is not source code.

Keep these outside git:

- `.env`
- sessions, logs, cache, pairing, auth, locks
- generated memory and state databases
- private chat logs and raw member profile data

Treat reviewed profile distribution files such as `SOUL.md`, skills, cron, and MCP
declarations as future bundle inputs, not as live server state to copy wholesale.

## Stop Conditions

Stop and ask for owner confirmation before:

- introducing a new programming language or build system
- enabling real external sends
- broadening Feishu/QiWe permissions
- replacing or symlinking `SOUL.md` or `config.yaml` for a live Hermes profile
- deleting archives or rollback material permanently
- reviving WorkTool, OpenClaw, Hermes Kanban, or current WorkTool-bound Xiaoqin runtime

## Operating rules

Paths below are repository-relative; Sidecar subsections use `runtime/sidecar/`.

### References

Use the [documentation hub](../README.md) and [change routing](change-routing-index.md)
for package and task maps. Production evidence runbook:
`docs/operations/xiaoman-production-evidence-runbook.md`.

### Worktree Lifecycle

- Reuse the project root or an existing suitable worktree by default, developing on a
  feature branch. A new task, branch, or PR alone does not justify another worktree.
- Create one only for explicit user-requested isolation, parallel work requiring
  independent file states, uncommitted work that blocks safe progress, or simultaneous
  execution of different versions. Inspect `git worktree list`, branches, and local
  changes first; unrelated dirty files alone do not require isolation.
- Before creating one, state the concrete reason, path, branch, and cleanup condition.
  Proceed within existing task authorization without adding a step-by-step approval
  gate. Put manually managed worktrees in the target repository's ignored
  `.worktrees/<task>/`, not long-lived `/tmp` or `/private/tmp` directories. Preserve
  user-specified or app-managed directory conventions.
- At handoff, check actual PR merge status (including squash merges), local changes,
  untracked and ignored configuration/evidence, and running previews. Retire only this
  task's completed, recoverable worktrees; retain pending acceptance work with its
  purpose recorded. Archive local material under ignored `.local-workspace/`; never
  commit credentials or business snapshots with source changes.
- PR merge, task archival, and worktree cleanup are separate actions. Preserve all local
  work before restoring the ordinary project entrypoint to current `master` without
  disrupting another task. Never force-overwrite work or delete historical branches as
  an implicit side effect.
- For cross-repository work, resolve the target Git root and read its `AGENTS.md`. Codex
  project grouping does not change filesystem ancestry or Git boundaries. When operating
  on Green PMS, follow its worktree policy and `main`/PR requirements too.

### Commands

- Install dependencies: `pnpm install`
- Format: `pnpm format`
- Pre-commit quick checks: `.husky/pre-commit`
- Repository check: `pnpm check`
- Markdown lint: `pnpm lint:md`
- Local business testing: read `docs/testing/agent-guide.md`; use the `pnpm test:*`
  entries backed by `node tools/testing/run.mjs` for setup, discovery, targeted runs,
  full runs, reports, and harness checks.
- PR readiness: `pnpm pr:doctor`
- PR body validation: `pnpm pr:check-body`
- Local PR quick tier: `pnpm check:pr:quick`
- Local PR heavy tier: `pnpm check:pr:heavy`
- Local PR auto tier: `pnpm check:pr:auto`
- PR creation: `pnpm pr:create -- --body-file <completed-pr-body.md>`
- If the local pnpm version shim cannot verify a registry signature, do not set
  `pmOnFail=ignore`. Confirm the exact `package.json` script first; when it is a fixed
  repository-local Node entrypoint, run that entrypoint directly and record the failed
  pnpm validation attempt. In Codex's restricted sandbox, pnpm 10/11 package-manager
  switching can also fail because Node fetch to npm and writes to the user-level
  `PNPM_HOME/.tools` cache are blocked; verify once with the reviewed non-sandbox
  boundary before treating the error as lockfile tampering.

### Core Rules

- A `group_message_send` claim must clear `claimed_by`, `locked_at`, and
  `claim_expires_at` together when it records send-ready or policy-denied state. The
  transition must update exactly the locked work item before appending its audit event.
- Do not hand humans a prefilled GitHub compare URL as the normal PR flow. Use
  `pnpm pr:doctor`, then `pnpm pr:create` with a completed PR body. If GitHub CLI is
  missing, run `pnpm pr:bootstrap`.
- In the Codex desktop environment, do not run extra GitHub authentication checks before
  creating a PR. Use `pnpm pr:create` directly after PR readiness checks; only handle
  authentication when the actual push or PR creation command fails.
- In Codex sandboxed command execution, a repo-owned Node PR script can fail when its
  child `gh` process reaches `api.github.com` even though a top-level `gh pr ...`
  command works. Treat that as sandbox network permission, not an auth failure; rerun
  the repo-owned PR entrypoint with network approval instead of re-authenticating `gh`.
- PR-Agent must not automatically edit PR descriptions. The completed repository PR
  template is author-owned because CI validates its required sections.
- Before merging any PR, read the complete PR Reviewer Guide, submitted reviews,
  conversation comments, and inline review threads for the latest head SHA. A green
  PR-Agent check is not sufficient. Resolve every security concern and recommended
  review item in code or record an explicit disposition, then wait for replacement CI
  and review results before merge.
- Do not copy secrets, live `.env` files, tokens, table ids, private chat logs, raw
  member profiles, or server-only runtime state into git.
- WorkTool is not a Qintopia Agent OS channel for new work. Treat WorkTool and the
  WorkTool Hermes plugin as deprecated or audit-only material.
- Hermes Kanban is not the future task/orchestration backbone. Do not build new
  workflows on Hermes Kanban.
- Evidence and visual worker reports must derive `dry_run` from `apply_requested` so a
  `--dry-run` observation cannot report `dry_run=false`; preflight must fail closed on
  any mismatch rather than weakening that assertion.
- A content-hash conflict may reuse an existing pending `generated_image` only when its
  stable URI, source refs, and complete immutable worker metadata exactly match the new
  final JPEG result. Reviewed, stale, or modified artifacts must fail closed and must
  never be overwritten by retry processing.

### Package requirements

Follow the [package contract](package-contract.md) for placement, required files,
owner/risk metadata, validation, production boundaries and rollback. Missing
requirements need a documented exception before a package is called production-ready.

### Migration Rules

Migration is inventory-first:

1. Identify the current source path.
2. Record whether it is `adopt`, `template`, `runtime-only`, `deprecated`, or `remove`.
3. Preserve source hash or commit reference.
4. Add package metadata.
5. Add focused tests or fixtures.
6. Only then wire it into registry and deployment.

Server runtime directories under `.hermes/profiles/*` must be treated as live runtime
state. They can produce inventory records, templates, or diffs; they must not be copied
wholesale into this repository.

### Server changes

Follow the [server change policy](server-change-policy.md), including allowed activity,
connection identity, prohibited hot edits, deployment evidence and emergency rollback.

### Validation Expectations

Before a PR:

- Run package-level tests.
- Run fixture replay when available.
- Run registry/manifest checks when available.
- Validate the completed PR body with `pnpm pr:check-body` or `pnpm pr:doctor`.
- For runtime/deploy changes, include dry-run output and rollback notes.
- For user-facing HTML reports, run HTML parse and browser overflow checks.
- For production-adjacent changes, state whether the change touches external sends,
  database writes, profile runtime, secrets, Feishu, QiWe, or systemd.

### Documentation Rules

- Keep decisions in git, not only in chat.
- For every production, deploy, preflight, or CI integration failure, add or update a
  dated, indexed record under `docs/reports/` in the same PR. Include the observed
  evidence, root cause, resolution, validation, remaining boundary, and follow-up owner
  action. Update affected runbooks, package READMEs, manifests, or checks in that same
  PR; do not leave the repair documented only in a report or chat.
- Prefer short, focused docs over one large manual.
- Mark server-side exploration as unapproved until owner review confirms it.
- Avoid formalistic phrasing when writing internal engineering docs.
- Keep technical reports concrete: current state, evidence, risk, next action.

### First Read For New Agents

1. `README.md`
2. `AGENTS.md`
3. `docs/README.md`
4. `docs/architecture/agent-os-overview.md`
5. `docs/plans/active/current-roadmap.md`
6. `docs/engineering/programming-agent-guardrails.md`
7. `docs/engineering/change-routing-index.md`
8. `docs/product/agent-os-prd.md` for product scope changes
9. `docs/agent-os/README.md` for Agent OS design changes
10. `docs/plans/completed/monorepo-migration.md` for historical migration evidence
11. Target package README or manifest
12. Relevant docs under `docs/engineering/` or `docs/operations/`

Report what you read, what you plan to touch, validation commands, and production
boundaries before making broad changes.

### Sidecar Map

- Human setup and usage: `README.md`
- Source snapshot: `docs/source-snapshot.md`
- Database migrations: `../postgres/migrations/`
- Versioned data design docs: `../postgres/docs/data-design/`
- Server deployment scripts: `../../deploy/sidecar/scripts/`
- Current cutover runbook: `../../docs/operations/m9-server-cutover-runbook.md`
- Target server directory plan: `../../docs/operations/server-directory-plan.md`
- Legacy standalone deployment snapshot:
  `../../deploy/sidecar/docs/server-deployment.md`
- Sidecar entrypoint: `src/main.rs`
- NATS consumer loop: `src/consumer.rs`
- Postgres persistence: `src/db.rs`
- Event protocol parsing: `src/event.rs`
