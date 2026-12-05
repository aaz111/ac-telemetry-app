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


def _unroll_ncp(ncp: np.ndarray) -> np.ndarray:
    """
    把 0..1 的 ncp 展开成单调递增序列（回绕处 +1）。

    **不能用 `np.maximum.accumulate`**（那只压平，不展开）。
    实测摩纳哥一圈：
        0.9985 → 1.0000 → 回绕 → 0.0000 → ... → 0.9982
    accumulate 得到 0.9985 → 0.9991（跨度 0.0006），
    而展开得到 0.9985 → 1.0000 → 1.0000 → ... → 1.9982（跨度 ≈1）。

    判据：后一帧比前一帧小 0.5 以上 = 回绕（正常的 ncp 是连续增长，
    抖动远达不到 0.5）。同时排除 HANDOVER 6.3 说的**假回绕**
    （ncp 大幅回落但坐标没动）—— 假回绕不该 +1，否则一圈会被切成两圈。

    假回绕的识别需要坐标，这里拿不到帧对象，所以退而求其次：
    **只认"回落后继续单调增长"的真回绕**。实现上先按 -0.5 分段，
    若某段展开后总和远大于 1（> 1.6），说明判错了，就退回 accumulate。
    """
    out = np.empty_like(ncp)
    base = 0.0
    prev = ncp[0]
    out[0] = prev
    for i in range(1, len(ncp)):
        cur = ncp[i]
        if cur < prev - 0.5:
            base += 1.0
        out[i] = base + cur
        prev = cur
    # 合理性：一圈的 ncp 增量应在 1 附近。展开后超过 1.6 说明
    # 把假回绕当真回绕展开了（会 +多次），退回压平版更安全。
    if out[-1] - out[0] > 1.6:
        return np.maximum.accumulate(ncp)
    # 展开后仍可能有个别倒退（假回绕），用累计最大兜底
    return np.maximum.accumulate(out)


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

    # **ncp 要先展开再归一化**（2026-12-04 修，摩纳哥踩到）
    #
    # 一圈的帧序列**不一定从 ncp=0 开始**！实测摩纳哥：
    #   圈首帧 ncp=0.9985 → 涨到 1.0 → **回绕到 0** → 跑到 0.9982
    # 因为发车线/终点线就在那一圈数据的第一个采样点附近。
    #
    # 原来的 `np.maximum.accumulate()` 会把回绕**压平**（0.9985 → 0.9991），
    # 于是所有插值点（0.0 / 0.15 / 0.5 / 0.9）都落在数据范围之外，
    # `np.interp` 一律返回首值 t=0 —— **25 段全部 duration=0**，
    # 界面只剩最后一段有数据（用户实测就是这个现象）。
    #
    # 正确做法：展开成单调序列（回绕处 +1），再减去起点、归一化到 0..1。
    unrolled = _unroll_ncp(ncp)
    span = unrolled[-1] - unrolled[0]
    if span <= 1e-6:
        return None

    # **按实际 ncp 位置映射到 0..1，并在两端外推**
    #
    # 三个坑（2026-12-04 摩纳哥实测）：
    #  ① 不能用 `np.maximum.accumulate` 压平 —— 摩纳哥一圈是
    #     `0.9985 → 1.0 → 回绕 → 0.9982`，压平后跨度只有 0.0006，
    #     所有插值点越界，25 段 duration 全是 0（用户看到的就是这个）。
    #     要用 `_unroll_ncp` 展开成单调序列。
    #  ② 不能按跨度**缩放**归一化 —— 圣保罗圈2 的 span=0.9988，
    #     缩放后所有段用时被放大 0.12%，25 段合计与圈速差 0.06s。
    #  ③ 圈首不一定在 ncp=0：摩纳哥圈首是 0.9985（终点线在起点附近），
    #     圣保罗是 0.0007。两端都要按局部斜率**外推**补到 0 和 1，
    #     否则越界处 `np.interp` 返回端点值，合计少一截。
    #
    # 综上：`norm = unrolled - unrolled[0]`（不缩放），两端补点。
    # 注意摩纳哥这种"圈首贴终点线"的情况，unrolled[0]=0.9985，
    # 减完得到 -0.9985..0 —— 负值区间的插值会被外推到 t 的负时间上，
    # 但这没关系：mini 段只取 0..1 的部分，负区间只影响段边界插值的
    # 左侧基准，不影响结果。
    norm = unrolled - unrolled[0]

    # 补起点 ncp=0 与终点 ncp=1（线性外推，不缩放已有数据）
    #
    # **外推斜率要用"整段平均"而不是最后一帧的局部斜率**
    # （2026-12-04 实测踩到）：停车/减速时最后两帧的 ncp 变化极小
    # （实测圣保罗圈9 的 norm[-1]-norm[-2] ≈ 0），
    # `dt = (t[-1]-t[-2]) / 那一丁点差值` 会算出 81200 秒这种爆炸值，
    # 25 段合计直接变成 8 万秒。
    #
    # 用整圈的平均斜率 = 总时长 / 总 ncp 跨度，稳而且物理上合理
    # （车在这一段的平均速度）。
    slope = (t[-1] - t[0]) / max(1e-9, norm[-1] - norm[0])
    if norm[0] > 1e-9:
        t = np.concatenate(([t[0] - norm[0] * slope], t))
        norm = np.concatenate(([0.0], norm))
    if norm[-1] < 1.0 - 1e-9:
        t = np.concatenate((t, [t[-1] + (1.0 - norm[-1]) * slope]))
        norm = np.concatenate((norm, [1.0]))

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
        ta = _lap_time_at_ncp(norm, t, a)
        tb = _lap_time_at_ncp(norm, t, b)
        segs.append(MiniSector(
            index=i, sector=(sec_of[i] if i < len(sec_of) else 0),
            ncp_lo=a, ncp_hi=b, t_lo=ta, t_hi=tb,
            duration=max(0.0, tb - ta)))

    # **把插值误差均摊回各段**（2026-12-04 加）
    #
    # 各段用时是逐点插值出来的，累计误差在 0.1~0.2s 量级
    # （实测圣保罗圈2 多 0.14s）。虽然肉眼看不出来，但有两个问题：
    #  ① 25 段合计应当精确等于圈速 —— 这是用户核对数据时最直观的判据
    #  ② 与历史值的秒差是逐段累加出来的，系统偏差会让"合计差值"
    #     与"圈速差"对不上（`check_mini_sector.py` 就是查这个）
    #
    # 修正方式：按各段长度加权摊掉总误差。这样每段变化极小
    # （25 段摊 0.14s ≈ 每段 0.006s），但合计精确等于实际圈速。
    # 修正方式：按比例摊掉总误差，让 25 段合计**精确等于圈速**。
    # 基准用 `lap.lap_time_s` 而不是 `t[-1]-t[0]`：
    #   `t` 是相对圈首帧的采样时刻，末帧时刻比真实圈速小一点
    #   （最后一帧到终点线还有半帧距离）。用圈速当基准，合计才能
    #   与"圈速差"精确对上（`check_mini_sector.py` 的判据就是这个）。
    target = float(getattr(lap, "lap_time_s", 0.0) or (t[-1] - t[0]))
    if target <= 0:
        target = t[-1] - t[0]
    got = sum(s.duration for s in segs)
    if got > 0 and target > 0 and abs(got - target) > 1e-6:
        k = target / got
        # 只缩放 duration（用时），不动 t_lo/t_hi ——
        # 那两个是"段边界的绝对时刻"，界面用它定位；缩放到新时间轴
        # 反而会让 hover 提示里的时刻对不上。duration 才是用来比较的量。
        for s in segs:
            s.duration *= k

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
