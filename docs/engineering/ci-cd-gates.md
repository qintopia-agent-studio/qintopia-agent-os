# CI/CD Gates

CI/CD is the enforcement layer for the monorepo collaboration model. Production-facing
work moves through git, review, CI, deployment preflight, and a runbook. Server-side
edits and single-file `scp` overwrites are not normal release paths.

## Required Local Check

Run the full repository gate before opening or merging runtime or deployment changes:

```bash
pnpm check
```

For docs-only work, run the light gate:

```bash
pnpm check:light
```

The light gate includes:

- formatting and Markdown linting
- Conventional Commits commit message validation
- registry and manifest validation
- active Agent package validation
- anti-drift policy checks
- secret and runtime-state scanning
- CI-safe deployment preflight

The runtime gate adds:

- QiWe package tests
- sidecar Rust tests
- no-credential sidecar smoke checks
- a Rust coverage baseline artifact and blocking strict Clippy gate
- a guarded PostgreSQL integration and downstream apply smoke against a disposable
  GitHub Actions PostgreSQL service

## Secret And Runtime-State Gate

`pnpm secrets:check` blocks committed live secrets and runtime artifacts. It scans
git-visible files and fails on real `.env` files, private keys, credential files,
runtime databases, logs, sessions, caches, request dumps, and high-confidence long
credential assignments.

Example files are allowed only when the values are clearly placeholders, fake values,
test values, or environment variable references.

## Deployment Preflight

`pnpm deploy:preflight:ci` is non-mutating and runs inside `pnpm check`. It verifies
that the repository still has the required deployment policy, cutover plan, package
scripts, and CI gate coverage.

`pnpm deploy:preflight` is the local pre-deploy gate. It additionally requires:

- current branch is `master`
- worktree is clean
- deployment docs and rollback notes are present

This command does not deploy and does not connect to the server. Actual deployment
belongs to a reviewed runbook using an approved commit SHA.

## GitHub Actions CI

The GitHub Actions CI workflow runs on pull requests, pull-request body edits, and
pushes to `master`. It uses Node.js 24 actions and selects validation using
`tools/ci/impact.mjs`.

Before starting dependent jobs, `changes` runs the same PR body validator as
`pnpm pr:check-body`. A missing or invalid body fails `changes` and the required
`check`. Release Please keeps its own verification. Edits retain applicable code checks
whenever an identical successful run cannot be proven.

CI and the local review inventory enumerate both sides of renames, deletions and
submodule changes. Only regular files qualify for narrower checks. A symlink or gitlink
on either side requires full validation. Documentation keeps formatting, policy,
secrets, commit and PR checks. Markdown samples in test and fixture directories need
their owning tests. Reviewed instructions in those directories keep documentation
checks. Reviewed Python workflows retain native tests, workflow checks and QiWe tests.
Test-only changes in multiple registered packages run the union of those suites. Mixed
implementation changes keep the broader fallback. Unknown code and shared contracts get
full validation. An ordinary suite failure preserves the failure status and lets
independent suites run. Cancellation interrupts the waiting step and signals its active
test harness for cleanup. Business and recovery jobs remain separately visible.

Heavy checks are risk-tiered separately. Sidecar, Postgres, deploy sidecar script, or CI
workflow changes run `rust-quality-baseline` with Rust 1.96 and the
`postgres-integration` job displayed as `PostgreSQL integration`; explicit non-Release
manual dispatches also force the heavy tier. Authenticated Release Please dispatches
also force light, runtime, Rust, and PostgreSQL validation on the exact release head.
The Rust job stores LCOV, setup logs, and a text summary as a short-retention artifact.
Strict Clippy runs with `cargo clippy --all-targets -- -D warnings` and blocks the heavy
tier. The PostgreSQL integration uses only a disposable `qintopia_test` service and runs
the guarded control-plane apply smoke with no production database URL, secrets, Feishu,
QiWe, or external adapters.

## Local Pre-PR Mirror

Use the local PR tiers before opening a PR when you want to catch CI failures earlier:

- `pnpm check:pr:quick` mirrors the ordinary `check:light` gate for everyday changes.
- `pnpm check:pr:auto` always runs the quick tier, then escalates to the heavy Rust tier
  when the branch diff touches sidecar, Postgres, deploy script, or CI workflow paths.
- `pnpm check:pr:heavy` runs the full local quick + heavy Rust + disposable PostgreSQL
  mirror and expects local `qintopia_test` on `127.0.0.1:5432`.
