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

## 已完成验证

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
3. 使用现有发布影响解析器只读预览，发现新包 9 个非 Markdown 文件没有归属。打包器的固定
   `sourceDirs` 也尚未包含
   `skills/resident-arrival`。这些不是业务条件或发送代码能合法绕过的问题；本次开工授权不包含修改发布／CI 规则。

建议的最小后续调整为四个现有发布／检查文件，须负责人明确同意后实施，并同步更新验收记录。

新增 job、步骤、依赖和通用机制均为 0；复用 2 条既有目标规则，各加 3 个路径；非部署列表加 3 个路径模式；打包输入增加 1 个目录；扩展 2 份既有测试。

- `deploy/restart-target-rules.yaml`：工具入口、插件声明和访问控制归属二花网关；宿主、业务服务和访问控制归属共享服务。测试、示例及元数据不触发部署。
- `tools/deploy/test-resolve-restart-targets.mjs`：沿用现有表驱动测试，核验上述归属和未登记文件仍被拒绝。
- `tools/deploy/build-deploy-bundle.mjs`：仅把新能力目录加入既有打包输入。
- `tools/deploy/test-deploy-bundle-runtime-dependencies.mjs`：核验实际包内入口和依赖齐备。

不新增 CI
job、流程步骤、依赖或通用机制，不删除／降低门禁，不挂载真实 Profile、不安装定时器、不发消息。修正归属后的未来包改动能继续使用同一解析规则，而不是为本次测试设置放行特例。

## 上线前仍须核验

PMS 真实事件接入仍保持原门禁；宿主轮次尚未接入生产调度。两栋群的稳定引用、独立发布授权、原申请与逐人住宿关联、实际附件、发送器配置、真实 Hermes 工具发现和真实送达均须单独验收。

撤下本能力需同时关闭相应宿主 Profile 授权和工具入口，保留原制卡插件及所有已发／unknown 记录。
