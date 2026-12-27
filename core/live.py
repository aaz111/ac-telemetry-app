"""
实时遥测接入：读 AC 共享内存，后台线程采样。

与回放模块的关系
----------------
回放读的是 record 脚本落盘的 json；实时读的是游戏进程里的共享内存。
两者最终都产出同样的 Frame 对象，所以绘图代码完全复用。

关键设计
--------
1. 采样线程只做"读字节 + 转 Frame"，不做任何绘图或磁盘 IO，
   避免阻塞导致丢帧。绘图由 GUI 定时器从缓冲区取。
2. 圈次分割复用 session.py 的判据（含 normalizedCarPosition 假回绕过滤），
   但实时场景不能等整圈结束才画，所以是"边跑边切"。
3. 断开后可以把整个 LiveSession 转成 Session，与回放数据同样保存。
"""
from __future__ import annotations

import ctypes as C
import json
import math
import threading
import time
from collections import deque
from ctypes import wintypes as W
from pathlib import Path

import numpy as np

from .session import Frame, Lap, Session, fmt_laptime
from .structures import (PHYSICS_SIZE, GRAPHICS_SIZE, STATIC_SIZE,
                         parse_graphics, parse_physics, parse_static)

k32 = C.WinDLL("kernel32", use_last_error=True)
k32.OpenFileMappingW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]
k32.OpenFileMappingW.restype = W.HANDLE
k32.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]
k32.MapViewOfFile.restype = C.c_void_p
k32.UnmapViewOfFile.argtypes = [C.c_void_p]
k32.UnmapViewOfFile.restype = W.BOOL
k32.CloseHandle.argtypes = [W.HANDLE]
k32.CloseHandle.restype = W.BOOL

FILE_MAP_READ = 0x0004

SHM_NAMES = {
    "physics": "Local\\acpmf_physics",
    "graphics": "Local\\acpmf_graphics",
    "static": "Local\\acpmf_static",
}
SIZES = {"physics": PHYSICS_SIZE, "graphics": GRAPHICS_SIZE,
         "static": STATIC_SIZE}


class LiveError(OSError):
    """共享内存不可用：游戏没开，或还没进赛道。"""


class _Shm:
    __slots__ = ("name", "handle", "_ptr")

    def __init__(self, name: str):
        h = k32.OpenFileMappingW(FILE_MAP_READ, False, name)
        if not h:
            raise LiveError(C.get_last_error(),
                            f"打不开 {name}：acs.exe 未运行或还在菜单")
        p = k32.MapViewOfFile(h, FILE_MAP_READ, 0, 0, 0)
        if not p:
            err = C.get_last_error()
            k32.CloseHandle(h)
            raise LiveError(err, f"映射 {name} 失败")
        self.name = name
        self.handle = h
        self._ptr = p

    def read(self, size: int) -> bytes:
        return C.string_at(self._ptr, size)

    def close(self) -> None:
        if self._ptr:
            k32.UnmapViewOfFile(self._ptr)
            self._ptr = None
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None


def probe() -> dict[str, bool]:
    """探测三块共享内存是否可用（不保持连接）。"""
    out = {}
    for key, name in SHM_NAMES.items():
        h = k32.OpenFileMappingW(FILE_MAP_READ, False, name)
        if h:
            out[key] = True
            k32.CloseHandle(h)
        else:
            out[key] = False
    return out


def game_running() -> bool:
    """粗暴判断：acpmf_physics 存在即认为在跑。"""
    return probe().get("physics", False)


# ==================================================================== 实时会话

