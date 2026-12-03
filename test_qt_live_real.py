"""Qt 实时页 —— 真游戏联调。

用真实共享内存驱动 Qt 实时面板，验证：
  1. 连接 / 断开
  2. 采样线程 → QTimer → 绘图这条链路
  3. 滑动窗口、仪表数值
  4. 按圈自动存档（flush_auto_save 落盘）
  5. 保存数据

需要 Assetto Corsa 正在跑且已进入赛道。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.live import LiveSession, game_running, probe
from ui.qt_live_panel import LivePanel

OUT = ROOT / "shots"
DATA = ROOT / "data"


def pump(app, seconds: float, panel: LivePanel | None = None) -> None:
    """跑事件循环若干秒，让 QTimer 正常触发。"""
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def main() -> None:
    print("=" * 62)
    print(f"共享内存: {probe()}")

    if not game_running():
        print("游戏没在跑或没进赛道 —— 联调中止")
        return

    app = QApplication.instance() or QApplication(sys.argv)
    p = LivePanel()
    p.resize(1480, 900)
    p.show()
    app.processEvents()

    print("\n[1] 连接游戏（走面板的 _connect 真实路径）")
    p._connect()
    if p.live is None:
        print("    连接失败，看 var_hint:", p.var_hint.text())
        return
    st = p.live.static
    print(f"    已连接: {st.carModel} @ {st.track}")
    print(f"    环境信息: {p.var_env.text()}")
    print(f"    按钮状态: {p.btn_conn.text()} / 保存可用={p.btn_save.isEnabled()}")

    print("\n[2] 采集 6 秒，观察仪表与曲线")
    pump(app, 6.0, p)
    s = p.live.stats()
    print(f"    帧数={s['frames']}  圈数={s['laps']}  running={s['running']}")
    print(f"    仪表: 速度={p._stat['speed'].text()} 挡位={p._stat['gear'].text()} "
          f"转速={p._stat['rpm'].text()} 油门={p._stat['gas'].text()} "
          f"刹车={p._stat['brake'].text()} 电量={p._stat['ers'].text()}")
    print(f"    状态栏: {p.var_status.text()}")

    # 曲线数据是否真的进去了
    for key in ("gas", "spd", "gear"):
        it = p._it[key]
        n = 0 if it.xData is None else len(it.xData)
        print(f"    曲线 {key}: {n} 点")

    p.grab().save(str(OUT / "live_real_01.png"))
    print("    截图 -> shots/live_real_01.png")

    print("\n[3] 按圈自动存档开关")
    p.chk_autosave.setChecked(True)
    app.processEvents()
    print(f"    auto_save_dir = {p.live.auto_save_dir}")
    print(f"    提示: {p.var_hint.text()}")

    print("\n[4] 保存数据（整段）")
    before = len(list(DATA.glob("live_*.json")))
    p._save()
    after = len(list(DATA.glob("live_*.json")))
    print(f"    data/ 下 live_*.json: {before} -> {after}")
    print(f"    提示: {p.var_hint.text()}")

    print("\n[5] 断开")
    p._disconnect()
    app.processEvents()
    print(f"    按钮={p.btn_conn.text()}  保存可用={p.btn_save.isEnabled()}")
    print(f"    状态={p.var_status.text()}")

    p.shutdown()
    print("\n联调完成")


if __name__ == "__main__":
    main()
