"""
会话加载与圈次分割。

关键难点（7 轮实测摸索出来的）：
  1. normalizedCarPosition 会出现【假回绕】—— ncp 大幅回落但坐标没动，
     必须用坐标距离过滤，否则会把一圈切成多段。
  2. 圈边界应结合 completedLaps 变化 + 坐标闭合双判据。
  3. brakeTemp 在换胎时会瞬间重置（488℃ -> 16℃），做热分析要标记。
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .structures import (Graphics, Physics, Static, parse_graphics,
                         parse_physics, parse_static)


@dataclass(slots=True)
class Frame:
    """一帧的扁平化数据，便于绘图消费。"""
    t: float = 0.0          # 采样相对时间 s
    kmh: float = 0.0
    rpm: int = 0
    gear: int = 0
    gas: float = 0.0
    brake: float = 0.0
    steer: float = 0.0
    ncp: float = 0.0        # 0..1 赛道进度
    dist: float = 0.0       # 累计里程 m
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    # ERS
    ersCharge: float = 0.0
    ersCharging: int = 0
    ersPowerLevel: int = 0
    ersRecoveryLevel: int = 0
    # 状态
    lap: int = 0            # 所属圈号（从 1 开始；0 = 出场圈）
    inPit: int = 0
    inPitLane: int = 0
    flag: int = 0
    penalty: float = 0.0
    # 分段（graphics.currentSectorIndex / lastSectorTime）
    sector: int = 0         # 当前处于第几段，0 起
    lastSectorMs: int = 0   # 【上一段】的用时 ms（切换瞬间才更新成刚结束那段）
    # 加速度（来自 physics.accG，单位 g）
    accGx: float = 0.0      # 横向
    accGy: float = 0.0      # 垂直
    accGz: float = 0.0      # 纵向
    # 车身姿态（2026-12-08 新增，来自 physics）
    #
    # 为什么单独加这三个
    # ----------------
    # 之前只有 accG（加速度），那是"力"不是"姿态"：刹车时 accGz 变大
    # 说明在减速，但**看不出车头低了多少**。姿态角是车身的几何状态，
    # 用来判断悬挂软硬、配重、下压力是否正常：
    #   pitch 负=点头（刹车）、正=抬头（加速）—— 单位 rad
    #   roll  过弯侧倾，配合 accGx 能看出侧倾刚度
    #   heading 车身朝向，与轨迹切向的差就是**漂移角**（甩尾量）
    #
    # ⚠ 单位是**弧度**，不是度（AC 原始值）。画图时自行换算。
    # ⚠ 老存档（parsed 格式，v2.3.3 之前）没有这三个键，读出来是 0.0 ——
    #   0 是合法值（水平），所以不能靠"==0"判缺数据，
    #   要用 `has_attitude` 判断（见 Session 的属性）。
    pitch: float = 0.0
    roll: float = 0.0
    heading: float = 0.0
    # 四轮滑移率（physics.wheelSlip，顺序：左前 右前 左后 右后）
    # 0=纯滚动，5=完全打滑（2026-12-26 用户校正阈值；AC 原始值可到 10+）。
    # **这是判断轮胎是否超出抓地极限的直接依据**，
    # 比 accG 更能说明"车还有没有余量"。
    wheelSlip: tuple[float, ...] = ()
    # 轮胎（顺序：左前 右前 左后 右后）
    tyresPressure: tuple[float, ...] = ()
    tyresCoreTemp: tuple[float, ...] = ()
    tyresTempI: tuple[float, ...] = ()
    tyresTempM: tuple[float, ...] = ()
    tyresTempO: tuple[float, ...] = ()
    tyresWear: tuple[float, ...] = ()
    brakeTemp: tuple[float, ...] = ()
    # 派生
    accel: float = 0.0      # 纵向加速度 m/s^2（由速度微分）
    # 游戏内计时（graphics.completedLaps / iLastTime）
    #
    # **这是圈边界的权威来源**（2026-12-04 接入）。为什么必须用它：
    # 纽北 touristenfahrten 这类布局**起终点不重合**，且中间强制经过
    # 维修区（实测占 4.4% 帧，位于 ncp 0.92~0.94）。AI 中心线不经过
    # 那段维修区，所以拿 AI 线首尾距离（1.5 m）判"闭环"是错的；
    # 而 ncp 恰好是游戏按自身 spline 算的，回绕处看着正常，
    # 实际圈速却要靠游戏计时才对。
    #
    # completedLaps：游戏认定的已完成圈数（含从 0 开始的递增）
    # lastLapMs  ：游戏报告的【上一圈】圈速，毫秒（iLastTime）
    completedLaps: int = -1
    lastLapMs: int = 0


@dataclass
class Lap:
    """一圈的数据。"""
    index: int = 0                  # 圈号，1 起
    start_frame: int = 0
    end_frame: int = 0
    lap_time_s: float = 0.0         # 实测用时
    reported_ms: int = 0            # 游戏报告的圈速 ms
    valid: bool = True              # 是否有效圈（无回绕/无进站）
    frames: list[Frame] = field(default_factory=list)

    @property
    def n_samples(self) -> int:
        return len(self.frames)

    @property
    def has_ers(self) -> bool:
        return any(f.ersCharge > 0 or f.ersCharging for f in self.frames)

    def sectors(self, track: str = "") -> list[float]:
        """本圈 S1/S2/S3 用时（秒），跑完的段才有值。"""
        return lap_sectors(self, track=track)

    @property
    def is_pit_lap(self) -> bool:
        """
        是否维修区圈：本圈有相当比例的帧处于维修区。

        阈值 5%。实测依据：
          - 正常比赛圈：0%（monza 第2圈、spa 全部圈）
          - 路过维修区入口：race_raw 第2圈 110/3709 = 3%，且集中在
            ncp 0.983~1.0 的最后一个弯，属于赛道布局，不是进站
          - 真正进站：pit_brake 第2/3圈 19%，monza 出场圈 7.8%
        """
        fs = self.frames
        if not fs:
            return False
        n = sum(1 for f in fs if f.inPit or f.inPitLane)
        return n > max(10, len(fs) * 0.05)

    def integrity(self, track_length: float = 0.0) -> str:
        """
        圈的数据完整性诊断，返回空串表示没问题。

        为什么需要这个：`meta.valid` 和 `Lap.valid` 都只反映"游戏认为这圈有效"，
        抓不到瞬移/暂停/重载造成的假圈。实测踩到：
          melbourne 的一份单圈存档圈速 40.376s、赛道 5241m，
          平均 467 km/h —— 物理上不可能。查下来 ncp 在 15.0s 处
          从 0.0000 直接跳到 0.8892、坐标从 (0,0) 跳到 (320,689)，
          实际只跑了 577 m。这是模拟器暂停/重载时抓到的残圈，
          meta.valid 却标了 true，结果污染了历史最快记录。

        判据只用"整圈层面"的量，不用单帧位移：
        30Hz 采样有抖动，正常圈也会出现 2~7 m 的单帧跳变
        （实测 monza 正常圈就有 7 m / 33ms），拿单帧判会误杀。

        **有游戏圈速时以游戏计时优先**（2026-12-04 加）
        -------------------------------------------------
        纽北 touristenfahrten 这类布局**起终点不重合**、且中间强制经过
        维修区。这种赛道上 ncp 覆盖率、里程与"赛道长度"的对应关系都
        不可靠（赛道长度是按 ideal line 量的，而实际跑的是含维修区的
        另一条路径）。只要本圈有游戏报告的圈速（`reported_ms`/`lastLapMs`）
        且它与实测段时长吻合，就认为数据完整 —— 这是游戏自己计时的结论，
        比任何几何推断都可靠。

        几何判据（ncp/里程/速度）只在**没有游戏圈速**时才用，
        用来拦老存档里的瞬移假圈。
        """
        fs = self.frames
        if len(fs) < 10:
            return "帧数太少"

        # ⓿ 有游戏圈速：与实测段时长吻合即视为完整
        #
        # **只认 `self.reported_ms`，不要在这里再扫 `f.lastLapMs`** ——
        # 残段（只跑了半圈就断掉）的帧里仍残留着上一圈的圈速值，
        # 扫出来会把它误判成完整。
        #
        # 容差取 20%：起终点不重合的赛道上，实测 wall-clock 时长天然
        # 比游戏圈速长很多（纽北 touristenfahrten 实测差 10.5~10.8%，
        # 因为起点到终点之间那段路不计时）。20% 只是兜底护栏，
        # 真正的完整性判定由 `_build_laps` 的 `closed` 标志负责。
        if self.reported_ms > 0 and self.lap_time_s > 0:
            reported = self.reported_ms / 1000.0
            rel = abs(self.lap_time_s - reported) / reported
            if rel <= 0.20:
                return ""
            return (f"段时长 {self.lap_time_s:.1f}s 与游戏圈速 "
                    f"{reported:.1f}s 差 {rel*100:.0f}%")

        # ① ncp 覆盖率：一整圈应该走完 0..1
        ncp_vals = [f.ncp for f in fs]
        span = max(ncp_vals) - min(ncp_vals)
        if span < 0.95:
            return f"赛道进度只覆盖 {span*100:.0f}%"

        if track_length <= 100:
            return ""

        # ② 实际行驶里程：走完一圈应接近赛道长度
        #    （逐帧位移累加，抖动会略微高估，所以下界放宽到 85%）
        d = 0.0
        for a, b in zip(fs, fs[1:]):
            d += math.sqrt((a.x - b.x) ** 2 + (a.z - b.z) ** 2)
        if d < track_length * 0.85:
            return f"实际行驶 {d:.0f} m / 赛道 {track_length:.0f} m"

        # ②b 里程**明显超过**赛道长度 → 这一圈里混进了出场段/额外路段。
        #
        # 2026-12-04 加。实测 monza 首圈：从维修区出发跑到终点，
        # ncp 覆盖 95.7%、里程 8952 m（赛道 5759 m，**155.5%**）、
        # 7.8% 的帧在维修区。只看"里程够不够"会把它判成有效圈，
        # 但它不是干净的一圈 —— 圈速 141.834s 比真正的圈速 85.366s
        # 慢了 66 s，混进历史记录会污染数据。
        #
        # 上界取 115%：正常圈的抖动只会高估 1~2%（实测 monza 圈2
        # 是 100.0%），跑出去再回来才可能多出几十个百分点。
        if d > track_length * 1.15:
            return (f"实际行驶 {d:.0f} m / 赛道 {track_length:.0f} m"
                    f"（{d / track_length * 100:.0f}%，疑似含出场段）")

        # ③ 平均速度：超过 400 km/h 一定不是正常跑出来的
        if self.lap_time_s > 0:
            avg = track_length / self.lap_time_s * 3.6
            if avg > 400:
                return f"平均速度 {avg:.0f} km/h 不合物理"

        return ""

    # -- 分段时间线 ---------------------------------------------------
    def resample_by_progress(self, n: int = 600) -> dict:
        """
        把本圈按【赛道进度 ncp】重采样到 n 个等距点。

        这是多圈对比的正确做法：不同圈的车速不同，按时间对齐会把
        同一弯道错开；按 ncp 对齐才能让相同弯道落在同一 x 位置。

        圈边界处 ncp 会回绕，这里先把 ncp 展开成单调序列。
        """
        fs = self.frames
        if len(fs) < 2:
            return {}
        xs, datas = _unroll_ncp(fs)
        if len(xs) < 2:
            return {}
        return {"ncp": xs, "frames": datas, "n": n}


def _unroll_ncp(fs: list[Frame]) -> tuple[list[float], list[Frame]]:
    """把 ncp 序列摊开成单调递增，并剔除回绕造成的跳变。"""
    xs: list[float] = []
    fs_out: list[Frame] = []
    base = 0.0
    prev = fs[0].ncp
    for f in fs:
        v = f.ncp
        if v < prev - 0.5:
            base += 1.0
        xs.append(base + v)
        fs_out.append(f)
        prev = v
    return xs, fs_out


def _ncp_filter_mask(fs: list["Frame"]) -> list[bool]:
    """识别「开头等待段 / ncp 不正常归零段 / 圈尾残余帧」，返回保留掩码。

    用户 2026-12-26/27 要求（pikes 实测）：
      ① 开头长时间 ncp≈0 的等待段也过滤掉：发车前静止（坐标可能是 (0,0)
         或起点等待区），pikes 实测 7.6~48 s；短于 15 帧且 <0.5 s 的起步抖动
         不算等待段，保留。
      ② 本圈已离开 0 后 ncp 掉回 ≈0 一段、随后又回升超过离开前水平 →
         不正常归零段（pikes 222036：ncp 0.062→0 保持 31.2 s、坐标瞬移
         1006 m 回起点重跑；195600：ncp 0.01827→0（跳 322 m）后接回 0.001
         继续跑）。恢复值 ≥ 离开前值的 50%（假回绕，如 0.5→0→0.5）只过滤
         归零平台；恢复值远低于离开前值（回起点重跑）过滤「离开 0 后的
         预跑段（视为未完成圈）+ 跳变/归零平台」，后面 0→1 完整跑完的那一圈
         由 `_filter_ncp_anomalies` 保留并判为有效圈。
      ③ 圈尾残余帧：时间跳变 > 1 s 且坐标跳变 > 100 m、之后 ncp 不再推进
         （车辆已回起点/进入下一段等待，被切到本圈末尾；pikes 220428 lap1
         末尾 4 帧从终点跳回起点 9050 m）→ 过滤该尾段。
      * 圈尾 1→0 的正常回绕、圈首 ncp 不在 0 的圈（摩纳哥 0.9985）保持不动。

    返回与 fs 等长的布尔列表，True=保留、False=过滤。
    """
    n = len(fs)
    keep = [True] * n
    if n < 10:
        return keep
    ncp = [f.ncp for f in fs]

    def is_zero(v: float) -> bool:
        return math.isfinite(v) and v <= 0.0001

    # ---- ① 开头长时间 ncp≈0 的等待段
    k0 = 0
    while k0 < n and is_zero(ncp[k0]):
        k0 += 1
    if 0 < k0 < n:
        dur = fs[k0].t - fs[0].t
        if k0 >= 15 or dur >= 0.5:
            for k in range(0, k0):
                keep[k] = False
    if k0 >= n:
        # 整圈 ncp≈0（静止数据）：不动
        return keep

    # ---- ③ 圈尾残余帧（先算出来，② 只在它之前扫描）
    tail_from = n
    for i in range(k0, n - 1):
        a, b = fs[i], fs[i + 1]
        if (b.t - a.t) > 1.0 and math.hypot(b.x - a.x, b.z - a.z) > 100.0:
            rest = ncp[i + 1:]
            if max(rest) - min(rest) <= 0.01:
                tail_from = i + 1
                for k in range(tail_from, n):
                    keep[k] = False
                break
    limit = tail_from

    # ---- ② 中段不正常归零
    i = k0
    run_start = k0
    while i < limit:
        j = i
        while j < limit and not is_zero(ncp[j]):
            j += 1
        if j >= limit:
            break
        e = j
        while e < limit and is_zero(ncp[e]):
            e += 1
        if e >= limit:
            # 归零直到数据结束 → 正常圈尾回绕/结束，不处理
            break
        leave_val = ncp[j - 1]
        if leave_val <= 0.01:
            i = e
            continue
        later_max = max(ncp[e:limit]) if e < limit else 0.0
        if later_max <= leave_val + 0.01:
            # 之后回不到离开前进度 → 正常圈尾，不处理
            break
        if leave_val > 0 and ncp[e] >= leave_val * 0.5:
            # 假回绕后接回原进度（恢复值接近离开前值，如 0.5→0→0.5）：
            # 只过滤归零平台
            for k in range(j, e):
                keep[k] = False
            i = e
            continue
        # 车辆回起点重跑（恢复值远低于离开前进度，如 0.062→0.0002、
        # 0.018→0.0001）：过滤 预跑段（未完成圈）+ 跳变/归零平台，
        # 后面从 0→1 完整跑完的那一圈保留（并在加载层判为有效圈）
        for k in range(run_start, e):
            keep[k] = False
        run_start = e
        i = e
    return keep

def _filter_ncp_anomalies(sess: "Session") -> None:
    """加载完成后按圈过滤 ncp 不正常归零段的帧（见 `_ncp_filter_mask`）。

    过滤在**加载层**做一次：姿态/滑移率、赛道轨迹、进度轴、弯道底纹、
    弯速、mini sector 等所有下游功能都只看到干净的数据，不必各自再判。
    帧被删除后时间轴会出现一段空洞（如 pikes 的 7.6s→68.1s），
    `ui/qt_plots._PlotBox.plot` 会在时间轴上按大间隙断开曲线。
    """
    changed = False
    removed_ids: set[int] = set()
    for lap in sess.laps:
        fs = lap.frames
        if len(fs) < 10:
            continue
        keep = _ncp_filter_mask(fs)
        if all(keep):
            continue
        new_fs = [f for f, k in zip(fs, keep) if k]
        for f, k in zip(fs, keep):
            if not k:
                removed_ids.add(id(f))
        if not new_fs:
            continue
        lap.frames = new_fs
        # 规则（用户 2026-12-27）：只保留「归零后重新从 0 完整跑到 1」的
        # 那一圈作为有效圈；前面的等待/预跑/跳变段已删。没有游戏圈速时
        # 圈速按剩余帧时长重算；原本被判无效（例如之前含乱跳导致里程
        # 超标）但过滤后 ncp 完整 0→1 的圈恢复为有效圈。
        if lap.reported_ms <= 0:
            lap.lap_time_s = float(new_fs[-1].t - new_fs[0].t)
        _first = float(new_fs[0].ncp)
        _last = float(new_fs[-1].ncp)
        if not lap.valid and _first <= 0.01 and _last >= 0.99:
            if (lap.integrity(sess.track_length) == ""
                    and lap.lap_time_s > 5):
                lap.valid = True
        changed = True
    if not changed:
        return
    # 顶层帧序列同步剔除；再按新序列重算每圈 start_frame/end_frame
    sess.frames = [f for f in sess.frames if id(f) not in removed_ids]
    pos_of = {id(f): i for i, f in enumerate(sess.frames)}
    for lap in sess.laps:
        idxs = [pos_of.get(id(f)) for f in lap.frames]
        idxs = [i for i in idxs if i is not None]
        if idxs:
            lap.start_frame, lap.end_frame = idxs[0], idxs[-1]


def interp_at_progress(lap: "Lap", n_points: int = 600) -> dict[str, list[float]]:
    """
    把一圈重采样到 n_points 个等距赛道进度点，返回各通道数组。

    用 np.interp 线性插值；ncp 先摊开成单调序列。
    """
    import numpy as np

    fs = lap.frames
    if len(fs) < 3:
        return {}
    xs, fs2 = _unroll_ncp(fs)
    xs = np.asarray(xs, dtype=float)
    # 去掉重复的 x（停车时 ncp 不变），否则 interp 会报错
    keep = np.concatenate(([True], np.diff(xs) > 1e-9))
    xs = xs[keep]
    fs2 = [f for f, k in zip(fs2, keep) if k]
    if len(xs) < 3:
        return {}

    grid = np.linspace(xs[0], xs[-1], n_points)

    def col(getter):
        v = np.asarray([getter(f) for f in fs2], dtype=float)
        return np.interp(grid, xs, v)

    def col_hold(getter):
        """阶梯量（挡位）用最近邻，不能线性插值出 1.76 挡这种值。"""
        v = np.asarray([getter(f) for f in fs2], dtype=float)
        idx = np.searchsorted(xs, grid)
        idx = np.clip(idx, 0, len(xs) - 1)
        # 取更近的一侧
        left = np.clip(idx - 1, 0, len(xs) - 1)
        use_left = np.abs(grid - xs[left]) < np.abs(xs[idx] - grid)
        return np.where(use_left, v[left], v[idx])

    return {
        # **进度轴的 X 必须归一化到 0..100，不能取模**
        #
        # `grid` 是**展开值**（`_unroll_ncp` 后可能从 0.9985 到 1.9985，
        # 也可能从 1.9985 到 2.9985）。原来写 `grid - np.floor(grid)`，
        # 每跨过一个整数就掉回 0，导致 X 序列**非单调**
        # （0.9985 → 0.9999 → 0.0001 → ...）—— 曲线画成锯齿，
        # 填充多边形的顶点乱连，界面上就是"色块填充错乱"（摩纳哥实测）。
        #
        # 正确做法：减去首值、除以跨度，线性映射到 0..1。
        # 这样 X 一定单调递增，且首尾正好是 0 和 1。
        "ncp": ((grid - grid[0]) /
                max(1e-12, grid[-1] - grid[0])),
        "x": grid,
        "kmh": col(lambda f: f.kmh),
        "rpm": col(lambda f: f.rpm),
        "gear": col_hold(lambda f: f.gear),
        "gas": col(lambda f: f.gas * 100),
        "brake": col(lambda f: f.brake * 100),
        "steer": col(lambda f: f.steer),
        "ers": col(lambda f: f.ersCharge * 100),
        "ers_pwr_lv": col_hold(lambda f: f.ersPowerLevel),
        "ers_rec_lv": col_hold(lambda f: f.ersRecoveryLevel),
        "t": col(lambda f: f.t - fs[0].t),
    }


@dataclass
class Session:
    """一次完整记录。"""
    path: str = ""
    static: Static = field(default_factory=Static)
    frames: list[Frame] = field(default_factory=list)
    laps: list[Lap] = field(default_factory=list)
    rate_hz: float = 30.0
    duration_s: float = 0.0
    # static 的原始字节（hex）。保存单圈文件时必须带上它，否则回放时
    # 认不出赛道和车辆（见 6.6）。载入时从 rec["static_hex"] 填进来。
    static_hex: str = ""
    # 诊断
    warnings: list[str] = field(default_factory=list)
    # 姿态数据的来源（2026-12-08）。空串 = 这份数据**没有**姿态字段，
    # 非空 = 有（值是 "raw" / "parsed"）。为什么不用"值是否为 0"判断，
    # 见 `has_attitude` 的说明 —— 水平直道上 pitch/roll 本来就接近 0。
    attitude_source: str = ""
    # 四轮滑移率的来源（同上，值是 "raw" / "parsed"）
    wheel_slip_source: str = ""

    # -- 识别 ---------------------------------------------------------
    @property
    def track_name(self) -> str:
        t = self.static.track or "(未知)"
        cfg = self.static.trackConfiguration
        return f"{t} / {cfg}" if cfg else t

    @property
    def car_name(self) -> str:
        return self.static.carModel or "(未知)"

    @property
    def track_length(self) -> float:
        return self.static.trackSplineLength

    @property
    def is_hybrid(self) -> bool:
        return self.static.hasHybrid

    @property
    def has_attitude(self) -> bool:
        """
        这份数据有没有车身姿态（pitch/roll/heading）。

        ⚠ **不能用"值是否为 0"判断**（2026-12-08）
        ----------------------------------------
        水平直道上 pitch/roll 本来就接近 0，heading 也可能恰好为 0。
        而 v2.3.3 之前的 parsed 存档**根本没有这三个键**，读出来也是 0.0。
        两者数值一样，含义完全不同 —— 前者是真数据，后者是缺数据。

        所以判据只能是"文件里有没有记录过"：parsed 格式看 `parsed` 里
        有没有 `pitch` 键（载入时记进 `attitude_source`）；
        raw 格式必然有（physics 结构体里就有），恒为 True。
        """
        return bool(getattr(self, "attitude_source", ""))

    @property
    def has_wheel_slip(self) -> bool:
        """这份数据有没有四轮滑移率（判据同 `has_attitude`）。"""
        return bool(getattr(self, "wheel_slip_source", ""))

    def summary(self) -> dict:
        return {
            "车": self.car_name,
            "赛道": self.track_name,
            "赛道长度": f"{self.track_length:.1f} m",
            "采样率": f"{self.rate_hz:.0f} Hz",
            "时长": f"{self.duration_s:.1f} s",
            "帧数": len(self.frames),
            "圈数": len(self.laps),
            "最快圈": self.best_lap_time_text(),
            "混合动力": "是" if self.is_hybrid else "否",
            "DRS": "有" if self.static.hasDRS else "无",
        }

    def best_lap_time_text(self) -> str:
        """最快圈文案。会跳过完整性校验不通过的圈（瞬移假圈）。"""
        best = None
        for l in self.laps:
            if not l.valid or l.lap_time_s <= 5:
                continue
            if l.integrity(self.track_length):
                continue
            if best is None or l.lap_time_s < best:
                best = l.lap_time_s
        if best is None:
            return "-"
        return fmt_laptime(best)


def fmt_laptime(sec: float) -> str:
    if sec <= 0:
        return "-"
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m}:{s:06.3f}"


def fmt_sector(sec: float) -> str:
    """分段时间：不足 1 分钟只显示秒（31.633），超过则显示 1:05.123。"""
    if sec <= 0:
        return "-"
    if sec < 60:
        return f"{sec:.3f}"
    return fmt_laptime(sec)


def lap_sectors(lap: "Lap", lap_tail: list["Frame"] | None = None,
                track: str = "") -> list[float]:
    """
    本圈 S1/S2/S3 用时（秒），跑完的段才有值。

    2026-12-26：加**按圈缓存**（`_sectors_cache`）—— 一圈 2 万帧逐帧扫
    `lastSectorMs` 一次约 25 ms；打开文件时 `_update_records`、`_fill_laps`
    以及切换跨文件开关都会反复对同一圈算，pikes peak（108 弯 / 8 圈）实测
    光这项就 1s+。缓存键含 track 与 tail 的首帧 id / 长度 / 末帧 lastSectorMs，
    帧数据本身在会话内不变，所以缓存不会脏。
    """
    try:
        if lap_tail:
            key = (track, id(lap_tail[0]), len(lap_tail),
                   lap_tail[-1].lastSectorMs, round(lap_tail[0].t, 3))
        else:
            key = (track, 0, 0, -1, 0.0)
        cache = getattr(lap, "_sectors_cache", None)
        if cache is None:
            cache = {}
            lap._sectors_cache = cache
        if key in cache:
            return list(cache[key])
        res = _lap_sectors_calc(lap, lap_tail, track)
        cache[key] = list(res)
        return list(res)
    except Exception:
        return _lap_sectors_calc(lap, lap_tail, track)


def _lap_sectors_calc(lap: "Lap", lap_tail: list["Frame"] | None = None,
                      track: str = "") -> list[float]:
    """
    取一圈各分段的用时，按 S1..Sn 顺序返回，跑完的段才填值，否则 0.0。

    AC 的 graphics.lastSectorTime 语义容易搞错：
    它保存的是【刚结束那一段】的用时（ms），只在 sector 切换的瞬间更新。
    所以一圈内它依次变成 S1、S2、S3 的用时。

    三个坑（都实测确认过）：
      1) 只有【本圈内发生的切换】才算数。出场圈/中断圈会跨边界，
         lastSectorTime 里带的是上一圈残留值，直接读会张冠李戴
         （实测第 1 圈读出 40.198s 这种别人的时间）。
      2) 圈末段（通常 S3）的用时是在【下一圈开头几帧】才写进来的，
         那时 sector 已回绕成 0，落点在第 1~2 帧不固定，所以扫整个 lap_tail。
      3) 老存档（2026-12-02 之前保存的 parsed 格式）没有 sector 字段，
         这时退回用 ncp 的固定边界反推，精度略差但能出数。
    """
    fs = lap.frames
    if len(fs) < 10:
        return []

    # 本圈按顺序走过的段号
    order: list[int] = []
    for f in fs:
        if not order or order[-1] != f.sector:
            if f.sector not in order:
                order.append(f.sector)
    if not order:
        return []

    # 从"本圈第一个段"开始，段号应连续递增（允许从任意段开始）
    first = order[0]
    expected = [first]
    k = first + 1
    while len(expected) < 3:
        expected.append(k % 3)
        k += 1

    # 扫 lastSectorMs 变化点，只认落在本圈段序列上的
    #
    # 合理性判据（关键）：某段的用时必须 <= 该段实际经过的时间 + 1s 容差。
    # 分段计时不可能比墙上时间长；一旦超过，就说明那是上一圈带过来的残留值。
    # 实测三个反例：
    #   race_raw 第2圈 t=42.4s 才切到 S2，却读出 46.965s（上一圈残留）
    #   monza   第3圈是 12.7s 中断圈，却读出 26.253s（上一圈 S3）
    #   正常圈不受影响：S1 实际跑 31.6s，读到的 31.662s 正好吻合
    out: dict[int, float] = {}
    seg_start_t = fs[0].t          # 当前段的起点时刻
    prev_ms = fs[0].lastSectorMs
    for i in range(1, len(fs)):
        cur = fs[i].lastSectorMs
        if cur != prev_ms and cur > 0:
            done = fs[i - 1].sector          # 切换前所在的段 = 刚跑完的段
            elapsed = fs[i].t - seg_start_t  # 该段实际经过的时间
            if done in order and cur / 1000.0 <= elapsed + 1.0:
                out[done] = cur / 1000.0
            seg_start_t = fs[i].t            # 进入新段
            prev_ms = cur

    # 最后一圈段（通常是 S3）的用时，是在【下一圈开头几帧】才写进来的：
    # 那时 sector 已经回绕成 0，但 lastSectorMs 变成了上一圈末段的用时。
    # 实测落点不固定：sf70h 墨尔本在第1帧，sf26 纽北在第2帧，
    # 所以扫描整个 tail 而不是只看某一帧。
    if len(out) < 3 and lap_tail:
        last_sec = fs[-1].sector
        base_ms = fs[-1].lastSectorMs
        if last_sec in order:
            for f in lap_tail:
                if f.lastSectorMs > 0 and f.lastSectorMs != base_ms:
                    out[last_sec] = f.lastSectorMs / 1000.0
                    break

    if out:
        return [out.get(s, 0.0) for s in range(3)]

    # 有 sector 字段但一段都没跑完（中断圈/出场圈）：不猜，返回空。
    # 只有完全没有 sector 字段的老存档才退回按 ncp 切分。
    if any(f.sector or f.lastSectorMs for f in fs):
        return []

    # 老存档回退：没有 sector 字段，用 ncp 的固定边界切三段。
    return _sectors_from_ncp(lap, track)


# 实测分段边界（ncp），键为赛道名关键字
_SECTOR_BOUNDS: dict[str, tuple[float, float]] = {
    "monza": (0.368, 0.674),
    "nurburgring": (0.286, 0.645),
    "melbourne": (0.315, 0.558),
    "spa": (0.34, 0.66),          # 未实测，按通用三分法估计
}
_SECTOR_BOUNDS_DEFAULT = (1 / 3, 2 / 3)


def _sectors_from_ncp(lap: "Lap", track: str = "") -> list[float]:
    """
    老存档回退：按 ncp 边界把一圈切三段并累加时间。

    **必须用展开后的 ncp**（2026-12-04 修，纽北实测）

    一圈的 ncp 序列从任意位置开始，可能先涨到 1.0 再回绕到 0：

        纽北 touristenfahrten：0.8692 → 1.0 → 0.0 → 0.8691

    用**原始 ncp** 跟 `lo`/`hi` 比会错得很离谱：ncp<0.333 的那 3250 帧
    其实是"圈尾之后 / 圈首之前"的部分，却被算进 S1 —— 实测 S1 得到
    108.338s，而真实值应该是 118.130s（展开后 ncp 首次越过 1/3 的时刻）。

    正确做法：`_unroll_ncp` 展开成单调序列、减去首值归零，**且把回绕
    造成的多走一圈部分裁掉**（只保留 0..1）。再按 lo/hi 分段。
    """
    fs = lap.frames
    if len(fs) < 30:
        return []
    lo, hi = _SECTOR_BOUNDS_DEFAULT
    low = (track or "").lower()
    for key, bounds in _SECTOR_BOUNDS.items():
        if key in low:
            lo, hi = bounds
            break

    # 展开 + 归零 + 限制在 0..1（回绕时 ncp 会再多走一圈，裁掉尾部）
    xs, _ = _unroll_ncp(fs)
    base = xs[0]
    out = [0.0, 0.0, 0.0]
    prev_t = fs[0].t
    for i in range(1, len(fs)):
        rel = xs[i] - base
        if rel > 1.0:
            rel = 1.0                 # 多走的部分算进最后一段
        seg = 0 if rel < lo else (1 if rel < hi else 2)
        out[seg] += fs[i].t - prev_t
        prev_t = fs[i].t
    return out


def app_root() -> Path:
    """
    返回"程序根目录"，用于定位 data/。

    源码运行时是项目根（app.py 所在目录）；
    PyInstaller 打包后 sys.frozen 为真，__file__ 会指向 _internal 内部，
    必须改用 exe 所在目录，否则会去找 _internal/data 而找不到数据。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """数据目录（程序根下的 data/），不存在时创建。"""
    d = app_root() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def resource_path(rel: str) -> Path:
    """
    找打包进程序的**只读资源**（图标等）的绝对路径。

    与 `app_root()` 的区别：
      - `app_root()` 是**可写数据**目录（data/、records/），打包后是
        exe 所在目录 —— 用户往里放遥测文件。
      - 本函数找的是 `datas` 里打进包里的资源，PyInstaller onedir 模式
        把它们放在 `_internal/`，运行时路径在 `sys._MEIPASS`。

    找不到时退回源码目录（开发态），再找不到返回传入路径本身
    （调用方应自行判断 exists）。
    """
    p = Path(rel)
    if p.is_absolute():
        return p
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cand = Path(base) / p
        if cand.exists():
            return cand
    if getattr(sys, "frozen", False):
        cand = Path(sys.executable).resolve().parent / p
        if cand.exists():
            return cand
    # 开发态：项目根
    return Path(__file__).resolve().parent.parent / p


