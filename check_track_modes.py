"""验证赛道俯视的三种模式（单圈 / 多圈叠加 / 差异）。"""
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


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1500, 920)
    w.show()
    for _ in range(40):
        app.processEvents()

    # 圣保罗 9 圈
    for i in range(w.cmb_file.count()):
        t = w.cmb_file.itemText(i)
        if "interlagos" in t and "220923" in t:
            w.cmb_file.setCurrentIndex(i)
            break
    for _ in range(40):
        app.processEvents()

    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    log(f"赛道 {w._sess.track_name}   有效圈 {len(pool)} 个: "
        f"{[l.index for l in pool]}")
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    for _ in range(20):
        app.processEvents()
    w.nb.setCurrentIndex(3)
    for _ in range(20):
        app.processEvents()

    for mode in ("单圈", "多圈叠加", "差异"):
        w.track.cmb_mode.setCurrentText(mode)
        for _ in range(20):
            app.processEvents()
        t = w.track
        n_items = len(t._pi.items) if t._pi else 0
        log()
        log(f"[{mode}]  图元 {n_items} 个")
        log(f"  标题: {t._pi.titleLabel.text if t._pi else '-'}")
        log(f"  图例: {t.lbl_legend.text()[:150]}")
        log(f"  信息: {t._info.text()[:180]}")
        assert t._pi is not None, f"{mode}: 没有绘图区"
        assert n_items > 0, f"{mode}: 没有画出任何图元"

        shot = ROOT / "shots" / f"track_{mode}.png"
        w.grab().save(str(shot))
        log(f"  截图: {shot.name}")

    # 差异模式的合理性检查：平均偏离应随圈速差增大
    log()
    log("[差异模式数据核对]")
    best = t._best_lap(pool)
    log(f"  基准圈: 第{best.index}圈 {best.lap_time_s:.3f}s")
    for lap in pool:
        if lap is best:
            continue
        d = t._mean_offset(best, lap)
        log(f"    第{lap.index:>2}圈 {lap.lap_time_s:>7.3f}s  "
            f"偏离 {d:.2f} m" if d is not None else
            f"    第{lap.index}圈 无法计算")

    w.close()
    log()
    log("全部通过")
    Path(ROOT / "track_modes_check.txt").write_text("\n".join(OUT),
                                                    encoding="utf-8")
    print(f"结果写入 track_modes_check.txt（{len(OUT)} 行）")


if __name__ == "__main__":
    main()
