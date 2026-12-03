"""数据层冒烟测试：不启动 GUI，验证加载与圈次分割。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core.session import fmt_laptime, load_session

DATA = ROOT / "data"

# data/ 已按 <赛道>_<车辆>/ 分目录，这里递归扫描
files = sorted(DATA.rglob("*.json"))
if not files:
    print(f"{DATA} 下没有 json")
    sys.exit(1)

for f in files:
    print("=" * 70)
    print(f"文件: {f.relative_to(DATA)}")
    s = load_session(f)
    for k, v in s.summary().items():
        print(f"  {k:<10} {v}")
    print("  圈次：")
    for lap in s.laps:
        flag = "有效" if lap.valid else "不完整"
        print(f"    第{lap.index}圈  {fmt_laptime(lap.lap_time_s):>10}  "
              f"{lap.n_samples:>5} 帧  {flag}")
    if s.warnings:
        print(f"  警告 {len(s.warnings)} 条：{s.warnings[:2]}")
    print()