# ------------------------------------------------------------------ 加载

def load_session(path: str | Path) -> Session:
    """从 record 脚本产出的 json 或实时保存的 json 载入。"""
    path = Path(path)
    rec = json.loads(path.read_text(encoding="utf-8"))

    st_raw = bytes.fromhex(rec["static_hex"]) if rec.get("static_hex") else b"\x00" * 700
    sess = Session(path=str(path), rate_hz=rec.get("rate_hz", 30.0),
                   duration_s=rec.get("duration_s", 0.0),
                   static_hex=rec.get("static_hex") or "")
    sess.static = parse_static(st_raw)
    # static 全 0 时车辆/赛道都读不出来，给出明确诊断而不是显示"(未知)"
    if not sess.static.carModel and not sess.static.track:
        sess.warnings.append(
            "该文件缺少 static 数据（static_hex 为空），"
            "无法识别车辆与赛道 —— 请重新采集")

    # 实时保存的格式：直接用 parsed 字段还原，没有原始字节
    if rec.get("parsed"):
        _load_from_parsed(sess, rec)
        meta = rec.get("meta") or {}
        if meta.get("lap_index"):
            # 单圈存档文件：整份数据就是一圈，不要再做切圈
            n = len(sess.frames)
            lap = Lap(index=int(meta["lap_index"]), start_frame=0,
                      end_frame=n - 1,
                      lap_time_s=float(meta.get("lap_time_s") or
                                       sess.duration_s),
                      reported_ms=0,
                      valid=bool(meta.get("valid", True)),
                      frames=sess.frames[:])
            for f in lap.frames:
                f.lap = lap.index
            sess.laps = [lap]
        else:
            # **帧里有游戏计时就按它重新切**（2026-12-04 晚修）。
            #
            # 为什么不能无条件信 rec["laps"]：那份清单是采集时用当时的
            # 切圈逻辑算出来的，旧版本只认 ncp 回绕 —— 在起终点不重合的
            # 赛道上（纽北 touristenfahrten，终点线在 ncp 0.869）切出来
            # 的圈速比游戏值差 32 秒。文件里存的 `laps` 是**旧结论**，
            # 而帧里带着 `completedLaps` 原始记录，重算能得到正确结果。
            #
            # 只有当帧里没有游戏计时（老存档，全 -1）时，才用
            # rec["laps"] —— 那时裁剪过的帧序列无法可靠重切。
            has_cl = any(f.completedLaps >= 0 for f in sess.frames)
            if has_cl:
                _split_laps(sess)          # 内部优先走 completedLaps
            elif rec.get("laps"):
                _laps_from_rec(sess, rec["laps"])
            else:
                _split_laps(sess)
        _filter_ncp_anomalies(sess)
        return sess

    ph_raw = [bytes.fromhex(h) for h in rec["physics_hex"]]
    gr_raw = [bytes.fromhex(h) for h in rec["graphics_hex"]]
    ts = rec.get("timestamps") or []

    n = len(ph_raw)
    if not ts or len(ts) != n:
        ts = [i / sess.rate_hz for i in range(n)]

    prev_kmh = 0.0
    prev_t = ts[0] if ts else 0.0

    for i in range(n):
        p = parse_physics(ph_raw[i])
        g = parse_graphics(gr_raw[i])
        f = Frame(
            t=ts[i],
            kmh=p.speedKmh, rpm=p.rpms, gear=p.gearNum,
            gas=p.gas, brake=p.brake, steer=p.steerAngle,
            ncp=g.normalizedCarPosition, dist=g.distanceTraveled,
            x=g.carCoordinates[0], y=g.carCoordinates[1], z=g.carCoordinates[2],
            ersCharge=p.kersCharge, ersCharging=p.ersIsCharging,
            ersPowerLevel=p.ersPowerLevel, ersRecoveryLevel=p.ersRecoveryLevel,
            inPit=g.isInPit, inPitLane=g.isInPitLane,
            flag=g.flag, penalty=g.penaltyTime,
            sector=g.currentSectorIndex, lastSectorMs=g.lastSectorTime,
            completedLaps=g.completedLaps, lastLapMs=g.iLastTime,
            accGx=p.accG[0], accGy=p.accG[1], accGz=p.accG[2],
            tyresPressure=p.wheelsPressure,
            tyresCoreTemp=p.tyreCoreTemperature,
            tyresTempI=p.tyreTempI, tyresTempM=p.tyreTempM,
            tyresTempO=p.tyreTempO, tyresWear=p.tyreWear,
            brakeTemp=p.brakeTemp,
            # 车身姿态 + 四轮滑移率（2026-12-08）：raw 格式带完整
            # physics 结构体，这些字段一定有，直接取。
            pitch=p.pitch, roll=p.roll, heading=p.heading,
            wheelSlip=p.wheelSlip,
        )
        # 纵向加速度（m/s^2）
        dt = f.t - prev_t
        if dt > 1e-6:
            f.accel = (p.speedKmh / 3.6 - prev_kmh / 3.6) / dt
        prev_kmh, prev_t = p.speedKmh, f.t
        sess.frames.append(f)

    # raw 格式的 physics 结构体必然带姿态与滑移率，直接标记来源
    sess.attitude_source = "raw"
    sess.wheel_slip_source = "raw"
    _split_laps(sess)
    _filter_ncp_anomalies(sess)
    _collect_warnings(sess)
    return sess


