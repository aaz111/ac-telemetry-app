"""
自检 A：地图边界测量（2026-12-03 修 bug 后）。

验证 `core/track_map.py` 的边界测量是否正确。真值来自 `ai/fast_lane.ai`
的精确世界坐标中心线 —— 它是 float32 全精度，没有栅格化误差。

修掉的两个 bug：
  ① 旧判据只认深色线，把白色路面当背景丢掉 → 宽度只有真值一半
  ② 3×3 邻域容错 = 边界外扩 1 像素 → monza 每条边多算 1.4 m

用法：
    python check_map_accuracy.py            # 默认测 monza/spa/imola
    python check_map_accuracy.py monza spa  # 指定赛道
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core.ai_line import load_ai_line
from core.track_map import ac_tracks_dir, find_map

# 参考真值：AC 官方/赛道手册的赛道宽度范围（米）
KNOWN_WIDTH = {
    "monza": (12.0, 15.0),
    "spa": (10.0, 15.0),
    "imola": (9.0, 14.0),
    "vallelunga": (9.0, 13.0),
    "magione": (8.0, 12.0),
    "melbourne": (12.0, 16.0),
}


def measure(track: str, layout: str = "") -> dict | None:
    """用 AI 中心线的法向量测赛道宽度。"""
    m = find_map(track, layout)
    if m is None:
        return None
    ai = load_ai_line(track, layout)
    if ai is None or len(ai.points) < 100:
        return None

    P = ai.points
    # 用 AI 线的纵向弧长做等距采样
    step = max(1, len(P) // 400)
    widths, unc = [], 0
    for i in range(10, len(P) - 10, step):
        d = P[i + 8, [0, 2]] - P[i - 8, [0, 2]]
        if np.hypot(*d) < 1e-9:
            continue
        r = m.boundary_distance(float(P[i, 0]), float(P[i, 2]),
                                (float(d[0]), float(d[1])))
        if r is None:
            unc += 1
            continue
        widths.append(r[0] + r[1])

    if not widths:
        return None
    wd = np.asarray(widths)
    return {
        "track": track, "layout": layout, "scale": m.scale,
        "n": len(wd), "unmeasured": unc,
        "median": float(np.median(wd)),
        "mean": float(wd.mean()),
        "std": float(wd.std()),
        "p5": float(np.percentile(wd, 5)),
        "p95": float(np.percentile(wd, 95)),
        "road_px": int(m.road_mask().sum()),
    }


def main() -> int:
    tracks = sys.argv[1:] or ["monza", "spa", "imola", "vallelunga", "magione"]
    print(f"AC 赛道目录: {ac_tracks_dir()}\n")
    print(f"{'赛道':14s} {'m/px':>5s} {'截面':>5s} {'中位宽':>7s} {'std':>6s} "
          f"{'p5~p95':>13s} {'参考真值':>11s}  判定")
    print("-" * 84)

    bad = 0
    for t in tracks:
        try:
            r = measure(t)
        except Exception as e:
            print(f"{t:14s}  异常: {e}")
            bad += 1
            continue
        if r is None:
            print(f"{t:14s}  跳过（缺 map.png 或 AI 线）")
            continue

        ref = KNOWN_WIDTH.get(t)
        ref_txt = f"{ref[0]:.0f}~{ref[1]:.0f} m" if ref else "—"
        if ref:
            ok = ref[0] * 0.85 <= r["median"] <= ref[1] * 1.15
            verdict = "OK" if ok else "偏差"
            if not ok:
                bad += 1
        else:
            verdict = "无参考"

        print(f"{r['track'][:14]:14s} {r['scale']:5.2f} {r['n']:5d} "
              f"{r['median']:7.2f} {r['std']:6.2f} "
              f"{r['p5']:5.1f}~{r['p95']:<7.1f} {ref_txt:>11s}  {verdict}")

        # 抖动判据：亚像素法 std 应 < 1 m（像素法约 0.76，亚像素约 0.26）
        if r["std"] > 1.0:
            print(f"    ⚠ 宽度抖动 {r['std']:.2f} m 偏大，亚像素定位可能失效")

    print()
    if bad:
        print(f"✗ {bad} 条赛道未通过")
        return 1
    print("✓ 全部通过")
    print("\n说明：旧版判据在 monza 上测得 6.00 m（偏窄 58%），"
          "修复后应为 14 m 左右。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
