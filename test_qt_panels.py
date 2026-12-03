"""PySide6 版面板渲染自测：加载真实数据，逐面板截图，不需要游戏。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.session import load_session
from ui.qt_mainwindow import App

DATA_DIR = ROOT / "data"


def shot(widget, path: Path) -> None:
    widget.grab().save(str(path))
    print(f"  -> {path.name}  ({path.stat().st_size/1024:.0f} KB)")


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1500, 920)
    w.show()
    app.processEvents()

    # 等自动加载完成
    for _ in range(30):
        app.processEvents()

    sess = w._sess
    if sess is None:
        print("没有加载到数据")
        return
    print(f"载入: {sess.car_name} @ {sess.track_name}  "
          f"{len(sess.frames)} 帧  {len(sess.laps)} 圈")

    best = w._pick(sess.laps)
    print(f"最快圈: {best.index if best else '-'}")

    out = ROOT / "shots"
    out.mkdir(exist_ok=True)

    # 单圈
    if best:
        w._select_quiet([best])
        w.plots._solo = None
        w._draw_all([best], best)
        for _ in range(6):
            app.processEvents()
        print("单圈截图:")
        shot(w, out / "qt_01_single.png")

    # 多圈叠加
    pool = [l for l in sess.laps if l.valid and l.lap_time_s > 5]
    if len(pool) > 1:
        w.plots._solo = None
        w._draw_all(pool, best)
        for _ in range(6):
            app.processEvents()
        print("多圈截图:")
        shot(w, out / "qt_02_multi.png")

        # 赛道进度轴
        w.rad_prog.setChecked(True)
        for _ in range(6):
            app.processEvents()
        shot(w, out / "qt_03_progress.png")
        w.rad_time.setChecked(True)

    # 各 Tab
    for i, name in enumerate(("主曲线", "轮胎", "G-G", "赛道俯视", "实时")):
        w.nb.setCurrentIndex(i)
        for _ in range(6):
            app.processEvents()
        print(f"{name} 截图:")
        shot(w, out / f"qt_0{i+4}_{i}.png")

    w.close()
    print("完成")


if __name__ == "__main__":
    main()
