# Engineering

This directory contains stable engineering rules for how Qintopia Agent OS is developed,
reviewed, migrated, and deployed.

## Documents

- [秦托邦 Agent OS 能力开发规范 V1.0](capability-development-standard.md)
  指导新增、扩展或复用业务能力时的查重、能力卡、组件反查、独立停用和验收。
- [collaboration-model.md](collaboration-model.md): git-first workflow, programming
  agent read order, PR requirements, and CI/CD direction.
- [programming-agent-guardrails.md](programming-agent-guardrails.md): concrete branch,
  documentation-first, language/toolchain, package, production-boundary, and
  stop-condition rules for Codex, Claude Code, and similar agents.
- [change-routing-index.md](change-routing-index.md): fast localization index for
  deciding where to start when changing an Agent, skill, workflow, MCP adapter, runtime
  area, deploy path, fixture, or database schema.
- [capability-extraction-playbook.md](capability-extraction-playbook.md): repeatable
  pattern for moving implementation out of broad legacy packages into capability
  packages without losing runtime packaging or validation.
- [package-contract.md](package-contract.md): required package files, metadata fields,
  and placement rules.
- [migration-policy.md](migration-policy.md): migration dispositions, required migration
  records, and WorkTool cleanup policy.
- [anti-drift-policy.md](anti-drift-policy.md): executable guardrails that keep
  deprecated paths, review-pool work, and legacy deploy scripts from becoming approved
  direction accidentally.
- [ci-cd-gates.md](ci-cd-gates.md): repository checks, secret scanning, deployment
  preflight, and CI requirements.
- [pr-agent-review.md](pr-agent-review.md): AI-assisted PR review scope, trigger model,
  required secret, and merge boundary.
- [server-change-policy.md](server-change-policy.md): allowed and disallowed server
  activity.
- [bmad-adoption.md](bmad-adoption.md): BMAD workflow entrypoints, artifact placement,
  and validation boundaries for this repository.

## Rules

- Keep transient status out of root README, `AGENTS.md`, and `CLAUDE.md`.
- Put current direction in
  [../plans/active/current-roadmap.md](../plans/active/current-roadmap.md).
- Put historical migration evidence in
  [../plans/completed/monorepo-migration.md](../plans/completed/monorepo-migration.md).
- Put source inventories and runtime evidence under [../operations/](../operations/).
- Add executable checks when package changes make that practical.
- Add anti-drift policy checks when a migration boundary must be enforced for all future
  contributors.
