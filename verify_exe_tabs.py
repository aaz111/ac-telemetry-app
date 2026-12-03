"""exe 全功能自检 —— 用 --tab 参数逐个 Tab 截图，确认打包版每页都能画。

在项目根目录运行：python verify_exe_tabs.py

用程序自身的 --tab/--shot 参数驱动，而不是模拟鼠标点击：
窗口缩放和 DPI 会让按坐标点 Tab 失准（实测点不动）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "AC遥测分析"
EXE = ROOT / "dist" / NAME / f"{NAME}.exe"
SHOTS = ROOT / "shots"

TABS = ["主曲线", "轮胎", "G-G", "赛道俯视", "差值", "实时"]


def main() -> int:
    if not EXE.exists():
        print(f"找不到 {EXE}，先跑 python build_exe.py")
        return 1

    SHOTS.mkdir(exist_ok=True)
    ok_all = True

    for i, name in enumerate(TABS):
        shot = SHOTS / f"exe_tab_{i}_{name}.png"
        shot.unlink(missing_ok=True)
        print(f"[{i}] {name} ...", end=" ", flush=True)
        r = subprocess.run(
            [str(EXE), "--tab", str(i), "--shot", str(shot)],
            cwd=str(EXE.parent), timeout=60,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if shot.exists() and shot.stat().st_size > 20000:
            print(f"OK  ({shot.stat().st_size // 1024} KB)")
        else:
            print(f"失败 (exit={r.returncode})")
            ok_all = False

    print()
    if ok_all:
        print(f"全部 {len(TABS)} 个 Tab 截图成功 -> {SHOTS}")
        return 0
    print("有 Tab 截图失败")
    return 1


if __name__ == "__main__":
    sys.exit(main())
