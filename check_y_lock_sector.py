"""
自检：纵轴锁定 + sector 条跟随缩放（2026-12-03 新增）。

两个需求
--------
A. **纵轴限制**：Y 轴不许被滚轮/拖拽缩放。
   背景：只设 `autoRange=False` 挡不住手动缩放，用户滚轮后 Y 变成
   150000 / -15000 的鬼量程（实际截图就是这样）。Y 范围必须由代码
   按数据算，用户只能缩放 X。

B. **sector 条跟随缩放**：下方分段条要跟上方曲线的可见区域对应。
   原来放大曲线时 sector 条还停在全圈视图，S1/S2/S3 的边界和曲线上
   的时间对不上。

判据（都不靠肉眼）
------------------
- 所有 ViewBox 的 `mouseEnabled == [True, False]`（X 可缩放，Y 不可）
- Shift+滚轮 10 次后 Y 范围**一点都没变**
- 放大 X 后 SectorBar 的 `_vis` 跟着变，`_total` 保持全范围
- sector 段的像素位置按可见窗口换算（放大后首段占满）

用法：
    python check_y_lock_sector.py
产物：
    y_lock_sector_check.txt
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


def log(s: str = "") -> None:
    OUT.append(s)


def pump(app, n: int = 60) -> None:
    for _ in range(n):
        app.processEvents()


def shift_wheel(app, view, rect, delta: int, times: int) -> None:
    """Shift+滚轮 = 只缩放 Y 轴。"""
    c = view.mapFromScene(rect.center())
    for _ in range(times):
        ev = QWheelEvent(
            QPointF(c), QPointF(view.mapToGlobal(c)),
            QPoint(0, 0), QPoint(0, delta),
            Qt.NoButton, Qt.ShiftModifier, Qt.NoScrollPhase, False)
        app.sendEvent(view.viewport(), ev)
        app.processEvents()


def check_y_lock(app, w) -> int:
    log("=" * 76)
    log("A  纵轴锁定（Y 不许滚轮缩放）")
    log("=" * 76)
    bad = 0

    # --- 主曲线 ---
    w.nb.setCurrentIndex(0)
    pump(app, 80)
    tp = w.plots
    view = tp.glw.scene().views()[0]
    log("主曲线:")
    for k in ("pedal", "gear", "ers", "pwr"):
        b = tp._boxes[k]
        me = list(b.vb.state["mouseEnabled"])
        ok = me == [True, False]
        log(f"  {k:6s} mouseEnabled={me}  {'OK' if ok else '✗ 应为 [True, False]'}")
        if not ok:
            bad += 1
        if b.right is not None:
            me2 = list(b.right.vb.state["mouseEnabled"])
            ok2 = me2 == [True, False]
            log(f"    右轴 mouseEnabled={me2}  {'OK' if ok2 else '✗'}")
            if not ok2:
                bad += 1

    # Shift+滚轮实测：Y 必须纹丝不动
    log("\n  Shift+滚轮 10 次（应完全不影响 Y）:")
    for k in ("pedal", "gear", "pwr"):
        b = tp._boxes[k]
        y0 = list(b.vb.viewRange()[1])
        shift_wheel(app, view, b.pi.vb.sceneBoundingRect(), 120, 10)
        pump(app, 20)
        y1 = list(b.vb.viewRange()[1])
        same = abs(y0[0] - y1[0]) < 1e-6 and abs(y0[1] - y1[1]) < 1e-6
        log(f"    {k:6s} {[round(v,2) for v in y0]} -> {[round(v,2) for v in y1]}"
            f"  {'OK' if same else '✗ 被改动'}")
        if not same:
            bad += 1

    # --- 轮胎 ---
    log("\n轮胎:")
    w.nb.setCurrentIndex(1)
    pump(app, 80)
    ty = w.tyres
    view2 = ty.glw.scene().views()[0]
    allok = True
    for i, b in enumerate(ty._boxes):
        me = list(b.vb.state["mouseEnabled"])
        if me != [True, False]:
            log(f"  [{i}] mouseEnabled={me} ✗")
            allok = False
            bad += 1
    if allok:
        log(f"  六张图 mouseEnabled 全部为 [True, False]  OK")
    b0 = ty._boxes[0]
    y0 = list(b0.vb.viewRange()[1])
    shift_wheel(app, view2, b0.pi.vb.sceneBoundingRect(), 120, 10)
    pump(app, 20)
    y1 = list(b0.vb.viewRange()[1])
    same = abs(y0[0] - y1[0]) < 1e-6 and abs(y0[1] - y1[1]) < 1e-6
    log(f"  [0] Shift+滚轮 10 次: {[round(v,2) for v in y0]} -> "
        f"{[round(v,2) for v in y1]}  {'OK' if same else '✗'}")
    if not same:
        bad += 1

    # --- G-G ---
    log("\nG-G:")
    w.nb.setCurrentIndex(2)
    pump(app, 80)
    gp = w.gg
    me = list(gp._pi.getViewBox().state["mouseEnabled"])
    ok = me == [False, False]
    log(f"  G-G 图 mouseEnabled={me}  {'OK（双向都锁）' if ok else '✗ 应为 [False, False]'}")
    if not ok:
        bad += 1
    me2 = list(gp._pt.getViewBox().state["mouseEnabled"])
    ok2 = me2 == [True, False]
    log(f"  时序 mouseEnabled={me2}  {'OK' if ok2 else '✗'}")
    if not ok2:
        bad += 1
    return bad


def check_sector(app, w) -> int:
    log()
    log("=" * 76)
    log("B  sector 条跟随缩放")
    log("=" * 76)
    bad = 0
    w.nb.setCurrentIndex(0)
    pump(app, 80)
    tp = w.plots
    sb = tp.sector_bar
    if not sb.isVisible():
        log("  ✗ sector 条不可见")
        return 1

    log(f"  段数 = {len(sb._segs)}")
    log(f"  全范围: _vis={_fmt(sb._vis)}  _total={_fmt(sb._total)}")
    if sb._total is None:
        log("  ✗ _total 未设置")
        return bad + 1

    # ⚠ 缩放倍数的基准是 **X 轴的完整跨度**（按最长圈设，74.5s），
    # 不是 `_total`（当前圈圈速 69.66s）。
    # `_total` 现在只用来决定"bar 末段画到哪"（与曲线右端对齐），
    # 不再是缩放倍数的分母。用错基准会把 10x 的期望算成 6.97（实际 7.45）。
    vb = tp._boxes["pedal"].vb
    lim = vb.state.get("limits") or {}
    xl = (lim.get("xRange") or [None, None])[0]
    xh = (lim.get("xRange") or [None, None])[1]
    if xl is None or xh is None:
        log("  ✗ 没有 xRange 限幅")
        return bad + 1
    full = float(xh) - float(xl)
    log(f"  X 轴跨度 = {xl:.2f}~{xh:.2f} ({full:.2f})")

    # 记录全范围下每段的像素位置
    x0, xw = sb._left, max(1.0, sb._right - sb._left)
    pos_full = [sb._to_x(a, x0, xw) for _, a, _, _, _ in sb._segs]

    for factor in (2, 5, 10):
        vb.setRange(xRange=(0, full / factor), padding=0)
        pump(app, 40)
        vis = sb._vis
        if vis is None:
            log(f"  放大 {factor:2d}x: ✗ _vis 没更新")
            bad += 1
            continue
        span = vis[1] - vis[0]
        want = full / factor
        # X 轴的 minXRange 会夹住过小的请求（10x 就是极限），
        # 所以实际值 = max(想要的值, 允许的最小跨度)。
        min_range = (lim.get("xRange") or [None, None])[0]
        if min_range:
            want = max(want, float(min_range))
        ok = abs(span - want) < 0.05
        log(f"  放大 {factor:2d}x: _vis={_fmt(vis)}  跨度={span:.2f}"
            f"（期望 {want:.2f}）  {'OK' if ok else '✗'}")
        if not ok:
            bad += 1
        # 首段起点应该落在窗口内（放大后 S1 仍从 0 开始）
        p0 = sb._to_x(sb._segs[0][1], x0, xw)
        log(f"           首段起点像素 {p0:.1f}（窗口 {x0:.1f}~{sb._right:.1f}）")

    # 跟随判据：sector 段的像素宽度应随放大倍数成正比
    vb.setRange(xRange=(0, full), padding=0)
    pump(app, 40)
    w1 = abs(sb._to_x(sb._segs[0][2], x0, xw) - sb._to_x(sb._segs[0][1], x0, xw))
    vb.setRange(xRange=(0, full / 4), padding=0)
    pump(app, 40)
    w4 = abs(sb._to_x(sb._segs[0][2], x0, xw) - sb._to_x(sb._segs[0][1], x0, xw))
    ratio = w4 / w1 if w1 > 1e-6 else 0
    ok = abs(ratio - 4.0) < 0.15
    log(f"\n  S1 段像素宽度: 1x={w1:.1f}  4x={w4:.1f}  比值={ratio:.2f}"
        f"（应为 4.00）  {'OK' if ok else '✗ 没跟随缩放'}")
    if not ok:
        bad += 1
    return bad


def _fmt(v) -> str:
    if v is None:
        return "None"
    return f"({v[0]:.2f}, {v[1]:.2f})"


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
    pump(app, 60)

    bad = check_y_lock(app, w)
    bad += check_sector(app, w)

    w.close()
    log()
    log("=" * 76)
    log(f"✗ {bad} 项未通过" if bad else "✓ 全部通过")
    Path(ROOT / "y_lock_sector_check.txt").write_text("\n".join(OUT),
                                                     encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
