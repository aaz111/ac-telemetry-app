"""把 data/ 下的遥测按「赛道_车辆」分目录。

用法：
    python organize_data.py           # 预演，只打印不移动
    python organize_data.py --apply   # 真正移动

分组依据是每个文件里 static 块的 track / carModel，
不是文件名 —— 文件名（monza_raw / race_raw）看不出来是哪台车。
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
LAPS = DATA / "laps"


def safe(s: str) -> str:
    """目录名只留字母数字下划线，其余压成下划线。"""
    s = (s or "unknown").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_") or "unknown"


def group_name(track: str, cfg: str, car: str) -> str:
    """<赛道>[_<布局>]_<车辆>。"""
    t = safe(track)
    if cfg and safe(cfg) not in ("", "unknown"):
        # layout_f1_2026 这种，去掉 layout_ 前缀让名字短一点
        c = safe(cfg)
        c = c[len("layout_"):] if c.startswith("layout_") else c
        t = f"{t}_{c}"
    return f"{t}_{safe(car)}"


def main() -> None:
    apply = "--apply" in sys.argv

    from core.session import load_session

    # 收集待移动文件：data 根目录的 json + data/laps 下的
    todo: list[tuple[Path, str]] = []
    for p in sorted(DATA.glob("*.json")):
        todo.append((p, "root"))
    if LAPS.exists():
        for p in sorted(LAPS.glob("*.json")):
            todo.append((p, "laps"))

    if not todo:
        print("没有需要整理的文件")
        return

    print(f"{'原文件':40} {'分组':40} 目标")
    print("-" * 110)
    plan: list[tuple[Path, Path]] = []
    for p, kind in todo:
        try:
            s = load_session(p)
        except Exception as e:
            print(f"{p.name:40} 跳过（载入失败: {e}）")
            continue
        st = s.static
        grp = group_name(st.track, st.trackConfiguration, st.carModel)
        if kind == "laps":
            # 单圈存档保留 laps 子目录，只是放进分组里
            dst = DATA / grp / "laps" / p.name
        else:
            dst = DATA / grp / p.name
        print(f"{p.name:40} {grp:40} {dst.relative_to(DATA)}")
        plan.append((p, dst))

    print()
    if not apply:
        print(f"预演：{len(plan)} 个文件待移动。加 --apply 真正执行。")
        return

    for src, dst in plan:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            print(f"跳过（目标已存在）: {dst.relative_to(DATA)}")
            continue
        shutil.move(str(src), str(dst))
    # 清掉空的 laps 目录
    if LAPS.exists() and not any(LAPS.iterdir()):
        LAPS.rmdir()
    print(f"已移动 {len(plan)} 个文件")


if __name__ == "__main__":
    main()
