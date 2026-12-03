"""
Mini sector（细分段）计算：把 S1/S2/S3 按赛道长度比例细分成 N 段。

为什么需要
----------
S1/S2/S3 太粗，一圈只有 3 个反馈点。赛车遥测惯例是切 20~30 个
mini sector（本项目取 25），这样每个弯、每段直道都有独立的用时对照，
能定位到「第 17 段慢了 0.12s」这个粒度。

**按赛道长度比例分，不按时间分**
--------------------------------
25 段要在三个 sector 里按**长度占比**分配（S1 占 36.8% 就分到
36.8%×25 ≈ 9.2 段）。这样每段的**物理位置**在各圈、各次会话里
完全一致 —— 快圈和慢圈的第 7 段指的是同一段路，用时才有可比性。
按时间分的话，慢圈每段时间都变长，第 7 段的物理位置就漂了。

长度占比的来源见 HANDOVER 6.36：sector 切换点的 `ncp` 就是累计
里程比例（实测与 `distanceTraveled` 交叉验证，monza 差 0~1 m）。

颜色规则
--------
和 S1/S2/S3 一致（`COL_HIST` 紫 / `COL_SESS` 绿 / `COL_SLOW` 黄），
但比较对象是**历史最快圈在同一 mini sector 的用时**：
    mini 用时 < 历史最快 → 紫（刷新）
    == 持平           → 绿
    > 历史最快         → 黄（更慢）
没有历史值（首次跑）→ 全部按绿处理，等同于"建立基准"。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

N_MINI = 25               # 默认细分数
N_SECTORS = 3


@dataclass
class MiniSector:
    """一个细分段。"""

    index: int            # 0..N-1
    sector: int           # 所属 sector（0/1/2）
    ncp_lo: float         # 起点的赛道进度
    ncp_hi: float
    t_lo: float           # 起止时刻（秒，相对圈首）
    t_hi: float
    duration: float       # 用时（秒）

    @property
    def width(self) -> float:
        return max(0.0, self.ncp_hi - self.ncp_lo)


@dataclass
class MiniSectorSet:
    """一圈的全部 mini sector + 与历史最快的对照。"""

    segments: list[MiniSector] = field(default_factory=list)
    alloc: list[int] = field(default_factory=list)   # 每个 sector 分到几段
    ref: list[float] = field(default_factory=list)   # 历史最快各段用时
    total: float = 0.0                               # 各段用时之和（≈圈速）

    @property
    def n(self) -> int:
        return len(self.segments)

    def deltas(self) -> list[float | None]:
        """
        每段相对历史最快的秒差（正=更慢）。无历史值时返回 None。
        """
        if len(self.ref) != self.n or not any(self.ref):
            return [None] * self.n
        out: list[float | None] = []
        for i, seg in enumerate(self.segments):
            r = self.ref[i] if i < len(self.ref) else 0.0
            out.append(None if r <= 0 else seg.duration - r)
        return out


# ------------------------------------------------------------------ 边界
def sector_bounds(lap, track: str = "") -> list[float] | None:
    """
    取一圈里 S1→S2、S2→S3 切换点的 ncp，返回 [0, b1, b2, 1]。

    只认"朝后走"的切换（`cur == (prev+1) % 3`）：圈末 sector 号会从
    2 回绕到 0，那次不是分段点，当成边界会把 S1 压成零宽
    （见 HANDOVER 6.18②）。

    **老存档回退**：2026-12-02 之前保存的 parsed 格式没有 `sector`
    字段（全是 0），这时按 `_SECTOR_BOUNDS` 的实测 ncp 边界估算
    （见 HANDOVER 6.16）。实测本项目里**所有 ≥2 有效圈的数据都是这种
    老存档**（圣保罗 9 圈、墨尔本 4 圈、Spa 4 圈），不回退的话
    mini sector 在多数场景根本不显示。
    """
    fs = lap.frames
    if len(fs) < 30:
        return None

    if len({f.sector for f in fs}) >= 2:
        # 有真实 sector 字段：用实测切换点
        marks: dict[int, float] = {}
        prev = fs[0].sector
        for f in fs[1:]:
            cur = f.sector
            if cur != prev and cur == (prev + 1) % N_SECTORS:
                marks.setdefault(cur, f.ncp)
            prev = cur
        if 1 in marks and 2 in marks:
            b1, b2 = marks[1], marks[2]
            if 0.0 < b1 < b2 < 1.0:
                return [0.0, float(b1), float(b2), 1.0]

    # 老存档：按赛道实测的 ncp 固定边界估算
    from .session import _SECTOR_BOUNDS, _SECTOR_BOUNDS_DEFAULT
    lo, hi = _SECTOR_BOUNDS_DEFAULT
    low = (track or "").lower()
    for key, bnd in _SECTOR_BOUNDS.items():
        if key in low:
            lo, hi = bnd
            break
    return [0.0, float(lo), float(hi), 1.0]


def allocate(n_mini: int, bounds: list[float]) -> list[int]:
    """
    把 n_mini 段按各 sector 的长度占比分配，返回每个 sector 的段数。

    用「最大余数法」保证总和精确等于 n_mini：
    先各取整数部分，剩下的分配给小数部分最大的。
    monza 实例：比值 9.21 / 7.64 / 8.15 → 取整 9/7/8=24，
    余 1 个给小数最大的 S2(0.64) → 9/8/8=25。
    """
    props = [bounds[i + 1] - bounds[i] for i in range(N_SECTORS)]
    raw = [p * n_mini for p in props]
    alloc = [int(np.floor(v)) for v in raw]
    rem = n_mini - sum(alloc)
    if rem > 0:
        order = sorted(range(N_SECTORS), key=lambda i: -(raw[i] - alloc[i]))
        for i in range(rem):
            alloc[order[i % N_SECTORS]] += 1
    elif rem < 0:
        # 极端情况（某段占比极小导致取整和超了）：从最大的削
        order = sorted(range(N_SECTORS), key=lambda i: alloc[i], reverse=True)
        for i in range(-rem):
            alloc[order[i % N_SECTORS]] -= 1
    return alloc


def _lap_time_at_ncp(ncp: np.ndarray, t: np.ndarray,
                     x: float) -> float:
    """按 ncp 线性插值出时刻。ncp 必须已单调化。"""
    return float(np.interp(x, ncp, t))


def build(lap, n_mini: int = N_MINI,
          ref: list[float] | None = None,
          track: str = "") -> MiniSectorSet | None:
    """
    给一圈算 n_mini 个 mini sector。

    ref   历史最快圈的**各 mini sector 用时**（长度须等于 n_mini）；
          传 None 表示没有历史值，此时 deltas() 全返回 None。
    track 赛道名，用于老存档（无 sector 字段）按实测边界回退切分。

    返回 None 表示这圈算不了（帧太少 / 边界不合理）。
    """
    bounds = sector_bounds(lap, track)
    if bounds is None:
        return None
    fs = lap.frames
    n = len(fs)

    # ncp 与时刻（相对圈首）
    ncp = np.asarray([f.ncp for f in fs], dtype=float)
    t = np.asarray([f.t - fs[0].t for f in fs], dtype=float)

    # ncp 必须单调递增才能插值。实测 ncp 有假回绕（HANDOVER 6.3），
    # 用累计最大值压平：回绕处保持不变，不会倒退。
    ncp = np.maximum.accumulate(ncp)
    if ncp[-1] <= 0:
        return None

    alloc = allocate(n_mini, bounds)

    # 每段的 ncp 边界
    edges: list[float] = []
    sec_of: list[int] = []
    for k in range(N_SECTORS):
        lo, hi = bounds[k], bounds[k + 1]
        cnt = alloc[k]
        if cnt <= 0:
            continue
        for i in range(cnt):
            edges.append(lo + (hi - lo) * i / cnt)
            sec_of.append(k)
    edges.append(1.0)

    segs: list[MiniSector] = []
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        ta = _lap_time_at_ncp(ncp, t, a)
        tb = _lap_time_at_ncp(ncp, t, b)
        segs.append(MiniSector(
            index=i, sector=(sec_of[i] if i < len(sec_of) else 0),
            ncp_lo=a, ncp_hi=b, t_lo=ta, t_hi=tb,
            duration=max(0.0, tb - ta)))

    out = MiniSectorSet(segments=segs, alloc=alloc,
                        ref=list(ref or []),
                        total=float(sum(s.duration for s in segs)))
    return out


# ------------------------------------------------------------------ 历史
def reference_from(best_set: MiniSectorSet | None) -> list[float]:
    """从一圈的 MiniSectorSet 提取各段用时，作为后续对照基准。"""
    if best_set is None or not best_set.segments:
        return []
    return [s.duration for s in best_set.segments]
