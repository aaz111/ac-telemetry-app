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
            )

            with self._lock:
                self.frames.append(f)
                self._total_frames += 1
                if len(self.frames) > self.max_frames:
                    # 超长采集时丢最早的帧，防止内存爆
                    self.frames = self.frames[-self.max_frames:]
                self._update_laps(f, g)

    # ------------------------------------------------------------ 切圈
    def _update_laps(self, f: Frame, g) -> None:
        """边跑边切圈。判据与回放一致：ncp 从 >0.9 掉到 <0.1 且坐标没跳远。"""
        if not self._cur_lap_frames:
            self._cur_lap_start_t = f.t

        # 真回绕判断
        wrapped = False
        if self._prev_ncp > 0.9 and f.ncp < 0.1:
            gap = math.sqrt((f.x - self._prev_x) ** 2 +
                            (f.y - getattr(self, "_prev_y", f.y)) ** 2 +
                            (f.z - self._prev_z) ** 2)
            if gap < 50:
                wrapped = True

        if wrapped and len(self._cur_lap_frames) > 10:
            self._lap_no += 1
            lap_frames = self._cur_lap_frames
            lap_frames.append(f)          # 边界的这一帧算上一圈结束
            dur = f.t - lap_frames[0].t
            lap = Lap(index=self._lap_no,
                      start_frame=0, end_frame=len(lap_frames) - 1,
                      lap_time_s=dur, frames=lap_frames,
                      valid=(dur > 5))
            for fr in lap_frames:
                fr.lap = self._lap_no
            self.laps.append(lap)
            self._cur_lap_frames = []

            # 逐圈自动存档：只标记待存，实际写盘交给 GUI 线程，
            # 避免在采样线程里做磁盘 IO 导致丢帧。
            if self.auto_save_dir is not None and lap.valid:
                self._pending_save.append(lap)

        f.lap = self._lap_no + 1
        self._cur_lap_frames.append(f)

        self._prev_ncp = f.ncp
        self._prev_x = f.x
        self._prev_y = f.y
        self._prev_z = f.z

    # ------------------------------------------------------------ 自动存档
    def flush_auto_save(self, max_items: int = 3) -> list[Path]:
        """
        把待存档的圈写出为独立 json（由 GUI 线程调用）。

        每个文件命名 live_<时间戳>_lap<圈号>_<圈速>.json，
        可以直接用回放模式打开。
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
        """保存成与 record 脚本完全兼容的 json，之后可当回放打开。"""
        path = Path(path)
        # 保存前刷新 static：连接时的快照可能不完整（见 _refresh_static）
        self._refresh_static()
        with self._lock:
            frames = list(self.frames)
            st = self.static
        if not frames or st is None:
            raise LiveError(0, "没有数据可保存")

        static_hex = self._static_hex

        _write_rec(path, frames, static_hex, self.sample_hz)
        return path


# ==================================================================== 存档

def _frames_to_parsed(frames: list[Frame]) -> dict:
    """把 Frame 列表转成可 JSON 序列化的字典。"""
    return {
        "kmh": [round(f.kmh, 3) for f in frames],
        "rpm": [f.rpm for f in frames],
        "gear": [f.gear for f in frames],
        "gas": [round(f.gas, 4) for f in frames],
        "brake": [round(f.brake, 4) for f in frames],
        "steer": [round(f.steer, 5) for f in frames],
        "ncp": [round(f.ncp, 6) for f in frames],
        "dist": [round(f.dist, 2) for f in frames],
        "x": [round(f.x, 2) for f in frames],
        "y": [round(f.y, 2) for f in frames],
        "z": [round(f.z, 2) for f in frames],
        "ersCharge": [round(f.ersCharge, 5) for f in frames],
        "ersCharging": [f.ersCharging for f in frames],
        "ersPowerLevel": [f.ersPowerLevel for f in frames],
        "ersRecoveryLevel": [f.ersRecoveryLevel for f in frames],
        "inPit": [f.inPit for f in frames],
        "inPitLane": [f.inPitLane for f in frames],
        "flag": [f.flag for f in frames],
        "penalty": [round(f.penalty, 3) for f in frames],
        "sector": [f.sector for f in frames],
        "lastSectorMs": [f.lastSectorMs for f in frames],
        "accGx": [round(f.accGx, 4) for f in frames],
        "accGy": [round(f.accGy, 4) for f in frames],
        "accGz": [round(f.accGz, 4) for f in frames],
        "tyresPressure": [list(f.tyresPressure) for f in frames],
        "tyresCoreTemp": [list(f.tyresCoreTemp) for f in frames],
        "tyresTempI": [list(f.tyresTempI) for f in frames],
        "tyresTempM": [list(f.tyresTempM) for f in frames],
        "tyresTempO": [list(f.tyresTempO) for f in frames],
        "tyresWear": [list(f.tyresWear) for f in frames],
        "brakeTemp": [list(f.brakeTemp) for f in frames],
    }


def _write_rec(path: Path, frames: list[Frame], static_hex: str,
               rate_hz: float) -> None:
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
