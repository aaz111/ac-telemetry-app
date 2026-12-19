"""应用内更新（2026-12-19 新增）。

流程：
    1. `fetch_latest()` 先读 GitHub Release 的 `latest.json` 资产（免 API 限流），
       失败再退回 GitHub Releases API；只在远端版本比当前版本新时返回 `UpdateInfo`。
    2. `download_update()` 把安装包流式下载到临时目录，校验 SHA-256 与大小。
    3. `apply_update()` 写一个 PowerShell 更新脚本（等本进程退出 → 静默运行安装器 →
       启动新版 exe），然后由 UI 线程调用 `QApplication.quit()`。

不依赖 Qt：这个模块只做网络 / 校验 / 进程编排，方便在 `--selftest` 里直接测。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from core.app_info import APP_ID, APP_VERSION, REPO_URL

# 安装包命名：AC-Telemetry-Setup-v4.5.2-win64.exe（ASCII，GitHub 资产名用）
SETUP_NAME_FMT = "AC-Telemetry-Setup-v{ver}-win64.exe"
LATEST_JSON_URL = f"{REPO_URL}/releases/latest/download/latest.json"
RELEASES_API = "https://api.github.com/repos/aaz111/ac-telemetry-app/releases/latest"
UPDATE_DIR_NAME = "AC-Telemetry-Update"
USER_AGENT = "ac-telemetry-app-updater"
REQUEST_TIMEOUT = 10
CHUNK = 64 * 1024
APP_INSTALL_DIR_NAME = "AC-Telemetry"
APP_EXE_NAME = "AC遥测分析.exe"

_ASSET_RE = re.compile(r"^AC-Telemetry-Setup-v?([0-9][0-9A-Za-z._-]*)-win64\.exe$", re.I)
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(RuntimeError):
    """更新过程中的可预期错误（网络失败 / 校验失败 / 文件不合法）。"""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str
    sha256: str = ""
    size: int = 0
    notes: str = ""
    published_at: str = ""
    asset_name: str = ""
    # GitHub API 资产端点（api.github.com → release-assets）：github.com 下载地址
    # 不通时（api 可达）用它下载；为空时用 url。
    api_url: str = ""

    @property
    def can_auto_install(self) -> bool:
        """有 SHA-256 的 https 安装包才允许自动下载安装。"""
        return (self.url.lower().startswith("https://")
                and self.url.lower().endswith(".exe")
                and bool(_SHA_RE.match(self.sha256.lower())))


# ---------------------------------------------------------------- 版本比较
def parse_version(value) -> tuple[int, ...]:
    """'v4.5.2' / '4.5.2' → (4, 5, 2)。无法解析时抛 ValueError。"""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", str(value))
    if not m:
        raise ValueError(f"无法解析版本号: {value!r}")
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(latest, current=APP_VERSION) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


# ---------------------------------------------------------------- 解析
def parse_latest_json(data) -> UpdateInfo:
    """校验并解析 latest.json 的内容。格式不对直接抛 UpdateError。"""
    if not isinstance(data, dict):
        raise UpdateError("latest.json 内容不是对象")
    ver = str(data.get("version") or "").strip()
    url = str(data.get("url") or data.get("download_url") or "").strip()
    if not ver or not url:
        raise UpdateError("latest.json 缺少 version 或 url")
    parse_version(ver)
    if not url.lower().startswith("https://"):
        raise UpdateError("更新地址必须是 https")
    if not url.lower().endswith(".exe"):
        raise UpdateError("更新地址不是 .exe 安装包")
    sha = str(data.get("sha256") or "").strip().lower()
    if sha and not _SHA_RE.match(sha):
        raise UpdateError("sha256 格式不对")
    try:
        size = int(data.get("size") or 0)
    except (TypeError, ValueError):
        raise UpdateError("size 不是数字")
    if size < 0:
        raise UpdateError("size 为负数")
    asset_name = Path(urllib.parse.urlparse(url).path).name or SETUP_NAME_FMT.format(ver=ver)
    if not asset_name.lower().endswith(".exe"):
        raise UpdateError("无法确定安装包文件名")
    return UpdateInfo(
        version=ver, url=url, sha256=sha, size=size,
        notes=str(data.get("notes") or ""),
        published_at=str(data.get("published_at") or ""),
        asset_name=asset_name,
    )


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json, application/octet-stream",
    })


def _read_json(opener, url: str, timeout: float):
    with opener(_request(url), timeout=timeout) as resp:
        raw = resp.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise UpdateError(f"响应不是合法 JSON: {e}") from e


def _from_release_api(release, opener, timeout: float) -> UpdateInfo | None:
    """GitHub Releases API 的 /releases/latest 响应 → UpdateInfo（无 sha 时降级）。"""
    if not isinstance(release, dict):
        raise UpdateError("release 响应不是对象")
    tag = str(release.get("tag_name") or "").strip().lstrip("vV")
    try:
        parse_version(tag)
    except ValueError:
        return None
    assets = release.get("assets") or []
    notes = str(release.get("body") or "")
    published = str(release.get("published_at") or "")
    # 同 tag 的 setup 资产（拿到它的 API 端点，供 github.com 不通时下载）
    setup_asset = None
    for a in assets:
        m = _ASSET_RE.match(str(a.get("name") or ""))
        if m and m.group(1) == tag:
            setup_asset = a
            break
    if setup_asset is None:
        for a in assets:
            if _ASSET_RE.match(str(a.get("name") or "")):
                setup_asset = a
                break

    def _api_url(a):
        u = str((a or {}).get("url") or "")
        return u if u.startswith("https://") else ""

    # 优先取同一 release 的 latest.json（带 sha256）：先试浏览器下载地址，
    # 失败再试 API 资产端点（api.github.com → release-assets，可绕开 github.com 被拦）
    for a in assets:
        if str(a.get("name") or "") == "latest.json":
            cands = []
            if str(a.get("browser_download_url") or "").startswith("https://"):
                cands.append(str(a["browser_download_url"]))
            if _api_url(a):
                cands.append(_api_url(a))
            for url in cands:
                try:
                    data = _read_json(opener, url, timeout)
                    info = parse_latest_json(data)
                    if parse_version(info.version) == parse_version(tag):
                        from dataclasses import replace
                        return replace(info, notes=info.notes or notes,
                                       api_url=_api_url(setup_asset))
                except Exception:
                    continue
    # 退一步：直接用 setup exe 资产（没有 sha256 → 只能手动安装）
    if setup_asset is not None:
        name = str(setup_asset.get("name") or "")
        m = _ASSET_RE.match(name)
        url = str(setup_asset.get("browser_download_url") or "")
        if m and url.startswith("https://"):
            try:
                asize = int(setup_asset.get("size") or 0)
            except (TypeError, ValueError):
                asize = 0
            return UpdateInfo(version=tag, url=url, size=asize, notes=notes,
                              published_at=published, asset_name=name,
                              api_url=_api_url(setup_asset))
    return None


def fetch_latest(current: str = APP_VERSION, timeout: float = REQUEST_TIMEOUT,
                 opener=None) -> UpdateInfo | None:
    """
    查最新版本：只有比 current 新才返回 UpdateInfo，否则 None。
    网络错误会包装成 UpdateError 抛出（让 UI 区分"无更新"和"检查失败"）。
    """
    op = opener or urllib.request.urlopen
    errors: list[str] = []
    # 1) latest.json（最新 release 的资产直链，无需 API 配额）
    try:
        data = _read_json(op, LATEST_JSON_URL, timeout)
        info = parse_latest_json(data)
        return info if is_newer(info.version, current) else None
    except Exception as e:
        errors.append(f"latest.json: {type(e).__name__}: {e}")
    # 2) GitHub Releases API
    try:
        rel = _read_json(op, RELEASES_API, timeout)
        info = _from_release_api(rel, op, timeout)
        if info is None:
            raise UpdateError("release 里没有可用的安装包")
        return info if is_newer(info.version, current) else None
    except Exception as e:
        errors.append(f"api: {type(e).__name__}: {e}")
    raise UpdateError("；".join(errors))


# ---------------------------------------------------------------- 下载 / 校验
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def update_dir() -> Path:
    # 测试/自检可显式指定目录（DSH_UPDATE_DIR），避免依赖运行环境里的临时目录可写性
    override = os.environ.get("DSH_UPDATE_DIR")
    if override:
        d = Path(override)
        d.mkdir(parents=True, exist_ok=True)
        return d
    # 不用 tempfile.gettempdir() 作唯一来源：打包版里实测它可能退回 cwd
    # （dist/AC遥测分析/tmp* —— 自检生成的临时目录就跑进了 exe 目录）。
    # 优先环境变量 → %LOCALAPPDATA%\Temp → tempfile.gettempdir()。
    base: Path | None = None
    for var in ("TEMP", "TMP", "TMPDIR"):
        v = os.environ.get(var)
        if v and Path(v).is_dir():
            base = Path(v)
            break
    if base is None:
        local = os.environ.get("LOCALAPPDATA")
        cand = (Path(local) / "Temp") if local else (Path.home() / "AppData" / "Local" / "Temp")
        try:
            cand.mkdir(parents=True, exist_ok=True)
            base = cand
        except OSError:
            base = Path(tempfile.gettempdir())
    d = base / UPDATE_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def download_update(info: UpdateInfo, dest_dir: Path | None = None,
                    progress=None, opener=None, timeout: float = 60.0,
                    allow_insecure: bool = False) -> Path:
    """
    下载安装包到 dest_dir（默认 %TEMP%/AC-Telemetry-Update），
    边下边算 SHA-256；大小或哈希不符时删除半成品并抛 UpdateError。

    progress(done_bytes, total_bytes) — total 未知时为 0。
    """
    src = info.api_url or info.url
    if not allow_insecure and not src.lower().startswith("https://"):
        raise UpdateError("拒绝下载非 https 的更新地址")
    name = info.asset_name or Path(urllib.parse.urlparse(info.url).path).name
    if not name.lower().endswith(".exe") or "/" in name or "\\" in name:
        raise UpdateError("更新包文件名不合法")
    d = Path(dest_dir) if dest_dir else update_dir()
    d.mkdir(parents=True, exist_ok=True)
    dest = d / name
    tmp = d / (name + ".part")
    # 清掉上次残留的同名文件：本次下载/校验失败后目录里不能留下一个“看起来能用”的旧包
    dest.unlink(missing_ok=True)
    op = opener or urllib.request.urlopen
    h = hashlib.sha256()
    total = 0
    try:
        with op(_request(src), timeout=timeout) as resp:
            length = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
            expected = info.size or (int(length) if length and str(length).isdigit() else 0)
            content_type = ""
            if getattr(resp, "headers", None):
                content_type = str(resp.headers.get("Content-Type") or "")
            if "text/html" in content_type.lower():
                raise UpdateError("下载地址返回的是网页而不是安装包")
            with open(tmp, "wb") as fh:
                while True:
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    fh.write(block)
                    h.update(block)
                    total += len(block)
                    if progress:
                        progress(total, expected)
    except UpdateError:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"下载失败: {e}") from e
    digest = h.hexdigest()
    if info.size and total != info.size:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"文件大小不符（{total} != {info.size}），已删除下载文件")
    if info.sha256:
        if digest != info.sha256.lower():
            tmp.unlink(missing_ok=True)
            raise UpdateError("SHA-256 校验失败，已删除下载的文件")
    else:
        tmp.unlink(missing_ok=True)
        raise UpdateError("服务端未提供 SHA-256，拒绝自动安装")
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- 安装编排
def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def current_exe() -> Path | None:
    """打包运行时返回当前 exe；源码运行（python app.py）返回 None。"""
    if is_frozen():
        return Path(sys.executable).resolve()
    return None


def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / APP_INSTALL_DIR_NAME


def installed_exe_path() -> Path | None:
    """找安装后的 exe：优先读卸载注册表的 InstallLocation，再退回默认安装目录。"""
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = winreg.OpenKey(
                    root,
                    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                    f"\\{APP_ID}_is1")
            except OSError:
                continue
            try:
                loc, _ = winreg.QueryValueEx(key, "InstallLocation")
            finally:
                key.Close()
            if loc:
                exe = Path(str(loc)) / APP_EXE_NAME
                if exe.exists():
                    return exe
    except Exception:
        pass
    exe = default_install_dir() / APP_EXE_NAME
    return exe if exe.exists() else None


def target_exe_path() -> Path:
    """更新安装完成后应该启动的 exe：注册表安装位置 > 当前运行目录 > 默认安装目录。"""
    p = installed_exe_path()
    if p is not None:
        return p
    cur = current_exe()
    if cur is not None and cur.name.lower() == APP_EXE_NAME.lower():
        return cur
    return default_install_dir() / APP_EXE_NAME


def _ps_quote(value) -> str:
    """PowerShell 单引号字面量（内部单引号写成两个）。"""
    return "'" + str(value).replace("'", "''") + "'"


def build_apply_script(setup_path: Path, exe_path: Path, pid: int | None = None,
                       log_path: Path | None = None) -> str:
    """
    生成更新脚本：等主进程退出 → 静默运行安装器（等待结束）→ 启动新版 exe。
    写日志到 %TEMP%/AC-Telemetry-Update/apply_update.log，方便排查静默安装失败。
    """
    setup = Path(setup_path).resolve()
    exe = Path(exe_path).resolve()
    log = Path(log_path) if log_path else update_dir() / "apply_update.log"
    wait_part = ""
    if pid:
        wait_part = (
            f"    try {{ Wait-Process -Id {int(pid)} -Timeout 90 -ErrorAction SilentlyContinue }} "
            f"catch {{ }}\n"
            f"    Start-Sleep -Milliseconds 600\n"
        )
    return (
        "$ErrorActionPreference = 'Stop'\n"
        f"$logPath = {_ps_quote(log)}\n"
        "try {\n"
        + wait_part +
        f"    $p = Start-Process -FilePath {_ps_quote(setup)} "
        "-ArgumentList '/SILENT','/NORESTART','/CLOSEAPPLICATIONS' -PassThru -Wait\n"
        "    \"setup exit=$($p.ExitCode)\" | Out-File -LiteralPath $logPath -Append -Encoding utf8\n"
        f"    if ($p.ExitCode -eq 0 -and (Test-Path -LiteralPath {_ps_quote(exe)})) {{\n"
        f"        Start-Process -FilePath {_ps_quote(exe)}\n"
        "    }\n"
        "} catch {\n"
        "    ($_ | Out-String) | Out-File -LiteralPath $logPath -Append -Encoding utf8\n"
        "}\n"
    )


def spawn_flags() -> int:
    """启动更新脚本（PowerShell）用的进程创建标志。

    ⚠ 只能加 CREATE_NO_WINDOW，**不要加 DETACHED_PROCESS(0x8)**：
    实测（2026-12-19）CREATE_NO_WINDOW | DETACHED_PROCESS 下 PowerShell 5.1 进程
    会被创建，但脚本根本不执行（marker 文件没生成、apply_update.log 没有）→
    应用内更新静默失败。单独 CREATE_NO_WINDOW 正常。
    """
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def apply_update(setup_path: Path, exe_path: Path, pid: int | None = None,
                 spawn=None) -> Path:
    """
    写好并后台启动更新脚本（不等待）。调用方随后应立即退出主程序
    （QApplication.quit()）。返回脚本路径。
    """
    setup = Path(setup_path)
    if not setup.is_file() or setup.suffix.lower() != ".exe":
        raise UpdateError("更新安装包不存在或不是 .exe")
    d = update_dir()
    log = d / "apply_update.log"
    script = d / f"apply_update_{os.getpid()}.ps1"
    script.write_text(
        build_apply_script(setup, Path(exe_path), pid=os.getpid() if pid is None else pid,
                           log_path=log),
        encoding="utf-8-sig",
    )
    flags = spawn_flags()
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-WindowStyle", "Hidden", "-File", str(script)]
    run = spawn or subprocess.Popen
    try:
        run(cmd, creationflags=flags, close_fds=True)
    except OSError as e:
        raise UpdateError(f"无法启动更新脚本: {e}") from e
    return script
