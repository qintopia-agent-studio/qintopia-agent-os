# Agent OS Architecture Overview

This document records the current architecture baseline for Qintopia Agent OS. It is
based on the monorepo package structure, completed migration evidence, and the
release/current production model.

## 三层架构

评审新需求时，先确定用户要得到的业务结果，再查已有公共能力，最后确定承载它的技术组件。三层按职责划分，可以共享进程、数据库和代码包。

| 层级                  | 负责什么                                         | 例子                                                                |
| --------------------- | ------------------------------------------------ | ------------------------------------------------------------------- |
| 技术基础设施          | 提供存储、传输、进程管理、网络和交付环境         | PostgreSQL、NATS JetStream、systemd、Nginx、CI/CD 与 Release Runner |
| Agent OS 公共基础设施 | 向多个业务提供一致的运行、授权、协作和执行保障   | 下表十项公共职责                                                    |
| 业务能力              | 交付用户可独立使用的结果，维护本业务的规则与证据 | 每日新闻、天气播报、居民欢迎、社区早报                              |

### 十项公共基础设施

下表按服务对象和职责归类。编号仅用于查找，不代表调用顺序或十个独立服务。链接指向实现或契约入口，具体接入程度以各包说明为准，生产启用情况查[生产状态](../operations/production-current-status.md)。

| 编号 | 公共职责         | 对业务提供什么                                           | 复用入口与边界                                                                                                                                                       |
| ---- | ---------------- | -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 01   | 智能体运行系统   | 运行模型、会话和工具调用                                 | [Hermes 与 Profile](../../runtime/hermes/README.md) 承载智能体。会话记忆不能授予权限                                                                                 |
| 02   | 人员及权限系统   | 核验本人、任职、管理范围、委派期限和撤销                 | [Person Foundation](../../skills/person-foundation/README.md) 的管理授权不自动授予机器执行权或群发布许可                                                             |
| 03   | 空间管理系统     | 确定业务属于哪个群或空间，限定目标和可见范围             | [空间与业务对象](../agent-os/community-business-model.md) 区分群绑定、社区归属与人员权限                                                                             |
| 04   | 能力管理系统     | 登记能力、限定调用者、控制挂载与启停                     | [包登记](../../registry/README.md)、运行时 capabilities 与 Profile 分别核对。登记不代表工具已经可调用                                                                |
| 05   | 消息与渠道系统   | 验证入站来源、路由消息、投递和提供受理证据               | [QiWe](../../skills/qiwe/README.md) 与[文字投递契约](../../skills/qiwe/docs/text-delivery.md)。平台受理不证明已读                                                    |
| 06   | 自动化调度系统   | 根据时间或事件触发工作，群运营计划到期后创建工单         | [群运营调度器](../../runtime/sidecar/src/automation_dispatcher.rs) 与 [Hermes Cron](../operations/hermes-cron-source-of-truth.md) 各管各的计划，同一任务只选一个来源 |
| 07   | 工单系统         | 持久记录待办、领取、执行尝试、产物与结果，支持回查和恢复 | [群运营工单执行器](../../runtime/sidecar/src/space_automation_execution.rs) 是其中一个组件。外发结果未知时不自动重放                                                 |
| 08   | 配置与版本管理   | 保存配置变更、确认依据和生效版本                         | [Space Configuration](../../runtime/sidecar/src/space_configuration.rs) 提供空间配置机制，各业务定义合法参数及变更影响                                               |
| 09   | 知识与上下文系统 | 按可见范围提供历史消息、知识和上下文                     | [消息存储](../../mcp/message-store/README.md) 与[知识检索](../../skills/knowledge-retrieval/README.md) 按各自数据范围使用                                            |
| 10   | 人工协作与审计   | 向人提供复核入口，关联决定、操作和结果证据               | [工作台](../../runtime/sidecar/src/workbench.rs)、提案及工单事件共同承担。审批资格仍由权限系统核验                                                                   |

### 从一次群播报看职责

以每日新闻为接入示例。以下描述目标分工，当前可用范围见[新闻能力说明](../../skills/daily-news/README.md)。

- **安排工作**。二花理解主编的偏好和反馈，调用业务工具。人员及权限系统核验本人和动作范围，空间管理确定目标群，配置系统保存经确认的版本。确认计划与批准群发布分开办理。
- **到期执行**。群运营自动化是每日新闻唯一调度来源，不再另建 Hermes
  Cron。调度器创建工单，执行器领取、复核执行条件并调用受审查的业务入口。新闻包负责共享供稿、时效、期次和出处，二花负责选题与终稿。
- **交接与回查**。发送前复查当前许可和本期是否仍可发送。渠道给出受理证据，工单关联结果。调度防重、同一工单防重和同一计划当天不重复刊发分别由调度器、执行器和新闻业务负责。

现有群运营[确定性执行类型](../../runtime/sidecar/src/space_capability_recipe.rs)只登记了固定文字模板。新增同类业务时，目标是只增加受审查的入口登记和业务实现，用第二个隔离模拟业务验证公共流程能否保持不变。此处不承诺仅凭登记即可运行新代码。

### 与历史架构的对应关系