def _coord_gap(a: Frame, b: Frame) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _load_from_parsed(sess: Session, rec: dict) -> None:
    """从实时保存的 parsed 字段还原 frames。

    2026-12-26 优化：原来每帧调 30 次闭包 `g()`（20000 帧 = 60 万次调用，
    38k 帧双圈文件约 0.5s），改成先把各列预取成长度 n 的本地列表、循环里
    直接下标访问；pikes peak 6 文件冷加载 (3.5s) / 双圈文件 (0.9s) 约省 35%。
    缺列/短列按原 `g()` 语义补默认值（0.0 / () / completedLaps=-1）。
    """
    p = rec["parsed"]
    ts = rec.get("timestamps") or []
    n = len(p.get("kmh", []))
    if not ts or len(ts) != n:
        ts = [i / sess.rate_hz for i in range(n)]

    # 姿态 / 滑移率：**按"键在不在"判有没有**（2026-12-08）。
    has_att = "pitch" in p and "roll" in p and "heading" in p
    has_slip = "wheelSlip" in p
    sess.attitude_source = "parsed" if has_att else ""
    sess.wheel_slip_source = "parsed" if has_slip else ""

    def _col(key, default=0.0):
        a = p.get(key)
        if not a:
            return [default] * n
        if len(a) == n:
            return a
        out = list(a[:n])
        if len(out) < n:
            out.extend([default] * (n - len(out)))
        return out

    def _tcol(key):
        a = p.get(key)
        if not a:
            return [()] * n
        if len(a) == n:
            return a
        out = list(a[:n])
        if len(out) < n:
            out.extend([()] * (n - len(out)))
        return out

    kmh = _col("kmh")
    rpm = _col("rpm")
    gear = _col("gear")
    gas = _col("gas")
    brake = _col("brake")
    steer = _col("steer")
    ncp = _col("ncp")
    dist = _col("dist")
    x = _col("x")
    y = _col("y")
    z = _col("z")
    ersCharge = _col("ersCharge")
    ersCharging = _col("ersCharging")
    ersPowerLevel = _col("ersPowerLevel")
    ersRecoveryLevel = _col("ersRecoveryLevel")
    inPit = _col("inPit")
    inPitLane = _col("inPitLane")
    flag = _col("flag")
    penalty = _col("penalty")
    sector = _col("sector")
    lastSectorMs = _col("lastSectorMs")
    completedLaps = _col("completedLaps", -1.0)
    lastLapMs = _col("lastLapMs")
    accGx = _col("accGx")
    accGy = _col("accGy")
    accGz = _col("accGz")
    pitch = _col("pitch")
    roll = _col("roll")
    heading = _col("heading")
    tyresPressure = _tcol("tyresPressure")
    tyresCoreTemp = _tcol("tyresCoreTemp")
    tyresTempI = _tcol("tyresTempI")
    tyresTempM = _tcol("tyresTempM")
    tyresTempO = _tcol("tyresTempO")
    tyresWear = _tcol("tyresWear")
    brakeTemp = _tcol("brakeTemp")
    wheelSlip = _tcol("wheelSlip")

    prev_kmh, prev_t = 0.0, (ts[0] if ts else 0.0)
    append = sess.frames.append
    Frame_ = Frame
    for i in range(n):
        f = Frame_(
            t=ts[i],
            kmh=kmh[i], rpm=int(rpm[i]), gear=int(gear[i]),
            gas=gas[i], brake=brake[i], steer=steer[i],
            ncp=ncp[i], dist=dist[i],
            x=x[i], y=y[i], z=z[i],
            ersCharge=ersCharge[i], ersCharging=int(ersCharging[i]),
            ersPowerLevel=int(ersPowerLevel[i]),
            ersRecoveryLevel=int(ersRecoveryLevel[i]),
            inPit=int(inPit[i]), inPitLane=int(inPitLane[i]),
            flag=int(flag[i]), penalty=penalty[i],
            sector=int(sector[i]), lastSectorMs=int(lastSectorMs[i]),
            completedLaps=int(completedLaps[i]),
            lastLapMs=int(lastLapMs[i]),
            accGx=accGx[i], accGy=accGy[i], accGz=accGz[i],
            tyresPressure=tuple(tyresPressure[i]),
            tyresCoreTemp=tuple(tyresCoreTemp[i]),
            tyresTempI=tuple(tyresTempI[i]),
            tyresTempM=tuple(tyresTempM[i]),
            tyresTempO=tuple(tyresTempO[i]),
            tyresWear=tuple(tyresWear[i]),
            brakeTemp=tuple(brakeTemp[i]),
            pitch=pitch[i], roll=roll[i], heading=heading[i],
            wheelSlip=tuple(wheelSlip[i]),
        )
        dt = f.t - prev_t
        if dt > 1e-6:
            f.accel = (f.kmh / 3.6 - prev_kmh / 3.6) / dt
        prev_kmh, prev_t = f.kmh, f.t
        append(f)


