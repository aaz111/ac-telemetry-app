"""验证圈完整性校验：拦住瞬移/暂停造成的假圈。

核心案例：melbourne 单圈存档 40.376s / 赛道 5241m（平均 467 km/h），
ncp 在 15.0s 处从 0 跳到 0.8892，实际只跑 577 m，
但 meta.valid=true —— 这个假圈曾把历史最快污染成 40.376。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.session import load_session

DATA = ROOT / "data"
OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


def main() -> None:
    log("=" * 78)
    log(f"{'文件':44} {'圈':>4} {'圈速':>9} {'valid':>6}  完整性")
    log("-" * 78)

    bad_files = []
    for p in sorted(DATA.rglob("*.json")):
        try:
            s = load_session(p)
        except Exception as e:
            log(f"{p.name:44} 载入失败 {e}")
            continue
        tl = s.track_length
        for lap in s.laps:
            why = lap.integrity(tl)
            rel = str(p.relative_to(DATA))
            name = rel if len(rel) <= 44 else "…" + rel[-43:]
            mark = "OK" if not why else why
            log(f"{name:44} {lap.index:>4} {lap.lap_time_s:>8.3f}s "
                f"{str(lap.valid):>6}  {mark}")
            if why:
                bad_files.append((rel, lap.index, why))

    log()
    log("=" * 78)
    log(f"检出 {len(bad_files)} 个异常圈：")
    for rel, idx, why in bad_files:
        log(f"  {rel}  第{idx}圈  {why}")

    # 关键断言：那份 40.376 的假圈必须被拦下
    fake = "live_<ts>_lap01_040.376s.json"  # 虚构夹具名
    hit = [b for b in bad_files if fake in b[0]]
    log()
    if hit:
        log(f"关键案例通过：{fake}")
        log(f"  被判定为 —— {hit[0][2]}")
    else:
        log(f"关键案例失败：{fake} 未被拦下！")

    # 最快圈文案不应再出现假圈
    log()
    log("各会话的最快圈（应跳过假圈）：")
    for p in sorted(DATA.rglob("*.json")):
        try:
            s = load_session(p)
        except Exception:
            continue
        rel = str(p.relative_to(DATA))
        log(f"  {rel:56} {s.best_lap_time_text()}")

    Path(ROOT / "integrity_check.txt").write_text("\n".join(OUT),
                                                  encoding="utf-8")
    print("结果写入 integrity_check.txt")
    print("\n".join(OUT[-8:]))


if __name__ == "__main__":
    main()
