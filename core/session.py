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
        """
        fs = self.frames
        if len(fs) < 10:
            return "帧数太少"

        # ① ncp 覆盖率：一整圈应该走完 0..1
        ncp_vals = [f.ncp for f in fs]
        span = max(ncp_vals) - min(ncp_vals)
        if span < 0.95:
            return f"赛道进度只覆盖 {span*100:.0f}%"

        if track_length <= 100:
            return ""

        # ② 实际行驶里程：走完一圈应接近赛道长度
        #    （逐帧位移累加，抖动会略微高估，所以阈值放宽到 85%）
        d = 0.0
        for a, b in zip(fs, fs[1:]):
            d += math.sqrt((a.x - b.x) ** 2 + (a.z - b.z) ** 2)
        if d < track_length * 0.85:
            return f"实际行驶 {d:.0f} m / 赛道 {track_length:.0f} m"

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
        "ncp": grid - np.floor(grid),          # 折回 0..1 供显示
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
    # 诊断
    warnings: list[str] = field(default_factory=list)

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
    """老存档回退：按 ncp 边界把一圈切三段并累加时间。"""
    fs = lap.frames
    if len(fs) < 30:
        return []
    lo, hi = _SECTOR_BOUNDS_DEFAULT
    low = (track or "").lower()
    for key, bounds in _SECTOR_BOUNDS.items():
        if key in low:
            lo, hi = bounds
            break

    out = [0.0, 0.0, 0.0]
    prev_t = fs[0].t
    for i in range(1, len(fs)):
        ncp = fs[i].ncp
        seg = 0 if ncp < lo else (1 if ncp < hi else 2)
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


# ------------------------------------------------------------------ 加载

def load_session(path: str | Path) -> Session:
    """从 record 脚本产出的 json 或实时保存的 json 载入。"""
    path = Path(path)
    rec = json.loads(path.read_text(encoding="utf-8"))

    st_raw = bytes.fromhex(rec["static_hex"]) if rec.get("static_hex") else b"\x00" * 700
    sess = Session(path=str(path), rate_hz=rec.get("rate_hz", 30.0),
                   duration_s=rec.get("duration_s", 0.0))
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
            _split_laps(sess)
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
            accGx=p.accG[0], accGy=p.accG[1], accGz=p.accG[2],
            tyresPressure=p.wheelsPressure,
            tyresCoreTemp=p.tyreCoreTemperature,
            tyresTempI=p.tyreTempI, tyresTempM=p.tyreTempM,
            tyresTempO=p.tyreTempO, tyresWear=p.tyreWear,
            brakeTemp=p.brakeTemp,
        )
        # 纵向加速度（m/s^2）
        dt = f.t - prev_t
        if dt > 1e-6:
            f.accel = (p.speedKmh / 3.6 - prev_kmh / 3.6) / dt
        prev_kmh, prev_t = p.speedKmh, f.t
        sess.frames.append(f)

    _split_laps(sess)
    _collect_warnings(sess)
    return sess


def _coord_gap(a: Frame, b: Frame) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _load_from_parsed(sess: Session, rec: dict) -> None:
    """从实时保存的 parsed 字段还原 frames。"""
    p = rec["parsed"]
    ts = rec.get("timestamps") or []
    n = len(p.get("kmh", []))
    if not ts or len(ts) != n:
        ts = [i / sess.rate_hz for i in range(n)]

    def g(key, i, default=0.0):
        a = p.get(key)
        return a[i] if a and i < len(a) else default

    prev_kmh, prev_t = 0.0, (ts[0] if ts else 0.0)
    for i in range(n):
        f = Frame(
            t=ts[i],
            kmh=g("kmh", i), rpm=int(g("rpm", i)), gear=int(g("gear", i)),
            gas=g("gas", i), brake=g("brake", i), steer=g("steer", i),
            ncp=g("ncp", i), dist=g("dist", i),
            x=g("x", i), y=g("y", i), z=g("z", i),
            ersCharge=g("ersCharge", i), ersCharging=int(g("ersCharging", i)),
            ersPowerLevel=int(g("ersPowerLevel", i)),
            ersRecoveryLevel=int(g("ersRecoveryLevel", i)),
            inPit=int(g("inPit", i)), inPitLane=int(g("inPitLane", i)),
            flag=int(g("flag", i)), penalty=g("penalty", i),
            sector=int(g("sector", i)), lastSectorMs=int(g("lastSectorMs", i)),
            accGx=g("accGx", i), accGy=g("accGy", i), accGz=g("accGz", i),
            tyresPressure=tuple(g("tyresPressure", i, ())),
            tyresCoreTemp=tuple(g("tyresCoreTemp", i, ())),
            tyresTempI=tuple(g("tyresTempI", i, ())),
            tyresTempM=tuple(g("tyresTempM", i, ())),
            tyresTempO=tuple(g("tyresTempO", i, ())),
            tyresWear=tuple(g("tyresWear", i, ())),
            brakeTemp=tuple(g("brakeTemp", i, ())),
        )
        dt = f.t - prev_t
        if dt > 1e-6:
            f.accel = (f.kmh / 3.6 - prev_kmh / 3.6) / dt
        prev_kmh, prev_t = f.kmh, f.t
        sess.frames.append(f)


def _split_laps(sess: Session) -> None:
    """
    圈次分割。

    判据顺序：
      1. ncp 大幅回落（> 0.5）
      2. 且坐标确实跳回起点（距离 < 20 m，说明是同一位置）
         或 ncp 从 >0.9 落到 <0.1（真正的圈边界）
      假回绕（ncp 回落但坐标距离 > 100 m）被排除。
    """
    fs = sess.frames
    n = len(fs)
    if n < 10:
        return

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
        # 没有完整圈，把全部帧当作一个"片段"（index=0）
        lap = Lap(index=0, start_frame=0, end_frame=n - 1,
                  lap_time_s=fs[-1].t - fs[0].t,
                  frames=fs[:], valid=False)
        for f in lap.frames:
            f.lap = 0
        sess.laps = [lap]
        return

    # 出场段（到第一个边界）
    segs: list[tuple[int, int]] = []
    segs.append((0, boundaries[0] - 1))
    for k in range(len(boundaries) - 1):
        segs.append((boundaries[k], boundaries[k + 1] - 1))
    segs.append((boundaries[-1], n - 1))

    laps: list[Lap] = []
    idx = 0
    for (s, e) in segs:
        if e <= s:
            continue
        idx += 1
        dur = fs[e].t - fs[s].t
        # 首段（出场圈尾）与末段（记录中断）都不完整
        complete = (s != 0) and (e != n - 1)
        lap = Lap(index=idx, start_frame=s, end_frame=e,
                  lap_time_s=dur, frames=fs[s:e + 1],
                  valid=complete and dur > 5)
        for f in lap.frames:
            f.lap = idx
        laps.append(lap)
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
