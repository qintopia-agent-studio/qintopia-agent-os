# 秦托邦传感器 MCP

Hermes 的 `qintopia-sensors` 暴露 `read_environment(area?)` 和
`list_sensor_areas()`。两个工具调用本机 CLI，CLI 通过 Unix
socket 请求共享查询服务。查询服务从涂鸦云读取已登记设备的属性，并按物模型返回数值、单位和北京时间。分别传入「一楼壁炉区」和「烟雾报警器」可查询区域和单台设备。

## Production Boundary

历史工具 `read_environment_history(areas, date, at?)` 经同一个 socket 读取 Agent OS
PostgreSQL，返回北京自然日内的温湿度图、范围、升温和空白。采集脚本 `collect_history.py`
由一个系统定时器运行，单独持有写库身份。[历史采集、发布与回退](history-runbook.md)

历史查询和历史图领取逐次核验发起 Profile 的独立凭据。管理员可单独撤下和恢复二花或四老师的历史授权。实时查询、设备清单和共享采集可独立运行。[Profile 绑定与撤权](history-runbook.md#按-profile-加撤历史查询)

本包接管现行四个程序的源码。设备注册表由 `TUYA_DEVICES_FILE` 指定，服务从 systemd 的
`CREDENTIALS_DIRECTORY` 读取
`tuya.json`。线上 secrets、设备 ID 和云端状态保留在主机。MCP 调用方只能读取清单和状态。单个设备或属性查询失败时，仍保留成功的结果。

## Validation

在仓库根目录运行以下检查。

```sh
python3 -B -m unittest discover -s mcp/qintopia-sensors/tests -v
```

测试使用模拟设备注册表和云端结果。Hermes 回读、实际设备查询与生产切换属于独立的发布验收。

数据库绘图用例固定使用
`tests/fixtures/chart-test.otf`，包含曲线标签、测试区域及坐标所需的字形。它由 Noto Sans
CJK SC Regular 2.004 裁剪并更名为 Qintopia Chart
Test。正式服务使用主机的中文字体。[字体原件][chart-font]、[SIL 开放字体许可证](tests/fixtures/OFL.txt)

[chart-font]:
  https://github.com/notofonts/noto-cjk/blob/523d033d6cb47f4a80c58a35753646f5c3608a78/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf

订阅适配器沿用现有接收器的 `pulsar-client==3.5.0` 和
`pycryptodome==3.23.0`。普通查询和离线规则测试只加载各自需要的依赖。

涂鸦的 `auth1` 使用 Pulsar
Basic 插入的冒号拼出认证 JSON。测试以模拟凭据核对报文、订阅名及连接释放。[涂鸦官方 Python 认证实现](https://github.com/tuya/tuya-pulsar-sdk-python/blob/main/mq_authentication.py)
