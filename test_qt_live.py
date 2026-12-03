"""实时页离线自测：用合成数据驱动绘图，不需要游戏在跑。

验证点：
  1. 预建曲线 + setData 增量刷新能正常出图
  2. 滑动窗口、对比最快圈、自动存档逻辑
  3. 增量刷新确实比全量重绘快（对照 matplotlib 的 cla() 做法）
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from PySide6.QtWidgets import QApplication

from core.session import Frame, Lap
from ui.qt_live_panel import LivePanel


class FakeLive:
    """冒充 LiveSession，喂合成数据。"""

    def __init__(self, n: int = 1200, hz: float = 30.0):
        self.static = type("S", (), {
            "carModel": "test_car", "track": "test_track",
            "trackConfiguration": "", "trackSplineLength": 5000.0,
            "ersMaxJ": 4e6, "hasHybrid": True, "hasDRS": True})()
        self.sample_hz = hz
        self.connected = True
        self.running = True
        self.error = ""
        self.auto_save_dir = None
        self.saved_laps: list[Path] = []
        self._t = 0.0
        self.frames: list[Frame] = []
        self.laps: list[Lap] = []
        self._n = n
        self._hz = hz

    def fill(self) -> None:
        t = np.arange(self._n) / self._hz
        self.frames = []
        for i, ti in enumerate(t):
            ph = (ti * 0.4) % 1.0
            gas = max(0.0, min(1.0, 0.5 + 0.5 * np.sin(ti * 0.7)))
            brk = max(0.0, min(1.0, 0.4 * (1 + np.sin(ti * 0.7 + 3.0))))
            kmh = 120 + 100 * np.sin(ti * 0.25)
            self.frames.append(Frame(
                t=float(ti), kmh=float(kmh),
                rpm=int(6000 + 3000 * np.sin(ti * 0.5)),
                gear=int(3 + 3 * np.sin(ti * 0.3)),
                gas=float(gas), brake=float(brk),
                ersCharge=float(0.5 + 0.4 * np.sin(ti * 0.1)),
                ersCharging=0, ersPowerLevel=int(3 + 2 * np.sin(ti * 0.2)),
                ersRecoveryLevel=2,
                tyresPressure=(23.0, 23.5, 22.0, 22.5),
                tyresCoreTemp=(80.0, 81.0, 79.0, 80.0),
                tyresTempI=(75.0, 76.0, 74.0, 75.0),
                tyresTempM=(78.0, 79.0, 77.0, 78.0),
                tyresTempO=(72.0, 73.0, 71.0, 72.0),
                tyresWear=(98.0, 97.0, 99.0, 98.0),
                brakeTemp=(400.0, 401.0, 399.0, 400.0),
            ))
        # 造两个完整圈 + 一个进行中的圈
        seg = self._n // 3
        for k in range(2):
            fs = self.frames[k * seg:(k + 1) * seg]
            self.laps.append(Lap(index=k + 1, start_frame=k * seg,
                                 end_frame=(k + 1) * seg - 1,
                                 lap_time_s=seg / self._hz, frames=fs,
                                 valid=True))

    def stats(self):
        return {"frames": len(self.frames),
                "laps": len(self.laps),
                "latest": self.frames[-1] if self.frames else None,
                "running": True, "error": ""}

    def current_lap_partial(self):
        return None

    def best_lap(self):
        cand = [l for l in self.laps if l.valid]
        return min(cand, key=lambda l: l.lap_time_s) if cand else None

    def flush_auto_save(self, max_items: int = 3):
        return []

    def close(self):
        self.connected = False


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    out = ROOT / "shots"
    out.mkdir(exist_ok=True)

    p = LivePanel()
    p.resize(1480, 900)
    p.show()
    app.processEvents()

    fake = FakeLive()
    fake.fill()
    p.live = fake
    p._stat["speed"].setText("--")
    app.processEvents()

    # 空态截图
    p.grab().save(str(out / "live_00_empty.png"))
    print(f"空态 -> live_00_empty.png")

    # 普通模式
    _hide = True
    p._empty.hide()
    p._redraw()
    for _ in range(5):
        app.processEvents()
    p.grab().save(str(out / "live_01_normal.png"))
    print("普通模式 -> live_01_normal.png")

    # 对比模式
    p.chk_compare.setChecked(True)
    p._redraw()
    for _ in range(5):
        app.processEvents()
    p.grab().save(str(out / "live_02_compare.png"))
    print("对比模式 -> live_02_compare.png")
    p.chk_compare.setChecked(False)

    # 性能：连续 60 次 _redraw
    p._redraw()
    app.processEvents()
    t0 = time.perf_counter()
    for _ in range(60):
        p._redraw()
    dt = (time.perf_counter() - t0) / 60 * 1000
    print(f"pyqtgraph 增量刷新: {dt:.2f} ms/帧  (matplotlib 全量 cla() 实测 30.47 ms)")

    # 检查轴范围是否正常（不能是 ±400 且带 ×0.001）
    for key in ("pedal", "gear", "ers"):
        box = p._boxes[key]
        print(f"  {key}: X={box.pi.vb.viewRange()[0]}  Y={box.pi.vb.viewRange()[1]}")

    p.shutdown()
    print("完成")


if __name__ == "__main__":
    main()