class LiveSession:
    """
    一次实时采集。

    线程安全：采样在后台线程写，GUI 线程读，用锁保护。
    """

    def __init__(self, sample_hz: float = 30.0, max_frames: int = 200_000,
                 auto_save_dir=None):
        self.sample_hz = sample_hz
        self.max_frames = max_frames

        self._shm: dict[str, _Shm] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

        self.static = None
        self.frames: list[Frame] = []
        self.laps: list[Lap] = []
        # 仪表用的附加实时字段（2026-12-18 新增）
        # ----------------------------------------
        # 有些实时值（刹车比、DRS、引擎模式/引擎制动、燃油、当前圈计时
        # iCurrentTime）只用于仪表显示，不必进 Frame/存档格式。
        # 采样线程每帧在锁内整体替换本字典，GUI 线程读一份拷贝，
        # 不新增数据类型、也不改 parsed 存档的键。
        self.extra: dict = {}
        self.t0 = 0.0
        self.running = False
        self.error: str = ""

        # 逐圈自动存档
        self.auto_save_dir = Path(auto_save_dir) if auto_save_dir else None
        self.saved_laps: list[Path] = []
        self.last_save_msg: str = ""
        self._pending_save: list[Lap] = []
        self._static_hex: str = ""

        # 边跑边切圈用的状态
        self._cur_lap_frames: list[Frame] = []
        self._lap_no = 0
        self._prev_ncp = 0.0
        self._prev_cl = -1          # 上一帧 completedLaps（-1 = 未初始化）
        self._prev_cur_ms = 0       # 上一帧 iCurrentTime（检测会话重置）
        self._time_reset_idx = None  # iCurrentTime 归零帧在 _cur_lap_frames 里的位置
        self._time_reset_age = 0
        self._prev_x = 0.0
        self._prev_z = 0.0
        self._cur_lap_start_t = 0.0
        self._total_frames = 0

    # ------------------------------------------------------------ 连接
    def connect(self) -> None:
        """打开共享内存。失败抛 LiveError。"""
        self.close()
        try:
            for key, name in SHM_NAMES.items():
                self._shm[key] = _Shm(name)
        except LiveError:
            self.close()
            raise

        raw = self._shm["static"].read(SIZES["static"])
        self.static = parse_static(raw)
        # 缓存原始字节：断开共享内存后保存数据时还要用它还原车辆/赛道
        self._static_hex = raw.hex()

        # 连上瞬间游戏可能还在加载赛道，static 只写了一半（track 为空）。
        # 短暂等待并重读几次，避免整个会话都用一份残缺的 static
        # （否则保存出来的目录会是 unknown_unknown）。
        for _ in range(10):
            if self.static.track and self.static.carModel:
                break
            time.sleep(0.2)
            try:
                raw2 = self._shm["static"].read(SIZES["static"])
            except Exception:
                break
            st2 = parse_static(raw2)
            if st2.track or st2.carModel:
                self.static = st2
                self._static_hex = raw2.hex()

        self.t0 = time.time()
        self.error = ""
        self.running = True

        with self._lock:
            self.frames = []
            self.laps = []
            self._cur_lap_frames = []
            self._lap_no = 0
            self._prev_ncp = 0.0
            self._prev_cl = -1
            self._prev_cur_ms = 0
            self._time_reset_idx = None
            self._time_reset_age = 0
            self._prev_x = 0.0
            self._prev_z = 0.0
            self._total_frames = 0

        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="ac-live-sampler")
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self.running = False
        for s in self._shm.values():
            s.close()
        self._shm.clear()

    @property
    def connected(self) -> bool:
        return bool(self._shm) and self.running

    # ------------------------------------------------------------ 采样
    def _loop(self) -> None:
        period = 1.0 / max(1.0, self.sample_hz)
        next_t = time.time()
        while not self._stop.is_set():
            now = time.time()
            if now < next_t:
                self._stop.wait(min(next_t - now, 0.004))
                continue
            next_t += period

            try:
                ph_raw = self._shm["physics"].read(SIZES["physics"])
                gr_raw = self._shm["graphics"].read(SIZES["graphics"])
            except Exception as e:            # 游戏退出会抛 OSError
                self.error = f"读取失败：{e}"
                self.running = False
                break

            p = parse_physics(ph_raw)
            g = parse_graphics(gr_raw)

            f = Frame(
                t=now - self.t0,
                kmh=p.speedKmh, rpm=p.rpms, gear=p.gearNum,
                gas=p.gas, brake=p.brake, steer=p.steerAngle,
                ncp=g.normalizedCarPosition, dist=g.distanceTraveled,
                x=g.carCoordinates[0], y=g.carCoordinates[1],
                z=g.carCoordinates[2],
                ersCharge=p.kersCharge, ersCharging=p.ersIsCharging,
                ersPowerLevel=p.ersPowerLevel,
                ersRecoveryLevel=p.ersRecoveryLevel,
                inPit=g.isInPit, inPitLane=g.isInPitLane,
                flag=g.flag, penalty=g.penaltyTime,
                accGx=p.accG[0], accGy=p.accG[1], accGz=p.accG[2],
                tyresPressure=p.wheelsPressure,
                tyresCoreTemp=p.tyreCoreTemperature,
                tyresTempI=p.tyreTempI, tyresTempM=p.tyreTempM,
                tyresTempO=p.tyreTempO, tyresWear=p.tyreWear,
                brakeTemp=p.brakeTemp,
                # 车身姿态 + 四轮滑移率（2026-12-08 新增）
                #
                # ⚠ 实时采集存的是 parsed 格式（只留解析值，不留原始字节），
                # 所以这些字段**必须在这里取出来**，事后补不了 ——
                # 之前没取，导致所有实时存档都无法做姿态分析（见 HANDOVER 5）。
                # 单位：pitch/roll/heading 是**弧度**，wheelSlip 是 0~1 比值。
                pitch=p.pitch, roll=p.roll, heading=p.heading,
                wheelSlip=p.wheelSlip,
                # 分段（原来实时采集漏了这两个字段，所有实时存档 sector 全是 0，
                # 回放只能按 ncp 边界估算 —— 见 HANDOVER 6.16）
                sector=g.currentSectorIndex, lastSectorMs=g.lastSectorTime,
                # 游戏内计时：圈边界的权威来源
                completedLaps=g.completedLaps, lastLapMs=g.iLastTime,
            )

            with self._lock:
                self.frames.append(f)
                self._total_frames += 1
                if len(self.frames) > self.max_frames:
                    # 超长采集时丢最早的帧，防止内存爆
                    self.frames = self.frames[-self.max_frames:]
                self.extra = {
                    "current_time_ms": int(g.iCurrentTime),
                    "best_time_ms": int(g.iBestTime),
                    "brakeBias": float(p.brakeBias),
                    "drs": float(p.drs),
                    "engineBrake": int(p.engineBrake),
                    "fuel": float(p.fuel),
                    "maxFuel": float(getattr(self.static, "maxFuel", 0.0) or 0.0),
                    "ersRecoveryLevel": int(p.ersRecoveryLevel),
                    "ersPowerLevel": int(p.ersPowerLevel),
                    "ersCharge": float(p.kersCharge),
                    "kersCurrentKJ": float(p.kersCurrentKJ),
                    "tc": float(p.tc),
                    "abs": float(p.abs),
                    "completedLaps": int(g.completedLaps),
                    "currentSectorIndex": int(g.currentSectorIndex),
                    "lastSectorTime": int(g.lastSectorTime),
                }
                self._update_laps(f, g)

    # ------------------------------------------------------------ 切圈
    def _update_laps(self, f: Frame, g) -> None:
        """
        边跑边切圈。

        **首选游戏内计时 `completedLaps`**（2026-12-04 晚修）
        -----------------------------------------------------
        原来只认 ncp 回绕（>0.9 掉到 <0.1），在**起终点不重合**的赛道上
        完全切错。实测纽北 touristenfahrten（21 圈实测数据）：

            帧8628->8629  cl 0->1  t=309.901->309.942  ncp=0.869
            帧10210->10211              t=362.638       ncp 1->0（回绕）

        游戏终点线在 **ncp 0.869**，而 ncp 回绕在 52.7 秒之后 —— 按 ncp
        切出来的圈速 340.357s，而游戏报的圈速是 308.581s，差 32 秒。
        这个布局中间还强制经过维修区，ncp 几何和实际计时路径不是一回事。

        所以：`completedLaps` 一变就切圈（权威），ncp 回绕只在
        **没有游戏计时信号**时兜底（老数据 / 某些 MOD 不写该字段）。
        """
        if not self._cur_lap_frames:
            self._cur_lap_start_t = f.t

        # ① 游戏计时：completedLaps 递增 = 刚跨过终点线
        cl_wrapped = (self._prev_cl >= 0 and f.completedLaps >= 0
                      and f.completedLaps > self._prev_cl)

        # 2026-12-18 用户实测：开始新一圈（首圈）时，上个不完整圈的
        # mini sector 数据没清掉；后来 23:17 实测又发现"跑完一圈没记录"。
        # 两个现象同源，都是下面这段会话重置判断：
        #
        # ⚠ 实测（monza_raw 图形共享内存）：正常跨线时 **iCurrentTime
        #   先归零、completedLaps 下一帧才 +1**：
        #     帧4256  cl 0→0  curMs 95856→21   lastLapMs=95877
        #     帧4257  cl 0→1  curMs 21→42
        #   旧写法看到 4256 的 curMs 归零（cl 还没变）就立刻清空
        #   `_cur_lap_frames` → 整圈帧被扔；4257 cl 递增时只剩 1~2 帧、
        #   命中「残段≤10 帧丢弃」→ **这圈永远不进 self.laps**。
        #
        # 修法：iCurrentTime 归零时**先记住归零帧在帧列表里的位置**，
        # 等 5 帧看 completedLaps 是否跟上：
        #   - 跟上（正常跨线）→ 照常切圈，帧照常累积（回到旧行为）；
        #   - 没跟上（出场圈不计圈 / 重开）→ 才把归零帧之前的旧残段截掉，
        #     从归零帧起算新圈。
        # 这样 mini sector 不残留、正常圈也能记录。
        cur_ms = int(getattr(g, "iCurrentTime", 0) or 0)
        cl_reset = (self._prev_cl >= 0 and f.completedLaps >= 0
                    and f.completedLaps < self._prev_cl)
        time_reset = (self._prev_cur_ms > 1000 and cur_ms > 0
                      and cur_ms < self._prev_cur_ms - 1000)
        if cl_reset:
            self._cur_lap_frames = []
            self._cur_lap_start_t = f.t
            self._time_reset_idx = None
            self._time_reset_age = 0
        elif self._time_reset_idx is not None and not cl_wrapped:
            # 归零后等待 cl 跟上；超时仍未跟上 → 归零帧就是新圈起点
            self._time_reset_age += 1
            if self._time_reset_age >= 5:
                idx = max(0, min(self._time_reset_idx,
                                 len(self._cur_lap_frames)))
                kept = self._cur_lap_frames[idx:]
                self._cur_lap_frames = kept
                if kept:
                    self._cur_lap_start_t = kept[0].t
                    for fr in kept:
                        fr.lap = self._lap_no + 1
                self._time_reset_idx = None
                self._time_reset_age = 0
        elif time_reset and not cl_wrapped:
            self._time_reset_idx = len(self._cur_lap_frames)
            self._time_reset_age = 0

        # ② ncp 回绕（兜底，且仅在没有游戏计时时才用）
        ncp_wrapped = False
        if not cl_wrapped and self._prev_cl < 0:
            if self._prev_ncp > 0.9 and f.ncp < 0.1:
                gap = math.sqrt((f.x - self._prev_x) ** 2 +
                                (f.y - getattr(self, "_prev_y", f.y)) ** 2 +
                                (f.z - self._prev_z) ** 2)
                if gap < 50:
                    ncp_wrapped = True

        # 跨线但残段太短（<10 帧）不足以成圈：不记圈，但**必须丢弃残段**，
        # 否则它会被算进新圈（mini sector 会带上旧数据）
        if cl_wrapped and len(self._cur_lap_frames) <= 10:
            self._cur_lap_frames = []
            self._cur_lap_start_t = f.t
            self._time_reset_idx = None
            self._time_reset_age = 0

        if (cl_wrapped or ncp_wrapped) and len(self._cur_lap_frames) > 10:
            # 正常跨线：之前挂起的"iCurrentTime 归零"不用再截（cl 跟上了）
            self._time_reset_idx = None
            self._time_reset_age = 0
            self._lap_no += 1
            lap_frames = self._cur_lap_frames
            # **边界帧不共享**（2026-12-04 修）：原来 `lap_frames.append(f)`
            # 让同一个 Frame 对象同时属于上一圈和下一圈，导致
            #   sum(lap.n_samples) = 总帧数 + 圈数 - 1
            # 保存时按 id() 去重所以文件帧数是对的，但 rec["laps"] 记的
            # n_samples 加和比总帧数多 1，回读时 `_laps_from_rec()` 判定
            # "帧数不符"→ 退回 `_split_laps()` → 首圈被误判成出场圈。
            # 现在边界帧 f 归下一圈（它是新一圈的第 0 帧），
            # 上一圈的结束时刻用 f 的时间，但帧列表不含 f。
            dur = f.t - lap_frames[0].t
            # ---- 圈速：以游戏计时为权威（2026-12-05 修）----
            #
            # ⚠ 用户实测：「实时采集里显示的圈速和保存后重新加载的不一样，
            #    而且第一圈把前一个不完整圈的时间也算进去了」。
            #
            # 原因：`lap_frames` 从**采集开始的第一帧**就在累积。如果开采集
            # 时车已经在赛道中段（前一圈没跑完 / 从维修区出来），那么第一次
            # `completedLaps` 递增时，这段帧 = 「半截前圈 + 完整本圈」，
            # `dur` 自然比真实圈速大得多。而旧代码只有在
            # `|dur - rep|/dur <= 10%` 时才采用游戏值 —— 差得越多越不采用，
            # 正好把这种情况挡在外面，于是偏大的 dur 被当成圈速，
            # 还因为 `valid = dur > 5` 成了有效圈、抢了「最快圈」。
            # 保存后 `load_session` 按 `completedLaps` 重新切并走
            # `_build_laps(closed=True)`，得到的是正确的游戏值 —— 两边不一致。
            #
            # 修法：**只要这一圈确实以跨线结束（cl 递增才进来），
            # 游戏圈速就是权威值，直接采用**。`dur` 只作兜底（老数据 /
            # 某些 MOD 不写 `iLastTime`）。
            # 这与 HANDOVER 6.42② 的"不能无条件覆盖"不冲突：那条说的是
            # **回放的残段**（未跨线），而这里进来的前提就是跨了线；
            # 6.42① 也确认 cl 递增那一帧的 `lastLapMs` 已是本圈圈速。
            rep = f.lastLapMs if f.lastLapMs > 0 else 0
            use = dur
            pure = True
            if rep > 0:
                use = rep / 1000.0
                # 帧段是否"只含本圈"：采集起点落在本圈中间时，dur 会明显
                # 大于游戏圈速。20% 容差有实测依据 —— 起终点不重合的赛道
                # （纽北 touristenfahrten）dur 本来就比游戏圈速长 10~12%
                # （不计时路段，见 HANDOVER 6.43），不会被这条误伤。
                if dur > 0 and abs(dur - use) / use > 0.20:
                    pure = False
            lap = Lap(index=self._lap_no,
                      start_frame=0, end_frame=len(lap_frames) - 1,
                      lap_time_s=use, reported_ms=rep, frames=lap_frames,
                      valid=(dur > 5 and pure))
            for fr in lap_frames:
                fr.lap = self._lap_no
            self.laps.append(lap)
            self._cur_lap_frames = []

            # 逐圈自动存档：只标记待存，实际写盘交给 GUI 线程，
            # 避免在采样线程里做磁盘 IO 导致丢帧。
            #
            # **只排有效圈**（2026-12-04 改）：原来只要 lap.valid 就存，
            # 结果不完整圈（出场圈、中断圈）也落盘，回放列表里一堆废数据。
            # 现在两道判据见 lap_is_savable()。注意采样线程里 static 可能
            # 还是残缺的，赛道长度读不到 —— flush_auto_save() 落盘前会
            # 再刷新 static 并**重新判一次**，采样线程这层只是先粗筛。
            if self.auto_save_dir is not None:
                ok, why = self.lap_is_savable(lap)
                if ok:
                    self._pending_save.append(lap)
                else:
                    self.last_save_msg = f"圈{lap.index} 跳过存档：{why}"

        f.lap = self._lap_no + 1
        self._cur_lap_frames.append(f)

        self._prev_ncp = f.ncp
        self._prev_x = f.x
        self._prev_y = f.y
        self._prev_z = f.z
        self._prev_cl = f.completedLaps
        self._prev_cur_ms = cur_ms

    # ------------------------------------------------------------ 保存
    def track_length(self) -> float:
        """赛道长度（米），拿不到返回 0。用于完整性校验。"""
        st = self.static
        return float(getattr(st, "trackSplineLength", 0.0) or 0.0) if st else 0.0

    def lap_is_savable(self, lap: Lap) -> tuple[bool, str]:
        """
        这一圈该不该落盘。返回 (是否保存, 原因)。

        **判据（2026-12-04 起）**：必须是有效圈 ——
          ① `lap.valid`：游戏/切圈逻辑认为跑完了（时长 > 5 s）
          ② `lap.integrity(track_length)` 通过：不是瞬移/暂停/重载造成的假圈

        ② 是必须的：`Lap.valid` 只反映"游戏认为这圈有效"，**抓不到瞬移假圈**。
        实测踩到过 melbourne 一份 40.376 s / 5241 m 的残圈（平均 467 km/h），
        `meta.valid` 却是 true，直接污染了历史最快记录（见 HANDOVER 6.19）。
        单圈存档里再写一次 `meta.valid` 也是同样的坑，所以这里统一拦。

        **注意**：实时采集时 `static` 可能是连接瞬间的残缺快照，赛道长度读不到。
        那时 `integrity()` 只剩 ncp 覆盖率一条判据 —— 仍能拦掉"只跑了半圈"
        和"进度没走完"的圈，但拦不住瞬移。`flush_auto_save()` 会先刷新
        static 再判，所以正常路径拿得到长度。
        """
        if not lap.valid:
            return False, "无效圈"
        bad = lap.integrity(self.track_length())
        if bad:
            return False, f"数据异常（{bad}）"
        return True, ""

    # ------------------------------------------------------------ 自动存档
    def flush_auto_save(self, max_items: int = 3) -> list[Path]:
        """
        把待存档的圈写出为独立 json（由 GUI 线程调用）。

        每个文件命名 live_<时间戳>_lap<圈号>_<圈速>.json，
        可以直接用回放模式打开。

        **落盘前重新判一次**（2026-12-04）：采样线程入队时 static 可能还是
        残缺的，`track_length()` 读到 0，完整性校验只剩 ncp 一条判据。
        这里先 `_refresh_static()` 拿到真实赛道长度，再用完整判据复核；
        不合格的圈直接丢弃并记录原因，不写盘。
        """
        if self.auto_save_dir is None:
            return []
        out: list[Path] = []
        with self._lock:
            if not self._pending_save:
                return []
            todo = self._pending_save[:max_items]
            del self._pending_save[:max_items]

        # 单圈文件也要带 static，回放才能识别车与赛道。
        # 先刷新一次：连接时的 static 快照可能不完整（见 _refresh_static）
        self._refresh_static()
        static_hex = self._static_hex

        self.auto_save_dir.mkdir(parents=True, exist_ok=True)
        for lap in todo:
            ok, why = self.lap_is_savable(lap)
            if not ok:
                self.last_save_msg = f"圈{lap.index} 跳过存档：{why}"
                continue
            try:
                p = _save_lap(lap, static_hex, self.sample_hz,
                              self.auto_save_dir)
                out.append(p)
                self.saved_laps.append(p)
                self.last_save_msg = f"已存档 {p.name}"
            except Exception as e:
                self.last_save_msg = f"存档失败: {e}"
        return out

    # ------------------------------------------------------------ 读取
    def snapshot(self) -> tuple[list[Frame], list[Lap], Frame | None]:
        """给 GUI 用的快照：已完成圈 + 当前进行中的圈 + 最新帧。"""
        with self._lock:
            laps = list(self.laps)
            cur = list(self._cur_lap_frames)
            latest = self.frames[-1] if self.frames else None
        out = list(laps)
        if len(cur) > 5:
            out.append(Lap(index=self._lap_no + 1,
                           start_frame=0, end_frame=len(cur) - 1,
                           lap_time_s=cur[-1].t - cur[0].t,
                           frames=cur, valid=False))
        return out, laps, latest

    def current_lap_partial(self) -> Lap | None:
        """
        当前这一圈（未完成）的即时信息。

        `lap_time_s` 用**帧时刻差**（墙钟滑过时间）。回放侧的完整圈用游戏
        `iLastTime`，但正在跑的这圈游戏还没写值，只能自己计时 ——
        这也是为什么它和最终圈速会差一点（游戏计时 vs 采样时钟）。

        ⚠ 采集刚开始的残段（`_lap_no == 0` 且已跑很久）会显得"圈速很大"：
        那是从**开采集那一刻**算起的，前面那段可能不是完整一圈。
        界面上要标明，别让人以为跑出了慢圈（见 HANDOVER 6.56）。
        """
        with self._lock:
            cur = list(self._cur_lap_frames)
        if len(cur) < 5:
            return None
        return Lap(index=self._lap_no + 1, start_frame=0,
                   end_frame=len(cur) - 1,
                   lap_time_s=cur[-1].t - cur[0].t,
                   frames=cur, valid=False)

    def best_lap(self) -> Lap | None:
        with self._lock:
            cand = [l for l in self.laps if l.valid and l.lap_time_s > 5]
        return min(cand, key=lambda l: l.lap_time_s) if cand else None

    def stats(self) -> dict:
        with self._lock:
            n = len(self.frames)
            latest = self.frames[-1] if self.frames else None
            nlaps = len(self.laps)
        return {
            "frames": n,
            "laps": nlaps,
            "latest": latest,
            "running": self.running,
            "error": self.error,
        }

    # ------------------------------------------------------------ 转换/保存
    def to_session(self) -> Session:
        """把实时数据打包成与回放相同的 Session，便于复用绘制与保存。"""
        with self._lock:
            frames = list(self.frames)
            laps = list(self.laps)
            st = self.static
        s = Session(path="<live>", static=st, frames=frames, laps=laps,
                    rate_hz=self.sample_hz,
                    duration_s=(frames[-1].t - frames[0].t) if frames else 0.0)
        if laps:
            s.warnings.append(f"实时采集：{len(laps)} 个完整圈")
        return s

    def _refresh_static(self) -> None:
        """
        重新从共享内存读 static，并更新 self.static / self._static_hex。

        **为什么需要这个**：`connect()` 时刻的 static 可能是不完整的。
        实测（2026-12-03）：采集存出的文件落到 `data/unknown_unknown/`，
        说明保存时 `static.track` 和 `static.carModel` 都是空串，
        但文件里的 `static_hex` 本身完好 —— 重新解析就能读出
        `ks_silverstone` / `cim_2008_ferrari`。

        原因是时序：连上共享内存的那一刻游戏可能还在加载赛道，
        static 块只写了一半（字符串字段还是 0）。之后游戏写完了，
        但 `self.static` 一直是连接时那份残缺快照，再也没更新过。

        所以：**每次保存前都重读一次**，拿到的一定是最终值。
        共享内存已经关闭时退回缓存，不会变差。
        """
        raw = None
        try:
            if "static" in self._shm:
                raw = self._shm["static"].read(SIZES["static"])
        except Exception:
            raw = None

        if raw is None:
            # 断开状态：用缓存的字节重新解析一遍（缓存本身可能是好的）
            if self._static_hex:
                try:
                    raw = bytes.fromhex(self._static_hex)
                except ValueError:
                    raw = None

        if raw:
            fresh = parse_static(raw)
            # 只在新的更完整时才覆盖：避免把已读到的有效值改成空
            if fresh.track or fresh.carModel:
                self.static = fresh
            self._static_hex = raw.hex()

    def save(self, path: str | Path) -> Path:
        """
        保存成与 record 脚本完全兼容的 json，之后可当回放打开。

        **只保存有效圈**（2026-12-04 改）：原来的做法是整段 session 的
        全部帧原样落盘，包含出场圈、中断圈、瞬移残圈。回放打开后
        列表里一堆"不完整"，还得靠 `integrity()` 二次过滤。

        现在按圈裁剪：只保留通过 `lap_is_savable()` 的圈（valid + 完整性），
        并且**保留这些圈之间的帧**（不重排时间戳，保持原始采样顺序）。

        边界情况：
          - **一个有效圈都没有** → 抛 LiveError，不产出垃圾文件。
          - 有效圈不连续（中间夹着无效圈）→ 无效圈那段的帧丢掉，
            有效圈之间的时间戳会出现跳变。这是有意的：那些帧本来就不该进分析。
          - 结尾正在跑的那一圈永远没"完成"，所以不会被保存 —— 这是
            "只记有效圈"的必然结果，不是 bug。
        """
        path = Path(path)
        # 保存前刷新 static：连接时的快照可能不完整（见 _refresh_static）
        self._refresh_static()
        with self._lock:
            frames = list(self.frames)
            laps = list(self.laps)
            st = self.static
        if not frames or st is None:
            raise LiveError(0, "没有数据可保存")

        keep = [l for l in laps if self.lap_is_savable(l)[0]]
        if not keep:
            raise LiveError(0, "没有有效圈可保存")

        # 按圈取帧：保持原始顺序与时间戳，只保留有效圈覆盖的帧
        keep_ids = set()
        for l in keep:
            for f in l.frames:
                keep_ids.add(id(f))
        sel = [f for f in frames if id(f) in keep_ids]
        if not sel:
            raise LiveError(0, "没有有效圈可保存")

        static_hex = self._static_hex
        _write_rec(path, sel, static_hex, self.sample_hz,
                   kept_laps=keep, dropped=len(laps) - len(keep))
        return path