def _laps_from_rec(sess: Session, rec_laps: list) -> None:
    """
    按文件里记录的圈清单还原圈次（只存有效圈的整段文件用）。

    记录里只有每圈的帧数，没有 start/end 下标 —— 因为保存时已经把
    无效圈的帧裁掉了，帧序列就是"有效圈依次拼接"。所以按帧数累加
    还原边界即可。

    兜底：累加结果与总帧数对不上（例如采集时 frames 被 max_frames
    截断过）就退回 `_split_laps()`，并记一条诊断。
    """
    fs = sess.frames
    total = len(fs)
    need = sum(int(r.get("frames") or 0) for r in rec_laps)
    # **容忍差 1**：v1.0.4 及更早的实时采集把边界帧同时算进相邻两圈
    # （见 core/live.py `_update_laps` 的说明），所以旧文件里
    # sum(n_samples) = 总帧数 + 圈数 - 1。差 1 是那个 bug 的痕迹，
    # 不是数据损坏 —— 按帧数累加仍然能正确还原边界，只是每圈多算一帧。
    # 差更多（例如 max_frames 截断过）才退回重新切圈。
    if need <= 0 or abs(need - total) > 1:
        sess.warnings.append(
            f"文件记录的圈帧数合计 {need} 与总帧数 {total} 不符，"
            "已改用重新切圈")
        _split_laps(sess)
        return

    # 旧文件每圈多算 1 帧 → 从后往前累加时要把多出的那些扣掉，
    # 否则最后一个圈会越界。做法：按比例修正到总帧数。
    sizes = [max(0, int(r.get("frames") or 0)) for r in rec_laps]
    if sum(sizes) != total and total > 0 and sum(sizes) > 0:
        # 每圈多算 1 帧：从非末圈各扣 1，末圈用剩余帧数
        excess = sum(sizes) - total
        for k in range(len(sizes) - 1):
            if excess <= 0:
                break
            if sizes[k] > 1:
                sizes[k] -= 1
                excess -= 1

    laps: list[Lap] = []
    pos = 0
    for r, n in zip(rec_laps, sizes):
        if n <= 0:
            continue
        n = min(n, total - pos)
        if n <= 0:
            break
        idx = int(r.get("index") or len(laps) + 1)
        seg = fs[pos:pos + n]
        lap = Lap(index=idx, start_frame=pos, end_frame=pos + n - 1,
                  lap_time_s=float(r.get("lap_time_s") or
                                   (seg[-1].t - seg[0].t)),
                  valid=bool(r.get("valid", True)),
                  frames=seg)
        for f in seg:
            f.lap = idx
        laps.append(lap)
        pos += n
    if not laps:
        _split_laps(sess)
        return
    sess.laps = laps


