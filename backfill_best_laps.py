"""
一次性回填：给已有 records.json 补上 `file` 字段，并生成历史最快圈文件。

为什么需要
----------
`records.json` 是 2026-12-05 之前写的，只有圈速和分段数字，
没有记录"这圈来自哪个文件"，所以 `records/best/` 也是空的。
而新功能要求历史最快圈能作为一圈参与对比 —— 必须把帧数据捞出来。

做法：扫描 `data/` 下所有采集文件，对每个记录键找出圈速吻合
（±1 ms）且通过完整性校验的那一圈，重新写一份 `records/best/` 文件。

幂等：已经有 best 文件的键跳过（除非 `--force`）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from core.records import (best_file_for, get_record, load_records,
                          save_records, session_key, write_best_lap)
from core.session import data_dir, load_session

# 圈速容差（秒）。
#
# 为什么要 0.2s 这么松：`records.json` 里的圈速**不是**逐帧实测值 ——
# `_build_laps` 在有游戏圈速时会用 `iLastTime`（毫秒级），而纯实测/
# 分段时间算出来的会差几十毫秒。实测两个例子：
#   monza：记录 85.366，实测 85.427（差 0.061）
#   melbourne sf70h：记录 92.133，实测 92.144（差 0.011）
# 容差太小就一个都捞不到。但也不能太松（0.5s 以上会误匹配相邻圈），
# 所以取 0.2s —— 同赛道相邻圈一般差 0.5s 以上。
TOL = 0.2


def main() -> int:
    force = "--force" in sys.argv
    recs = load_records()
    if not recs:
        print("records.json 为空或不存在")
        return 1

    paths = [p for p in data_dir().rglob("*.json") if "_lap" not in p.name]
    print(f"扫描 {len(paths)} 个采集文件，{len(recs)} 条记录\n")

    # 先按记录键把所有会话索引起来
    by_key: dict[str, list] = {}
    for p in paths:
        try:
            s = load_session(p)
        except Exception:
            continue
        k = session_key(s)
        by_key.setdefault(k, []).append(s)

    fixed = 0
    made = 0
    for key, rec in recs.items():
        want = float(rec.get("lap") or 0.0)
        if want <= 0:
            print(f"  {key}: 记录圈速为 0，跳过")
            continue
        bf = best_file_for(key)
        if bf.exists() and not force:
            print(f"  {key}: 已有最快圈文件，跳过")
            continue

        # 找**最接近**目标圈速的那个有效圈（不是第一个命中的）——
        # 容差 0.2s 内可能有多圈，要取差最小的那圈
        best_diff = TOL + 1.0
        hit = None
        for s in by_key.get(key, []):
            for lap in s.laps:
                if not lap.valid or lap.lap_time_s <= 5:
                    continue
                if lap.integrity(s.track_length):
                    continue
                if lap.is_pit_lap:
                    continue
                diff = abs(lap.lap_time_s - want)
                if diff < best_diff:
                    best_diff = diff
                    hit = (s, lap)
        # 完美匹配优先；否则要求差 ≤ TOL
        if hit is not None and best_diff > TOL:
            hit = None

        if hit is None:
            print(f"  {key}: ✗ 没找到圈速 {want:.3f}s 的圈（数据可能已删）")
            continue

        s, lap = hit
        # 补 file 字段
        if not rec.get("file"):
            recs[key]["file"] = str(s.path)
            fixed += 1
        # 写最快圈文件
        out = write_best_lap(s, lap, key)
        if out:
            made += 1
            print(f"  {key}: ✓ {want:.3f}s ← {Path(s.path).name}")
        else:
            print(f"  {key}: ✗ 写文件失败（static_hex 缺失？）")

    if fixed:
        save_records(recs)
    print(f"\n补 file 字段 {fixed} 条，生成最快圈文件 {made} 个")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
