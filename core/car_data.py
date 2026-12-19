"""
读取 Assetto Corsa 车辆 data 目录里的配置（只读；找不到返回 None）。

为什么需要读文件（2026-12-18）
------------------------------
AC 共享内存（physics/graphics/static）里**没有**下面两个字段：

1. **实际挡位数** —— static 只有 maxRpm/各种上限，没有"几挡"。
   `physics.gear` 只能读到当前挡；不到最高挡时从遥测看不出总挡数。
   → 读 `content/cars/<car>/data/drivetrain.ini` 的 `[GEARS] COUNT=`
     （或数 `GEAR_1..GEAR_n`）。
2. **单圈可用电量** —— 遥测只有 `ersMaxJ`（电池总容量，J）和
   `ersCharge`（当前电量 0..1），没有「每圈配额」。
   → 读 `content/cars/<car>/data/ers.ini` 的
     `[KINETIC] MAX_KJ_PER_LAP=`（实测 gp_2026_sf26 = 7000 kJ）。

车辆只有打包的 `data.acd` 而没有解开的 `data/` 目录时读不到，调用方
应退回（挡位退回"会话里见过的最高挡"，电量退回 fuel/maxFuel）。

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


def _read_ini_value(path: Path, section: str, key: str) -> str | None:
    """极简 INI：在 `[section]` 内找第一个 `key=value`，返回 value 原文。"""
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    cur = None
    want = section.strip().lower()
    k = key.strip().lower()
    for raw in lines:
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


@lru_cache(maxsize=32)
def car_gear_count(car_model: str) -> int | None:
    """车辆挡位数（R/N 之外的 1..N 挡数）；读不到返回 None。"""
    d = car_data_dir(car_model)
    if d is None:
        return None
    p = d / "drivetrain.ini"
    v = _read_ini_value(p, "GEARS", "COUNT")
    try:
        if v is not None:
            n = int(float(v))
            if 1 <= n <= 20:
                return n
    except ValueError:
        pass
    # 没写 COUNT：数 GEAR_1..GEAR_n
    try:
        text = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    nums = [int(m.group(1))
            for m in re.finditer(r"(?im)^\s*GEAR_(\d+)\s*=", text)]
    return max(nums) if nums else None


@lru_cache(maxsize=32)
def car_max_kj_per_lap(car_model: str) -> float | None:
    """每圈可用 ERS 能量（kJ，来自 ers.ini 的 MAX_KJ_PER_LAP）；读不到返回 None。"""
    d = car_data_dir(car_model)
    if d is None:
        return None
    v = _read_ini_value(d / "ers.ini", "KINETIC", "MAX_KJ_PER_LAP")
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
