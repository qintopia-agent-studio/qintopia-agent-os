# 二花普通微信私聊管理数据设计

2026-12-26 · `202612260001_agent_management.sql` · Agent
OS 人员与协作服务 · 高风险身份与授权边界。使用[本人申请、委派和查询契约](../../../../skills/person-foundation/README.md#二花私聊管理)。

## 数据和边界

- `agent_management_requests`
  关联已认证的当前消息、个人网关、来源账号版本、接收端摘要、核验人和独立证据引用。主管理员另关联现有有效任职。撤销或换绑必须重新核实，不按昵称或以旧业务管理员自动建权。
- `agent_management_grants`
  的授予人和接受人均引用本租户已核验申请，范围绑定到现有群绑定及其版本。受委派者仅能操作明列动作，不能向下委派。每次使用检查人员、来源、主管理员任职、群和授权的当前状态。撤人不修改群任务。
- `agent_management_proposals`
  保存发起消息、当前入口、受控引用和规范化动作、摘要、过期时间、一次性凭据摘要及操作结果。确认前后以同一个租户行锁串行化，参与者版本和目标变动使预览失效。申请时可无 Person，已绑定的正式执行另复用
  `collaboration_commands`。不复制私聊、凭据或原始群号到这些表。
- 原始证据来自已认证 QiWe 回调，`QINTOPIA_ERHUA_MANAGEMENT_SOURCE_SHA256`
  是受控部署端核准的
  `guid`、换行符和二花登录账号组成的 UTF-8 字节的 SHA-256 小写十六进制摘要。它只限定来源，不替代 webhook 身份认证、受保护的 NATS 主题或 broker 客户端认证。凭据和真实匹配值不入库文档。

## 验证和回退

在自有一次性 `qintopia_test` 运行 SQLx 迁移和 `postgres-integration-tests` 的
`agent_management`
用例，再运行原有 Sidecar 及 QiWe 检查。区分本机模拟、生产部署与真实微信验收。迁移只添加空表、索引和 schema 日志，不启用入口，不修改已有人员、任职、群配置或发布许可。回退先关闭新入口并停止在途确认，保留数据和历史记录。不对现有业务表做破坏性回退。

## 接入与核验手册

1. 二花 Profile 和人员 broker 需同时显式启用私聊管理，列出实际挂载的工具短名。完整模拟集合为
   `management_query,management_request,management_prepare`。仅查询可单独挂载。保持原有 broker 身份校验和受控套接字，其他 Profile 无此权限。
2. QiWe 使用 `QIWE_GUID`、`QIWE_BOT_USER_ID` 核对接收端。需启用 webhook 认证及
   `QIWE_NATS_CAPTURE_ENABLED`，通过 `QIWE_NATS_AUTH_FILE` 访问受保护主题。只在 NATS
   ACL 已核实后使用
   `QINTOPIA_SIDECAR_TRUST_AUTHENTICATED_RAW_SUBJECT`。归档写入的租户必须与受信人员服务租户相同。账号或网关版本改变后重新核验。
3. 受控操作员在既有 `configure-foundation-production`
   入口办理。沿用登记在册的员工身份和管理许可，不依赖 WeCom Gateway 进程。操作员的
   `QINTOPIA_FOUNDATION_ADMIN_GATEWAY_ID` 和 `QINTOPIA_FOUNDATION_ADMIN_SENDER_ID`
   与二花个人通道的 `QINTOPIA_FOUNDATION_GATEWAY_ID`
   分开。无满足条件的操作员或有效任职时停止办理，不允许通过模型补齐。
4. 从 `--status` 的人员和任职关系核对 `person`、`relations[].appointment` 和当前
   `version`。操作员需有覆盖目标范围的人员身份核验及二花社区服务指定权。独立核验后，在受控标准输入提供下列结构的命令做预览。只有核对无误且取得实际操作授权，才以相同命令加
   `--apply`，再回读。示意字段不能直接执行。

```json
{
  "area": "agent_management",
  "command": {
    "operation_id": "<本次操作的唯一引用>",
    "expected_version": 0,
    "request": "<本人确认的申请引用>",
    "verification_ref": "<独立核验记录引用>",
    "person": "<既有人员引用>",
    "appointment": "<覆盖二花范围的有效任职引用>",
    "revoke": false
  }
}
```

同事身份核验时 `appointment` 为
`null`，由主管理员另行委派。撤销该入口时使用新的操作引用、最新版本和核验依据，`revoke`
为 `true`，`person` 与 `appointment` 均为
`null`。同时撤回该申请发出或收到的管理委派，保留独立的人员关系和其他业务。回执不明只核对原操作，不能换号重试。

## 可重复的隔离验证

先按[Sidecar 指引](../../../sidecar/AGENTS.md)设置一次性本机测试库、测试开关及 Python 环境。下列命令从仓库根目录执行。

最后一项使用实际工具注册、临时套接字和数据库，模拟模型、Hermes 会话和 NATS 传输。渠道写入默认使用
`qintopia`，用例仅将新建的模拟消息放入本次独立测试租户。

```bash
python3 -m unittest discover -s skills/person-foundation/tests -v
pnpm test:qiwe
RUST_MIN_STACK=33554432 cargo test --manifest-path runtime/sidecar/Cargo.toml \
  --features postgres-integration-tests person_collaboration::store::agent_management \
  -- --ignored --test-threads=1
```
