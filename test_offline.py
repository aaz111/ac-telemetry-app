"""用合成数据验证「逐圈自动存档」与「回读还原」。

不依赖游戏、不依赖任何 GUI：构造两圈假数据（一圈快一圈慢），
直接走 LiveSession 的存档函数，再读回来验证数据完整。
"""
from __future__ import annotations

import math
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.live import _save_lap
from core.session import Frame, Lap, load_session


def make_lap(t0: float, dur: float, n: int, fast: bool) -> list[Frame]:
    """造一圈：ncp 从 0 线性走到 1，速度按正弦起伏。"""
    fs: list[Frame] = []
    base_v = 200.0 if fast else 165.0
    for i in range(n):
        u = i / (n - 1)
        t = t0 + u * dur
        v = base_v * (0.55 + 0.45 * (0.5 + 0.5 * math.cos(4 * math.pi * u)))
        gas = 100.0 if math.cos(4 * math.pi * u) > -0.2 else 15.0
        brk = 100.0 if math.cos(4 * math.pi * u) < -0.65 else 0.0
        ang = 2 * math.pi * u
        fs.append(Frame(
            t=t, kmh=v, rpm=int(4000 + v * 25),
            gear=min(8, max(1, int(v / 45) + 1)),
            gas=gas / 100, brake=brk / 100, steer=math.sin(ang) * 0.4,
            ncp=u, dist=u * 3000.0,
            x=500 * math.cos(ang), y=10.0, z=500 * math.sin(ang),
            ersCharge=max(0.2, 1.0 - 0.6 * u) if not fast
            else max(0.3, 1.0 - 0.4 * u),
            ersCharging=0, ersPowerLevel=5, ersRecoveryLevel=5,
            inPit=0, inPitLane=0, flag=0, penalty=0.0,
            accGx=math.sin(ang) * 1.5, accGy=0.0,
            accGz=-1.0 if brk > 0 else 0.5,
            tyresPressure=(26.0, 26.0, 25.5, 25.5),
            tyresCoreTemp=(85.0, 86.0, 80.0, 81.0),
            tyresTempI=(90.0, 91.0, 88.0, 89.0),
            tyresTempM=(92.0, 93.0, 90.0, 91.0),
            tyresTempO=(88.0, 89.0, 86.0, 87.0),
            tyresWear=(99.0, 99.0, 99.2, 99.2),
            brakeTemp=(300.0, 302.0, 280.0, 281.0),
            # 分段：造三个等长的段，验证 sector 字段能存能读
            sector=min(2, int(u * 3)),
            lastSectorMs=int(dur / 3 * 1000) if u > 0.33 else 0,
        ))
    return fs


def main() -> None:
    out_dir = ROOT / "data" / "_synth_laps"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    try:
        print("=" * 60)
        print("[1] 造两圈合成数据")
        slow = make_lap(0.0, 90.0, 2700, fast=False)
        fast = make_lap(90.0, 85.0, 2550, fast=True)
        print(f"    慢圈 {len(slow)} 帧  {slow[-1].t - slow[0].t:.1f}s")
        print(f"    快圈 {len(fast)} 帧  {fast[-1].t - fast[0].t:.1f}s")

        print("\n[2] 逐圈存档")
        for idx, fs in ((1, slow), (2, fast)):
            lap = Lap(index=idx, start_frame=0, end_frame=len(fs) - 1,
                      lap_time_s=fs[-1].t - fs[0].t, frames=fs, valid=True)
            p = _save_lap(lap, "", 30.0, out_dir)
            print(f"    第{idx}圈 -> {p.name}  ({p.stat().st_size / 1024:.0f} KB)")

        print("\n[3] 回读存档并核对")
        files = sorted(out_dir.glob("*.json"))
        assert len(files) == 2, f"存档数不对: {len(files)}"
        for p in files:
            s = load_session(p)
            assert len(s.frames) > 2000, "帧数丢失"
            assert len(s.laps) == 1, "单圈存档应还原成一圈"
            sec = s.laps[0].sectors(s.static.track)
            print(f"    {p.name}")
            print(f"      帧数 {len(s.frames)}  时长 {s.duration_s:.1f}s")
            print(f"      速度 {min(f.kmh for f in s.frames):.0f} - "
                  f"{max(f.kmh for f in s.frames):.0f} km/h")
            print(f"      圈次 {[(l.index, round(l.lap_time_s, 2)) for l in s.laps]}")
            print(f"      分段 {[round(v, 3) for v in sec]}")
            # sector 字段必须存下来并还原
            assert any(f.sector for f in s.frames), "sector 字段丢失"
            assert any(f.lastSectorMs for f in s.frames), "lastSectorMs 字段丢失"

        print("\n全部通过")
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
