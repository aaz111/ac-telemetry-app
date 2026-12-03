"""
自检：点击曲线图放大单图 / 再次点击还原（2026-12-03 新增）。

三个面板都支持：
  - 主曲线（四联）：点任意一张 → 只显示它，其余隐藏
  - 轮胎（2×3）：点任意一张 → 只显示它（含同一行的另一列）
  - G-G（左右并排）：点左/右 → 只显示那一张

判据不靠肉眼看截图，而是量 **ViewBox 的实际像素高度**：
聚焦后目标图应占据绘图区的绝大部分，其它图高度接近 0。
另检查右轴 ViewBox 是否跟着隐藏（它是手动 addItem 到 scene 的，
PlotItem.setVisible 管不到它，是个容易漏的坑）。

用法：
    python check_focus_zoom.py
产物：
    shots/focus_*.png      各状态截图
    focus_check.txt        结果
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


def h(box) -> float:
    """一个 _PlotBox 的 ViewBox 实际像素高度。"""
    try:
        return float(box.vb.sceneBoundingRect().height())
    except Exception:
        return -1.0


def bw(box) -> float:
    """一个 _PlotBox 的 ViewBox 实际像素宽度（轮胎面板是 2 列，必须查）。"""
    try:
        return float(box.vb.sceneBoundingRect().width())
    except Exception:
        return -1.0


def pump(app, n: int = 25) -> None:
    for _ in range(n):
        app.processEvents()


def pump_layout(app, n: int = 60) -> None:
    """
    布局变更后要多滚几帧。

    QGraphicsGridLayout 的 relayout 是延迟的：只 processEvents 25 次时
    聚焦图的高度还停在旧值（实测 234），滚到 60 次才变成最终的 838。
    判据若拿中间态去比就会误报失败。
    """
    for _ in range(n):
        app.processEvents()


def check_main(app, w) -> int:
    """主曲线四联：聚焦 / 还原。"""
    log("=" * 74)
    log("A  主曲线（四联）")
    log("=" * 74)
    tp = w.plots
    tp.set_focus(None)
    pump_layout(app)

    base = {k: h(b) for k, b in tp._boxes.items()}
    log("  四联全显高度: " + "  ".join(f"{k}={v:.0f}" for k, v in base.items()))
    if sum(base.values()) < 100:
        log("  ✗ 四联状态高度异常")
        return 1

    bad = 0
    # 逐张聚焦："gear" 是挡位/速度那张（用户举例的"速度曲线"）
    for key in ("pedal", "gear", "ers", "pwr"):
        tp.set_focus(key)
        pump_layout(app)
        cur = {k: h(b) for k, b in tp._boxes.items()}
        others = max(v for k, v in cur.items() if k != key)
        vis = tp._boxes[key].pi.isVisible()
        log(f"  聚焦 {key:5s}: 自身={cur[key]:6.0f}  其它最大={others:5.1f}  "
            f"visible={vis}")
        if not vis:
            log(f"    ✗ {key} 聚焦后自己不可见")
            bad += 1
        if cur[key] < 200:
            log(f"    ✗ {key} 聚焦后高度只有 {cur[key]:.0f}，放大失败")
            bad += 1
        # 放大判据：至少是四联状态下的 2 倍
        if cur[key] < base[key] * 2:
            log(f"    ✗ {key} 放大不足：{cur[key]:.0f} 未达到原 {base[key]:.0f} 的 2 倍")
            bad += 1
        if others > 5:
            log(f"    ✗ 其余图仍有 {others:.0f} 高，没隐藏干净")
            bad += 1
        # 右轴必须跟着隐藏
        for k, b in tp._boxes.items():
            if b.right is not None and k != key and b.right.vb.isVisible():
                log(f"    ✗ {k} 的右轴 ViewBox 没隐藏（会留一套孤立刻度）")
                bad += 1
        shot = ROOT / "shots" / f"focus_main_{key}.png"
        shot.parent.mkdir(exist_ok=True)
        tp.glw.grab().save(str(shot))

    # 还原
    tp.set_focus(None)
    pump_layout(app)
    back = {k: h(b) for k, b in tp._boxes.items()}
    log("  还原后高度: " + "  ".join(f"{k}={v:.0f}" for k, v in back.items()))
    for k in base:
        if abs(back[k] - base[k]) > 12:
            log(f"    ✗ {k} 还原后高度 {back[k]:.0f} 与原 {base[k]:.0f} 不符")
            bad += 1
    if all(tp._boxes[k].pi.isVisible() for k in tp._boxes):
        log("  ✓ 四张图全部恢复可见")
    else:
        log("  ✗ 还原后仍有图不可见")
        bad += 1
    return bad


def check_tyre(app, w) -> int:
    """轮胎 2×3 网格。"""
    log()
    log("=" * 74)
    log("B  轮胎（2×3 网格）")
    log("=" * 74)
    tp = w.tyres
    tp.set_focus(None)
    pump_layout(app)
    if not tp._boxes:
        log("  ✗ 没有绘图区")
        return 1
    base = [h(b) for b in tp._boxes]
    basew = [bw(b) for b in tp._boxes]
    log(f"  网格高度: {[round(v) for v in base]}   宽度: {[round(v) for v in basew]}")

    bad = 0
    for idx in (0, 3, 5):
        tp.set_focus(idx)
        pump_layout(app)
        cur = [h(b) for b in tp._boxes]
        curw = [bw(b) for b in tp._boxes]
        vis = [b.pi.isVisible() for b in tp._boxes]
        others = [v for i, v in enumerate(cur) if i != idx]
        log(f"  聚焦 [{idx}] {tp._titles[idx]}: 自身={cur[idx]:.0f}x{curw[idx]:.0f}  "
            f"可见={sum(vis)}/{len(vis)}  其它最大高={max(others):.1f}")
        if not vis[idx]:
            log(f"    ✗ 聚焦后自己不可见")
            bad += 1
        if cur[idx] < 150:
            log(f"    ✗ 高度只有 {cur[idx]:.0f}，放大失败")
            bad += 1
        if sum(vis) != 1:
            log(f"    ✗ 应只剩 1 张可见，实际 {sum(vis)}")
            bad += 1
        # 聚焦放大判据：自身应明显大于网格状态下的高度
        if cur[idx] < base[idx] * 1.5:
            log(f"    ✗ 放大不足：{cur[idx]:.0f} 未达到原 {base[idx]:.0f} 的 1.5 倍")
            bad += 1
        # 宽度必须接近满宽（原来只占半宽），否则曲线挤在左边一条
        if curw[idx] < basew[idx] * 1.6:
            log(f"    ✗ 宽度没展开：{curw[idx]:.0f} 未达到原 {basew[idx]:.0f} 的 1.6 倍"
                f"（曲线会挤在左侧）")
            bad += 1
        tp.glw.grab().save(str(ROOT / "shots" / f"focus_tyre_{idx}.png"))

    tp.set_focus(None)
    pump_layout(app)
    back = [h(b) for b in tp._boxes]
    log(f"  还原后: {[round(v) for v in back]}")
    if not all(b.pi.isVisible() for b in tp._boxes):
        log("  ✗ 还原后仍有图不可见")
        bad += 1
    else:
        log("  ✓ 六张图全部恢复可见")
    return bad


def check_gg(app, w) -> int:
    """G-G 左右并排。"""
    log()
    log("=" * 74)
    log("C  G-G（左右并排）")
    log("=" * 74)
    gp = w.gg
    gp.set_focus(None)
    pump_layout(app)
    log(f"  并排: G-G可见={gp.glw_gg.isVisible()}  时序可见={gp.glw_t.isVisible()}"
        f"  色标可见={gp.cbar.isVisible()}")

    bad = 0
    for which, name in ((0, "G-G 图"), (1, "加速度时序")):
        gp.set_focus(which)
        pump_layout(app)
        gg_v, t_v = gp.glw_gg.isVisible(), gp.glw_t.isVisible()
        log(f"  聚焦 {name}: G-G可见={gg_v}  时序可见={t_v}  色标={gp.cbar.isVisible()}")
        want = (True, False) if which == 0 else (False, True)
        if (gg_v, t_v) != want:
            log(f"    ✗ 可见状态不对，期望 {want}")
            bad += 1
        gp.glw_gg.grab().save(str(ROOT / "shots" / f"focus_gg_{which}.png"))

    gp.set_focus(None)
    pump_layout(app)
    if gp.glw_gg.isVisible() and gp.glw_t.isVisible():
        log("  ✓ 恢复左右并排")
    else:
        log("  ✗ 还原失败")
        bad += 1
    return bad


def check_real_click(app, w) -> int:
    """
    真实鼠标点击路径（QTest.mouseClick）。

    这一步不可省：自检里直接调 set_focus() 只验证布局，
    但用户实际走的是 场景信号 → _on_click → set_focus 这条路。
    曾经在 _on_click 里把 `ev.double`（方法）当属性判断，导致
    所有点击都被当双击丢掉 —— 直接调 set_focus 的自检完全测不出来。
    """
    log()
    log("=" * 74)
    log("D  真实鼠标点击（QTest.mouseClick → 场景信号 → _on_click）")
    log("=" * 74)
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    bad = 0

    # --- 主曲线 ---
    w.nb.setCurrentIndex(0)
    pump_layout(app)
    tp = w.plots
    tp.set_focus(None)
    pump_layout(app)
    view = tp.glw.scene().views()[0]
    vp = view.viewport()
    for key in ("gear", "pedal", "ers", "pwr"):
        # ⚠ 每次都要重新取 self._boxes[key]：set_focus 会触发 draw()，
        # 而 draw() 里的 _build_axes() 会重建所有 _PlotBox 对象。
        # 抓一次旧引用去量高度，量到的是已经脱离布局的旧 ViewBox（停在 234），
        # 会误报"点击无效"—— 实测踩到过。
        box = tp._boxes[key]
        pt = view.mapFromScene(box.pi.vb.sceneBoundingRect().center())
        b0 = h(tp._boxes[key])
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, pt)
        pump_layout(app)
        b1 = h(tp._boxes[key])
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, pt)
        pump_layout(app)
        b2 = h(tp._boxes[key])
        ok = b1 > b0 * 2 and abs(b2 - b0) < 12
        log(f"  主曲线 {key:5s}: {b0:.0f} → 放大 {b1:.0f} → 还原 {b2:.0f}"
            f"   [{'OK' if ok else 'FAIL'}]")
        if not ok:
            bad += 1

    # --- 轮胎 ---
    w.nb.setCurrentIndex(1)
    pump_layout(app)
    ty = w.tyres
    ty.set_focus(None)
    pump_layout(app)
    v2 = ty.glw.scene().views()[0]
    vp2 = v2.viewport()
    for idx in (0, 2, 5):
        # 同上：_boxes 会被 draw() 重建，必须每次重取
        pt = v2.mapFromScene(
            ty._boxes[idx].pi.vb.sceneBoundingRect().center())
        b0, w0 = h(ty._boxes[idx]), bw(ty._boxes[idx])
        QTest.mouseClick(vp2, Qt.LeftButton, Qt.NoModifier, pt)
        pump_layout(app)
        b1, w1 = h(ty._boxes[idx]), bw(ty._boxes[idx])
        QTest.mouseClick(vp2, Qt.LeftButton, Qt.NoModifier, pt)
        pump_layout(app)
        b2 = h(ty._boxes[idx])
        ok = b1 > b0 * 1.5 and w1 > w0 * 1.6 and abs(b2 - b0) < 12
        log(f"  轮胎 [{idx}] {ty._titles[idx]:8s}: {b0:.0f}x{w0:.0f} → "
            f"{b1:.0f}x{w1:.0f} → {b2:.0f}   [{'OK' if ok else 'FAIL'}]")
        if not ok:
            bad += 1

    # --- G-G ---
    w.nb.setCurrentIndex(2)
    pump_layout(app)
    gp = w.gg
    gp.set_focus(None)
    pump_layout(app)
    v3 = gp.glw_gg.scene().views()[0]
    pt3 = v3.mapFromScene(gp._pi.vb.sceneBoundingRect().center())
    QTest.mouseClick(v3.viewport(), Qt.LeftButton, Qt.NoModifier, pt3)
    pump_layout(app)
    ok1 = gp.glw_gg.isVisible() and not gp.glw_t.isVisible()
    QTest.mouseClick(v3.viewport(), Qt.LeftButton, Qt.NoModifier, pt3)
    pump_layout(app)
    ok2 = gp.glw_gg.isVisible() and gp.glw_t.isVisible()
    log(f"  G-G 点左图: 只看G-G={ok1}   再点还原={ok2}")
    if not (ok1 and ok2):
        bad += 1

    return bad


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1500, 920)
    w.show()
    pump(app, 40)

    # 选圣保罗 9 圈：数据最全，ERS 也有值，四张图都能画出来
    for i in range(w.cmb_file.count()):
        t = w.cmb_file.itemText(i)
        if "interlagos" in t and "220923" in t:
            w.cmb_file.setCurrentIndex(i)
            break
    pump(app, 40)

    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    log(f"赛道 {w._sess.track_name}   有效圈 {len(pool)}")
    if not pool:
        log("✗ 没有有效圈")
        return 1
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    pump(app)

    bad = 0
    for idx, name in ((0, "主曲线"), (1, "轮胎"), (2, "G-G")):
        w.nb.setCurrentIndex(idx)
        pump(app)
        log()
        log(f"--- 切到 {name} 页 ---")
    # 逐个面板验证（要停在对应页才能正确 grab）
    w.nb.setCurrentIndex(0)
    pump(app)
    bad += check_main(app, w)
    w.nb.setCurrentIndex(1)
    pump(app)
    bad += check_tyre(app, w)
    w.nb.setCurrentIndex(2)
    pump(app)
    bad += check_gg(app, w)
    bad += check_real_click(app, w)

    w.close()
    log()
    log("=" * 74)
    log("✗ %d 项未通过" % bad if bad else "✓ 全部通过")
    Path(ROOT / "focus_check.txt").write_text("\n".join(OUT), encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