def _split_laps(sess: Session) -> None:
    """
    圈次分割。

    **首选游戏内计时**（2026-12-04 起）
    ----------------------------------
    `graphics.completedLaps` 是游戏自己认定的"已完成圈数"。它一变，
    就说明刚刚跨过终点线 —— 这是圈边界的**权威来源**，不依赖任何
    几何假设。

    为什么必须优先用它：纽北 touristenfahrten 这类布局**起终点不重合**，
    中间还强制经过维修区（实测 4.4% 的帧在 pit，位于 ncp 0.92~0.94）。
    这种布局上：
      - `ai/fast_lane.ai` 不经过强制维修区段，首尾只差 1.5 m，
        看着像闭环，拿它判几何是错的；
      - ncp 是游戏按自身 spline 算的，回绕处看着也正常，
        但它**不告诉你这一圈实际跑的是哪一段**。
    只有 `completedLaps` 的跳变 + `iLastTime` 的游戏圈速才对得上。

    判据顺序：
      1. `completedLaps` 递增 → 圈边界（权威）
      2. 老存档没有该字段（全 -1）→ 退回 ncp 回绕判据（见下）

    ncp 回绕判据（回退路径）：
      1. ncp 大幅回落（> 0.5）
      2. 且坐标确实跳回起点（距离 < 20 m，说明是同一位置）
         或 ncp 从 >0.9 落到 <0.1（真正的圈边界）
      假回绕（ncp 回落但坐标距离 > 100 m）被排除。
    """
    fs = sess.frames
    n = len(fs)
    if n < 10:
        return

    # ---------------------------------------------------------- ① 游戏计时
    # 只有"真的有记录"才算（老存档全 -1，不能当成 0 递增）
    cl = [f.completedLaps for f in fs]
    if any(v >= 0 for v in cl):
        bounds = [i + 1 for i in range(n - 1)
                  if cl[i] >= 0 and cl[i + 1] >= 0 and cl[i + 1] > cl[i]]
        if bounds:
            # 终点线位置：**跨线前那一帧**的 ncp（不是跨线帧）。
            #
            # 实测摩纳哥（2026-12-04）：
            #   帧2345 ncp=0.998488 cl=4  ← 跨线前
            #   帧2346 ncp=0.998960 cl=5  ← 已跨线（ncp 也涨了）
            #   帧2347 ncp=0.999973
            #   帧2348 ncp=0.000515       ← 回绕
            # 取跨线帧会得到 0.99896，比真实判定点高；取前一帧更准。
            finish_ncp = [fs[i - 1].ncp for i in bounds]

            # **末段是否已经到终点线**（2026-12-04 晚修）
            #
            # 场景：用户跑完最后一圈冲线的瞬间停止采集，末帧
            # ncp=0.997838，终点线在 0.998488 —— 只差 0.00065。
            # 车已经到线（甚至冲过去了），但 `completedLaps` 要**下一帧**
            # 才 +1，那一帧没采到，于是末圈被判成"未跨终点线"丢掉。
            #
            # 严格来说这一圈确实少了最后一帧，但玩家看到的是"我冲线了"。
            #
            # 先算末段的 ncp 跨度：残段（只跑十几秒）跨度很小，
            # 绝不能被判成"差一帧冲线"（monza 圈3 踩过）。
            tail_frames = fs[bounds[-1]:]
            span = -1.0
            if tail_frames:
                ns = [f.ncp for f in tail_frames]
                span = max(ns) - min(ns)
            # 末段里"最后一次到达终点线附近"的时刻，以及段末时刻。
            # 用来区分"差一帧冲线"和"绕了整整一圈回到起点"。
            last_near_t = -1.0
            if tail_frames:
                ln = min(finish_ncp)
                tol_t = 8.0 / sess.track_length if sess.track_length > 100 \
                    else 0.0025
                for f in tail_frames:
                    if f.ncp >= ln - tol_t:
                        last_near_t = f.t
            end_t = tail_frames[-1].t if tail_frames else -1.0
            reached = _reached_finish_line(fs[-1].ncp, finish_ncp,
                                           fs[-2].ncp if n >= 2 else -1.0,
                                           sess.track_length, span,
                                           last_near_t, end_t)
            _laps_from_bounds(sess, bounds, finish_reached=reached)
            return
        # 有字段但一次都没跳变：可能还没跑完一圈

    boundaries: list[int] = []
    for i in range(n - 1):
        a, b = fs[i], fs[i + 1]
        if b.ncp >= a.ncp - 0.5:
            continue
        gap = _coord_gap(a, b)
        # 真回绕：ncp 掉到接近 0 且坐标没跳远
        real = (a.ncp > 0.9 and b.ncp < 0.1 and gap < 50)
        if real:
            boundaries.append(i + 1)
        else:
            sess.warnings.append(
                f"帧 {i} 疑似假回绕（ncp {a.ncp:.3f}->{b.ncp:.3f}, "
                f"坐标距 {gap:.1f}m），已忽略")

    if not boundaries:
        # 没有任何圈边界：整份数据当成一个片段，交给 _build_laps 判完整性
        # （不能无条件判无效 —— 只采一圈就停时帧序列里没有"回绕"事件，
        #  但这份数据本身可能就是完整一圈，见 HANDOVER 6.41③）
        _build_laps(sess, [(0, n - 1)])
        return

    # 出场段（到第一个边界）
    segs: list[tuple[int, int]] = []
    segs.append((0, boundaries[0] - 1))
    for k in range(len(boundaries) - 1):
        segs.append((boundaries[k], boundaries[k + 1] - 1))
    segs.append((boundaries[-1], n - 1))
    _build_laps(sess, segs)