| 原有视角                                                                                    | 现阶段如何使用                                                                                                                                                                                                            |
| ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 下方运行路径、渠道入口与 Hermes Profiles                                                    | 保留用于追踪消息。三层用于划分责任。定时工单可直接由调度器写入 PostgreSQL，无需先经过入站消息队列                                                                                                                         |
| Control plane 与 data plane                                                                 | 保留能力、工单、产物、事件及人工复核等对象和数据归属。对象定义见[领域模型](../agent-os/domain-model.md)，不因分层改库或迁移数据                                                                                           |
| Workers、Sidecar、MCP                                                                       | 分别说明执行组件、运行载体和工具接口。公共执行保障归工单系统，不另设公共业务执行平台。业务处理留在各自能力包                                                                                                              |
| 历史定时任务迁移                                                                            | 已纳入 Hermes Cron 的任务继续遵守原登记和变更评审。群运营业务按[独立运行契约](../operations/space-automation-runtime-production-runbook.md)调度。获准范围内的业务参数由授权工具管理，变更脚本、权限或执行能力仍需工程评审 |
| [已弃用登记](../../registry/deprecated.yaml)及[运行基线](../operations/runtime-baseline.md) | WorkTool、OpenClaw 旧适配及 Hermes Kanban 路径不用于新增业务。保留历史证据和既定回退资料。任何运行切换或清理需单独核验                                                                                                    |

## Architecture

```text
External channels
  QiWe / WeCom / Feishu / webhook / cron / manual operator input
        |
        v
Channel adapters and ingress guards
  auth, dedupe, normalization, channel safety, app-level boundary checks
        |
        v
Hermes runtime and Agent profiles
  Erhua / Xiaoman / Huabaosi / Wenyuange / Silaoshi / Guanerye
        |
        v
Agent OS control and data plane
  capabilities, work_items, artifacts, work_item_events, human_workbench_refs
        |
        v
Workers, MCP adapters, and sidecars
  release/current services, context lookup, message store, Feishu Base, Postgres,
  artifact generation
        |
        v
Human workbench and external systems
  Feishu review, QiWe replies, reports, deployment evidence, audit records
```

## Boundary Decisions

- Hermes is the Agent runtime. It should execute profiles and tools, but it should not
  become the business database.
- Agent OS owns shared identity links, scope, authority, governed knowledge versions,
  work items, and execution evidence. PMS remains authoritative for orders, stays,
  inventory, and financial facts; Agent OS consumes necessary references and
  projections.
- Feishu Base remains an application intake and operations surface. Feishu documents may
  own authored content; governed versions and access rules determine how Agents use it.
  Do not treat every Feishu resource as a mirror or move all source facts into Agent OS.
- Sidecars and workers handle slower or isolated work. They must not block the initial
  QiWe / WeCom acknowledgement path.
- Apply each capability's human-review requirements and valid explicit authorization. A
  standing authorization covers its agreed actions without another per-item approval; it
  does not authorize unrelated operations or bypass current scope and disclosure checks.
- Raw prompt handoff is not a reliable system interface. Use governed capabilities, work
  items, artifacts, events, and review records.
- WorkTool and Hermes Kanban are deprecated for future product development.
- Server-side Rust and Huabaosi shadow work is review-pool material until owner
  approval.

## Scoped Knowledge And Runtime Responsibilities

Community, building, and business-domain knowledge have explicit ownership and scope.
Their maintainers use conversation and UI entrypoints backed by the same governed
services. Buildings can consume applicable shared community content while preserving
maintenance permissions and restricted audiences. This does not require a physical
database or Runtime per building.

Agents interpret requests, advise, and invoke tools within their roles. Hermes hosts
models, sessions, channels, tools, and local runtime context; Profile memory does not
replace shared business authority. Recurring Hermes Profile jobs retain the existing
[Hermes cron ownership](../operations/hermes-cron-source-of-truth.md).

The
[community business model](../agent-os/community-business-model.md#9-社区楼栋与领域知识的分层维护)
records the current knowledge design, implementation gaps, and staged acceptance. Scope
configuration and retrieval foundations exist; full knowledge inheritance and shared
conversation/UI editing are not yet connected. 岸岸 is a planned room Agent and is not
yet an independently registered Agent package or Hermes Profile.

## Control Plane Objects

The target control plane should make Agent work observable and recoverable:

- `capabilities`: registered skills, workflows, adapters, and risk boundaries.
- `work_items`: durable units of work that can be assigned, retried, reviewed, and
  audited.
- `artifacts`: generated or collected outputs with evidence and provenance.
- `work_item_events`: status, tool, handoff, review, and delivery events.
- `human_workbench_refs`: Feishu or other human-facing references for review and action.

## Monorepo Mapping

| Architecture area        | Monorepo location                         |
| ------------------------ | ----------------------------------------- |
| Agent profiles           | `agents/<agent>/`                         |
| Reusable capabilities    | `skills/<capability>/`                    |
| Cross-Agent processes    | `workflows/<workflow>/`                   |
| MCP servers and adapters | `mcp/<adapter>/`                          |
| Runtime templates        | `runtime/<area>/`                         |
| Deploy and rollback      | `deploy/<area>/`                          |
| Replay and evidence      | `fixtures/<area>/`                        |
| Historical material      | `deprecated/<topic>/`                     |
| Architecture and rules   | `docs/architecture/`, `docs/engineering/` |

## Current Engineering Direction

The monorepo migration and sidecar release/current cutover are complete. Current work
should harden package contracts, profile/plugin bundle distribution, external adapter
allowlists, and owner-approved archive retention without reviving deprecated WorkTool,
OpenClaw, or Hermes Kanban paths.

Production runtime changes should move through reviewed artifacts, deploy requests,
smoke checks, rollback notes, and the stable
`/home/ubuntu/qintopia-agent-os-releases/current` symlink instead of server-local source
edits or standalone checkouts.

Conversation-aware asynchronous work follows the authenticated message-first boundary
defined in [Xiaoman Conversation Ingress V3](xiaoman-conversation-ingress-v3.md): Hermes
supplies the channel runtime, while Postgres policy and AgentOS work items own
authorization, routing, recovery, and audit.
