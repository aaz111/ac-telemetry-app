"""
自检：横轴对齐 + 缩放限制（2026-12-03 新增）。

两个需求
--------
A. **横轴对齐**：主曲线四联图的绘图区左右边界必须一致。
   原来有右轴的两行（挡位/速度、ERS 功率）比另外两行**窄 52~53 px**，
   四条曲线的 X 刻度位置互相错开，没法纵向对照同一时刻。

B. **缩放限制**：X 轴缩放范围 1x ~ 10x。
   1x = 完整一圈，10x = 放大到全宽的 1/10。滚轮/拖拽都要被夹住。

判据（都不靠肉眼）
------------------
- 四行 ViewBox 的像素宽度极差 < 2 px（对齐）
- 四行 X 范围完全相等（联动）
- 请求 30x 实际得到 10x，请求 0.3x 实际得到 1x（限幅）

用法：
    python check_axis_align_zoom.py
产物：
    axis_zoom_check.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from ui.qt_mainwindow import App

OUT: list[str] = []
KEYS = ("pedal", "gear", "ers", "pwr")


def log(s: str = "") -> None:
    OUT.append(s)


def pump(app, n: int = 60) -> None:
    for _ in range(n):
        app.processEvents()


def px_width(view, box) -> tuple[float, float, float]:
    """返回 (左 px, 右 px, 宽 px)。"""
    r = box.pi.vb.sceneBoundingRect()
    tl = view.mapFromScene(r.topLeft())
    br = view.mapFromScene(r.bottomRight())
    return float(tl.x()), float(br.x()), float(br.x() - tl.x())


def xspan(box) -> tuple[float, float]:
    r = box.pi.vb.viewRange()[0]
    return float(r[0]), float(r[1])


def check_align(app, tp) -> int:
    log("=" * 72)
    log("A  横轴对齐（四行绘图区左右边界一致）")
    log("=" * 72)
    view = tp.glw.scene().views()[0]
    bad = 0
    widths = []
    lefts = []
    log(f"{'行':8s} {'左px':>8s} {'右px':>8s} {'宽px':>8s}   X 范围")
    for k in KEYS:
        box = tp._boxes[k]
        l, r, w = px_width(view, box)
        lo, hi = xspan(box)
        widths.append(w)
        lefts.append(l)
        log(f"{k:8s} {l:8.1f} {r:8.1f} {w:8.1f}   {lo:.4f} .. {hi:.4f}")

    spread = max(widths) - min(widths)
    log(f"\n宽度极差 = {spread:.1f} px")
    if spread > 2.0:
        log(f"  ✗ 宽度不一致（>2px）—— 横轴没对齐，原来有右轴的行会窄 52px")
        bad += 1
    else:
        log("  ✓ 四行等高对齐")

    if max(lefts) - min(lefts) > 1.0:
        log(f"  ✗ 左边界不一致：{lefts}")
        bad += 1

    spans = [xspan(tp._boxes[k]) for k in KEYS]
    dspan = max((s[1] - s[0]) for s in spans) - min((s[1] - s[0]) for s in spans)
    if dspan > 1e-6:
        log(f"  ✗ X 范围不一致，极差 {dspan:.6f}")
        bad += 1
    else:
        log("  ✓ 四行 X 范围完全相同（联动正常）")
    return bad


def check_zoom(app, tp) -> int:
    log()
    log("=" * 72)
    log("B  缩放限制（1x ~ 10x）")
    log("=" * 72)
    bad = 0
    vb = tp._boxes["pedal"].vb
    lo, hi = xspan(tp._boxes["pedal"])
    full = hi - lo
    lim = vb.state["limits"].get("xRange") or (None, None)
    log(f"全宽 = {full:.3f}    limits.xRange = {lim[0]} .. {lim[1]}")
    if lim[0] is None or lim[1] is None:
        log("  ✗ 没有设置 xRange 限幅")
        return bad + 1

    # 期望：最小跨度 = 全宽/10，最大跨度 = 全宽
    want_min = full / tp.MAX_ZOOM
    if abs(lim[0] - want_min) > 1e-6 or abs(lim[1] - full) > 1e-6:
        log(f"  ✗ 限幅值不对：应为 {want_min:.4f} .. {full:.4f}")
        bad += 1
    else:
        log(f"  ✓ 限幅值正确（{1} ~ {tp.MAX_ZOOM:g}x）")

    log()
    log(f"  {'请求':>8s} {'实际跨度':>10s} {'实际倍数':>9s}")
    for req in (1, 2, 5, 12, 30):
        vb.setRange(xRange=(lo, lo + full / req), padding=0)
        pump(app, 15)
        a, b = xspan(tp._boxes["pedal"])
        act = full / (b - a) if b > a else 0
        note = ""
        if req > tp.MAX_ZOOM and abs(act - tp.MAX_ZOOM) > 0.05:
            note = "  ✗ 没夹到 10x"
            bad += 1
        elif req <= tp.MAX_ZOOM and abs(act - req) > 0.05:
            note = f"  ✗ 应为 {req}x"
            bad += 1
        log(f"  {req:6d}x {b-a:10.3f} {act:8.2f}x{note}")

    # 缩小到 1x 以下
    vb.setRange(xRange=(lo - full, hi + full), padding=0)
    pump(app, 15)
    a, b = xspan(tp._boxes["pedal"])
    act = full / (b - a) if b > a else 0
    if abs(act - 1.0) > 0.05:
        log(f"  ✗ 缩小到 0.3x 应夹回 1x，实际 {act:.2f}x")
        bad += 1
    else:
        log(f"  ✓ 缩小被夹在 1x（实际 {act:.2f}x）")

    # 真实滚轮
    log()
    view = tp.glw.scene().views()[0]
    rb = tp._boxes["pedal"].pi.vb.sceneBoundingRect()

    def wheel(delta: int, n: int) -> float:
        for _ in range(n):
            c = view.mapFromScene(rb.center())
            ev = QWheelEvent(
                QPointF(c), QPointF(view.mapToGlobal(c)),
                QPoint(0, 0), QPoint(0, delta),
                Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
            app.sendEvent(view.viewport(), ev)
            app.processEvents()
        a, b = xspan(tp._boxes["pedal"])
        return full / (b - a) if b > a else 0

    wheel(120, 40)
    f = wheel(120, 0)
    log(f"  真实滚轮向上 40 格 -> {f:.2f}x")
    if abs(f - tp.MAX_ZOOM) > 0.1:
        log("  ✗ 滚轮没被夹在 10x")
        bad += 1
    else:
        log("  ✓ 滚轮上限 10x 生效")

    wheel(-120, 80)
    f = wheel(-120, 0)
    log(f"  真实滚轮向下 80 格 -> {f:.2f}x")
    if abs(f - 1.0) > 0.1:
        log("  ✗ 滚轮没被夹在 1x")
        bad += 1
    else:
        log("  ✓ 滚轮下限 1x 生效")
    return bad


def check_tyre(app, w) -> int:
    log()
    log("=" * 72)
    log("C  轮胎面板（六图）同样限幅")
    log("=" * 72)
    w.nb.setCurrentIndex(1)
    pump(app)
    ty = w.tyres
    if not ty._boxes:
        log("  ✗ 没有绘图区")
        return 1
    bad = 0
    vb = ty._boxes[0].vb
    lo, hi = xspan(ty._boxes[0])
    full = hi - lo
    lim = vb.state["limits"].get("xRange") or (None, None)
    log(f"全宽 = {full:.3f}    limits.xRange = {lim[0]} .. {lim[1]}")
    if lim[0] is None:
        log("  ✗ 没有限幅")
        bad += 1
    else:
        vb.setRange(xRange=(lo, lo + full / 30), padding=0)
        pump(app, 20)
        a, b = xspan(ty._boxes[0])
        act = full / (b - a) if b > a else 0
        log(f"  请求 30x -> {act:.2f}x")
        if abs(act - ty.MAX_ZOOM) > 0.1:
            log("  ✗ 没夹到 10x")
            bad += 1
        else:
            log("  ✓ 限幅生效")
    return bad


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1600, 950)
    w.show()
    pump(app, 40)

    for i in range(w.cmb_file.count()):
        t = w.cmb_file.itemText(i)
        if "interlagos" in t and "220923" in t:
            w.cmb_file.setCurrentIndex(i)
            break
    pump(app, 40)
    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    pump(app)
    w.nb.setCurrentIndex(0)
    pump(app, 80)

    tp = w.plots
    bad = check_align(app, tp)
    bad += check_zoom(app, tp)
    bad += check_tyre(app, w)

    w.close()
    log()
    log("=" * 72)
    log(f"✗ {bad} 项未通过" if bad else "✓ 全部通过")
    Path(ROOT / "axis_zoom_check.txt").write_text("\n".join(OUT),
                                                 encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
