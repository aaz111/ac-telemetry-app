"""
AC 遥测结构解析 —— 偏移全部来自 7 轮实车验证。

不依赖 GUI，可单独使用。
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

# ------------------------------------------------------------------ 常量

# physics 结构体在 1.16 的有效长度
PHYSICS_SIZE = 800
GRAPHICS_SIZE = 400
STATIC_SIZE = 700

# AC_STATUS
STATUS_NAMES = {0: "OFF", 1: "REPLAY", 2: "LIVE", 3: "PAUSE"}
# AC_SESSION_TYPE
SESSION_NAMES = {-1: "UNKNOWN", 0: "PRACTICE", 1: "QUALIFY", 2: "RACE",
                 3: "HOTLAP", 4: "TIME_ATTACK", 5: "DRIFT", 6: "DRAG"}
# AC_FLAG_TYPE
FLAG_NAMES = {0: "NO_FLAG", 1: "BLUE", 2: "YELLOW", 3: "BLACK",
              4: "WHITE", 5: "CHECKERED", 6: "PENALTY"}


def _wstr(raw: bytes, off: int, maxchars: int) -> str:
    data = raw[off:off + maxchars * 2]
    end = len(data)
    for i in range(0, len(data) - 1, 2):
        if data[i] == 0 and data[i + 1] == 0:
            end = i
            break
    try:
        return data[:end].decode("utf-16-le")
    except UnicodeDecodeError:
        return data[:end].decode("utf-16-le", "ignore")


class _Buf:
    __slots__ = ("raw",)

    def __init__(self, raw: bytes):
        self.raw = raw

    def i(self, off: int) -> int:
        if off + 4 > len(self.raw):
            return 0
        return struct.unpack_from("<i", self.raw, off)[0]

    def f(self, off: int) -> float:
        if off + 4 > len(self.raw):
            return 0.0
        v = struct.unpack_from("<f", self.raw, off)[0]
        return v if math.isfinite(v) else 0.0

    def fa(self, off: int, n: int) -> tuple[float, ...]:
        return tuple(self.f(off + 4 * k) for k in range(n))

    def ia(self, off: int, n: int) -> tuple[int, ...]:
        return tuple(self.i(off + 4 * k) for k in range(n))

    def w(self, off: int, n: int) -> str:
        return _wstr(self.raw, off, n)


# ------------------------------------------------------------------ 结构

@dataclass(slots=True)
class Physics:
    packetId: int = 0
    gas: float = 0.0
    brake: float = 0.0
    fuel: float = 0.0
    gear: int = 0
    rpms: int = 0
    steerAngle: float = 0.0
    speedKmh: float = 0.0
    velocity: tuple[float, float, float] = (0.0, 0.0, 0.0)
    accG: tuple[float, float, float] = (0.0, 0.0, 0.0)

    wheelSlip: tuple[float, ...] = ()
    wheelLoad: tuple[float, ...] = ()
    wheelsPressure: tuple[float, ...] = ()
    wheelAngularSpeed: tuple[float, ...] = ()
    tyreWear: tuple[float, ...] = ()
    tyreDirtyLevel: tuple[float, ...] = ()
    tyreCoreTemperature: tuple[float, ...] = ()
    camberRAD: tuple[float, ...] = ()
    suspensionTravel: tuple[float, ...] = ()

    drs: float = 0.0
    tc: float = 0.0
    heading: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    cgHeight: float = 0.0
    carDamage: tuple[float, ...] = ()
    numberOfTyresOut: int = 0
    pitLimiterOn: int = 0
    abs: float = 0.0
    kersCharge: float = 0.0
    kersInput: float = 0.0
    autoShifterOn: int = 0
    rideHeight: tuple[float, float] = (0.0, 0.0)
    turboBoost: float = 0.0
    ballast: float = 0.0
    airDensity: float = 0.0
    airTemp: float = 0.0
    roadTemp: float = 0.0
    localAngularVel: tuple[float, float, float] = (0.0, 0.0, 0.0)
    finalFF: float = 0.0
    performanceMeter: float = 0.0
    engineBrake: int = 0
    ersRecoveryLevel: int = 0
    ersPowerLevel: int = 0
    ersHeatCharging: int = 0
    ersIsCharging: int = 0
    # 本圈已用的 ERS 能量（kJ，AC 共享内存 physics+336）
    # （2026-12-18 加：用于仪表「单圈可用电量」= MAX_KJ_PER_LAP - 本值）
    kersCurrentKJ: float = 0.0

    brakeTemp: tuple[float, ...] = ()
    padLife: float = 0.0
    tyreTempI: tuple[float, ...] = ()
    tyreTempM: tuple[float, ...] = ()
    tyreTempO: tuple[float, ...] = ()
    tyreContactPoint: tuple[tuple[float, float, float], ...] = ()
    tyreContactNormal: tuple[tuple[float, float, float], ...] = ()
    tyreContactHeading: tuple[tuple[float, float, float], ...] = ()
    brakeBias: float = 0.0
    localVelocity: tuple[float, float, float] = (0.0, 0.0, 0.0)
    P2PActivations: int = 0
    P2PStatus: int = 0
    currentMaxRpm: int = 0

    @property
    def speedMs(self) -> float:
        return self.speedKmh / 3.6

    @property
    def gearNum(self) -> int:
        """
        挡位数字（绘图用）。R=-1, N=0, 1挡=1, 2挡=2 …

        AC 共享内存里 gear 的编码是：
            0 = R（倒挡）
            1 = N（空挡）
            2 = 1 挡
            3 = 2 挡 …
        实测佐证：gear=2 时车速 0~124 km/h（1 挡起步），
        gear=9 时 266~336 km/h（最高挡）；
        f2004 是 7 速，gear 范围 0~8；sf70h 是 8 速，范围 1~9。
        """
        if self.gear <= 0:
            return -1
        return self.gear - 1

    @property
    def gearLabel(self) -> str:
        """挡位文字：R / N / 1 / 2 …"""
        n = self.gearNum
        if n < 0:
            return "R"
        if n == 0:
            return "N"
        return str(n)


@dataclass(slots=True)
class Graphics:
    packetId: int = 0
    status: int = 0
    session: int = 0
    currentTime: str = ""
    lastTime: str = ""
    bestTime: str = ""
    split: str = ""
    completedLaps: int = 0
    position: int = 0
    iCurrentTime: int = 0
    iLastTime: int = 0
    iBestTime: int = 0
    sessionTimeLeft: float = 0.0
    distanceTraveled: float = 0.0
    isInPit: int = 0
    currentSectorIndex: int = 0
    lastSectorTime: int = 0
    numberOfLaps: int = 0
    tyreCompound: str = ""
    replayTimeMultiplier: float = 0.0
    normalizedCarPosition: float = 0.0
    carCoordinates: tuple[float, float, float] = (0.0, 0.0, 0.0)
    penaltyTime: float = 0.0
    flag: int = 0
    idealLineOn: int = 0
    isInPitLane: int = 0
    surfaceGrip: float = 0.0
    mandatoryPitDone: int = 0
    windSpeed: float = 0.0
    windDirection: float = 0.0

    @property
    def statusName(self) -> str:
        return STATUS_NAMES.get(self.status, str(self.status))

    @property
    def sessionName(self) -> str:
        return SESSION_NAMES.get(self.session, str(self.session))

    @property
    def flagName(self) -> str:
        return FLAG_NAMES.get(self.flag, str(self.flag))


@dataclass(slots=True)
class Static:
    smVersion: str = ""
    acVersion: str = ""
    numberOfSessions: int = 0
    numCars: int = 0
    carModel: str = ""
    track: str = ""
    playerName: str = ""
    playerSurname: str = ""
    playerNick: str = ""
    sectorCount: int = 0
    maxTorque: float = 0.0
    maxPower: float = 0.0
    maxRpm: int = 0
    maxFuel: float = 0.0
    suspensionMaxTravel: tuple[float, ...] = ()
    tyreRadius: tuple[float, ...] = ()
    maxTurboBoost: float = 0.0
    penaltiesEnabled: int = 0
    aidFuelRate: float = 0.0
    aidTireRate: float = 0.0
    aidMechanicalDamage: float = 0.0
    aidAllowTyreBlankets: int = 0
    aidStability: float = 0.0
    aidAutoClutch: int = 0
    aidAutoBlip: int = 0
    hasDRS: int = 0
    hasERS: int = 0
    hasKERS: int = 0
    kersMaxJ: float = 0.0
    engineBrakeSettingsCount: int = 0
    ersPowerControllerCount: int = 0
    trackSplineLength: float = 0.0
    trackConfiguration: str = ""
    ersMaxJ: float = 0.0

    @property
    def hasHybrid(self) -> bool:
        return bool(self.hasERS or self.hasKERS) or self.ersMaxJ > 0


# ------------------------------------------------------------------ 解析

def parse_physics(raw: bytes) -> Physics:
    b = _Buf(raw)
    p = Physics()
    p.packetId = b.i(0)
    p.gas = b.f(4)
    p.brake = b.f(8)
    p.fuel = b.f(12)
    p.gear = b.i(16)
    p.rpms = b.i(20)
    p.steerAngle = b.f(24)
    p.speedKmh = b.f(28)
    p.velocity = (b.f(32), b.f(36), b.f(40))
    p.accG = (b.f(44), b.f(48), b.f(52))

    p.wheelSlip = b.fa(56, 4)
    p.wheelLoad = b.fa(72, 4)
    p.wheelsPressure = b.fa(88, 4)
    p.wheelAngularSpeed = b.fa(104, 4)
    p.tyreWear = b.fa(120, 4)
    p.tyreDirtyLevel = b.fa(136, 4)
    p.tyreCoreTemperature = b.fa(152, 4)
    p.camberRAD = b.fa(168, 4)
    p.suspensionTravel = b.fa(184, 4)

    p.drs = b.f(200)
    p.tc = b.f(204)
    p.heading = b.f(208)
    p.pitch = b.f(212)
    p.roll = b.f(216)
    p.cgHeight = b.f(220)
    p.carDamage = b.fa(224, 5)
    p.numberOfTyresOut = b.i(244)
    p.pitLimiterOn = b.i(248)
    p.abs = b.f(252)
    p.kersCharge = b.f(256)
    p.kersInput = b.f(260)
    p.autoShifterOn = b.i(264)
    p.rideHeight = (b.f(268), b.f(272))
    p.turboBoost = b.f(276)
    p.ballast = b.f(280)
    p.airDensity = b.f(284)
    p.airTemp = b.f(288)
    p.roadTemp = b.f(292)
    p.localAngularVel = (b.f(296), b.f(300), b.f(304))
    p.finalFF = b.f(308)
    p.performanceMeter = b.f(312)
    p.engineBrake = b.i(316)
    p.ersRecoveryLevel = b.i(320)
    p.ersPowerLevel = b.i(324)
    p.ersHeatCharging = b.i(328)
    p.ersIsCharging = b.i(332)
    p.kersCurrentKJ = b.f(336)

    p.brakeTemp = b.fa(348, 4)
    p.padLife = b.f(364)
    p.tyreTempI = b.fa(368, 4)
    p.tyreTempM = b.fa(384, 4)
    p.tyreTempO = b.fa(400, 4)

    p.tyreContactPoint = tuple(
        (b.f(420 + 12 * k), b.f(424 + 12 * k), b.f(428 + 12 * k)) for k in range(4))
    p.tyreContactNormal = tuple(
        (b.f(468 + 12 * k), b.f(472 + 12 * k), b.f(476 + 12 * k)) for k in range(4))
    p.tyreContactHeading = tuple(
        (b.f(516 + 12 * k), b.f(520 + 12 * k), b.f(524 + 12 * k)) for k in range(4))

    p.brakeBias = b.f(564)
    p.localVelocity = (b.f(568), b.f(572), b.f(576))
    p.P2PActivations = b.i(580)
    p.P2PStatus = b.i(584)
    p.currentMaxRpm = b.i(588)
    return p


def parse_graphics(raw: bytes) -> Graphics:
    b = _Buf(raw)
    g = Graphics()
    g.packetId = b.i(0)
    g.status = b.i(4)
    g.session = b.i(8)
    g.currentTime = b.w(12, 15)
    g.lastTime = b.w(42, 15)
    g.bestTime = b.w(72, 15)
    g.split = b.w(102, 15)
    g.completedLaps = b.i(132)
    g.position = b.i(136)
    g.iCurrentTime = b.i(140)
    g.iLastTime = b.i(144)
    g.iBestTime = b.i(148)
    g.sessionTimeLeft = b.f(152)
    g.distanceTraveled = b.f(156)
    g.isInPit = b.i(160)
    g.currentSectorIndex = b.i(164)
    g.lastSectorTime = b.i(168)
    g.numberOfLaps = b.i(172)
    g.tyreCompound = b.w(176, 33)
    g.replayTimeMultiplier = b.f(244)
    g.normalizedCarPosition = b.f(248)
    g.carCoordinates = (b.f(252), b.f(256), b.f(260))
    g.penaltyTime = b.f(264)
    g.flag = b.i(268)
    g.idealLineOn = b.i(272)
    g.isInPitLane = b.i(276)
    g.surfaceGrip = b.f(280)
    g.mandatoryPitDone = b.i(284)
    g.windSpeed = b.f(288)
    g.windDirection = b.f(292)
    return g


def parse_static(raw: bytes) -> Static:
    b = _Buf(raw)
    s = Static()
    s.smVersion = b.w(0, 15)
    s.acVersion = b.w(30, 15)
    s.numberOfSessions = b.i(60)
    s.numCars = b.i(64)
    s.carModel = b.w(68, 33)
    s.track = b.w(134, 33)
    s.playerName = b.w(200, 33)
    s.playerSurname = b.w(266, 33)
    s.playerNick = b.w(332, 33)
    s.sectorCount = b.i(400)
    s.maxTorque = b.f(404)
    s.maxPower = b.f(408)
    s.maxRpm = b.i(412)
    s.maxFuel = b.f(416)
    s.suspensionMaxTravel = b.fa(420, 4)
    s.tyreRadius = b.fa(436, 4)
    s.maxTurboBoost = b.f(452)
    s.penaltiesEnabled = b.i(464)
    s.aidFuelRate = b.f(468)
    s.aidTireRate = b.f(472)
    s.aidMechanicalDamage = b.f(476)
    s.aidAllowTyreBlankets = b.i(480)
    s.aidStability = b.f(484)
    s.aidAutoClutch = b.i(488)
    s.aidAutoBlip = b.i(492)
    s.hasDRS = b.i(496)
    s.hasERS = b.i(500)
    s.hasKERS = b.i(504)
    s.kersMaxJ = b.f(508)
    s.engineBrakeSettingsCount = b.i(512)
    s.ersPowerControllerCount = b.i(516)
    s.trackSplineLength = b.f(520)
    s.trackConfiguration = b.w(524, 33)
    s.ersMaxJ = b.f(592)
    return s