def _reached_finish_line(last_ncp: float, finish_ncps: list[float],
                         last_prev_ncp: float = -1.0,
                         track_length: float = 0.0,
                         seg_ncp_span: float = -1.0,
                         last_near_t: float = -1.0,
                         end_t: float = -1.0,
                         max_tail_s: float = 2.0) -> bool:
    """
    末段末帧是否已经到达终点线（只差下一帧的 `completedLaps` 更新）。

    **为什么要这个**（2026-12-04 实测）
    ----------------------------------
    用户跑完最后一圈冲线的瞬间停止采集，末帧离终点线只差一个采样间隔：

    | 赛道 | 终点线 ncp | 末帧 ncp | 差 |
    |---|---|---|---|
    | 纽北 touristenfahrten | 0.869133 | 0.869085 | 0.000015 |
    | 摩纳哥 | 0.998488 | 0.997838 | **0.00065** |

    车已经到线，只是 `completedLaps` 要下一帧才 +1，那帧没采到。

    **容差按"米"换算，不能写死 ncp 差**
    ---------------------------------
    ncp 是归一化量，同样的 ncp 差在不同长度赛道上代表不同距离：

    | 赛道 | 长度 | ncp 1e-3 |
    |---|---|---|
    | 摩纳哥 | 3267 m | 3.3 m |
    | 纽北 | 20801 m | 20.8 m |

    30 Hz、250 km/h 时每帧约 2.3 m。容差取 8 m 换算成 ncp 差。

    **必须先排除"残段"**（这里踩了两次坑）
    ------------------------------------
    两种赛道形态的终点线位置完全不同：

    | 形态 | 终点线 ncp | 例子 |
    |---|---|---|
    | 起终点不重合 | 0.869 这种中间值 | touristenfahrten |
    | 起终点重合 | 跨线瞬间就回绕，≈0.0004 | monza、摩纳哥 |

    形态②里 `line` 极小，`last_ncp >= line - tol` 几乎恒为真 ——
    实测 monza 一个只跑 12.6 s、ncp 才到 0.1488 的残段因此被判"已到线"。

    **所以先用 `seg_ncp_span` 卡一道**：末段必须真的跑完了一整圈
    （ncp 跨度 ≥ 0.85）才可能是"差一帧冲线"。残段的跨度只有 0.15。
    """
    if not finish_ncps or last_ncp < 0:
        return False
    # 末段没跑完整圈 → 不可能是"差一帧到线"，直接否
    if 0 <= seg_ncp_span < 0.85:
        return False

    line = min(finish_ncps)          # 取最早跨线时的位置，最保守

    # 容差：约 8 m 的距离换算成 ncp（覆盖 1~2 帧的采样间隔）
    if track_length > 100:
        tol = 8.0 / track_length
    else:
        tol = 0.0025                 # 拿不到长度时按 2000~3000 m 赛道折中

    # **末帧必须停在终点线附近**
    #
    # 反例（自检 `laps_by_gametime` 抓到）：合成数据末段 ncp 从 0.05
    # 走一圈又回到 0.05，末帧 0.05 也满足 `>= line - tol`，被判成
    # "已到线" —— 但游戏没认这一圈，确实没冲线。
    #
    # **不能靠 ncp 区分**：那种情况下末帧 ncp 恰好等于 line，
    # 和真实场景（末帧贴线）在 ncp 上完全一样。差别在**时间**：
    # 真实场景是"最后一次跨线之后只差一帧"，而合成数据是
    # "绕了整整一圈才回到起点"—— 最后跨线点离段末只隔了几帧。
    #
    # 所以再加一条**时间判据**：末段里最后一次到达 line 附近的时刻，
    # 距离段末不能超过 `max_tail_s` 秒（默认 2.0 s，约 60 帧 @30Hz，
    # 足够覆盖"差一帧~差几十帧"的情况，又排除"绕整圈回到起点"）。
    if last_near_t >= 0 and end_t >= 0:
        if (end_t - last_near_t) > max_tail_s:
            return False

    return last_ncp >= line - tol


