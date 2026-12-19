"""一键构建 Windows 安装包（Inno Setup 6）+ 应用内更新元数据 latest.json。

用法：
    python build_installer.py              # 先 build_exe.py --release，再构建安装包
    python build_installer.py --skip-exe   # 复用 dist/AC遥测分析 现有产物（仍会重建 staging）
    python build_installer.py --notes "..." # 覆盖 latest.json 的更新说明

产物（dist/）：
    AC-Telemetry-Setup-v4.5.2-win64.exe   安装程序（按用户安装，默认 %LOCALAPPDATA%\\Programs\\AC-Telemetry）
    AC-Telemetry-v4.5.2-win64.zip         便携版 zip（build_exe.py --release 产出）
    latest.json                           应用内更新用的元数据（version/url/sha256/size/notes/published_at）

安装包本身不带签名（没有代码签名证书）→ 首次运行会有 SmartScreen 提示，属预期。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

from core.app_info import APP_VERSION, REPO_URL  # noqa: E402
from core.updater import SETUP_NAME_FMT, parse_latest_json  # noqa: E402

DIST = ROOT / "dist"
BUILD = ROOT / "build"
NAME = "AC遥测分析"
EXE_NAME = "AC遥测分析.exe"
STAGE = BUILD / "installer_stage"
ISS = ROOT / "installer" / "ac-telemetry.iss"

# staging 排除的目录：个人数据 / 导出物（发布版本来就不含，再排除一次防误打）
EXCLUDED_DIRS = {"data", "records", "exports", "shots", "probes"}

DEFAULT_NOTES = (
    "Windows 安装程序（按用户安装，默认 %LOCALAPPDATA%\\Programs\\AC-Telemetry，"
    "自动创建桌面与开始菜单快捷方式、提供卸载入口）；"
    "应用内更新（设置页「检查更新」/启动时自动检查、SHA-256 校验、静默安装并重启）。"
)


def fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def find_iscc() -> Path | None:
    cands: list[Path] = []
    w = shutil.which("ISCC") or shutil.which("iscc")
    if w:
        cands.append(Path(w))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(Path(local) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    cands += [
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for c in cands:
        if c.is_file():
            return c
    return None


def prepare_stage() -> int:
    """把 dist/AC遥测分析 的程序文件复制到 build/installer_stage，返回字节数。

    2026-12-19：只按白名单复制（exe + _internal + 可能的 assets/）。
    之前整目录复制后再扫 json —— 但 verify_exe_features 跑完 selftest 会在
    dist/AC遥测分析 里留下 tmp*/att.json、records/ui_state.json 等测试产物，
    导致安装包构建被这些临时文件卡住（而且镜像的是测试残留，不是发布内容）。
    """
    src = DIST / NAME
    if not (src / EXE_NAME).is_file():
        raise SystemExit(f"找不到 {src / EXE_NAME}，请先运行 python build_exe.py --release")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True, exist_ok=True)

    shutil.copy2(src / EXE_NAME, STAGE / EXE_NAME)
    for d in ("_internal", "assets"):
        s = src / d
        if s.is_dir():
            shutil.copytree(s, STAGE / d, dirs_exist_ok=True)
    # 除上述程序文件外，dist 里的一律不进安装包（data/records/exports/tmp* 等）

    # 安全：与 build_exe.py --release 同标准 —— staging 不能有 json
    bad = [p for p in STAGE.rglob("*.json")]
    if bad:
        print(f"✗ staging 里有 {len(bad)} 个 json（个人数据？），拒绝打安装包：")
        for p in bad[:5]:
            print(f"    {p.relative_to(STAGE)}")
        raise SystemExit(1)
    for d in EXCLUDED_DIRS:
        if (STAGE / d).exists():
            print(f"✗ staging 里混入了 {d}/，拒绝打安装包")
            raise SystemExit(1)
    total = sum(p.stat().st_size for p in STAGE.rglob("*") if p.is_file())
    n = sum(1 for p in STAGE.rglob("*") if p.is_file())
    print(f"staging: {n} 个文件, {fmt_size(total)}（已排除 data/records/exports/shots/probes）")
    return total


def run_iscc(iscc: Path, version: str) -> Path:
    setup = DIST / SETUP_NAME_FMT.format(ver=version)
    setup.unlink(missing_ok=True)
    cmd = [str(iscc), "/Q", f"/DAppVersion={version}", str(ISS)]
    print(f"执行: {' '.join(cmd)}")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit(f"ISCC 编译失败，退出码 {r.returncode}")
    if not setup.is_file() or setup.stat().st_size < 1024 * 1024:
        raise SystemExit(f"ISCC 返回成功但安装包缺失/过小: {setup}")
    return setup


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_latest(setup: Path, version: str, notes: str, published_at: str = "") -> tuple[Path, str, int]:
    digest = sha256_file(setup)
    size = setup.stat().st_size
    url = f"{REPO_URL}/releases/download/v{version}/{setup.name}"
    if not published_at:
        published_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = {
        "version": version,
        "url": url,
        "sha256": digest,
        "size": size,
        "notes": notes,
        "published_at": published_at,
    }
    out = DIST / "latest.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 用更新器自己的解析/校验逻辑再确认一遍格式可用
    info = parse_latest_json(json.loads(out.read_text(encoding="utf-8")))
    assert info.version == version and info.can_auto_install, "latest.json 自检失败"
    return out, digest, size


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="构建 AC 遥测分析 Windows 安装包与 latest.json")
    ap.add_argument("--skip-exe", action="store_true",
                    help="不重跑 build_exe.py --release，复用 dist/AC遥测分析")
    ap.add_argument("--notes", default=DEFAULT_NOTES, help="latest.json 里的更新说明")
    ap.add_argument("--published-at", default="", help="覆盖 published_at（UTC ISO8601）")
    args = ap.parse_args()

    version = APP_VERSION
    print("=" * 64)
    print(f"AC 遥测分析 —— 构建安装包 v{version}")
    print("=" * 64)

    iscc = find_iscc()
    if iscc is None:
        print("✗ 找不到 Inno Setup 6 的 ISCC.exe。")
        print("  安装：winget install --id JRSoftware.InnoSetup --exact")
        print("  或从 https://jrsoftware.org/isdl.php 下载安装后重试。")
        return 1

    t0 = time.time()
    if not args.skip_exe:
        print("→ 运行 build_exe.py --release ...")
        r = subprocess.run([sys.executable, str(ROOT / "build_exe.py"), "--release"], cwd=str(ROOT))
        if r.returncode != 0:
            print(f"✗ build_exe.py 失败，退出码 {r.returncode}")
            return r.returncode
    else:
        print("→ --skip-exe：复用现有 dist/AC遥测分析")

    prepare_stage()
    setup = run_iscc(iscc, version)
    latest, digest, size = write_latest(setup, version, args.notes, args.published_at)

    print()
    print(f"构建完成，耗时 {time.time() - t0:.0f}s")
    print(f"  安装包: {setup}  ({fmt_size(size)})")
    print(f"  SHA-256: {digest}")
    print(f"  元数据: {latest}")
    print(f"  安装目录（默认）: %LOCALAPPDATA%\\Programs\\AC-Telemetry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
