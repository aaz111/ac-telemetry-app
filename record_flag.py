"""方格旗补测 —— 后台记录 flag 字段的全程变化。

只读共享内存、只写一个 jsonl 日志，不碰游戏。
用法：python record_flag.py [秒数]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.live import LiveSession

OUT = ROOT / "probes" / "flag_probe.jsonl"

# AC graphics.flag 取值
FLAG_NAMES = {
    0: "NO_FLAG",
    1: "BLUE",
    2: "YELLOW",
    3: "BLACK",
    4: "WHITE",
    5: "CHECKERED",
    6: "PENALTY",
}


def main() -> None:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 300.0
    live = LiveSession(sample_hz=10.0)
    live.connect()
    st = live.static
    print(f"车 {st.carModel} @ {st.track}  采集 {seconds:.0f}s -> {OUT}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    seen: dict[int, dict] = {}
    t0 = time.time()
    n = 0
    last_flag = None

    with OUT.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps({"kind": "meta", "car": st.carModel,
                             "track": st.track,
                             "cfg": st.trackConfiguration,
                             "sessions": st.numberOfSessions,
                             "start": time.strftime("%Y-%m-%d %H:%M:%S")},
                            ensure_ascii=False) + "\n")
        while time.time() - t0 < seconds:
            lt = live.frames[-1] if live.frames else None
            if lt is not None and lt.flag != last_flag:
                rec = {
                    "kind": "flag",
                    "t": round(time.time() - t0, 2),
                    "flag": lt.flag,
                    "name": FLAG_NAMES.get(lt.flag, f"UNKNOWN({lt.flag})"),
                    "lap": lt.lap,
                    "ncp": round(lt.ncp, 4),
                    "kmh": round(lt.kmh, 1),
                    "penalty": round(lt.penalty, 2),
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                seen.setdefault(lt.flag, rec)
                print(f"  [{rec['t']:7.2f}s] flag={lt.flag} "
                      f"{rec['name']:<14} lap={lt.lap} ncp={lt.ncp:.3f} "
                      f"kmh={lt.kmh:.0f}")
                last_flag = lt.flag
            n += 1
            time.sleep(0.1)

    live.close()
    print(f"\n采集结束：{n} 次轮询，{len(seen)} 种 flag")
    for k in sorted(seen):
        r = seen[k]
        print(f"  {k} {r['name']:<14} 首次于 {r['t']:.2f}s  lap={r['lap']}")


if __name__ == "__main__":
    main()