# ==================================================================== 存档

def _frames_to_parsed(frames: list[Frame]) -> dict:
    """把 Frame 列表转成可 JSON 序列化的字典。

    2026-12-26 优化：原来每个带小数的列都用 Python 列表推导逐值 round
    （一圈 2 万帧 × 17 列 ≈ 34 万次 round，4 次写最快圈 136 万次、0.5s+）；
    改成 `np.fromiter` 批量取列 + `np.round(...).tolist()`，结果仍是普通
    Python float/int 列表，JSON 结构不变。
    """
    n = len(frames)

    def _floats(attr):
        return np.fromiter((getattr(f, attr) for f in frames),
                           dtype=float, count=n)

    def _ints(attr):
        return np.fromiter((getattr(f, attr) for f in frames),
                           dtype=np.int64, count=n).tolist()

    def _round(attr, nd):
        if n == 0:
            return []
        return np.round(_floats(attr), nd).tolist()

    def _tuples(attr):
        return [list(getattr(f, attr)) for f in frames]

    return {
        "kmh": _round("kmh", 3),
        "rpm": _ints("rpm"),
        "gear": _ints("gear"),
        "gas": _round("gas", 4),
        "brake": _round("brake", 4),
        "steer": _round("steer", 5),
        "ncp": _round("ncp", 6),
        "dist": _round("dist", 2),
        "x": _round("x", 2),
        "y": _round("y", 2),
        "z": _round("z", 2),
        "ersCharge": _round("ersCharge", 5),
        "ersCharging": _ints("ersCharging"),
        "ersPowerLevel": _ints("ersPowerLevel"),
        "ersRecoveryLevel": _ints("ersRecoveryLevel"),
        "inPit": _ints("inPit"),
        "inPitLane": _ints("inPitLane"),
        "flag": _ints("flag"),
        "penalty": _round("penalty", 3),
        "sector": _ints("sector"),
        "lastSectorMs": _ints("lastSectorMs"),
        # 游戏内计时（圈边界的权威来源，见 session.Frame 的说明）
        "completedLaps": _ints("completedLaps"),
        "lastLapMs": _ints("lastLapMs"),
        "accGx": _round("accGx", 4),
        "accGy": _round("accGy", 4),
        "accGz": _round("accGz", 4),
        "tyresPressure": _tuples("tyresPressure"),
        "tyresCoreTemp": _tuples("tyresCoreTemp"),
        "tyresTempI": _tuples("tyresTempI"),
        "tyresTempM": _tuples("tyresTempM"),
        "tyresTempO": _tuples("tyresTempO"),
        "tyresWear": _tuples("tyresWear"),
        "brakeTemp": _tuples("brakeTemp"),
        # 车身姿态 + 四轮滑移率（2026-12-08 新增）
        #
        # ⚠ **写盘的键名是回放读取的依据**：`_load_from_parsed` 靠
        # "`pitch` 键在不在"判断这份数据有没有姿态（而不是靠值是否为 0，
        # 因为水平直道上 pitch 本来就是 0）。所以这里的键名不能改，
        # 也不能为了省体积在没数据时省略 —— 省略就等于"老存档"，
        # 界面会正确地显示"无姿态数据"。
        "pitch": _round("pitch", 5),
        "roll": _round("roll", 5),
        "heading": _round("heading", 5),
        "wheelSlip": _tuples("wheelSlip"),
    }


