# 二花 v0.3.23 生产切换记录

2026-12-10（北京时间）。生产发布指针已切换，二花已解除排空，活动发生表映射已核验。真实群接龙续报已验证更新飞书原行；新活动首次建行仍待验。

## 发布与映射

- [PR #790](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/790)
  修复活动地点、活动类型等字段写入；[PR #792](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/792)
  增加独立映射迁移和逐字节回滚工具。[PR #793](https://github.com/qintopia-agent-studio/qintopia-agent-os/pull/793)
  发布
  `v0.3.23`。迁移专项 17 项通过；对发布源码运行 QiWe 全套测试，404 项通过、2 项跳过。
- [发布预演](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/48506064900)
  和[正式部署](https://github.com/qintopia-agent-studio/qintopia-agent-os/actions/runs/48513418820)
  均通过。17:24 复核 Runner 正式回执为
  `succeeded`，提交、发布、运行时和部署包四项标识均为
  `1265f0d0abb2bd9d4bc4e782f708df7026bf7c83`；`previous` 为
  `v0.3.20`（`b1b3cf331963e329d85f31ea52fcc116adceeb30`）。未触发回滚，队列无已认领请求，无恢复挂起。
- 在 Gateway 停写及独占窗口内，使用发布包内的工具应用一次四列增量：群接龙原文、活动地点、活动前提醒时间、活动前提醒状态。读取生产目标表确认列类型和单选设置；写后比对确认原有映射及默认值未改，新映射匹配已签核摘要，私有原件备份摘要匹配且权限为
  `0600`。复跑只读预览为
  `already_satisfied`；没有再次应用。没有变更飞书列结构或补写历史数据。
- 已确认停写后做宿主私有台账备份。网关重启后、解除排空前再次核对，32 项均与备份清单一致。17:26 使用发布包烟测辅助脚本启动二花；核验新进程、插件指向、当前映射及 QiWe 回环健康检查。17:27 解除本次维护设置的排空，官方心跳回到
  `running`，原有居民群投递定时器恢复运行。

## 异常与处理

- **旧 Gateway 停机返回非零。** 17:18 systemd 记录 `Result=exit-code`、退出码
  `1`。更深层退出原因未确定。保留本次排空标记，复核应用最终状态为
  `stopped`、无主进程或控制进程、无剩余 cgroup、在途发送、活动事务或活动租约，才备份和继续。未重试旧服务。[QiWe 排空手册](../../skills/qiwe/README.md#activity-reminder-lifecycle)
  已注明不能只凭 stop 命令的返回值判断。
- **迁移后操作员复核断言误报。** 首次复核误用了原文字段的内部键名；迁移工具已返回
  `applied`。以只读方式核对正确键名、四列、当前摘要和备份摘要，没有重复运行写操作。后续按[映射手册](../../skills/qiwe/docs/erhua-activity-mapping-migration.md#独占维护窗口与应用)先核对实际状态，再解释后续断言。
- **居民群投递定时器启动后的即时断言未通过。** 当时 systemd 提示
  `NeedDaemonReload=yes`；两个单元通过 `current`
  指向新发布，文件与旧发布逐字节相同且无 drop-in。即时断言未记录具体状态组合，不能据此认定定时器启动失败。17:27:55 与 17:29 的只读回查确认它
  `enabled`、`active/waiting`、有下次触发且相邻周期正常，投递服务最近退出成功。未再次启动、未重载用户 manager、未改变投递授权。详见[定时器手册](../../workflows/comfort-reminder/cron-runbook.md#秦托邦居民群投递)。

## 真实接龙验收与回滚

- 17:58:57 收到获准群真实续报；17:59 飞书变更历史确认更新了切换前已创建的同一行。台账与飞书读回的群接龙原文逐字一致。
- 活动地点未匹配现有单选项，按规则归为「其他」，具体地点保留在原文；活动类型为「社区活动」。活动前提醒时间为 19:30，比活动开始提前 30 分钟，读回状态为「未发送」。提醒计划不等于发送回执。
- 本次只读验收通过续报更新路径，未验证新活动首次建行或提醒实际发送。首次建行待获准群自然出现一条新活动接龙，再核对台账关联的飞书新增行和适用字段。未发送模拟接龙、未重放历史消息，也未直接写表。
- 如需回滚，先重新排空并确认独占。
  [映射回滚手册](../../skills/qiwe/docs/erhua-activity-mapping-migration.md#回滚与真实验收)说明如何使用私有备份及签核摘要。发布指针按 Runner 指南独立回退到上述
  `v0.3.20`。不要用备份覆盖后来产生的台账或飞书记录。本次未触发生产回滚。
