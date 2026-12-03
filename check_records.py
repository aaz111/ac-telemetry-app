"""验证历史最快记录与四色配色。

覆盖场景：
  1. 首次加载 → 建立记录
  2. 换一个更快/更慢的数据 → 记录是否刷新
  3. 维修区圈 → 蓝色
  4. 四色判定函数本身
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.records import (get_record, load_records, records_path, save_records,
                          session_key, update_record)
from ui.qt_mainwindow import App
from ui.theme import COL_HIST, COL_PIT, COL_SESS, COL_SLOW

OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


def main() -> None:
    # ---- 单元级：四色判定 ----
    log("=" * 60)
    log("[1] _grade_color 判定")
    g = App._grade_color
    cases = [
        ("刷新历史", 31.0, 32.0, 31.0, False, True, COL_HIST),
        ("等于历史", 32.0, 32.0, 32.0, False, True, COL_HIST),
        ("本次最快", 33.0, 32.0, 33.0, False, True, COL_SESS),
        ("未刷新",   34.0, 32.0, 33.0, False, True, COL_SLOW),
        ("维修区",   99.0, 32.0, 33.0, True,  True, COL_PIT),
        ("无历史时本次最快", 33.0, 0.0, 33.0, False, True, COL_HIST),
    ]
    ok = True
    for name, v, h, s, pit, valid, want in cases:
        got = g(v, h, s, pit, valid).name()
        flag = "OK" if got.lower() == want.lower() else "FAIL"
        if flag == "FAIL":
            ok = False
        log(f"    {flag:4} {name:18} -> {got}  (期望 {want})")
    log(f"    四色判定: {'全部通过' if ok else '有失败'}")

    # ---- 记录读写 ----
    log()
    log("[2] 记录持久化")
    p = records_path()
    backup = p.read_text(encoding="utf-8") if p.exists() else None
    log(f"    记录文件 {p.name} 存在={p.exists()}")
    try:
        recs: dict = {}
        k = "testtrack/layout_a|test_car"
        r, ch = update_record(recs, k, 90.0, [30.0, 30.0, 30.0], 1)
        log(f"    首次写入 90.000s -> changed={ch} lap={r['lap']}")
        r, ch = update_record(recs, k, 89.0, [31.0, 29.0, 29.0], 2)
        log(f"    刷新圈速 89.000s -> changed={ch} lap={r['lap']} "
            f"sectors={r['sectors']}")
        assert ch and r["lap"] == 89.0
        r, ch = update_record(recs, k, 95.0, [32.0, 32.0, 32.0], 3)
        log(f"    更慢的圈 95.000s -> changed={ch} lap={r['lap']} "
            f"sectors={r['sectors']}")
        assert not ch, "更慢的圈不该刷新记录"
        # 分段可以独立刷新
        r, ch = update_record(recs, k, 95.0, [28.0, 35.0, 35.0], 4)
        log(f"    只有 S1 更快 -> changed={ch} sectors={r['sectors']}")
        assert ch and r["sectors"][0] == 28.0 and r["lap"] == 89.0
        save_records({k: recs[k]})
        back = load_records()
        log(f"    落盘再读回 -> {back.get(k, {}).get('lap')}s  "
            f"sectors={back.get(k, {}).get('sectors')}")
        assert back[k]["lap"] == 89.0
    finally:
        if backup is None:
            p.unlink(missing_ok=True)
        else:
            p.write_text(backup, encoding="utf-8")

    # ---- UI 端到端 ----
    log()
    log("[3] UI 端到端：加载数据后表格配色")
    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1500, 920)
    w.show()
    for _ in range(40):
        app.processEvents()

    names = [w.cmb_file.itemText(i) for i in range(w.cmb_file.count())]
    # 不硬编码具体采集时间戳：按文件名模式找
    for fname in ("*_raw.json", "live_*.json",
                  "pit_brake_raw.json"):
        if fname not in names:
            continue
        w.cmb_file.setCurrentText(fname)
        for _ in range(30):
            app.processEvents()
        t = w.tree
        log(f"    {fname}  记录键={w._rec_key}")
        log(f"      历史最快 {w.lbl_record.text()}")
        for i in range(t.topLevelItemCount()):
            it = t.topLevelItem(i)
            cols = []
            for c in (1, 2, 3, 4, 5):
                cols.append(f"{it.text(c)}({it.foreground(c).color().name()})")
            log(f"      {it.text(0):>4} " + " ".join(cols))

    w.close()
    Path(ROOT / "records_check.txt").write_text("\n".join(OUT),
                                                encoding="utf-8")
    print("结果写入 records_check.txt")


if __name__ == "__main__":
    main()
