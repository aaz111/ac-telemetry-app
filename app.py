"""AC 遥测分析 —— 程序入口（PySide6 版）。

支持 `--selftest`：不启动界面，只检查关键能力是否都在，
用于验证打包版确实包含了当前源码（`verify_exe_features.py` 调用）。
"""
from __future__ import annotations

import sys
from pathlib import Path

__version__ = "1.0.1"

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
    bad = 0

    def report(name: str, fn) -> None:
        nonlocal bad
        try:
            msg = fn()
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

    print()
    print(f"SELFTEST 总计：{'全部通过' if bad == 0 else f'{bad} 项失败'}")
    return 0 if bad == 0 else 1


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
