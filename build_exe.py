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

# 控制台可能是 GBK（中文 Windows 默认），脚本里的 ✓ ⚑ ✗ 这类符号
# 会抛 UnicodeEncodeError 中断打包（实测踩到：`_rescue_dist_data`
# 打印 ⚑ 时崩，导致打包在"抢救数据"这一步就退出）。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "AC遥测分析"

# 发布 zip 的文件名用 **ASCII**（2026-12-08 踩到）
# ----------------------------------------------
# 中文名 `AC遥测分析-v2.9.21-win64.zip` 在 GitHub 的 uploads API 上会被
# 截成 `AC.-v2.9.21-win64.zip`（"遥测分析" 整段丢失）—— URL 参数里的
# 非 ASCII 无论怎么百分号编码，GitHub 都还原不回来（实测两次都失败）。
# 而历史上 v2.1.0 的资产名正是 `AC-Telemetry-v2.1.0-win64.zip`，
# 说明沿用这个 ASCII 命名才是对的。exe 本身仍用中文名（用户可见）。
ZIP_NAME = "AC-Telemetry"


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


def _rescue_dist_data() -> int:
    """
    清理 dist/ 之前，把只存在于 dist 里的采集数据复制回工作区 data/。

    **为什么需要这个**（2026-12-04 事故）
    ------------------------------------
    打包版的 `app_root()` 是 exe 所在目录，所以用打包版跑采集时，
    数据直接写进 `dist/AC遥测分析/data/`。如果用户还没把数据拷出来，
    那它就是**唯一副本**，而本脚本第一步就是 `清理 dist/` —— 直接删光。

    实测事故：用户新鲜的 touristenfahrten 3 圈实测（21.94 MB）只有
    dist 里一份，工作区那份是我复制去做验证的临时副本且已删除。
    结果两边都没了，回收站和卷影副本也都没有，完全无法恢复。

    现在的策略：**把 dist/data 下的 json 全部镜像回工作区**，
    工作区已有的跳过（保留工作区版本）。这样 dist 永远不会是唯一副本。

    返回抢救的文件数。
    """
    src = DIST / NAME / "data"
    if not src.exists():
        return 0
    dst_root = ROOT / "data"
    n = 0
    rescued = []
    try:
        for p in src.rglob("*.json"):
            rel = p.relative_to(src)
            target = dst_root / rel
            if target.exists():
                continue        # 工作区已有，不覆盖
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            n += 1
            rescued.append(str(rel))
    except Exception as e:
        print(f"  ⚠ 抢救 dist 数据时出错: {e}")
    if n:
        print(f"\n⚑ 抢救 {n} 个只存在于 dist 的采集文件 -> data/")
        for r in rescued[:10]:
            print(f"    {r}")
        if len(rescued) > 10:
            print(f"    … 另有 {len(rescued) - 10} 个")
        print("  （这些文件原本会被「清理 dist/」删掉）")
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

    # ⚠⚠ 清理 dist/ 之前**先抢救只存在于 dist 里的采集数据**。
    #
    # 2026-12-04 事故：用户新鲜的 touristenfahrten 3 圈实测数据只放在
    # `dist/AC遥测分析/data/` 里（工作区 data/ 里那份是我复制出来做验证的
    # 临时副本，验证完删了），紧接着跑本脚本 —— 第一步 `清理 dist/` 把
    # 唯一原件也删了。数据 21.94 MB，回收站和卷影都没有，无法恢复。
    #
    # 现在：清理前把 dist/data 下**工作区没有的** json 复制回工作区 data/，
    # 这样 dist 里的数据永远不会是唯一副本。
    _rescue_dist_data()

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

    # release 模式顺便打 zip：打包和压缩在同一流程里，
    # 避免"打包时干净、几小时后手动压缩时 dist/data 已被测试数据污染"。
    # 2026-12-03 实际踩到：20:08 打包干净，之后又跑了实时采集，
    # 20:45 手动 Compress-Archive 把 10 个个人数据文件一起打进了发布包。
    if release:
        ver = _read_version()
        zip_path = DIST / f"{ZIP_NAME}-v{ver}-win64.zip"
        if zip_path.exists():
            zip_path.unlink()
        print(f"\n压缩发布包 -> {zip_path.name}")
        shutil.make_archive(str(zip_path.with_suffix("")), "zip",
                            root_dir=str(DIST), base_dir=NAME)
        if not zip_path.exists():
            print("  ✗ 压缩失败")
            return 1
        # 压缩后再验一次：zip 里不能有任何 json
        import zipfile
        with zipfile.ZipFile(zip_path) as zf:
            bad = [n for n in zf.namelist() if n.lower().endswith(".json")]
        if bad:
            print(f"  ✗ zip 里有 {len(bad)} 个 json，删除该包：")
            for n in bad[:5]:
                print(f"      {n}")
            zip_path.unlink()
            return 1
        print(f"  ✓ 已确认 zip 无个人数据")
        print(f"  {zip_path.name}  {fmt_size(zip_path.stat().st_size)}")

    return 0


def _read_version() -> str:
    """从 core/app_info.py 读 APP_VERSION（唯一版本源）。

    2026-12-19 修：以前从 app.py 找 `__version__ = ...`，而 app.py 写的是
    `__version__ = APP_VERSION`（引用而非字面量）→ 返回字符串 "APP_VERSION"，
    发布 zip 被命名成 `AC-Telemetry-vAPP_VERSION-win64.zip`。现在直接导入常量。
    """
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from core.app_info import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        pass
    try:
        import re
        txt = (ROOT / "core" / "app_info.py").read_text(encoding="utf-8")
        m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', txt)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "0.0.0"


if __name__ == "__main__":
    sys.exit(main())
