# 二花活动发生表映射迁移与回滚

本手册仅供获授权的操作员使用。工具只处理
`/home/ubuntu/.hermes/profiles/erhua/activity-feishu-mapping.json`，不接受路径覆盖，不读取凭据，不连接飞书，不变更表结构、权限、服务、台账或历史消息。不要把默认禁用的[映射样例](examples/activity-diary-occurrence.mapping.json)覆盖到生产。

## 预览与签核

1. 从经评审的不可变发布包执行，按[发布指引](../../../deploy/runner/README.md#server-requirements)核对发布标识、清单及 QiWe 插件路径。以二花 Profile 所属用户运行；不修改权限来绕过拒绝。
2. 通过授权的只读方式，核对运行中的二花 Profile 的 `QIWE_ACTIVITY_FEISHU_MAPPING`
   确实指向上述固定路径；另外核对该映射的目标是批准的「活动发生表」，以及现有列类型和单选选项。工具只验证本地映射中目标环境变量的名称，不读取变量的值，不证明实际目标或表结构。证据不要包含凭据或原配置。
3. 从发布包根目录执行：

   ```sh
   python3.12 skills/qiwe/scripts/migrate_erhua_activity_mapping.py preview
   ```

   `ready` 表示可生成候选；`already_satisfied`
   表示已满足，无需应用。预览不写文件，仅输出状态及原件、候选 SHA-256。候选只增加群接龙原文、活动地点、活动前提醒时间、活动前提醒状态，并声明地点与活动类型为
   `single_select`、提醒时间为
   `datetime`。在变更单登记两份摘要、核对结果及明确的应用或回滚授权。

## 独占维护窗口与应用

按
[QiWe 排空与恢复约定](../README.md#activity-reminder-lifecycle)排空、停止二花 Gateway，排除其他写入者、尚在发送的提醒和待处理事务。核对
`MainPID`、`ControlPID`、服务 cgroup 和在途工作。经授权协调 Runner、发布、烟测、恢复流程和其他操作员，排除可能重启 Gateway 或写入的动作，直至写后复核完成。不要为本次迁移改 Runner 或借用、解除其他请求的挂起措施。无法确认排他性就保持现场、不继续。只有在独占维护窗口内才可确认
`--maintenance-window-confirmed`；目录锁只排斥其他迁移工具实例。

在窗口内再次预览，并与签核的两份摘要比较；有漂移就停止，重新核对、签核。将
`ORIGINAL_SHA` 和 `CANDIDATE_SHA` 分别设为已签核的原件和候选摘要：

```sh
python3.12 skills/qiwe/scripts/migrate_erhua_activity_mapping.py apply \
  --original-sha256 "${ORIGINAL_SHA:?}" --candidate-sha256 "${CANDIDATE_SHA:?}" \
  --maintenance-window-confirmed
```

工具验证两份摘要后，在同一目录先保留权限 `0600` 的原字节备份
`activity-feishu-mapping.json.before-<原摘要>.bak`，再原子替换映射并保留其所有者、属组和权限位。已有匹配的私有备份不会被覆盖。工具拒绝非
`live`
映射、缺旧字段、目标不匹配、字段或默认值冲突、变更查找键、异常文件（含软链和带扩展属性或 ACL 的文件）及不匹配的备份。保留备份和摘要，不对外分享备份内容。

`applied` 后仍在窗口内复核：再次预览应为
`already_satisfied`，当前摘要等于已签核的候选摘要。回执丢失或失败时，先只读核对当前及备份摘要，确认当前是原件还是候选；即使工具已返回
`applied`，操作员的后续断言失败也按此方式处理，另核对实际字段键名，不重新应用。任何其他摘要、备份异常或
`durability_unknown`（替换已发生但持久化未确认）都保留现场，交由获授权的操作员核对。备份发布中断时，隐藏暂存文件与备份可能是同一 inode 的两个名字；工具会拒绝链接数异常的备份。保留两个名字及证据，停止操作，等待授权处置。不要另寻路径重试、自动删除、替换备份、清除他人排空标记或重放消息。

## 回滚与真实验收

用同一发布包工具，在重新确认授权、排空、停写、独占并核对目标后执行：

```sh
python3.12 skills/qiwe/scripts/migrate_erhua_activity_mapping.py rollback \
  --original-sha256 "${ORIGINAL_SHA:?}" --candidate-sha256 "${CANDIDATE_SHA:?}" \
  --maintenance-window-confirmed
```

回滚仅在当前文件匹配候选摘要，且私有备份匹配原摘要并能重建同一候选时执行。`rolled_back`
后再次预览，确认当前摘要等于原摘要；备份仍须保留。回滚只恢复映射字节，不回滚发布指针、台账或已写入的飞书数据。

如获单独授权，按上述 QiWe 约定恢复运行。真实验收需在获准群使用一条新接龙，核对目标表新增同一条活动记录，原文、地点、活动类型及适用时的提醒计划字段按约定写入；续报应更新原行且不重置运营状态。仅本地测试或服务启动成功都不能证明真实写入成功。不要在生产映射上运行可能写表的模拟探测。
