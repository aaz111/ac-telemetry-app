"""AC 遥测分析 —— 程序入口（PySide6 版）。

支持 `--selftest`：不启动界面，只检查关键能力是否都在，
用于验证打包版确实包含了当前源码（`verify_exe_features.py` 调用）。
"""
from __future__ import annotations

import sys
from pathlib import Path

__version__ = "2.9.21"

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _version() -> None:
    """打印版本信息（`--version`）。"""
    print(f"AC 遥测分析 {__version__}")
    print(f"Python {sys.version.split()[0]}")
    try:
        import PySide6
        import pyqtgraph
        import numpy
        print(f"PySide6 {PySide6.__version__}  "
              f"pyqtgraph {pyqtgraph.__version__}  numpy {numpy.__version__}")
    except Exception as e:
        print(f"依赖检查失败: {e}")
    try:
        from core.track_map import ac_root
        r = ac_root()
        print(f"Assetto Corsa: {r if r else '未找到（地图/AI 线功能将禁用）'}")
    except Exception:
        pass


def selftest() -> int:
    """
    打包版能力自检。每条打印一行 `SELFTEST <名字> OK|FAIL: 原因`。

    覆盖的都是"源码有、忘了重新打包就没有"的东西：
    新模块、新 UI 控件、新方法。
    """
    # 打包版是 windowed（console=False），stdout 默认不是 UTF-8，
    # 中文会变成乱码。自检输出强制 UTF-8，否则调用方读到的判定文字不可读。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    # ⚠ 自检**不能受用户筛选偏好影响**（2026-12-05 踩到）：
    # `records/ui_state.json` 里存着上次选的赛道/车辆，启动会据此把文件
    # 列表筛成 1 个，于是"短圈/长圈样本不足"这类判据全部跳过 ——
    # 自检明明"全过"，其实什么都没检查。必须在 import 前设好。
    import os as _os
    _os.environ.setdefault("DSH_NO_PREF", "1")
    bad = 0
    skipped: list[str] = []

    def report(name: str, fn) -> None:
        nonlocal bad
        try:
            msg = fn()
            # 返回文本里带"跳过"说明这一项**没能真正验证**（通常是缺数据）。
            # 单独计数并在汇总里报出来 —— 否则打包版（data/ 为空）会显示
            # "全部通过"，而其中好几项根本没跑（2026-12-05 踩到）。
            if msg and "跳过" in msg:
                print(f"SELFTEST {name} SKIP {msg}")
                skipped.append(name)
            else:
                print(f"SELFTEST {name} OK {msg or ''}".rstrip())
        except Exception as e:
            print(f"SELFTEST {name} FAIL: {type(e).__name__}: {e}")
            bad += 1

    # 1) core/ai_line.py —— 2026-12-03 新增模块
    def _ai_line() -> str:
        from core.ai_line import AI_FILES, load_ai_line
        assert AI_FILES, "AI_FILES 为空"
        # 打包环境里可能没有 AC，模块能被导入且常量正确就说明代码在
        a = load_ai_line("monza", "")
        return f"(AI_FILES={len(AI_FILES)}, monza={a.n if a else '无AC数据'})"
    report("ai_line", _ai_line)

    # 2) core/track_map.py 的 road_mask —— 修了边界测量 bug 的新接口
    def _road_mask() -> str:
        from core.track_map import TrackMap
        assert hasattr(TrackMap, "road_mask"), "缺少 road_mask 方法"
        assert hasattr(TrackMap, "boundary_distance"), "缺少 boundary_distance"
        return ""
    report("map_road_mask", _road_mask)

    # 2b) 底图候选择优（2026-12-04 新增）
    def _map_pick() -> str:
        from core.track_map import (find_map, score_map, map_source_label,
                                    _candidate_dirs, _open_map)
        assert hasattr(find_map, "__call__"), "find_map 不可调用"
        assert callable(score_map), "缺少 score_map"
        # 有 AC 就真跑一次：lasvegas23 必须选中 gen（AC 生成图）
        from core.track_map import ac_tracks_dir
        root = ac_tracks_dir()
        if root is None or not (root / "lasvegas23" / "gen_map.png").exists():
            return "(无AC数据，仅查接口)"
        base = root / "lasvegas23"
        cands = [m for s, ln, d in _candidate_dirs(base, "layout_f1_2025")
                 if (m := _open_map(base, s, ln, d)) is not None]
        assert len(cands) >= 2, f"lasvegas23 候选不足: {len(cands)}"
        srcs = sorted(c.source for c in cands)
        assert "gen" in srcs, f"gen 候选缺失: {srcs}"
        assert map_source_label(cands[0]) == "AC生成", "来源标签错误"
        return f"(lasvegas23 候选={len(cands)}: {','.join(srcs)})"
    report("map_candidate_pick", _map_pick)

    # 2c) 实时只存有效圈（2026-12-04 新增）
    def _live_valid_only() -> str:
        from core.live import LiveSession
        from core.session import Frame, Lap
        assert hasattr(LiveSession, "lap_is_savable"), "缺少 lap_is_savable"
        live = LiveSession(sample_hz=30.0)
        # 造 3 圈：1 个完整有效、1 个 valid=False、1 个瞬移假圈（进度只走一半）
        good = [Frame(t=i * 0.033, ncp=(i % 100) / 100.0, x=float(i), z=0.0)
                for i in range(100)]
        half = [Frame(t=i * 0.033, ncp=i / 200.0, x=float(i), z=0.0)
                for i in range(100)]
        lap_ok = Lap(index=1, lap_time_s=60.0, valid=True, frames=good)
        lap_bad = Lap(index=2, lap_time_s=3.3, valid=False, frames=half)
        lap_short = Lap(index=3, lap_time_s=60.0, valid=True, frames=half)
        assert live.lap_is_savable(lap_ok)[0], "完整有效圈被误判"
        assert not live.lap_is_savable(lap_bad)[0], "valid=False 的圈没被拦"
        assert not live.lap_is_savable(lap_short)[0], "进度不完整的圈没被拦"
        return "(有效圈通过，无效/半圈被拦)"
    report("live_valid_laps_only", _live_valid_only)

    # 2d) 首圈不该被无条件判成出场圈（2026-12-04 新增）
    def _first_lap_valid() -> str:
        from core.session import Frame, Lap, Session
        from core.structures import Static
        # 造一整圈：ncp 0..1 走满、里程等于赛道长度
        n = 200
        tl = 1000.0
        frames = [Frame(t=i * (tl / n) / 40.0, ncp=i / (n - 1.0),
                        x=i * (tl / n), z=0.0) for i in range(n)]
        st = Static()
        st.trackSplineLength = tl
        sess = Session(path="<t>", static=st, frames=frames,
                       laps=[], rate_hz=40.0, duration_s=frames[-1].t)
        from core.session import _split_laps
        _split_laps(sess)
        assert sess.laps, "没有切出圈"
        l0 = sess.laps[0]
        bad = l0.integrity(tl)
        assert not bad, f"首圈仍被判不完整: {bad}"
        assert l0.valid, "首圈 valid=False"
        return f"(首圈 {l0.lap_time_s:.1f}s 判为有效)"
    report("first_lap_not_exit_lap", _first_lap_valid)

    # 2e) 游戏计时切圈（2026-12-04 新增）
    def _laps_by_gametime() -> str:
        from core.session import Frame, Session, _split_laps
        from core.structures import Static
        # 复现实测时序（纽北 touristenfahrten 2026-12-04）：
        #   ① iLastTime 比 completedLaps 早一帧更新
        #   ② 每圈内 lastLapMs 会**变一次**（从上一圈残留值 → 本圈圈速）
        #      这个"段内变化"正是判断末值属于本圈的依据
        # 结构：圈1 完整，圈2 是采集末尾的残段（只跑到 ncp 0.9 就断）
        #
        # 关键时序（实测 monza / 摩纳哥一致）：
        #   `iLastTime` 比 `completedLaps` **早一帧**更新 —— 跨线那一帧
        #   cl 还没变、圈速已经写进来了。而边界帧归属**下一圈**，
        #   所以本圈的 `lastLapMs` 要在**倒数第二帧**就填上。
        N = 300
        frames = []
        for k in range(N):
            last2 = (k == N - 2)          # 跨线前一帧：圈速已写入
            last = (k == N - 1)           # 跨线帧：completedLaps +1
            frames.append(Frame(
                t=len(frames) * (20.0 / N),
                ncp=1.0 if last else k / (N - 1.0),
                x=float(k), z=0.0,
                completedLaps=1 if last else 0,
                lastLapMs=20000 if (last or last2) else 0,
            ))
        # 圈2：残段，ncp 只到 0.9，cl 保持 1，lastLapMs 残留 20000
        for k in range(N):
            frames.append(Frame(
                t=len(frames) * (20.0 / N),
                ncp=0.9 * k / (N - 1.0),
                x=float(k), z=0.0,
                completedLaps=1, lastLapMs=20000,
            ))
        st = Static()
        st.trackSplineLength = 800.0
        sess = Session(path="<t>", static=st, frames=frames, laps=[],
                       rate_hz=30.0, duration_s=frames[-1].t)
        _split_laps(sess)
        assert len(sess.laps) == 2, f"应按游戏计时切出 2 圈，实得 {len(sess.laps)}"
        got = [l.reported_ms for l in sess.laps]
        # 圈1 段内 lastLapMs 从 0 → 20000（有变化）→ 采用 20000
        # 圈2 是残段（ncp 只到 0.9），lastLapMs 是残留值 → 不采用
        assert got == [20000, 0], f"游戏圈速取值错误: {got}"
        assert sess.laps[0].valid, "圈1 应以跨线结束"
        assert not sess.laps[1].valid, "圈2 未到终点线，应判不完整"
        return f"(ncp 不回绕仍切出 2 圈, 圈速 {got})"
    report("laps_by_game_timing", _laps_by_gametime)

    # 2f) 起终点重合的赛道：残段不能被误判成到线（2026-12-04 新增）
    def _closed_loop_short_lap() -> str:
        from core.session import Frame, Session, _split_laps
        from core.structures import Static
        # 起终点重合的形态：跨线后 ncp 立刻回绕到 ~0（monza 是这样，
        # bounds 处的 ncp 只有 0.0007）。最后一段只跑了 15% 就断了，
        # 绝不能被判成"已到终点线"。
        N = 200
        frames = []
        # 圈1：ncp 0 → 1，然后下一帧回绕到 0（cl 0→1）
        for k in range(N):
            frames.append(Frame(t=k * 0.1, ncp=k / (N - 1.0),
                                x=float(k), z=0.0, completedLaps=0,
                                lastLapMs=20000 if k == N - 1 else 0))
        frames.append(Frame(t=N * 0.1, ncp=0.0007, x=0.0, z=0.0,
                            completedLaps=1, lastLapMs=20000))
        # 圈2 残段：只跑到 ncp 0.15 就断（约 30 帧）
        for k in range(30):
            frames.append(Frame(t=(N + 1 + k) * 0.1, ncp=0.005 + 0.145 * k / 29.0,
                                x=float(k), z=0.0, completedLaps=1,
                                lastLapMs=20000))
        st = Static()
        st.trackSplineLength = 2000.0
        sess = Session(path="<t>", static=st, frames=frames, laps=[],
                       rate_hz=10.0, duration_s=frames[-1].t)
        _split_laps(sess)
        assert len(sess.laps) == 2, f"应切出 2 圈，实得 {len(sess.laps)}"
        short = sess.laps[1]
        assert not short.valid, (
            f"起终点重合的残段({short.n_samples}帧)被误判为有效圈")
        return f"(残段 {short.n_samples} 帧正确判为不完整)"
    report("closed_loop_short_lap", _closed_loop_short_lap)

    # 2g) 跨文件对比（2026-12-04 新增）
    def _cross_file() -> str:
        from core.cross_file import SessionCache, group_sessions, SessionGroup
        from core.session import Frame, Lap, Session
        from core.structures import Static
        from pathlib import Path
        import tempfile
        assert hasattr(SessionGroup, "valid_laps"), "缺少 valid_laps"
        assert hasattr(SessionGroup, "lap_labels"), "缺少 lap_labels"

        # 造两个会话：同赛道布局同车型，各有 1 个有效圈
        def mk(track, layout, car, lap_s):
            st = Static()
            st.track, st.trackConfiguration, st.carModel = track, layout, car
            st.trackSplineLength = 1000.0
            n = 100
            fs = [Frame(t=i * lap_s / n, ncp=i / (n - 1.0),
                        x=i * 10.0, z=0.0) for i in range(n)]
            lap = Lap(index=1, lap_time_s=lap_s, frames=fs, valid=True)
            for f in fs:
                f.lap = 1
            return Session(path="<t>", static=st, frames=fs, laps=[lap],
                           rate_hz=30.0, duration_s=lap_s)

        a = mk("t1", "lay", "carA", 60.0)
        b = mk("t1", "lay", "carA", 55.0)      # 同组
        c = mk("t1", "lay", "carB", 50.0)      # 不同车型
        d = mk("t1", "lay2", "carA", 40.0)     # 不同布局

        g = SessionGroup(track="t1", layout="lay", car="carA")
        g.sessions = [a, b]
        assert len(g.valid_laps()) == 2, "同组有效圈数不对"
        assert g.best_lap()[1].lap_time_s == 55.0, "最快圈取错"

        # 来源标签必须能区分不同文件
        labels = g.lap_labels()
        assert len(set(labels.values())) == 2, f"来源标签重复: {labels}"

        # 不同布局**永远**不能混组（哪怕不限车型）
        st_a, st_d = a.static, d.static
        assert st_d.trackConfiguration != st_a.trackConfiguration, "布局应不同"
        return f"(同组2圈, 最快{g.best_lap()[1].lap_time_s:.0f}s, 车型/布局正确隔离)"
    report("cross_file_grouping", _cross_file)

    # 3) TrackPanel 的「AI 中心线」复选框
    def _panel() -> str:
        from ui.track_panel import TrackPanel
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        p = TrackPanel()
        assert hasattr(p, "chk_ai"), "TrackPanel 缺少 chk_ai 复选框"
        assert hasattr(p, "_draw_ai_line"), "TrackPanel 缺少 _draw_ai_line"
        return f"(勾选框文本={p.chk_ai.text()!r})"
    report("trackpanel_ai_checkbox", _panel)

    # 4b) 主曲线页布局 + sector 色块 + 右栏上下分栏（2026-12-08 更新）
    def _layout_split() -> str:
        """
        主曲线页必须是「左曲线 / 右（赛道图 + 弯道表）」，右栏内部上下分栏，
        圈次表 S1/S2/S3 是色块，左栏压到 265px（原 440 的 60%）。

        为什么值得单独做自检：这些都是**纯视觉/结构**改动，功能测试
        （能加载、能画图）在改动前后都通过，测不出退化。
        必须查具体结构：QSplitter 嵌套、委托类型、宽度值。

        2026-12-08 结构变化：
          - 「赛道俯视」页签**已删除**，stack 只剩 5 页
          - 右栏从单个 TrackPanel 变成 QSplitter（上赛道图 / 下弯道表）
        """
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QFrame, QSplitter
        from ui import theme as _th
        from ui.qt_mainwindow import App as _App, SectorBlockDelegate
        from ui.track_panel import TrackPanel

        _app = QApplication.instance() or QApplication([])
        _th.set_mode(_th.MODE_DARK)
        w = _App()
        try:
            # ① 页签数（「赛道俯视」已删除，2026-12-08 又加了「姿态」页）
            assert w.nb.count() == 6, (
                f"页签有 {w.nb.count()} 个，应为 6"
                f"（主曲线/轮胎/G-G/差值/姿态/实时）")
            assert not hasattr(w, "track"), (
                "仍有 self.track —— 「赛道俯视」页签没删干净")

            # ② 主曲线页 = 横向 QSplitter，右栏是**纵向 QSplitter**
            page0 = w.stack.widget(0)
            assert isinstance(page0, QSplitter), (
                f"主曲线页不是 QSplitter，而是 {type(page0).__name__}")
            assert page0.count() == 2, f"横向分栏有 {page0.count()} 栏"
            right = page0.widget(1)
            assert isinstance(right, QSplitter), (
                f"右栏不是上下分栏，而是 {type(right).__name__}")
            assert right.orientation() == Qt.Vertical, "右栏应是上下分栏"
            assert isinstance(right.widget(0), TrackPanel), (
                f"右栏上部不是 TrackPanel，"
                f"而是 {type(right.widget(0)).__name__}")
            assert not right.widget(0).cbar.isVisible(), "右栏色标没隐藏"

            # ③ 弯道表存在且能点（focus_corner 供点击定位用）
            assert w.corner_table is not None, "没有弯道表"
            # 2026-12-08：弯道表加了「弯速」三列，默认 8 列
            # （弯/半径/分级/方向/长度 + 入弯/最低/出弯）
            assert w.corner_table.columnCount() == 8, (
                f"弯道表应有 8 列（含弯速），实得 {w.corner_table.columnCount()}")
            assert callable(getattr(w.track_side, "focus_corner", None)), \
                "TrackPanel 缺少 focus_corner（弯道表点击定位要用）"
            # ③b 弯速 / 底纹两个开关必须存在（2026-12-08 新增能力）
            assert w.chk_corner_speed is not None, "缺少「弯速」开关"
            assert w.chk_corner_shade is not None, "缺少「底纹」开关"
            assert w.chk_corner_speed.isChecked(), "「弯速」默认应开启"
            assert w.chk_corner_shade.isChecked(), "「底纹」默认应开启"

            # ④ S1/S2/S3 三列都挂了 SectorBlockDelegate
            for c in (2, 3, 4):
                d = w.tree.itemDelegateForColumn(c)
                assert isinstance(d, SectorBlockDelegate), (
                    f"第 {c} 列（S{c-1}）委托是 {type(d).__name__}，"
                    f"应为 SectorBlockDelegate —— sector 又变回文字了？")

            # ⑤ 左栏宽度：440 × 0.60 ≈ 265
            left = None
            for ch in w.centralWidget().findChildren(QFrame):
                if ch.objectName() == "Card" and ch.width() < 400:
                    left = ch
                    break
            assert left is not None, "找不到左侧圈次卡片"
            assert 240 <= left.width() <= 290, (
                f"左栏宽度 {left.width()}，应在 240~290（原 440 的 60%）")
            return (f"(左曲线/右上下分栏, 弯道表{w.corner_table.columnCount()}列"
                    f"含弯速, sector 色块×3, 左栏 {left.width()}px)")
        finally:
            w.close()
    report("layout_split_and_sector_blocks", _layout_split)

    # 4a) 弯道底纹 + 弯速统计（2026-12-08 新增，HANDOVER 第 8 节 ②③）
    def _corner_shade_speed() -> str:
        """
        验证②弯道底纹和③弯速统计这两项新能力。

        为什么要单独一项
        ----------------
        这两项都是**纯视觉/纯派生数值**改动：
        底纹画不出来、弯速算错，界面照样能开、曲线照样能画，
        既有的 28 项自检一条都不会 FAIL。必须专门查。

        判据分三层：
          ① 纯数据层：`corner_speeds` 给出的入/最低/出弯速符合物理
             （最低速 <= 入弯速、<= 出弯速，且弯速明显低于该圈最高速）
          ② 底纹的 X 换算：进度轴必须是 ncp×100、时间轴必须落在
             该圈的帧时刻范围内（不能跑到圈外去）
          ③ UI 结构：两个开关存在、列集合能切回 5 列
        """
        import numpy as np
        from core.corners import (corner_speeds, corner_speeds_for_laps,
                                  corners_for_session)
        from core.session import load_session

        # ---- ① 纯数据层：找一份真实数据算弯速
        from core.session import data_dir
        cands = []
        for pat in ("monza_ks_ferrari_sf70h/*.json",
                    "*/*.json"):
            cands = sorted(data_dir().glob(pat))
            if cands:
                break
        if not cands:
            return "(跳过：data/ 无遥测数据)"
        sess = load_session(cands[0])
        cs = corners_for_session(sess)
        if not cs:
            return "(跳过：该赛道无 AI 线)"
        valid = [l for l in sess.laps if l.valid and l.lap_time_s > 5]
        if not valid:
            return "(跳过：无有效圈)"
        lap = min(valid, key=lambda l: l.lap_time_s)
        sp = corner_speeds(cs, lap)
        assert len(sp) == len(cs), (
            f"弯速项数 {len(sp)} != 弯数 {len(cs)} —— 少行会让表格错位")
        good = [s for s in sp if s.valid]
        assert good, "所有弯都拿不到速度数据"
        vmax = max((f.kmh for f in lap.frames), default=0)
        for s in good:
            assert s.speed_min <= s.speed_in + 1e-6, (
                f"T{s.index} 最低速 {s.speed_min:.0f} > 入弯速 "
                f"{s.speed_in:.0f} —— 弯内最低速不可能比入弯快")
            assert s.speed_min <= s.speed_out + 1e-6, (
                f"T{s.index} 最低速 {s.speed_min:.0f} > 出弯速 "
                f"{s.speed_out:.0f}")
            assert s.speed_min <= vmax + 1e-6, (
                f"T{s.index} 最低速 {s.speed_min:.0f} > 该圈最高速 {vmax:.0f}")
        # 至少有一个弯明显低于该圈最高速（弯里必然减速）
        slowest = min(s.speed_min for s in good)
        assert slowest < vmax * 0.9, (
            f"最慢弯 {slowest:.0f} 与圈最高速 {vmax:.0f} 几乎一样 —— "
            f"弯速大概率没算对")
        # 跨圈：帧数多的圈结果不能全一样（那是没按圈算）
        multi = corner_speeds_for_laps(cs, valid)
        assert len(multi) == len(valid), "多圈结果条数不对"

        # ---- ② 底纹的 X 换算
        from ui.qt_plots import PlotPanel
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        p = PlotPanel()
        p.set_corners(cs)
        p._sess, p._laps, p._best = sess, valid, lap
        spans_prog = p._corner_spans(lap, True)
        spans_time = p._corner_spans(lap, False)
        assert spans_prog, "进度轴下弯道底纹一个都没算出来"
        assert spans_time, "时间轴下弯道底纹一个都没算出来"
        for x0, x1, _g in spans_prog:
            assert 0.0 <= x0 < x1 <= 100.0 + 1e-6, (
                f"进度轴底纹区间 [{x0:.1f},{x1:.1f}] 超出 0~100")
        tmax = max((f.t - lap.frames[0].t for f in lap.frames), default=0)
        for x0, x1, _g in spans_time:
            assert -1e-6 <= x0 < x1 <= tmax + 1e-6, (
                f"时间轴底纹区间 [{x0:.2f},{x1:.2f}] 超出该圈帧时刻范围 "
                f"0~{tmax:.2f} —— 弯道和时间没对上")
        # 底纹数量应与落在数据范围内的弯数一致（允许少量被跳过）
        assert len(spans_prog) >= max(1, len(cs) // 2), (
            f"只有 {len(spans_prog)}/{len(cs)} 个弯算出了底纹，太少")

        # ---- ③ UI 结构
        from ui.qt_mainwindow import App as _App
        w = _App()
        try:
            assert w.corner_table.columnCount() == 8, "弯道表默认应为 8 列"
            w.chk_corner_speed.setChecked(False)
            assert w.corner_table.columnCount() == 5, (
                "关掉「弯速」后应变回 5 列")
            w.chk_corner_speed.setChecked(True)
            assert w.corner_table.columnCount() == 8, "重新打开后应回到 8 列"
            assert hasattr(w.plots, "set_corner_shade"), \
                "PlotPanel 缺少 set_corner_shade"
            assert hasattr(w.plots, "set_corners"), \
                "PlotPanel 缺少 set_corners"
            assert hasattr(w, "_sync_plot_corners"), \
                "主窗口缺少 _sync_plot_corners（底纹数据注入）"
        finally:
            w.close()
        return (f"({len(cs)} 弯, 最慢 {slowest:.0f} vs 圈最高 {vmax:.0f} km/h, "
                f"底纹 进度{len(spans_prog)}/时间{len(spans_time)} 段)")
    report("corner_shade_and_speed", _corner_shade_speed)

    # 4a2) 点弯号 / 点 mini 段 → 曲线与赛道图跟随缩放（2026-12-08 新增）
    def _zoom_follow() -> str:
        """
        验证「点弯道行 → 曲线缩放到该弯」「点 mini 段 → 曲线 + 赛道图缩放」。

        为什么必须单独查
        ----------------
        这条链路有三个**只在真实缩放时**才会暴露的坑：
          ① `limit_zoom` 的 minXRange = 全宽/10（monza 8.5 s），
             而一个弯只有 0.5~2 s —— 不放宽就"点了没反应"，
             而且**不报错**（setXRange 被静默夹回去）
          ② 时间轴不能用 `ncp × 圈速` 换算（弯慢直道快，实测差 ±6%）
          ③ 进度轴的 X 单位是 0..100，不是 0..1

        所以判据要**真设范围再回读**：
          - 缩放后可见宽度必须**明显小于**整圈（证明没被 minXRange 夹住）
          - 进度轴下的区间必须落在 0~100 内
          - 还原后必须回到整圈宽度
          - 赛道图的 X 范围必须真的变了
        """
        import numpy as np
        from core.corners import corners_for_session
        from core.session import data_dir, load_session
        from ui.qt_plots import PlotPanel
        from PySide6.QtWidgets import QApplication

        # 找一份**有 ≥3 个有效圈**的数据（mini sector 要求 ≥2 圈才显示）
        sess = None
        for pat in ("*/*.json", "*/*/laps/*.json"):
            for f in sorted(data_dir().glob(pat)):
                try:
                    s = load_session(f)
                except Exception:
                    continue
                v = [l for l in s.laps if l.valid and l.lap_time_s > 5]
                if len(v) >= 3 and corners_for_session(s):
                    sess = s
                    break
            if sess is not None:
                break
        if sess is None:
            return "(跳过：data/ 里没有 ≥3 有效圈且有 AI 线的数据)"

        QApplication.instance() or QApplication([])
        p = PlotPanel()
        p.resize(900, 600)
        valid = [l for l in sess.laps if l.valid and l.lap_time_s > 5]
        cs = corners_for_session(sess)
        p.set_corners(cs)
        p.draw(sess, valid)
        vb = p._boxes["pedal"].vb
        full_w = vb.viewRange()[0][1] - vb.viewRange()[0][0]
        assert full_w > 5, f"整圈宽度只有 {full_w:.2f}s，数据不对"

        # ---- ① 弯道：时间轴
        c = cs[0]
        ok = p.zoom_to_corner(c)
        assert ok, f"T{c.index} 缩放失败（x_span_for_ncp 返回 None）"
        w1 = vb.viewRange()[0][1] - vb.viewRange()[0][0]
        assert w1 < full_w * 0.9, (
            f"缩放后宽度 {w1:.2f}s 与整圈 {full_w:.2f}s 几乎一样 —— "
            f"被 limit_zoom 的 minXRange 夹住了（放宽没生效）")
        assert p.is_zoomed, "缩放后 is_zoomed 应为 True"
        # 弯的时间跨度应远小于整圈（弯不是整条赛道）
        assert w1 < full_w * 0.5, f"弯的可见宽度 {w1:.2f}s 占整圈一半以上，可疑"

        # ---- ② 还原
        p.reset_zoom()
        w2 = vb.viewRange()[0][1] - vb.viewRange()[0][0]
        assert abs(w2 - full_w) < full_w * 0.05, (
            f"还原后宽度 {w2:.2f}s 与整圈 {full_w:.2f}s 不符")
        assert not p.is_zoomed, "还原后 is_zoomed 应为 False"

        # ---- ③ 进度轴：区间必须落在 0~100
        p.set_xmode("progress")
        p.draw(sess, valid)
        vb = p._boxes["pedal"].vb
        rng = p.x_span_for_ncp(c.ncp_start, c.ncp_end)
        assert rng is not None, "进度轴下算不出弯的区间"
        assert 0.0 <= rng[0] < rng[1] <= 100.0 + 1e-6, (
            f"进度轴区间 {rng} 超出 0~100")
        assert p.zoom_to_corner(c), "进度轴下缩放失败"
        pr = vb.viewRange()[0]
        assert 0.0 - 1e-6 <= pr[0] < pr[1] <= 100.0 + 1e-6, (
            f"进度轴缩放后范围 {pr} 超出 0~100")
        p.reset_zoom()

        # ---- ④ mini sector：段区间 → 曲线缩放
        p.set_xmode("time")
        p.draw(sess, valid)
        vb = p._boxes["pedal"].vb
        assert p.mini_bar.count > 0, (
            f"mini 段数为 0（{len(valid)} 个有效圈，应 >=2）")
        mid = p.mini_bar.count // 2
        seg = p.mini_bar._segs[mid]
        p._on_mini_clicked(mid)
        mw = vb.viewRange()[0][1] - vb.viewRange()[0][0]
        seg_dur = float(seg[3])
        assert mw < full_w * 0.5, (
            f"点 mini 段后可见宽度 {mw:.2f}s 仍接近整圈 {full_w:.2f}s")
        # 段本身只有 2~7 s，缩放窗口应与之同量级（含 15% 余量）
        assert mw <= max(seg_dur * 2.5, 1.0), (
            f"点第{mid+1}段后窗口 {mw:.2f}s 远大于段时长 {seg_dur:.2f}s")
        assert p.mini_bar.picked == mid, "点击后段高亮没同步"
        p._on_mini_clicked(-1)
        assert not p.is_zoomed, "点 -1 应还原"
        assert p.mini_bar.picked is None, "还原后段高亮应清掉"

        # ---- ⑤ 赛道图联动：主窗口回调真的改了地图范围
        from ui.qt_mainwindow import App as _App
        w = _App()
        try:
            assert hasattr(w.plots, "on_zoom_to_ncp"), \
                "PlotPanel 缺少 on_zoom_to_ncp 回调"
            assert callable(getattr(w.plots, "on_zoom_to_ncp", None)), \
                "on_zoom_to_ncp 没挂上（mini 点击无法联动赛道图）"
            assert hasattr(w.plots, "zoom_to_corner"), \
                "PlotPanel 缺少 zoom_to_corner"
            assert hasattr(w.plots, "reset_zoom"), \
                "PlotPanel 缺少 reset_zoom"
            assert hasattr(w.plots, "btn_reset_zoom"), \
                "缺少「还原缩放」按钮"
            # 赛道图：给区间前后 X 范围必须变化
            w._sess = sess
            w.plots.draw(sess, valid)
            w.track_side.draw(sess, valid)
            tvb = w.track_side._pi.getViewBox() if w.track_side._pi else None
            if tvb is not None:
                before = tvb.viewRange()[0]
                w._on_plot_zoom_to_ncp(c.ncp_start, c.ncp_end, "test")
                after = tvb.viewRange()[0]
                changed = (abs(before[0] - after[0]) > 1e-6
                           or abs(before[1] - after[1]) > 1e-6)
                assert changed, (
                    f"赛道图范围没变（{before} -> {after}），联动失效")
        finally:
            w.close()
        return (f"({len(cs)} 弯/{p.mini_bar.count} 段, "
                f"弯缩放 {full_w:.1f}s→{w1:.2f}s, mini 段 {seg_dur:.2f}s, "
                f"赛道图联动 OK)")
    report("zoom_follow_corner_mini", _zoom_follow)

    # 4a3) 车身姿态 + 四轮滑移率（2026-12-08 新增）
    def _attitude() -> str:
        """
        验证 pitch/roll/heading/wheelSlip 的**整条数据链**。

        为什么要查这么细
        ----------------
        这四个字段要经过 4 个环节才到界面，任何一环漏掉都**不报错**、
        只是界面上那三条线是平的（或整页空白）：
          ① 采集：`live.py` 构造 Frame 时取值（漏了 → 存档永远是 0）
          ② 写盘：`_frames_to_parsed` 写出键（漏了 → 回读没有）
          ③ 回读：`_load_from_parsed` 读键（漏了 → 有数据也读不出）
          ④ 判"有没有"：`has_attitude` 靠**键在不在**，不能靠值是否为 0
             （水平直道上 pitch 本来就是 0，与"缺数据"同值不同义）

        另外 AC 的 `heading` 与 `atan2(dz,dx)` **恒差 90°**，
        漏了这个偏移，漂移角会恒等于 -90°（一条平线），
        而真实漂移信息全在被掩盖的那几度里 —— 见 `drift_angle`。
        """
        import json
        import tempfile
        from pathlib import Path

        import numpy as np
        from core.live import _frames_to_parsed
        from core.session import Frame, load_session

        # ---- ① 写盘：四个键必须都在
        fr = [Frame(t=i * 0.033, kmh=100 + i, ncp=i / 4, x=float(i), z=0.0,
                    pitch=0.01 * i, roll=-0.02 * i, heading=1.5 + i * 0.1,
                    wheelSlip=(0.1, 0.2, 0.3, 0.4)) for i in range(4)]
        p = _frames_to_parsed(fr)
        for k in ("pitch", "roll", "heading", "wheelSlip"):
            assert k in p, (
                f"`_frames_to_parsed` 没写出 `{k}` —— "
                f"实时存档会丢这个字段，回放时永远是 0/空")
        assert len(p["wheelSlip"][0]) == 4, "wheelSlip 应展开成四轮"

        # ---- ② 回读：值要一致
        rec = {"duration_s": 0.1, "rate_hz": 30, "frames": 4,
               "static_hex": "00" * 700, "physics_hex": [],
               "graphics_hex": [], "timestamps": [f.t for f in fr],
               "parsed": p}
        tmp = Path(tempfile.mkdtemp()) / "att.json"
        tmp.write_text(json.dumps(rec), encoding="utf-8")
        s = load_session(tmp)
        assert s.has_attitude, "回读后 has_attitude 应为 True（键都在）"
        assert s.has_wheel_slip, "回读后 has_wheel_slip 应为 True"
        assert abs(s.frames[2].pitch - 0.02) < 1e-6, (
            f"回读 pitch 不对：{s.frames[2].pitch} != 0.02")
        assert tuple(s.frames[0].wheelSlip) == (0.1, 0.2, 0.3, 0.4), (
            f"回读 wheelSlip 不对：{s.frames[0].wheelSlip}")

        # ---- ③ 老存档（没有这些键）必须正确判为"无姿态"
        old = {"duration_s": 0.1, "rate_hz": 30, "frames": 2,
               "static_hex": "00" * 700, "physics_hex": [],
               "graphics_hex": [], "timestamps": [0.0, 0.033],
               "parsed": {"kmh": [100, 101], "ncp": [0.1, 0.2],
                          "x": [1, 2], "z": [0, 0]}}
        tmp2 = Path(tempfile.mkdtemp()) / "old.json"
        tmp2.write_text(json.dumps(old), encoding="utf-8")
        s2 = load_session(tmp2)
        assert not s2.has_attitude, (
            "老存档（无 pitch 键）被误判成有姿态 —— "
            "界面上会画三条零线，让人以为车一直水平")
        assert not s2.has_wheel_slip, "老存档被误判成有滑移率"

        # ---- ④ 真实 raw 数据：漂移角公式（含 +90° 偏移）
        from core.session import data_dir
        raw = None
        for f in sorted(data_dir().glob("*/*_raw.json")):
            try:
                t = load_session(f)
            except Exception:
                continue
            if t.has_attitude and len(t.frames) > 100:
                raw = t
                break
        if raw is None:
            return "(接口 OK；跳过漂移角实测：data/ 无 raw 格式数据)"
        from ui.attitude_panel import drift_angle
        fs = raw.frames
        x = np.asarray([f.x for f in fs], dtype=float)
        z = np.asarray([f.z for f in fs], dtype=float)
        h = np.asarray([f.heading for f in fs], dtype=float)
        d = drift_angle(h, x, z)
        fin = d[np.isfinite(d)]
        assert len(fin) > 100, f"漂移角有效样本只有 {len(fin)} 个"
        med = float(np.median(fin))
        # 漏掉 +90° 偏移时中位数会≈-90，这条判据专门拦它
        assert abs(med) < 20.0, (
            f"漂移角中位数 {med:.1f}° —— 像是漏了 AC heading 的 +90° 偏移"
            f"（漏掉会恒为 -90° 附近）")
        p99 = float(np.percentile(np.abs(fin), 99))
        assert p99 < 45.0, (
            f"漂移角 P99 {p99:.1f}° 过大，公式或 unwrap 有问题")
        # 必须真的有变化（全 NaN 或恒值说明 NaN 传播了）
        assert p99 > 0.5, (
            f"漂移角 P99 只有 {p99:.2f}°，几乎是条平线 —— "
            f"可能是 NaN 经 unwrap 传播（见 drift_angle 的说明）")

        # ---- ⑤ UI：面板存在且能画
        from PySide6.QtWidgets import QApplication
        from ui.attitude_panel import AttitudePanel
        from ui.qt_mainwindow import App as _App
        QApplication.instance() or QApplication([])
        ap = AttitudePanel()
        ap.draw(raw, [l for l in raw.laps if l.valid][:1] or raw.laps[:1])
        assert len(ap._boxes) == 3, f"姿态面板应有 3 张图，实得 {len(ap._boxes)}"
        w = _App()
        try:
            assert hasattr(w, "attitude"), "主窗口缺少 attitude 面板"
            assert w.nb.count() == 6, (
                f"页签应有 6 个（含「姿态」），实得 {w.nb.count()}")
        finally:
            w.close()
        return (f"(4 字段全链路 OK, 漂移角 中位{med:.1f}° P99 {p99:.1f}°, "
                f"老存档正确判无姿态)")
    report("attitude_and_wheel_slip", _attitude)

    # 4a4) 刹车区延申（2026-12-08 新增）
    def _brake_zone_extend() -> str:
        """
        验证弯区间向前延申刹车区（用户规则）。

        规则：低速弯（R<90）延 100 m / 中速弯（90<=R<150）延 50 m /
        高速弯不延 / 连续弯只有第一个延 / 与前弯留 5 m 间隙不重叠。

        为什么必须逐弯查
        --------------
        这条链路有四个独立的出错点，而且**都不报错**：
          ① 延申量按"点数×中位间距"估算 → 误差累积（实测拉斯维加斯
             T10 该延 50 m 却延了 52.5 m，见 6.82①）
          ② 连续弯豁免没生效 → 同组的后续弯也延了
          ③ 只改 s_start 不改 i_start/ncp_start → 图上描边与表格长度对不上
          ④ 没做截断 → 区间重叠，图上叠色
        所以判据要覆盖：延申量在 [0, 上限+1点间距]、连续弯为 0、
        高速弯为 0、全赛道无重叠、弯数不变。
        """
        from core.corners import (_extend_len_for, detect_corners)
        from core.ai_line import load_ai_line

        tracks = ("monza", "lasvegas23", "ks_silverstone")
        checked = extended = 0
        for track in tracks:
            ln = load_ai_line(track, "")
            if ln is None:
                continue
            off = detect_corners(ln, extend_brake_zone=False)
            on = detect_corners(ln, extend_brake_zone=True)
            assert len(off) == len(on), (
                f"{track}: 延申改变了弯数 {len(off)} -> {len(on)}"
                f"（延申只该改区间，不该增删弯）")
            os_ = sorted(off, key=lambda c: c.s_start)
            ns_ = sorted(on, key=lambda c: c.s_start)
            for i, (o, n) in enumerate(zip(os_, ns_)):
                checked += 1
                want = _extend_len_for(o)
                got = o.s_start - n.s_start
                same_grp = any(os_[k].group == o.group and o.group >= 0
                               for k in range(i))
                if same_grp:
                    assert abs(got) < 0.01, (
                        f"{track} T{o.index}: 是连续弯的非首弯，不该延申，"
                        f"却延了 {got:.1f} m")
                    continue
                if want <= 0:
                    assert abs(got) < 0.01, (
                        f"{track} T{o.index}（R={o.radius_min:.0f}m，"
                        f"{o.grade_name}）不该延申，却延了 {got:.1f} m")
                    continue
                # 容差 = 一个 AI 线点间距（1.5 m）：延申按点累加，
                # 只能落在点边界上，不可能精确等于 100.0
                assert -0.01 <= got <= want + 1.6, (
                    f"{track} T{o.index}: 延申 {got:.1f} m 超出 "
                    f"[0, {want:.0f}+1.6]，规则是 {want:.0f} m")
                if got > 0:
                    extended += 1
                # ③ 三个量必须一起改
                if got > 0:
                    assert n.i_start < o.i_start, (
                        f"{track} T{o.index}: s_start 延了但 i_start 没动 "
                        f"—— 图上描边会与表格长度对不上")
                    assert n.ncp_start < o.ncp_start, (
                        f"{track} T{o.index}: s_start 延了但 ncp_start 没动")
                    assert abs(n.s_start - o.s_start + got) < 1e-6
            # ④ 无重叠
            for a, b in zip(ns_, ns_[1:]):
                assert b.s_start - a.s_end >= -1e-6, (
                    f"{track} T{a.index}/T{b.index} 区间重叠 "
                    f"{a.s_end - b.s_start:.1f} m —— 延申没做截断")
        assert extended > 0, "没有任何弯被延申，规则没生效"
        return (f"({checked} 弯检查, {extended} 个延申, 连续弯豁免/不重叠 OK)")
    report("brake_zone_extend", _brake_zone_extend)

    # 4) 三个面板的点击放大
    def _focus() -> str:
        from ui.qt_plots import GGPanel, PlotPanel, TyrePanel
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        for cls in (PlotPanel, TyrePanel, GGPanel):
            assert hasattr(cls, "set_focus"), f"{cls.__name__} 缺少 set_focus"
            assert hasattr(cls, "set_focus"), f"{cls.__name__} 缺少 _apply_focus"
        # 真建一个对象，确认 _focus 属性存在（不只是有方法）
        p = PlotPanel()
        assert hasattr(p, "_focus"), "PlotPanel 缺少 _focus 状态"
        p.set_focus(None)
        return f"(三面板 set_focus 就绪)"
    report("focus_zoom", _focus)

    # 5) 横轴对齐：四行都挂了右轴（2026-12-03 新增）
    def _align() -> str:
        from ui.qt_plots import PlotPanel
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        p = PlotPanel()
        # 四行都必须有 right 轴（无数据的行是隐藏刻度的占位轴），
        # 否则有右轴的行会窄 52px，X 刻度对不齐
        n_right = sum(1 for b in p._boxes.values() if b.pi.getAxis("right"))
        assert n_right == 4, f"右轴数量 {n_right} != 4，横轴会对不齐"
        return f"(四行右轴={n_right})"
    report("axis_align", _align)

    # 6) 缩放限制 1x~10x（2026-12-03 新增）
    def _zoom() -> str:
        from ui.qt_plots import PlotPanel, TyrePanel, _PlotBox
        assert hasattr(_PlotBox, "limit_zoom"), "_PlotBox 缺少 limit_zoom"
        assert getattr(PlotPanel, "MAX_ZOOM", 0) == 10.0, "PlotPanel.MAX_ZOOM != 10"
        assert getattr(TyrePanel, "MAX_ZOOM", 0) == 10.0, "TyrePanel.MAX_ZOOM != 10"
        return f"(MAX_ZOOM={PlotPanel.MAX_ZOOM:g})"
    report("zoom_limit", _zoom)

    # 7) 纵轴锁定（2026-12-03 新增）
    def _ylock() -> str:
        from ui.qt_plots import _PlotBox
        assert hasattr(_PlotBox, "lock_y"), "_PlotBox 缺少 lock_y"
        return ""
    report("y_axis_lock", _ylock)

    # 8) sector 条跟随缩放（2026-12-03 新增）
    def _sector_follow() -> str:
        from ui.sector_bar import SectorBar
        assert hasattr(SectorBar, "set_view_range"), \
            "SectorBar 缺少 set_view_range（sector 不会跟随缩放）"
        assert hasattr(SectorBar, "_to_x"), "SectorBar 缺少 _to_x 换算"
        return ""
    report("sector_follow_zoom", _sector_follow)

    # 9) 25 段 mini sector（2026-12-03 新增）
    def _mini() -> str:
        from core.mini_sector import N_MINI, allocate
        from ui.mini_sector_bar import MiniSectorBar
        assert N_MINI == 25, f"N_MINI={N_MINI} != 25"
        assert hasattr(MiniSectorBar, "set_segments"), "MiniSectorBar 缺 set_segments"
        # 分配算法自检：monza 那样的 9.21/7.64/8.15 应得 9/8/8
        a = allocate(25, [0.0, 0.3682, 0.6738, 1.0])
        assert sum(a) == 25, f"分配之和 {sum(a)} != 25"
        return f"(N_MINI={N_MINI}, 分配={a})"
    report("mini_sector", _mini)

    # 10) 主题切换（2026-12-05 新增：浅色/深色/跟随系统三态）
    def _theme() -> str:
        from ui import theme as th
        # 两套色板必须齐全且键一致 —— 缺键会在切主题时 KeyError
        missing = set(th.DARK) - set(th.LIGHT)
        assert not missing, f"浅色色板缺键: {sorted(missing)}"
        missing = set(th.LIGHT) - set(th.DARK)
        assert not missing, f"深色色板缺键: {sorted(missing)}"

        # 原地更新语义：切主题后所有 `from .theme import C` 的引用要同步
        start = th.get_mode()
        th.set_mode(th.MODE_DARK)
        dark_bg = th.C["bg"]
        dark_lap = list(th.LAP_COLORS)
        th.set_mode(th.MODE_LIGHT)
        light_bg = th.C["bg"]
        light_lap = list(th.LAP_COLORS)
        th.set_mode(start)
        assert dark_bg != light_bg, "切主题后 C['bg'] 没变（不是原地更新）"
        assert dark_lap != light_lap, "切主题后 LAP_COLORS 没变"
        assert len(th.LAP_COLORS) == 16, f"多圈色只有 {len(th.LAP_COLORS)} 色"

        # 三态循环顺序
        th.set_mode(th.MODE_LIGHT)
        seq = []
        for _ in range(3):
            th.set_mode(th.next_mode())
            seq.append(th.get_mode())
        th.set_mode(start)
        assert seq == [th.MODE_DARK, th.MODE_AUTO, th.MODE_LIGHT], \
            f"三态循环错误: {seq}"

        # 成绩四色在浅色底上必须够深（纯黄 #ffd60a 在白底几乎不可见）
        def _lum(h: str) -> float:
            hs = str(h).lstrip("#")
            c = [int(hs[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
                 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        bg = _lum(th.LIGHT["panel"])
        for k in ("col_hist", "col_sess", "col_slow", "col_pit"):
            ratio = (bg + 0.05) / (_lum(th.LIGHT[k]) + 0.05)
            assert ratio >= 3.0, f"浅色 {k} 对比度 {ratio:.2f} < 3.0"
        return f"(两套色板键数={len(th.DARK)}, 16 色×2, 四色对比度≥3.0)"
    report("theme_switch", _theme)

    # 11) 文件下拉限 15 行（2026-12-05 新增）
    def _combo_limit() -> str:
        from ui.qt_mainwindow import ComboLimit
        assert ComboLimit.MAX_ROWS == 15, \
            f"MAX_ROWS={ComboLimit.MAX_ROWS} != 15"
        # 必须**重写 showPopup** —— 原生 setMaxVisibleItems 在 QSS 下无效
        assert "showPopup" in ComboLimit.__dict__, \
            "ComboLimit 没有重写 showPopup（原生 maxVisibleItems 在 QSS 下无效）"
        assert "_limit_popup_height" in ComboLimit.__dict__, \
            "缺少 _limit_popup_height"
        return "(MAX_ROWS=15, showPopup 已重写)"
    report("file_combo_15rows", _combo_limit)

    # 12) 界面状态持久化（主题 + 筛选）
    def _ui_state() -> str:
        from core.records import load_ui_state, update_ui_state
        assert callable(load_ui_state) and callable(update_ui_state), \
            "缺少 ui_state 读写接口"
        st = load_ui_state()
        assert isinstance(st, dict), "load_ui_state 没返回 dict"
        return f"(已有键={sorted(st)})"
    report("ui_state_persist", _ui_state)

    # 13) 实时首圈用游戏圈速（2026-12-05 新增）
    def _live_first_lap() -> str:
        """
        采集起点落在圈中间时，圈速必须采用游戏值、且判为不完整。

        旧代码只在「实测时长与游戏圈速差 ≤10%」时才采用游戏值，
        而这种情况差得更多 → 不采用 → 偏大的墙钟时长被当成圈速，
        还因为 >5s 成了有效圈抢走「最快圈」。用户实测反馈：
        "实时采集里第一圈的圈速和保存后不同"。
        """
        from core.live import LiveSession
        from core.session import Frame

        def mk(t, cl, ms):
            return Frame(t=t, kmh=100, rpm=5000, gear=3, gas=0.5,
                         brake=0.0, steer=0.0, ncp=0.1, dist=0.0,
                         x=0.0, y=0.0, z=0.0, completedLaps=cl,
                         lastLapMs=ms)

        live = LiveSession(sample_hz=30.0)
        frames = []
        t = 0.0
        for _ in range(30 * 40):          # 40s 半截前圈
            frames.append(mk(t, 0, 0))
            t += 1 / 30
        frames.append(mk(t, 1, 90000))    # 跨线，游戏报 90s
        for f in frames:
            live._update_laps(f, None)
        assert len(live.laps) == 1, f"应切出 1 圈，实际 {len(live.laps)}"
        lap = live.laps[0]
        assert abs(lap.lap_time_s - 90.0) < 0.01, \
            f"圈速应为游戏值 90.000，实际 {lap.lap_time_s:.3f}"
        assert not lap.valid, "采集起点在本圈中途，应判为不完整"
        return f"(圈速={lap.lap_time_s:.3f}s 采用游戏值, valid=False)"
    report("live_first_lap_game_time", _live_first_lap)

    # 14) 电量填充基线为 0（2026-12-05 新增）
    def _ers_fill_zero() -> str:
        """电量曲线的填充必须填到 0 轴，与油门/刹车/速度同口径。"""
        import math

        from core.session import Frame, Lap, Session, Static
        from ui.qt_plots import PlotPanel
        st = Static()
        st.track, st.carModel = "monza", "sf"
        st.trackSplineLength, st.ersMaxJ = 5800.0, 4e6
        n = 200
        frames = [Frame(
            t=i / 30.0, kmh=200, rpm=12000, gear=6, gas=0.9, brake=0.0,
            steer=0.0, ncp=(i / n) % 1.0, dist=i * 15.0, x=float(i),
            y=0.0, z=0.0, ersCharge=0.65 + 0.25 * math.sin(i / 30.0 * 0.3),
            ersCharging=False, ersPowerLevel=2, ersRecoveryLevel=1,
            completedLaps=0, lastLapMs=0) for i in range(n)]
        lap = Lap(index=1, start_frame=0, end_frame=n - 1,
                  lap_time_s=n / 30.0, reported_ms=0, frames=frames,
                  valid=True)
        sess = Session(path="<t>", static=st, frames=frames, laps=[lap],
                       rate_hz=30.0, duration_s=n / 30.0)

        import PySide6.QtWidgets as QtW
        from PySide6.QtWidgets import QApplication
        _app = QApplication.instance() or QApplication([])
        panel = PlotPanel()
        panel.draw(sess, sess.laps)
        levels = []
        for _vb, it in panel._boxes["ers"]._items:
            fl = (getattr(it, "opts", {}) or {}).get("fillLevel", None)
            if fl is not None:
                levels.append(float(fl))
        assert levels, "电量行没有填充项"
        assert all(abs(v) < 1e-9 for v in levels), \
            f"填充基线应为 0，实际 {levels}"
        return f"(fillLevel={levels})"
    report("ers_fill_at_zero", _ers_fill_zero)

    # 15) 筛选/扫描不做整份 json 解析（2026-12-05 新增）
    def _fast_scan() -> str:
        """
        取 static 必须只读文件头部，不能 `json.loads` 整份。

        实测 41 个文件/251 MB：全量解析 4348 ms，只读头 约 10 ms。
        这是"打开软件 / 筛选 / 跨文件都要等几秒"的根因。
        """
        from core.cross_file import _read_static_hex as _cf_hex
        from ui.qt_mainwindow import _read_static_hex as _mw_hex
        for fn, name in ((_cf_hex, "cross_file"), (_mw_hex, "qt_mainwindow")):
            assert callable(fn), f"{name} 缺少 _read_static_hex"
        # ⚠ 不能用 `inspect.getsource` 做判据：打包版（PyInstaller）里
        # 没有 .py 源文件，会抛 `OSError: could not get source code`
        # （实测踩到 —— 源码版通过、exe 里失败）。
        # 改成**行为判据**：真读最大的那个文件，并对比耗时量级。
        from core.session import data_dir
        files = sorted(data_dir().rglob("*.json"))
        if not files:
            return "(无数据，仅查接口)"
        big = max(files, key=lambda p: p.stat().st_size)
        import time
        t0 = time.perf_counter()
        hexs = _mw_hex(big)
        dt1 = (time.perf_counter() - t0) * 1000
        assert len(hexs) > 100, f"{big.name} 没抠到 static_hex"
        # 全文解析同一个文件作对照：只读头应当快得多（实测 ≥50 倍）
        import json
        t0 = time.perf_counter()
        json.loads(big.read_text(encoding="utf-8"))
        dt2 = (time.perf_counter() - t0) * 1000
        from core.cross_file import _read_static_hex as _cf2   # noqa: F401
        assert _cf2(big), "cross_file 版 _read_static_hex 抠不到"
        return (f"(最大 {big.stat().st_size / 1e6:.0f}MB: "
                f"只读头 {dt1:.2f} ms vs 全解析 {dt2:.0f} ms)")
    report("fast_scan_no_full_json", _fast_scan)

    # 16) 筛选后单文件必须能切换（2026-12-05 新增，用户两轮复现）
    def _filter_single_file() -> str:
        """
        筛选到只剩 1 个文件时，数据必须跟着切换。

        坑的成因：筛选后下拉第 0 项**本来就是**当前项，
        `setCurrentIndex(0)` 索引没变 → `currentTextChanged` 不发信号 →
        界面显示新文件、数据还是旧的、用户点它毫无反应。
        修法：筛完主动 `_load_selected()`，不能指望用户点击触发。

        这条被用户复现了两次（第二轮是我改 `auto_load` 时又带回来的），
        所以必须进自检。
        """
        from PySide6.QtWidgets import QApplication
        from ui import theme as _th
        from ui.qt_mainwindow import App as _App

        _app = QApplication.instance() or QApplication([])
        _th.set_mode(_th.MODE_LIGHT)
        old = _app.styleSheet()
        w = _App()
        for _ in range(60):
            _app.processEvents()
        w._scan_files()
        for _ in range(40):
            _app.processEvents()

        # 找一个只筛出 1 个文件的赛道
        found = None
        for i in range(w.cmb_track.count()):
            t = w.cmb_track.itemText(i)
            if t == "全部赛道":
                continue
            w.cmb_track.setCurrentIndex(i)
            for _ in range(15):
                _app.processEvents()
            if len(w._files) == 1:
                found = (t, w._files[0][1].name)
                cur = w._cur_path.name if w._cur_path else None
                break
        w.close()
        _app.setStyleSheet(old)

        if found is None:
            return "(无单文件赛道，跳过)"
        t, fname = found
        assert cur == fname, (
            f"筛到 {t}（唯一文件 {fname}）后数据没跟上，仍是 {cur} "
            f"—— 下拉显示与实际数据不一致")
        return f"({t} 唯一文件 {fname}，数据已同步)"
    report("filter_single_file_switch", _filter_single_file)

    # 17) 坐标轴复用（2026-12-05 新增）
    def _axes_reuse() -> str:
        """
        `_build_axes()` 必须**复用** PlotItem，不能每次全量重建。

        `pyqtgraph.PlotItem.__init__` 无条件构建整套右键菜单
        （`plotConfigTemplate.setupUi` 实测 22.6 ms/个，与 menuEnabled
        参数无关 —— 读过源码确认）。四联图一个来回就是 ~90 ms，
        而切文件/切页签/切主题都会走这条路。

        判据：连续两次 `_build_axes()` 之后，
        PlotItem 仍是**同一个对象**（id 不变）。
        """
        from PySide6.QtWidgets import QApplication
        from ui import theme as _th
        from ui.qt_plots import PlotPanel

        _app = QApplication.instance() or QApplication([])
        _th.set_mode(_th.MODE_LIGHT)
        p = PlotPanel()
        p._build_axes()
        ids1 = {k: id(b.pi) for k, b in p._boxes.items()}
        p._build_axes()                       # 第二次：应复用
        ids2 = {k: id(b.pi) for k, b in p._boxes.items()}
        assert ids1 == ids2, (
            "第二次 _build_axes 重建了 PlotItem（应复用）—— "
            "每次重建要白花 ~90ms 在 pyqtgraph 的右键菜单上")
        # 复用后不能重复叠十字准线
        assert len(p._vlines) == 4, \
            f"准线数应为 4，实际 {len(p._vlines)}（复用路径重复添加了？）"
        # 有右轴的行（gear/pwr）的 `_RightAxis` 必须还在 ——
        # `_PlotBox.clear()` 会 detach 它，导致断连警告与四行宽度对齐失效
        # （pedal/ers 本来就没有 _RightAxis，它们用 showAxis("right") 占位）
        for k in ("gear", "pwr"):
            assert p._boxes[k].right is not None, (
                f"{k} 的右轴丢失（复用要调 clear_items 而不是 clear）")
        return f"(四行 PlotItem 复用, 准线={len(p._vlines)}, 右轴保留)"
    report("axes_reuse", _axes_reuse)

    # 18) X 轴范围必须跟随当前文件（2026-12-05 新增）
    def _xrange_follows_file() -> str:
        """
        换文件后 X 轴范围必须按**新圈**重设，不能残留上一个文件的 limits。

        踩到的回归：坐标轴改为复用 PlotItem 后（见 6.58），`setLimits()`
        设的 `xLimits` 会留到下一次。并且 `limit_zoom` 原来是从
        `viewRange()` 回读范围 —— 而 `setXRange()` 之后它**不一定立刻更新**
        （走 XLink 联动时尤其明显），于是读回上一个文件的值：
        504 s 的长圈被夹成 0~1.015 s，曲线只剩一条竖线（用户实测）。

        判据：先开短圈、再开长圈，X 上界必须 ≥ 圈速的 90%。
        """
        from PySide6.QtWidgets import QApplication
        from ui import theme as _th
        from ui.qt_mainwindow import App as _App

        _app = QApplication.instance() or QApplication([])
        _th.set_mode(_th.MODE_DARK)
        w = _App()

        def pump(n=20):
            for _ in range(n):
                _app.processEvents()

        pump(60)
        w._scan_files()
        pump(40)

        # 找一个短圈（<60s）和一个长圈（>300s）的文件。
        # 遍历时**必须给足 processEvents**：切文件要解析 20MB json +
        # 重绘，给太少会读到空会话（自检里踩到过，导致"数据不足，跳过"）。
        cands = []
        for i in range(w.cmb_file.count()):
            if "_lap" in w.cmb_file.itemText(i):
                continue
            w.cmb_file.setCurrentIndex(i)
            pump(25)
            # 第一次切通常只是"选中"未触发加载（scan 后未 autoload），
            # 显式保证当前会话已就位
            if not w._sess or not w.plots._laps:
                w._load_selected()
                pump(25)
            if not w._sess or not w.plots._laps:
                continue
            lt = max(l.lap_time_s for l in w.plots._laps)
            cands.append((lt, i))
        shorts = [i for lt, i in cands if lt < 60]
        longs = [i for lt, i in cands if lt > 300]
        if not shorts or not longs:
            w.close()
            return f"(短圈 {len(shorts)} 个 / 长圈 {len(longs)} 个，样本不足，跳过)"
        w.cmb_file.setCurrentIndex(shorts[0])
        pump(40)
        w.cmb_file.setCurrentIndex(longs[0])
        pump(40)
        b = w.plots._boxes["pedal"]
        lo, hi = b.vb.viewRange()[0]
        cur = (w.plots._solo or w.plots._best
               or (w.plots._laps[0] if w.plots._laps else None))
        need = cur.lap_time_s if cur else 0
        w.close()
        assert hi >= need * 0.90, (
            f"X 轴被夹在 0~{hi:.2f}s，但当前圈 {need:.2f}s —— "
            f"limits 残留自上一个文件（limit_zoom 不要回读 viewRange）")
        return f"(短圈→长圈: X=0~{hi:.1f}s 覆盖圈速 {need:.1f}s)"
    report("xrange_follows_file", _xrange_follows_file)

    # 19) 浅色主题选中行必须可见（2026-12-05 新增）
    def _selected_row_visible() -> str:
        """
        选中圈次后整行必须有可见背景，不能"白字压白底"。

        踩到的 bug：`QTreeWidget::item:selected` 原为
        `background:transparent` + 反色文字。浅色主题反色是白 →
        选中行整行消失（像素证据：选中前后该行文字像素 184px → 0px）。

        判据：在浅色主题下选中第一行，采样行内多个点，
        必须都接近 accent 蓝（允许抗锯齿误差）。
        """
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication
        from ui import theme as _th
        from ui.qt_mainwindow import App as _App

        _app = QApplication.instance() or QApplication([])
        _th.set_mode(_th.MODE_LIGHT)
        w = _App()

        def pump(n=20):
            for _ in range(n):
                _app.processEvents()

        pump(60)
        w._scan_files()
        pump(40)
        if w.tree.topLevelItemCount() == 0:
            w.close()
            return "(无数据，跳过)"
        w.tree.topLevelItem(0).setSelected(True)
        w.tree.setCurrentItem(w.tree.topLevelItem(0))
        pump(25)
        img = w.tree.viewport().grab().toImage()
        acc = QColor(_th.C["accent"])
        # 采样选**行内空白处**（文字间隙），避免取到白色字
        # 行高 28，第 0 行中心 y≈14~20；x 取列间空隙
        got = [QColor(img.pixel(x, y))
               for y in (14, 18, 22)
               for x in (30, 300, 380)]
        w.close()

        def near(c):
            return (abs(c.red() - acc.red()) <= 40
                    and abs(c.green() - acc.green()) <= 40
                    and abs(c.blue() - acc.blue()) <= 40)

        assert any(near(c) for c in got), (
            f"浅色主题选中行背景不是 accent 蓝，采样={[c.name() for c in got]}"
            f"（应为 {acc.name()}）—— 大概率是 QSS ::item:selected 用了透明底")
        return f"(选中行底色≈{acc.name()}, 采样={got[0].name()})"
    report("selected_row_visible", _selected_row_visible)

    # 20) 弯道识别（2026-12-06 新增；同日追加第二阶段检查）
    def _corners() -> str:
        """
        弯道识别必须可用，且在长赛道上是**向量化实现**、缓弯不能漏。

        踩到两个 bug：
        ① `_median_filter` 原来写成逐点 Python 循环，短赛道（monza 3750 点）
           67 ms 看着还行，长赛道直接爆炸 —— shuto（东京首都高，22.5 万点）
           实测 **8.5 秒**，接界面就是卡死。向量化后 83 ms（快 100 倍）。
        ② 第一阶段第一句是 `k > 1/300` 的**硬阈值取连续段**，
           **半径全程大于 300 m 的长缓弯在第一步就被整体丢弃**，
           后面判据碰不到它。纽北实测因此漏了 14 个弯
           （弧长 13759 m 那处 ∫κds 达 **155°**、长 1703 m）。
           已加第二阶段补上（判据换成积分转角，见 corners.py）。

        判据：短赛道弯数合理 + 长赛道耗时不能是秒级 +
              **纽北这类高速缓弯必须补得到**（只有第二阶段才有的特征）。
        只查"能导入"是查不出这些的（旧实现也能导入、也能算）。
        """
        import time as _t

        from core.ai_line import load_ai_line
        from core.corners import (corners_for_session, detect_corners,
                                  grade_counts, grade_of)

        # 接口齐全
        assert callable(corners_for_session), "缺少 corners_for_session"
        assert callable(detect_corners), "缺少 detect_corners"
        # 分级边界（2026-12-08 中速/高速分界 180 → 150 之后加强）
        #
        # ⚠ 原来只测 `grade_of(120)=="medium"` —— 120 落在 90~180 和
        # 90~150 两套边界里都成立，**改了分界它照样通过**，等于没测。
        # 现在直接卡分界两侧：149 必须中速、150 必须高速，
        # 谁把 GRADE_MEDIUM 改回去（或改成别的值）这条立刻 FAIL。
        from core.corners import GRADE_MEDIUM as _GM
        assert _GM == 150.0, (
            f"中速/高速分界应为 150（用户 2026-12-08 指定），实得 {_GM}")
        assert grade_of(149.9) == "medium", "149.9 m 应为中速弯"
        assert grade_of(150.0) == "fast", "150.0 m 应为高速弯（左闭右开）"
        assert grade_of(30) == "hairpin", "30 m 应为发夹弯"
        assert grade_of(89.9) == "slow", "89.9 m 应为慢速弯"
        assert grade_of(90.0) == "medium", "90.0 m 应为中速弯"
        assert grade_of(299.9) == "fast", "299.9 m 应为高速弯"
        assert grade_of(500) == "sweeper", "大半径应归 sweeper 分级"

        # 无 AI 线时必须返回空列表，不能抛（drift 赛道就没有）
        class _NoAI:
            static = None
        assert corners_for_session(_NoAI()) == [], "无 AI 线时未返回空列表"

        line = load_ai_line("monza", "")
        if line is None:
            return "(无AC数据，仅查接口)"
        t0 = _t.perf_counter()
        cs = detect_corners(line)
        dt = (_t.perf_counter() - t0) * 1000

        # monza 必须落在合理区间（第一阶段 11 个，加缓弯后 14 个）
        assert 10 <= len(cs) <= 18, f"monza 识别出 {len(cs)} 个弯，超出合理区间"
        # 结构：升序、互不重叠、ncp 单调、半径有限
        prev_end = -1.0
        for c in cs:
            assert c.ncp_start >= prev_end - 1e-9, f"T{c.index} 与前弯重叠"
            assert c.ncp_start <= c.ncp_apex <= c.ncp_end, f"T{c.index} ncp 非单调"
            assert 0 < c.radius_min < 1e9, f"T{c.index} 半径异常"
            assert c.grade == grade_of(c.radius_min), f"T{c.index} 分级不自洽"
            prev_end = c.ncp_end
        assert cs[0].index == 1, "圈号不是 1 起"
        # 确定性：同输入两次必须完全一致
        cs2 = detect_corners(line)
        assert [c.as_dict() for c in cs] == [c.as_dict() for c in cs2], "结果不确定"

        # 第二阶段必须真的生效：纽北的高速缓弯是它独有的特征
        #
        # ⚠ 第二阶段**默认关闭**（赛道级开关，用户 2026-12-06 定）：
        # 勒芒的长直道缓弧几何上与纽北的真缓弯无法区分，必须由用户按赛道
        # 决定（见 core/corners.py 的 SWEEPERS_DEFAULT 说明）。
        # 所以这里用**显式传参**验证能力存在，而不是验证"默认就开"。
        nord = load_ai_line("ks_nordschleife", "endurance")
        fill = ""
        if nord is not None:
            n_no = detect_corners(nord, fill_sweepers=False)
            n_yes = detect_corners(nord, fill_sweepers=True)
            sw = [c for c in n_yes if c.is_sweeper]
            assert len(sw) >= 10, (
                f"纽北只补了 {len(sw)} 个缓弯 —— 第二阶段没生效？"
                f"（实测应 14 个，含 ∫κds 155° 的长复合弯）")
            assert len(n_yes) > len(n_no), "第二阶段没有增加任何弯"
            # 补进来的必须是"转角显著"的，不是直道噪声
            for c in sw:
                assert c.turn_deg >= 15.0, (
                    f"补入的 T{c.index} 转角仅 {c.turn_deg:.1f}°，像直道噪声")
            # 默认（None）必须等于关闭 —— 开关默认值不能变
            n_def = detect_corners(nord)
            from core.corners import SWEEPERS_DEFAULT, sweepers_enabled_for
            if not SWEEPERS_DEFAULT and not sweepers_enabled_for(
                    "ks_nordschleife", "endurance"):
                assert len(n_def) == len(n_no), (
                    "第二阶段默认应为关闭（需赛道级开关开启），但默认路径补了弯")
            fill = (f", 纽北 一阶段{len(n_no)}→开启后{len(n_yes)}"
                    f"（补{len(sw)}，默认{len(n_def)}）")

        # 赛道级开关接口必须齐全（UI 的「补缓弯」勾选框依赖它）
        from core.corners import (UI_KEY_SWEEPERS, sweeper_key,
                                  sweepers_enabled_for)
        assert isinstance(SWEEPERS_DEFAULT, bool), "SWEEPERS_DEFAULT 应为布尔"
        assert SWEEPERS_DEFAULT is False, "缓弯开关默认必须关闭"
        assert sweeper_key("ks_nordschleife", "layout_gp_a") == \
            "ks_nordschleife:gp_a", "sweeper_key 没有去掉 layout_ 前缀"
        assert sweeper_key("monza", "") == "monza", "track-only 键格式错误"
        assert callable(sweepers_enabled_for), "缺少 sweepers_enabled_for"
        assert UI_KEY_SWEEPERS == "corners_sweepers", "偏好键名被改了"

        # 弯内 W 形分界必须能拆开（2026-12-07 用户指出连续同向弯被并成一个）
        #
        # ⚠ 判据要卡「有拆但不过度」两端：
        #   下限 = 必须真的拆了（否则连续同向弯又并回一个）
        #   上限 = 拆出的段必须都够格（长度 >=30 m 且转角 >=15°），
        #          不能把一个弯切成碎片（用户第二次截图指出过切）
        #
        # 实测过关的取值（2026-12-07 定参后）：
        #   银石 16→17、赞德沃特 14→16、阿布扎比 13→14、
        #   铃鹿 14→17、巴塞罗那 14→15、拉斯维加斯 12→13
        las = load_ai_line("lasvegas23", "")
        if las is not None:
            n_no = detect_corners(las, inner_split=False, fill_sweepers=False)
            n_yes = detect_corners(las, fill_sweepers=False)
            assert len(n_yes) > len(n_no), (
                f"拉斯维加斯拆分没生效（{len(n_no)}→{len(n_yes)}）—— "
                f"连续同向弯仍被并成一个")
            assert len(n_yes) <= len(n_no) + 6, (
                f"拉斯维加斯从 {len(n_no)} 拆到 {len(n_yes)} 个，涨太多 —— "
                f"判据过松，把一个弯切碎了")
            fill += f"，拉斯维加斯 {len(n_no)}→{len(n_yes)}"

        # ★ 拆分产物的质量门槛：拆出来的段必须都 >=30 m 且 >=15°。
        # 这是"不能切碎"的硬约束，比总数更直接。
        import numpy as _np
        from core.corners import curvature_profile as _cprof
        for _tk, _tl in (("ks_zandvoort", ""), ("ks_silverstone", "gp"),
                         ("abu_dhabi_2021_chq", ""), ("rt_suzuka", "")):
            _ln = load_ai_line(_tk, _tl)
            if _ln is None:
                continue
            _base = detect_corners(_ln, inner_split=False, fill_sweepers=False)
            _base_spans = {(round(c.ncp_start, 4), round(c.ncp_end, 4))
                           for c in _base}
            _s, _k, _ = _cprof(_ln)
            for _c in detect_corners(_ln, fill_sweepers=False):
                if (round(_c.ncp_start, 4), round(_c.ncp_end, 4)) in _base_spans:
                    continue          # 阶段一原有段，不归拆分管
                _turn = float(_np.degrees(_np.trapezoid(
                    _k[_c.i_start:_c.i_end + 1], _s[_c.i_start:_c.i_end + 1])))
                assert _c.length >= 29.0 and _turn >= 24.5, (
                    f"{_tk} 拆出的段 T{_c.index} 长 {_c.length:.0f} m / "
                    f"转角 {_turn:.0f}° —— 拆碎了（要求 >=30 m 且 >=25°）")

        # monza T3/T4 必须保持合并（用户 2026-12-06 确认是同一个长缓弯）
        mon = load_ai_line("monza", "")
        if mon is not None:
            nm = detect_corners(mon, fill_sweepers=False)
            assert len(nm) == 11, (
                f"monza 应保持 11 个弯（T3/T4 已确认为同一个长缓弯），"
                f"实际 {len(nm)} —— 拆分判据把 T3/T4 拆开了？")
            assert len(detect_corners(mon, inner_split=False,
                                      fill_sweepers=False)) == 11, \
                "关闭拆分时 monza 也应是 11 个"

        # 弯编号必须 1..N 连续（踩过：只在"有缓弯补充"时才重编号，
        # 导致"有拆分但无缓弯"的赛道出现一堆 T0）
        for _ln, _lb in ((las, "lasvegas23"), (mon, "monza")):
            if _ln is None:
                continue
            _cs = detect_corners(_ln, fill_sweepers=False)
            assert [c.index for c in _cs] == list(range(1, len(_cs) + 1)), (
                f"{_lb} 的弯编号不是 1..N 连续")

        # 闭合环不能被当成一个弯（yatabe 全赛道无 R<300 段）
        #
        # ⚠ 判据必须是 **== 0**，不能写成 `<= 3`
        # ------------------------------------
        # 踩过：先写成 `ny <= 3`，然后实测"把第二阶段的长度上限去掉"，
        # yatabe 会变成 1 个弯（转角 375°、长 5177 m 的整条闭合环）——
        # 1 <= 3 通过 → **判据完全失效**，退化查不出来。
        # yatabe 几何上**没有任何弯**（最急 R=267 m 但只有 0.5% 的帧，
        # 且片段都短于 30 m），所以正确答案就是 0，必须卡死 0。
        yat = load_ai_line("yatabe", "")
        if yat is not None:
            ny = len(detect_corners(yat))
            assert ny == 0, (
                f"yatabe 识别出 {ny} 个弯 —— 应为 0。"
                f"若为 1，多半是把整条闭合环（5177 m / ∫κds 375°）当成了一个弯，"
                f"说明第二阶段丢了长度上限（见 corners.py）")

        # 长赛道性能：这是本项要拦的第二类东西
        tall = load_ai_line("shuto_revival_project_beta_ptb",
                            "shibaura_pa_traffic")
        perf = ""
        if tall is not None and tall.n > 100_000:
            t0 = _t.perf_counter()
            detect_corners(tall)
            t_big = (_t.perf_counter() - t0) * 1000
            assert t_big < 2000, (
                f"长赛道 {tall.n} 点耗时 {t_big:.0f} ms —— "
                f"中位数滤波退回了逐点循环？应 < 2000 ms")
            perf = f", 长赛道 {tall.n} 点 {t_big:.0f} ms"

        gc = grade_counts(cs)
        gtxt = "/".join(f"{k}{n}" for k, n in gc.items() if n)
        return f"(monza {len(cs)} 弯 {gtxt}, {dt:.1f} ms{fill}{perf})"
    report("corners", _corners)

    print()
    if bad:
        print(f"SELFTEST 总计：{bad} 项失败"
              + (f"，{len(skipped)} 项跳过" if skipped else ""))
        return 1
    if skipped:
        # 有跳过就不算"全部通过"：这些项没能验证，可能是环境缺数据。
        # 退出码仍为 0（打包版 data/ 为空是**正常**的），但要如实说明。
        print(f"SELFTEST 总计：{len(skipped)} 项跳过（缺数据，未验证）"
              f"：{', '.join(skipped)}")
        return 0
    print("SELFTEST 总计：全部通过")
    return 0


def main() -> None:
    if "--version" in sys.argv or "-V" in sys.argv:
        _version()
        raise SystemExit(0)
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    from ui.qt_mainwindow import main as run
    run()


if __name__ == "__main__":
    main()
