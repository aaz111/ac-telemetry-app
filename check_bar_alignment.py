"""
自检：条形与图表的左右对齐（2026-12-03 新增）。

需求
----
- **赛道进度模式**：两条 bar 与**图表**左右对齐（绘图区边界）
- **圈内时间模式**：两条 bar 与**曲线**左右对齐（曲线右端 = 当前圈圈速处）

为什么这两种模式的对齐目标不同
------------------------------
进度轴：曲线铺满 0~100%，右端就是 X 轴尽头 → bar 也铺到绘图区右边界。
时间轴：X 轴按**最长圈**设（74.5s），但当前圈可能只有 69.7s，
        曲线在 69.7s 就结束、右边留白 → bar 也必须停在 69.7s 处，
        否则末段比曲线多出一截（实测多 68.2 px）。

判据（都不靠肉眼）
------------------
1. 两条 bar 的 `_left/_right` 与 pedal ViewBox 的像素边界差 < 1.5 px
2. 两种模式下反复切换，对齐不能失效（曾经切完就偏 11/52 px）
3. 1x 时末段右端 == 曲线右端（±3 px）
4. 缩放 2x/5x/10x 后仍贴合（bar 不能飞出控件）

用法：
    python check_bar_alignment.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from ui.qt_mainwindow import App

OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


def pump(app, n: int = 120) -> None:
    for _ in range(n):
        app.processEvents()


def _pick_multi_lap_file(w) -> None:
    """选一个含 >=3 个有效圈的整段采集文件（跳过 _lap 单圈存档）。"""
    best = None
    for i in range(w.cmb_file.count()):
        txt = w.cmb_file.itemText(i)
        if "_lap" in txt:
            continue
        w.cmb_file.setCurrentIndex(i)
        for _ in range(30):
            from PySide6.QtWidgets import QApplication
            QApplication.instance().processEvents()
        laps = [l for l in (w._sess.laps if w._sess else [])
                if l.valid and l.lap_time_s > 5]
        if len(laps) >= 3:
            best = i
            break
    if best is not None:
        w.cmb_file.setCurrentIndex(best)


def vb_px(tp) -> tuple[float, float]:
    """pedal ViewBox 在 PlotPanel 坐标系里的左右像素。"""
    pi = tp._boxes["pedal"].pi
    view = tp.glw.scene().views()[0]
    r = pi.vb.sceneBoundingRect()
    tl = view.mapFromScene(r.topLeft())
    br = view.mapFromScene(r.bottomRight())
    off = tp.glw.geometry().topLeft() - tp.rect().topLeft()
    return tl.x() + off.x(), br.x() + off.x()


def check_align_bounds(tp, tag: str) -> int:
    """两条 bar 的边界必须与绘图区一致。"""
    vx0, vx1 = vb_px(tp)
    bad = 0
    for name, bar in (("sector", tp.sector_bar), ("mini", tp.mini_bar)):
        dl = bar._left - vx0
        dr = bar._right - vx1
        ok = abs(dl) < 1.5 and abs(dr) < 1.5
        log(f"  {tag} {name:6s}: VB {vx0:.1f}~{vx1:.1f} | bar "
            f"{bar._left:.1f}~{bar._right:.1f} | 差 {dl:+.1f}/{dr:+.1f}"
            f"  {'OK' if ok else '✗'}")
        if not ok:
            bad += 1
    return bad


def check_curve_right(tp, tag: str) -> int:
    """两条 bar 的最右可见边缘必须贴合曲线右端。"""
    cur = tp._solo or tp._best or (tp._laps[0] if tp._laps else None)
    if cur is None:
        log(f"  {tag} 没有当前圈，跳过")
        return 0
    prog = tp._xmode == "progress"
    x0, x1 = tp.sector_bar._left, tp.sector_bar._right
    w = max(1.0, x1 - x0)
    lo, hi = tp._boxes["pedal"].vb.viewRange()[0]

    # 曲线右端：时间轴取 min(圈速, 窗口右端)；进度轴就是 100%
    end = 100.0 if prog else min(cur.lap_time_s, hi)
    frac = (end - lo) / (hi - lo) if hi > lo else 1.0
    curve_x = x0 + max(0.0, min(1.0, frac)) * w

    bad = 0
    # sector：遍历段，取落在窗口内的最大右端
    sec_x = x0
    for _nm, a, b, _d, _dl in tp.sector_bar._segs:
        pa = tp.sector_bar._to_x(a, x0, w)
        pb = tp.sector_bar._to_x(b, x0, w)
        if pa < x1 - 1:
            sec_x = max(sec_x, min(pb, x1))
    # mini
    mb = tp.mini_bar
    min_x = x0
    for i in range(mb.count):
        pa, pb = mb._to_x(i, x0, w)
        if pa < x1 - 1:
            min_x = max(min_x, min(pb, x1))

    for name, v in (("sector", sec_x), ("mini", min_x)):
        d = v - curve_x
        ok = abs(d) < 3.0
        log(f"  {tag} {name:6s}: 曲线右 {curve_x:.1f} | bar 右 {v:.1f}"
            f" | 差 {d:+.1f}  {'OK' if ok else '✗'}")
        if not ok:
            bad += 1
    return bad


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1600, 950)
    w.show()
    pump(app, 40)
    # 按"多圈数据"选文件，不认具体的采集时间戳（那样会暴露驾驶时间，
    # 而且换个数据集就失效）。挑第一个有效圈 >= 3 的整段采集。
    _pick_multi_lap_file(w)
    pump(app, 40)
    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    pump(app)
    w.nb.setCurrentIndex(0)
    pump(app, 120)
    tp = w.plots

    bad = 0

    # ---------------------------------------------- A 模式切换后边界
    log("=" * 74)
    log("A  两种模式切换后，bar 与绘图区边界对齐")
    log("=" * 74)
    for tag, mode in (("时间", "time"), ("进度", "progress"),
                      ("时间", "time"), ("进度", "progress")):
        if tp._xmode != mode:
            tp.set_xmode(mode)
            pump(app, 150)
        bad += check_align_bounds(tp, tag)

    # ---------------------------------------------- B 与曲线右端
    log()
    log("=" * 74)
    log("B  bar 与曲线右端对齐")
    log("=" * 74)
    for tag, mode in (("时间", "time"), ("进度", "progress"), ("时间", "time")):
        if tp._xmode != mode:
            tp.set_xmode(mode)
            pump(app, 150)
        bad += check_curve_right(tp, tag)

    # ---------------------------------------------- C 缩放下仍贴合
    log()
    log("=" * 74)
    log("C  缩放后仍贴合（bar 不能飞出控件）")
    log("=" * 74)
    if tp._xmode != "time":
        tp.set_xmode("time")
        pump(app, 150)
    vb = tp._boxes["pedal"].vb
    cur = tp._solo or tp._best or tp._laps[0]
    full = cur.lap_time_s
    for z in (2, 5, 10):
        vb.setRange(xRange=(0, full / z), padding=0)
        pump(app, 80)
        bad += check_curve_right(tp, f"{z}x")
        # 只检查**起点在窗口内**的段：起点在窗口外的段本来就会算出
        # 超出 x1 的坐标，渲染时被 `min(x1, pb)` 裁掉，不是 bug。
        x0, x1 = tp.mini_bar._left, tp.mini_bar._right
        over = 0
        inside = 0
        for i in range(tp.mini_bar.count):
            pa, pb = tp.mini_bar._to_x(i, x0, x1 - x0)
            if pa > x1 + 2:
                continue          # 整段在右边界外，跳过
            inside += 1
            if pa < x0 - 2:
                over += 1         # 起点跑到左边界外才算异常
        log(f"  {z}x 窗口内 {inside} 段，越左界 {over} 段"
            f"  {'OK' if over == 0 else '✗'}")
        if over:
            bad += 1
    vb.setRange(xRange=(0, full), padding=0)
    pump(app, 80)

    w.close()
    log()
    log("=" * 74)
    log(f"✗ {bad} 项未通过" if bad else "✓ 全部通过")
    Path(ROOT / "bar_alignment_check.txt").write_text("\n".join(OUT),
                                                     encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
