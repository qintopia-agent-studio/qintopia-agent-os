# 2026-12-24 CI/CD 入口迁移与回归

负责人批准基于 8508b5a1 精简入口，先更新 CI/CD Gates。禁止修改生产变量、合并和部署。

## 迁移清单

路径均相对 .github/workflows。原 13 个文件、25 个任务、225 个直接步骤，现为 6、26、208。新增两个本地组合动作共 16 个内部步骤，调用时仍有成本。新增输入验证任务，不以行数代替运行耗时。

| 保留入口                | 事件及迁移                                                                                                                                 |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| ci.yml                  | PR、master 推送、手动。business-tests.yml 迁到 business，保留 14 天证据。build-hermes-recovery-artifact.yml 的 PR 验证迁到 build-and-probe |
| pr-agent.yml            | PR、评论和手动。保持 PR-Agent review assistant                                                                                             |
| release-please.yml      | 推送及手动，保留发布 PR 指定提交状态                                                                                                       |
| deploy-production.yml   | 正式版发布及手动。artifacts.yml 的四个构建选项迁到 artifacts，恢复包手动迁到 recovery。默认 deploy，默认预演                               |
| operations.yml          | 手动单选，原五个操作分别保留独立任务，见下表                                                                                               |
| rollback-production.yml | 独立手动回退                                                                                                                               |

| 原手动文件                          | 操作与任务                        | 目标与批准                                                       |
| ----------------------------------- | --------------------------------- | ---------------------------------------------------------------- |
| activate-production-timers.yml      | activate / request-activation     | activation_targets，特定场景附 space_automation_runtime_approval |
| apply-production-hermes-crons.yml   | apply / request-hermes-cron-apply | hermes_cron_apply_targets，明确 install 或 enable                |
| retire-production-legacy-crons.yml  | retire / request-retirement       | legacy_cron_retirement_targets                                   |
| observe-production-runtime.yml      | observe / request-observation     | observation_targets，无默认观察对象                              |
| run-production-runtime-one-shot.yml | once / request-runtime-one-shot   | runtime_one_shot_target、approval，按目标附日期或摘要            |

五项均需 master 和 release_sha，默认无有效目标。共享 production-deploy 串行组，禁止取消在途操作。只读 validate 后才进入所选 production 任务，保留原请求 ID、COS、签名和审计摘要。未知回执只查原请求。观察不执行写动作。

构建计划只读。四类制品默认均不勾选，保留 Actions 制品与清理权限。上传 COS 需显式选择且仓库开关开启，凭据限制在对应步骤。staging 下载脚本改查 Deploy。

恢复包复用只读探测和留存，禁止取得下发签名。check 与业务证据分开。普通文档只做基础校验，已审查 Python 包执行原生测试，登记的业务保留所需数据库和 Rust。未知路径扩大验证。

## 证据和边界

- B1、B2、B7。运行 `node tools/ci/test-delivery.mjs`
  退出 0，覆盖临时 Git 重命名、缺失差异、命令选择、取消和失败传播、入口集合。手动全量保留。
- B3、B4、B5。同一命令验证构建互斥、签名权限隔离、五类目标和批准、缺证据重检。部署契约、Runner 模拟和重启解析另行验证。线上回执、Linux 特权及实际制品上传不能由本机替代。
- B6。本机 macOS、Rust
  1.96、锁定依赖，同一空目标目录顺序构建主服务和 QiWe 分别 267.75、86.42 秒，两轮热构建分别 0.28、0.14 和 0.16、0.15 秒，两种特性产物摘要不同且各自稳定。
- 未测 Linux 跨机缓存传输和失效成本，不启用跨运行缓存。保留完整编译。历史发布预演 13 分 46 秒，两次 Runner 检查分别 123、142 秒。新耗时待同类运行验证。
- 回归中主机时间跳变导致模拟请求过期和数据库断开，用新请求、新数据库重跑。QiWe 图片回调模拟程序首行含本机路径空格，另用短路径复核。
- 额外执行
  `python3 -B -m unittest discover -s workflows/fireplace-alarm/tests`，macOS 和断网 Linux 均退出 1，86 项中 4 项失败、27 项错误。
- 现行 state.py 为岸岸建一次性票据，部分测试仍期待旧队列。保留全部测试，壁炉改动会暴露该问题，须另行核对业务断言。

撤销本 PR 可恢复原入口、契约及调用方。先查询在途请求，禁止在新旧入口重复下发。与发布准入分支联合验证后仍须由负责人决定合并与生产操作。

## 补充复核

两份 PR 首轮评审任务均被取消，取消原因未证实。核对开放状态与提交后各重跑一次，均收到评审指南。[发布准入评审](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/805#issuecomment-8025750006)
和
[入口迁移评审](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/806#issuecomment-8025753339)
均需结合最新提交复查。工具没有分析八个已删文件，因此另比对原任务与新入口。五类运维权限、环境、并发组和密钥范围保持一致。

初版仅构建任务会占用生产队列。新增队列断言先失败，分离后通过。制品按分支互斥，恢复包按运行编号隔离，仅部署共享原生产队列。回退时一并恢复原并发配置。

完整业务检查在含空格路径通过 189 个场景，余下图片回调在无空格的实际虚拟环境复测通过 15 项。仅使用虚拟环境软链接会解析回原目录。
