"""
读取 Assetto Corsa 车辆 data 目录里的配置（只读；找不到返回 None）。

为什么需要读文件（2026-12-18）
------------------------------
AC 共享内存（physics/graphics/static）里**没有**下面两个字段：

1. **实际挡位数** —— static 只有 maxRpm/各种上限，没有"几挡"。
   `physics.gear` 只能读到当前挡；不到最高挡时从遥测看不出总挡数。
   → 读 `drivetrain.ini` 的 `[GEARS] COUNT=`（或数 `GEAR_1..GEAR_n`）。
2. **单圈可用电量** —— 遥测只有 `ersMaxJ`（电池总容量，J）和
   `ersCharge`（当前电量 0..1），没有「每圈配额」。
   → 读 `ers.ini` 的 `[KINETIC] MAX_KJ_PER_LAP=`（实测 gp_2026_sf26 = 7000 kJ）。

⚠ **data.acd 优先于 data/ 目录（2026-12-23 实测修复）**：AC 游戏实际加载车辆目录里的
打包文件 `data.acd`，`data/` 目录只有在没有 `data.acd` 时才生效（或者用户手动开了
unpacked data）。实测 w17 / rb22 / sf26 三台车游戏里单圈可用电量一致（都是 7000 kJ）：
  - sf26：没有 data.acd，`data/ers.ini` = 7000 → 旧逻辑正确；
  - rb22：有 data.acd（里面 = 7000），但 `data/ers.ini` = 8000（过期/被改过）→ 旧逻辑
    读 data/ 得 8000，电量比例算错；
  - w17：只有 data.acd（无 data/ 目录）→ 旧逻辑读不到配额，退回燃油百分比，算错。
现在 `car_data_text()` 先解析 `data.acd`（纯标准库实现见下），acd 里没有该文件
或解析失败时才退回 `data/` 目录。都读不到时调用方仍按原样退回（挡位退回"会话里见过
的最高挡"，电量退回 fuel/maxFuel）。

解析只用极简直读（只认 `[SECTION]` 下的 `key=value`，`;` 后为注释），
不引入额外依赖。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .track_map import ac_root


def car_data_dir(car_model: str) -> Path | None:
    """`content/cars/<car_model>/data` 目录；不存在返回 None。"""
    if not car_model:
        return None
    root = ac_root()
    if root is None:
        return None
    d = root / "content" / "cars" / str(car_model) / "data"
    return d if d.is_dir() else None


def car_dir(car_model: str) -> Path | None:
    """`content/cars/<car_model>` 目录（里面可能有 data.acd / data/）；不存在返回 None。"""
    if not car_model:
        return None
    root = ac_root()
    if root is None:
        return None
    d = root / "content" / "cars" / str(car_model)
    return d if d.is_dir() else None


# ---------------------------------------------------------------- data.acd 读取
# AC 游戏实际加载打包的 data.acd（没有才用 data/ 目录）——实测见文件头说明。
# 格式（公开逆向 + acd.py 库核对；这里纯标准库实现，不引第三方依赖）：
#   [可选 4B 签名 \xa9\xfb\xff\xff + 4B 填充] 之后循环：
#     u32 name_len; name(ascii, 无 \0); u32 dword_len; dword_len*4 字节
#   每个文件内容按**每个明文字节占 4 字节**存放（低位字节 + 3 个 0），并按车辆文件夹名
#   小写生成的循环 ASCII key 做 (byte - key[i]) % 256 加密。


def _acd_crypt_key(folder_name: str) -> bytes:
    """data.acd 循环 key（车辆文件夹名小写 → 8 段小算法 → "a-b-c-..." 字节串）。"""
    name = str(folder_name or "").lower().encode("ascii", "ignore")
    n = len(name)
    if n < 2:
        return b""
    try:
        parts = [sum(name)]
        num = 0
        for i in range(0, n - 1, 2):
            num = num * name[i] - name[i + 1]
        parts.append(num)
        num = 0
        for i in range(1, n - 3, 3):
            num *= name[i]
            num = int(num / (name[i + 1] + 27))
            num -= 27 + name[i - 1]
        parts.append(num)
        num = 131
        for i in range(1, n):
            num -= name[i]
        parts.append(num)
        num = 66
        for i in range(1, n - 4, 4):
            num = num * (name[i] + 15) * (name[i - 1] + 15) + 22
        parts.append(num)
        num = 101
        for i in range(0, n - 2, 2):
            num -= name[i]
        parts.append(num)
        num = 171
        for i in range(0, n - 2, 2):
            num = num % name[i]
        parts.append(num)
        num = 171
        for i in range(n - 1):
            num = int(num / name[i]) + name[i + 1]
        parts.append(num)
    except (ZeroDivisionError, ValueError, IndexError):
        return b""
    return "-".join(str(int(i) % 256) for i in parts).encode("ascii")


def _acd_decrypt(raw: bytes, key: bytes) -> bytes:
    """4 字节展开的密文 → 明文（每第 4 个字节减 key[i%len]）。"""
    if not key:
        return b""
    klen = len(key)
    out = bytearray()
    num = 0
    for byte in raw[::4]:
        out.append((byte - key[num]) % 256)
        num = (num + 1) % klen
    return bytes(out)


def _acd_parse(raw: bytes, key: bytes) -> dict:
    """data.acd 字节 → {文件名: 明文字节}；格式不对/解密失败返回 {}。"""
    if not key or len(raw) < 8:
        return {}
    i = 8 if raw[:4] == b"\xa9\xfb\xff\xff" else 0
    n = len(raw)
    out: dict = {}
    while i + 4 <= n:
        l = int.from_bytes(raw[i:i + 4], "little")
        i += 4
        if l <= 0 or i + l + 4 > n:
            break
        name = raw[i:i + l]
        i += l
        dwords = int.from_bytes(raw[i:i + 4], "little")
        i += 4
        vlen = dwords * 4
        if vlen < 0 or i + vlen > n:
            break
        val = raw[i:i + vlen]
        i += vlen
        nm = name.decode("utf-8", "ignore")
        if nm:
            out[nm] = _acd_decrypt(val, key) if vlen else b""
    return out


@lru_cache(maxsize=16)
def _car_acd_cached(car_model: str, stamp: int) -> dict:
    """解析并缓存某车型 data.acd（stamp=mtime_ns，文件更新后自动失效）。"""
    d = car_dir(car_model)
    if d is None:
        return {}
    p = d / "data.acd"
    try:
        raw = p.read_bytes()
    except OSError:
        return {}
    return _acd_parse(raw, _acd_crypt_key(str(car_model)))


def car_acd_files(car_model: str) -> dict:
    """某车型 data.acd 的全部明文文件 {文件名: bytes}；没有/读不了返回 {}。"""
    d = car_dir(car_model)
    if d is None:
        return {}
    p = d / "data.acd"
    try:
        st = p.stat()
    except OSError:
        return {}
    try:
        return _car_acd_cached(str(car_model), int(st.st_mtime_ns))
    except Exception:
        return {}


def car_data_text(car_model: str, filename: str) -> str | None:
    """读车辆 data 配置文本（如 "ers.ini" / "drivetrain.ini"）：
    **data.acd 优先**（游戏实际加载的打包配置）；acd 里没有该文件/解析失败再退回
    `data/<filename>`；都没有返回 None。"""
    files = car_acd_files(car_model)
    if files:
        raw = files.get(filename)
        if raw is not None:
            return raw.decode("utf-8", "ignore")
    d = car_data_dir(car_model)
    if d is not None:
        p = d / filename
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return None
    return None


def _ini_get(text: str | None, section: str, key: str) -> str | None:
    """极简 INI：在 `[section]` 内找第一个 `key=value`，返回 value 原文。"""
    if not text:
        return None
    cur = None
    want = section.strip().lower()
    k = key.strip().lower()
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1].strip().lower()
            continue
        if cur != want or "=" not in line:
            continue
        name, val = line.split("=", 1)
        if name.strip().lower() == k:
            return val.strip()
    return None


def _read_ini_value(path: Path, section: str, key: str) -> str | None:
    """从磁盘文件读 INI 值（保留给旧调用/调试用；主流程走 car_data_text）。"""
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    return _ini_get(text, section, key)


@lru_cache(maxsize=32)
def car_gear_count(car_model: str) -> int | None:
    """车辆挡位数（R/N 之外的 1..N 挡数）；data.acd 优先，其次 data/；读不到返回 None。"""
    text = car_data_text(car_model, "drivetrain.ini")
    if text is None:
        return None
    v = _ini_get(text, "GEARS", "COUNT")
    try:
        if v is not None:
            n = int(float(v))
            if 1 <= n <= 20:
                return n
    except ValueError:
        pass
    # 没写 COUNT：数 GEAR_1..GEAR_n
    nums = [int(m.group(1))
            for m in re.finditer(r"(?im)^\s*GEAR_(\d+)\s*=", text)]
    return max(nums) if nums else None


@lru_cache(maxsize=32)
def car_max_kj_per_lap(car_model: str) -> float | None:
    """每圈可用 ERS 能量（kJ，来自 ers.ini 的 MAX_KJ_PER_LAP）；
    **data.acd 优先于 data/**（游戏实际用 acd，data/ 可能过期）；读不到返回 None。"""
    text = car_data_text(car_model, "ers.ini")
    if text is None:
        return None
    v = _ini_get(text, "KINETIC", "MAX_KJ_PER_LAP")
    if v is None:
        return None
    try:
        x = float(v)
        # 合理性钳制：F1 每圈几百~几万 kJ（4MJ=4000kJ）。实测 rb16b 的
        # ers.ini 写 40,000,000（=40 GJ，明显是 MOD 的脏数据），
        # 直接拿来做分母会显示成 0% 永远不动 —— 超出范围当"读不到"。
        return x if 1.0 <= x <= 50000.0 else None
    except ValueError:
        return None


def clear_car_data_cache() -> None:
    """清空缓存（测试 / AC 目录变化时用）。"""
    car_gear_count.cache_clear()
    car_max_kj_per_lap.cache_clear()
    _car_acd_cached.cache_clear()


# ------------------------------------------------ TC/ABS 档位（滑移率限值排序）
# 2026-12-19 用户要求：不再读 assists.ini（那是全局辅助开关，不是档位），
# 改用共享内存 physics.tc / physics.abs 的**滑移率限值**：
#   把观测到的不同限值从小到大排序 → 依次映射为 1、2、3…档（低限值=低档）。
#   0（或缺失）→ 0 = 关闭（红底）。
# 观测到的限值按车型存到 records/assists_levels.json，跨会话累积；
# 档位只在「同一车型见过该限值」时才有意义（未切过档就只知道 1 档）。


def _assist_level_path() -> Path:
    from .session import app_root
    return app_root() / "records" / "assists_levels.json"


_assist_store_cache: dict = {"path": None, "mtime": None, "data": None}


def _load_assist_store() -> dict:
    p = _assist_level_path()
    try:
        st = p.stat()
    except OSError:
        return {}
    if (_assist_store_cache["path"] == str(p)
            and _assist_store_cache["mtime"] == st.st_mtime):
        return _assist_store_cache["data"] or {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    _assist_store_cache.update(path=str(p), mtime=st.st_mtime, data=data)
    return data


def assist_level_rank(car_model: str, kind: str, value) -> int | None:
    """
    TC / ABS 滑移率限值 → 档位（低→高：1、2、3…；0/缺失 → 0=关/None）。

    kind: "tc" 或 "abs"；value: physics.tc / physics.abs（float）。
    同一车型观测到的限值去重排序后取序号；新值出现时写入
    records/assists_levels.json（按车型分键，跨会话累积）。
    None（数据缺失）返回 None（显示 --，红底）。
    """
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if abs(v) <= 1e-9:
        return 0
    v = round(v, 3)
    car = str(car_model or "unknown")
    p = _assist_level_path()
    data = _load_assist_store()
    per = data.setdefault(car, {})
    lst = per.get(kind)
    try:
        lst = [float(x) for x in (lst or [])]
    except (TypeError, ValueError):
        lst = []
    if v not in lst:
        lst.append(v)
        lst.sort()
        per[kind] = lst
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                         encoding="utf-8")
            st = p.stat()
            _assist_store_cache.update(path=str(p), mtime=st.st_mtime,
                                       data=data)
        except OSError:
            pass
    try:
        return lst.index(v) + 1
    except ValueError:
        return None
