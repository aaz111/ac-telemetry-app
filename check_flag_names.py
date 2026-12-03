"""核对 flag 实测结果与代码里的 FLAG_NAMES 映射是否一致。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.structures import FLAG_NAMES


def main() -> None:
    print("代码中的 FLAG_NAMES 映射:")
    for k, v in sorted(FLAG_NAMES.items()):
        print(f"  {k} -> {v}")

    src = ROOT / "probes" / "flag_probe.jsonl"
    if not src.exists():
        print(f"\n没有 {src}，跳过实测核对")
        return

    recs = [json.loads(line) for line in
            src.read_text(encoding="utf-8").splitlines() if line.strip()]
    flags = [r for r in recs if r.get("kind") == "flag"]

    print(f"\n实测记录 {len(flags)} 条，捕获 {len({r['flag'] for r in flags})} 种状态:")
    bad = 0
    for r in flags:
        expect = FLAG_NAMES.get(r["flag"])
        ok = expect == r["name"]
        if not ok:
            bad += 1
        mark = "OK  " if ok else "差异"
        print(f"  {mark} flag={r['flag']:<2} 代码={str(expect):<12} "
              f"实测={r['name']:<12} t={r['t']:7.2f}s lap={r['lap']}")

    print()
    if bad:
        print(f"有 {bad} 条不一致，需要修正 FLAG_NAMES")
    else:
        print("全部一致 —— FLAG_NAMES 映射正确，无需修改")

    got = {r["flag"] for r in flags}
    missing = sorted(set(FLAG_NAMES) - got)
    if missing:
        print(f"仍未实测: {[FLAG_NAMES[m] for m in missing]}")


if __name__ == "__main__":
    main()
