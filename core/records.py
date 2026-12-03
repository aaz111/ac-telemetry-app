"""
历史最快记录：跨会话持久化每「赛道 + 车辆」的最快圈与最快分段。

存在 `<程序根>/records/records.json`（**不放 data/** ——
回放模式会把 `data/*.json` 全部当遥测载入，记录文件放那里会让
下拉菜单出现无法解析的条目，已踩过这个坑）。

结构：

```json
{
  "melbourne/layout_f1_2025|red_bull_rb16b": {
    "lap": 79.066,
    "lap_index": 4,
    "sectors": [30.512, 22.011, 26.543],
    "updated": "2026-12-02 18:30"
  }
}
```

键是 `<赛道>/<布局>|<车辆>`，同一车同一赛道才互相比较 —— 不同车的最快圈
没有可比性，混在一起会让「刷新记录」失去意义。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

RECORDS_NAME = "records.json"

# 历史记录的字段默认值
_EMPTY = {"lap": 0.0, "lap_index": 0, "sectors": [], "updated": ""}


def records_path() -> Path:
    """记录文件路径（程序根下的 records/，与 data/ 分开）。"""
    from .session import app_root
    d = app_root() / "records"
    d.mkdir(parents=True, exist_ok=True)
    return d / RECORDS_NAME


def session_key(sess) -> str:
    """由会话的赛道与车辆生成记录键。"""
    st = sess.static
    track = st.track or "unknown"
    cfg = st.trackConfiguration
    car = st.carModel or "unknown"
    name = f"{track}/{cfg}" if cfg else track
    return f"{name}|{car}"


def load_records() -> dict:
    """读全部记录；文件损坏时返回空字典而不是抛异常。"""
    p = records_path()
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_records(recs: dict) -> None:
    p = records_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(recs, ensure_ascii=False, indent=1),
                 encoding="utf-8")


def get_record(recs: dict, key: str) -> dict:
    """取某条记录，不存在时返回空结构。"""
    r = recs.get(key)
    if not isinstance(r, dict):
        return dict(_EMPTY)
    out = dict(_EMPTY)
    out.update(r)
    return out


def update_record(recs: dict, key: str, lap_time: float,
                  sectors: list[float], lap_index: int) -> tuple[dict, bool]:
    """
    用一圈数据尝试刷新记录，返回 (记录, 是否有任何刷新)。

    圈速和每一段分别比较：一圈可能圈速变快了但某一段更慢，
    那种情况只更新圈速、保留原来的分段记录。
    """
    cur = get_record(recs, key)
    changed = False

    if lap_time > 0 and (cur["lap"] <= 0 or lap_time < cur["lap"]):
        cur["lap"] = round(float(lap_time), 3)
        cur["lap_index"] = int(lap_index)
        changed = True

    sec = list(cur["sectors"] or [])
    for i, v in enumerate(sectors):
        if v is None or v <= 0:
            continue
        while len(sec) <= i:
            sec.append(0.0)
        if sec[i] <= 0 or v < sec[i]:
            sec[i] = round(float(v), 3)
            changed = True
    cur["sectors"] = sec

    if changed:
        cur["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        recs[key] = cur
    return cur, changed
