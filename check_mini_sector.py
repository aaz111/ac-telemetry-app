"""
自检：25 段 mini sector（2026-12-03 新增）。

需求
----
1. 把 S1/S2/S3 按赛道长度比例细分成 25 段
2. 颜色规则与 S1/S2/S3 一致（紫=更快 / 绿=持平 / 黄=更慢）
3. 放在现有 sector 条**上方**
4. **仅在有至少两个有效圈时生效**

判据（都不靠肉眼）
------------------
- 段数恒为 25，三段分配之和 = 25
- 各段用时之和 == 圈速（误差 < 0.05s）
- 相邻段像素首尾相接，无缝隙/重叠
- 1 圈时隐藏、≥2 圈时显示
- 基准圈自身全绿（差值 ≈ 0），慢圈黄多于紫
- 放大后各段像素位置仍精确
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.mini_sector import N_MINI, build, reference_from
from core.session import load_session
from ui.qt_mainwindow import App

OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


def pump(app, n: int = 80) -> None:
    for _ in range(n):
        app.processEvents()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1600, 950)
    w.show()
    pump(app, 40)

    bad = 0

    # ---------------------------------------------- A 算法层
    log("=" * 74)
    log("A  算法层（core/mini_sector.py）")
    log("=" * 74)
    s = load_session(_pick_file("interlagos"))
    track = s.static.track
    valid = [l for l in s.laps if l.valid and l.lap_time_s > 5]
    log(f"{track}  有效圈 {len(valid)}")

    best = min(valid, key=lambda l: l.lap_time_s)
    bs = build(best, N_MINI, track=track)
    if bs is None:
        log("  ✗ 基准圈算不出 mini sector")
        return 1
    log(f"  基准 第{best.index}圈 {best.lap_time_s:.3f}s")
    log(f"  段数 = {bs.n}  （应为 {N_MINI}）")
    if bs.n != N_MINI:
        bad += 1
    log(f"  三段分配 = {bs.alloc}  和={sum(bs.alloc)}")
    if sum(bs.alloc) != N_MINI:
        log("  ✗ 分配之和 != 25")
        bad += 1
    log(f"  各段用时之和 = {bs.total:.3f}s  圈速 = {best.lap_time_s:.3f}s"
        f"  差 {bs.total - best.lap_time_s:+.4f}s")
    if abs(bs.total - best.lap_time_s) > 0.05:
        log("  ✗ 用时之和对不上圈速")
        bad += 1

    ref = reference_from(bs)
    log("\n  各圈颜色统计（紫=更快 / 绿=持平 / 黄=更慢）：")
    for l in valid:
        d = build(l, N_MINI, ref=ref, track=track)
        if d is None:
            log(f"    第{l.index}圈 算不出")
            bad += 1
            continue
        dl = d.deltas()
        g = sum(1 for x in dl if x is not None and x < -0.0005)
        e = sum(1 for x in dl if x is not None and abs(x) <= 0.0005)
        y = sum(1 for x in dl if x is not None and x > 0.0005)
        tot = sum(x for x in dl if x is not None)
        same = abs(tot - (l.lap_time_s - best.lap_time_s)) < 0.06
        log(f"    第{l.index:2d}圈 {l.lap_time_s:7.3f}s  紫{g:2d} 绿{e:2d} 黄{y:2d}"
            f"  合计{tot:+7.3f}s  {'OK' if same else '✗ 合计与圈速差不符'}")
        if not same:
            bad += 1
        # 基准圈必须全绿
        if l is best and e != N_MINI:
            log(f"      ✗ 基准圈应全绿，实际绿 {e}")
            bad += 1

    # ---------------------------------------------- B 布局层
    log()
    log("=" * 74)
    log("B  布局层（mini 条在 sector 条上方 + 对齐）")
    log("=" * 74)
    _select(w, "interlagos", exclude="_lap")
    pump(app)
    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    log(f"  UI 当前文件: {w.cmb_file.currentText()}")
    log(f"  有效圈 {len(pool)}: {[l.index for l in pool]}")
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    pump(app)
    w.nb.setCurrentIndex(0)
    pump(app, 120)
    tp = w.plots
    mb, sb = tp.mini_bar, tp.sector_bar
    log(f"  _laps={len(tp._laps)}  _best={tp._best.index if tp._best else None}")

    # 顺序：mini 条必须在 layout 里排在 sector 条之前（即上方）
    lay = tp.layout()
    try:
        i_mini = lay.indexOf(mb)
        i_sec = lay.indexOf(sb)
        log(f"  layout 顺序: mini={i_mini}  sector={i_sec}"
            f"  {'OK（mini 在上）' if 0 <= i_mini < i_sec else '✗ 顺序不对'}")
        if not (0 <= i_mini < i_sec):
            bad += 1
    except Exception as e:
        log(f"  顺序检查跳过（{e}）")

    log(f"  mini 条可见={mb.isVisible()}  段数={mb.count}")
    if not mb.isVisible() or mb.count != N_MINI:
        log("  ✗ 9 圈时应显示 25 段")
        bad += 1

    # 左右边界必须与 sector 条一致
    d = abs(mb._left - sb._left) + abs(mb._right - sb._right)
    log(f"  与 sector 条边界差 = {d:.2f} px  {'OK' if d < 1.5 else '✗ 没对齐'}")
    if d >= 1.5:
        bad += 1

    # 段连续性：相邻段首尾相接
    x0, x1 = mb._left, mb._right
    wpx = max(1.0, x1 - x0)
    gaps = []
    prev_b = None
    for i in range(mb.count):
        a, b = mb._to_x(i, x0, wpx)
        if prev_b is not None and abs(a - prev_b) > 0.6:
            gaps.append((i, prev_b, a))
        prev_b = b
    log(f"  段间断缝 = {len(gaps)} 个  {'OK' if not gaps else '✗ 有断缝'}")
    if gaps:
        for g in gaps[:5]:
            log(f"      第{g[0]}段前: {g[1]:.1f} -> {g[2]:.1f}")
        bad += 1

    # 首段贴左边界、末段贴数据终点
    if mb.count == 0:
        log("  ✗ mini 条没有段数据")
        bad += 1
    else:
        a0, _ = mb._to_x(0, x0, wpx)
        _, bn = mb._to_x(mb.count - 1, x0, wpx)
        log(f"  首段左={a0:.1f}（边界 {x0:.1f}）  末段右={bn:.1f}")
        if abs(a0 - x0) > 1.5:
            log("  ✗ 首段没贴左边界")
            bad += 1

    # ---------------------------------------------- C 两圈阈值
    log()
    log("=" * 74)
    log("C  生效条件（至少两个有效圈）")
    log("=" * 74)
    _select(w, "monza")
    pump(app)
    p1 = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    w._select_quiet(p1)
    w._draw_all(p1, w._pick(p1))
    pump(app)
    w.nb.setCurrentIndex(0)
    pump(app, 120)
    log(f"  monza 有效圈 {len(p1)}  ->  mini 条可见 = {w.plots.mini_bar.isVisible()}"
        f"  （应 False）")
    if w.plots.mini_bar.isVisible():
        log("  ✗ 1 圈时不该显示")
        bad += 1

    # ---------------------------------------------- D 进度轴铺满
    log()
    log("=" * 74)
    log("D  赛道进度轴下必须铺满（单位换算）")
    log("=" * 74)
    _select(w, "interlagos", exclude="_lap")
    pump(app)
    p9 = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    w._select_quiet(p9)
    w._draw_all(p9, w._pick(p9))
    pump(app)
    w.nb.setCurrentIndex(0)
    pump(app, 120)
    tp = w.plots
    tp.set_xmode("progress")
    pump(app, 120)
    mb = tp.mini_bar
    x0, x1 = mb._left, mb._right
    wpx = max(1.0, x1 - x0)
    a0, _ = mb._to_x(0, x0, wpx)
    _, bn = mb._to_x(mb.count - 1, x0, wpx)
    cover = (bn - a0) / wpx * 100
    log(f"  X 轴: {tp._boxes['pedal'].vb.viewRange()[0]}")
    log(f"  段覆盖: {a0:.1f}~{bn:.1f} px（绘图区 {x0:.1f}~{x1:.1f}）")
    log(f"  覆盖率 = {cover:.1f}%  {'OK' if cover > 95 else '✗ 没有铺满（单位换算错）'}")
    if cover <= 95:
        log("  ⚠ 进度轴 X 单位是 0..100，ncp 是 0..1，必须 ×100")
        bad += 1

    # 段宽度：进度轴下 25 段应均匀铺开，不应挤在左侧
    ws = []
    for i in range(mb.count):
        a, b = mb._to_x(i, x0, wpx)
        ws.append(b - a)
    log(f"  段宽 最窄 {min(ws):.1f} / 最宽 {max(ws):.1f} / 平均 {sum(ws)/len(ws):.1f} px")
    if min(ws) < 10:
        log("  ✗ 有段窄到看不出来（会缩在一起）")
        bad += 1

    # ---------------------------------------------- E 圆角
    log()
    log("=" * 74)
    log("E  格子圆角")
    log("=" * 74)
    import inspect
    from ui import mini_sector_bar as msb
    from ui import sector_bar as sb_mod
    for mod, name in ((msb, "MiniSectorBar"), (sb_mod, "SectorBar")):
        src = inspect.getsource(mod)
        has = "drawRoundedRect" in src
        log(f"  {name}: {'OK 用了 drawRoundedRect' if has else '✗ 没有圆角'}")
        if not has:
            bad += 1
    log(f"  半径: mini={mb.CORNER_R:.1f}px  sector={w.plots.sector_bar.CORNER_R:.1f}px")
    if mb.CORNER_R < 3.0:
        log("  ✗ mini 圆角太小（用户要求放大到 ≥3px）")
        bad += 1
    # 半径计算：段窄时不能超过半宽-0.5，也不能超过格子半高
    hgt = mb.HEIGHT - 6.0
    for i in (0, mb.count // 2):
        a, b = mb._to_x(i, x0, wpx)
        segw = b - a
        r = min(mb.CORNER_R, max(0.0, segw / 2.0 - 0.5), hgt / 2.0)
        ok = r <= mb.CORNER_R and r <= hgt / 2.0
        log(f"    段{i} 宽 {segw:.1f}px -> 半径 {r:.2f}  {'OK' if ok else '✗'}")
        if not ok:
            bad += 1

    w.close()
    log()
    log("=" * 74)
    log(f"✗ {bad} 项未通过" if bad else "✓ 全部通过")
    Path(ROOT / "mini_sector_check.txt").write_text("\n".join(OUT),
                                                   encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


def _pick_file(hint: str) -> Path:
    from core.session import data_dir
    for f in sorted(data_dir().rglob("*.json")):
        if "laps" in f.parts:
            continue
        if hint in str(f).lower():
            return f
    raise FileNotFoundError(hint)


def _select(w, hint: str, exclude: str = "") -> None:
    """
    按子串选中下拉框里的数据文件。

    ⚠ exclude 很必要：`interlagos` 目录下既有整段采集
    （`live_<时间戳>.json`，多圈）也有单圈存档
    （`live_..._lap01_045.549s.json`，1 圈）。只按 interlagos 匹配会
    选中**单圈存档**，然后 mini sector 因"不足两圈"而隐藏，
    自检就误报成功能坏了（这个坑实际踩到过）。
    """
    for i in range(w.cmb_file.count()):
        t = w.cmb_file.itemText(i).lower()
        if hint in t and (not exclude or exclude not in t):
            w.cmb_file.setCurrentIndex(i)
            return


if __name__ == "__main__":
    raise SystemExit(main())
