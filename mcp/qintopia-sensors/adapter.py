"""Expose the host's registered sensor readings to Hermes over stdio."""
import json
import subprocess
import base64
import hashlib
import os
import tempfile
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations


server = MCPServer("qintopia-sensors", log_level="WARNING")
SENSOR_CLI = "/usr/local/bin/qintopia-sensors"
read_only = ToolAnnotations.model_validate({"readOnlyHint": True, "destructiveHint": False,
                                            "idempotentHint": True, "openWorldHint": False})


def query(*arguments):
    try:
        process = subprocess.run([SENSOR_CLI, *arguments],
                                 capture_output=True, text=True, timeout=95)
        result = json.loads(process.stdout)
        if isinstance(result, dict) and isinstance(result.get("ok"), bool):
            return result
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    return {"ok": False, "error": "腾讯云本机的传感器读取服务暂不可用。"}


@server.tool(annotations=read_only)
def read_environment(area: str | None = None) -> dict:
    """查询秦托邦区域温湿度、烟雾和一氧化碳状态及各自上报时间。area 可填区域或设备名称，省略则查询全部。"""
    if area is None:
        return query("read", "--all")
    if not area.strip() or len(area) > 128:
        return {"ok": False, "error": "请填写已登记的区域或设备名称，或省略 area 查询全部。"}
    return query("read", "--", area.strip())


@server.tool(annotations=read_only)
def list_sensor_areas() -> dict:
    """列出秦托邦已登记的传感器名称与区域，供查询新地点时使用。"""
    return query("list")


@server.tool(annotations=read_only)
def read_environment_history(areas: list[str], date: str, at: str | None = None) -> dict:
    """按北京日期（YYYY-MM-DD 或「昨天」）读取区域温湿度、缺口和实测升温。at 可指定 HH:mm。返回原会话附件指令。"""
    if not 1 <= len(areas) <= 4 or any(not a.strip() or len(a) > 128 for a in areas):
        return {"ok": False, "error": "请选择一至四个已登记区域。"}
    result = query("history", "--date="+date, *(["--at="+at] if at is not None else []), "--", *areas)
    if not result.get("ok"):
        return result
    try:
        data = base64.b64decode(result.pop("chart_jpeg"), validate=True)
        if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
            raise ValueError
        home = Path(os.getenv("HERMES_HOME") or Path.home()/".hermes")
        cache = home/"cache"/"images"/"sensor-history"
        cache.mkdir(parents=True, exist_ok=True, mode=0o700)
        result["chart_id"] = hashlib.sha256(data).hexdigest()
        target = cache/(result["chart_id"]+".jpg")
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
            f.write(data)
        os.replace(f.name,target)
        result["reply_media"] = "MEDIA:"+str(target)
        return result
    except (OSError, KeyError, ValueError):
        return {"ok":False, "error":"历史图表附件生成失败，请稍后重新查询。"}


if __name__ == "__main__":
    server.run(transport="stdio")
