# 温湿度历史上线与验收

本期由一台主机上的一个系统定时器采集。两个 Profile 通过现有只读 socket 查 PostgreSQL，按北京自然日绘图，由提问的网关回传。选择定时器间隔时要把完整回填、重复查询和令牌请求计入涂鸦账户额度。

## 验收记录

### 发布与启用

由已通过代码审阅的 Release 进入现有发布 runner。发布包包含传感器程序、两个 Profile 的共享 Skill、QiWe 媒体适配器和数据库迁移。主机保留现有单一 socket、涂鸦凭据、设备清单和报警订阅。

1. 核对 `readlink -f /home/ubuntu/qintopia-agent-os-releases/current`
   的完整提交与已审 Release。使用现有 Sidecar 的 `migrate` 入口在目标 Agent
   OS 库应用迁移。先检查现有整库备份的范围和恢复点包含
   `qintopia_environment`。如果现有备份按 schema 筛选，将它加入同一备份配置并试恢复。
2. 数据库管理员在同库执行包内
   `deploy/roles.sql`，为两个独立、非 owner 的登录身份分别授予 reader 或 writer 角色。主机在现有传感器 secrets 目录提供 root 私有的
   `history-reader.dsn`、`history-writer.dsn`。用只读身份检查不能 INSERT，用采集身份检查能写观测并提交进度。系统 Python 需有发行版
   `python3-psycopg`、`python3-pil` 和 Noto CJK 字体。可用
   `/usr/bin/python3 -I -c 'import psycopg, PIL'` 检查。
3. 在发布维护窗以 root 执行下方切换。先把旧的两个程序指针和两个 Profile 的 Skill 完整保存在该提交的回退目录。代码和 Skill 按已审包整体安装。原有订阅从独立 event-receiver 路径运行。先核对
   `systemctl cat qintopia-tuya-sensors.service` 的注册表指向
   `/etc/qintopia-tuya-sensors/devices.json`。

```bash
release=$(readlink -e /home/ubuntu/qintopia-agent-os-releases/current)
sha=${release##*/}
[[ "$sha" =~ ^[0-9a-f]{40}$ && "$sha" == "$APPROVED_RELEASE_SHA" ]] || exit 1
base=/opt/qintopia-tuya-sensors
sensor="$release/mcp/qintopia-sensors"
backup="/var/backups/qintopia-sensor-history/$sha"
test ! -e "$base/releases/$sha" || exit 1
test -d "$release/skills/qiwe" && test -f "$release/skills/qiwe/sensor_history_reply.py" || exit 1
/usr/bin/python3 -I -c 'import psycopg, PIL'
test -r /etc/qintopia-tuya-sensors/secrets/history-reader.dsn
test -r /etc/qintopia-tuya-sensors/secrets/history-writer.dsn
install -d -m 0700 /var/backups/qintopia-sensor-history
mkdir -m 0700 "$backup" || exit 1
readlink "$base/current" > "$backup/query.previous"
readlink "$base/mcp/current" > "$backup/mcp.previous"
for p in erhua silaoshi; do
  target="/home/ubuntu/.hermes/profiles/$p/skills/qintopia-tuya-sensors"
  cp -a "$target" "$backup/$p.skill"
done
for f in /etc/systemd/system/qintopia-sensor-history.{service,timer} \
    /etc/systemd/system/qintopia-tuya-sensors.service.d/history-reader.conf; do
  if test -e "$f" || test -L "$f"; then cp -a "$f" "$backup/${f##*/}"; fi
done
cp -a "$sensor" "$base/releases/$sha"
test -x "$base/releases/$sha/client.py"
diff -qr "$sensor" "$base/releases/$sha"
for target in "$base/current" "$base/mcp/current"; do
  ln -s "$base/releases/$sha" "$target.$sha" && mv -Tf "$target.$sha" "$target"
done
for p in erhua silaoshi; do
  profile="/home/ubuntu/.hermes/profiles/$p"
  target="$profile/skills/qintopia-tuya-sensors"
  mv -T "$target" "$profile/.sensor-skill-before-$sha"
  ln -s "$release/skills/qintopia-tuya-sensors" "$target"
done
install -d /etc/systemd/system/qintopia-tuya-sensors.service.d
ln -sfn "$base/current/deploy/history-reader.conf" /etc/systemd/system/qintopia-tuya-sensors.service.d/history-reader.conf
for suffix in service timer; do
  ln -sfn "$base/current/deploy/qintopia-sensor-history.$suffix" "/etc/systemd/system/qintopia-sensor-history.$suffix"
done
systemctl daemon-reload
systemctl restart qintopia-tuya-sensors.service
systemctl start qintopia-sensor-history.service
```

