"""验证导出、实时对比参照、差值视图三项新功能。"""
from __future__ import annotations

import csv
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.export import (csv_columns, export_frames_csv,
                         export_laps_summary_csv, export_widget_png)
from core.session import load_session
from ui.qt_mainwindow import App

OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)

    # ---------------- 1. 导出 ----------------
    log("=" * 66)
    log("[1] 导出功能")
    tmp = ROOT / "exports" / "_test"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)

    p = next((ROOT / "data").rglob("monza_raw.json"))
    sess = load_session(p)
    laps = sess.laps

    f1 = export_frames_csv(tmp / "frames.csv", laps)
    f2 = export_laps_summary_csv(tmp / "laps.csv", laps, sess.static.track)

    with f1.open(encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    log(f"    frames.csv  列数={len(rows[0])}  数据行={len(rows) - 1}  "
        f"大小={f1.stat().st_size / 1024:.0f} KB")
    assert len(rows[0]) == len(csv_columns()), "列数不符"
    # 帧总数应等于所有圈的帧数之和
    total_frames = sum(l.n_samples for l in laps if l.frames)
    assert len(rows) - 1 == total_frames, f"行数 {len(rows)-1} != 帧数 {total_frames}"
    # 四轮列必须都在
    for col in ("tyreTempI_FL", "tyreTempI_RR", "brakeTemp_FL"):
        assert col in rows[0], f"缺列 {col}"
    log(f"    帧行数 {len(rows) - 1} = 各圈帧数之和 {total_frames}  ✓")

    with f2.open(encoding="utf-8-sig") as fh:
        srows = list(csv.reader(fh))
    log(f"    laps.csv    列数={len(srows[0])}  数据行={len(srows) - 1}")
    log(f"    表头: {', '.join(srows[0][:8])} …")
    for r in srows[1:]:
        log(f"      第{r[0]}圈 {r[2]}  S1={r[3]} S2={r[4]} S3={r[5]} "
            f"valid={r[7]} pit={r[8]}")

    # ---------------- 2. UI 导出菜单 ----------------
    log()
    log("[2] UI 导出菜单")
    w = App()
    w.resize(1500, 920)
    w.show()
    for _ in range(40):
        app.processEvents()
    for i in range(w.cmb_file.count()):
        if "monza" in w.cmb_file.itemText(i):
            w.cmb_file.setCurrentIndex(i)
            break
    for _ in range(40):
        app.processEvents()

    before = len(list((ROOT / "exports").rglob("*.png")))
    w._export("all")
    after = len(list((ROOT / "exports").rglob("*.png")))
    log(f"    _export('all') 提示: {w.lbl_hint.text()}")
    assert after > before, "没有生成 PNG"
    csvs = list((ROOT / "exports").rglob("*_frames.csv"))
    log(f"    exports 下 frames.csv 数量: {len(csvs)}")
    assert csvs, "没有生成 CSV"

    # ---------------- 3. 差值视图 ----------------
    log()
    log("[3] 差值视图")
    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    w._select_quiet(pool)
    w.plots._solo = None
    w._draw_all(pool, w._pick(pool))
    for _ in range(20):
        app.processEvents()

    log(f"    Tab 数={w.nb.count()}  {[w.nb.tabText(i).strip() for i in range(w.nb.count())]}")
    assert "差值" in [w.nb.tabText(i).strip() for i in range(w.nb.count())]

    log(f"    统计: {w.delta._info.text()}")
    # monza 只有 1 个有效圈，此时应给出"需要两圈"的提示而不是画平线
    if len(pool) < 2:
        assert "两圈" in w.delta._info.text(), "单圈时应提示需要两圈"
        log("    单圈场景：已正确提示需要两圈，不画平线  ✓")
    else:
        for key in ("time", "speed"):
            b = w.delta._boxes[key]
            n = sum(1 for _, it in b._items
                    if hasattr(it, "yData") and it.yData is not None)
            yr = b.pi.vb.viewRange()[1]
            log(f"    {key} 图: 曲线 {n} 条  Y范围 {yr[0]:.2f}~{yr[1]:.2f}")
            assert n >= len(pool), f"{key} 曲线数不足"
            assert yr[1] - yr[0] > 0.1, f"{key} Y 范围异常"

    # 再用多圈数据验证一次（spa 有 4 个有效圈）
    # 按目录名找 spa 的整段采集（不认时间戳）
    spa = next((p for p in (ROOT / "data").rglob("*.json")
                if "spa" in str(p.parent).lower() and "_lap" not in p.name), None)
    if spa:
        for i in range(w.cmb_file.count()):
            if "spa" in w.cmb_file.itemText(i) and "234658" in w.cmb_file.itemText(i):
                w.cmb_file.setCurrentIndex(i)
                break
        for _ in range(30):
            app.processEvents()
        pool2 = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
        w._select_quiet(pool2)
        w._draw_all(pool2, w._pick(pool2))
        for _ in range(20):
            app.processEvents()
        log(f"    多圈场景（{len(pool2)} 圈）: {w.delta._info.text()}")
        for key in ("time", "speed"):
            b = w.delta._boxes[key]
            n = sum(1 for _, it in b._items
                    if hasattr(it, "yData") and it.yData is not None)
            yr = b.pi.vb.viewRange()[1]
            log(f"      {key} 图: 曲线 {n} 条  Y范围 {yr[0]:.2f}~{yr[1]:.2f}")
            assert n >= len(pool2), f"{key} 曲线数不足（{n} < {len(pool2)}）"

    # ---------------- 4. 实时对比参照 ----------------
    log()
    log("[4] 实时页对比参照（_best_ref）")
    lp = w.live_panel
    log(f"    未连接时: {lp._best_ref()}")

    # 造一个假 live，验证历史优先逻辑
    class FakeLive:
        static = None
        frames = []
        laps = []

        def best_lap(self):
            return None

    lp.live = FakeLive()
    lp.live.static = w._sess.static
    lp.live.laps = list(w._sess.laps)
    lap, src = lp._best_ref()
    log(f"    有历史记录时: 圈={lap.index if lap else None}  来源={src}")
    assert lap is not None

    w.close()
    shutil.rmtree(tmp, ignore_errors=True)

    log()
    log("全部通过")
    Path(ROOT / "new_features_check.txt").write_text("\n".join(OUT),
                                                     encoding="utf-8")
    print(f"结果写入 new_features_check.txt（{len(OUT)} 行）")


if __name__ == "__main__":
    main()
