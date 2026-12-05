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
    "file": "data/melbourne_.../live_20261201_235114.json",
    "sectors": [30.512, 22.011, 26.543],
    "updated": "2026-12-02 18:30"
  }
}
```

键是 `<赛道>/<布局>|<车辆>`，同一车同一赛道才互相比较 —— 不同车的最快圈
没有可比性，混在一起会让「刷新记录」失去意义。

**`file` 字段**（2026-12-05 新增）：指向该圈所在的采集文件。
历史记录现在是**跨文件**统计的（同一赛道布局的所有采集都参与），
所以必须记住"这个最快圈是从哪个文件来的" —— 否则没法把它作为一圈
载入来参与多圈对比。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

RECORDS_NAME = "records.json"

# 历史记录的字段默认值
_EMPTY = {"lap": 0.0, "lap_index": 0, "file": "", "sectors": [],
          "updated": ""}


def records_path() -> Path:
    """记录文件路径（程序根下的 records/，与 data/ 分开）。"""
    from .session import app_root
    d = app_root() / "records"
    d.mkdir(parents=True, exist_ok=True)
    return d / RECORDS_NAME


def best_dir() -> Path:
    """
    历史最快圈的**独立存档目录**：`<程序根>/records/best/`。

    为什么单独存一份（2026-12-05 用户要求）：`records.json` 只记数字，
    要拿"历史最快圈"和当前圈做曲线/分段对比，必须有**完整帧数据**。
    而从原采集文件里按圈号重新捞太脆（文件可能被删、被重采样、
    或者那圈在新版本里被判成不完整）。

    所以每次破纪录就把那一圈**落成一个独立单圈 json**，
    命名 `<赛道>_<布局>_<车辆>[|<车型>].json`（一个键一个文件），
    新纪录直接覆盖旧文件 —— 目录里永远只有每个键的**当前**最快圈。
    """
    from .session import app_root
    d = app_root() / "records" / "best"
    d.mkdir(parents=True, exist_ok=True)
    return d


def best_file_for(key: str) -> Path:
    """
    某个记录键对应的最快圈文件路径。

    键里的 `/` `|` 会破坏文件名，这里换成安全字符。
    例：`melbourne/layout_f1_2025|red_bull_rb16b`
        → `melbourne_layout_f1_2025__red_bull_rb16b.json`
    """
    safe = key.replace("/", "_").replace("|", "__")
    for ch in '\\:*?"<>':
        safe = safe.replace(ch, "_")
    return best_dir() / f"{safe}.json"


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
                  sectors: list[float], lap_index: int,
                  src_file: str = "") -> tuple[dict, bool]:
    """
    用一圈数据尝试刷新记录，返回 (记录, 是否有任何刷新)。

    圈速和每一段分别比较：一圈可能圈速变快了但某一段更慢，
    那种情况只更新圈速、保留原来的分段记录。

    `src_file`（2026-12-05 新增）：该圈所在的采集文件路径。
    圈速刷新时一并记下 —— 历史记录是跨文件统计的，必须知道最快圈
    来自哪个文件才能把它作为一圈载入参与多圈对比。
    分段刷新时**不动 `file`**：那是圈速所属的文件，分段可能来自别处。
    """
    cur = get_record(recs, key)
    changed = False

    if lap_time > 0 and (cur["lap"] <= 0 or lap_time < cur["lap"]):
        cur["lap"] = round(float(lap_time), 3)
        cur["lap_index"] = int(lap_index)
        if src_file:
            cur["file"] = str(src_file)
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


# ---------------------------------------------------------------- 最快圈存档
def write_best_lap(sess, lap, key: str) -> Path | None:
    """
    把一圈落成"历史最快圈"独立文件（覆盖同键的旧文件）。

    格式与单圈存档完全一致（`parsed` + `meta`），所以回放模式能直接打开，
    也能被跨文件对比当成普通一圈载入。

    返回写入路径；数据不足（没有 static_hex 或帧太少）返回 None。
    """
    from .live import _frames_to_parsed

    if sess is None or lap is None or not lap.frames:
        return None
    static_hex = getattr(sess, "static_hex", "") or ""
    if not static_hex:
        # 没有 static 就认不出赛道/车辆，存了也是废文件
        return None

    path = best_file_for(key)
    rec = {
        "duration_s": round(float(lap.lap_time_s), 3),
        "rate_hz": sess.rate_hz,
        "frames": lap.n_samples,
        "static_hex": static_hex,
        "physics_hex": [],
        "graphics_hex": [],
        "timestamps": [round(f.t - lap.frames[0].t, 4)
                       for f in lap.frames],
        "parsed": _frames_to_parsed(lap.frames),
        "meta": {
            "lap_index": lap.index,
            "lap_time_s": round(float(lap.lap_time_s), 3),
            "valid": bool(lap.valid),
            "record_key": key,
            "best_lap": True,           # 标记：这是历史最快圈存档
            "source_file": str(getattr(sess, "path", "")),
        },
    }
    path.write_text(json.dumps(rec), encoding="utf-8")
    return path


def best_files() -> list[Path]:
    """列出全部历史最快圈文件。"""
    d = best_dir()
    return sorted(d.glob("*.json"))


# ---------------------------------------------------------------- 界面状态
UI_STATE_NAME = "ui_state.json"


def ui_state_path() -> Path:
    """
    界面状态文件：`<程序根>/records/ui_state.json`。

    存的是**纯偏好**（主题模式、筛选条件），不是驾驶数据。放 `records/`
    而不是 `data/` 的理由同 records.json：`data/*.json` 会被回放模式当
    遥测载入，塞个状态文件进去会让下拉菜单出现解析不了的条目。

    ⚠ 发布包里 `records/` 是**不复制**的（个人成绩），所以这个文件不会
    跟着发出去 —— 但它是可重建的默认值，丢了只是回到默认主题。
    """
    from .session import app_root
    d = app_root() / "records"
    d.mkdir(parents=True, exist_ok=True)
    return d / UI_STATE_NAME


def load_ui_state() -> dict:
    """读界面状态；文件缺失/损坏返回空字典（调用方用默认值兜底）。"""
    p = ui_state_path()
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_ui_state(state: dict) -> None:
    """写界面状态。任何异常都吞掉 —— 偏好存不下来不该影响主流程。"""
    try:
        p = ui_state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    except Exception:
        pass


def update_ui_state(patch: dict) -> dict:
    """
    合并式更新界面状态：读旧值 → update → 写回，返回合并后的完整状态。

    用合并而不是整体覆盖，因为主题和筛选是两个独立的写入时机
    （换主题不该把筛选清空，反之亦然）。
    """
    state = load_ui_state()
    state.update(patch)
    save_ui_state(state)
    return state


def is_best_lap_file(path: Path) -> bool:
    """判断一个文件是不是历史最快圈存档（避免它被当普通采集重复扫描）。"""
    try:
        rec = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool((rec.get("meta") or {}).get("best_lap"))
