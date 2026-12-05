"""
生成应用图标 `assets/app.ico`。

设计（深色底 + 方向盘 + 遥测曲线）
----------------------------------
- 底色用界面的 `C["bg"]`/`panel` 深色渐变，与应用风格一致
- 方向盘：外圈 + 三根辐条，用 `C["accent"]` 青色描边（界面主色）
- 曲线：底部的速度曲线，用 `C["gas"]` 绿色到 `C["speed"]` 紫色的渐变填充
  象征遥测数据

为什么要多尺寸：Windows 会按场景取不同尺寸（任务栏 32、资源管理器 16/48、
大图标 256）。只放一个 256 的话，小尺寸会被直接缩放得发糊。
`.ico` 里塞 7 个尺寸，让系统自己挑。

生成后 `ac_telemetry.spec` 的 `icon=` 指向它。
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "assets" / "app.ico"

# 与 ui/theme.py 的 C{} 保持一致
BG = (20, 22, 26)            # #14161a
PANEL = (28, 31, 38)         # #1c1f26
ACCENT = (79, 195, 247)      # #4fc3f7 青
GAS = (76, 175, 80)          # #4caf50 绿
SPEED = (167, 139, 250)      # #a78bfa 紫
GRID = (42, 47, 58)          # #2a2f3a

SIZE = 1024                  # 先画大图再降采样，边缘更干净
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_bg(img: Image.Image) -> None:
    """圆角深色底板 + 顶部轻微提亮，做出"玻璃"感。"""
    d = ImageDraw.Draw(img)
    r = int(SIZE * 0.16)
    # 竖向渐变：上亮下暗
    for y in range(SIZE):
        t = y / SIZE
        col = lerp(PANEL, BG, min(1.0, t * 1.35))
        d.line([(0, y), (SIZE, y)], fill=col)
    # 圆角遮罩
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, SIZE - 1, SIZE - 1], radius=r, fill=255)
    img.putalpha(mask)


def draw_grid(img: Image.Image) -> None:
    """淡网格，暗示"遥测坐标纸"。"""
    d = ImageDraw.Draw(img)
    step = SIZE // 8
    for i in range(1, 8):
        x = i * step
        d.line([(x, 0), (x, SIZE)], fill=GRID, width=max(1, SIZE // 340))
        d.line([(0, x), (SIZE, x)], fill=GRID, width=max(1, SIZE // 340))


def draw_curve(img: Image.Image) -> None:
    """
    底部速度曲线（填充到基线）。

    形状模拟一圈的速度剖面：直道拉高、弯道压低。
    用参数方程造一条有起伏的曲线，不用手写死点。

    **范围要避开方向盘**：方向盘占画面上部（圆心 0.40R，半径 0.245），
    曲线峰值不能高过 0.30R 太多，否则会糊成一团。
    """
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    base_y = int(SIZE * 0.84)          # 基线（留出底部圆角）
    peak_y = int(SIZE * 0.545)         # 曲线最高点，正好在方向盘下沿附近
    x0, x1 = int(SIZE * 0.08), int(SIZE * 0.92)
    n = 240

    pts = []
    for i in range(n + 1):
        u = i / n                          # 0..1
        x = x0 + (x1 - x0) * u
        # 三个正弦叠加，形成"长直道 + 两处弯"的起伏
        v = (0.55
             + 0.28 * math.sin(u * math.pi * 2.0 - 0.6)
             + 0.13 * math.sin(u * math.pi * 6.0 + 1.2)
             + 0.05 * math.sin(u * math.pi * 11.0))
        v = max(0.05, min(1.0, v))
        y = base_y - (base_y - peak_y) * v
        pts.append((x, y))

    # 填充：曲线下方到基线，纵向渐变（青→紫，象征速度爬升）
    # 不用绿——小尺寸下绿紫渐变对比太弱，看不见填充
    poly = pts + [(x1, base_y), (x0, base_y)]
    fill_mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(fill_mask).polygon(poly, fill=170)
    grad = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(peak_y, base_y + 1):
        t = (y - peak_y) / max(1, base_y - peak_y)
        col = lerp(SPEED, ACCENT, t)        # 上紫下青，与曲线同色系
        gd.line([(0, y), (SIZE, y)], fill=col + (255,))
    layer.paste(grad, (0, 0), fill_mask)

    # 曲线本体：亮青描边，比填充更醒目
    d.line(pts, fill=ACCENT + (255,), width=max(4, int(SIZE * 0.020)),
           joint="curve")
    img.alpha_composite(layer)


def draw_wheel(img: Image.Image) -> None:
    """
    方向盘：外圈 + 三根辐条。

    位置在画面上部，曲线从它下沿穿过，形成"方向 + 数据"的组合语义。
    """
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    cx, cy = SIZE * 0.50, SIZE * 0.375
    R = SIZE * 0.215                       # 外圈半径
    w = max(4, int(SIZE * 0.036))          # 线宽

    # 外圈
    d.ellipse([cx - R, cy - R, cx + R, cy + R],
              outline=ACCENT + (255,), width=w)

    # 三根辐条：左、右、下（标准方向盘造型）
    rin = R - w * 0.9                      # 从内圈边缘出发，避免穿透
    for ang in (180, 0, 270):
        a = math.radians(ang)
        x1 = cx + rin * math.cos(a)
        y1 = cy + rin * math.sin(a)
        d.line([(cx, cy), (x1, y1)], fill=ACCENT + (255,), width=w)

    # 中心毂
    rh = SIZE * 0.048
    d.ellipse([cx - rh, cy - rh, cx + rh, cy + rh],
              fill=ACCENT + (255,))

    img.alpha_composite(layer)


def build() -> Path:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    rounded_bg(img)
    draw_grid(img)
    # 先曲线后方向盘：方向盘压在最上层，小尺寸下也认得出
    draw_curve(img)
    draw_wheel(img)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # Pillow 的 save(sizes=[...]) 会一次性写入多尺寸 ico
    img.save(OUT, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    return OUT


if __name__ == "__main__":
    p = build()
    print(f"已生成 {p}  ({p.stat().st_size / 1024:.1f} KB)")
    # 顺带导一张 PNG 便于肉眼检查
    png = p.with_suffix(".png")
    Image.open(p).save(png)          # 取 ico 里最大那张
    print(f"预览图 {png}")
