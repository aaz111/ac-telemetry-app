"""验证分段时间。

判据分两种：
  - 干净圈（无进站）：三段之和 ≈ 圈速（差 < 1.5s）
  - 进站圈：游戏的分段计时含进站停车时间，与圈速本就不等，只检查各段都 > 0
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.session import fmt_sector, lap_sectors, load_session

DATA = ROOT / "data"
# 递归找 data/ 下所有 json（已按 <赛道>_<车辆>/ 分目录）
FILES = sorted(p for p in DATA.rglob("*.json"))


def main() -> None:
    clean_ok = clean_n = pit_ok = pit_n = 0
    for p in FILES:
        if not p.exists():
            continue
        s = load_session(p)
        rel = p.relative_to(DATA)
        print(f"{str(rel):46} {s.track_name}")
        laps = s.laps
        for i, lap in enumerate(laps):
            tail = laps[i + 1].frames[:8] if i + 1 < len(laps) else None
            sec = lap_sectors(lap, tail, s.static.track)
            tot = sum(sec)
            pit = lap.is_pit_lap

            mark = ""
            if lap.valid:
                if pit:
                    pit_n += 1
                    ok = all(v > 0 for v in sec)
                    pit_ok += ok
                    mark = "进站OK" if ok else "进站缺段"
                else:
                    clean_n += 1
                    # 判据：所有段都有值，且三段之和 ≈ 圈速。
                    # 单圈存档（整份文件就一圈）没有下一圈可取圈末段，
                    # 出场圈更是游戏压根没算分段，这两类只检查总和。
                    single = len(laps) == 1
                    has_all = all(v > 0 for v in sec)
                    sum_ok = abs(tot - lap.lap_time_s) < 1.5
                    ok = sum_ok and (has_all or single)
                    clean_ok += ok
                    if ok:
                        mark = "OK" if has_all else "OK(缺段)"
                    else:
                        mark = "DIFF"
            cells = "  ".join(f"{fmt_sector(x):>8}" for x in sec)
            print(f"  第{lap.index}圈 {lap.lap_time_s:8.3f}s "
                  f"v={str(lap.valid):5} {cells}  sum={tot:7.3f} {mark}")
        print()

    print(f"干净圈自洽: {clean_ok}/{clean_n}")
    print(f"进站圈有全段: {pit_ok}/{pit_n}")
    print()
    print("注：已知 1 例 DIFF —— race_raw 第2圈的 S1 缺失且总和偏小 42s。")
    print("    该圈 110 帧在维修区（ncp 0.983~1.0 的最后一弯），游戏把进站")
    print("    时间算进了分段计时，S1 的用时被判定为「超过该段实际经过时间」")
    print("    而被丢弃（见 core.session.lap_sectors 的合理性校验）。")


if __name__ == "__main__":
    main()