def _laps_from_bounds(sess: Session, bounds: list[int], authoritative: str = "",
                      finish_reached: bool = False) -> None:
    """
    按边界下标列表切圈（`bounds[i]` 是第 i+1 圈的起始帧）。

    `bounds` 来自 `completedLaps` 递增，所以：
      - 每段（除了最后一段）都是**以跨过终点线结束**的完整圈
      - 最后一段是"当前正在跑、还没跨线"的残段

    `finish_reached=True` 表示最后一帧其实已经到终点线了（只是那一帧的
    `completedLaps` 没采到，见 `_reached_finish_line()`），此时末段
    也按"跨线结束"处理。
    """
    fs = sess.frames
    n = len(fs)
    if not bounds or n < 10:
        return
    segs: list[tuple[int, int]] = []
    segs.append((0, bounds[0] - 1))
    for k in range(len(bounds) - 1):
        segs.append((bounds[k], bounds[k + 1] - 1))
    segs.append((bounds[-1], n - 1))
    # 除最后一段外都是跨线结束的完整圈；末段看 finish_reached
    closed = [True] * (len(segs) - 1) + [bool(finish_reached)]
    _build_laps(sess, segs, closed=closed)


def _build_laps(sess: Session, segs: list[tuple[int, int]],
                closed: list[bool] | None = None) -> None:
    """
    由帧区间列表构造 Lap 对象，判定每段是否完整。

    `closed[i]` 表示第 i 段是否**以跨过终点线结束**（即后面紧接一个
    `completedLaps` 递增）。由 `_laps_from_bounds` 传入；走 ncp 回退
    路径时为 None（那时没有权威的跨线信息）。

    **有游戏计时时，`closed` 就是判据**（2026-12-04 晚改）
    -------------------------------------------------------
    只要这段是"跨线结束"的，它就是完整一圈，圈速直接用游戏报的值。
    **不再用"段时长与游戏圈速差多少"来判** —— 这个差值在起终点不重合
    的赛道上**必然存在且很大**：

    纽北 touristenfahrten 实测（cim_2008_ferrari，3 圈）：

    | 段 | 实测时长 | 游戏圈速 | 差 |
    |---|---|---|---|
    | 2 | 338.265 s | 301.620 s | +36.6 s（10.8%）|
    | 3 | 335.731 s | 300.541 s | +35.2 s（10.5%）|

    用户说明差值来源：**起点与终点之间那段路不计时**（图上红线那段），
    维修区也只是其中一部分，还有更长一段在维修区外同样不计时。
    所以实测 wall-clock 时长天然比游戏圈速长 30 多秒，这不是数据问题。

    之前的 10% / 15% 阈值会把这些正确圈判成"段时长不符"，**必须去掉**。
    残段的识别改由 `closed=False` 承担（残段没跨线，自然不 closed）。
    """
    fs = sess.frames
    laps: list[Lap] = []
    idx = 0
    for k, (s, e) in enumerate(segs):
        if e <= s:
            continue
        idx += 1
        dur = fs[e].t - fs[s].t
        seg_frames = fs[s:e + 1]
        is_closed = bool(closed[k]) if closed and k < len(closed) else None
        cand = Lap(index=idx, start_frame=s, end_frame=e,
                   lap_time_s=dur, frames=seg_frames, valid=False)

        # 游戏报告的圈速：取**本段最后一帧**的 iLastTime。
        #
        # 时序实测（monza_raw / touristenfahrten 两份一致）：
        #   iLastTime 比 completedLaps 早一帧更新 —— 跨线那一帧
        #   cl 还没变，但 lastLapMs 已经是刚跑完那圈的圈速。
        # 所以段末帧的 lastLapMs 就是该圈圈速。
        #
        # **不能取段内 max**：段内非跨线处全是上一圈的值，取 max 会让
        # 相邻两圈拿到同一个圈速（monza 踩过，两圈都变 95.877s）。
        reported = 0
        if seg_frames and seg_frames[-1].lastLapMs > 0:
            reported = seg_frames[-1].lastLapMs

        if is_closed is True:
            # 权威结论：这段以跨线结束 → 是完整一圈。
            #
            # 但**仍要过里程上界**：从维修区出发跑到终点也"跨线"，可它
            # 混进了出场段。实测 monza 圈1 里程 155%（赛道 5759m 跑了
            # 8952m）、7.8% 帧在维修区 —— 圈速 95.877s 比真圈速
            # 85.427s 慢 10 秒，混进历史记录会污染数据。
            bad = None

            # 判断 `lastLapMs` 是否属于本段。
            #
            # **不能用百分比容差**（2026-12-04 实测踩到）：`lastLapMs` 在
            # 跨线那一刻才更新，所以段末帧的它要么是本圈圈速、要么是
            # 上一圈的残留值。而残留值与实测时长本来就差 10~11%
            # （运动计时不含起点到终点之间的路段），20% 容差完全兜不住：
            #   圈3 实测 333.789s，残留值 298.006s（圈2 的），差 10.7%
            #   → 被当成圈3 的圈速，圈3 显示 298.006s，与圈2 重复
            #
            # **正确判据：看本段内 `lastLapMs` 有没有变过。**
            # 跨线帧会把它更新成新值，所以在段内出现过变化（且末值
            # 不同于段首值）说明末值属于本圈；整段没变过 = 残留值。
            #
            # 注意**不能过滤 0**：圈1 的序列是 0,0,...,20000（段内从无到有
            # 也是一次变化）。过滤掉 0 就只剩 [20000] 一个值，会被误判成
            # "没变过"，圈1 就丢掉游戏圈速了（自检抓到）。
            vals = [f.lastLapMs for f in seg_frames]
            changed_in_seg = len(set(vals)) > 1
            own = 0
            if reported > 0 and changed_in_seg:
                own = reported
            if own > 0:
                cand.reported_ms = own
                cand.lap_time_s = own / 1000.0
            # 没有属于本圈的游戏圈速时：保留实测时长，不写 reported_ms
            # （否则界面会显示"本圈 X 秒，游戏圈速 Y 秒"的矛盾组合）

            if dur <= 5:
                bad = f"时长 {dur:.1f}s 太短"
            else:
                # 只查里程上界（下界由跨线保证），避免出场圈混进来
                d = 0.0
                for a, b2 in zip(seg_frames, seg_frames[1:]):
                    d += math.sqrt((a.x - b2.x) ** 2 + (a.z - b2.z) ** 2)
                tl = sess.track_length
                if tl > 100 and d > tl * 1.15:
                    bad = (f"实际行驶 {d:.0f} m / 赛道 {tl:.0f} m"
                           f"（{d / tl * 100:.0f}%，疑似含出场段）")
            cand.valid = bad is None
            if bad:
                sess.warnings.append(f"第{idx}段：{bad}")
        elif is_closed is False:
            # 明确知道这段没跨线（采集末尾正在跑的残段 / 起始的半圈）。
            # **不写 reported_ms**：这段的段末帧 lastLapMs 是上一圈的
            # 残留值，写进去会让界面显示错误的"游戏圈速"。
            bad = cand.integrity(sess.track_length)
            cand.valid = False
            sess.warnings.append(
                f"第{idx}段未跨终点线，判为不完整"
                + (f"（{bad}）" if bad else ""))
        else:
            # 走 ncp 回退路径：没有跨线信息，只能靠几何 + 游戏圈速
            if reported > 0:
                cand.reported_ms = reported
                if dur > 0 and abs(dur - reported / 1000.0) / max(0.1, dur) <= 0.15:
                    cand.lap_time_s = reported / 1000.0
            bad = cand.integrity(sess.track_length)
            cand.valid = (not bad) and dur > 5
            if not cand.valid and bad:
                sess.warnings.append(f"第{idx}段判为不完整：{bad}")

        for f in cand.frames:
            f.lap = idx
        laps.append(cand)
    sess.laps = laps


def _lap_reported_ms(frames: list[Frame]) -> int:
    """从帧里推算游戏报告的圈速（用 ncp 跨度最可靠，这里留占位）。"""
    return 0


def _collect_warnings(sess: Session) -> None:
    fs = sess.frames
    # brakeTemp 重置检测（换胎事件）
    prev = None
    for i, f in enumerate(fs):
        pass  # brakeTemp 未进 Frame，跳过；如需可后续加
    # sessionTimeLeft 异常
    # （Frame 里没存，这里只做提示性说明）
    if sess.static.numberOfSessions and sess.duration_s > 60:
        pass