- `pnpm check:pr:postgres` reruns only the disposable PostgreSQL tier after the local
  database is ready.

This does not weaken release or production gates. Release Please validation, published
Release decisions, and production deploy workflows still keep the full remote safety
boundary.

### Release Please PR Validation

用 GITHUB_TOKEN 创建或更新的 PR 可能停在 action_required（如 #807 两次运行均无作业）。负责人已批准复用现有两个检查入口。Release
Please 在 master 生成 PR 后，由一个独立任务读取同仓机器人 PR，比较 master 和候选根目录树，仅允许更新日志和版本清单的普通文件变化。只在此任务授予 actions:write，不读取发布密钥。按工作流和提交跳过已有的派发，部分失败可重跑派发任务。检查失败请处理原因，缺失或取消时按下文补跑对应一项。分支派发与读取并非原子操作，保持发布分支写入受控，接收端再次核对实际提交。检查通过仍需负责人决定合并和发布。回退时撤销派发任务，恢复手动入口。

Manual CI fallback on the release PR's exact head branch:

```bash
gh workflow run ci.yml \
  --ref release-please--branches--master--components--qintopia-agent-os \
  -f release_please_pr_number=<pr-number>
```

The dispatch reads the PR through the GitHub API and fails unless it is open, targets
`master`, is authored by the Release Please bot, contains the generated-body marker, and
its head SHA equals the workflow checkout SHA. Only then does it run the dedicated
manifest/changelog validator and force the complete light, runtime, Rust quality, and
disposable PostgreSQL tiers. Workflow-dispatch check suites are not listed automatically
in the PR rollup, so the final aggregation job publishes fixed `check` and
`Release Please validation` commit statuses on the verified head SHA after their
corresponding jobs finish. The PR-Agent dispatch similarly publishes the existing
`PR-Agent review assistant` status after its authenticated no-review job succeeds. These
statuses repair the workflow-dispatch-to-PR visibility gap; they do not add checks or
weaken the ruleset. They must pass and be visible on the PR before merge. This
validation does not approve publication; merging and publishing remain one owner release
decision.

The same token suppression can omit the ruleset-required `PR-Agent review assistant`
check. In that case run the PR-Agent workflow on the same exact release head:

```bash
gh workflow run pr-agent.yml \
  --ref release-please--branches--master--components--qintopia-agent-os \
  -f release_please_pr_number=<pr-number>
```

The workflow authenticates the open bot-owned PR and exact checkout SHA, then skips the
external PR-Agent action because generated Release Please metadata is not an AI review
target. A successful no-review job provides the required check without changing the PR.

Low-risk classification does not authorize merge or publication. Generated mapping PRs,
Release Please PRs, and draft Releases all require explicit owner review and action.

Do not use workflow-level `paths-ignore` for required checks. A skipped workflow can
leave branch protection checks pending. Keep the workflow running and skip only the
heavy steps inside the workflow.

## Commit Message Gate

Commits must follow Conventional Commits. Allowed types are:

```text
build chore ci docs feat fix perf refactor revert style test
```

Use the type that matches the primary change:

- `feat`: new product, package, runtime, or workflow capability
- `fix`: bug fix, broken validation, runtime path issue, or incorrect behavior
- `docs`: documentation-only change
- `ci`: GitHub Actions, CI scripts, or commit/check gates
- `test`: tests or fixtures only
- `refactor`: behavior-preserving code reshaping
- `chore`: repository maintenance without product behavior change
- `build`: dependency, packaging, or artifact build system change

Do not invent ad hoc types. Local commits are checked by the Husky `commit-msg` hook,
and CI runs `pnpm commitlint:check` against the PR commit range.

## Artifact Publication

Artifact publication is opt-in and lives in the `Artifacts` workflow. Use
`workflow_dispatch` to choose:

- `build_sidecar`
- `build_qiwe_sidecar`
- `build_deploy_bundle`
- `upload_cos`

Artifacts have no `master` push publication path. Normal docs, planning, and repository
maintenance commits do not build or upload artifacts. Every Artifacts workflow
publication is initiated through an explicit `workflow_dispatch` with the desired build
and upload inputs.

The artifact families are distinct:

- `build_sidecar` builds the ordinary Huabaosi production artifact
  `qintopia-message-sidecar-linux-x86_64-gnu`
