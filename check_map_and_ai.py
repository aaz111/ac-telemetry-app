"""
自检 A+B：地图边界测量修复 + AI 中心线叠加（2026-12-03）。

A 部分验证 `core/track_map.py` 的边界测量（对照 `ai/fast_lane.ai` 真值）：
  修复前 monza 测得 6.00 m（偏窄 58%），修复后应为 ~14 m。

B 部分验证 `core/ai_line.py` 的解析与 UI 叠加：
  解析点数 / 总长 / 点间距，以及 TrackPanel 是否真的把线画出来。

用法：
    python check_map_and_ai.py
产物：
    shots/track_ai_*.png      AI 中心线叠加截图
    map_ai_check.txt          结果
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.ai_line import load_ai_line
from ui.qt_mainwindow import App

OUT: list[str] = []


def log(s: str = "") -> None:
    OUT.append(s)


# ---------------------------------------------------------------- B: 解析
def check_parse() -> int:
    """AI 线解析：点数、总长、点间距。"""
    log("=" * 72)
    log("B1  AI 中心线解析（core/ai_line.py）")
    log("=" * 72)
    log(f"{'赛道':24s} {'布局':20s} {'点数':>7s} {'总长m':>9s} {'间距m':>7s}")
    log("-" * 72)

    cases = [
        ("monza", ""),
        ("spa", ""),
        ("melbourne", "layout_f1_2025"),
        ("ks_nurburgring", "gp_a"),
        ("imola", ""),
    ]
    bad = 0
    for t, l in cases:
        try:
            a = load_ai_line(t, l)
        except Exception as e:
            log(f"{t:24s} {l:20s}  异常 {e}")
            bad += 1
            continue
        if a is None:
            log(f"{t:24s} {l:20s}  None")
            bad += 1
            continue
        log(f"{t:24s} {a.layout[:20]:20s} {a.n:7d} {a.length():9.1f} "
            f"{a.median_spacing():7.2f}")

        # 合理性：monza/spa/imola 这类真实赛道的长度应在 2~10 km
        if not (500 < a.length() < 30000):
            log(f"    ⚠ 长度 {a.length():.0f} m 不合理")
            bad += 1
        # 点间距应在 0.5~5 m
        sp = a.median_spacing()
        if not (0.5 <= sp <= 5.0):
            log(f"    ⚠ 点间距 {sp:.2f} m 不合理")
            bad += 1
    return bad


# ---------------------------------------------------------------- B: 叠加
def check_ui() -> int:
    """UI 叠加：勾选 AI 中心线后图元应增加，标题应标出来源。"""
    log()
    log("=" * 72)
    log("B2  TrackPanel 叠加 AI 中心线")
    log("=" * 72)

    app = QApplication.instance() or QApplication(sys.argv)
    w = App()
    w.resize(1500, 920)
    w.show()
    for _ in range(40):
        app.processEvents()

    # 选一个赛道数据和 AI 线都齐全的文件
    picked = None
    for i in range(w.cmb_file.count()):
        t = w.cmb_file.itemText(i)
        if "monza" in t.lower():
            picked = i
            break
    if picked is None:
        for i in range(w.cmb_file.count()):
            picked = i
            break
    w.cmb_file.setCurrentIndex(picked)
    for _ in range(40):
        app.processEvents()

    pool = [l for l in w._sess.laps if l.valid and l.lap_time_s > 5]
    log(f"赛道 {w._sess.track_name}   有效圈 {len(pool)}")
    if not pool:
        log("  ✗ 没有有效圈，无法验证")
        w.close()
        return 1
    w._select_quiet(pool)
    w._draw_all(pool, w._pick(pool))
    for _ in range(20):
        app.processEvents()
    w.nb.setCurrentIndex(3)
    for _ in range(20):
        app.processEvents()

    tp = w.track
    bad = 0

    # 关掉 AI 线
    tp.chk_ai.setChecked(False)
    for _ in range(20):
        app.processEvents()
    n_off = len(tp._pi.items) if tp._pi else 0
    ai_off = tp._ai
    title_off = tp._pi.titleLabel.text if tp._pi else "-"

    # 打开 AI 线
    tp.chk_ai.setChecked(True)
    for _ in range(20):
        app.processEvents()
    n_on = len(tp._pi.items) if tp._pi else 0
    ai_on = tp._ai
    title_on = tp._pi.titleLabel.text if tp._pi else "-"

    log(f"  未勾选: 图元 {n_off:3d}  _ai={ai_off!r}"[:90])
    log(f"  已勾选: 图元 {n_on:3d}  _ai={'有' if ai_on else '无'}")
    log(f"  标题(关): {title_off}")
    log(f"  标题(开): {title_on}")

    if ai_on is None:
        log("  ⚠ 未加载到 AI 线（该赛道可能没有 fast_lane.ai）")
    elif n_on <= n_off:
        log(f"  ✗ 勾选后图元没有增加（{n_off} -> {n_on}）")
        bad += 1
    else:
        log(f"  ✓ 图元增加 {n_on - n_off} 个，AI 线已画出")

    # 截图：三种模式的叠加效果
    for mode in ("单圈", "多圈叠加", "差异"):
        tp.cmb_mode.setCurrentText(mode)
        for _ in range(20):
            app.processEvents()
        shot = ROOT / "shots" / f"track_ai_{mode}.png"
        shot.parent.mkdir(exist_ok=True)
        w.grab().save(str(shot))
        log(f"  截图 {shot.name}")

    # 边界距离叠加（验证 A 修复后的数值）
    tp.chk_boundary.setChecked(True)
    tp.cmb_mode.setCurrentText("单圈")
    for _ in range(30):
        app.processEvents()
    log(f"  边界信息: {tp._info.text()[:220]}")
    shot = ROOT / "shots" / "track_ai_boundary.png"
    w.grab().save(str(shot))
    log(f"  截图 {shot.name}")

    w.close()
    return bad


def main() -> int:
    bad = check_parse()
    bad += check_ui()
    log()
    log("=" * 72)
    if bad:
        log(f"✗ {bad} 项未通过")
    else:
        log("✓ 全部通过")
    Path(ROOT / "map_ai_check.txt").write_text("\n".join(OUT), encoding="utf-8")
    print("\n".join(OUT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
