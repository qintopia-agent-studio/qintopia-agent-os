# 排房预告与自动补卡：本地验收

日期：2026-12-01。负责人 PatrickLiveCool 已批准代码、隔离测试和 PR；未批准生产部署或真实外发。分支
`feat/erhua-arrival-announcement`，开发基线 `ab504ac`。本记录不宣称生产已启用。

## 本次模组清单

| 模组与入口                                                         | 实际变化                                                     | 核验办法及当前证据                                                                                                          |
| ------------------------------------------------------------------ | ------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------- |
| Tool／Plugin：`skills/resident-arrival/__init__.py`、`plugin.yaml` | 新增 `qintopia_resident_arrival`，只接收受控事项引用         | 同一二花 Profile 注册工具后办理，撤下入口和宿主授权后拒绝旧调用，再挂载只补卡；真实插件函数及 Unix socket，网关上下文为模拟 |
| Skill／Profile：`SKILL.md`、`agents/erhua/profile.template.yaml`   | 独立可选挂载，默认不开启，不获得制卡权                       | 任意群、自由文案、伪造 Profile、错凭据均被拒绝；原制卡和其他 Profile 测试独立通过                                           |
| Worker：`arrival_host.py`、`arrival_service.py`                    | 新增受保护宿主及有界 `--once` 轮次，转发原卡并整理白名单文字 | 无卡先文字；归档后仅补图；两个模拟楼栋互不串群；图片和文字各有独立结果                                                      |
| Sidecar：`resident_welcome/arrival/`                               | 消费当前 PMS 排房、身份、展示同意和共同直接发布授权          | 历史／基线、缺日期、取消、换栋、撤权、过期准备都停止；事务锁保证并发只开始一个尝试                                          |
| 数据库：`202612010001_resident_arrival.sql`                        | 新增默认关闭的路由、扫描位置、事项及分项回执                 | 一次性 PostgreSQL 应用真实迁移；重复通知、重启和卡改版不重复外发；unknown 不自动重试                                        |
| 复用：`resident-welcome-card/adapters.py`                          | 仅增加公开资料读取；原卡校验与发送适配器复用                 | 原有 48 项制卡测试通过；新读取不下载照片、不泄露内部列，不改变制卡／上传／归档授权                                          |
| 工程测试：`tools/testing/catalog.json`                             | 按现有契约登记 5 组业务场景，不修改共享运行器                | 12 项 Python 测试及 4 项 PostgreSQL 场景全部实际执行，无跳过                                                                |

## 前一轮业务实现验证

- `pnpm test:harness`：8 项通过。
- `RUSTUP_TOOLCHAIN=1.96.0 pnpm test:business -- --feature resident-arrival`：5 组全部通过，实际执行 16 项，0 跳过。证据目录
  `.local-testing/runs/20261130170128-483185b594/`，包含 Allure 和原生输出。
- `python -B -m unittest discover -s skills/resident-welcome-card/tests -v`：48 项通过。
- `RUSTUP_TOOLCHAIN=1.96.0 pnpm test:business -- --feature resident-welcome`：
  - 16 组全部通过，实际执行 71 项，0 跳过。
  - 包含上述 48 项制卡测试、9 项宿主安装检查及 14 项数据库场景；不是额外再加 48 项。
  - 证据目录 `.local-testing/runs/20261130171657-5d1b39ca47/`，Allure 完整报告已生成。
- Rust 1.96.0：`cargo fmt --check`、`cargo check`、默认和全 feature 的 warning-denied
  Clippy 通过。默认单元测试 860 通过、3 项既有忽略；全 feature 单元测试 875 通过、226 项按定义忽略。数据库测试不能从这 226 项忽略推断通过，本功能另由上述四项精确数据库场景实际验证。
- 注册表、包边界、Workflow、runtime contracts、协作策略、防漂移、敏感内容及 Profile
  bundle 检查通过。
- 二花 Profile 元数据检查通过；`agents:check` 的后续发布夹具不是通过状态，见下节。

数据库和所有来源身份均为模拟；飞书、群发送及可信网关会话在边界替换。未调用真实模型、真实 PMS、真实飞书记录或真实群。Profile 测试不代表生产 Hermes 网关验收。

## 仓库级检查的阻塞

全量 `pnpm test:business`
已实际启动，运行到第 132/190 组时达到执行期限而终止，日志中有并行 Cargo 检查的编译锁等待。原始结果保留在
`.local-testing/runs/20261130170413-128b8339dd/`，完整报告未生成，不能称为全量通过；不是内存不足诊断。

1. `pnpm check:pr:auto` 在既有阿靓生产 canary 的模拟检查中停止，错误为
   `Huabaosi production canary release boundary is invalid`。该脚本要求发布根精确为
   `0755`；当前工作区根为
   `0700`。没有修改检查器、放宽条件或改变工作区保护权限。此项未通过，不能把前面的包级通过称为整条 PR 检查通过。
2. `pnpm agents:check` 的 Agent 元数据阶段通过，后续既有 Runtime 管理夹具在
   `test-plan-hermes-core-release.mjs` 返回
   `candidate_staging_failed`，与预期错误不符。具体环境原因尚未确认；未改该夹具或生产部署程序。独立
   `agents:profile-bundles:check` 通过。
3. 初次只读预览发现新包 9 个非 Markdown 文件没有归属，打包器的固定 `sourceDirs` 未包含
   `skills/resident-arrival`。这是发布规则和产物输入的缺口，不能通过业务代码绕过。负责人随后于本轮明确批准下述修正；前两项既有阻塞不在本次修复范围。

## 发布归属与打包修正：2026-12-01 批准范围

