"""一键打包成 exe。

用法：
    python build_exe.py              # 打包，并附带 data/（含示例遥测）
    python build_exe.py --no-data    # 打包，不带 data/（体积小 120MB）

产物：dist/AC遥测分析/AC遥测分析.exe（onedir 模式，启动快）

为什么用 onedir 而不是 onefile：
  onefile 每次启动都要把 PySide6 的 DLL 解压到临时目录，首启要 5~10 秒；
  onedir 直接加载，秒开。分发时整个文件夹一起给即可。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "AC遥测分析"


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def _kill_running_exe() -> int:
    """
    结束还开着的「AC遥测分析.exe」。

    Windows 会锁住正在运行的程序及其 .pyd，删 dist/ 前必须先关掉。
    返回结束掉的进程数。
    """
    n = 0
    try:
        import subprocess as sp
        r = sp.run(["taskkill", "/F", "/IM", f"{NAME}.exe"],
                   capture_output=True, text=True)
        if r.returncode == 0:
            n = r.stdout.count("SUCCESS") or 1
            print(f"  已关闭运行中的 {NAME}.exe")
    except Exception:
        pass
    return n


def main() -> int:
    with_data = "--no-data" not in sys.argv
    # --release：打包用于公开发布。强制不带 data/，且不复制 records/
    release = "--release" in sys.argv
    if release:
        with_data = False

    print("=" * 60)
    print("AC 遥测分析 —— 打包成 exe")
    if release:
        print("模式: RELEASE（不含任何个人数据）")
    else:
        print(f"附带 data/ 目录: {'是' if with_data else '否'}")
    print("=" * 60)

    spec = ROOT / "ac_telemetry.spec"
    if not spec.exists():
        print(f"找不到 {spec}")
        return 1

    # 清掉上次的产物，避免残留文件混进来
    #
    # ⚠ 先杀掉还开着的 exe 进程：Windows 上正在运行的程序会锁住
    # _internal 里的 .pyd，shutil.rmtree 删不掉，PyInstaller 会以
    # `PermissionError: [WinError 5] 拒绝访问: ..._internal\numpy\...pyd`
    # 失败。实测踩到过一次（自己验证时留下的 exe 没关干净）。
    _kill_running_exe()
    for d in (DIST, BUILD):
        if d.exists():
            print(f"清理 {d.name}/")
            for attempt in range(3):
                try:
                    shutil.rmtree(d, ignore_errors=False)
                    break
                except PermissionError as e:
                    if attempt == 2:
                        print(f"  清理失败（文件被占用）: {e}")
                        print("  请手动关闭所有「AC遥测分析」窗口后重试")
                        return 1
                    print(f"  文件被占用，等 1 秒重试（{attempt + 1}/3）")
                    time.sleep(1.0)
                    _kill_running_exe()
            else:
                pass

    t0 = time.time()
    cmd = [sys.executable, "-m", "PyInstaller", str(spec),
           "--noconfirm", "--clean", "--log-level", "WARN"]
    print(f"执行: {' '.join(cmd[1:])}\n")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        print(f"\n打包失败，退出码 {r.returncode}")
        return r.returncode

    exe = DIST / NAME / f"{NAME}.exe"
    if not exe.exists():
        print(f"\n打包命令成功但找不到 {exe}")
        return 1

    # 把 data/ 复制到 exe 同级目录 —— 程序运行时从 exe 同级读 data/
    src_data = ROOT / "data"
    dst_data = DIST / NAME / "data"
    if with_data and src_data.exists():
        print(f"\n复制数据目录 -> {dst_data.name}/")
        if dst_data.exists():
            shutil.rmtree(dst_data, ignore_errors=True)
        shutil.copytree(src_data, dst_data)
        n = len(list(dst_data.rglob("*.json")))
        print(f"  已复制 {n} 个 json")
    else:
        # 至少建个空 data/，程序第一次启动时自己往里写
        dst_data.mkdir(parents=True, exist_ok=True)

    # 历史最快记录也要一起带过去（用户已有成绩不该丢）
    #
    # ⚠ `--release` 模式**绝不复制 records/**：那是个人成绩。
    # 发布包只留空目录，程序首次运行时自己建。
    src_rec = ROOT / "records"
    dst_rec = DIST / NAME / "records"
    if not release and src_rec.exists() and any(src_rec.iterdir()):
        print(f"复制历史记录 -> {dst_rec.name}/")
        if dst_rec.exists():
            shutil.rmtree(dst_rec, ignore_errors=True)
        shutil.copytree(src_rec, dst_rec)
    else:
        if dst_rec.exists():
            shutil.rmtree(dst_rec, ignore_errors=True)
        dst_rec.mkdir(parents=True, exist_ok=True)
        if release:
            print("release 模式：不复制 records/（个人成绩）")

    # release 模式下再确认一次：data/ 里不能有任何 json，records/ 必须为空
    if release:
        leak = list((DIST / NAME / "data").rglob("*.json")) + \
               list((DIST / NAME / "records").rglob("*.json"))
        if leak:
            print(f"\n✗ 发布包里有 {len(leak)} 个数据文件，拒绝产出：")
            for p in leak[:5]:
                print(f"    {p.relative_to(DIST / NAME)}")
            return 1
        print("  ✓ 已确认无个人数据")

    total = dir_size(DIST / NAME)
    print(f"\n打包完成，耗时 {time.time() - t0:.0f}s")
    print(f"  可执行文件: {exe}")
    print(f"  文件大小  : {fmt_size(exe.stat().st_size)}")
    print(f"  整个目录  : {fmt_size(total)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
