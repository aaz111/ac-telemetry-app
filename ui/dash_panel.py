"""
实时「仪表模式」：按参考图（C:\\Users\\a1053\\Pictures\\仪表\\）复刻的
F1 风格 HUD 仪表（2026-12-18 新增）。

三态
----
- off     未连接：黑底红字 "Not Connected / to Game"
- loading 连接后过渡页：TRACK / <赛道> / CAR / <车辆>
- main    主仪表

布局（设计坐标 359×239，按控件尺寸等比缩放居中）
------------------------------------------------
顶栏三格：时速 / 当前圈计时 / 与历史最快圈的差距（+红 -绿）
左蓝条 = 单圈可用电量（燃油 fuel/maxFuel 百分比）
右绿条 = 电池电量（ersCharge）
左边三格：当前弯道（T 号）/ 当前圈号（N LAP）/ 能量回收（RC）
右边三格：刹车比（BB）/ ERS 挡位 / 引擎制动 EB（engine brake）
中间：挡位表（N 1..8，当前挡位绿色对准）、当前挡位大字、DRS 字样、
      四轮胎温（白）/ 胎压（蓝）
底部两栏：上 mini sector / 下 sector（颜色规则同回放：紫快 / 黄慢 / 绿平 / 灰无基准）

数据来源
--------
- Frame：速度、挡位、胎温胎压、ersCharge、ncp、sector/lastSectorMs
- LiveSession.extra（core/live.py 采样线程写入）：brakeBias、drs、
  engineBrake、fuel/maxFuel、iCurrentTime、ersRecoveryLevel/ersPowerLevel
- 弯道：core.corners.corners_for_session(live)（需要该赛道 AI 线）
- 历史最快圈：records.best_file_for(session_key) 单圈文件；没有就退到
  本次 live.best_lap()

已知数据限制（如实说明，不造假）
--------------------------------
- AC 没有「单圈可用电量」这个独立字段，这里用 燃油/最大燃油 百分比 代替
- AC 没有「引擎模式」独立字段，这里用 engineBrake（引擎制动档位）显示
- RC 由 ersRecoveryLevel × 10 显示为百分比（实测档位 0~10）
- 参数变化（BB/RC/ERS/EB）时短暂全屏显示对应大数字 1 秒（参考 bb/rc/mode/ers 图）
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from ui.common import gear_text
from ui.theme import C
from core.car_data import assist_level_rank, car_gear_count, car_max_kj_per_lap

# 仪表的固定配色（参考图是黑底，主题切换不改它）
W, H = 359.0, 239.0
COL_WHITE = QColor(255, 255, 255)
COL_GREEN = QColor(0, 255, 0)
COL_GREEN_DIM = QColor(0, 170, 0)
COL_RED = QColor(255, 40, 40)
COL_YELLOW = QColor(255, 210, 0)
COL_BLUE = QColor(0, 170, 255)
COL_BAR_BLUE = QColor(0, 150, 230)
COL_BAR_GREEN = QColor(0, 220, 0)
COL_DIM = QColor(60, 60, 60)
# 分段条颜色（与回放 SectorBar/MiniSectorBar 同口径：紫快/绿平/黄慢/灰无基准）
COL_FAST = QColor("#bf5af2")
COL_FLAT = QColor("#30d158")
COL_SLOW = QColor("#ffd60a")
COL_NEUTRAL = QColor("#48484a")
COL_PIT = QColor("#64d2ff")

# GT 风格配色（参考图二：黑底 + 深灰圆角卡片 + 高亮彩色卡片）
COL_GT_CARD = QColor(52, 54, 60)
COL_GT_TITLE = QColor(225, 225, 232)
COL_GT_LINE = QColor(140, 140, 148)
COL_GT_LIGHT = QColor(232, 232, 240)
COL_GT_DARK = QColor(28, 28, 34)
COL_GT_AMBER = QColor(238, 160, 12)
COL_GT_BLUE = QColor(72, 152, 208)
COL_GT_RED = QColor(205, 52, 52)

FONT = "Bahnschrift"

LOADING_SECONDS = 1.6
PARAM_DISPLAY_SECONDS = 1.0


# ---------------------------------------------------------------- 渲染辅助
def _text(p: QPainter, rect, text: str, color: QColor, size: float,
          bold: bool = False, align=Qt.AlignCenter) -> None:
    f = QFont(FONT)
    f.setPixelSize(max(1, int(round(size))))
    f.setBold(bold)
    p.setFont(f)
    p.setPen(color)
    p.drawText(QRectF(*rect), align, str(text))


def _line(p: QPainter, x0, y0, x1, y1, color=COL_WHITE, width=1.0):
    p.setPen(QPen(color, width))
    p.drawLine(int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))


def _rect(p: QPainter, x, y, w, h, color, outline=False, width=1.0, radius=0.0):
    p.setPen(QPen(color, width) if outline else Qt.NoPen)
    p.setBrush(Qt.NoBrush if outline else color)
    if radius > 0 and not outline:
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)
    else:
        p.drawRect(QRectF(x, y, w, h))


def _fmt_gap(gap: float | None) -> str:
    if gap is None:
        return "--"
    return f"{gap:+.3f}"


def gap_color(gap: float | None) -> QColor:
    """差距配色：正（比历史慢）= 红，负（比历史快）= 绿。"""
    return COL_RED if (gap is not None and gap > 0) else COL_GREEN


def _color_for_delta(delta: float | None) -> QColor:
    """分段差值 → 颜色（负=更快紫，正=更慢黄，接近 0 绿，无基准灰）。"""
    if delta is None:
        return COL_NEUTRAL
    if delta < -0.0005:
        return COL_FAST
    if delta > 0.0005:
        return COL_SLOW
    return COL_FLAT


def gt_level_color(v) -> QColor:
    """GT 仪表 TC/ABS 卡片底色：不为零=蓝，为零（或缺失）=红（2026-12-18 要求）。"""
    try:
        nonzero = v is not None and abs(float(v)) > 1e-6
    except (TypeError, ValueError):
        nonzero = False
    return COL_GT_BLUE if nonzero else COL_GT_RED


def gt_level_text(v) -> str:
    """GT 仪表 TC/ABS 卡片文本：显示**档位**（整数，如 0/1/2），不再显示 0.12 这类数值。"""
    if v is None:
        return "--"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "--"
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.1f}"


def _gt_card(p: QPainter, x, y, w, h, title: str, value: str, *,
             bg=COL_GT_CARD, fg=COL_WHITE, title_fg=COL_GT_TITLE,
             value_size: float = 14, title_size: float = 8,
             title_h: float = 14.0) -> None:
    """GT 风格圆角卡片：标题条 + 分隔线 + 大数值。"""
    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
    if title:
        _text(p, (x, y + 1, w, title_h), title, title_fg, title_size)
        _line(p, x + 3, y + title_h + 1, x + w - 3, y + title_h + 1,
              title_fg, 0.8)
        _text(p, (x, y + title_h + 2, w, h - title_h - 4), value, fg,
              value_size)
    else:
        _text(p, (x, y, w, h), value, fg, value_size)


def _sample_preview_data() -> dict:
    """预览图（仪表选项栏）用的静态样例数据。"""
    return {
        "speed": "213", "time": "1:42.123", "gap": -0.123,
        "lap": 2, "corner": "T14", "bb": "54.5", "rc": "50",
        "ers": "6", "mode": "1", "drs": True,
        "energy_pct": 0.62, "batt_pct": 0.78,
        "gear": 6, "gear_txt": "6", "gear_count": 8,
        "temps": ["90", "90", "90", "90"],
        "press": ["23", "23", "23", "23"],
        "press_f": [23.0, 23.0, 23.0, 23.0],
        "rpm": 6500, "max_rpm": 8000,
        "tc": 2, "abs": 2,
        "fastest_txt": "1:33.983", "predicted_txt": "1:33.860",
        "fastest_s": 93.983, "predicted_s": 93.86,
    }


def preview_pixmap(style: str = "f1", width: int = 140) -> QPixmap:
    """生成某风格的静态样例预览图（仪表选项栏显示「名字+预览图」用）。"""
    height = max(1, int(round(width * H / W)))
    pm = QPixmap(width, height)
    pm.fill(QColor(0, 0, 0))
    w = DashPanel()
    w._style = style if style in ("f1", "gt") else "f1"
    w._data = _sample_preview_data()
    cols = [COL_FAST, COL_FAST, COL_FLAT, COL_SLOW, COL_FAST,
            COL_FAST, COL_SLOW, COL_FAST]
    w._mini_colors = [(i / 25.0, (i + 1) / 25.0, cols[i % len(cols)])
                      for i in range(25)]
    w._sector_colors = [(0.0, 1 / 3, COL_FAST), (1 / 3, 2 / 3, COL_FAST),
                        (2 / 3, 1.0, COL_SLOW)]
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(width / W, width / W)
    w._paint_main(p)
    p.end()
    return pm


class DashPanel(QWidget):
    """实时仪表控件（自绘）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(359, 239)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

        self._live = None
        self._state = "off"            # off | loading | main
        self._style = "f1"             # 仪表风格：f1 | gt
        self._loading_until = 0.0
        self._data: dict = {}
        self._prev_params: dict = {}
        self._overlay: tuple[str, str, float] | None = None

        # 参照圈（历史最快）
        self._ref_lap = None
        self._ref_resampled = None     # interp_at_progress 的结果 dict
        self._ref_mini = None          # [(lo, hi, duration)] 25 段
        self._hist_sectors: list[float] = []
        self._corners = None

        # 当前圈分段状态
        self._prev_sector = None
        self._prev_cl = None
        self._sec_times: dict[int, float] = {}
        self._mini_colors: list[tuple[float, float, QColor]] = []
        self._sector_colors: list[tuple[float, float, QColor]] = []
        # 车辆配置（2026-12-18 加：按实际挡位数 / MAX_KJ_PER_LAP 计可用电量）
        self._gear_count: int | None = None
        self._gear_seen = 0
        self._ers_quota_kj: float | None = None
        self._record_sectors: list[float] = []
        self._track = ""
        self._ref_try_t = 0.0

    # ------------------------------------------------------------ 状态机
    def on_connected(self, live) -> None:
        """连接游戏：先显示 loading 页，LOADING_SECONDS 后切主界面。"""
        self._live = live
        self._state = "loading"
        self._loading_until = time.monotonic() + LOADING_SECONDS
        self._data = {}
        self._overlay = None
        self._prev_params = {}
        self._reset_refs()
        self._prev_sector = None
        self._prev_cl = None
        self._sec_times = {}
        self._mini_colors = []
        self._sector_colors = []
        self.update()

    def set_style(self, style: str) -> None:
        """切换仪表风格（f1 / gt）。主窗口的选项栏和悬浮窗同步调用。"""
        style = style if style in ("f1", "gt") else "f1"
        if style == self._style:
            return
        self._style = style
        self.update()

    @property
    def style(self) -> str:
        return self._style

    def on_disconnected(self) -> None:
        self._live = None
        self._state = "off"
        self._data = {}
        self._overlay = None
        self._reset_refs()
        self.update()

    def _reset_refs(self):
        self._ref_lap = None
        self._ref_resampled = None
        self._ref_mini = None
        self._hist_sectors = []
        self._corners = None
        self._gear_count = None
        self._gear_seen = 0
        self._ers_quota_kj = None
        self._record_sectors = []
        self._track = ""
        self._ref_try_t = 0.0

    def _prepare(self) -> None:
        """loading 结束时调用：算弯道 + 读车辆配置 + 读历史最快参照圈。"""
        live = self._live
        if live is None:
            return
        # 弯道（AI 线，需要 AC 目录；找不到返回空列表）
        try:
            from core.corners import corners_for_session
            self._corners = corners_for_session(live)
        except Exception:
            self._corners = []

        st = getattr(live, "static", None)
        self._track = getattr(st, "track", "") or ""
        car = getattr(st, "carModel", "") or ""
        # 车辆 data 配置：实际挡位数 / 每圈可用 ERS 能量（kJ）
        # （2026-12-18 加：AC 共享内存没有这两个字段，只能读车辆文件）
        self._gear_count = car_gear_count(car)
        self._ers_quota_kj = car_max_kj_per_lap(car)
        self._load_history_ref(live)

    def _load_history_ref(self, live) -> None:
        """找历史最快圈的参照帧：records/best 单圈文件（找不到退回同键采集文件）。"""
        ref = None
        try:
            from core.records import (best_file_for, load_records,
                                      session_key, get_record)
            key0 = session_key(live)
            recs = load_records()
            key = key0 if key0 in recs else self._fuzzy_key(live, recs)
            if key is None:
                key = key0
            rec = get_record(recs, key)
            self._record_sectors = [float(v) for v in (rec.get("sectors") or [])]
            from core.session import load_session
            p = best_file_for(key)
            if p is not None and p.exists():
                s = load_session(p)
                cand = [l for l in s.laps if l.frames]
                if cand:
                    ref = cand[0]
            if ref is None and rec.get("file"):
                fp = Path(str(rec["file"]))
                if fp.exists():
                    s = load_session(fp)
                    cand = [l for l in s.laps if l.valid and l.frames]
                    target = float(rec.get("lap") or 0.0)
                    if cand and target > 0:
                        near = min(cand, key=lambda l: abs(l.lap_time_s - target))
                        if abs(near.lap_time_s - target) <= 0.5:
                            ref = near
        except Exception:
            ref = None
        if ref is not None and len(getattr(ref, "frames", [])) > 5:
            self._set_ref(ref, self._record_sectors or None)

    def _fuzzy_key(self, live, recs: dict) -> str | None:
        """
        记录键与当前 static 的赛道名可能有版本差异（如 `spa` 与
        `spa_f1_2026`），精确键找不到时按「同车型 + 同布局 + 赛道名
        互为前缀」找一条可用记录。
        """
        try:
            st = live.static
            car = (st.carModel or "").strip().lower()
            track = (st.track or "").strip().lower()
            cfg = (st.trackConfiguration or "").strip().lower()
            for k in recs:
                if "|" not in k:
                    continue
                name, c = k.rsplit("|", 1)
                if c.strip().lower() != car:
                    continue
                parts = name.split("/", 1)
                t = parts[0].strip().lower()
                lay = parts[1].strip().lower() if len(parts) > 1 else ""
                if lay != cfg:
                    continue
                if t == track or (t and track and
                                  (track.startswith(t) or t.startswith(track))):
                    return k
        except Exception:
            pass
        return None

    def _set_ref(self, lap, record_sectors=None, tail=None) -> None:
        """设置参照圈：重采样时间表 + 25 段 mini + 分段历史。"""
        try:
            from core.session import interp_at_progress
            d = interp_at_progress(lap, 600)
            if not d:
                return
            self._ref_lap = lap
            self._ref_resampled = d
            self._ref_mini = None
            try:
                from core.mini_sector import N_MINI, build
                ms = build(lap, N_MINI, track=self._track)
                if ms is not None:
                    self._ref_mini = [(s.ncp_lo, s.ncp_hi, s.duration)
                                      for s in ms.segments]
            except Exception:
                pass
            hist = [float(v) for v in (record_sectors or [])]
            if not hist or not any(v > 0 for v in hist):
                try:
                    # 有 tail（下一圈开头几帧）才能读到末段 S3 用时
                    from core.session import lap_sectors
                    sec = lap_sectors(lap, tail, self._track)
                    hist = [float(v) for v in (sec or [])]
                except Exception:
                    hist = []
            if hist and any(v > 0 for v in hist):
                self._hist_sectors = hist
        except Exception:
            pass

    def _refresh_ref(self, live, now: float) -> None:
        """
        每次 tick 抽查参照圈：没有历史记录 / 本次会话出现更快的完整圈时更新。

        ⚠ 为什么必须动态刷新（2026-12-18 用户实测：差距与 sector 不显示）
        -----------------------------------------------------------------
        旧实现只在 loading 结束时读一次历史记录；如果那门课/车还没有历史
        记录、或开采集时还没跑完一圈，_prepare 拿不到参照圈，之后就**永远
        是 None** —— 即使后来跑出完整圈也不显示差距/sector。现在每秒检查
        一次 live.best_lap()，出现就设成参照圈。
        """
        if now - self._ref_try_t < 1.0:
            return
        self._ref_try_t = now
        try:
            best = live.best_lap()
        except Exception:
            best = None
        if best is None or len(getattr(best, "frames", [])) < 5:
            return
        cur = self._ref_lap
        try:
            cur_t = float(cur.lap_time_s) if cur is not None else None
        except Exception:
            cur_t = None
        if cur_t is None or float(best.lap_time_s) < cur_t - 1e-3:
            tail = None
            try:
                laps = list(getattr(live, "laps", None) or [])
                for i, l in enumerate(laps):
                    if l is best:
                        if i + 1 < len(laps):
                            tail = laps[i + 1].frames[:8]
                        else:
                            cp = live.current_lap_partial()
                            tail = cp.frames[:8] if cp is not None else None
                        break
            except Exception:
                tail = None
            self._set_ref(best, self._record_sectors or None, tail)

    # ------------------------------------------------------------ 每帧刷新
    def tick(self, live) -> None:
        """GUI 定时器每 100ms 调用一次。"""
        if live is None:
            return
        now = time.monotonic()
        if self._state == "loading" and now >= self._loading_until:
            self._prepare()
            self._state = "main"
        if self._state == "main":
            self._refresh_ref(live, now)
        self._collect(live, now)
        self.update()

    def _collect(self, live, now: float) -> None:
        st = live.stats() if hasattr(live, "stats") else {}
        f = st.get("latest")
        extra = getattr(live, "extra", None) or {}
        if not isinstance(extra, dict):
            extra = {}
        cur = None
        try:
            cur = live.current_lap_partial()
        except Exception:
            cur = None

        d: dict = self._data or {}
        d["speed"] = f"{f.kmh:.0f}" if f is not None else "--"
        # 计时：游戏 iCurrentTime（权威）→ 退到墙钟当前圈时长
        t_ms = extra.get("current_time_ms", 0)
        if t_ms and t_ms > 0:
            elapsed = float(t_ms) / 1000.0
        elif cur is not None:
            elapsed = float(cur.lap_time_s)
        else:
            elapsed = 0.0
        d["time"] = self._fmt_time(elapsed)

        # 当前圈号
        cl = extra.get("completedLaps", -1)
        if cl is not None and cl >= 0:
            d["lap"] = int(cl) + 1
        elif cur is not None:
            d["lap"] = int(cur.index)
        else:
            d["lap"] = 1

        # 弯道（当前所在弯；不在弯里就显示下一个）
        d["corner"] = self._corner_text(getattr(f, "ncp", 0.0) if f else 0.0)

        # 差距（与历史最快圈按进度比较）
        d["gap"] = self._gap(cur, elapsed)

        # 控制参数
        bb = extra.get("brakeBias")
        d["bb"] = f"{float(bb) * 100:.1f}" if bb is not None else "--"
        rc = extra.get("ersRecoveryLevel")
        d["rc"] = f"{int(rc) * 10}" if rc is not None else "--"
        ers = extra.get("ersPowerLevel", getattr(f, "ersPowerLevel", None)
                        if f is not None else None)
        d["ers"] = f"{int(ers)}" if ers is not None else "--"
        mode = extra.get("engineBrake")
        d["mode"] = f"{int(mode)}" if mode is not None else "--"

        # DRS
        drs_v = extra.get("drs", 0.0)
        d["drs"] = bool(f is not None and float(drs_v) > 0.5)

        # 单圈可用电量（左蓝条）：
        #   AC 共享内存 physics.kersCurrentKJ（偏移 336）= **本圈已用 ERS kJ**
        #   （2026-12-18 实测 monza 0→4000 单调递增）；
        #   车辆 data/ers.ini 的 MAX_KJ_PER_LAP = 每圈上限。
        #   剩余 = MAX_KJ_PER_LAP - kersCurrentKJ。
        #   ⚠ 之前用 ersCharge 逐帧下降累计是错的（充放电循环会重复计数，
        #   实测一跑就显示 0%）；配额字段只在车辆文件里，遥测里没有。
        quota = self._ers_quota_kj
        spent = extra.get("kersCurrentKJ")
        if quota and quota > 0 and spent is not None:
            d["energy_pct"] = max(0.0, min(1.0,
                                           (quota - float(spent)) / quota))
            d["energy_src"] = "ers"
        else:
            fuel = extra.get("fuel")
            maxfuel = extra.get("maxFuel")
            if fuel is not None and maxfuel and float(maxfuel) > 0:
                d["energy_pct"] = max(0.0, min(1.0,
                                               float(fuel) / float(maxfuel)))
                d["energy_src"] = "fuel"
            else:
                d["energy_pct"] = None
                d["energy_src"] = ""
        d["fuel_pct"] = d["energy_pct"]
        hybrid = bool(getattr(getattr(live, "static", None), "hasHybrid", False))
        if hybrid:
            ch = extra.get("ersCharge")
            if ch is None and f is not None:
                ch = f.ersCharge
            d["batt_pct"] = max(0.0, min(1.0, float(ch))) if ch is not None else None
        else:
            d["batt_pct"] = None

        # 挡位
        gv = int(getattr(f, "gear", 0)) if f is not None else 0
        d["gear"] = gv
        d["gear_txt"] = gear_text(gv) if f is not None else "--"
        # 真实挡位数：车辆 drivetrain.ini 的 [GEARS] COUNT；读不到车辆文件
        # 时退回「会话里见过的最高挡」逐帧增长（不再是写死的 8 档）
        self._gear_seen = max(self._gear_seen, gv)
        gc = self._gear_count or max(1, self._gear_seen)
        d["gear_count"] = int(max(1, min(20, gc)))

        # 胎温（白）胎压（蓝）
        d["temps"] = self._tyre_tuple(getattr(f, "tyresCoreTemp", ()) if f else ())
        d["press"] = self._tyre_tuple(getattr(f, "tyresPressure", ()) if f else (),
                                      nd=0)
        # ---- GT 风格 / 通用补充数据（2026-12-18 加）----
        d["rpm"] = int(getattr(f, "rpm", 0) or 0) if f is not None else 0
        st = getattr(live, "static", None)
        d["max_rpm"] = int(getattr(st, "maxRpm", 0) or 0)
        # TC/ABS 档位：2026-12-19 用户要求——不读 assists.ini，改为用共享内存
        # physics.tc / abs 的**滑移率限值**，按同一车型观测到的不同限值
        # 从低到高排序映射为 1、2、3…档（0=关/红底）；见
        # core/car_data.assist_level_rank()，观测值存 records/assists_levels.json。
        try:
            st0 = getattr(live, "static", None)
            car0 = getattr(st0, "carModel", "") or "unknown"
            d["tc"] = assist_level_rank(car0, "tc", extra.get("tc"))
            d["abs"] = assist_level_rank(car0, "abs", extra.get("abs"))
        except Exception:
            d["tc"] = None
            d["abs"] = None
        raw_press = getattr(f, "tyresPressure", ()) if f is not None else ()
        pf = []
        for k in range(4):
            if raw_press is not None and len(raw_press) > k \
                    and raw_press[k] is not None:
                pf.append(float(raw_press[k]))
            else:
                pf.append(None)
        d["press_f"] = pf
        # FASTEST LAP / PREDICTED LAP：最快圈 + 差异（diff）= 预测圈速
        ref = self._ref_lap
        fastest = (float(getattr(ref, "lap_time_s", 0.0) or 0.0)
                   if ref is not None else 0.0)
        d["fastest_s"] = fastest if fastest > 0 else None
        d["fastest_txt"] = (self._fmt_time(fastest)
                            if fastest > 0 else "--")
        gapv = d.get("gap")
        pred = ((fastest + float(gapv))
                if (fastest > 0 and gapv is not None) else None)
        d["predicted_s"] = pred
        d["predicted_txt"] = (self._fmt_time(pred)
                              if (pred is not None and pred > 0) else "--")

        self._data = d
        self._update_sectors(live, f, cur, extra)
        self._update_mini(cur)
        self._check_params(extra, now)

    @staticmethod
    def _fmt_time(sec: float) -> str:
        if sec <= 0:
            return "0:00.000"
        m = int(sec // 60)
        return f"{m}:{sec - m * 60:06.3f}"

    @staticmethod
    def _tyre_tuple(v, nd: int = 0) -> list[str]:
        out = []
        for k in range(4):
            if v is not None and len(v) > k and v[k] is not None:
                out.append(f"{float(v[k]):.{nd}f}")
            else:
                out.append("--")
        return out

    def _corner_text(self, ncp: float) -> str:
        cs = self._corners or []
        if not cs:
            return "T--"
        try:
            from core.corners import corner_at, next_corner
            c = corner_at(cs, ncp)
            if c is None:
                c = next_corner(cs, ncp)
            return f"T{c.index}" if c is not None else "T--"
        except Exception:
            return "T--"

    def _gap(self, cur, elapsed: float) -> float | None:
        """当前圈 vs 历史最快圈，同一相对进度的累计时间差（负=更快）。"""
        d = self._ref_resampled
        if cur is None or not d or elapsed <= 0:
            return None
        fs = getattr(cur, "frames", None) or []
        if len(fs) < 3:
            return None
        try:
            from core.session import _unroll_ncp
            xs, _ = _unroll_ncp(fs)
            if len(xs) < 2:
                return None
            prog = float(xs[-1] - xs[0])
            if prog <= 1e-5:
                return None
            # ⚠ 不能用 `arr or []`：numpy 数组的布尔值是 ambiguous
            # （2026-12-18 踩到 —— 异常被 except 吞掉，gap 永远 None）
            raw_ncp = d.get("ncp")
            raw_t = d.get("t")
            if raw_ncp is None or raw_t is None:
                return None
            ncp_r = np.asarray(raw_ncp, dtype=float)
            t_r = np.asarray(raw_t, dtype=float)
            if len(ncp_r) < 3 or len(t_r) != len(ncp_r):
                return None
            ref_t = float(np.interp(min(prog, float(ncp_r[-1])), ncp_r, t_r))
            return float(elapsed - ref_t)
        except Exception:
            return None

    def _update_sectors(self, live, f, cur, extra) -> None:
        """sector 完成时刻追踪 + 三块颜色。"""
        self._sector_colors = []
        if f is None:
            return
        sidx = int(getattr(f, "sector", 0) or 0)
        last_ms = int(getattr(f, "lastSectorMs", 0) or 0)
        cl = extra.get("completedLaps", None)
        lap_changed = (self._prev_cl is not None and cl is not None
                       and cl != self._prev_cl)
        if lap_changed:
            # 跨线：新一圈，清空本圈分段记录
            self._sec_times = {}
            # 同时丢弃上一段状态：新圈第一帧的 lastSectorMs 还是**旧圈**
            # 末段的时间（sector 号从 2 回绕到 0），不能记进新圈的
            # _sec_times，否则新圈 S3 会被误标成已完成（2026-12-18 修）
            self._prev_sector = None
        self._prev_cl = cl if cl is not None else self._prev_cl
        if self._prev_sector is not None and sidx != self._prev_sector:
            if last_ms > 0:
                self._sec_times[self._prev_sector] = last_ms / 1000.0
        self._prev_sector = sidx

        # 三段边界（当前圈；拿不到用默认）
        bounds = [0.0, 1 / 3, 2 / 3, 1.0]
        try:
            from core.mini_sector import sector_bounds
            track = getattr(getattr(live, "static", None), "track", "") or ""
            if cur is not None:
                b = sector_bounds(cur, track)
                if b:
                    bounds = list(b)
        except Exception:
            pass
        if sidx < 0 or sidx > 2 or bounds[2] <= bounds[1] or bounds[1] <= 0:
            bounds = [0.0, 1 / 3, 2 / 3, 1.0]
        for k in range(3):
            t = self._sec_times.get(k)
            hist = (self._hist_sectors[k]
                    if k < len(self._hist_sectors) else 0.0)
            if t is not None and hist > 0:
                col = _color_for_delta(t - hist)
            else:
                col = COL_NEUTRAL
            self._sector_colors.append((bounds[k], bounds[k + 1], col))

    def _update_mini(self, cur) -> None:
        """25 段 mini sector 颜色（已完成段与参照圈比较；未到的按中性）。"""
        self._mini_colors = []
        if cur is None:
            return
        fs = getattr(cur, "frames", None) or []
        if len(fs) < 3:
            return
        try:
            from core.session import _unroll_ncp
            xs, _ = _unroll_ncp(fs)
            if len(xs) < 2:
                return
            rel = np.asarray(xs, dtype=float) - float(xs[0])
            tarr = np.asarray([ff.t - fs[0].t for ff in fs], dtype=float)
            prog = float(rel[-1])
        except Exception:
            return
        ref = self._ref_mini
        if ref:
            edges = ref
        else:
            # 没有参照圈：25 等分、全部中性
            edges = [(i / 25.0, (i + 1) / 25.0, None) for i in range(25)]
        for lo, hi, dur in edges:
            if prog >= hi - 1e-9 and dur is not None and dur > 0:
                try:
                    ta = float(np.interp(lo, rel, tarr))
                    tb = float(np.interp(hi, rel, tarr))
                    col = _color_for_delta((tb - ta) - dur)
                except Exception:
                    col = COL_NEUTRAL
            else:
                col = COL_NEUTRAL
            self._mini_colors.append((lo, hi, col))

    # ------------------------------------------------------------ 参数弹窗
    def _check_params(self, extra: dict, now: float) -> None:
        """BB / RC / ERS / EB 变化时全屏显示 1 秒（参考 bb/rc/mode/ers 图）。"""
        if self._state != "main":
            return
        vals = {
            "BB": extra.get("brakeBias"),
            "RC": extra.get("ersRecoveryLevel"),
            "ERS": extra.get("ersPowerLevel"),
            "EB": extra.get("engineBrake"),
        }
        if not self._prev_params:
            self._prev_params = dict(vals)
            return
        for key, v in vals.items():
            pv = self._prev_params.get(key)
            if v is None or pv is None:
                continue
            if v != pv:
                if key == "BB":
                    txt = f"{float(v) * 100:.1f}"
                elif key == "RC":
                    txt = f"{int(v) * 10}"
                elif key == "ERS":
                    txt = f"{int(v)}"
                else:
                    txt = f"{int(v)}"
                self._overlay = (key, txt, now + PARAM_DISPLAY_SECONDS)
        self._prev_params = dict(vals)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, ev) -> None:                        # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(0, 0, 0))

        if self._state == "off":
            self._paint_off(p)
            p.end()
            return
        if self._state == "loading":
            self._paint_loading(p)
            p.end()
            return

        now = time.monotonic()
        if self._overlay is not None and now < self._overlay[2]:
            self._paint_overlay(p, self._overlay[0], self._overlay[1])
            p.end()
            return

        # 按 359×239 设计坐标等比缩放、居中
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            p.end()
            return
        s = min(w / W, h / H)
        ox = (w - W * s) / 2.0
        oy = (h - H * s) / 2.0
        p.save()
        p.translate(ox, oy)
        p.scale(s, s)
        self._paint_main(p)
        p.restore()
        p.end()

    def _paint_off(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        _text(p, (0, 85, W, 40), "Not Connected", COL_RED, 22)
        _text(p, (0, 125, W, 40), "to Game", COL_RED, 22)
        p.restore()

    def _paint_loading(self, p: QPainter) -> None:
        st = getattr(self._live, "static", None) if self._live else None
        track = (getattr(st, "track", "") or "").strip() or "--"
        car = (getattr(st, "carModel", "") or "").strip() or "--"
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        _text(p, (0, 30, W, 44), "TRACK", COL_WHITE, 26)
        _text(p, (0, 78, W, 44), track, COL_WHITE, 26)
        _text(p, (0, 128, W, 44), "CAR", COL_WHITE, 26)
        _text(p, (0, 176, W, 44), car, COL_WHITE, 26)
        p.restore()

    def _paint_overlay(self, p: QPainter, key: str, value: str) -> None:
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0))
        p.fillRect(QRectF(0, 0, 120, H), QColor(176, 176, 176))
        _text(p, (0, 0, 120, H), key, QColor(0, 0, 0), 30)
        _text(p, (120, 0, W - 120, H), value, COL_WHITE, 56)
        gap = (self._data or {}).get("gap")
        gp = _fmt_gap(gap)
        gc = gap_color(gap)
        _text(p, (W - 100, 6, 90, 20), gp, gc, 13, align=Qt.AlignRight | Qt.AlignTop)
        p.restore()

    def _paint_main(self, p: QPainter) -> None:
        """按当前风格分发到 F1 / GT 绘制。"""
        if self._style == "gt":
            self._paint_main_gt(p)
        else:
            self._paint_main_f1(p)

    def _paint_main_f1(self, p: QPainter) -> None:
        d = self._data or {}
        white = COL_WHITE
        # 左右两列等宽（2026-12-18 用户实测：原来左边 74、右边 115 不对称）
        # 布局：条13 + 左列95(15..110) + 中列139(110..249) + 右列95(249..344) + 条13(346..359)
        x_l = 110.0          # 左列右边界 / 中列左边界
        x_r = 249.0          # 中列右边界 / 右列左边界
        col_w = x_r - x_l    # 139
        side_w = 95.0        # 左右列等宽
        side_x0 = 15.0       # 左列起点
        side_x1 = x_r + side_w  # 右列终点 = 344
        # ---- 顶栏 ----
        _line(p, 0, 37, W, 37)
        _line(p, x_l, 0, x_l, 37)
        _line(p, x_r, 0, x_r, 37)
        _text(p, (0, 0, x_l, 37), d.get("speed", "--"), white, 22)
        _text(p, (x_l, 0, col_w, 37), d.get("time", "0:00.000"), white, 22)
        gap = d.get("gap")
        gc = gap_color(gap)
        _text(p, (x_r, 0, W - x_r, 37), _fmt_gap(gap), gc, 22)

        # ---- 主区竖线 ----
        _line(p, x_l, 38, x_l, 222)
        _line(p, x_r, 38, x_r, 222)

        # ---- 左右能量条 ----
        lp = d.get("energy_pct")
        _rect(p, 0, 38, 13, 184, COL_DIM)
        if lp is not None:
            bh = 184.0 * max(0.0, min(1.0, float(lp)))
            _rect(p, 0, 222 - bh, 13, bh, COL_BAR_BLUE)
        bp = d.get("batt_pct")
        _rect(p, W - 13, 38, 13, 184, COL_DIM)
        if bp is not None:
            bh = 184.0 * max(0.0, min(1.0, float(bp)))
            _rect(p, W - 13, 222 - bh, 13, bh, COL_BAR_GREEN)

        # ---- 左侧三格 ----
        _line(p, side_x0, 71, x_l, 71)
        _line(p, side_x0, 110, x_l, 110)
        _text(p, (side_x0, 38, side_w, 33), d.get("corner", "T--"),
              COL_YELLOW, 17)
        _text(p, (side_x0, 71, side_w, 39), f"{d.get('lap', 1)} LAP",
              white, 16)
        _text(p, (side_x0, 110, side_w, 44), f"RC:{d.get('rc', '--')}",
              COL_BLUE, 15)
        # 左下百分比框（蓝）
        _rect(p, 15, 200, 62, 22, white, outline=True)
        fpt = d.get("energy_pct")
        _text(p, (15, 200, 62, 22),
              f"{fpt * 100:.0f}%" if fpt is not None else "--",
              COL_BLUE, 15)

        # ---- 右侧三格 ----
        _line(p, x_r, 73, side_x1, 73)
        _line(p, x_r, 112, side_x1, 112)
        _text(p, (x_r, 38, side_w, 35), f"BB:{d.get('bb', '--')}",
              white, 16)
        _text(p, (x_r, 73, side_w, 39), f"ERS: {d.get('ers', '--')}",
              white, 16)
        _text(p, (x_r, 112, side_w, 42), f"EB:{d.get('mode', '--')}",
              COL_BLUE, 15)
        # 右下百分比框（绿）
        _rect(p, 283, 200, 61, 22, white, outline=True)
        _text(p, (283, 200, 61, 22),
              f"{bp * 100:.0f}%" if bp is not None else "--",
              COL_GREEN, 15)

        # ---- 中央挡位表 ----
        gear = int(d.get("gear", 0) or 0)
        ng = int(d.get("gear_count") or 8)
        ng = max(1, min(20, ng))
        tokens = ["N"] + [str(i) for i in range(1, ng + 1)]
        n = len(tokens)
        x0, x1 = x_l + 3.0, x_r - 2.0
        step = (x1 - x0) / n
        cur_idx = 0 if gear <= 0 else min(gear, ng)
        for i, tok in enumerate(tokens):
            col = COL_GREEN if i == cur_idx else COL_GREEN_DIM
            _text(p, (x0 + i * step, 40, step, 16), tok, col, 11,
                  bold=(i == cur_idx))
        # 大字当前挡位
        _text(p, (x_l, 62, col_w, 86), d.get("gear_txt", "--"), white, 82)
        # DRS
        if d.get("drs"):
            _text(p, (x_l + 4, 92, 55, 22), "DRS", COL_GREEN, 16, bold=True)

        # ---- 四轮胎温（白）/ 胎压（蓝）----
        temps = d.get("temps") or ["--"] * 4
        press = d.get("press") or ["--"] * 4
        # 顺序 FL FR RL RR
        pos = [(133, 148), (226, 148), (133, 190), (226, 190)]
        for k in range(4):
            cx, cy = pos[k]
            _text(p, (cx - 22, cy, 44, 20), temps[k], white, 16)
            _text(p, (cx - 22, cy + 18, 44, 20), press[k], COL_BLUE, 16)

        # ---- 底部两条：mini（上）/ sector（下）----
        self._paint_bars(p)

    def _paint_gt_rpm(self, p: QPainter, x0: float, x1: float, y0: float) -> None:
        """
        GT 顶部 RPM 刻度 + 分段进度条（图二风格：暗条/琥珀色已点亮+白指针）。

        x0/x1 是**转速条**的左右范围。2026-12-19 用户要求：转速条要加长，
        且相对中央挡位格的左右边距一致（挡位格 120..239 → 条 126..233，
        左右各 6）。
        """
        d = self._data or {}
        rpm = float(d.get("rpm", 0) or 0)
        mx = float(d.get("max_rpm", 0) or 0) or 8000.0
        if mx <= 10000:
            step = 1000.0
        elif mx <= 14000:
            step = 2000.0
        else:
            step = 3000.0
        # 左边 "RPM" 标签（在条左侧上方，和刻度在同一行）
        _text(p, (x0 - 10.0, y0, 20.0, 14.0), "RPM", COL_WHITE, 8)
        top = int(np.ceil(mx / step)) * step
        k = int(round(top / step))
        for i in range(1, k + 1):
            val = i * step
            if val > mx * 1.02:
                break
            tx = x0 + (x1 - x0) * (val / mx)
            # 与 "RPM" 标签重叠的刻度跳过（8000rpm 时 1 会压在标签上）
            if tx - 6.0 < x0 + 11.0:
                continue
            col = COL_RED if val >= mx * 0.85 else COL_WHITE
            _text(p, (tx - 6.0, y0, 12.0, 14.0), f"{int(round(val / 1000))}",
                  col, 8)
        # 分段条
        by0, bh = y0 + 16.0, 10.0
        _rect(p, x0, by0, x1 - x0, bh, QColor(40, 40, 46), radius=1)
        frac = max(0.0, min(1.0, rpm / mx))
        nseg = 20
        seg_w = (x1 - x0) / nseg
        lit = int(round(frac * nseg))
        for i in range(nseg):
            c = COL_GT_AMBER if i < lit else QColor(72, 72, 80)
            _rect(p, x0 + i * seg_w + 0.5, by0 + 1.0, seg_w - 1.0,
                  bh - 2.0, c)
        px = x0 + frac * (x1 - x0)
        _rect(p, max(x0, min(x1 - 5.0, px - 2.5)), by0, 5.0, bh, COL_WHITE)

    def _paint_main_gt(self, p: QPainter) -> None:
        """GT 风格仪表（参考 GT.png 布局 + 图二配色，2026-12-18 新增）。"""
        d = self._data or {}
        white = COL_WHITE
        # ---- 顶行：TURN / RPM / LAP / SPEED ----
        _gt_card(p, 2, 0, 58, 36, "TURN", d.get("corner", "T--"),
                 title_size=8, value_size=12, fg=COL_YELLOW)
        # 转速条与挡位格（120..239）左右边距一致：126..233，左右各 6
        self._paint_gt_rpm(p, 126, 233, 1)
        _gt_card(p, 240, 0, 44, 36, "LAP", f"{d.get('lap', '-')}",
                 title_size=8, value_size=14)
        _gt_card(p, 288, 0, 70, 36, "SPEED", d.get("speed", "--"),
                 bg=COL_GT_LIGHT, fg=COL_GT_DARK,
                 title_fg=QColor(70, 70, 78), title_size=8, value_size=17)
        # ---- 胎压 P_xx（左 2x2）/ 胎温 T_xx（右 2x2）----
        press = d.get("press_f") or [None, None, None, None]
        temps = d.get("temps") or ["--"] * 4
        p_names = ["P_FL", "P_FR", "P_RL", "P_RR"]
        t_names = ["T_FL", "T_FR", "T_RL", "T_RR"]
        rows = (40.0, 80.0)
        for k in range(4):
            cx = (4.0, 62.0)[k % 2]
            cy = rows[k // 2]
            pv = press[k]
            _gt_card(p, cx, cy, 54, 36, p_names[k],
                     f"{pv:.1f}" if pv is not None else "--",
                     title_size=8, value_size=14)
            cx = (243.0, 301.0)[k % 2]
            _gt_card(p, cx, cy, 54, 36, t_names[k], temps[k],
                     title_size=8, value_size=14)
        # ---- 中央挡位（浅色大卡片）----
        _gt_card(p, 120, 40, 119, 125, "", d.get("gear_txt", "--"),
                 bg=COL_GT_LIGHT, fg=COL_GT_DARK, value_size=74)
        # ---- BB / EB / TC / ABS ----
        _gt_card(p, 4, 121, 54, 40, "BB", d.get("bb", "--"),
                 title_size=8, value_size=14)
        _gt_card(p, 62, 121, 54, 40, "EB", d.get("mode", "--"),
                 title_size=8, value_size=14)
        tc = d.get("tc")
        absv = d.get("abs")
        _gt_card(p, 243, 121, 54, 40, "TC",
                 gt_level_text(tc),
                 bg=gt_level_color(tc), title_size=8, value_size=14)
        _gt_card(p, 301, 121, 54, 40, "ABS",
                 gt_level_text(absv),
                 bg=gt_level_color(absv), title_size=8, value_size=14)
        # ---- 底部三栏：FASTEST LAP / DIFF / PREDICTED LAP ----
        _gt_card(p, 0, 170, 118, 46, "FASTEST LAP",
                 d.get("fastest_txt", "--"), title_size=9, value_size=13)
        _gt_card(p, 121, 170, 118, 46, "DIFF",
                 _fmt_gap(d.get("gap")), title_size=9, value_size=14)
        _gt_card(p, 241, 170, 118, 46, "PREDICTED LAP",
                 d.get("predicted_txt", "--"), title_size=9, value_size=13)
        # ---- 最底下两栏依旧是 sector 区（mini / sector）----
        self._paint_bars(p)

    def _paint_bars(self, p: QPainter) -> None:
        # mini：y 226..231
        ym, hm = 226.0, 5.0
        mini = self._mini_colors
        if not mini:
            mini = [(i / 25.0, (i + 1) / 25.0, COL_NEUTRAL) for i in range(25)]
        for lo, hi, col in mini:
            x0 = W * max(0.0, min(1.0, lo))
            x1 = W * max(0.0, min(1.0, hi))
            if x1 - x0 > 0.5:
                _rect(p, x0 + 0.4, ym, max(0.5, x1 - x0 - 0.8), hm, col)
        # sector：y 233..239
        ys, hs = 233.0, 6.0
        secs = self._sector_colors
        if not secs:
            secs = [(0.0, 1 / 3, COL_NEUTRAL), (1 / 3, 2 / 3, COL_NEUTRAL),
                    (2 / 3, 1.0, COL_NEUTRAL)]
        for lo, hi, col in secs:
            x0 = W * max(0.0, min(1.0, lo))
            x1 = W * max(0.0, min(1.0, hi))
            if x1 - x0 > 0.5:
                _rect(p, x0 + 0.8, ys, max(0.5, x1 - x0 - 1.6), hs, col)

    # ------------------------------------------------------------ 测试辅助
    @property
    def state(self) -> str:
        return self._state

    def force_main(self) -> None:
        """跳过 loading（自检用）。"""
        if self._state == "loading":
            self._prepare()
            self._state = "main"
            self.update()


class DashFloatWindow(QWidget):
    """
    置顶的独立仪表悬浮窗（2026-12-18 用户要求）。

    - 置顶：`Qt.WindowStaysOnTopHint`
    - **无边框**（`FramelessWindowHint`）：不显示标题栏/最小化关闭按钮
      （2026-12-18 用户指出红框部分不要）
    - 锁定比例：359:239（`resizeEvent` 强制等比；鼠标拖四边/四角调整
      大小时也按等比重算）
    - 无边框后的交互：按住内部拖动窗口；拖边缘/角落调大小；
      右键菜单「关闭悬浮窗」或 Esc 关闭
    - 关窗时回调 `on_closed`，LivePanel 用它把「仪表模式」勾选取消
    """

    EDGE = 10          # 边缘拖拽热区（px）

    def __init__(self, parent=None):
        super().__init__(None)
        self.setWindowTitle("AC 实时仪表")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint
                            | Qt.FramelessWindowHint)
        min_w = 240
        self.setMinimumSize(min_w, int(round(min_w * H / W)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.dash = DashPanel(self)
        # 鼠标事件让给窗口本身（无边框后拖拽/右键都在窗口层处理）
        self.dash.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.dash)
        self.on_closed = None
        self._ratio_guard = False
        self._drag = None
        self.setMouseTracking(True)
        self.resize(718, 478)

    # ------------------------------------------------------------ 鼠标交互
    def _edges_at(self, pos) -> tuple[bool, bool, bool, bool]:
        m = self.EDGE
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        return (x <= m, x >= w - m, y <= m, y >= h - m)

    @staticmethod
    def _cursor_for(edges):
        l, r, t, b = edges
        if (l or r) and (t or b):
            return (Qt.SizeFDiagCursor if (l and t) or (r and b)
                    else Qt.SizeBDiagCursor)
        if l or r:
            return Qt.SizeHorCursor
        if t or b:
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, ev) -> None:                  # noqa: N802
        if ev.button() == Qt.RightButton:
            menu = QMenu(self)
            act = menu.addAction("关闭悬浮窗（退出仪表模式）")
            act.triggered.connect(self.close)
            menu.exec(ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.LeftButton:
            return
        edges = self._edges_at(ev.position().toPoint())
        if any(edges):
            self._drag = ("resize", edges, ev.globalPosition().toPoint(),
                          self.geometry())
            self.setCursor(self._cursor_for(edges))
        else:
            self._drag = ("move", ev.globalPosition().toPoint(),
                          self.geometry())
            self.setCursor(Qt.SizeAllCursor)
        ev.accept()

    def mouseMoveEvent(self, ev) -> None:                   # noqa: N802
        gp = ev.globalPosition().toPoint()
        if self._drag is None:
            self.setCursor(self._cursor_for(
                self._edges_at(ev.position().toPoint())))
            return
        kind = self._drag[0]
        if kind == "move":
            start, g = self._drag[1], self._drag[2]
            self.move(g.x() + gp.x() - start.x(),
                      g.y() + gp.y() - start.y())
        else:
            edges, start, g = self._drag[1], self._drag[2], self._drag[3]
            l, r, t, b = edges
            dx = gp.x() - start.x()
            dy = gp.y() - start.y()
            min_w = self.minimumWidth()
            if l or r:
                nw = g.width() + (dx if r else -dx)
            else:
                nh = g.height() + (dy if b else -dy)
                nw = nh * W / H
            nw = max(float(min_w), nw)
            nw = max(nw, float(min_w) * W / H)
            nw = int(round(nw))
            nh = int(round(nw * H / W))
            nx = g.x() + g.width() - nw if l else g.x()
            ny = g.y() + g.height() - nh if t else g.y()
            self.setGeometry(nx, ny, nw, nh)
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:                # noqa: N802
        self._drag = None
        self.setCursor(Qt.ArrowCursor)

    def keyPressEvent(self, ev) -> None:                    # noqa: N802
        if ev.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)

    def resizeEvent(self, ev) -> None:                      # noqa: N802
        super().resizeEvent(ev)
        if self._ratio_guard:
            return
        w = self.width()
        h = self.height()
        if w < 1 or h < 1:
            return
        # 按当前宽高比与 359:239 的偏差：以宽度为准重新算高度
        target_h = int(round(w * H / W))
        if abs(target_h - h) >= 2:
            self._ratio_guard = True
            try:
                self.resize(w, max(self.minimumHeight(), target_h))
            finally:
                self._ratio_guard = False

    def closeEvent(self, ev) -> None:                       # noqa: N802
        cb = self.on_closed
        self.on_closed = None
        if callable(cb):
            try:
                cb()
            except Exception:
                pass
        super().closeEvent(ev)