- `build_qiwe_sidecar` builds the independent QiWe production artifact
  `qintopia-message-sidecar-qiwe-production-linux-x86_64-gnu`
- `build_deploy_bundle` builds `qintopia-agent-os-deploy-bundle`

Production deploy routing keeps the artifacts distinct inside one release:

- `release.published` builds, uploads, prunes, and read-validates both production
  artifacts in the existing workflow jobs
- the signed request keeps `runtime_artifact_profile=huabaosi-production` as the primary
  runtime, while promotion installs the reviewed `qiwe-production` artifact at
  `sidecar-profiles/qiwe-production`
- the request profile is not a global Huabaosi/QiWe switch

Deployment must still use only an artifact from a successful workflow run for the
approved commit SHA, and the paired CI `check` job must have passed for the same commit.

The artifact contains the release binary, compressed bundle, `artifact-manifest.json`,
and `SHA256SUMS` for M9 server verification. The checksum file covers the binary,
bundle, and manifest. The server should download and verify this artifact for an
approved commit SHA, then set the executable bit after checksum verification, instead of
rebuilding the sidecar on the server.

After upload, artifact jobs prune older GitHub Actions artifacts with the same artifact
name and keep the latest ten builds by default. COS artifact pruning follows the same
latest-ten default. Override the counts with `QINTOPIA_ARTIFACT_KEEP_COUNT` and
`QINTOPIA_COS_ARTIFACT_KEEP_COUNT` only as an owner-approved repository variable change.
Artifact jobs have `actions: write` only for cleanup; repository CI remains read-only.

Rust dependency caching is intentionally not enabled yet. The sidecar is pinned to Rust
1.96.0, and the first Rust-specific cache trial produced post-step metadata cleanup
noise against newer registry crates. Keep CI clean first; revisit Rust caching only with
a tested cache command that is compatible with the pinned toolchain. Review Rust version
changes quarterly or alongside a dependency upgrade; do not upgrade the toolchain
opportunistically in unrelated feature work.

Required production-adjacent PR evidence:

- target package or runtime area
- commit SHA or branch under review
- validation command output
- external-send, database-write, runtime-profile, secret, Feishu, QiWe, systemd, and
  nginx impact
- smoke plan
- rollback plan

## 2026-12-24 入口精简计划

负责人批准将 13 个入口合为六个，保留 check 和 PR-Agent review assistant、Release
Please 验证、审计和独立回滚。禁止改变生产变量、合并或触发生产。

| 旧入口                                                                                    | 承接位置     | 约束                              |
| ----------------------------------------------------------------------------------------- | ------------ | --------------------------------- |
| business-tests                                                                            | CI           | PR 按影响，手动全量，保留业务报告 |
| build-hermes-recovery-artifact                                                            | CI 与 Deploy | PR 只读探测，手动构建不下发       |
| artifacts                                                                                 | Deploy       | 手动选择制品，显式 COS 上传       |
| activate-production-timers、apply-production-hermes-crons、retire-production-legacy-crons | Operations   | 串行、单选、批准字段与目标校验    |
| observe-production-runtime、run-production-runtime-one-shot                               | Operations   | 观察与执行分离，核验签名回执      |

保留 CI、PR
Agent、Release、Deploy、Rollback 原文件及各自的权限边界。未知路径、共享依赖和手动全量扩大检查。

发布只在同次成功构建、相同提交和锁定工具链下复用契约检查。保留全量编译，不从 PR 恢复生产二进制。回退通过独立撤销 PR 恢复原入口和调用方。

### 手动操作

在 Deploy Production 选择 `mode`。默认 `deploy` 要求填写提交，预演默认开启。 `artifacts`
必须选择至少一种制品，上传 COS 需显式选择 `upload_cos`。 `recovery`
仅构建和探测恢复包。两种构建模式均保留部署字段默认值，提交留空。仅构建任务有自己的权限，不使用 production 环境。独立手动部署仍执行完整契约检查。

仅构建模式与生产发布分开排队。同一分支的制品构建仍可互相取消，恢复包按运行编号隔离。正式发布、预演与运维共用原生产队列，不取消在途操作。

Operations 只从 master 手动运行。填写当前版本、一个动作及对应目标。 `activate`
激活定时器，`apply` 安装或启用 Hermes Cron，`retire` 退役旧任务， `observe`
仅观察，`once`
需对应批准短语。无默认目标，非本次动作的字段留空。任何操作都必须等待签名回执。回执不明时按原请求查询，禁止重放。