脚本段在 `bash -euo pipefail`
下执行；同 SHA 已有回退目录时先核对进度和指针。先运行一次采集核对 API 额度与首轮窗口，再在获准启用后执行
`systemctl enable --now qintopia-sensor-history.timer`。默认每 15 分钟，重叠 15 分钟，单窗最长 6 小时，初次最多追溯 7 天；按实际账户范围通过服务的
`--retention-days` 配置。定时频率通过 timer drop-in 重置 `OnCalendar=`
后填写新日历表达式。用 `systemctl cat qintopia-sensor-history.timer` 记录当期实配。查
`journalctl -u qintopia-sensor-history.service -o cat`
获取各设备完成边界、上报条数和错误码，用
`systemctl list-timers qintopia-sensor-history.timer` 核对下一次触发。数据库内用
`progress.next_ms` 和 `observations.reported_ms` 区分运行成功与有新上报。

涂鸦可能在成功的首次请求中仅返回
`{"hasMore": false}`，表示该云端窗口没有记录。11 月 30 日现场以包含已知上报的宽窗完整翻页，确认窄窗内为零条。采集器对此类空首页仅写覆盖和进度。带后续游标的缺表响应、有下一页却缺少日志，或与总数矛盾的响应，仍须保留失败断点。
[涂鸦状态上报日志接口](https://developer.tuya.com/cn/docs/cloud/269c6a6b6b?id=Kduvi4xnjhav2)

已发布的 `v0.3.13` 遇到上述空首页会记录
`invalid_page`。可先只读复核失败窗口，再用同一已审采集器和原采集身份临时扩大
`--overlap-minutes`，使查询包含该设备最近一次已知上报。重跑后核对旧点去重、设备断点和
`sync_failures`。常规定时任务仍按原间隔运行。

### 原会话交付

历史结果的 `area` 保留登记名，`display_area`
是回复与图标题使用的正式名称。“3楼活动区”“晴窗”和“三楼晴窗山房”查同一测点。历史记录、缺口和采集断点继续按原登记读取。

二花的私聊分两步完成。只读 MCP 先生成曲线。提问者要求回图时，二花将本轮的 `chart_id`
交给 QiWe 的
`qiwe_reply_sensor_history_chart`。原网关领取对应图片并回到发起查询的私聊。投递工具只接受已在本轮查到的图片编号。进入最终发送前失败，返回未发送。一旦发起最终请求，仅在 QiWe 返回
`code=0` 且 `isSendSuccess=1`
时确认。其他响应和超时均为送达未确认，保留原记录，禁止自动重发。

四老师的 Hermes 企微支持原生
`send_image_file`。二花的插件使用同一网关的图片分派；发图前再次按内容摘要从只读 socket 领取刚生成的 JPEG（缓存 30 分钟）。沿用 QiWe 的临时文件、受限主机字节回读、异步 CDN 上传和认证回调，最终只用实际入站事件的会话。每次投递在本机状态目录先记名额，再核对平台确认。超时或回执不明保留名额。参考
[QiWe 媒体协议](../../skills/qiwe/docs/architecture.md)。

二花使用现有 HTTPS
QiWe 接口、启用认证的 webhook 和已获准的私聊联系人。在现有受保护的 Profile 环境按发布范围设置
`QIWE_SENSOR_HISTORY_REPLIES=private` 和
`QIWE_SENSOR_HISTORY_MEDIA_HOSTS`（已审临时存储域名的精确清单）。需在群内应答时，`QIWE_SENSOR_HISTORY_REPLY_GROUPS`
只填获准原群，同时使用已有的 `QIWE_SENSOR_HISTORY_REPLIES=1` 模式。仅原私聊验收使用
`private` 并留空群名单；该模式即便残留群名单也拒绝群回图，旧版 `v0.3.13`
将此值视为关闭。按 runner 的 Profile 重启步骤让两个网关加载新的 MCP 与 Skill。回读两个 Profile 的工具清单和
`history` 查询，最后由提问者在两个实际会话打开图。

QiWe 临时文件上传沿用已配置的 HTTPS
`/qiwe/api/qw/doApi`。使用不含业务信息的小图预检时，以 multipart 发送
`method=/cloud/cloudUpload`、设备标识和文件。核对返回成功码、实际 HTTPS 域名和该文件的字节。此步无需向任何会话投递。旧版
`doFileApi`
返回 404 时，使用带路径回归用例的修复版本。[QiWe 官方文件上传协议](https://doc.qiweapi.com/api-344613899)

### 按 Profile 加撤历史查询

授权项为
`read_environment_history`，覆盖读库和领取待发送历史图。管理员为每个获准 Profile 单独生成 32 字节随机数，以 64 位小写十六进制文本存入其私有凭据。

从静态配置或命令行只传凭据文件路径。在运行 Hermes 网关及其 stdio MCP 的受保护环境中将
`QINTOPIA_SENSOR_HISTORY_TOKEN_FILE`
指向该 Profile 的凭据。使用 systemd 的服务也可通过本服务的
`LoadCredential=sensor-history-token:…`
注入，确保 MCP 子进程得到该凭据文件路径。若两个网关使用同一个 Unix 用户，验收时还要核对每个进程只能读取分配给自己的凭据。二花的网关使用同一绑定领取附件。

在共用 Unix 账号且凭据目录无法隔离的 Linux 主机上，可以为两位各设一个系统组。各自的凭据由 root 和专属组以 0440 持有，共用账号不加入这两个组。

通过 Hermes 的 MCP 配置，让该服务的子进程以原有非 root 用户和本角色的组执行，显式设置本 Profile 的
`HERMES_HOME` 和凭据文件路径。用 `setpriv --no-new-privs`
约束子进程。预检需包含另一个角色和普通进程均不能读取该文件。

二花若采用这种配置，在现有 Profile 设置
`QIWE_SENSOR_HISTORY_GROUP_READER=1`。领取附件时只运行固定的本机传感器 `chart`
命令，使用调用进程原有的非 root UID、`qt-history-erhua` 组及
`/etc/qintopia-tuya-sensors/history-profile-credentials/erhua.token`。需要主机已经允许该用户执行这次非交互组切换；组切换失败时终止发图。普通的服务私有凭据配置沿用原来直接调用客户端的方式。

管理员在 `/etc/qintopia-tuya-sensors/history-tool-grants.json`
中保存 Profile 名到其凭据文本 SHA-256 的 JSON 对象。计算摘要时去掉首尾换行。该文件由管理员写、查询服务读，凭据原文只交付给对应的调用进程。隔离环境可在查询服务设置
`QINTOPIA_SENSOR_HISTORY_GRANTS_FILE`
指向各自的验收文件。用同目录临时文件完成原子替换。每次申请历史曲线或领取历史图都会重新核对当前绑定。撤下一人时删除对应项，恢复时重新加入。实时工具和采集任务各走原有入口。

分别以两个 Profile 查同一天，撤下二花后在原工具入口核对
`history_not_authorized`、二花的实时值、四老师的曲线及下一轮采集进度，再恢复二花并核对曲线摘要。正式 Profile 的文件权限与进程凭据隔离由其托管环境落实。

首次配置一个 Profile 时，在该 Profile 的私有凭据目录生成新文件，并计算供管理员登记的摘要。下面两行中的
`profile_credential` 是本次新凭据的绝对路径。输出只包含摘要和文件名。

```bash
(set -euo pipefail; set -C; umask 077; openssl rand -hex 32 | tr -d '\n' > "$profile_credential")
sha256sum "$profile_credential"
```

### 导入、对账与恢复

按实际留存期先取云端。导出核对使用
`acceptance_export.py <csv> --bindings <现场映射.json>`。映射为导出区域名到历史登记 ID，按登记版本、归属时间及可用云端重叠记录核实。仅云端不足时使用采集身份加
`--apply`，随后以查询身份重新核对。工具固定日期、设备映射、文件摘要和四组条数。需要补点的设备必须已有覆盖当天的完整云端分页或过期边界，尚未采全时会报
`cloud_window_unchecked`。出现额外点、已知值冲突或历史归属不唯一时停止。补入来源带导出 SHA；导出补齐原云端记录的温标时保留两种来源。导入不改设备采集进度。设备换区前在清单给出按时间排序的
`history_areas` 项，每项含 `from_ms`、`area`，含最初归属。

在隔离环境对整库执行 `pg_dump -Fc`，用 `pg_restore --exit-on-error`
恢复到新库。跨集群时先按原角色清单建立无密码外泄的登录与组角色，保留备份中的 schema、表和列级授权。以恢复库的只读身份在无云端凭据时重复查询、逐点核对和图像摘要对比。相同渲染器与字体下图像摘要应一致。

### 停用与回退

先执行 `systemctl disable --now qintopia-sensor-history.timer` 和
`systemctl stop qintopia-sensor-history.service`。撤回二花的历史发图开关。在原维护窗取相同的
`backup`，逐项核对指针仍属于待回退版本，用下方步骤退回。保留数据库、既有备份、投递名额及回退目录。

```bash
for pair in "current:query" "mcp/current:mcp"; do
  target="$base/${pair%:*}"
  previous=$(cat "$backup/${pair#*:}.previous")
  if test "$(readlink "$target")" = "$previous"; then continue; fi
  test "$(readlink "$target")" = "$base/releases/$sha" || exit 1
  ln -sfn "$previous" "$target.restore" && mv -Tf "$target.restore" "$target"
done
for p in erhua silaoshi; do
  profile="/home/ubuntu/.hermes/profiles/$p"
  target="$profile/skills/qintopia-tuya-sensors"
  previous="$profile/.sensor-skill-before-$sha"
  if test -e "$previous" || test -L "$previous"; then
    if test -e "$target" || test -L "$target"; then
      test "$(readlink "$target")" = "$release/skills/qintopia-tuya-sensors" || exit 1
      mv -T "$target" "$profile/.sensor-skill-retired-$sha"
    fi
    mv -T "$previous" "$target"
  fi
done
for f in /etc/systemd/system/qintopia-sensor-history.{service,timer} \
    /etc/systemd/system/qintopia-tuya-sensors.service.d/history-reader.conf; do
  old="$backup/${f##*/}"
  if test -L "$f" && test "$(readlink "$f")" = "$base/current/deploy/${f##*/}"; then
    mv -T "$f" "$old.retired"
  fi
  if ! test -e "$f" && ! test -L "$f" && { test -e "$old" || test -L "$old"; }; then
    cp -a "$old" "$f"
  fi
done
systemctl daemon-reload
systemctl restart qintopia-tuya-sensors.service
```

再按 Profile 发布步骤重载原 MCP/Skill，核对两个区域的即时读数和原查询工具。再次启用从数据库中的设备进度续采。

### 人工验收

本地使用 Python 3.12、Pillow、psycopg 3 和隔离 PostgreSQL。在已迁移的测试库设置
`SENSOR_HISTORY_TEST_DSN`，运行传感器测试目录。QiWe 模拟回调的子进程测试使用可执行路径无空格的 Python 解释器。

Linux 业务测试的现有安装步骤通过共享依赖清单引用传感器包的
`requirements.txt`，使用与本地逐点验证相同的 psycopg 和 Pillow 版本。

设备中途换区时，以已登记的生效时刻裁剪曲线与采集覆盖，标出该设备尚未或已不再属于该区的时段。窗口失败日志中的
`start_ms`、`end_ms` 标明失败区间，`remaining_until_ms`
标明该周期排在其后、尚待采集的上界。下次从断点重试。

二花交付图像时，对每次上传在 JPEG 中加入随机注释，像素和坐标保持一致。回执须通过当前 QiWe 私密入口鉴权，属于纯平台上传事件，并与这次实际上传字节的校验值、长度和请求号相符。

若本机总检停在 `COS simulation must start`，分别计时回环 `bind/listen` 和 Python
`socket.getfqdn("127.0.0.1")`，独立运行
`node tools/deploy/test-deploy-runner-poller.mjs`，并核对 Linux CI 的同项结果。

先验收测试数据库，再分别登记正式数据库、连续定时周期、二花 QiWe 原会话和四老师企微原会话。真实 CSV 和图片保存在 Git 之外。

发布后由用户在两个入口分别发送「给我看 2026 年 11 月 28 日一楼壁炉区和三楼活动区的温度、湿度曲线，标出明显升温和没有新上报的时段」。二花再查一楼 05:00，四老师再查昨天。
