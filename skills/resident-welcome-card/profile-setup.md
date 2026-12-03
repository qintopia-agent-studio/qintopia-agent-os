# 欢迎卡工具的独立授权

本包由同一版本的 Hermes 插件和本机办理服务组成。受权网关只连接私有 Unix
socket。申请读取、附件上传及消息发送所用的业务凭据由办理服务持有。安装和生产授权沿用经审阅的发布包及目标清单。

## 启动办理服务

从不可变发布目录启动服务。

```sh
python3 -B skills/resident-welcome-card/welcome_host.py --config /etc/qintopia/welcome-card/host.json
```

包内的 [systemd 服务模板](systemd/qintopia-welcome-card.service) 使用专用账户
`qintopia-welcome-card` 及连接组
`qintopia-welcome-card-clients`。首批安装通过 Runner 的签名动作将已经核验的后台程序和 Sidecar 保存为固定快照，由 systemd 私有只读挂载至
`/opt/qintopia/welcome-card/release`。宿主管理员核对该挂载点已存在或可由 systemd 创建。模板屏蔽宿主
`/home`。服务解释器须配有 Pillow 和中文字体。渠道程序及飞书机器人配置也须能由服务账户从它自己的文件系统视图读取。[首批安装步骤](first-cohort.md)

配置 `socket` 为 `/run/qintopia-welcome-card/service.sock`，`spool_dir` 为
`/var/lib/qintopia-welcome-card/spool`。将获准网关的进程加入连接组。服务管理器在停启时清理并重建运行目录，持久工作目录保留尚待核对的 PNG。

服务管理器创建服务进程拥有的运行目录，仅允许该进程写入。socket 权限为 0660，所属 Unix 组允许网关连接。

服务进程看到的 `/etc/qintopia` 仅包含只读挂载的 `welcome-card`
子目录。管理员在宿主的专用目录原子替换授权文件，进程在下次请求时读取新文件。配置中的飞书、渲染及渠道依赖路径须在该服务的视图内可访问。[首次安装预检](../../docs/reports/2026-12-02-welcome-card-config-mount.md)

配置、授权及凭据通过受保护的根目录或服务账户私有目录交付。文件权限为 0600 或 0400，各级路径不得经过软链接。将后台数据库和飞书身份与网关的文件工具、终端及子进程隔离。

主机配置包含以下字段。

| 字段                                   | 管理员配置                                                                                                                                                                                                                               |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `socket`、`grants_file`                | 服务自己的 Unix socket 绝对路径和在线授权文件绝对路径                                                                                                                                                                                    |
| `sidecar_binary`、`ledger_environment` | 已审发布的 Sidecar 绝对路径及提供给该子进程的独立环境对象。按账本契约配置 `QINTOPIA_WELCOME_SHARED_ENABLE`、`QINTOPIA_WELCOME_DATABASE_URL`、`QINTOPIA_WELCOME_TENANT`、`QINTOPIA_WELCOME_RESOURCE_ALIAS`、`QINTOPIA_WELCOME_BINDING_ID` |
| `spool_dir`、`template_version`        | 后台私有 0700 临时目录的绝对路径和与所选渲染包绑定的模板版本                                                                                                                                                                             |
| `adapters`                             | 飞书、渲染和渠道适配器的后台专属配置。[渠道配置说明](cutover.md)                                                                                                                                                                         |

## 给一个 Profile 开通

首批四老师与岸岸的受管模板、准入资料、发布申请和回退步骤见[首批 Profile 交付](first-cohort.md)。

1. 管理员为该 Profile 单独生成 32 个随机字节，用 64 位小写十六进制文本保存到该网关的私有凭据文件。以去掉末尾换行的文本计算 SHA-256，把摘要登记在后台。每个 Profile 使用不同的随机凭据。
2. 从校验过摘要的 deploy bundle 安装。将该 Profile 的
   `$HERMES_HOME/plugins/resident-welcome-card` 链接到固定发布目录中的
   `skills/resident-welcome-card`。把 `resident-welcome-card` 添加到该 Profile 的
   `config.yaml` 现有 `plugins.enabled` 列表，保留其他插件，并允许工具组
   `qintopia_welcome_card`。设置
   `QINTOPIA_WELCOME_CARD_TOOL_ENABLE=1`、`QINTOPIA_WELCOME_CARD_SOCKET`、`QINTOPIA_WELCOME_CARD_SERVER_UID`
   和 `QINTOPIA_WELCOME_CARD_CREDENTIAL_FILE`。最后一个值仅为私有凭据文件的绝对路径。
3. 管理员在后台授权文件中登记网关进程的 Unix
   UID、凭据摘要和能办理的会话。后台同时核对 Profile、进程身份、当前会话中的发起者、申请和目标。网关依据 Hermes 当前任务绑定的 WeCom 或 QiWe 会话构造身份。

