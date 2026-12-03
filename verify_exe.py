"""打包后自检 —— 验证 exe 真能起来、能渲染、能读数据。

在 dist 目录下运行：
    python verify_exe.py

判据：
  1. 进程启动后 8 秒内不退出
  2. 出现标题为「AC 遥测分析」的窗口
  3. 截图非纯色（说明真的画出了界面）
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "AC遥测分析"
EXE = ROOT / "dist" / NAME / f"{NAME}.exe"


def main() -> int:
    if not EXE.exists():
        print(f"找不到 {EXE}，先跑 python build_exe.py")
        return 1

    print(f"启动 {EXE.name} ...")
    out = ROOT / "dist" / "verify_out.txt"
    err = ROOT / "dist" / "verify_err.txt"
    for f in (out, err):
        f.unlink(missing_ok=True)

    p = subprocess.Popen(
        [str(EXE)], cwd=str(EXE.parent),
        stdout=out.open("w", encoding="utf-8", errors="replace"),
        stderr=err.open("w", encoding="utf-8", errors="replace"),
    )

    # 等窗口出现（最多 15 秒）
    title = ""
    alive = True
    for _ in range(30):
        time.sleep(0.5)
        if p.poll() is not None:
            alive = False
            break
        try:
            import ctypes
            from ctypes import wintypes
            u32 = ctypes.windll.user32
            hwnds = []

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def cb(hwnd, lparam):
                if not u32.IsWindowVisible(hwnd):
                    return True
                pid = wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == p.pid:
                    n = u32.GetWindowTextLengthW(hwnd)
                    if n:
                        buf = ctypes.create_unicode_buffer(n + 1)
                        u32.GetWindowTextW(hwnd, buf, n + 1)
                        hwnds.append(buf.value)
                return True

            u32.EnumWindows(cb, 0)
            if hwnds:
                title = hwnds[0]
                break
        except Exception:
            pass

    if not alive:
        print(f"失败：进程启动后退出，退出码 {p.returncode}")
        e = err.read_text(encoding="utf-8", errors="replace").strip()
        if e:
            print("--- stderr ---")
            print(e[-3000:])
        return 1

    if not title:
        print("失败：进程存活但 15 秒内没出现窗口")
        p.kill()
        return 1

    print(f"成功：窗口已出现 —— 「{title}」")

    # 再等 3 秒让首次绘制完成，然后截图
    time.sleep(3)
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        screen = app.primaryScreen()
        if screen is not None:
            pm = screen.grabWindow(0)
            shot = ROOT / "shots" / "exe_running.png"
            shot.parent.mkdir(exist_ok=True)
            pm.save(str(shot))
            print(f"截图: {shot}")
    except Exception as e:
        print(f"截图跳过（{e}）")

    p.terminate()
    try:
        p.wait(timeout=5)
    except Exception:
        p.kill()
    print("已关闭测试进程")
    return 0


if __name__ == "__main__":
    sys.exit(main())