负责人批准修改四个现有工程文件并同步本记录与草稿 PR
[#768](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/768)，不授权合并、发布、部署或真实外发。先记录范围，再实施并填写验证结果。

新增 job、步骤、依赖和通用机制均为 0；复用 2 条既有目标规则，各加 3 个路径；非部署列表加 3 个路径模式；打包输入增加 1 个目录；扩展 2 份既有测试。

| 工程模组                                                   | 本次批准变化                                                                                                                                                                                       | 核验办法                                                               |
| ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| `deploy/restart-target-rules.yaml`                         | `__init__.py`、`plugin.yaml`、`arrival_access.py` 归二花；`arrival_host.py`、`arrival_service.py`、`arrival_access.py` 归共享服务；`manifest.yaml`、`profile.template.json`、`tests/**` 不触发重启 | 逐文件验证目标；文档继续复用现有无重启规则；未知运行文件仍拒绝         |
| `tools/deploy/test-resolve-restart-targets.mjs`            | 扩展现有表驱动断言，不改变解析器或失败策略                                                                                                                                                         | 新能力所有现有文件和未知文件负例，与既有制卡归属一起回归               |
| `tools/deploy/build-deploy-bundle.mjs`                     | 仅把 `skills/resident-arrival` 加入现有 `sourceDirs`                                                                                                                                               | 实际构建本地包，不上传、不执行安装                                     |
| `tools/deploy/test-deploy-bundle-runtime-dependencies.mjs` | 校验包内入口及复用依赖，隔离导入包内 Python 模组                                                                                                                                                   | 从临时工作目录读取真实 payload；不回退到源码树，不连接真实来源或发送器 |

归属修正解决未来发布选择目标和产物缺文件的问题；它不启用服务、工具、宿主授权或后台轮次。现有制卡包、Profile 和其他运行行为不改。沿用现有打包排除规则，不新增机制或单项业务门禁放行特例。

### 本轮实际验证

四个工程文件已按批准范围修改，另更新本验收记录；未改 CI
workflow、共享测试框架或业务运行代码。

- `pnpm deploy:restart-targets:test`：通过。逐一覆盖新包 11 个现有文件、组合去重及未知运行文件拒绝；既有制卡归属断言全部保留并通过。
- `node tools/deploy/resolve-restart-targets.mjs --base-ref ab504ac38b3226f2750ffc9a548fcf4d30979df9 --head-ref HEAD`：业务变更范围预览通过，仅返回
  `hermes-erhua,qintopia-system-services`，原有未匹配文件阻塞已消除；这是目标预览，不是执行重启。
- `node tools/deploy/test-deploy-bundle-runtime-dependencies.mjs`：通过。
  - 实际构建部署包，校验清单唯一性、文件大小和摘要。
  - 校验预告入口、宿主、共享访问控制、原制卡适配器、PMS 读取依赖和迁移文件存在。
  - 从临时工作目录以隔离 Python 导入真实 payload，确认模组路径都在包内。
  - 确认工具调用和示例后台轮次默认关闭；不执行迁移、业务轮次或外发。
- `python3 -B -m unittest discover -s skills/resident-arrival/tests -v`：12 项通过、0 跳过，含同一 Profile 挂载／撤下／再挂载和其他 Profile 授权隔离。
- `.local-testing/venv/bin/python -B -m unittest discover -s skills/resident-welcome-card/tests -v`：48 项通过、0 跳过。
  - 首次使用系统 Python 时缺少 Pillow 导致 1 项跳过；随后复用已有测试虚拟环境完整重跑，不把跳过记为通过。
- `node tools/deploy/check-deploy-contracts.mjs`：通过。
- `pnpm deploy:release-model:check`：通过。
- `node tools/ci/check-ci-contracts.mjs`：通过。
- `pnpm secrets:check`：通过。
- 全仓格式与 Markdown 检查通过；本轮文档链接的换行 lint 问题已修正并重跑。Rust 1.96.0
  `cargo fmt --check --manifest-path runtime/sidecar/Cargo.toml` 和 `git diff --check`
  通过。当前沙盒缺少 RTK，使用原生命令；为提交钩子恢复同版最小 Rust 工具链及 rustfmt，未改仓库依赖。
- `pnpm check:pr:auto`：仍未通过。重新运行后停在同一个既有 canary 的
  `Huabaosi production canary release boundary is invalid`，工作区根仍为
  `0700`。未改变权限或放宽门禁；后续 heavy
  Rust／PostgreSQL 阶段未执行。本轮未重跑全量业务测试或此前失败的
  `agents:check`，前一轮状态继续保留。

产物证据：`dist/deploy-bundles/qintopia-agent-os-deploy-bundle/artifact-manifest.json`
和同目录
`payload/skills/resident-arrival/`，均为本地未发布输出。生产部署与真实入口验收仍未进行，草稿 PR 暂不可发布。负责人下一步需单独安排既有仓库检查阻塞的处理与上线前验收，不由本次打包通过代替。

若后续撤回本轮工程改动，仅回退这四个文件的对应差异，不清除业务账本或改变默认关闭状态。

## 上线前仍须核验

PMS 真实事件接入仍保持原门禁；宿主轮次尚未接入生产调度。两栋群的稳定引用、独立发布授权、原申请与逐人住宿关联、实际附件、发送器配置、真实 Hermes 工具发现和真实送达均须单独验收。

撤下本能力需同时关闭相应宿主 Profile 授权和工具入口，保留原制卡插件及所有已发／unknown 记录。

## 12 月 2 日发布核对

[排房 PR](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/768)
已合并，代码进入 v0.3.14 草稿，不表示开启或送达。远端业务回归、候选提交 CI、本地失败及生产验收各自保留，不互相替代。见[发版说明与只读预检](2026-12-02-release-preflight.md)。
