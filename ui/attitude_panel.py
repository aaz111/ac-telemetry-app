"""
车身姿态面板：俯仰 / 侧倾 / 朝向 + 四轮滑移率（2026-12-08 新增）。

为什么单独一页而不是塞进主曲线
----------------------------
主曲线四联图是"驾驶操作"（油门/刹车/挡位/速度/ERS），
姿态是"车辆响应"——两者量纲和用途都不同，混在一起读不清。
而且姿态有 4 个量（pitch/roll/heading + 四轮滑移），
主曲线已经有 4 行了。

三张图
------
1. **俯仰 / 侧倾**：pitch（刹车点头、加速抬头）+ roll（过弯侧倾），
   单位转成**度**显示（原始值是弧度，度数更直观）。
   两者共用一张图：量级接近（通常都在 ±3° 内），叠着看能对上
   "入弯侧倾 + 刹车点头"这种组合。
2. **朝向 / 漂移角**：heading 是车身朝向，与轨迹切向的差就是漂移角。
   漂移角单独算（`drift_angle`），因为它才是"甩尾多少"的直接量 ——
   光看 heading 曲线是锯齿（0~2π 循环），没有可读性。
3. **四轮滑移率**：0=纯滚动，5=完全打滑（AC 原始值可到 10+）。四轮分色，
   用来判断哪个轮先到极限（推头时前轮高、甩尾时后轮高）。

数据缺失
--------
v2.3.3 之前的实时存档没有这些字段（`sess.has_attitude` 为 False）。
此时**显示提示而不是画三条零线** —— 零线会被误读成"车一直水平"。
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .qt_plots import (TYRE_COLORS, TYRE_NAMES, _PlotBox, _empty_hint,
                       _hide_hint, _pen, _set_left_label, _style_plot,
                       apply_plot_theme, refresh_pg_config)
from .theme import C

# 滑移率图量程（2026-12-26 用户要求）：峰值上限 10，超过 10 的点削峰到 10；
# 完全打滑阈值 5（不再是 1）
SLIP_FULL = 5.0
SLIP_PEAK = 10.0


def _deg(rad: np.ndarray) -> np.ndarray:
    """弧度 → 度。AC 的姿态原始值是弧度。"""
    return np.rad2deg(np.asarray(rad, dtype=float))


def drift_angle(heading: np.ndarray, x: np.ndarray, z: np.ndarray
                ) -> np.ndarray:
    """
    漂移角（度）：车身朝向与行进方向的夹角。

    ⚠ AC 的 `heading` 与 `atan2(dz, dx)` **恒差 90°**（2026-12-08 实测）
    ------------------------------------------------------------------
    拿 monza 全圈 6981 个有效位移样本实测两者之差：

        中位数 -90.0°　均值 -89.6°　P5~P95 -92.0~-86.9　std 1.7°

    即 AC 的 heading 以 **+Z 轴为 0 基准**，而 `atan2(dz, dx)` 以 +X 为 0。
    所以公式里必须补 +90°，否则漂移角会恒等于 -90°（图上是条平线），
    而真正的漂移信息全在 std 那 1.7° 里 —— 差点被当成"这车不甩尾"。

    补 +90° 后 monza：中位数 0.02°、P99 |drift| 6.70°、最大 13.32°，
    与 F1 实际漂移角范围吻合。

    ⚠ **两个角都要先 unwrap 再相减**
    ---------------------------------
    heading 在 ±π 处会跳变（-3.1 → +3.1），直接相减得到 6.2 rad ≈ 355°
    的假尖刺。必须把两边都摊成连续序列再作差，最后折回 ±180°。

    ⚠ **NaN 不能进 unwrap**（2026-12-08 踩到）
    ----------------------------------------
    最初用 `np.diff(x, prepend=np.nan)` 算位移，首帧的 NaN 经
    `np.unwrap` 会**传播到整个数组**，结果整条曲线全是 NaN、图上一片空白
    （自检报"漂移角 P99 = 0.0°"）。做法改成：先算完整的 diff（长度 n-1），
    末尾补一个 NaN 对齐长度，**在 unwrap 之后再**把低速帧标成 NaN。

    返回值范围 -180~+180，正负号表示往哪一侧甩。
    """
    h = np.unwrap(np.asarray(heading, dtype=float))
    xs = np.asarray(x, dtype=float)
    zs = np.asarray(z, dtype=float)
    n = len(h)
    if n < 3:
        return np.full(n, np.nan)

    # 位移用完整的 diff（n-1 个），再补一个 NaN 对齐长度。
    # **不能 prepend NaN**：那会让 unwrap 把 NaN 传播到全数组。
    dx = np.diff(xs)
    dz = np.diff(zs)
    move = np.hypot(dx, dz)
    path = np.unwrap(np.arctan2(dz, dx))
    path = np.append(path, np.nan)          # 末帧没有"下一帧方向"

    # heading 取"当前帧朝向"对"本帧到下一帧的方向"，所以从第 0 帧起对齐
    d = np.rad2deg(h - path) + 90.0          # +90° 见上面的实测说明
    d = (d + 180.0) % 360.0 - 180.0          # 折回 ±180
    # 位移太小时方向没有意义（停车/极低速），标 NaN 不画
    # ⚠ 这一步必须在 unwrap 之后（见 docstring 的说明）
    bad = np.append(move, np.nan) < 0.05
    d[bad] = np.nan
    return d


class AttitudePanel(QWidget):
    """车身姿态：俯仰/侧倾、朝向/漂移角、四轮滑移率。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._boxes: dict[str, _PlotBox] = {}
        self._hidden: set[str] = set()      # 设置页隐藏的子图（2026-12-19）

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        self.glw.ci.layout.setVerticalSpacing(10)
        lay.addWidget(self.glw, 1)

        self._info = QLabel("")
        self._info.setObjectName("PlotHint")
        lay.addWidget(self._info)

        self._empty = None
        self._sess = None
        self._laps: list = []
        self._build_axes()
        self.draw(None, [])

    # ------------------------------------------------------------ 主题
    def restyle(self) -> None:
        """主题切换后重绘（配色写在 PlotItem 上，QSS 管不到）。"""
        self._info.setObjectName("PlotHint")
        self._info.setStyleSheet("")
        refresh_pg_config()
        apply_plot_theme(self.glw)
        self.draw(self._sess, self._laps)
        self.update()

    # ------------------------------------------------------------ 坐标轴
    def _build_axes(self, rebuild: bool = False) -> None:
        """建/复用三张姿态图的坐标轴（2026-12-26：复用 PlotItem/ViewBox）。"""
        have = bool(self._boxes) and not rebuild
        if have:
            for b in self._boxes.values():
                b.clear_items()
        else:
            for b in self._boxes.values():
                b.clear()
            self.glw.clear()
            self._boxes = {}
            b_att = _PlotBox(self.glw, 0)
            b_head = _PlotBox(self.glw, 1)
            b_slip = _PlotBox(self.glw, 2)
            self._boxes = {"att": b_att, "head": b_head, "slip": b_slip}
            for i, h in enumerate((110, 110, 110)):
                self.glw.ci.layout.setRowStretchFactor(i, h)
            b_head.pi.setXLink(b_att.pi)
            b_slip.pi.setXLink(b_att.pi)
        b_att = self._boxes["att"]
        b_head = self._boxes["head"]
        b_slip = self._boxes["slip"]
        _style_plot(b_att.pi, hide_x=True)
        _set_left_label(b_att.pi, "角度 °")
        b_att.pi.setTitle("俯仰（黄=点头/抬头） / 侧倾（紫=过弯侧倾）",
                          color=C["text_dim"], size="9pt")

        _style_plot(b_head.pi, hide_x=True)
        _set_left_label(b_head.pi, "漂移角 °")
        b_head.pi.setTitle("漂移角（车身朝向 − 行进方向，正负=往哪侧甩）",
                           color=C["text_dim"], size="9pt")

        _style_plot(b_slip.pi, show_x_label=True, xlabel="圈内时间 (s)")
        _set_left_label(b_slip.pi, "滑移率")
        b_slip.pi.setTitle("四轮滑移率（0=纯滚动，5=完全打滑）",
                           color=C["text_dim"], size="9pt")
        self._apply_hidden()

    def set_hidden_items(self, keys) -> None:
        """设置页：隐藏 att/head/slip 子图（2026-12-19）。"""
        ks = {k for k in (keys or ()) if k in ("att", "head", "slip")}
        if ks == self._hidden:
            return
        self._hidden = ks
        if self._sess is not None and self._laps:
            try:
                self.draw(self._sess, self._laps)
                return
            except Exception:
                pass
        self._apply_hidden()

    def _apply_hidden(self) -> None:
        if not self._boxes:
            return
        order = ["att", "head", "slip"]
        vis = [k for k in order if k not in self._hidden]
        if not vis:
            vis = list(order)               # 兜底：一个不显示时全显
        try:
            lay = self.glw.ci.layout
            for i, k in enumerate(order):
                b = self._boxes.get(k)
                if b is None:
                    continue
                b.set_shown(k in vis)
                lay.setRowMaximumHeight(i, 16777215 if k in vis else 0)
                lay.setRowStretchFactor(i, 110 if k in vis else 0)
        except Exception:
            pass

    # ------------------------------------------------------------ 绘制
    def draw(self, sess, laps: list) -> None:
        self._sess, self._laps = sess, laps
        self._build_axes()
        if not sess or not laps:
            _empty_hint(self, "未选中圈次")
            self._info.setText("")
            return

        # 只画当前显示的那一圈：姿态是"这一圈这一时刻"的瞬时量，
        # 多圈叠加会糊成一片（与轮胎面板同一取舍）
        lap = laps[0]
        fs = lap.frames
        if len(fs) < 3:
            _empty_hint(self, "该圈帧数不足")
            self._info.setText("")
            return

        # ---- 缺数据：明确提示，不画零线
        if not getattr(sess, "has_attitude", False):
            _empty_hint(self, "该数据无车身姿态字段\n"
                              "（v2.3.3 及更早的实时存档不含 pitch/roll/heading）")
            self._info.setText(
                "无姿态数据：这份文件没有 pitch / roll / heading。"
                "要用 raw 格式重新采集，或用新版重新实时采集。")
            return
        _hide_hint(self)

        t = np.asarray([f.t - fs[0].t for f in fs], dtype=float)
        pitch = _deg([f.pitch for f in fs])
        roll = _deg([f.roll for f in fs])
        heading = np.asarray([f.heading for f in fs], dtype=float)
        xs = np.asarray([f.x for f in fs], dtype=float)
        zs = np.asarray([f.z for f in fs], dtype=float)

        b_att = self._boxes["att"]
        # 2026-12-26：姿态曲线每圈 1.8~3.8 万帧，带抗锯齿描边在 Qt 下每次显示要
        # 1.4~2s（滑移率高频抖动更达 4s+）；姿态页全部曲线关抗锯齿 → 0.3~0.6s，
        # 细线几乎看不出差别（滑移率那组还叠加了超限尖峰裁剪，见下方注释）。
        b_att.plot(t, pitch, _pen(C["col_slow"], 1.3, 0.95), z=5,
                   antialias=False)
        b_att.plot(t, roll, _pen(C["speed"], 1.3, 0.95), z=5,
                   antialias=False)
        b_att.pi.addLine(y=0, pen=_pen(C["border"], 0.8))

        # ---- 漂移角
        b_head = self._boxes["head"]
        drift = drift_angle(heading, xs, zs)
        if np.isfinite(drift).sum() >= 2:
            b_head.plot(t, drift, _pen(C["accent"], 1.3, 0.95), z=5,
                        antialias=False)
        b_head.pi.addLine(y=0, pen=_pen(C["border"], 0.8))

        # ---- 四轮滑移率
        b_slip = self._boxes["slip"]
        has_slip = getattr(sess, "has_wheel_slip", False)
        slip_max = 0.0
        n_clip = 0
        slip_series: list[tuple[int, np.ndarray]] = []
        if has_slip:
            for k in range(4):
                v = np.asarray(
                    [f.wheelSlip[k] if len(f.wheelSlip) > k else np.nan
                     for f in fs], dtype=float)
                if np.isfinite(v).sum() < 2:
                    continue
                _mx = float(np.nanmax(v))
                if np.isfinite(_mx):
                    slip_max = max(slip_max, _mx)
                # 2026-12-26：峰值改 10，超过 10 的削峰到 10（不再丢弃尖峰）。
                # AC 的 wheelSlip 有 1e6~1e7 级脏尖峰（pikes 实测 1.1e7）；
                # 削峰后坐标有界（≤10），渲染仍快，同时保留"到这里已爆表"的视觉。
                n_clip += int(np.sum(v > SLIP_PEAK))
                vp = np.where(v > SLIP_PEAK, SLIP_PEAK, v)
                vp[vp < 0.0] = np.nan
                slip_series.append((k, vp))
        for k, vp in slip_series:
            if np.isfinite(vp).sum() < 2:
                continue
            # 滑移率是高频抖动曲线（0~10 之间每帧来回跳），18k 点带抗锯齿描边
            # 实测 Qt 重绘 4.3s；只对本图关抗锯齿 → 0.57s（几乎无视觉差别）。
            b_slip.plot(t, vp, _pen(TYRE_COLORS[k], 1.2, 0.9), z=5,
                        antialias=False)
        if has_slip:
            # 完全打滑阈值 5 的参考虚线
            b_slip.pi.addLine(y=SLIP_FULL,
                              pen=_pen(C["text_dim"], 0.9, 0.55, Qt.DashLine))

        # ---- X / Y 范围
        tmax = float(t[-1]) if len(t) else 1.0
        b_att.freeze_x(0, tmax)
        for b in self._boxes.values():
            b.limit_zoom(0.0, tmax, 1.0, 10.0)

        # 俯仰/侧倾：按数据自适应，至少 ±3°（否则平直赛道上被放大成噪声）
        ang = np.concatenate([pitch[np.isfinite(pitch)],
                              roll[np.isfinite(roll)]])
        lim_a = max(3.0, float(np.nanpercentile(np.abs(ang), 99)) * 1.2) \
            if len(ang) else 3.0
        b_att.freeze_y(-lim_a, lim_a)

        # 漂移角：同上，至少 ±10°（正常驾驶漂移角很小，放大噪声没意义）
        if np.isfinite(drift).any():
            lim_d = max(10.0,
                        float(np.nanpercentile(np.abs(drift), 99)) * 1.2)
        else:
            lim_d = 10.0
        b_head.freeze_y(-lim_d, lim_d)

        # 滑移率：固定 0~10（0=纯滚动，5=完全打滑，10=峰值上限）
        b_slip.freeze_y(0, SLIP_PEAK)

        # ---- 统计信息
        p_abs = float(np.nanpercentile(np.abs(pitch), 99)) \
            if np.isfinite(pitch).any() else 0.0
        r_abs = float(np.nanpercentile(np.abs(roll), 99)) \
            if np.isfinite(roll).any() else 0.0
        d_abs = float(np.nanpercentile(np.abs(drift), 99)) \
            if np.isfinite(drift).any() else 0.0
        parts = [
            f"第{lap.index}圈 {len(fs)} 帧",
            f"俯仰 P99 {p_abs:.2f}°",
            f"侧倾 P99 {r_abs:.2f}°",
            f"漂移角 P99 {d_abs:.1f}°",
        ]
        if has_slip:
            _peak_txt = f"{min(slip_max, SLIP_PEAK):.2f}"
            if n_clip:
                _peak_txt += f"（{n_clip} 个点削峰到 {SLIP_PEAK:g}）"
            parts.append(f"滑移率峰值 {_peak_txt}")
        else:
            parts.append("无滑移率数据")
        self._info.setText("　·　".join(parts))
