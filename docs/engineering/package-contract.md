# Package Contract

Qintopia Agent OS is organized by capability, not by implementation language. A package
represents an Agent profile, a reusable skill, a workflow, an MCP adapter, a runtime
area, or a deployment area.

## Required Files

Every adopted package should eventually contain:

- `README.md`: scope, owner, source, commands, production boundary.
- `manifest.yaml`, `agent.yaml`, or `workflow.yaml`: machine-readable metadata.
- `tests/` or `fixtures/`: executable checks, replay data, or acceptance evidence.
- `examples/` when examples make safe local use easier.
- decommission or rollback notes when the package replaces a live path.

Missing fields must be documented as an exception before the package is called
production-ready.

## Metadata Fields

Start from the matching [package template](#templates), for example the
[skill manifest](../../skills/_template/manifest.yaml). The
[package manifest schema](../../registry/schemas/package-manifest.schema.json) defines
the required fields and types. Run `pnpm registry:check` before adding or changing
package manifests.

按[能力开发规范 V1.0](capability-development-standard.md)维护能力卡时，优先引用包或工作流清单中的
`id`、`source`、`dependencies`、`production_boundary`、`validation` 和
`next_actions`。在所属 README 补充实际调用、控制点和验收证据。登记依赖不代表已接入或已获授权。

现有 Schema 禁止未声明的顶层字段，`dependencies`
只接受字符串数组。不要把能力卡、运行状态或示例对象粘进清单。确需扩展时，先提交兼容方案，列出受影响的读取方、旧清单兼容、迁移与回退，单独确认审批范围。涉及 CI 的调整另按[审批规则](programming-agent-guardrails.md#ci-change-approval-rule)处理。

## Placement Rules

- Agent identity, prompt, memory policy, allowed tools, and forbidden actions belong in
  `agents/<agent>/`.
- Reusable capabilities belong in `skills/<capability>/`.
- Cross-Agent processes belong in `workflows/<workflow>/`.
- MCP servers and adapters belong in `mcp/<adapter>/`.
- Runtime templates and generated config rules belong in `runtime/<area>/`.
- Deployment scripts, smoke checks, and rollback runbooks belong in `deploy/<area>/`.
- Historical POC material belongs in `deprecated/<topic>/`.

Do not create top-level language buckets such as `python/`, `rust/`, or `typescript/`.
Rust, Python, TypeScript, shell, and SQL belong inside the package that owns the
capability.

## Implementation Language Boundary

Approved implementation families are currently:

- TypeScript or JavaScript
- Python
- Rust
- shell
- SQL
- YAML, JSON, and Markdown for configuration and docs

Do not introduce Java, Gradle, Maven, Kotlin, Go, Swift, C#, PHP, Ruby, Elixir, or
another language/toolchain stack without an owner-approved architecture decision. If a
new language is approved later, update this document, the programming-agent guardrails,
and the collaboration policy check in the same PR.

## Templates

- `agents/_template/agent.yaml`
- `skills/_template/manifest.yaml`
- `workflows/_template/workflow.yaml`
- `mcp/_template/manifest.yaml`
- `runtime/_template/manifest.yaml`
- `deploy/_template/manifest.yaml`
- `deprecated/_template/manifest.yaml`

## Agent identity and managed runtime

An Agent manifest may explicitly set `runtime.management: unmanaged` with no other
runtime fields. This registers capability identity without claiming Agent OS owns the
Profile deployment; an independently created live Profile may already exist. All other
Agent package requirements still apply. Unmanaged Agents must be absent from the
reviewed Profile registry, restart targets/rules, production request targets, smoke
service cases and deploy-bundle payload list.

Omitted management retains the existing managed contract; explicit `managed` requires
the same restart target and service. The default Agent's existing special contract and
non-Agent runtime schemas are unchanged. Moving to managed requires the full reviewed
release, installation, smoke and rollback contract. Identity registration neither
packages source nor bypasses unmatched production-adjacent path checks.

This distinction was explicitly approved on 2026-09-24 through the command task; see
[the scoped proposal](../plans/active/anan-pms-contract-proposal.md).

The first integrated PMS PR demonstrated this remaining gate: identity registration
passed, but Light check rejected unmatched `skills/pms-operations/` paths. See the
[PR #721 evidence and disposition](../reports/2026-09-25-pr721-integration-review.md).
Resolve package ownership through its reviewed contract before merge; do not broaden
restart patterns or remove checks merely to make validation pass.
