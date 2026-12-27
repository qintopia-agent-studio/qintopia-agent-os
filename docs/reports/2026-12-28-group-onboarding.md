# 群发现与接入 V1.0 独立阶段验证

从 `b5e0b0a4`
开发。[能力卡](../../skills/group-onboarding/README.md)与[工作流](../../workflows/group-onboarding/README.md)说明用户入口和限制。本阶段可以在隔离环境从模拟渠道找到二花作为普通成员参加的群，筛选并复核明确选定的群。实际微信私聊尚无新增工具。未读取真实群、凭据或生产配置，未绑定、写入业务数据或发送消息。

## 本次模组清单

| 类型和路径                                                                                                                                                      | 本次变化                                                                      | 谁触发、有什么影响                                                               | 如何核验与证据                                                                                                           |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| [Skill](../../skills/group-onboarding/manifest.yaml)、[Workflow](../../workflows/group-onboarding/workflow.yaml) 和 [Registry](../../registry/README.md)        | 新增两份草案及登记                                                            | 说明二花首用的独立共享能力。每日新闻、群运营只应消费已授权结果                   | `pnpm registry:check` 核对登记。对照工作流看澄清、接入和按业务审批三项区别                                               |
| [QiWe 读取](../../runtime/sidecar/src/group_onboarding/qiwe.rs)                                                                                                 | 新增协议适配，复用 [严格 JSON 解析](../../runtime/sidecar/src/strict_json.rs) | 核心按需读取登录状态、自建群、群会话及详情。传输仅由模拟测试注入                 | 模拟账号有一个自建群、一个只作为成员参加的群和其他来源线索。两种分页游标独立，好友和系统会话不进详情，返回不含成员或群号 |
| [目录](../../runtime/sidecar/src/group_onboarding/mod.rs) 和 [条件筛选](../../runtime/sidecar/src/group_onboarding/query.rs)                                    | 新增，可随 [Sidecar](../../runtime/sidecar/src/main.rs) 编译                  | 每次重验服务端范围。先看候选，复核后只交回内部目标。没有数据库、调度或发送依赖   | 按成员数、时间、群类型、接入状态和排除词组合查找。同名信息不足不能选，退出、替换、旧版本、跨人引用被拒绝                 |
| [人员服务](../../runtime/sidecar/src/person_collaboration/store/agent_management/access.rs)、[二花插件](../../skills/qintopia-tools/variants/erhua/plugin.yaml) | 沿用既有入口边界，未接线                                                      | 其他管理员继续只查自己获授权的群。本次没有新增授权、命令或工具挂载               | 现有 `management_query(view=groups)` 保持原范围。新增工具的同 Profile 集成待验                                           |
| [专项测试](../../runtime/sidecar/src/group_onboarding/tests.rs) 和 [业务目录](../../tools/testing/catalog.json)                                                 | 新增 13 个场景，沿用 Cargo 精确选择器                                         | 开发者运行实际发现逻辑，模拟私聊身份、模型参数和 QiWe 数据。未声明的请求立即失败 | 下列命令可重现。只验证结构化参数处理，不代表真实模型已理解对话                                                           |
| [部署归属](../../deploy/restart-target-rules.yaml)                                                                                                              | 仅登记两条清单路径                                                            | 仅清单改动无需重启。可执行文件仍受原规则约束                                     | 见下方正反例。没有重启服务或变更发布门禁                                                                                 |

## 隔离验证

- `pnpm test:sidecar group_onboarding`
  通过 13 项。初次同名群测试漏列一个仍需核验的既有绑定，模拟传输拒绝未声明读取。补全该请求并断言回读状态，保留原拒绝机制。
- `pnpm test:list` 命中 13 项，`pnpm test:harness`
  通过 15 项。首轮业务运行使用系统 Java 入口，9 项执行成功但报告生成失败。按测试指南选择已有 Java
  17、Python 3.12，重新检查本机 Docker 可用性，`pnpm test:doctor` 通过。
- `pnpm test:business -- --feature group-onboarding` 通过 13 项，零跳过。用
  `pnpm test:report -- --run 20261227205848-0aaeca6338` 查看本地报告，原始输出不入库。
- 专项反例中第一次详情显示 2 人，下一页自建群目录却给出 112 人。筛选十人以内时归入未能确定，原选项失效。仍可按名称找到该群，人数显示为未知。
- [私聊指引](../../skills/group-onboarding/SKILL.md)允许按上下文选择查询、补查、澄清或停止。已检查包边界和格式，未挂载或调用真实模型。

### 首次评审与修正

对照
[PR 824 的首轮评审](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/824/files)
逐条补写反例。原提交 `1b49f533`
上 9 项原有场景通过，以下 4 项新增场景均能复现问题。修正后同一次运行的 13 项均通过。

| 模拟情况                                                  | 可验证的结果                                                                   |
| --------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 同名群只有一边具备可靠人数、类型或时间                    | 两个方向选择都受阻。只有双方已知且不同的特征才能消除歧义                       |
| 首轮有 11 项满足人数，补查使前 10 项中的一项变得不确定    | 补查与翻页一起办或分开办，都能看到原第 11 项                                   |
| 已收录 2,000 群，渠道本页先返回新群，随后报告旧群人数冲突 | 拒收新增群，核对同批旧群并使原选项失效                                         |
| 明文名称为 `YWJj` 或 `AAAA`                               | 明文保持原样。编码来源须由可信接入方指定，不能由模型设置。切换编码后旧选项失效 |

