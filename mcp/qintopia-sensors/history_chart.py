"""Plot measurements at their independent report times without interpolation over gaps."""

import io
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from history_store import CODES
from sensors import display_area

COLORS = ("#ad4b24", "#16716c")
GAPS = {
    "no_report": "#e2e7e9",
    "pending": "#f8e8cb",
    "expired": "#e7dfed",
    "unassigned": "#d9e9e1",
}


def font(size):
    for filename in (
        os.getenv("SENSOR_HISTORY_FONT"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ):
        if filename and Path(filename).is_file():
            return ImageFont.truetype(filename, size)
    raise ValueError("missing_chinese_chart_font")


def render(day, start, end, series):
    canvas = Image.new("RGB", (1380, 192 + 309 * len(series)), "#fafaf7")
    draw = ImageDraw.Draw(canvas)
    heading, sub, tick = font(36), font(24), font(19)
    draw.text((42, 22), f"分区温湿度   /   {day}", font=heading, fill="#1f3937")
    draw.text(
        (44, 83),
        "北京时间  ·  各点为实际设备上报  ·  相隔超过 30 分钟断线",
        font=sub,
        fill="#53635f",
    )
    legend = [
        ("no_report", "无新上报"),
        ("pending", "尚未同步"),
        ("expired", "云端已过期"),
    ]
    if any(
        span["status"] == "unassigned"
        for summary, _ in series
        for span in summary["coverage"]
    ):
        legend.append(("unassigned", "设备未在此区"))
    for i, (kind, label) in enumerate(legend):
        x = 47 + i * 185
        draw.rectangle((x, 144, x + 23, 161), fill=GAPS[kind], outline="#9caaa5")
        draw.text((x + 32, 133), label, font=tick, fill="#394744")
    limits = {}
    for code in CODES:
        values = [
            v
            for _, plots in series
            for run in plots.get(code, ([], []))[0]
            for _, v in run
        ]
        if values:
            step = max(1, math.ceil((max(values) - min(values)) / 4))
            low = math.floor(min(values) / step) * step
            high = max(low + step, math.ceil(max(values) / step) * step)
        else:
            low, high = (0, 1)
        limits[code] = (low, high)
    titles = [display_area(summary["area"]) for summary, _ in series]
    for idx, (summary, plots) in enumerate(series):
        y = 178 + idx * 309
        title = titles[idx]
        if titles.count(title) > 1:
            title += "   /   " + summary["device"]
        draw.text((42, y), title, font=sub, fill="#233f3b")
        for j, (code, label) in enumerate(zip(CODES, ("温度  ℃", "相对湿度  %"))):
            x = 105 + j * 670
            top, bottom = y + 90, y + 247
            width = 563
            low, high = limits[code]
            xpos = lambda ms: x + round((ms - start) * width / (end - start))
            ypos = lambda v: bottom - round((v - low) * (bottom - top) / (high - low))
            rise = summary["metrics"].get(code, {}).get("largest_rise_within_one_hour")
            draw.text((x, y + 42), label, font=tick, fill=COLORS[j])
            if rise:
                first, last = rise["from"], rise["to"]
                detail = (
                    f"一小时内最大升幅   {first['time'][11:16]}  {first['value']:g} → "
                    f"{last['time'][11:16]}  {last['value']:g} ℃"
                )
                draw.text((x + 102, y + 42), detail, font=tick, fill=COLORS[j])
            runs, gaps = plots.get(code, ([], [(start, end, "pending")]))
            draw.rectangle((x, top, x + width, bottom), fill="white")
            for a, b, status in gaps:
                draw.rectangle((xpos(a), top, xpos(b), bottom), fill=GAPS[status])
            for v in (low, (low + high) / 2, high):
                level = ypos(v)
                draw.line((x, level, x + width, level), fill="#c9d2ce")
                draw.text(
                    (x - 8, level), f"{v:g}", font=tick, fill="#4e5e58", anchor="rm"
                )
            for h in (0, 6, 12, 18, 24):
                xx = x + width * h // 24
                draw.text(
                    (xx, bottom + 8),
                    f"{h:02}:00",
                    font=tick,
                    fill="#4e5e58",
                    anchor="mt",
                )
            for run in runs:
                points = [(xpos(t), ypos(v)) for t, v in run]
                if len(points) > 1:
                    draw.line(points, fill=COLORS[j], width=3)
                else:
                    px, py = points[0]
                    draw.ellipse((px - 2, py - 2, px + 2, py + 2), fill=COLORS[j])
            if not runs:
                draw.text(
                    (x + width // 2, (top + bottom) // 2),
                    "无可绘制读数",
                    font=sub,
                    fill="#53635f",
                    anchor="mm",
                )
            if rise:
                from datetime import datetime

                for reading in (first, last):
                    xx = xpos(
                        round(
                            datetime.fromisoformat(reading["time"]).timestamp() * 1000
                        )
                    )
                    yy = ypos(reading["value"])
                    draw.ellipse(
                        (xx - 5, yy - 5, xx + 5, yy + 5),
                        fill="white",
                        outline=COLORS[j],
                        width=3,
                    )
    result = io.BytesIO()
    canvas.save(result, format="JPEG", quality=88, subsampling=0)
    return result.getvalue()