def _write_rec(path: Path, frames: list[Frame], static_hex: str,
               rate_hz: float, kept_laps: list[Lap] | None = None,
               dropped: int = 0) -> None:
    rec = {
        "duration_s": (frames[-1].t - frames[0].t) if frames else 0.0,
        "rate_hz": rate_hz,
        "frames": len(frames),
        "static_hex": static_hex,
        "physics_hex": [],
        "graphics_hex": [],
        "timestamps": [round(f.t, 4) for f in frames],
        "parsed": _frames_to_parsed(frames),
    }
    # 只存有效圈时，把圈清单也写进去 —— 否则回放要靠重新切圈，
    # 而裁剪过的帧序列里无效圈已经没了，切出来的圈号会和采集时不一致。
    if kept_laps is not None:
        rec["laps"] = [
            {"index": l.index,
             "lap_time_s": round(l.lap_time_s, 3),
             "frames": l.n_samples,
             "valid": bool(l.valid)}
            for l in kept_laps
        ]
        rec["dropped_laps"] = dropped
    path.write_text(json.dumps(rec), encoding="utf-8")


def _save_lap(lap: Lap, static_hex: str, rate_hz: float,
              out_dir: Path) -> Path:
    """把单独一圈写成一个 json 文件（可被回放模式直接打开）。"""
    from datetime import datetime

    name = (f"live_{datetime.now():%Y%m%d_%H%M%S}"
            f"_lap{lap.index:02d}_{lap.lap_time_s:07.3f}s.json")
    path = out_dir / name
    rec = {
        "duration_s": lap.lap_time_s,
        "rate_hz": rate_hz,
        "frames": lap.n_samples,
        "static_hex": static_hex,
        "physics_hex": [],
        "graphics_hex": [],
        "timestamps": [round(f.t - lap.frames[0].t, 4) for f in lap.frames],
        "parsed": _frames_to_parsed(lap.frames),
        "meta": {
            "lap_index": lap.index,
            "lap_time_s": round(lap.lap_time_s, 3),
            "valid": lap.valid,
        },
    }
    path.write_text(json.dumps(rec), encoding="utf-8")
    return path