进一步在既有分页场景中模拟群分页明确报告字符串 `"112"`
或负数，详情只列两人。修正前误入十人以内的结果，修正后两项均标记为无法判定，并标明来源不完整。

### 全仓回归与本机隔离

**评审修正后**　`pnpm check:pr:auto`
三层通过。默认 Rust 测试 873 项通过、3 项忽略，全特性 888 项通过、233 项忽略。两种构建都实际运行了全部 13 项群发现测试。26 项数据库专项、人员协作 179 项、欢迎与排房 30 项和控制面写入冒烟均通过。本轮临时数据库已停用并清理。

**首轮验证**　提交 `ff0e93ff` 的 `pnpm check:pr:auto`
复跑通过常规、Rust 和 PostgreSQL 三层。核对 5432 端口空闲后新建仅监听回环的 PostgreSQL
18，断言数据库返回的实际数据目录与本次目录一致。26 项数据库专项、人员协作 179 项、欢迎与排房 30 项和控制面写入冒烟均通过，包含下文首次失败的用例。测试完成已关闭并清理该实例。

首次 `pnpm check:pr:auto` 在排房用例 `resident_arrival_postgres_profile_journey`
失败。预期撤权返回 `not_authorized`，实际为
`host_result_unconfirmed`。核对[私有文件校验](../../skills/resident-welcome-card/profile_access.py)，用同一份临时模拟文件验证系统临时目录别名被拒绝，物理路径可以读取。仅为测试进程设置当前用户独占临时目录的物理路径，未修改权限或断言。

原实例已关闭，固定端口被其他任务占用期间未连接该实例。在独立回环端口核对自建库归属，直接运行原排房用例时首次缺少一次性库测试开关，被运行前置校验拒绝。沿用仓库脚本的两项本地测试开关后，原用例和
`test-fetch-staging-sidecar-artifact.mjs` 均通过。每次复核后只清理自建库。

首轮默认 Rust 测试 869 项通过、3 项忽略，全特性 884 项通过、233 项忽略。两种 Clippy 均按拒绝警告运行。不同构建有重叠用例，数量不相加。首次 QiWe 测试 434 项中 2 项跳过，其中图像用例已用本机 Python
3.12 和 Pillow
13 单独补验通过。Linux 对端凭证和欢迎卡片的两项 Linux 专用系统检查留给对应运行环境。

## 重启归属复核

首次预览因两个清单没有归属而拒绝。负责人明确同意仅将
`skills/group-onboarding/manifest.yaml` 与 `workflows/group-onboarding/workflow.yaml`
加入
`no_restart_paths`。它们仅描述包，无进程加载。未引入通配符、任务、检查器、共享测试框架或依赖变更。

向 `node tools/deploy/resolve-restart-targets.mjs --base-ref base --head-ref head` 的
`RESTART_TARGET_CHANGED_FILES`
传入换行分隔的模拟路径。两份清单单独预览没有重启目标。额外的
`skills/group-onboarding/extra.py` 被拒绝。实际
`runtime/sidecar/src/group_onboarding/mod.rs` 仍解析到
`hermes-erhua`、`qintopia-system-services`。仅验证影响范围。

## 下一阶段与人工验收

以每日新闻合入主线为集成前提。与每日新闻 `8b3382a9`
在共同基线上的差异逐处比对，两份注册表、报告索引、测试目录、部署清单和 Sidecar 模块声明共 6 个同改文件，目前插入位置分开。尚未合并或联测。集成时保留双方登记，复用人员服务对原始私聊、主体、来源、任职与权限版本的核验，不接受模型提供的角色或群号。

只读核对每日新闻
[管理入口](https://github.com/qintopia-agent-studio/qintopia-agent-os/blob/8b3382a97e4c511c59fd93fedb3dc14603545dc4/runtime/sidecar/src/person_collaboration/store/agent_management/news.rs#L65)
和
[群审批](https://github.com/qintopia-agent-studio/qintopia-agent-os/blob/8b3382a97e4c511c59fd93fedb3dc14603545dc4/runtime/sidecar/src/space_configuration/news.rs#L117)。前者限制发布授权和撤权由主管理员办理，后者对有效主管理员直接认可资格，仅对委派人继续核对相应群角色。此处记录依赖分支的代码行为，待合入后核对实际版本。

1. 在隔离的同一二花 Profile 上先验证挂载、单工具停用、撤权、卸载、重挂和新请求。复核同包其他工具、其他获授权智能体与共享后台不受影响。
2. 以未列举的表达提出多条件要求，再追问“第二个先接上，早报以后再说”。确认只改一个绑定，范围内其他绑定和版本保持不变。假设、否定、过期回复、换人和已撤权不得落库。
3. 主管理员在有效范围内自然确认接入及指定业务的发布许可，无须再授群角色。普通委派不得代批。分开验证代理执行和机器开关。对双群、同群多计划、退群、撤权、回执未知不重放做联合回归。
4. 真实普通微信私聊、模型理解、内部群、含普通微信成员的外部群、静默群覆盖和渠道送达均待另行验收。当前不保证获取全部群。

本阶段回退可整体撤回新增模块、文档、登记和两个清单归属。无需清库、重置权限或重放请求。
