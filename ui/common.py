"""
绘图用的纯数据函数 —— 不依赖任何 GUI 库。

被 ui/qt_plots.py 和 ui/qt_live_panel.py 共用，避免同一段逻辑维护两份。
"""
from __future__ import annotations

import numpy as np


def ers_power_kw(frames: list, max_joules: float) -> np.ndarray | None:
    """
    由 ersCharge 的帧间变化折算功率（kW）。

    注意：
      1) AC 的 ersCharge 是【离散阶梯】更新，直接微分会得到 0 和尖刺，
         所以用 0.5s 滑动窗口平滑。
      2) ersMaxJ 在 MOD 车上可能是垃圾值。实测 rb16b 读到 40000 MJ
         （正常应 4 MJ），乘上去就是天文数字。这里做合理性钳制。
    正 = 充电，负 = 放电。
    """
    n = len(frames)
    if n < 3:
        return None
    if not any(f.ersCharge > 0.001 for f in frames):
        return None

    # ersMaxJ 合理性检查：F1 混动在 2~10 MJ 量级。
    # 超出范围视为 MOD 车的脏数据，退回 4 MJ。
    if not (1e6 <= max_joules <= 1e7):
        max_joules = 4e6

    ch = np.asarray([f.ersCharge for f in frames], dtype=float)
    t = np.asarray([f.t for f in frames], dtype=float)

    d = np.diff(ch)
    if not np.any(np.abs(d) > 1e-9):
        return np.zeros(n)

    dt_all = np.diff(t)
    dt_med = float(np.median(dt_all)) if len(dt_all) else 1 / 30
    win = max(3, int(round(0.5 / dt_med)))
    kw = np.zeros(n)
    for i in range(n):
        lo = max(0, i - win // 2)
        hi = min(n, i + win // 2 + 1)
        if hi - lo < 2:
            continue
        dch = ch[hi - 1] - ch[lo]
        dt = t[hi - 1] - t[lo]
        if dt > 1e-6:
            kw[i] = dch * max_joules / dt / 1000.0

    CAP = 1000.0
    return np.clip(kw, -CAP, CAP)


def gear_text(n: float) -> str:
    n = int(round(n))
    if n < 0:
        return "R"
    if n == 0:
        return "N"
    return str(n)


def fill_zero(v: np.ndarray, max_run: int = 6) -> np.ndarray:
    """
    换挡瞬间 gearNum 会短暂掉到 0（N）或 -1（R），画出来是一根到底部的竖线。
    只填充【极短】的 <=0 区间（连续 <= max_run 帧，约 0.2s@30Hz）；
    驻车挂空挡这类长时间为 0 的状态保留原值。

    实测 live 存档里换挡空档最长到 4 帧（32.12s 处），原来 3 帧的阈值
    漏掉了这一段，图上仍会看到一根竖线，所以放到 6 帧。
    """
    if len(v) < 2:
        return v
    out = v.astype(float).copy()
    n = len(out)
    i = 0
    while i < n:
        if out[i] > 0:
            i += 1
            continue
        j = i
        while j < n and out[j] <= 0:
            j += 1
        if j - i <= max_run:
            fill = out[i - 1] if i > 0 else (out[j] if j < n else 0)
            out[i:j] = fill
        i = j
    return out


def steps_post(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    把折线转成 matplotlib 的 drawstyle="steps-post" 等价形状。

    pyqtgraph 没有 drawstyle 选项，挡位阶梯必须手动展开：
    (x0,y0) (x1,y0) (x1,y1) (x2,y1) …
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(x) < 2:
        return x, y
    x2 = np.repeat(x, 2)
    y2 = np.repeat(y, 2)
    xs = np.concatenate(([x[0]], x2[1:]))
    ys = np.concatenate(([y[0]], y2[:-1]))
    return xs, ys


def mask_where(x: np.ndarray, y: np.ndarray, keep: np.ndarray,
               drop: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """
    只保留 keep 为真的区段，其余置 NaN（配合 connect='finite' 断线）。

    drop 为真时该点也置 NaN —— 用于让相邻色块之间留一个缺口，
    避免填充区域连成一片。
    """
    xs = np.asarray(x, dtype=float).copy()
    ys = np.asarray(y, dtype=float).copy()
    bad = ~np.asarray(keep, dtype=bool)
    if drop is not None:
        bad |= np.asarray(drop, dtype=bool)
    xs[bad] = np.nan
    ys[bad] = np.nan
    return xs, ys


def quantize_colors(values: np.ndarray, levels: int = 24) -> np.ndarray:
    """
    把连续值量化成 levels 档，返回 0..levels-1 的整数索引。

    散点按速度着色时，逐点设 brush 会让 pyqtgraph 建上万个 QBrush 对象；
    分档后每档只建一个 ScatterPlotItem，7200 点也能瞬间画完。
    """
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return np.zeros(0, dtype=int)
    lo, hi = float(np.nanmin(v)), float(np.nanmax(v))
    if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-9:
        return np.zeros(len(v), dtype=int)
    idx = np.floor((v - lo) / (hi - lo) * levels).astype(int)
    return np.clip(idx, 0, levels - 1)
