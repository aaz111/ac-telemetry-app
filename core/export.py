"""
导出：曲线存 PNG、数据存 CSV。

CSV 的列设计
------------
一行一帧，列就是 Frame 的全部字段。多圈导出时加一列 `lap` 区分。
`tyres*` 这类四元组展开成 `tyresTempI_FL` … `_RR` 四列，
否则 Excel 里没法用。
"""
from __future__ import annotations

import csv
from pathlib import Path

# 四元组字段 → 展开后的列名后缀（AC 顺序：左前 右前 左后 右后）
TYRE_SUFFIX = ["FL", "FR", "RL", "RR"]
TYRE_FIELDS = [
    ("tyresPressure", "tyrePress"),
    ("tyresCoreTemp", "tyreCoreTemp"),
    ("tyresTempI", "tyreTempI"),
    ("tyresTempM", "tyreTempM"),
    ("tyresTempO", "tyreTempO"),
    ("tyresWear", "tyreWear"),
    ("brakeTemp", "brakeTemp"),
    # 四轮滑移率（2026-12-08 新增）：0=纯滚动，1=完全打滑
    ("wheelSlip", "wheelSlip"),
]

# 标量字段 → 列名
SCALAR_FIELDS = [
    ("t", "t_s"),
    ("kmh", "kmh"),
    ("rpm", "rpm"),
    ("gear", "gear"),
    ("gas", "gas"),
    ("brake", "brake"),
    ("steer", "steer"),
    ("ncp", "ncp"),
    ("dist", "dist"),
    ("x", "x"),
    ("y", "y"),
    ("z", "z"),
    ("ersCharge", "ersCharge"),
    ("ersCharging", "ersCharging"),
    ("ersPowerLevel", "ersPowerLevel"),
    ("ersRecoveryLevel", "ersRecoveryLevel"),
    ("lap", "lap"),
    ("inPit", "inPit"),
    ("inPitLane", "inPitLane"),
    ("flag", "flag"),
    ("penalty", "penalty"),
    ("sector", "sector"),
    ("lastSectorMs", "lastSectorMs"),
    ("accGx", "accGx"),
    ("accGy", "accGy"),
    ("accGz", "accGz"),
    ("accel", "accel"),
    # 车身姿态（2026-12-08 新增）。⚠ 单位是**弧度**（AC 原始值），
    # 不在这里转成度 —— CSV 是原始数据出口，换算交给消费方。
    ("pitch", "pitch_rad"),
    ("roll", "roll_rad"),
    ("heading", "heading_rad"),
]


def csv_columns() -> list[str]:
    """导出的 CSV 列名（固定顺序）。"""
    cols = [name for _, name in SCALAR_FIELDS]
    for _, prefix in TYRE_FIELDS:
        cols.extend(f"{prefix}_{s}" for s in TYRE_SUFFIX)
    return cols


def export_frames_csv(path: str | Path, laps: list) -> Path:
    """
    把若干圈的帧写成 CSV。每个帧一行，`lap` 列标出属于哪一圈。

    `t` 用【圈内相对时间】而不是绝对时间 —— 多圈导出时绝对时间会错开
    一个圈速，没法直接对比（同 HANDOVER 里"对比模式用圈内时间对齐"的决策）。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = csv_columns()

    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for lap in laps:
            fs = lap.frames
            if not fs:
                continue
            t0 = fs[0].t
            for f in fs:
                row = []
                for attr, _ in SCALAR_FIELDS:
                    v = getattr(f, attr, 0)
                    if attr == "t":
                        v = round(f.t - t0, 4)
                    elif attr == "lap":
                        v = lap.index
                    elif isinstance(v, float):
                        v = round(v, 5)
                    row.append(v)
                for attr, _ in TYRE_FIELDS:
                    arr = getattr(f, attr, ()) or ()
                    for k in range(4):
                        v = arr[k] if k < len(arr) else ""
                        if isinstance(v, float):
                            v = round(v, 3)
                        row.append(v)
                w.writerow(row)
    return path


def export_laps_summary_csv(path: str | Path, laps: list,
                            track: str = "") -> Path:
    """
    圈摘要 CSV：一圈一行，含圈速、S1/S2/S3、有效性、是否维修区。

    比逐帧 CSV 更适合拿去和别人的成绩对比。
    """
    from .session import lap_sectors

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    laps_all = laps
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["lap", "lap_time_s", "lap_time", "S1", "S2", "S3",
                    "sum_s", "valid", "pit_lap", "frames",
                    "kmh_min", "kmh_max", "gear_max", "rpm_max"])
        for i, lap in enumerate(laps_all):
            tail = (laps_all[i + 1].frames[:8]
                    if i + 1 < len(laps_all) else None)
            sec = lap_sectors(lap, tail, track)
            fs = lap.frames
            kmh = [f.kmh for f in fs] or [0]
            from .session import fmt_laptime
            w.writerow([
                lap.index,
                round(lap.lap_time_s, 3),
                fmt_laptime(lap.lap_time_s),
                round(sec[0], 3) if len(sec) > 0 and sec[0] > 0 else "",
                round(sec[1], 3) if len(sec) > 1 and sec[1] > 0 else "",
                round(sec[2], 3) if len(sec) > 2 and sec[2] > 0 else "",
                round(sum(sec), 3),
                "1" if lap.valid else "0",
                "1" if lap.is_pit_lap else "0",
                lap.n_samples,
                round(min(kmh), 1),
                round(max(kmh), 1),
                max((f.gear for f in fs), default=0),
                max((f.rpm for f in fs), default=0),
            ])
    return path


def export_widget_png(widget, path: str | Path) -> Path:
    """把某个控件（面板/窗口）截成 PNG。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pm = widget.grab()
    if not pm.save(str(path)):
        raise OSError(f"保存失败: {path}")
    return path
