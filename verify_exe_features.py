"""
打包版功能自检 —— 验证**本次改动**真的进了 exe（2026-12-03 新增）。

为什么需要这个
--------------
`verify_exe.py` 只验证「窗口能出现、截图非纯色」，属于冒烟测试。
但源码改了、忘了重新打包时，旧 exe 照样能通过冒烟测试 ——
用户会遇到"改动没进 exe"（本脚本就是因为这个问题才写的）。

三层验证
--------
1. **能力自检**（`--selftest`，不建窗口）：新模块、新控件、新方法在不在
2. **聚焦截图**（`--focus`，建窗口）：点击放大在打包版里真的能画出来
3. **冒烟**：交给 `verify_exe.py`

判据不能只看"能启动"，要看**只有新代码才有的具体特征值**
（比如 `monza=3750`，旧版本给不出来）。

用法：
    python build_exe.py
    python verify_exe_features.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "AC遥测分析"
EXE = ROOT / "dist" / NAME / f"{NAME}.exe"

EXPECT = [
    "SELFTEST ai_line",
    "SELFTEST trackpanel_ai_checkbox",
    "SELFTEST focus_zoom",
    "SELFTEST map_road_mask",
    "SELFTEST axis_align",         # 横轴对齐（2026-12-03）
    "SELFTEST zoom_limit",         # 缩放 1x~10x（2026-12-03）
    "SELFTEST y_axis_lock",        # 纵轴锁定（2026-12-03）
    "SELFTEST sector_follow_zoom", # sector 跟随缩放（2026-12-03）
    "SELFTEST mini_sector",        # 25 段 mini sector（2026-12-03）
]


def run_selftest() -> tuple[bool, str]:
    print("[1/2] 能力自检（--selftest，不建窗口）")
    try:
        r = subprocess.run(
            [str(EXE), "--selftest"], cwd=str(EXE.parent),
            capture_output=True, text=True, timeout=120,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        print("  失败：超时（120s）")
        return False, ""

    out = (r.stdout or "") + (r.stderr or "")
    ok = True
    for tag in EXPECT:
        if tag in out and "FAIL" not in out.split(tag, 1)[1][:40]:
            print(f"  ✓ {tag}")
        else:
            print(f"  ✗ {tag}  缺失或失败")
            ok = False
    if r.returncode != 0:
        print(f"  exe 退出码 {r.returncode}")
        ok = False
    return ok, out


def run_focus_shot() -> bool:
    """
    在打包版里真的触发一次「点击放大」并截图。

    用 `--file interlagos` 指定有数据的圣保罗数据（自动加载总是取
    第一个文件，可能是个只有 184 帧的空档）。
    `--focus gear` 让程序自己聚焦「挡位 / 速度」，截图里应只见这一张。
    """
    print("\n[2/2] 聚焦截图（--file + --focus）")
    shot = ROOT / "shots" / "exe_focus_verify.png"
    shot.unlink(missing_ok=True)

    try:
        p = subprocess.Popen(
            [str(EXE), "--file", "interlagos", "--tab", "0",
             "--focus", "gear", "--shot", str(shot)],
            cwd=str(EXE.parent),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        print(f"  启动失败: {e}")
        return False

    ok = False
    for _ in range(60):          # 最多等 30 秒
        time.sleep(0.5)
        if shot.exists() and shot.stat().st_size > 5000:
            ok = True
            break
        if p.poll() is not None and not shot.exists():
            break
    try:
        p.terminate()
        p.wait(timeout=5)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass

    if ok:
        print(f"  ✓ 截图 %s（%d KB）"
              % (shot.name, shot.stat().st_size // 1024))
    else:
        print("  ✗ 未生成截图 —— 聚焦功能可能没进 exe")
    return ok


def main() -> int:
    if not EXE.exists():
        print(f"找不到 {EXE}\n先跑 python build_exe.py")
        return 1

    print(f"目标: {EXE}")
    print(f"打包时间: {time.strftime('%Y-%m-%d %H:%M:%S',
                                     time.localtime(EXE.stat().st_mtime))}")
    print()

    ok1, _ = run_selftest()
    ok2 = run_focus_shot()

    print()
    if ok1 and ok2:
        print("✓ 打包版包含本次改动，聚焦功能可用")
        return 0
    print("✗ 打包版缺少改动或聚焦失效 —— 重新跑 python build_exe.py")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
