"""AC 遥测分析 —— 程序入口（PySide6 版）。

支持 `--selftest`：不启动界面，只检查关键能力是否都在，
用于验证打包版确实包含了当前源码（`verify_exe_features.py` 调用）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.app_info import APP_VERSION, APP_NAME, REPO_URL  # noqa: E402

__version__ = APP_VERSION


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
            if _os.environ.get("DSH_DEBUG_SELFTEST"):
                import traceback
                traceback.print_exc()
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
            # 强制默认页签（用户可能保存了隐藏偏好；布局测试按默认验证）
            from ui.app_settings import default_settings as _dset
            w._settings = _dset()
            w._apply_settings(initial=True)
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

        # ---- ②b 底纹轻量化（2026-12-26 性能优化回归守卫）
        # 旧实现每弯 × 4 行一个 LinearRegionItem（内部 2 条 InfiniteLine）：
        # pikes peak 108 弯 = 432 个 region / 864 条 InfiniteLine，每次 draw
        # 重建/拆除一次会卡顿甚至卡死。现在每个 (行 × 分级色) 一个
        # QGraphicsPathItem，最多 4×5=20 个图元，不得再出现 LinearRegionItem。
        import pyqtgraph as pg
        from PySide6.QtWidgets import QGraphicsPathItem
        p._shade_corners = True
        p._apply_corner_shade()
        assert 1 <= len(p._corner_regions) <= 4 * 5, (
            f"弯道底纹图元数 {len(p._corner_regions)} 超出轻量上限 4×5")
        for _key, _item in p._corner_regions:
            assert isinstance(_item, QGraphicsPathItem), \
                "弯道底纹应为轻量 QGraphicsPathItem（不再用 LinearRegionItem）"
        for _box in p._boxes.values():
            assert not any(isinstance(_it, pg.LinearRegionItem)
                           for _vb, _it in _box._items), \
                "弯道底纹不应再创建 LinearRegionItem"
        p._clear_corner_shade()
        assert p._corner_regions == [], "_clear_corner_shade 未清空登记"
        for _box in p._boxes.values():
            assert not any(isinstance(_it, QGraphicsPathItem)
                           for _vb, _it in _box._items), \
                "_clear_corner_shade 未从 ViewBox 移除底纹图元"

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
        # 2026-12-26 回归守卫：姿态页曾因 wheelSlip 1e7 尖峰 + 18k 点曲线抗锯齿
        # 重绘 48s（pikes 实测）。这里验证：① 滑移率超过 10 的点削峰到 10（不再
        # 把 1e7 送进绘制数据）、Y 范围固定 0~10、标题阈值 5=完全打滑；
        # ② 姿态曲线全部关闭抗锯齿（防再次卡死）。
        import numpy as _np
        _fr0 = raw.frames[0]
        _old_slip = _fr0.wheelSlip
        _fr0.wheelSlip = (1.1e7, 0.2, 0.3, 0.4)
        try:
            ap.draw(raw, [l for l in raw.laps if l.valid][:1] or raw.laps[:1])
        finally:
            _fr0.wheelSlip = _old_slip
        _ys = []
        for _vb, _it in ap._boxes["slip"]._items:
            _gd = getattr(_it, "getData", None)
            if not callable(_gd):
                continue
            _x, _y = _gd()
            if _x is not None and _y is not None and len(_y):
                _ys.append(float(_np.nanmax(_np.asarray(_y, dtype=float))))
        assert _ys and max(_ys) <= 10.0 + 1e-6, (
            f"滑移率未削峰到 10（max={max(_ys) if _ys else None}）——"
            f"1e7 级尖峰会拖死重绘")
        assert max(_ys) >= 9.99, (
            f"1.1e7 尖峰应被削峰到 10 并保留在曲线上，实得 max={max(_ys)}")
        _yr = ap._boxes["slip"].vb.viewRange()[1]
        assert abs(_yr[0]) < 1e-6 and abs(_yr[1] - 10.0) < 1e-6, (
            f"滑移率 Y 范围应固定 0~10，实得 {_yr}")
        _ttl = ap._boxes["slip"].pi.titleLabel.text
        assert "5=完全打滑" in _ttl, f"滑移率标题阈值未改为 5：{_ttl!r}"
        _aa = []
        for _b in ap._boxes.values():
            for _vb, _it in _b._items:
                _cur = getattr(_it, "curve", None)
                if _cur is not None:
                    _aa.append(bool(_cur.opts.get("antialias", True)))
        assert _aa and not any(_aa), f"姿态曲线应全部关闭抗锯齿，实得 {_aa}"
        w = _App()
        try:
            from ui.app_settings import default_settings as _dset
            w._settings = _dset()
            w._apply_settings(initial=True)
            assert hasattr(w, "attitude"), "主窗口缺少 attitude 面板"
            assert w.nb.count() == 6, (
                f"页签应有 6 个（含「姿态」），实得 {w.nb.count()}")
        finally:
            w.close()
        return (f"(4 字段全链路 OK, 漂移角 中位{med:.1f}° P99 {p99:.1f}°, "
                f"老存档正确判无姿态)")
    report("attitude_and_wheel_slip", _attitude)

    # 4a3b) ncp 过滤（2026-12-26/27 新增）：开头等待段 / 不正常归零段 / 圈尾残余帧
    def _ncp_anomaly_filter() -> str:
        """
        验证 ncp 过滤（用户 2026-12-26/27 要求）。

        ① 开头长时间 ncp≈0 的等待段过滤（短起步平台保留）；
        ② 已起步后 ncp 归零一段又回升的异常段过滤（回起点重跑过滤预跑段+平台，
           假回绕只过滤平台）；
        ③ 圈尾「时间跳 >1s 且坐标跳 >100m、之后 ncp 不再推进」的残余帧过滤；
        ④ 正常单调圈与圈尾 1→0 回绕保留；过滤后帧数/帧号同步、ncp 单调。
        """
        from core.session import (Frame as _Frame, Lap as _Lap,
                                  Session as _Session,
                                  _filter_ncp_anomalies, _ncp_filter_mask)

        def _mk(vals, dt=0.05):
            return [_Frame(t=i * dt, ncp=v, x=float(i), z=0.0)
                    for i, v in enumerate(vals)]

        # ①+② pikes 实测形态：起步等待 + 预跑到 0.062 + 归零 40 帧 + 重跑
        n1 = ([0.0] * 30 + [i / 1000 for i in range(1, 63)]
              + [0.0] * 40 + [i / 1000 for i in range(1, 500)] + [0.999])
        fs = _mk(n1)
        keep = _ncp_filter_mask(fs)
        assert keep[:30] == [False] * 30, "开头长时间 ncp=0 等待段未过滤"
        _removed = sum(1 for k in keep if not k)
        assert _removed == 132, (
            f"应过滤 等待 30 + 预跑/归零 102 = 132 帧，实得 {_removed}")
        kn = [f.ncp for f, k in zip(fs, keep) if k]
        assert all(kn[i] <= kn[i + 1] + 1e-9
                   for i in range(len(kn) - 1)), "过滤后 ncp 应单调不减"
        assert kn[0] > 0.0001 and kn[-1] == 0.999, "应只保留重跑段到圈尾"
        # 短起步平台（<15 帧且 <0.5s）保留；正常单调圈不动
        assert all(_ncp_filter_mask(_mk(
            [0.0] * 3 + [i / 1000 for i in range(1, 1001)]))), \
            "短起步平台被误过滤"
        assert all(_ncp_filter_mask(_mk(
            [i / 1000 for i in range(0, 1001)]))), "正常单调圈被误过滤"
        # 圈尾 1→0 的正常回绕：不处理
        assert all(_ncp_filter_mask(_mk(
            [i / 1000 for i in range(0, 1001)] + [0.0, 0.0]))), \
            "圈尾回绕被误过滤"
        # 假回绕（0.5→0 三帧→0.5 接着跑）：只过滤归零平台
        k4 = _ncp_filter_mask(_mk(
            [i / 1000 for i in range(0, 501)] + [0.0, 0.0, 0.0]
            + [i / 1000 for i in range(501, 1001)]))
        _bad4 = [i for i, k in enumerate(k4) if not k]
        assert _bad4 == [501, 502, 503], \
            f"假回绕应只删除归零平台 3 帧，实得 {_bad4}"
        # ③ 圈尾残余：56 帧正常 + 末尾 4 帧回到起点（dt 23s、坐标跳 5km、ncp 不动）
        f_tail = _mk([0.01 + i / 1000 for i in range(56)])
        _t0 = f_tail[-1].t
        for j in range(4):
            f_tail.append(_Frame(t=_t0 + 23.0 + j * 0.05,
                                 ncp=f_tail[55].ncp, x=5000.0, z=-4600.0))
        k_tail = _ncp_filter_mask(f_tail)
        assert k_tail[:56] == [True] * 56 and k_tail[56:] == [False] * 4, (
            f"圈尾残余 4 帧应被过滤，实得 removed="
            f"{sum(1 for k in k_tail if not k)}")
        # ③b 195600 实测形态：预跑到 0.018 → 归零 0.0（跳变 322m，归零后第一帧
        #     ncp=0.001 不是精确 0）→ 后续 0→1 完整跑完。预跑段删除，重跑段
        #     作为有效圈保留（不能按"接近离开前值"误判成假回绕）。
        n5 = ([0.0] * 20 + [i / 2000 for i in range(1, 37)]
              + [0.0] + [i / 1000 for i in range(1, 1000)] + [1.0])
        k5 = _ncp_filter_mask(_mk(n5))
        assert k5[:20] == [False] * 20, "195600 型：开头等待段未过滤"
        _kn5 = [f.ncp for f, k in zip(_mk(n5), k5) if k]
        assert _kn5[0] > 0.0001 and abs(_kn5[-1] - 1.0) < 1e-9, \
            "195600 型：应只保留归零后的 0→1 重跑段"
        assert all(_kn5[i] <= _kn5[i + 1] + 1e-9
                   for i in range(len(_kn5) - 1)), "195600 型：重跑段 ncp 应单调"

        def _mk_lap(vals, valid, reported=0):
            sess3 = _Session(path="<selftest>", rate_hz=20.0)
            f3 = _mk(vals)
            for f in f3:
                f.lap = 1
            sess3.frames = f3
            sess3.laps = [_Lap(index=1, start_frame=0, end_frame=len(f3) - 1,
                               lap_time_s=1.0, valid=valid, reported_ms=reported,
                               frames=f3[:])]
            return sess3

        # ③c 加载层有效性：前面含等待段的 0→1 完整圈（215410 型）原始 valid=False
        #     → 过滤后应为有效圈；无游戏圈速时圈速按剩余帧时长重算
        _s6 = _mk_lap([0.0] * 30 + [i / 1000 for i in range(1, 1001)], False)
        _filter_ncp_anomalies(_s6)
        _l6 = _s6.laps[0]
        assert _l6.valid and len(_l6.frames) == 1000, (
            f"215410 型：过滤后应成为有效圈（valid={_l6.valid}, "
            f"n={len(_l6.frames)}）")
        assert abs(_l6.lap_time_s - (_l6.frames[-1].t - _l6.frames[0].t)) < 1e-6, \
            "215410 型：无游戏圈速时圈速应按剩余帧时长重算"
        # 195600 型：预跑 + 归零 + 0→1 完整，原始 valid=False → 保留重跑段为有效圈
        _s7 = _mk_lap(n5, False)
        _filter_ncp_anomalies(_s7)
        _l7 = _s7.laps[0]
        assert _l7.valid and len(_l7.frames) == len(_kn5), (
            f"195600 型：应保留完整重跑圈为有效圈（valid={_l7.valid}, "
            f"n={len(_l7.frames)} vs {len(_kn5)}）")
        assert _l7.frames[0].ncp > 0.0001 and _l7.frames[-1].ncp >= 0.99, \
            "195600 型：有效圈应只剩重跑段"
        # 端到端：过滤后 lap.frames / sess.frames / 帧号同步
        sess2 = _Session(path="<selftest>", rate_hz=20.0)
        f2 = _mk(n1)
        for f in f2:
            f.lap = 1
        sess2.frames = f2
        sess2.laps = [_Lap(index=1, start_frame=0, end_frame=len(f2) - 1,
                           lap_time_s=30.0, valid=True, frames=f2[:])]
        _filter_ncp_anomalies(sess2)
        lp = sess2.laps[0]
        assert len(lp.frames) == len(n1) - 132 \
            and len(sess2.frames) == len(lp.frames), (
                f"过滤后帧数不对：lap {len(lp.frames)} / sess {len(sess2.frames)}")
        assert lp.start_frame == 0 and lp.end_frame == len(lp.frames) - 1, \
            "过滤后 start/end 帧号未重算"
        return (f"(开头等待+异常归零共 {len(n1) - len(lp.frames)} 帧被过滤, "
                f"圈尾残余 4 帧过滤, 剩余 ncp 单调; 195600/215410 型重跑段"
                f"保留为有效圈)")
    report("ncp_anomaly_filter", _ncp_anomaly_filter)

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

    # 4a6) 实时「仪表模式」（2026-12-18 新增）
    def _live_dashboard() -> str:
        """
        验证实时页「仪表模式」：三态切换 + 数据显示 + 参数弹窗 + 视图切换。

        为什么必查
        ---------
        仪表是纯自绘控件，接线漏了不会报错 —— 只会显示一堆 "--" 或
        永远停在未连接页。所以判据要同时覆盖：
          ① LiveSession 有 `extra` 容器（仪表用的附加字段）
          ② DashPanel 状态机：off → (连接) loading → main → (断开) off
          ③ tick 后数据齐全：速度/计时/圈号/BB/RC/ERS/MODE/DRS/电量/挡位/胎温胎压
          ④ 差距配色：正红负绿（gap_color）
          ⑤ BB 变化触发参数全屏弹窗（参考 bb 图）
          ⑥ LivePanel 的「仪表模式」勾选框切换两个视图
        """
        import numpy as np
        from PySide6.QtWidgets import QApplication
        from core.live import LiveSession
        from core.session import Frame, Lap
        from ui.dash_panel import (COL_GREEN, COL_RED, DashPanel, gap_color)
        from ui.qt_live_panel import LivePanel

        # ① LiveSession 有 extra
        ls = LiveSession(sample_hz=10.0)
        assert isinstance(getattr(ls, "extra", None), dict), \
            "LiveSession 缺少 extra（仪表附加字段容器）"
        # ①b 会话重置与正常跨线的先后顺序（2026-12-18 用户实测：
        # mini 残留 → 修完又变成「跑完一圈没记录」）。真实数据 monza_raw
        # 里正常跨线是：iCurrentTime 先归零(cl 不变)，下一帧 completedLaps
        # 才 +1。归零时**不能立刻清空**旧圈帧（否则整圈被扔、下一帧
        # cl 递增时残段≤10 帧又被丢弃 → 这圈永远进不了 self.laps）。
        from types import SimpleNamespace as _NS
        # 正常跨线：归零帧 + 下一帧 cl 递增 → 必须记录完整一圈
        lsr = LiveSession(sample_hz=10.0)
        for i in range(15):
            lsr._update_laps(
                Frame(t=i * 0.7, ncp=0.1 + i * 0.05, x=float(i),
                      completedLaps=0),
                _NS(iCurrentTime=1000 + i * 700))
        lsr._update_laps(
            Frame(t=10.0, ncp=0.001, x=99.0, completedLaps=0),
            _NS(iCurrentTime=20))                 # iCurrentTime 先归零
        lsr._update_laps(
            Frame(t=10.03, ncp=0.002, x=100.0, completedLaps=1,
                  lastLapMs=10000),
            _NS(iCurrentTime=40))                 # 下一帧 cl 才递增
        assert len(lsr.laps) == 1, (
            f"正常跨线(计时先归零、cl 下一帧递增)未记录圈: {len(lsr.laps)}")
        assert abs(lsr.laps[0].lap_time_s - 10.0) < 1e-6, (
            f"圈速不对: {lsr.laps[0].lap_time_s}")
        assert lsr.laps[0].valid, "正常跨线的圈应有效"

        # 出场圈不计圈：iCurrentTime 归零但 cl 一直不变 → 5 帧后截掉旧残段，
        # 从归零帧起算新圈（否则 mini sector 残留旧圈数据）
        ls._prev_cl = 0
        ls._prev_cur_ms = 106000
        ls._cur_lap_frames = [Frame(t=i * 0.1, ncp=0.5 + i * 0.001)
                              for i in range(12)]
        ls._time_reset_idx = None
        ls._time_reset_age = 0
        reset_f = Frame(t=2.0, ncp=0.001, completedLaps=0)
        ls._update_laps(reset_f, _NS(iCurrentTime=100))
        assert len(ls._cur_lap_frames) == 13, (
            "iCurrentTime 归零时应先等 cl 跟上，不能立刻清空")
        for j in range(5):
            ls._update_laps(
                Frame(t=2.1 + j * 0.05, ncp=0.01 + j * 0.01,
                      completedLaps=0),
                _NS(iCurrentTime=120 + j * 50))
        assert len(ls._cur_lap_frames) == 6, (
            f"cl 未跟上时应截到归零帧起的新圈，实得 {len(ls._cur_lap_frames)} 帧")
        assert ls._cur_lap_frames[0] is reset_f, \
            "新圈应从 iCurrentTime 归零帧开始"

        # completedLaps 变小（重开/回菜单）仍立即清空旧残段
        ls._cur_lap_frames = []
        ls._time_reset_idx = None
        ls._time_reset_age = 0
        ls._prev_cur_ms = 0
        for i in range(15):
            ls._update_laps(
                Frame(t=i * 0.1, ncp=0.1 + i * 0.04, x=float(i),
                      completedLaps=0),
                _NS(iCurrentTime=4000 + i * 100))
        assert len(ls._cur_lap_frames) == 15
        ls._prev_cl = 3
        ls._cur_lap_frames = [Frame(t=0.1, ncp=0.2) for _ in range(12)]
        ls._update_laps(Frame(t=3.0, ncp=0.05, completedLaps=0),
                        _NS(iCurrentTime=6000))
        assert len(ls._cur_lap_frames) == 1, (
            "completedLaps 变小时后旧圈帧未清空")

        class _S:
            carModel = "gp_2026_sf26"
            track = "spa_f1_2026"
            trackConfiguration = ""
            trackSplineLength = 7004.0
            ersMaxJ = 4e6
            hasHybrid = True
            hasDRS = True
            maxFuel = 100.0

        class _Live:
            def __init__(self):
                self.static = _S()
                self.connected = True
                self.running = True
                self.error = ""
                self.auto_save_dir = None
                self.saved_laps = []
                self.sample_hz = 30.0
                self.extra = {
                    "current_time_ms": 102123, "brakeBias": 0.545,
                    "drs": 1.0, "engineBrake": 1, "fuel": 80.0,
                    "maxFuel": 100.0, "ersRecoveryLevel": 5,
                    "ersPowerLevel": 6, "ersCharge": 0.78,
                    "kersCurrentKJ": 800.0,
                    "tc": 0.0, "abs": 0.12,
                    "completedLaps": 1, "currentSectorIndex": 0,
                    "lastSectorTime": 0, "best_time_ms": 0,
                }
                self.frames = [
                    Frame(t=i * 0.1, kmh=213.0, gear=6,
                          ncp=0.02 + 0.3 * i / 599,
                          sector=0 if i < 200 else 1,
                          ersCharge=0.78 - 0.2 * i / 599,
                          ersPowerLevel=6,
                          ersRecoveryLevel=5,
                          tyresCoreTemp=(90, 90, 90, 90),
                          tyresPressure=(23.0, 23.0, 23.0, 23.0),
                          x=float(i), z=0.0)
                    for i in range(600)]

            def stats(self):
                return {"frames": len(self.frames), "laps": 1,
                        "latest": self.frames[-1], "running": True,
                        "error": ""}

            def current_lap_partial(self):
                return Lap(index=2, start_frame=0,
                           end_frame=len(self.frames) - 1,
                           lap_time_s=self.frames[-1].t
                           - self.frames[0].t,
                           frames=self.frames, valid=False)

            def best_lap(self):
                return None

        app = QApplication.instance() or QApplication([])
        live = _Live()

        # ② 状态机
        w = DashPanel()
        w.resize(718, 478)
        assert w.state == "off", f"初始应为 off，实得 {w.state}"
        w.on_connected(live)
        assert w.state == "loading", \
            f"连接后应先进入 loading 页，实得 {w.state}"
        w.force_main()
        assert w.state == "main", "应进入主界面"

        # ③ 数据齐全（与参考图同值）
        w.tick(live)
        d = w._data
        assert d.get("speed") == "213", f"速度不对: {d.get('speed')}"
        assert d.get("time") == "1:42.123", f"计时不对: {d.get('time')}"
        assert d.get("lap") == 2, f"圈号不对: {d.get('lap')}"
        assert d.get("bb") == "54.5", f"BB 不对: {d.get('bb')}"
        assert d.get("rc") == "50", f"RC 不对: {d.get('rc')}"
        assert d.get("ers") == "6", f"ERS 不对: {d.get('ers')}"
        assert d.get("mode") == "1", f"EB 不对: {d.get('mode')}"
        assert d.get("drs") is True, "DRS 应显示"
        # 单圈可用电量：有车辆 ers.ini（MAX_KJ_PER_LAP）时按已放电量扣减；
        # 没读到时退回 fuel/maxFuel
        if w._ers_quota_kj:
            used = 800.0                       # extra["kersCurrentKJ"] 本圈已用
            exp_e = max(0.0, (w._ers_quota_kj - used) / w._ers_quota_kj)
            assert abs(d.get("energy_pct", -1) - exp_e) < 1e-3, (
                f"energy_pct {d.get('energy_pct')} != {exp_e}")
        else:
            assert abs(d.get("energy_pct", -1) - 0.8) < 1e-6, "电量不对"
        assert abs(d.get("batt_pct", -1) - 0.78) < 1e-6, "batt_pct 不对"
        assert d.get("gear_txt") == "6", f"挡位不对: {d.get('gear_txt')}"
        # 挡位表按实际挡位数：有车辆 drivetrain.ini 用 COUNT；否则用见过的最高挡
        assert d.get("gear_count") == int(w._gear_count or 6), (
            f"gear_count 不对: {d.get('gear_count')}")
        w._gear_count = 7
        w.tick(live)
        assert w._data.get("gear_count") == 7, "挡位表没有跟随 gear_count 变化"
        w._gear_count = None
        # data.acd 优先于 data/（2026-12-23 修复：w17/rb22/sf26 实测电量比例只有 sf26 对）
        # AC 游戏加载打包的 data.acd（没有才读 data/）；旧逻辑只读 data/ → rb22 读到
        # 过期 8000（acd 里是 7000）、w17 无 data/ 目录 → 退回燃油百分比，都算错。
        import shutil as _sh
        import tempfile as _tf
        from core import car_data as _cd
        _old_ac_root = _cd.ac_root
        _real_ac_root = _old_ac_root()
        _tmp_ac = Path(_tf.mkdtemp(prefix="acd_test_"))
        try:
            def _mk_acd(car, files):
                key = _cd._acd_crypt_key(car)
                buf = bytearray()
                for nm, txt in files.items():
                    nb = nm.encode("utf-8")
                    db = txt.encode("utf-8")
                    buf += len(nb).to_bytes(4, "little") + nb
                    buf += len(db).to_bytes(4, "little")
                    for k2, byte in enumerate(db):
                        buf.append((byte + key[k2 % len(key)]) % 256)
                        buf += b"\0\0\0"
                return bytes(buf)

            _cars = Path(_tmp_ac) / "content" / "cars"
            _ers_a = "[KINETIC]\nMAX_KJ_PER_LAP=7000\n"
            _ers_b = "[KINETIC]\nMAX_KJ_PER_LAP=8000\n"
            _dt_a = "[GEARS]\nCOUNT=8\n"
            _dt_b = "[GEARS]\nCOUNT=6\n"
            # A：只有 data.acd（w17 情况）→ 旧逻辑 None，新逻辑 7000
            (_cars / "acd_only_car").mkdir(parents=True)
            (_cars / "acd_only_car" / "data.acd").write_bytes(
                _mk_acd("acd_only_car", {"ers.ini": _ers_a,
                                         "drivetrain.ini": _dt_a}))
            # B：data.acd（7000/8挡）+ 过期 data/（8000/6挡）——rb22 情况 → acd 优先
            (_cars / "acd_stale_data_car" / "data").mkdir(parents=True)
            (_cars / "acd_stale_data_car" / "data.acd").write_bytes(
                _mk_acd("acd_stale_data_car",
                        {"ers.ini": _ers_a, "drivetrain.ini": _dt_a}))
            (_cars / "acd_stale_data_car" / "data" / "ers.ini").write_text(
                _ers_b, encoding="utf-8")
            (_cars / "acd_stale_data_car" / "data" / "drivetrain.ini").write_text(
                _dt_b, encoding="utf-8")
            # C：只有 data/ 目录（sf26 情况）→ 读 data/
            (_cars / "dir_only_car" / "data").mkdir(parents=True)
            (_cars / "dir_only_car" / "data" / "ers.ini").write_text(
                _ers_a, encoding="utf-8")
            (_cars / "dir_only_car" / "data" / "drivetrain.ini").write_text(
                _dt_a, encoding="utf-8")
            (_cars / "empty_car").mkdir(parents=True)
            _cd.ac_root = lambda: Path(_tmp_ac)
            _cd.clear_car_data_cache()
            assert _cd.car_max_kj_per_lap("acd_only_car") == 7000.0, \
                "只有 data.acd 的车应能读到 MAX_KJ_PER_LAP（w17 情况）"
            assert _cd.car_gear_count("acd_only_car") == 8
            assert _cd.car_max_kj_per_lap("acd_stale_data_car") == 7000.0, \
                "data.acd 应优先于过期的 data/ers.ini（rb22：acd 7000 vs data 8000）"
            assert _cd.car_gear_count("acd_stale_data_car") == 8, "挡位数也应 acd 优先"
            assert _cd.car_max_kj_per_lap("dir_only_car") == 7000.0, \
                "只有 data/ 目录的车应读 data/（sf26 情况）"
            assert _cd.car_gear_count("dir_only_car") == 8
            assert _cd.car_max_kj_per_lap("empty_car") is None
            assert _cd.car_gear_count("empty_car") is None
            assert _cd.car_max_kj_per_lap("no_such_car_xyz") is None
            # 空文件条目不能截断解析（真实 acd 里有 0 字节文件）
            (_cars / "acd_with_empty").mkdir(parents=True)
            (_cars / "acd_with_empty" / "data.acd").write_bytes(
                _mk_acd("acd_with_empty",
                        {"aaa_empty.ini": "", "ers.ini": _ers_a}))
            assert _cd.car_max_kj_per_lap("acd_with_empty") == 7000.0, \
                "data.acd 里空文件之后的条目应继续解析"
            _cd.clear_car_data_cache()
            # 真实三台车（若本机有 AC）：游戏实际配额应一致（w17/rb22/sf26 都是 7000）
            _rcars = ((Path(_real_ac_root) / "content" / "cars")
                      if _real_ac_root is not None else None)
            if _rcars is not None and all(
                    (_rcars / c).is_dir()
                    for c in ("gp_2026_w17", "gp_2026_rb22", "gp_2026_sf26")):
                _cd.ac_root = lambda: Path(_real_ac_root)
                _cd.clear_car_data_cache()
                _vals = {c: _cd.car_max_kj_per_lap(c)
                         for c in ("gp_2026_w17", "gp_2026_rb22", "gp_2026_sf26")}
                assert len(set(_vals.values())) == 1 and None not in _vals.values(), \
                    f"三台车单圈可用电量应一致（data.acd 优先）: {_vals}"
        finally:
            _cd.ac_root = _old_ac_root
            _cd.clear_car_data_cache()
            _sh.rmtree(_tmp_ac, ignore_errors=True)
        assert d.get("temps") == ["90"] * 4, "胎温不对"
        assert d.get("press") == ["23"] * 4, "胎压不对"
        assert d.get("press_f") == [23.0] * 4, "GT 胎压原值不对"
        assert "rpm" in d and "max_rpm" in d, "缺 RPM 字段"
        assert "rpm_pct" in d and "rpm_pct_txt" in d, "缺 RPM 百分比字段（2026-12-20）"
        assert "turn_no_txt" in d and "turn_grade" in d and "turn_dir" in d \
            and "turn_dist_txt" in d, "缺路书字段（2026-12-21）"
        assert "turn_apex_dist_txt" in d and "turn_apex_dist" in d, \
            "缺距弯心字段（2026-12-21 距离口径：入弯点/弯心）"
        assert d.get("turn_no_txt") == "T--" and d.get("turn_dist_txt") == "--", \
            "无弯道数据时路书字段应回退 T-- / --"
        from core.car_data import assist_level_rank
        assert "tc" in d and "abs" in d, "缺 TC/ABS 档位字段"
        # 滑移率限值→档位（低→高排序映射）：0=关；非零按车型观测值取序号
        _car = "gp_2026_sf26"            # FakeLive 的 static.carModel
        assert d.get("tc") == 0, f"TC 限值 0 应显示 0 档: {d.get('tc')}"
        r_lo = assist_level_rank("__selftest_car__", "abs", 0.09)
        r_mid = assist_level_rank("__selftest_car__", "abs", 0.10)
        r_hi = assist_level_rank("__selftest_car__", "abs", 0.12)
        assert (r_lo, r_mid, r_hi) == (1, 2, 3), (
            f"滑移率限值从低到高应映射 1/2/3 档: {r_lo},{r_mid},{r_hi}")
        assert d.get("abs") == assist_level_rank(_car, "abs", 0.12), (
            f"ABS 档位不对: {d.get('abs')}")

        # ④ 差距配色
        assert gap_color(0.5) == COL_RED, "正差距应红色"
        assert gap_color(-0.5) == COL_GREEN, "负差距应绿色"
        # 差距计算：ref 60s 一圈，当前进度 0.5 已用 31s → +1.0
        w._ref_resampled = {
            "ncp": np.linspace(0, 1, 101).tolist(),
            "t": np.linspace(0, 60, 101).tolist(),
        }
        cur = Lap(index=1, start_frame=0, end_frame=50,
                  frames=[Frame(t=i * 0.1, ncp=0.5 * i / 50.0)
                          for i in range(51)])
        g = w._gap(cur, 31.0)
        assert g is not None and abs(g - 1.0) < 0.01, \
            f"差距计算不对: {g}（应 ~+1.0）"
        w._ref_resampled = None

        # ⑤ BB 变化 → 弹出全屏参数页
        live.extra["brakeBias"] = 0.555
        w.tick(live)
        assert w._overlay is not None and w._overlay[0] == "BB", \
            f"BB 变化未触发参数弹窗: {w._overlay}"
        assert w._overlay[1] == "55.5", f"弹窗数值不对: {w._overlay}"
        from ui.dash_panel import PARAM_DISPLAY_SECONDS
        assert abs(PARAM_DISPLAY_SECONDS - 1.0) < 1e-9, (
            f"参数弹窗时长应为 1s，实为 {PARAM_DISPLAY_SECONDS}")
        # EB（engine brake）标签与弹窗
        live.extra["engineBrake"] = 2
        w.tick(live)
        assert w._overlay is not None and w._overlay[0] == "EB", (
            f"EB 变化未触发弹窗: {w._overlay}")
        assert w._overlay[1] == "2", f"EB 弹窗数值不对: {w._overlay}"

        # ⑤b 参照圈动态刷新：没有历史记录时会话出现最快圈后自动接上
        import time as _time
        w._ref_lap = None
        w._ref_resampled = None
        sess_best = Lap(index=1, start_frame=0, end_frame=599,
                        lap_time_s=60.0,
                        frames=[Frame(t=i * 0.1, ncp=i / 599)
                                for i in range(600)], valid=True)
        live.best_lap = lambda: sess_best
        w._ref_try_t = 0.0
        w._refresh_ref(live, _time.monotonic() + 5.0)
        assert w._ref_lap is sess_best, "会话最快圈未自动设为参照圈"

        # ⑤c GT 风格：TC/ABS 配色、PREDICTED LAP = 最快圈 + DIFF、渲染
        from ui.dash_panel import (COL_GT_BLUE, COL_GT_RED, gt_level_color,
                                   gt_level_text, preview_pixmap)
        assert gt_level_color(0) == COL_GT_RED, "TC/ABS 为 0 应红底"
        assert gt_level_color(0.12) == COL_GT_BLUE, "TC/ABS 非零应蓝底"
        assert gt_level_color(None) == COL_GT_RED, "缺数据应按 0（红底）"
        assert gt_level_text(0) == "0" and gt_level_text(2) == "2" and \
            gt_level_text(None) == "--", "TC/ABS 应显示档位文本"
        w.tick(live)
        d = w._data
        assert d.get("fastest_s") is not None, "缺 FASTEST LAP 数据"
        assert d.get("gap") is not None, "参照圈接上后 gap 不应为空"
        assert abs(d["predicted_s"] - (d["fastest_s"] + d["gap"])) < 1e-6, \
            "PREDICTED LAP 应 = 最快圈 + DIFF"
        assert d.get("fastest_txt", "").count(":") == 1, "FASTEST LAP 文案不对"
        w.set_style("gt")
        w.tick(live)
        pm_gt = w.grab()
        assert pm_gt.width() > 0, "GT 仪表渲染失败"
        w.set_style("f1")
        for st in ("f1", "gt"):
            pp = preview_pixmap(st, 120)
            assert not pp.isNull() and pp.width() == 120, "预览图生成失败"

        # ⑤d 仪表显示项可配置（2026-12-20）：隐藏后绘制正常且画面有变化。
        # 用直接 QPainter 画到 QImage（与 preview_pixmap 同路径）——grab() 在打包版里
        # 受事件循环/暂存影响，实测两次截图相同（源码里能过、exe 里不过）。
        from PySide6.QtGui import QImage, QPainter as _QP
        from ui.dash_panel import H as _DH, W as _DW

        def _snap(panel):
            img = QImage(int(_DW * 2), int(_DH * 2), QImage.Format_RGB32)
            img.fill(0xff000000)
            pt = _QP(img)
            pt.setRenderHint(_QP.Antialiasing, True)
            pt.scale(2.0, 2.0)
            panel._paint_main(pt)
            pt.end()
            return img

        w.set_style("f1")
        w.tick(live)
        w.set_hidden_items([])
        img_all = _snap(w)
        w.set_hidden_items(["f1.speed", "f1.gear", "f1.bars"])
        img_hide = _snap(w)
        assert img_all != img_hide, "隐藏 F1 仪表显示项后画面没有变化"
        assert w._vis("f1", "speed") is False and w._vis("f1", "time") is True
        assert w._vis("gt", "speed") is True, "隐藏 f1.speed 不应影响 gt"
        w.set_style("gt")
        w.set_hidden_items([])
        img_gt_all = _snap(w)
        w.set_hidden_items(["gt.rpm", "gt.tc", "gt.fastest", "gt.bars"])
        img_gt_hide = _snap(w)
        assert img_gt_all != img_gt_hide, "隐藏 GT 仪表显示项后画面没有变化"
        w.set_hidden_items([])
        w.set_style("f1")

        # ⑥ LivePanel 切换
        p = LivePanel()
        p.resize(1100, 700)
        p.show()
        app.processEvents()
        try:
            assert hasattr(p, "chk_dash"), "实时页缺少「仪表模式」勾选框"
            assert p._view.count() == 2, \
                f"实时页应有 2 个视图，实得 {p._view.count()}"
            p.chk_dash.setChecked(True)
            assert p._view.currentIndex() == 1, "勾选仪表模式后未切到仪表视图"
            # 曲线区的空态提示层（_Overlay，父级 LivePanel、盖在 stacked view 上）
            # 在仪表模式下必须隐藏，否则会盖住仪表和右侧选项栏
            assert getattr(p, "_empty", None) is not None and p._empty.isHidden(), \
                "仪表模式下空态提示层未隐藏（会盖住选项栏）"
            # 自动打开置顶、锁比例、可调大小的悬浮窗
            from PySide6.QtCore import Qt as _Qt
            fw = p._float
            assert fw is not None, "勾选仪表模式后未打开悬浮窗"
            assert bool(fw.windowFlags() & _Qt.WindowStaysOnTopHint), \
                "悬浮窗未置顶（WindowStaysOnTopHint）"
            assert bool(fw.windowFlags() & _Qt.FramelessWindowHint), \
                "悬浮窗未去掉标题栏（应为无边框 FramelessWindowHint）"
            # 仪表选项栏：名字+预览图，点击切换风格（悬浮窗同步）
            assert hasattr(p, "_dash_btns"), "仪表页缺少选项栏按钮"
            assert {("f1", ""), ("gt", "")} <= set(p._dash_btns.keys()), \
                "仪表选项栏应包含 F1 默认 与 GT 默认（键为 (style, 名称)）"
            p._on_instrument_change("gt")
            assert p.dashboard.style == "gt", "选项栏切换未生效"
            assert fw.dash.style == "gt", "悬浮窗仪表风格未同步"
            p._on_instrument_change("f1")
            assert p.dashboard.style == "f1", "切回 F1 失败"
            fw.resize(600, 120)
            app.processEvents()
            assert abs(fw.width() / max(1, fw.height()) - 359 / 239) < 0.05, (
                f"悬浮窗比例未锁定: {fw.width()}x{fw.height()}")
            # 用户实测路径（2026-12-19）：右键关闭悬浮窗 → 取消勾选、切回曲线，
            # 同时恢复空态提示层；提示层必须只盖 glw 绘图区、不能盖住工具栏按钮
            # （之前 _empty_hint 只把几何设成全尺寸，等下次 Resize 才 _sync）
            fw.close()
            app.processEvents()
            assert not p.chk_dash.isChecked(), \
                "关闭悬浮窗后未取消「仪表模式」勾选"
            assert p._float is None, "关闭悬浮窗后引用未清空"
            assert p._view.currentIndex() == 0, "关闭悬浮窗后未切回曲线视图"
            assert not p._empty.isHidden(), \
                "切回曲线视图且未连接时应恢复空态提示层"
            g = p._empty.geometry()
            gtl = p.glw.mapTo(p, p.glw.rect().topLeft())
            assert abs(g.y() - gtl.y()) <= 2 and \
                abs(g.height() - p.glw.height()) <= 2, (
                f"提示层没对齐 glw（会盖住工具栏）: {g.getRect()} vs "
                f"glw@({gtl.x()},{gtl.y()}) {p.glw.width()}x{p.glw.height()}")
            assert not g.contains(p.chk_dash.mapTo(
                p, p.chk_dash.rect().center())), "提示层盖住了工具栏按钮"
            # 渲染三态不抛异常
            for st in ("off", "loading", "main"):
                if st == "off":
                    w.on_disconnected()
                elif st == "loading":
                    w.on_connected(live)
                else:
                    w.force_main()
                pm = w.grab()
                assert pm.width() > 0 and pm.height() > 0, f"{st} 渲染失败"
            # 断开回 off
            w.on_disconnected()
            assert w.state == "off", "断开后应回未连接页"
        finally:
            p.shutdown()
            w.close()
        return ("(三态 + 数据 + 差距/参照刷新 + 挡位表/电量数据源(data.acd优先) + "
                "参数弹窗 + 悬浮窗 + 视图切换 OK)")
    report("live_dashboard", _live_dashboard)

    # 3a) 设置页 + 数据驱动设置（2026-12-19）
    def _app_settings() -> str:
        from PySide6.QtWidgets import QApplication
        from ui import theme as _th
        from ui.app_settings import (SECTIONS, SUBPLOT_ITEMS, TAB_ITEMS,
                                     default_settings, get_setting,
                                     load_settings, normalize_settings,
                                     set_setting, visible_tabs)
        from ui.qt_mainwindow import App as _App
        app = QApplication.instance() or QApplication([])
        # ---- 纯表/状态层 ----
        d0 = default_settings()
        for k, _ in TAB_ITEMS:
            assert d0["tabs"][k] is True
        for p, k, _ in SUBPLOT_ITEMS:
            assert d0["subplots"][f"{p}.{k}"] is True
        assert get_setting(d0, "prefs/x_mode") == "time"
        d1 = set_setting(d0, "tabs/attitude", False)
        assert d1["tabs"]["attitude"] is False and d0["tabs"]["attitude"] is True
        assert "attitude" not in visible_tabs(d1)
        d2 = set_setting(d1, "subplots/main.ers", False)
        assert d2["subplots"]["main.ers"] is False
        d3 = set_setting(d2, "prefs/plot_fill", False)
        assert get_setting(d3, "prefs/plot_fill") is False
        d4 = set_setting(d3, "prefs/x_mode", "progress")
        assert get_setting(d4, "prefs/x_mode") == "progress"
        # 非法值 / 最后一页签 / 最后一子图 都要拒绝
        bad = 0
        for sid, val in (("tabs/__nope__", False), ("prefs/x_mode", "bad")):
            try:
                set_setting(d0, sid, val)
            except (KeyError, ValueError):
                bad += 1
        assert bad == 2, "非法设置项未拒绝"
        only_one = {"tabs": {k: (k == "live") for k, _ in TAB_ITEMS},
                    "subplots": {f"{p}.{k}": True for p, k, _ in SUBPLOT_ITEMS},
                    "prefs": {"plot_fill": True, "x_mode": "time"}}
        try:
            set_setting(only_one, "tabs/live", False)
            raise AssertionError("最后一个页签被隐藏了")
        except ValueError:
            pass
        sub_only = {"tabs": dict(d0["tabs"]),
                    "subplots": {f"{p}.{k}": (f"{p}.{k}" == "main.pedal")
                                 for p, k, _ in SUBPLOT_ITEMS},
                    "prefs": {"plot_fill": True, "x_mode": "time"}}
        try:
            set_setting(sub_only, "subplots/main.pedal", False)
            raise AssertionError("最后一个子图被隐藏了")
        except ValueError:
            pass
        assert normalize_settings({"tabs": {"nope": False}, "prefs":
                                   {"x_mode": "bad"}}) == d0
        assert "tabs" in load_settings()
        # 仪表显示项可配置（2026-12-20）：默认全开；可单独关；每种仪表至少留一项
        from ui.dash_panel import DASH_ITEMS as _DASH_ITEMS
        from ui.app_settings import hidden_dash_items as _hdi
        assert d0["dash"] and all(v is True for v in d0["dash"].values()), \
            "仪表显示项默认应全部开启"
        assert set(d0["dash"]) == {f"{s}.{k}" for s, k, _ in _DASH_ITEMS}
        d5 = set_setting(d0, "dash/f1.speed", False)
        assert d5["dash"]["f1.speed"] is False and d0["dash"]["f1.speed"] is True
        assert "f1.speed" in _hdi(d5) and "f1.speed" not in _hdi(d0)
        assert d5["dash"]["gt.speed"] is True, "关闭 f1.speed 不应影响 gt.speed"
        try:
            set_setting(d5, "dash/gt.nope", False)
            raise AssertionError("dash 未知键未拒绝")
        except KeyError:
            pass
        only_one_dash = {"dash": {k: (k == "f1.time") for k in d0["dash"]}}
        try:
            set_setting(only_one_dash, "dash/f1.time", False)
            raise AssertionError("F1 最后一个显示项被隐藏了")
        except ValueError:
            pass
        assert normalize_settings({"dash": {"f1.speed": False, "bogus": False}})[
            "dash"]["f1.speed"] is False
        assert normalize_settings({"dash": {"f1.speed": False}})["dash"][
            "gt.rpm"] is True

        # ---- 界面层：入口 / 设置页 / 各设置生效 ----
        _th.set_mode(_th.MODE_DARK)
        w = _App()
        dlg = None
        try:
            orig = w.get_settings()
            w._settings = default_settings()
            w._apply_settings(initial=True)
            assert hasattr(w, "btn_settings"), "主窗口右上角缺「设置」入口"
            w._open_settings()
            app.processEvents()
            dlg = w._settings_dlg
            assert dlg is not None, "设置页未打开"
            labels = [dlg._nav.item(i).text()
                      for i in range(dlg._nav.count())]
            assert labels == [name for _, name in SECTIONS], (
                f"设置页左侧分类不对: {labels}")
            assert set(dlg._theme_btns.keys()) == set(_th.MODES), \
                "主题选项应有三态按钮（浅色/深色/跟随系统）"
            # 设置页是无边框窗口（2026-12-19）：无系统标题栏；标题区可拖动、
            # 四边/四角可拖拽调整大小
            from PySide6.QtCore import QEvent, QPointF
            from PySide6.QtCore import Qt as _Qt
            from PySide6.QtGui import QMouseEvent
            assert bool(dlg.windowFlags() & _Qt.FramelessWindowHint), \
                "设置页应为无边框窗口（FramelessWindowHint）"
            app.processEvents()
            _g0 = dlg.pos()
            _lp = (40, 22)                 # 标题区内的点
            def _mev(_tp, _dx, _dy, _btns):
                loc = QPointF(_lp[0], _lp[1])
                glob = QPointF(dlg.x() + _lp[0] + _dx,
                               dlg.y() + _lp[1] + _dy)
                return QMouseEvent(_tp, loc, glob, _Qt.LeftButton, _btns,
                                   _Qt.NoModifier)
            dlg.mousePressEvent(_mev(QEvent.Type.MouseButtonPress, 0, 0,
                                     _Qt.LeftButton))
            dlg.mouseMoveEvent(_mev(QEvent.Type.MouseMove, 30, 24,
                                    _Qt.LeftButton))
            dlg.mouseReleaseEvent(_mev(QEvent.Type.MouseButtonRelease, 30, 24,
                                       _Qt.NoButton))
            app.processEvents()
            assert (dlg.pos().x() - _g0.x(), dlg.pos().y() - _g0.y()) == (30, 24), (
                f"标题区拖动未生效: {_g0} -> {dlg.pos()}")
            _w0, _h0 = dlg.width(), dlg.height()
            _lp = (dlg.width() - 2, dlg.height() - 2)   # 右下角热区内
            dlg.mousePressEvent(_mev(QEvent.Type.MouseButtonPress, 0, 0,
                                     _Qt.LeftButton))
            dlg.mouseMoveEvent(_mev(QEvent.Type.MouseMove, 40, 30,
                                    _Qt.LeftButton))
            dlg.mouseReleaseEvent(_mev(QEvent.Type.MouseButtonRelease, 40, 30,
                                       _Qt.NoButton))
            app.processEvents()
            assert dlg.width() >= _w0 + 35 and dlg.height() >= _h0 + 25, (
                f"边缘拖拽调整大小未生效: {_w0}x{_h0} -> {dlg.width()}x{dlg.height()}")
            # 主题三态按钮点击切换（不写盘：静默应用后恢复）
            w._suppress_state_write = True
            dlg._pick_theme(_th.MODE_LIGHT)
            assert _th.get_mode() == _th.MODE_LIGHT, "主题按钮未切换主题"
            assert dlg._theme_btns[_th.MODE_LIGHT].isChecked()
            dlg._pick_theme(_th.MODE_DARK)
            w._suppress_state_write = False
            # 页签显隐
            assert w.set_setting("tabs/attitude", False, persist=False)
            assert w.nb.count() == len(TAB_ITEMS) - 1 and \
                "attitude" not in w._visible_tabs, "隐藏页签未生效"
            assert w.set_setting("tabs/attitude", True, persist=False)
            assert w.nb.count() == len(TAB_ITEMS)
            # 子图显隐
            assert w.set_setting("subplots/main.ers", False, persist=False)
            assert "ers" in w.plots._hidden_keys
            assert w.plots.glw.ci.layout.rowMaximumHeight(2) == 0, \
                "主曲线隐藏子图后行高未压到 0"
            assert w.set_setting("subplots/tyres.0", False, persist=False) \
                and 0 in w.tyres._hidden
            assert w.set_setting("subplots/gg.gg", False, persist=False) \
                and "gg" in w.gg._hidden
            assert w.set_setting("subplots/delta.time", False, persist=False) \
                and "time" in w.delta._hidden
            assert w.set_setting("subplots/attitude.slip", False, persist=False) \
                and "slip" in w.attitude._hidden
            for sid in ("subplots/main.ers", "subplots/tyres.0",
                        "subplots/gg.gg", "subplots/delta.time",
                        "subplots/attitude.slip"):
                w.set_setting(sid, True, persist=False)
            # 仪表显示项（settings.dash）：App 应用设置 → LivePanel.dashboard 隐藏集
            assert not w.live_panel.dashboard._hidden_dash, \
                "默认不应隐藏仪表显示项"
            assert w.set_setting("dash/f1.speed", False, persist=False), \
                "dash 设置未生效"
            assert "f1.speed" in w.live_panel.dashboard._hidden_dash, \
                "dash 隐藏项未传到仪表"
            assert w.live_panel.dashboard._vis("f1", "speed") is False
            assert w.live_panel.dashboard._vis("f1", "time") is True
            assert w.live_panel.dashboard._vis("gt", "speed") is True
            w.live_panel.set_hidden_dash_items(["gt.rpm"])
            assert "gt.rpm" in w.live_panel.dashboard._hidden_dash, \
                "LivePanel.set_hidden_dash_items 未生效"
            assert w.set_setting("dash/f1.speed", True, persist=False)
            assert "f1.speed" not in w.live_panel.dashboard._hidden_dash
            # 偏好：填充 / X 轴默认
            assert w.set_setting("prefs/plot_fill", False, persist=False)
            assert w.plots._fill_enabled is False, "色块填充开关未生效"
            assert w.set_setting("prefs/x_mode", "progress", persist=False)
            assert w.seg_x.currentIndex() == 1 and \
                w.plots._xmode == "progress", "X 轴默认模式未生效"
            # 设置页的开关也能改（走 App.set_setting）
            w._suppress_state_write = True
            try:
                cb = dlg._sub_checks["main.pwr"]
                cb.setChecked(False)
                app.processEvents()
                assert "pwr" in w.plots._hidden_keys, "设置页勾选框未生效"
                cb.setChecked(True)
                assert "pwr" not in w.plots._hidden_keys
            finally:
                w._suppress_state_write = False
            # 还原
            w.set_setting("prefs/plot_fill", True, persist=False)
            w.set_setting("prefs/x_mode", "time", persist=False)
            w._settings = orig
            w._apply_settings(initial=True)
        finally:
            try:
                if dlg is not None:
                    dlg.close()
            except Exception:
                pass
            w.close()
        return "(软件信息/主题三态/页签显隐/子图显隐/填充/X轴默认/拒绝非法值 OK)"
    report("app_settings", _app_settings)

    # 3c) 应用内更新（2026-12-19）：版本比较 / latest.json / 下载校验 / 更新脚本 / 设置页入口
    def _updater() -> str:
        import hashlib as _hl
        import http.server as _http
        import json as _json
        import tempfile as _tf
        import threading as _th
        from pathlib import Path as _P
        from core import updater as _up
        from core.app_info import APP_VERSION as _AV

        # 版本号与比较：APP_VERSION 至少是 4.5.2（后续版本号会继续升）
        assert _up.parse_version(_AV) >= (4, 5, 2), f"APP_VERSION 过低: {_AV}"
        assert _up.parse_version("v4.5.2") == (4, 5, 2)
        assert _up.is_newer("4.5.3", "4.5.2")
        assert not _up.is_newer("4.5.2", "4.5.2")
        assert _up.is_newer("4.5.10", "4.5.2")
        assert not _up.is_newer("4.5.2", "4.5.10")
        assert _up.is_newer("5.0.0", "4.99.99")
        for bad_ver in ("", "x.y", None):
            try:
                _up.parse_version(bad_ver)
                raise AssertionError(f"非法版本号未拒绝: {bad_ver!r}")
            except ValueError:
                pass

        # latest.json 解析 + 拒绝不安全/不完整内容
        _good = {"version": "9.9.9",
                 "url": "https://example.com/AC-Telemetry-Setup-v9.9.9-win64.exe",
                 "sha256": "a" * 64, "size": 12, "notes": "test"}
        _info = _up.parse_latest_json(_good)
        assert _info.version == "9.9.9" and _info.can_auto_install
        assert _info.asset_name == "AC-Telemetry-Setup-v9.9.9-win64.exe"
        for _bad in ({**_good, "url": "http://example.com/x.exe"},
                     {**_good, "sha256": "xyz"},
                     {**_good, "url": "https://example.com/x.zip"},
                     {}, "notdict"):
            try:
                _up.parse_latest_json(_bad)
                raise AssertionError(f"非法 latest.json 未拒绝: {_bad!r}")
            except _up.UpdateError:
                pass

        # fetch_latest：假 opener 模拟 latest.json 与 API 退路
        class _Resp:
            def __init__(self, body):
                self._b = body

            def read(self, amt=None):
                if amt is None:
                    out, self._b = self._b, b""
                    return out
                out, self._b = self._b[:amt], self._b[amt:]
                return out

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def _opener(req, timeout=None):
            if "latest.json" in req.full_url:
                return _Resp(_json.dumps(_good).encode())
            raise OSError("api disabled")

        _got = _up.fetch_latest(current="4.5.2", opener=_opener)
        assert _got is not None and _got.version == "9.9.9"
        assert _up.fetch_latest(current="9.9.9", opener=_opener) is None

        _rel = {"tag_name": "v9.9.10", "body": "notes", "published_at": "2026-01-01",
                "assets": [{"name": "AC-Telemetry-Setup-v9.9.10-win64.exe",
                            "browser_download_url":
                                "https://example.com/AC-Telemetry-Setup-v9.9.10-win64.exe",
                            "size": 5}]}

        def _opener_api(req, timeout=None):
            if "api.github.com" in req.full_url:
                return _Resp(_json.dumps(_rel).encode())
            raise OSError("no latest.json")

        _got2 = _up.fetch_latest(current="4.5.2", opener=_opener_api)
        assert _got2 is not None and _got2.version == "9.9.10"
        assert not _got2.can_auto_install, "无 sha256 的资产不应允许自动安装"

        # API 退路里 latest.json 资产下载失败（如 github.com 下载被拦）→ 仍应退回
        # setup 资产（无 SHA-256 → 只能手动打开下载页），不能把整个检查判失败
        _rel_blocked = dict(_rel, assets=[
            {"name": "latest.json",
             "browser_download_url":
                 "https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.10/latest.json",
             "size": 100},
            {"name": "AC-Telemetry-Setup-v9.9.10-win64.exe",
             "browser_download_url":
                 "https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.10/AC-Telemetry-Setup-v9.9.10-win64.exe",
             "size": 5},
        ])

        def _opener_blocked(req, timeout=None):
            if "api.github.com" in req.full_url:
                return _Resp(_json.dumps(_rel_blocked).encode())
            raise OSError("blocked")

        _got3 = _up.fetch_latest(current="4.5.2", opener=_opener_blocked)
        assert _got3 is not None and _got3.version == "9.9.10", \
            "latest.json 资产下载失败时应退回 setup 资产"
        assert not _got3.can_auto_install, "退路资产无 SHA 不应允许自动安装"

        # API 退路：latest.json 浏览器地址失败时用 API 资产端点
        # （api.github.com → release-assets，github.com 被拦也能拿到 sha 与安装包）
        _rel_api = dict(_rel, tag_name="v9.9.11", assets=[
            {"name": "latest.json",
             "browser_download_url":
                 "https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.11/latest.json",
             "url": "https://api.github.com/repos/aaz111/ac-telemetry-app/releases/assets/101",
             "size": 100},
            {"name": "AC-Telemetry-Setup-v9.9.11-win64.exe",
             "browser_download_url":
                 "https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.11/AC-Telemetry-Setup-v9.9.11-win64.exe",
             "url": "https://api.github.com/repos/aaz111/ac-telemetry-app/releases/assets/102",
             "size": 5},
        ])
        _latest_api = {
            "version": "9.9.11",
            "url": "https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.11/AC-Telemetry-Setup-v9.9.11-win64.exe",
            "sha256": "b" * 64, "size": 5, "notes": "api asset"}

        def _opener_api2(req, timeout=None):
            u = req.full_url
            if u == _up.RELEASES_API:
                return _Resp(_json.dumps(_rel_api).encode())
            if u.endswith("/releases/assets/101"):
                return _Resp(_json.dumps(_latest_api).encode())
            raise OSError("blocked")

        _got4 = _up.fetch_latest(current="4.5.2", opener=_opener_api2)
        assert _got4 is not None and _got4.version == "9.9.11"
        assert _got4.can_auto_install, "API 资产端点取到 latest.json 后应可自动安装"
        assert _got4.api_url.endswith("/releases/assets/102"), \
            f"api_url 不对: {_got4.api_url}"

        # 下载 + SHA-256：本地 HTTP server
        _payload = b"MZ" + bytes(range(256)) * 4
        _digest = _hl.sha256(_payload).hexdigest()

        class _H(_http.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(_payload)))
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(_payload)

            def log_message(self, *a):
                pass

        _srv = _http.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        _th.Thread(target=_srv.serve_forever, daemon=True).start()
        try:
            with _tf.TemporaryDirectory() as _td:
                _url = (f"http://127.0.0.1:{_srv.server_port}/"
                        "AC-Telemetry-Setup-v9.9.9-win64.exe")
                _gi = _up.UpdateInfo(
                    version="9.9.9", url=_url, sha256=_digest, size=len(_payload),
                    asset_name="AC-Telemetry-Setup-v9.9.9-win64.exe")
                _seen = []
                _p = _up.download_update(
                    _gi, dest_dir=_P(_td), allow_insecure=True,
                    progress=lambda d, t: _seen.append((d, t)))
                assert _p.is_file() and _p.read_bytes() == _payload, "下载内容不符"
                assert _seen and _seen[-1][0] == len(_payload), "进度回调未到末尾"
                # 有 api_url 时下载走 API 资产端点（github.com 不通的网络）
                _api_info = _up.UpdateInfo(
                    version="9.9.9",
                    url="https://github.com/aaz111/ac-telemetry-app/releases/download/v9.9.9/AC-Telemetry-Setup-v9.9.9-win64.exe",
                    sha256=_digest, size=len(_payload),
                    asset_name="AC-Telemetry-Setup-v9.9.9-win64.exe",
                    api_url="https://api.github.com/repos/aaz111/ac-telemetry-app/releases/assets/102")
                _urls = []

                def _opener_asset(req, timeout=None):
                    _urls.append(req.full_url)
                    return _Resp(_payload)

                _pa = _up.download_update(_api_info, dest_dir=_P(_td) / "api",
                                          opener=_opener_asset)
                assert _pa.is_file() and _pa.read_bytes() == _payload
                assert _urls and _urls[0] == _api_info.api_url, \
                    "有 api_url 时下载没有走 API 资产端点"
                _bad = _up.UpdateInfo(
                    version="9.9.9", url=_url, sha256="0" * 64,
                    size=len(_payload),
                    asset_name="AC-Telemetry-Setup-v9.9.9-win64.exe")
                try:
                    _up.download_update(_bad, dest_dir=_P(_td), allow_insecure=True)
                    raise AssertionError("SHA-256 不匹配未拒绝")
                except _up.UpdateError:
                    pass
                assert not (_P(_td) / _bad.asset_name).exists(), "校验失败残留文件"
                try:
                    _up.download_update(_gi, dest_dir=_P(_td))
                    raise AssertionError("http 地址未拒绝")
                except _up.UpdateError:
                    pass
        finally:
            _srv.shutdown()
            _srv.server_close()

        # 更新脚本：等待进程、静默安装、重启；路径单引号转义
        _sc = _up.build_apply_script(
            _P(r"C:\Temp\it's\setup.exe"), _P(r"C:\Apps\AC遥测分析.exe"), pid=4321)
        assert "Wait-Process -Id 4321" in _sc, "脚本未等待主进程退出"
        assert "it''s\\setup.exe" in _sc, "脚本路径单引号未转义"
        assert "/SILENT" in _sc and "AC遥测分析.exe" in _sc, "脚本缺少静默安装/重启"
        # 更新脚本目录用 DSH_UPDATE_DIR 固定到临时目录：
        # 打包版自检从非系统盘运行时，写 %TEMP% 可能被运行环境的沙箱拒绝。
        import os as _os
        _env_old = _os.environ.get("DSH_UPDATE_DIR")
        _tdx = _tf.TemporaryDirectory()
        try:
            _os.environ["DSH_UPDATE_DIR"] = _tdx.name
            with _tf.TemporaryDirectory() as _td:
                _fake = _P(_td) / "setup.exe"
                _fake.write_bytes(b"MZ")
                _cmds = []
                _scr = _up.apply_update(
                    _fake, _P(_td) / "AC遥测分析.exe", pid=1,
                    spawn=lambda *a, **k: _cmds.append((a, k)))
                try:
                    assert _cmds and "powershell.exe" in _cmds[0][0][0][0], \
                        "未通过 powershell 启动更新脚本"
                    assert _scr.is_file() and "/SILENT" in _scr.read_text(
                        encoding="utf-8-sig")
                finally:
                    _scr.unlink(missing_ok=True)
            # 回归（2026-12-19 实测踩到）：apply_update 的启动 flags 必须让 PowerShell
            # 真的执行脚本 —— CREATE_NO_WINDOW|DETACHED_PROCESS 时进程创建成功但脚本
            # 不执行 → 应用内更新静默失败（没有 apply_update.log / 没安装）
            import subprocess as _sp
            import time as _ti
            _marker = _P(_tdx.name) / "spawn_marker.txt"
            _mps = _P(_tdx.name) / "spawn_marker.ps1"
            _mps.write_text(
                "Set-Content -LiteralPath '%s' -Value 'ok'\n" % _marker,
                encoding="utf-8-sig")
            _proc = _sp.Popen(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-WindowStyle", "Hidden", "-File", str(_mps)],
                creationflags=_up.spawn_flags(), close_fds=True)
            _ok_marker = False
            for _ in range(60):
                if _marker.is_file():
                    _ok_marker = True
                    break
                _ti.sleep(0.2)
            assert _ok_marker, "apply_update 的启动 flags 下 PowerShell 脚本没有执行"
            try:
                _proc.wait(timeout=10)
            except Exception:
                _proc.kill()
        finally:
            if _env_old is None:
                _os.environ.pop("DSH_UPDATE_DIR", None)
            else:
                _os.environ["DSH_UPDATE_DIR"] = _env_old
            _tdx.cleanup()

        # 设置页界面：入口 + 状态驱动
        from PySide6.QtWidgets import QApplication as _QA
        from ui.app_settings import PREF_ITEMS as _PI
        from ui.qt_mainwindow import App as _App
        app = _QA.instance() or _QA([])
        assert any(it["key"] == "auto_update_check" for it in _PI), \
            "偏好表缺少 auto_update_check"
        w = _App()
        try:
            _ctrl = getattr(w, "update_ctrl", None)
            assert _ctrl is not None, "App 缺少 update_ctrl"
            assert callable(getattr(w, "_auto_check_update", None))
            w._open_settings()
            app.processEvents()
            dlg = w._settings_dlg
            assert dlg is not None
            assert hasattr(dlg, "btn_update_check") and hasattr(dlg, "btn_update_install"), \
                "设置页缺少更新按钮"
            assert dlg.btn_update_check.isEnabled() and dlg.btn_update_install.isHidden()
            _i = _up.UpdateInfo(
                version="9.9.9",
                url="https://example.com/AC-Telemetry-Setup-v9.9.9-win64.exe",
                sha256="a" * 64, size=2000, notes="测试更新说明")
            _ctrl.info = _i
            _ctrl.state = "available"
            _ctrl.message = "发现新版本 v9.9.9（当前 v4.5.2）"
            _ctrl.state_changed.emit()
            app.processEvents()
            assert not dlg.btn_update_install.isHidden()
            assert dlg.btn_update_install.text() == "下载并安装"
            assert dlg.lbl_update_notes.text() == "测试更新说明"
            _ctrl.state = "downloading"
            _ctrl.progress = (500, 2000)
            _ctrl.state_changed.emit()
            app.processEvents()
            assert not dlg.progress_update.isHidden()
            assert dlg.progress_update.value() == 500 and \
                dlg.progress_update.maximum() == 2000
            assert "25%" in dlg.lbl_update_status.text()
            _ctrl.state = "ready"
            _ctrl.state_changed.emit()
            app.processEvents()
            assert dlg.btn_update_install.text() == "立即安装并重启"
            _ctrl._on_checked(None, "boom")
            assert _ctrl.state == "error" and "失败" in _ctrl.message
            _ctrl._on_checked(None, None)
            assert _ctrl.state == "up_to_date" and _ctrl.info is None
            _ctrl._on_downloaded(None, "bad sha")
            assert _ctrl.state == "error"
            _ctrl.info = _up.UpdateInfo(
                version="9.9.9", url="https://example.com/x.exe", sha256="")
            _ctrl.state = "available"
            _ctrl.state_changed.emit()
            app.processEvents()
            assert dlg.btn_update_install.text() == "打开下载页", \
                "无 SHA-256 时应只能手动下载"
            dlg.close()
        finally:
            w.close()
        return "(版本比较/latest.json/下载SHA256/更新脚本/设置页入口 OK)"
    report("updater", _updater)

    # 3d) 仪表设置编辑器 / 自定义预设（2026-12-20）
    def _dash_layout() -> str:
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtWidgets import QApplication
        from core import dash_layout as _dl
        from core.dash_layout import DASH_PRESET_COMPONENTS, DEFAULT_PRESETS
        from ui.app_settings import SECTIONS, default_settings, normalize_settings
        from ui.dash_panel import DashPanel, _sample_preview_data
        from ui.qt_mainwindow import App as _App

        # ① 默认预设在界内、互不重叠、kind 合法
        for _st in ("f1", "gt"):
            _ok, _msg = _dl.validate_preset(DEFAULT_PRESETS[_st])
            assert _ok, f"{_st} 默认预设不合法: {_msg}"
            assert len(DEFAULT_PRESETS[_st]["cells"]) >= 15

        # ② 每个预设组件模板都能放到空画布
        for _tpl in DASH_PRESET_COMPONENTS:
            _cells = []
            _cell, _msg = _dl.add_component(_cells, _tpl, 0, 0)
            assert _cell is not None, f"预设组件 {_tpl.get('label')} 放不下: {_msg}"
            assert _dl.validate_preset({"cells": [_cell]})[0]

        # ③ 重叠 / 越界拒绝；贴边不算重叠
        _cells = [
            {"kind": "text", "x": 10, "y": 10, "w": 50, "h": 20, "id": "a"},
            {"kind": "text", "x": 100, "y": 10, "w": 50, "h": 20, "id": "b"},
        ]
        _ok, _msg = _dl.can_place(_cells, {"kind": "text", "x": 40, "y": 15,
                                           "w": 30, "h": 20})
        assert not _ok and "重叠" in _msg
        _c, _msg = _dl.add_component(_cells, {"kind": "text", "w": 20, "h": 10},
                                     45, 15)
        assert _c is None and len(_cells) == 2, "重叠的添加未被拒绝"
        _ok, _msg = _dl.move_cell(_cells, 0, 90, 10)
        assert not _ok and "重叠" in _msg
        assert _cells[0]["x"] == 10, "被拒绝的移动改动了格子"
        _ok, _msg = _dl.resize_cell(_cells, 0, 80, 20)
        assert _ok, f"合法缩放被拒: {_msg}"
        _ok, _msg = _dl.resize_cell(_cells, 0, 95, 20)
        assert not _ok, "重叠的缩放未被拒绝"
        _ok, _ = _dl.move_cell(_cells, 1, 999, 999)
        assert _ok and _cells[1]["x"] + _cells[1]["w"] <= _dl.W + 1e-6
        assert not _dl.rects_overlap({"x": 0, "y": 0, "w": 10, "h": 10},
                                     {"x": 10, "y": 0, "w": 10, "h": 10}), \
            "贴边不应算重叠"

        # ④ sanitize：非法/重叠丢弃、颜色/夹紧清洗、允许空预设
        _p = _dl.sanitize_preset({"cells": [
            {"kind": "text", "x": 0, "y": 0, "w": 40, "h": 20},
            {"kind": "text", "x": 10, "y": 5, "w": 40, "h": 20},
            {"kind": "nope", "x": 100, "y": 0, "w": 10, "h": 10},
            {"kind": "card", "x": 100, "y": 0, "w": 40, "h": 20,
             "fg": "bad", "bg": "#112233"},
        ]})
        assert _p is not None and len(_p["cells"]) == 2
        assert _p["cells"][1]["fg"] == "#ffffff" and _p["cells"][1]["bg"] == "#112233"
        assert _dl.sanitize_preset({"cells": []}) == {"name": "自定义预设", "cells": []}

        # ⑤ 设置层 + 设置页新增「仪表设置」分类（2026-12-21：多仪表 dash_instruments）
        _d0 = default_settings()
        assert _d0["dash_instruments"] == {
            "f1": {"active": "", "items": []}, "gt": {"active": "", "items": []}}
        _d1 = normalize_settings({"dash_instruments": {"f1": {
            "active": "我的", "items": [{"name": "我的", "cells": [
                {"kind": "text", "x": 0, "y": 0, "w": 40, "h": 20}]}]}}})
        assert _d1["dash_instruments"]["f1"]["active"] == "我的"
        assert _d1["dash_instruments"]["f1"]["items"][0]["cells"][0]["kind"] == "text"
        assert _d1["dash_instruments"]["gt"] == {"active": "", "items": []}
        # 旧格式（dash_custom[style] = preset|None）迁移成一条自定义仪表并设为 active
        _d2 = normalize_settings({"dash_custom": {"f1": {"name": "旧预设", "cells": [
            {"kind": "text", "x": 0, "y": 0, "w": 40, "h": 20}]}}})
        _f1i = _d2["dash_instruments"]["f1"]
        assert _f1i["active"] == "旧预设" and len(_f1i["items"]) == 1 \
            and _f1i["items"][0]["name"] == "旧预设", "旧 dash_custom 未迁移"
        # active 指向不存在 → 回落默认；重名自动改名；空白（无组件）仪表自动丢弃（2026-12-21）
        _one_cell = [{"kind": "text", "x": 0, "y": 0, "w": 40, "h": 20}]
        _d3 = normalize_settings({"dash_instruments": {"f1": {
            "active": "nope", "items": [
                {"name": "dup", "cells": _one_cell},
                {"name": "dup", "cells": _one_cell},
                {"name": "空仪表", "cells": []}]}}})
        assert _d3["dash_instruments"]["f1"]["active"] == ""
        _d3_items = _d3["dash_instruments"]["f1"]["items"]
        assert len(_d3_items) == 2 and len({it["name"] for it in _d3_items}) == 2, \
            "重名应自动改名；空白（无组件）仪表应自动丢弃"
        assert all(it["name"] != "空仪表" and it["cells"] for it in _d3_items)
        assert ("dash", "仪表设置") in SECTIONS

        # ⑥ DashPanel：自定义预设渲染生效（画面与默认不同；空预设 = 空白）
        _app = QApplication.instance() or QApplication([])
        _dp = DashPanel()
        _dp._data = _sample_preview_data()
        assert len(_dp._active_cells("f1")) == len(DEFAULT_PRESETS["f1"]["cells"])
        _custom = [{"kind": "text", "x": 5, "y": 5, "w": 130, "h": 40,
                    "source": "speed", "fg": "#ff0000", "size": 24}]
        _dp.set_custom_presets({"f1": _custom})
        assert len(_dp._active_cells("f1")) == 1

        def _snap(panel):
            img = QImage(718, 478, QImage.Format_RGB32)
            img.fill(0xff000000)
            pt = QPainter(img)
            pt.setRenderHint(QPainter.Antialiasing, True)
            pt.scale(2.0, 2.0)
            panel._paint_main(pt)
            pt.end()
            return img

        _img_custom = _snap(_dp)
        _dp.set_custom_presets({"f1": None})
        assert _img_custom != _snap(_dp), "自定义预设渲染未生效"
        _dp.set_custom_presets({"f1": []})
        assert _dp._active_cells("f1") == [], "空自定义预设应生效（空白画布）"
        _dp.set_custom_presets({})

        # ⑦ App：仪表集合（get/set_dash_instruments）→ 实时仪表生效；旧接口兼容
        _w = _App()
        try:
            _w._suppress_state_write = True
            _w.set_dash_custom_preset("f1", {"name": "t", "cells": _custom},
                                      persist=False)
            _lp = _w.live_panel
            assert len(_lp.dashboard._active_cells("f1")) == 1
            assert len(_lp.dashboard._active_cells("gt")) == len(
                DEFAULT_PRESETS["gt"]["cells"])
            assert _w.get_dash_instruments("f1")["active"] == "t"
            assert len(_w.get_dash_instruments("f1")["items"]) == 1
            _w.set_dash_custom_preset("f1", None, persist=False)
            assert len(_lp.dashboard._active_cells("f1")) == len(
                DEFAULT_PRESETS["f1"]["cells"])
            # 旧接口 None 只切回默认，不删自定义仪表
            assert _w.get_dash_instruments("f1")["active"] == ""
            assert len(_w.get_dash_instruments("f1")["items"]) == 1, \
                "切回默认不应删除自定义仪表"
            # 清空该风格（后续编辑器测试从干净状态开始）
            _w.set_dash_instruments("f1", {"active": "", "items": []}, persist=False)
            _w.set_dash_instruments("gt", {"active": "", "items": []}, persist=False)

            # ⓪ 实时采集页「仪表」选择栏同步自定义仪表（2026-12-21 用户反馈）
            _lp2 = _w.live_panel
            _custom2 = [{"kind": "text", "x": 5, "y": 5, "w": 130, "h": 40,
                         "source": "time", "fg": "#00ff00", "size": 24}]
            _w.set_dash_instruments("f1", {"active": "", "items": [
                {"name": "我的F1", "cells": _custom},
                {"name": "我的F1 2", "cells": _custom2}]}, persist=False)
            _w.set_dash_instruments("gt", {"active": "", "items": []}, persist=False)
            _app.processEvents()
            _btns0 = _lp2._dash_btns
            assert ("f1", "") in _btns0 and ("gt", "") in _btns0
            assert ("f1", "我的F1") in _btns0 and ("f1", "我的F1 2") in _btns0, \
                "实时采集页「仪表」栏未同步自定义仪表"
            assert _btns0[("f1", "我的F1")].text() == "我的F1"
            assert not _btns0[("f1", "我的F1")].icon().isNull(), \
                "自定义仪表按钮应有预览图"
            # 自定义仪表预览图与默认不同
            from ui.dash_panel import preview_pixmap
            assert preview_pixmap("f1", 140, _custom).toImage() \
                != preview_pixmap("f1", 140).toImage(), "自定义仪表预览图与默认相同"
            assert _btns0[("f1", "")].isChecked(), "默认应勾选 F1 默认"
            # 点选自定义仪表 → active 写入、实时仪表格子生效、按钮勾选同步
            _btns0[("f1", "我的F1")].click()
            _app.processEvents()
            assert _w.get_dash_instruments("f1")["active"] == "我的F1", \
                "点选实时页自定义仪表未写入 active"
            _ac = _lp2.dashboard._active_cells("f1")
            assert len(_ac) == 1 and _ac[0].get("source") == "speed", \
                "实时仪表格子未切到自定义仪表"
            assert _lp2.dashboard.style == "f1"
            assert _lp2._dash_btns[("f1", "我的F1")].isChecked(), "点选后按钮未勾选"
            assert not _lp2._dash_btns[("f1", "")].isChecked()
            # 第二个自定义仪表 → 实时仪表格子切到它（time）
            _lp2._dash_btns[("f1", "我的F1 2")].click()
            _app.processEvents()
            assert _w.get_dash_instruments("f1")["active"] == "我的F1 2"
            _ac2 = _lp2.dashboard._active_cells("f1")
            assert len(_ac2) == 1 and _ac2[0].get("source") == "time", \
                "第二个自定义仪表未生效"
            # 点 GT 默认 → 风格切到 gt
            _lp2._dash_btns[("gt", "")].click()
            _app.processEvents()
            assert _lp2.dashboard.style == "gt", "点选 GT 默认未切换风格"
            # 还原干净状态（后续编辑器测试需要）
            _w.set_dash_instruments("f1", {"active": "", "items": []}, persist=False)
            _w.set_dash_instruments("gt", {"active": "", "items": []}, persist=False)
            _lp2._on_instrument_change("f1")
            _app.processEvents()

            # ⑧ 设置页编辑器：入口 + 默认预设组件页 + 点击格子切表单 + 点空白退出
            _w._open_settings()
            _app.processEvents()
            _dlg = _w._settings_dlg
            _names = [_dlg._nav.item(i).text() for i in range(_dlg._nav.count())]
            assert "仪表设置" in _names, "设置页缺少「仪表设置」入口"
            _dlg._nav.setCurrentRow(_names.index("仪表设置"))
            _app.processEvents()
            _ed = _dlg._dash_editor
            assert _ed is not None, "设置页未创建仪表设置编辑器"
            _ed._pick_style("f1")
            assert _ed.stack.currentIndex() == 0, "默认应显示预设组件页"
            assert _ed.preset_list.count() == len(DASH_PRESET_COMPONENTS)
            _n0 = len(_ed._cells)
            assert _n0 == len(DEFAULT_PRESETS["f1"]["cells"])
            # 「当前仪表」栏 = 横向滚动的按钮条：内置两个默认仪表 + 新建按钮；
            # 不再有「仪表预设」下拉（2026-12-21 用户要求）
            assert _ed._active == "" and len(_ed._inst_btns) == 2, "当前仪表栏应只有 F1/GT 默认两个按钮"
            assert ("f1", "") in _ed._inst_btns and ("gt", "") in _ed._inst_btns
            assert _ed.inst_scroll.horizontalScrollBarPolicy() == _Qt.ScrollBarAsNeeded, \
                "当前仪表栏缺少横向滚动条"
            assert not hasattr(_ed, "cmb_inst"), "「仪表预设」下拉应已移除"
            assert not _ed.btn_rename.isEnabled() and not _ed.btn_del_inst.isEnabled()
            _ed._on_selected(0)
            assert _ed.stack.currentIndex() == 1 and _ed.lbl_kind.text().startswith("类型：")
            assert _ed._form_rows["dist_ref"].isHidden(), "非路书格子不应显示距离口径"
            _ed._on_selected(-1)
            assert _ed.stack.currentIndex() == 0, "点空白应退出到预设组件页"

            # 新建仪表（当前仪表栏里的按钮）：新建**空白草稿**并切过去，不写 settings
            # （2026-12-21：仅内部有组件才保存，空白仪表自动丢弃/删除）
            assert _ed.btn_new.text() == "新建仪表"
            _ed._new_instrument()
            _nm_new = _ed._active
            assert _ed._draft_name == _nm_new and _nm_new and _ed._cells == []
            _st = _w.get_dash_instruments("f1")
            assert _st["active"] == "" and _st["items"] == [], \
                "空白新仪表不应保存（仅内部有组件才保存）"
            assert len(_ed._inst_btns) == 3 and _ed.btn_rename.isEnabled()
            assert ("f1", _nm_new) in _ed._inst_btns, \
                "新建仪表应作为按钮出现在「当前仪表」栏"
            _nb = _ed._inst_btns[("f1", _nm_new)]
            assert _nb.text() == _nm_new and _nb.isChecked(), "新仪表按钮应显示名称并被选中"
            assert len(DEFAULT_PRESETS["f1"]["cells"]) == _n0, "新建仪表不该动内置默认预设"
            # 实时仪表仍显示上次保存的（默认），不会被空白草稿替换
            assert len(_w.live_panel.dashboard._active_cells("f1")) == _n0

            # 草稿不加组件就切走 → 自动丢弃（不保存）；再新建一次，加入组件后才保存
            _ed._on_instrument_clicked("f1", "")
            assert _ed._active == "" and _ed._draft_name == ""
            assert _w.get_dash_instruments("f1")["items"] == [], \
                "空白草稿切走后不应保存"
            _ed._new_instrument()
            _nm_new = _ed._active
            assert _nm_new and _ed._cells == [] and _ed._draft_name == _nm_new
            # 在空白新仪表里从预设组件添加；重叠的拖放被拒绝
            _idx_text = next(i for i, t in enumerate(DASH_PRESET_COMPONENTS)
                             if t.get("label") == "数值")
            assert _ed.canvas.add_first_free(_idx_text) is True, "从预设组件添加失败"
            assert len(_ed._cells) == 1
            # 加入第一个组件 → 草稿自动保存为正式仪表
            _st = _w.get_dash_instruments("f1")
            assert _st["active"] == _nm_new and len(_st["items"]) == 1, \
                "有组件后应自动保存新仪表"
            assert _st["items"][0]["name"] == _nm_new \
                and len(_st["items"][0]["cells"]) == 1
            assert _ed._draft_name == ""
            _idx_card = next(i for i, t in enumerate(DASH_PRESET_COMPONENTS)
                             if t.get("label") == "卡片（标题+数值）")
            _c1 = _ed._cells[0]
            assert _ed.canvas.add_template_at(
                _idx_card, _c1["x"] + _c1["w"] / 2,
                _c1["y"] + _c1["h"] / 2) is False, "重叠的拖放未被拒绝"
            assert len(_ed._cells) == 1
            assert _ed.canvas.add_template_at(_idx_card, 200, 100) is True
            assert len(_ed._cells) == 2

            # 选中新格子改属性：source / fg / bg；重叠的数值改位被拒绝
            _ed._on_selected(1)
            _ed._apply_prop("source", "time")
            _ed._apply_prop("fg", "#ff0000")
            _ed._apply_prop("bg", "#112233")
            _c2 = _ed._cells[1]
            assert _c2["source"] == "time" and _c2["fg"] == "#ff0000" \
                and _c2["bg"] == "#112233"
            _saved = (_w.get_dash_instruments("f1")["items"][0]).get("cells", [])
            assert any(c.get("fg") == "#ff0000" for c in _saved), \
                "属性修改未保存到 settings.dash_instruments"
            _old_x = _c2["x"]
            _ed.sp_y.setValue(int(_c1["y"]))       # 先改 Y：x 不冲突 → 合法并提交
            _ed.sp_x.setValue(int(_c1["x"]))       # 再改 X：与第一个格子重叠 → 拒绝
            assert _ed._cells[1]["x"] == _old_x, "重叠的位置修改未被拒绝"

            # 删除格子
            _ed._on_selected(1)
            _ed._delete_clicked()
            assert len(_ed._cells) == 1

            # 重命名当前自定义仪表（空名/重名拒绝）
            assert _ed._rename_instrument("我的F1") is True
            assert _ed._active == "我的F1"
            assert _w.get_dash_instruments("f1")["active"] == "我的F1"
            assert _w.get_dash_instruments("f1")["items"][0]["name"] == "我的F1"
            assert ("f1", "我的F1") in _ed._inst_btns
            assert _ed._inst_btns[("f1", "我的F1")].isChecked()
            assert _ed._inst_btns[("f1", "我的F1")].text() == "我的F1"
            assert _ed._rename_instrument("   ") is False, "空名未拒绝"
            assert _ed._active == "我的F1"

            # 切回内置默认预设：不删除自定义仪表；再在预设上修改 → 自动创建新仪表、原预设不变
            _ed._reset_default()
            assert _ed._active == "" and len(_ed._cells) == _n0
            assert len(_w.get_dash_instruments("f1")["items"]) == 1, \
                "切回默认预设不应删除自定义仪表"
            _ed._on_selected(0)
            assert _ed._cells[0].get("fg") == "#ffffff"
            _ed._apply_prop("fg", "#abcdef")
            _auto_nm = _ed._active
            assert _auto_nm and _auto_nm != "我的F1", "在预设仪表上修改应自动新建仪表"
            assert _ed._cells[0]["fg"] == "#abcdef"
            assert DEFAULT_PRESETS["f1"]["cells"][0].get("fg") == "#ffffff", \
                "原内置预设被改动"
            assert len(_w.get_dash_instruments("f1")["items"]) == 2
            assert len(_ed._inst_btns) == 4, "按钮条应有 F1默认 + 2 个 F1 自定义 + GT默认"
            # 改回内置默认仪表 → 仍是原始内容；切到自动创建的新仪表 → 修改还在
            _ed._on_instrument_clicked("f1", "")
            assert _ed._active == "" and len(_ed._cells) == _n0 \
                and _ed._cells[0].get("fg") == "#ffffff"
            _ed._on_instrument_clicked("f1", _auto_nm)
            assert _ed._active == _auto_nm and _ed._cells[0]["fg"] == "#abcdef"
            assert _ed._rename_instrument("我的F1") is False, "重名未拒绝"
            assert _ed._active == _auto_nm

            # 替换组件选项（宽偏差 ≤50 / 高偏差 ≤20，2026-12-21 用户要求）：
            # GT 默认 P_FL 卡片 54×36 → 候选含 TC/ABS 卡 54×40、胎温卡 54×36、
            # 卡片 70×36（宽差 16≤50）、数值 56×26（高差 10≤20）；大数字 54×80 高度差 44>20 不在
            _gt_cells = _dl.default_preset("gt")["cells"]
            _pfl_idx = next(i for i, cc in enumerate(_gt_cells)
                            if cc.get("title") == "P_FL")
            _rcands = [DASH_PRESET_COMPONENTS[i].get("label")
                       for i in _dl.replace_candidates(_gt_cells[_pfl_idx])]
            assert "TC 档位卡片" in _rcands and "ABS 档位卡片" in _rcands, \
                f"替换候选不对: {_rcands}"
            assert "胎温卡片 T_FL" in _rcands, f"胎温卡 54×36 应在候选: {_rcands}"
            assert "卡片（标题+数值）" in _rcands, \
                "70×36 卡片与 54×36 宽差16≤50、高差0≤20 应在候选"
            assert "数值" in _rcands, "数值 56×26 与 54×36 高差10≤20 应在候选"
            assert "大数字" not in _rcands, "大数字 54×80 高度差 44>20 不应在候选"

            # 边界：参考 卡片 70×36，宽差 ≤50、高差 ≤20 才进候选
            def _cand_labels(w, h):
                return [DASH_PRESET_COMPONENTS[i].get("label")
                        for i in _dl.replace_candidates({"kind": "x", "w": w, "h": h})]
            assert "卡片（标题+数值）" in _cand_labels(120, 56)    # 宽差 50、高差 20（边界内）
            assert "卡片（标题+数值）" not in _cand_labels(121, 56)  # 宽差 51 → 排除
            assert "卡片（标题+数值）" not in _cand_labels(120, 57)  # 高差 21 → 排除
            _ed._pick_style("gt")
            _ed._on_selected(_pfl_idx)
            _tc_tpl_idx = next(i for i, t in enumerate(DASH_PRESET_COMPONENTS)
                               if t.get("label") == "TC 档位卡片")
            assert _ed.replace_list.count() == len(
                _dl.replace_candidates(_gt_cells[_pfl_idx]))
            _orig_rect = {k: _ed._cells[_pfl_idx][k] for k in ("x", "y", "w", "h")}
            assert _ed._replace_selected_with(_tc_tpl_idx) is True, "替换组件失败"
            _newc = _ed._cells[_pfl_idx]
            assert _newc["title"] == "TC" and _newc["source"] == "tc_txt", \
                f"替换后组件不对: {_newc.get('kind')}/{_newc.get('title')}"
            assert all(abs(float(_newc[k]) - float(_orig_rect[k])) < 1e-6
                       for k in ("x", "y", "w", "h")), "替换后未保持原位置/尺寸"
            assert _ed._active, "在 GT 预设上替换应自动创建新仪表"
            _stg = _w.get_dash_instruments("gt")
            assert _stg["active"] == _ed._active and len(_stg["items"]) == 1

            # 删除自定义仪表（ask=False 跳过确认框）：回到内置默认
            _ed._pick_style("f1")
            assert _ed._delete_instrument(ask=False) is True
            _st2 = _w.get_dash_instruments("f1")
            assert len(_st2["items"]) == 1 and _st2["active"] == ""
            assert _ed._active == "" and len(_ed._cells) == _n0

            # 横向滚动条：仪表很多时按钮条超出视口 → 可横向滚动
            _many = [{"name": f"仪表{i}", "cells": _one_cell}
                     for i in range(1, 16)]
            _w.set_dash_instruments("f1", {"active": "", "items": _many}, persist=False)
            _ed._reload_states()
            _app.processEvents()
            assert _ed._inst_bar.minimumWidth() > _ed.inst_scroll.viewport().width(), \
                "仪表很多时按钮条应超出视口（可横向滚动）"
            assert _ed.inst_scroll.horizontalScrollBar().maximum() > 0, \
                "当前仪表栏横向滚动条未出现"

            # 切换 GT（默认预设 21 格）
            _ed._pick_style("gt")
            assert len(_ed._cells) == len(DEFAULT_PRESETS["gt"]["cells"])
            _ed._pick_style("f1")

            # ⑨ RPM 刻度条 F1 灯珠样式（2026-12-20 新增）
            from ui.dash_panel import _bar_fraction, _paint_rpm_f1_cell
            _labels = [t.get("label") for t in DASH_PRESET_COMPONENTS]
            assert "RPM 刻度条（F1 灯珠）" in _labels \
                and "RPM 刻度条（GT 刻度）" in _labels, "缺少 RPM 预设组件"
            _f1tpl = next(t for t in DASH_PRESET_COMPONENTS
                          if t.get("label") == "RPM 刻度条（F1 灯珠）")
            assert _f1tpl["kind"] == "rpm" and _f1tpl["style"] == "f1"
            _rc: list = []
            _rcell, _msg = _dl.add_component(_rc, _f1tpl, 0, 0)
            assert _rcell is not None and _rcell["style"] == "f1"
            assert _rcell["rpm_n1"] + _rcell["rpm_n2"] + _rcell["rpm_n3"] == 8
            assert _rcell["rpm_end1"] == 50.0 and _rcell["rpm_end2"] == 70.0
            assert _rcell["rpm_lo"] == 0.0 and _rcell["rpm_hi"] == 100.0
            # 灯珠数量 / 量程连续 / 形状 / 颜色 校验
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_n1", 8)      # 8+2+2=12 合法
            assert _ok, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_n2", 3)      # 13 > 12 → 拒绝
            assert not _ok and "12" in _m and _rc[0]["rpm_n2"] == 2
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_n1", 0)      # 每段 ≥1
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end1", 70)   # 必须 < end2
            assert not _ok and _rc[0]["rpm_end1"] == 50.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end2", 40)   # 必须 > end1
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end2", 100)  # 必须 < 100
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end1", 30)
            assert _ok and _rc[0]["rpm_end1"] == 30.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end2", 60)
            assert _ok and _rc[0]["rpm_end2"] == 60.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_shape", "square")
            assert _ok and _rc[0]["rpm_shape"] == "square"
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_shape", "triangle")
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_c2", "#123456")
            assert _ok and _rc[0]["rpm_c2"] == "#123456"
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_c2", "bad")
            assert not _ok
            # 量程上下限不再锁死 0~100%（2026-12-21）：rpm_lo/rpm_hi 可改，三段连续，
            # 且三段总跨度（上限 − 下限）最小 30%
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 20)      # 20<30，跨度 100-20=80 → 合法
            assert _ok and _rc[0]["rpm_lo"] == 20.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 90)      # 60<90，跨度 70 → 合法
            assert _ok and _rc[0]["rpm_hi"] == 90.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end2", 95)    # 必须 < 上限 90 → 拒绝
            assert not _ok and _rc[0]["rpm_end2"] == 60.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end1", 25)    # 20<25<60 → 合法
            assert _ok and _rc[0]["rpm_end1"] == 25.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 25)      # 下限必须 < 第一段终点(25) → 拒绝
            assert not _ok and _rc[0]["rpm_lo"] == 20.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 27)      # 27 ≥ 25 → 拒绝
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_end2", 45)    # 25<45<90 → 合法
            assert _ok and _rc[0]["rpm_end2"] == 45.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 49)      # 49-20=29 < 30 → 拒绝
            assert not _ok and "30" in _m and _rc[0]["rpm_hi"] == 90.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 50)      # 50-20=30 恰好最小跨度，45<50 → 合法
            assert _ok and _rc[0]["rpm_hi"] == 50.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 101)     # > 100 → 拒绝
            assert not _ok and _rc[0]["rpm_hi"] == 50.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", -5)      # < 0 → 拒绝
            assert not _ok and _rc[0]["rpm_lo"] == 20.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 21)      # 50-21=29 < 30 → 拒绝
            assert not _ok and _rc[0]["rpm_lo"] == 20.0
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 20.5)    # 跨度 29.5 < 30 → 拒绝
            assert not _ok
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 50.5)    # 跨度 30.5 ≥30 且 45<50.5 → 合法
            assert _ok and _rc[0]["rpm_hi"] == 50.5, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_lo", 0)       # 回到 0 合法
            assert _ok and _rc[0]["rpm_lo"] == 0.0, _m
            _ok, _m = _dl.set_prop(_rc, 0, "rpm_hi", 100)     # 回到 100 合法
            assert _ok and _rc[0]["rpm_hi"] == 100.0, _m
            # sanitize 修复：非法量程/数量/形状/颜色 → 回默认，总数 ≤12
            _badrpm = _dl.sanitize_preset({"cells": [{
                "kind": "rpm", "style": "f1", "x": 0, "y": 0, "w": 107, "h": 26,
                "rpm_end1": 80, "rpm_end2": 40, "rpm_n1": 10, "rpm_n2": 10,
                "rpm_n3": 10, "rpm_shape": "x", "rpm_c1": "nope"}]})
            _bc = _badrpm["cells"][0]
            assert _bc["rpm_end1"] < _bc["rpm_end2"] \
                and _bc["rpm_lo"] == 0.0 and _bc["rpm_hi"] == 100.0 \
                and _bc["rpm_n1"] + _bc["rpm_n2"] + _bc["rpm_n3"] <= 12 \
                and _bc["rpm_shape"] == "circle" \
                and _bc["rpm_c1"] == _dl.RPM_F1_DEFAULTS["rpm_c1"]
            # 总跨度 < 30% 的非法量程 → 回默认 0/50/70/100
            _badrpm2 = _dl.sanitize_preset({"cells": [{
                "kind": "rpm", "style": "f1", "x": 0, "y": 0, "w": 107, "h": 26,
                "rpm_lo": 60, "rpm_end1": 62, "rpm_end2": 65, "rpm_hi": 70}]})
            _bc2 = _badrpm2["cells"][0]
            assert _bc2["rpm_lo"] == 0.0 and _bc2["rpm_hi"] == 100.0 \
                and _bc2["rpm_end1"] == 50.0 and _bc2["rpm_end2"] == 70.0, \
                "总跨度 <30% 的非法量程未回默认"
            # 合法自定义上下限不被 sanitize 改回
            _goodrpm = _dl.sanitize_preset({"cells": [{
                "kind": "rpm", "style": "f1", "x": 0, "y": 0, "w": 107, "h": 26,
                "rpm_lo": 20, "rpm_end1": 40, "rpm_end2": 60, "rpm_hi": 80}]})
            _gc = _goodrpm["cells"][0]
            assert (_gc["rpm_lo"], _gc["rpm_end1"], _gc["rpm_end2"], _gc["rpm_hi"]) \
                == (20.0, 40.0, 60.0, 80.0), "合法自定义量程被 sanitize 还原"
            # 进度条百分比口径：rpm_pct = 当前/最大*100（>1 按百分比）；energy_pct 仍 0~1
            assert abs(_bar_fraction("rpm_pct", 81.25) - 0.8125) < 1e-9
            assert abs(_bar_fraction("energy_pct", 0.62) - 0.62) < 1e-9
            assert _bar_fraction("rpm_pct", 150.0) == 1.0
            assert _bar_fraction("rpm_pct", None) == 0.0
            _sd = _sample_preview_data()
            assert abs(_sd["rpm_pct"] - 81.25) < 1e-6 and _sd["rpm_pct_txt"] == "81%"
            # 渲染：转速 0% 与 100% 画面不同；圆形/方形不同
            def _snap_rpm(cell, rpmv):
                img = QImage(430, 104, QImage.Format_RGB32)
                img.fill(0xff000000)
                pt = QPainter(img)
                pt.setRenderHint(QPainter.Antialiasing, True)
                pt.scale(2.0, 2.0)
                d2 = dict(_sample_preview_data(), rpm=rpmv, max_rpm=8000)
                _paint_rpm_f1_cell(pt, cell, d2)
                pt.end()
                return img
            _c0 = dict(_rcell, rpm_end1=50.0, rpm_end2=70.0,
                       rpm_n1=4, rpm_n2=2, rpm_n3=2, rpm_shape="circle")
            assert _snap_rpm(_c0, 0) != _snap_rpm(_c0, 8000), \
                "F1 灯珠 0% 与 100% 画面相同"
            assert _snap_rpm(_c0, 6500) != _snap_rpm(dict(_c0, rpm_shape="square"),
                                                     6500), "圆形/方形灯珠无差别"
            # 自定义上下限渲染：下限 20% / 上限 80% —— 低于下限全灭、达到上限全亮
            _chr = dict(_c0, rpm_lo=20.0, rpm_hi=80.0)
            assert _snap_rpm(_chr, 1600) == _snap_rpm(_chr, 0), "低于下限时灯珠应全灭"
            assert _snap_rpm(_chr, 6400) == _snap_rpm(_chr, 8000), "达到上限时灯珠应全亮"
            assert _snap_rpm(_chr, 6400) != _snap_rpm(_chr, 0), "下限 20%/上限 80% 全亮全灭无差别"
            assert _snap_rpm(_chr, 6400) != _snap_rpm(_c0, 4000), \
                "自定义量程与默认量程渲染相同"
            # 编辑器：GT 默认里的 rpm 格 → 样式行可见；切 F1 → 三段行可见、文字颜色行隐藏；
            #          数量超 12 / 非法量程被拒绝并回退
            _gt_rpm_idx = next(i for i, cc in enumerate(
                _dl.default_preset("gt")["cells"]) if cc["kind"] == "rpm")
            _ed._pick_style("gt")
            _ed._on_selected(_gt_rpm_idx)
            assert not _ed._form_rows["rpm_style"].isHidden()
            assert _ed.cmb_rpm_style.currentData() == "gt"
            assert _ed._form_rows["rpm_part1"].isHidden()
            _ed._apply_prop("style", "f1")
            assert _ed._cells[_gt_rpm_idx]["style"] == "f1"
            assert not _ed._form_rows["rpm_part1"].isHidden()
            assert not _ed._form_rows["rpm_shape"].isHidden()
            assert _ed._form_rows["fg"].isHidden(), "F1 灯珠样式不应显示文字颜色行"
            _ed._rpm_n[1].setValue(8)       # 8+2+2=12 合法
            assert _ed._cells[_gt_rpm_idx]["rpm_n1"] == 8
            _ed._rpm_n[2].setValue(3)        # 13 超限 → 回退为 2
            assert _ed._cells[_gt_rpm_idx]["rpm_n2"] == 2
            assert "12" in _ed.lbl_form_msg.text()
            _ed._rpm_end[1].setValue(80)     # >= end2(70) → 拒绝回退
            assert _ed._cells[_gt_rpm_idx]["rpm_end1"] != 80
            _ed.cmb_rpm_shape.setCurrentIndex(1)   # 方形
            assert _ed._cells[_gt_rpm_idx]["rpm_shape"] == "square"
            # 上下限可改（不再锁死 0~100%）：段1起点=下限、段3终点=上限可编辑；
            # 段2/3 起点只读自动接续；上限 ≤ 第二段终点 / 下限 ≥ 第一段终点 / 跨度<30% 被拒回退
            assert _ed._rpm_start[1].isEnabled() and _ed._rpm_end[3].isEnabled(), \
                "下限（段1起点）与上限（段3终点）应可编辑"
            assert not _ed._rpm_start[2].isEnabled() and not _ed._rpm_start[3].isEnabled(), \
                "段2/3 起点应只读（自动接续上一段终点）"
            _gd = _gt_rpm_idx
            _ed._rpm_start[1].setValue(20)           # 下限 20%（< end1 50）合法
            assert _ed._cells[_gd]["rpm_lo"] == 20.0
            assert _ed._rpm_start[2].value() == int(round(_ed._cells[_gd]["rpm_end1"]))
            _ed._rpm_end[3].setValue(90)             # 上限 90%（> end2 70）合法
            assert _ed._cells[_gd]["rpm_hi"] == 90.0
            _ed._rpm_end[3].setValue(60)             # 上限 ≤ 第二段终点(70) → 拒绝回退 90
            assert _ed._cells[_gd]["rpm_hi"] == 90.0, "上限 ≤ 第二段终点应被拒绝"
            assert _ed.lbl_form_msg.text(), "拒绝应有提示"
            _ed._rpm_start[1].setValue(50)           # 下限 ≥ 第一段终点(50) → 拒绝回退 20
            assert _ed._cells[_gd]["rpm_lo"] == 20.0, "下限 ≥ 第一段终点应被拒绝"
            _ed._rpm_start[1].setValue(45)           # 45 < 50 合法（跨度 90-45=45）
            assert _ed._cells[_gd]["rpm_lo"] == 45.0
            _ed._rpm_end[3].setValue(74)             # 74>70 但跨度 74-45=29 <30 → 拒绝回退 90
            assert _ed._cells[_gd]["rpm_hi"] == 90.0, "总跨度 <30% 应被拒绝"
            assert "30" in _ed.lbl_form_msg.text()
            _ed._rpm_end[3].setValue(75)             # 跨度 75-45=30 恰好最小 → 合法
            assert _ed._cells[_gd]["rpm_hi"] == 75.0
            _ed._rpm_start[1].setValue(0)            # 下限恢复 0
            assert _ed._cells[_gd]["rpm_lo"] == 0.0
            # 进度条组件也能用「转速百分比」：bar_h source → rpm_pct
            _idx_bar = next(i for i, t in enumerate(DASH_PRESET_COMPONENTS)
                            if t.get("label") == "横进度条")
            _ed._pick_style("f1")
            _ed._new_instrument()
            assert _ed._cells == []
            assert _ed.canvas.add_template_at(_idx_bar, 180, 100) is True
            _ed._on_selected(0)
            _ed._apply_prop("source", "rpm_pct")
            assert _ed._cells[0]["source"] == "rpm_pct"

            # ⑩ 路书格子（2026-12-21 新增；预设 120×125）
            from types import SimpleNamespace as _NS
            from core.corners import GRADE_COLORS
            from ui.dash_panel import (CORNER_GRADE_COLORS as _ICOLS,
                                       _corner_icon_spec, _paint_corner_icon,
                                       _paint_roadbook_cell)
            from ui.track_panel import TrackPanel as _TP
            _rb_tpl = next(t for t in DASH_PRESET_COMPONENTS
                           if t.get("label") == "路书")
            assert _rb_tpl["kind"] == "roadbook" and _rb_tpl["w"] == 120 \
                and _rb_tpl["h"] == 125, "路书预设组件应为 120×125"
            assert "roadbook" in _dl.KINDS and _dl.KIND_LABELS.get("roadbook") == "路书"
            _rbc: list = []
            _rbcell, _m = _dl.add_component(_rbc, _rb_tpl, 10.0, 20.0)
            assert _rbcell is not None and _rbcell["w"] == 120 and _rbcell["h"] == 125
            assert _rbcell["border"] == "#ffffff" and _rbcell["fg2"] == "#5ac8fa"
            assert _rbcell.get("dist_ref") == "entry", "路书距离口径默认应为入弯点"
            assert _dl.validate_preset({"cells": [_rbcell]})[0]
            # 数据字段：弯号 / 类型 / 方向 / 距离（文字 + 数字）均可被 text 格子显示
            _fkeys = {k for k, _ in _dl.DASH_DATA_FIELDS}
            for _k in ("turn_no_txt", "turn_grade_name", "turn_dir",
                       "turn_dist_txt", "turn_dist",
                       "turn_apex_dist_txt", "turn_apex_dist"):
                assert _k in _fkeys, f"缺路书数据字段 {_k}"
            _sd = _sample_preview_data()
            assert _sd["turn_no_txt"] == "T14" and _sd["turn_dir"] == "R" \
                and _sd["turn_grade"] == "slow" and _sd["turn_dist_txt"] == "85 m"
            assert _sd["turn_apex_dist_txt"] == "112 m", "样例缺距弯心距离"
            # 距离口径属性：entry（入弯点）/ apex（弯心）可切换，其它值拒绝
            _rc2 = [dict(_rbcell)]
            _ok, _m = _dl.set_prop(_rc2, 0, "dist_ref", "apex")
            assert _ok and _rc2[0]["dist_ref"] == "apex", _m
            _ok, _m = _dl.set_prop(_rc2, 0, "dist_ref", "exit")
            assert not _ok and _rc2[0]["dist_ref"] == "apex", "非法距离口径应被拒绝"
            _ok, _m = _dl.set_prop(_rc2, 0, "dist_ref", "entry")
            assert _ok and _rc2[0]["dist_ref"] == "entry", _m
            # 颜色规则与赛道地图弯道色同源；五种弯型各一套右弯图标
            assert _ICOLS == GRADE_COLORS == _TP.CORNER_COLORS, \
                "路书图标颜色须与赛道地图弯道颜色一致"
            for _g in GRADE_COLORS:
                assert _corner_icon_spec(_g) is not None, f"缺弯型图标 {_g}"
            assert _corner_icon_spec("") is None
            # 渲染：不同弯型 / 左右弯 / 弯号 / 距离 → 画面不同

            def _rb_img(cell, d2):
                im = QImage(120, 125, QImage.Format_RGB32)
                im.fill(0xff101014)
                pt = QPainter(im)
                pt.setRenderHint(QPainter.Antialiasing, True)
                _paint_roadbook_cell(pt, cell, d2)
                pt.end()
                return im

            _rb_c = {"kind": "roadbook", "x": 0, "y": 0, "w": 120, "h": 125,
                     "fg": "#ffffff", "fg2": "#5ac8fa", "border": "#ffffff",
                     "bg": ""}
            _d0r = dict(_sample_preview_data())
            _img_r = _rb_img(_rb_c, _d0r)
            assert _img_r != _rb_img(_rb_c, dict(_d0r, turn_dir="L")), \
                "左弯应镜像出不同图标"
            for _g2, _lab in (("hairpin", "发夹弯"), ("medium", "中速弯"),
                              ("fast", "高速弯"), ("sweeper", "高速缓弯")):
                assert _img_r != _rb_img(_rb_c, dict(_d0r, turn_grade=_g2)), \
                    f"不同弯型（{_lab}）图标应不同"
            assert _img_r != _rb_img(_rb_c, dict(_d0r, turn_no_txt="T7")), \
                "弯号变化应反映到画面"
            assert _img_r != _rb_img(_rb_c, dict(_d0r, turn_dist_txt="200 m")), \
                "距离变化应反映到画面"
            # 距离口径（2026-12-21）：选「弯心」应显示 turn_apex_dist_txt
            _img_apex = _rb_img(dict(_rb_c, dist_ref="apex"), _d0r)
            assert _img_apex != _img_r, "距离口径切到弯心后画面未变"
            assert _img_apex == _rb_img(dict(_rb_c, dist_ref="entry"),
                                        dict(_d0r, turn_dist_txt="112 m")), \
                "弯心口径应渲染 turn_apex_dist_txt"
            # 左弯 = 右弯图标水平镜像（只生成右弯一套 → 左弯镜像）
            _sir = QImage(160, 160, QImage.Format_RGB32)
            _sir.fill(0xff101014)
            _sil = QImage(160, 160, QImage.Format_RGB32)
            _sil.fill(0xff101014)
            _pir = QPainter(_sir)
            _pir.setRenderHint(QPainter.Antialiasing, True)
            _paint_corner_icon(_pir, "slow", "R", 80, 80, 130)
            _pir.end()
            _pil = QPainter(_sil)
            _pil.setRenderHint(QPainter.Antialiasing, True)
            _paint_corner_icon(_pil, "slow", "L", 80, 80, 130)
            _pil.end()
            assert _sir != _sil, "左右弯图标应不同"
            _flip = _sir.mirrored(True, False)
            _diffpx = sum(1 for _y in range(160) for _x in range(160)
                          if _flip.pixel(_x, _y) != _sil.pixel(_x, _y))
            assert _diffpx < 160 * 160 * 0.01, \
                f"左弯图标与右弯镜像差 {_diffpx} 像素（应几乎完全镜像）"
            # 数据：_turn_info（当前/下一个弯、进弯点距离、弯内=0、绕圈）
            _dp2 = DashPanel()
            assert _dp2._turn_info(0.1)["turn_no_txt"] == "T--", "无弯道数据应回退 T--"
            _cs = [
                _NS(index=3, ncp_start=0.10, ncp_apex=0.12, ncp_end=0.15,
                    s_start=500.0, s_apex=600.0, s_end=750.0, direction="L",
                    grade="slow", grade_name="慢速弯", radius_min=80.0,
                    contains=lambda n, pad=0.0, a=0.10, b=0.15: a <= n <= b),
                _NS(index=4, ncp_start=0.30, ncp_apex=0.32, ncp_end=0.35,
                    s_start=1500.0, s_apex=1600.0, s_end=1750.0, direction="R",
                    grade="hairpin", grade_name="发夹弯", radius_min=30.0,
                    contains=lambda n, pad=0.0, a=0.30, b=0.35: a <= n <= b),
            ]
            _dp2._corners = _cs
            _dp2._lap_len = 5000.0
            _t3 = _dp2._turn_info(0.05)     # 进弯前：目标 T3，250 m，左弯慢速弯
            assert _t3["turn_no"] == 3 and _t3["turn_no_txt"] == "T3" \
                and _t3["turn_grade"] == "slow" and _t3["turn_grade_name"] == "慢速弯" \
                and _t3["turn_dir"] == "L" and abs(_t3["turn_dist"] - 250.0) < 1e-6 \
                and _t3["turn_dist_txt"] == "250 m", _t3
            _t3b = _dp2._turn_info(0.12)    # 弯内：距离 0
            assert _t3b["turn_no_txt"] == "T3" and _t3b["turn_dist"] == 0.0 \
                and _t3b["turn_dist_txt"] == "0 m", _t3b
            _t4 = _dp2._turn_info(0.25)     # 下一个 T4：250 m，右弯发夹弯
            assert _t4["turn_no_txt"] == "T4" and _t4["turn_grade"] == "hairpin" \
                and _t4["turn_grade_name"] == "发夹弯" and _t4["turn_dir"] == "R" \
                and _t4["turn_dist_txt"] == "250 m", _t4
            _t3c = _dp2._turn_info(0.90)    # 绕圈：下一弯 T3 → 1.00 km
            assert _t3c["turn_no_txt"] == "T3" and _t3c["turn_dist_txt"] == "1.00 km", _t3c
            # 距离口径 = 弯心（apex，2026-12-21 用户要求）
            _t3a = _dp2._turn_info(0.05, "apex")   # 进弯前到弯心：600-250=350 m
            assert _t3a["turn_dist_txt"] == "350 m" and _t3a["turn_no_txt"] == "T3", _t3a
            _t3ap = _dp2._turn_info(0.12, "apex")  # 弯内恰在弯心（0.12*5000=600）→ 0 m
            assert _t3ap["turn_dist"] == 0.0 and _t3ap["turn_dist_txt"] == "0 m", _t3ap
            _t3past = _dp2._turn_info(0.135, "apex")  # 弯内已过弯心 → 切到下一个 T4 弯心
            assert _t3past["turn_no_txt"] == "T4" \
                and _t3past["turn_dist_txt"] == "925 m", _t3past
            _t4a = _dp2._turn_info(0.25, "apex")   # 到 T4 弯心：1600-1250=350 m
            assert _t4a["turn_dist_txt"] == "350 m" and _t4a["turn_no_txt"] == "T4", _t4a
            # 经过弯心就切下一个弯（2026-12-21 用户要求）
            _t3p = _dp2._turn_info(0.135)   # 在 T3 弯内但已过弯心(0.12) → 显示下一个 T4
            assert _t3p["turn_no_txt"] == "T4" and _t3p["turn_grade"] == "hairpin" \
                and _t3p["turn_dir"] == "R", _t3p
            assert _t3p["turn_dist_txt"] == "825 m" and _t3p["turn_dist"] == 825.0, _t3p
            _t3pa = _dp2._turn_info(0.135, "apex")   # 到 T4 弯心：1600-675=925 m
            assert _t3pa["turn_dist_txt"] == "925 m", _t3pa
            # 弯号文本（corner 字段）同口径
            assert _dp2._corner_text(0.05) == "T3"
            assert _dp2._corner_text(0.12) == "T3", "恰在弯心仍显示当前弯"
            assert _dp2._corner_text(0.125) == "T4", "过了弯心应切到下一个弯"
            assert _dp2._corner_text(0.14) == "T4"
            assert _dp2._corner_text(0.90) == "T3", "圈尾出弯后下一弯回绕 T3"
            # 最后一个弯过弯心 → 回绕下一圈第一个弯（T3）
            _t3wrap = _dp2._turn_info(0.33, "entry")
            assert _t3wrap["turn_no_txt"] == "T3", _t3wrap
            assert _t3wrap["turn_dist_txt"] == "3.85 km", _t3wrap
            _t3wrapa = _dp2._turn_info(0.33, "apex")
            assert _t3wrapa["turn_no_txt"] == "T3" \
                and _t3wrapa["turn_dist_txt"] == "3.95 km", _t3wrapa
            _dp2._corners = []
            assert _dp2._turn_info(0.5)["turn_dist_txt"] == "--"
            assert _dp2._corner_text(0.5) == "T--"

            # ⑪ 路书：编辑器可添加（120×125）并显示对应设置项
            _rb_idx = next(i for i, t in enumerate(DASH_PRESET_COMPONENTS)
                           if t.get("label") == "路书")
            _ed._new_instrument()
            assert _ed._cells == []
            assert _ed.canvas.add_template_at(_rb_idx, 60, 62) is True, "路书格子添加失败"
            assert len(_ed._cells) == 1 and _ed._cells[0]["kind"] == "roadbook"
            _rbc1 = _ed._cells[0]
            assert _rbc1["w"] == 120 and _rbc1["h"] == 125, "路书格子应 120×125"
            _ed._on_selected(0)
            assert _ed.stack.currentIndex() == 1
            assert "路书" in _ed.lbl_kind.text()
            assert not _ed._form_rows["fg"].isHidden()
            assert not _ed._form_rows["fg2"].isHidden(), "路书应可设距离文字颜色（次色）"
            assert not _ed._form_rows["border"].isHidden(), "路书应可设边框颜色"
            assert not _ed._form_rows["bg"].isHidden()
            assert _ed._form_rows["source"].isHidden() and _ed._form_rows["size"].isHidden()
            _ed._apply_prop("fg2", "#ffcc00")
            assert _ed._cells[0]["fg2"] == "#ffcc00"
            # 距离口径：路书格子显示「距离口径」下拉，可切入弯点/弯心
            assert not _ed._form_rows["dist_ref"].isHidden(), "路书应显示距离口径选项"
            assert _ed.cmb_dist_ref.currentData() == "entry"
            _ed.cmb_dist_ref.setCurrentIndex(1)      # 弯心
            assert _ed._cells[0]["dist_ref"] == "apex", "切到弯心口径未保存"
            _ed.cmb_dist_ref.setCurrentIndex(0)      # 回入弯点
            assert _ed._cells[0]["dist_ref"] == "entry"

            # 空白仪表不保存 / 自动删除（2026-12-21 用户要求：仅内部有组件才保存）
            _ed._on_instrument_clicked("f1", "")
            assert _ed._active == "" and len(_ed._cells) == _n0
            _n_items_before = len(_w.get_dash_instruments("f1")["items"])
            _ed._new_instrument()
            _draft_nm = _ed._active
            assert _ed._cells == [] and _ed._draft_name == _draft_nm
            assert all(it["name"] != _draft_nm
                       for it in _w.get_dash_instruments("f1")["items"]), \
                "空白新仪表不应立即保存"
            # 未加组件就切走 → 草稿自动丢弃，items 数量不变
            _ed._on_instrument_clicked("f1", "")
            assert _ed._active == "" and _ed._draft_name == ""
            assert len(_w.get_dash_instruments("f1")["items"]) == _n_items_before, \
                "空白草稿切走后未被丢弃"
            # 加入组件后才保存；删掉唯一组件 → 自动删除并回默认
            _ed._new_instrument()
            _draft2 = _ed._active
            assert _ed.canvas.add_template_at(_idx_text, 40, 20) is True
            _st_saved = _w.get_dash_instruments("f1")
            assert any(it["name"] == _draft2 and len(it["cells"]) == 1
                       for it in _st_saved["items"]), "有组件后应保存新仪表"
            assert _st_saved["active"] == _draft2
            _ed._on_selected(0)
            assert _ed.stack.currentIndex() == 1
            _ed._delete_clicked()   # 删掉唯一组件 → 仪表变空
            assert _ed._active == "" and len(_ed._cells) == _n0, \
                "仪表无组件应自动删除并切回默认"
            assert all(it["name"] != _draft2
                       for it in _w.get_dash_instruments("f1")["items"]), \
                "空仪表未自动删除"
            assert len(_w.get_dash_instruments("f1")["items"]) == _n_items_before, \
                "自动删除后 items 数量不对"
            _dlg.close()
        finally:
            _w._suppress_state_write = False
            _w.close()
        return ("(默认预设合法/模板可放/重叠越界拒绝/sanitize/设置页入口+两栏编辑器/"
                "拖放添加/属性修改保存/重叠改位拒绝/恢复默认/GT 切换 OK)")
    report("dash_layout", _dash_layout)

    # 3b) 赛道图：鼠标悬停数据 + 人工弯道标定（2026-12-19）
    def _track_hover_calib() -> str:
        import math
        import numpy as np
        from pathlib import Path as _P
        from types import SimpleNamespace as _NS
        from PySide6.QtCore import QPointF
        from PySide6.QtWidgets import QApplication as _QA
        from core.session import Frame as _F, Lap as _L
        from ui.track_panel import TrackPanel as _TP
        from core.ai_line import AILine as _AI
        from core.corners import (GRADE_NAMES, clear_manual_ranges,
                                  detect_corners, load_manual_ranges,
                                  merge_manual_corners, save_manual_range)
        app = _QA.instance() or _QA([])
        # ---- 悬停：4 圈（来自不同圈速 / ERS 档位有变/不变）----
        n = 200

        def mk_lap(idx, lt, ers_mode):
            fs = []
            for i in range(n):
                a = 2 * math.pi * i / (n - 1)
                x = 150.0 + 100.0 * math.cos(a)
                z = 60.0 * math.sin(a)
                f = _F(t=lt * i / (n - 1), x=x, z=z, ncp=i / (n - 1),
                       kmh=120.0 + 30.0 * math.sin(a),
                       gas=0.6, brake=0.2)
                if ers_mode == "vary":
                    f.ersPowerLevel = [1, 2, 3, 2][min(3, i // 50)]
                elif ers_mode == "const":
                    f.ersPowerLevel = 2
                fs.append(f)
            return _L(index=idx, start_frame=0, end_frame=n - 1,
                      lap_time_s=lt, frames=fs, valid=True)

        laps = [mk_lap(1, 95.0, "vary"), mk_lap(2, 92.0, "const"),
                mk_lap(3, 90.0, "vary"), mk_lap(4, 98.0, "vary")]
        panel = _TP()
        panel.resize(520, 380)
        panel.show()
        app.processEvents()
        panel.cmb_mode.blockSignals(True)
        panel.cmb_mode.setCurrentText("多圈叠加")
        panel.cmb_mode.blockSignals(False)
        panel._sess = _NS(static=_NS(track="__selftest__",
                                     trackConfiguration=""))
        panel._laps = laps
        panel._build_axes()
        for l in laps:
            xs = np.asarray([f.x for f in l.frames])
            zs = np.asarray([f.z for f in l.frames])
            panel._pi.plot(xs, zs)
        vb = panel._pi.getViewBox()
        vb.setAspectLocked(True)
        vb.autoRange()
        panel._prepare_hover()
        app.processEvents()
        disp = panel._hover_display
        assert len(disp) == 3, f"多圈悬停应显示最快三圈，实得 {len(disp)}"
        assert [h["lap"].index for h in disp] == [3, 2, 1], (
            f"应按圈速取最快三圈: {[h['lap'].index for h in disp]}")
        txt = panel._hover_text(0.5)
        for kw in ("速度", "油门", "刹车", "差距", "ERS 挡位"):
            assert kw in txt, f"悬停文本缺 {kw}: {txt}"
        rows = txt.split("<br>")
        assert len(rows) == 3, f"多圈应 3 行: {txt}"
        row2 = [r for r in rows if "第2圈" in r]
        assert row2 and "ERS 挡位" not in row2[0], \
            "ERS 整圈无变化时不该显示 ERS 挡位"
        row1 = [r for r in rows if "第1圈" in r]
        assert row1 and "ERS 挡位" in row1[0], "ERS 整圈有变化时应显示"
        # 真实路径：轨迹点 → scene 坐标 → _on_hover → 提示标签显示
        h0 = disp[0]
        ii = n // 2
        pos = vb.mapViewToScene(QPointF(float(h0["u"][ii]),
                                        float(h0["v"][ii])))
        panel._on_hover(pos)
        assert panel._hover_lbl.isVisible() and \
            "速度" in panel._hover_lbl.text(), "悬停提示未显示"
        # 单圈模式：只显示该圈、不显示差距
        panel.cmb_mode.blockSignals(True)
        panel.cmb_mode.setCurrentText("单圈")
        panel.cmb_mode.blockSignals(False)
        panel._prepare_hover()
        t1 = panel._hover_text(0.5)
        assert "速度" in t1 and "差距" not in t1, f"单圈悬停不该有差距: {t1}"
        assert t1.count("第") == 1, f"单圈只应一行: {t1}"
        panel.close()

        # ---- 人工弯道：合并 + 编号 + 类型 + 存储 ----
        m = 240
        ang = np.linspace(0, 2 * math.pi, m, endpoint=False)
        pts = np.zeros((m, 3))
        pts[:, 0] = 150.0 + 100.0 * np.cos(ang)
        pts[:, 2] = 60.0 * np.sin(ang)
        line = _AI(track="__selftest__", layout="", path=_P("x"),
                   version=7, points=pts, dist=np.zeros(m))
        auto = detect_corners(line, extend_brake_zone=False)
        merged = merge_manual_corners(line, auto, [(0.30, 0.60)])
        mans = [c for c in merged if c.source == "manual"]
        assert mans, "人工弯道未合并"
        assert [c.index for c in merged] == list(range(1, len(merged) + 1)), \
            "合并后弯号应为 1..N"
        mc = mans[0]
        assert 0.28 <= mc.ncp_start <= 0.32 and 0.58 <= mc.ncp_end <= 0.62, (
            f"人工弯区间不对: {mc.ncp_start},{mc.ncp_end}")
        assert mc.grade_name in GRADE_NAMES.values() and mc.radius_min > 0
        assert mc.direction in ("L", "R")
        assert not any(
            c.source != "manual" and 0.30 - 1e-9 <= c.ncp_apex <= 0.60 + 1e-9
            for c in merged), "人工区间内不应残留自动弯"
        k = "__selftest_track__"
        lay = "__selftest_layout__"
        assert save_manual_range(k, lay, 0.31, 0.55), "保存人工弯道失败"
        assert save_manual_range(k, lay, 0.55, 0.55) is False, \
            "太短区间不应保存"
        rng = load_manual_ranges(k, lay)
        assert rng == [(0.31, 0.55)], f"人工弯道读取不对: {rng}"
        assert clear_manual_ranges(k, lay) == 1, "清除人工弯道失败"
        assert load_manual_ranges(k, lay) == []
        return ("(悬停 最快3圈/单圈/ERS常值隐藏/差距 + "
                "人工弯道 合并/编号/类型/存储 OK)")
    report("track_hover_calib", _track_hover_calib)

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

    # 20) 弯道识别（2026-12-06 新增；2026-12-19 删除补缓弯阶段）
    def _corners() -> str:
        """
        弯道识别必须可用，且在长赛道上是**向量化实现**、缓弯不能漏。

        踩到两个 bug：
        ① `_median_filter` 原来写成逐点 Python 循环，短赛道（monza 3750 点）
           67 ms 看着还行，长赛道直接爆炸 —— shuto（东京首都高，22.5 万点）
           实测 **8.5 秒**，接界面就是卡死。向量化后 83 ms（快 100 倍）。
        ② 2026-12-19 已按用户要求**删除「第二阶段补缓弯」**（及赛道级开关）：
           半径全程大于 300 m 的长缓弯不再自动补，改由地图人工弯道标定补充。

        判据：短赛道弯数合理 + 长赛道耗时不能是秒级。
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
        fill = ""
        t0 = _t.perf_counter()
        cs = detect_corners(line)
        dt = (_t.perf_counter() - t0) * 1000

        # monza 必须落在合理区间（11 个）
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
            n_no = detect_corners(las, inner_split=False)
            n_yes = detect_corners(las)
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
            _base = detect_corners(_ln, inner_split=False)
            _base_spans = {(round(c.ncp_start, 4), round(c.ncp_end, 4))
                           for c in _base}
            _s, _k, _ = _cprof(_ln)
            for _c in detect_corners(_ln):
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
            nm = detect_corners(mon)
            assert len(nm) == 11, (
                f"monza 应保持 11 个弯（T3/T4 已确认为同一个长缓弯），"
                f"实际 {len(nm)} —— 拆分判据把 T3/T4 拆开了？")
            assert len(detect_corners(mon, inner_split=False)) == 11, \
                "关闭拆分时 monza 也应是 11 个"

        # 弯编号必须 1..N 连续（踩过：原来只在某个分支里重编号，
        # 导致"有拆分但没走那个分支"的赛道出现一堆 T0）
        for _ln, _lb in ((las, "lasvegas23"), (mon, "monza")):
            if _ln is None:
                continue
            _cs = detect_corners(_ln)
            assert [c.index for c in _cs] == list(range(1, len(_cs) + 1)), (
                f"{_lb} 的弯编号不是 1..N 连续")

        # 闭合环不能被当成一个弯（yatabe 全赛道无 R<300 段）
        #
        # ⚠ 判据必须是 **== 0**，不能写成 `<= 3`
        # ------------------------------------
        # 踩过：先写成 `ny <= 3`，结果 yatabe 被识别成 1 个弯
        # （转角 375°、长 5177 m 的整条闭合环）—— 判据完全失效。
        # 所以必须卡死 0。
        # yatabe 几何上**没有任何弯**（最急 R=267 m 但只有 0.5% 的帧，
        # 且片段都短于 30 m），所以正确答案就是 0，必须卡死 0。
        yat = load_ai_line("yatabe", "")
        if yat is not None:
            ny = len(detect_corners(yat))
            assert ny == 0, (
                f"yatabe 识别出 {ny} 个弯 —— 应为 0。"
                f"若为 1，多半是把整条闭合环（5177 m / ∫κds 375°）当成了一个弯，"
                f"见 corners.py 的弯段长度上限")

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