把凭据挂载到相应网关进程的私有环境。使用独立 Unix 身份或工具沙箱，让每个 Agent 的文件工具、终端和子进程均无法读取任何网关的凭据，包括其所属网关。验收时用这些工具核对隔离，再开通业务授权。

下面的授权结构使用模拟身份、申请和占位摘要。实际申请编号限本服务固定的飞书表；一个申请中的住客/住宿资格及素材许可仍要由业务服务核实。

```json
{
  "profiles": {
    "silaoshi": {
      "application_scope": "assigned_work",
      "delivery": "conditional",
      "peer_uid": 10001,
      "token_sha256": "<四老师专用凭据文本的 SHA-256>",
      "operators": [
        {
          "platform": "wecom",
          "chat_type": "direct",
          "chat_id": "test-conversation",
          "sender_id": "test-staff",
          "applications": ["recExampleABC"],
          "manual_delivery": "operations",
          "send_targets": ["员工工作群"]
        }
      ]
    }
  }
}
```

`applications` 列出允许办理的记录。管理员显式填写 `["*"]`
可办理本业务绑定中当前指派给该 Profile 的全部有效事项。`send_targets`
列出已审登记的业务目标；空数组只允许制卡。群办理须另登记
`chat_type: "group"`、具体群及发起人。给第二位 Agent 添加自己的 Profile 条目、凭据和范围。

独立工作流使用自己的调用身份记账。设置 `application_scope=assigned_work` 和
`assignment_profile=silaoshi`
时，后台以四老师为指派人，在写入事务内再次核对当前事项。若读取飞书期间申请已改派，原委托不能创建或推进制卡工作项。其他 Profile 若采用
`registered_applications`，管理员须登记具体申请编号。首批人选四老师与岸岸各自使用本人指派的事项。

## 从发布包验证调用

发布包可先在隔离环境验收。把 `verify_root` 指向解包后的 `payload`，把 `hermes_core`
指向已安装其运行依赖的官方核心检出。以下检查使用临时 Profile、模拟申请和本机 socket，通过正式工具注册表办理一次制卡。

```sh
for profile in silaoshi anan; do
  python3 -B "$verify_root/skills/resident-welcome-card/tests/official_hermes_smoke.py" \
    --core-dir "$hermes_core" --release-root "$verify_root" --profile "$profile" || exit 1
done
```

## 撤下和恢复

保留文件私密权限，在同一目录生成完整新配置再原子替换
`grants_file`。删除一个 Profile 条目即可立即撤下其制卡和发送权限。只移除某人的指定
`send_targets`
项，则保留其制卡和其他已登记目标的权限。旧会话下一次办理、准备发送和实际交付前都会读取当前绑定。

## 单条投递

大羽的办理人条目和内部渠道目标均填写
`manual_delivery: operations`。小客服的办理人条目和原群目标均填写
`manual_delivery: requested_media`，并登记群会话。每个条目只指定本规则的原目标。管理员逐个核对两个 Profile 的真实会话和发送身份。

后台从经过认证的当前消息核对指令。QiWe 使用已认证入站记录。原生企微也可使用同一网关在接收时取得的原文，核对发起者、会话和消息号。指令可用记录 ID、原申请链接或唯一匹配的姓名、花名。

- 大羽可说「请给小林做一张欢迎卡」。获准时，内部群依次收到原申请通知、卡片图和原欢迎语。未同意展示只交付申请通知。
- 小客服可在原群说「请发我小林的照片」或「请发我小林的卡片」。有展示许可并成功核对后，群内只收到指定的一张图。
- 原照片最多 10 MiB，含上限。超出时工具回执提示办理人「原照片超过 10
  MiB，本次已停止发送。」原群的图片、文件和自动说明均为零。
- 回执不明时保留该步并停止后续投递。另一位 Agent 办理时先查同一原群、原申请的回执。已单独配置审核的目标继续核对原审批。

已提交渠道的动作保留原回执继续对账。恢复指定授权后从原申请和事项继续办理。若同时要从 Agent 的工具列表移除该工具，停用该 Profile 的本插件并重载该网关。

## 接续已有申请入口

旧入口须由经验证的申请事件触发，在持久接收并核对事件与申请的对应关系后，用独立的工作流身份调用同一服务：

```sh
python3 -B skills/resident-welcome-card/workflow_client.py \
  --config /etc/qintopia/welcome-card/intake.json \
  --application-ref recExampleABC --event-ref simulated-event
```

受保护的 `intake.json` 固定 `identity`、`source`、`runner`、`socket`、`server_uid` 和
`credential_file`。可按已确认的业务规则设置 `mode` 和
`target`。后台为这个工作流身份分配独立凭据，授权条目用
`platform: "workflow"`、`chat_type: "task"`、`chat_id: source`、`sender_id: runner`。凭据和入口只允许该事件处理器读取。收到不确定回执时先对账，切换须保持同一范围只有一个实际执行者。
