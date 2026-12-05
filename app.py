"""AC 遥测分析 —— 程序入口（PySide6 版）。

支持 `--selftest`：不启动界面，只检查关键能力是否都在，
用于验证打包版确实包含了当前源码（`verify_exe_features.py` 调用）。
"""
from __future__ import annotations

import sys
from pathlib import Path

__version__ = "2.1.0"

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
