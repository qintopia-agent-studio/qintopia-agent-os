# 四老师与岸岸的欢迎卡授权交付

| Profile | 办理范围                                         | 发送范围                                                                  | Runner 目标       |
| ------- | ------------------------------------------------ | ------------------------------------------------------------------------- | ----------------- |
| 四老师  | 现有申请审核职责与登记办理人的记录范围取交集     | 当前登记的逻辑目标、该目标的渠道 Profile 授权及当前业务审批均通过才能发送 | `hermes-silaoshi` |
| 岸岸    | 当前指派给岸岸的申请与登记办理人的记录范围取交集 | 仅制卡。网关只展示申请参数，后台独立限制发送                              | `hermes-anan`     |

两个模板随固定发布交付。后续扩大某个 Profile 的能力须单独更新其受管绑定并按同一流程发布。[四老师模板](profiles/silaoshi.json)
· [岸岸模板](profiles/anan.json)

## 准备权威绑定

- 申请归属取自 PostgreSQL 的 `application_intake_states.silaoshi_work_id` 或
  `.anan_work_id`。服务核对该物业当前有效的接入绑定、记录及来源版本、原 WorkItem 的受理能力、状态和当前目标 Agent。收回、取消、改派，或尚未形成有效事项，会阻止制卡。接入若确已给两位 Agent 分别指派任务，同一张申请允许两者各按职责办理。
- 办理人由管理员从现有获准的业务办理人和会话名单登记，使用实际网关提供的渠道、会话类型、会话及发起者标识。一个群内能发起办理的每个操作者均单独登记。工作群成员身份、昵称或申请人姓名都不能替代办理授权。
- 管理员在受保护目录为两个网关分别生成凭据，登记实际网关 UID、后台 UID 与凭据文本的 SHA-256。四老师的目标取自现有批准的运营范围。岸岸各项
  `send_targets`
  必须为空。两份凭据使用不同摘要。各网关私有挂载和模型工具隔离须由实际运行端核对。

每个 Profile 的私有 `subjects.json` 仅包含 `peer_uid`、`server_uid`、`token_sha256` 和
`operators`。操作者格式见[授权示例](profile-setup.md)。管理员核对实际业务身份后从固定发布执行以下预检；省略输出目录只验证输入。加上输出目录时，渲染器原子生成该 Profile 的
`grant.json` 和 `gateway.conf`。已有目录将被保留。

```sh
python3 -B "$release/skills/resident-welcome-card/render_profile.py" \
  --profile silaoshi --subjects "$private/silaoshi/subjects.json" --output-dir "$stage/silaoshi"
python3 -B "$release/skills/resident-welcome-card/render_profile.py" \
  --profile anan --subjects "$private/anan/subjects.json" --output-dir "$stage/anan"
```

## 经目标 Runner 安装与验证

1. 走常规不可变发布，记录源提交、Sidecar、部署归档及实际发布摘要。先对解包的工具执行正式 Hermes 注册表验收。记录原发布、两网关的配置/挂载、目标用户服务 drop-in 和现有工具清单。
2. 首装需要目标 Runner 的固定、已审安装动作。它应在同一版本准备服务专用账户、受保护的后台配置及凭据挂载、数据库接入和 systemd 服务。两个 Profile 分别挂入固定发布的插件，把本插件加入现有
   `plugins.enabled` 及允许工具组。在各自用户服务追加渲染出来的
   `gateway.conf`，启用后台前以原有服务身份验证文件可读和模型工具不可读。保留其他插件、工具和会话配置。
3. 分别把渲染结果的 Profile 条目合入后台私有
   `grants_file`，通过同目录原子替换生效。实际新申请事件入口使用独立的工作流凭据，以
   `application_scope=assigned_work` 和 `assignment_profile=silaoshi`
   继承四老师的原申请职责范围，并单独限定办理目标。
4. 固定目标 `hermes-silaoshi` 对应 `hermes-gateway-silaoshi.service`，`hermes-anan` 对应
   `hermes-gateway-anan.service`。安装动作完成后，按对应目标重载网关，岸岸沿用受控排空。检查两位 Agent 的真实工具表、批准申请及一条未指派给岸岸的申请。核对飞书原行附件及字节摘要；岸岸无发送参数，后台拒绝其发送。

当前 Runner 的普通发布负责交付文件，两个 Profile 目标负责重启。定向首装动作还须加入受审 Runner 及签名请求生产者的固定白名单。生产者、Runner 与回退版本都能识别该动作，且首装授权和私有配置就绪后，才能在目标机执行首装。当前发布清单与制度见
[Runner 说明](../../deploy/runner/README.md)。

发布预览按文件列出影响范围。插件入口和插件清单归两个网关，授权模板各归对应网关。共用的授权与通信代码同时归两个网关和系统服务；后台、制图和申请桥客户端归系统服务。技能登记清单、离线授权渲染器及测试无需重启。首次安装及实际授权仍按上述流程单独办理。
[检查记录](../../docs/reports/2026-11-29-resident-welcome-card-backfill.md)

## 单独撤权与回退

1. 停止受影响 Profile 的新办理。从后台原子移除该 Profile 条目，或收窄其具体操作者和目标，保留另一位的原条目。核对原会话无法再访问被撤范围，另一位继续办理。
2. 须移除工具时，只撤该网关的插件启用项、插件链接和专属 drop-in，从之前记录的固定版本恢复该 Profile 的原配置。通过原 Runner 目标重载后，再检查实际工具表。
3. 整体回退时停新受理、冻结旧执行者，保留账本、飞书已归档成品和未决本地文件，按发布前记录恢复唯一的执行者。已提交、部分发送和回执不明的消息先逐项对账。[业务切换与恢复](cutover.md)
