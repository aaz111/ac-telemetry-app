"""
AC AI 线（fast_lane.ai / ideal_line.ai）解析。

为什么需要它
------------
`map.png` 是光栅图，精度上限就是一个像素（monza 1.4 m，全库 0.31~5.00
m/px 中位 1.0）。`map.ini` 只有 8 个标量，推不出更细的几何。

而同一赛道目录下的 `ai/fast_lane.ai` 是 **float32 全精度的世界坐标
中心线**：monza 3750 点、点间距 1.53 m、折线总长 5753.3 m（官方 5793 m，
差 0.7%）。它没有栅格化、没有配准误差，是本项目能拿到的最高精度
赛道几何。60 个赛道里 59 个有。

二进制格式（实测反推，monza / spa / nordschleife 三份一致）
----------------------------------------------------------
```
偏移 0:  int32  version      = 7
偏移 4:  int32  numPoints    = 3750
偏移 8:  点记录数组，每点 20 字节：
            +0  float32 x         世界坐标 x (m)
            +4  float32 y         世界坐标 y (m)，高程
            +8  float32 z         世界坐标 z (m)
           +12  float32 dist      沿线纵向弧长 (m)，与累计弧长相关 1.000000
           +16  int32   index     自增序号，与数组下标一致
```

验证 `dist` 字段：它与"逐点折线累计长度"的相关系数是 **1.000000**，
中位差 3.18 m（单调偏移，不是随机误差），所以确认是纵向弧长。

为什么取 x/z 不取 x/y：AC 的世界坐标里 **y 是高程**，平面图用 (x, z)。
这和 `Frame.x/y/z` 的语义一致（`graphics.carCoordinates` 的 0/1/2）。

限制
----
**它只是一条中心线，不含赛道宽度**。要真边界只能解析 kn5 路面 mesh
（monza.kn5 有 316 MB），本模块不做。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .track_map import ac_tracks_dir

# 已知的 AI 线文件名，按优先级
AI_FILES = [
    ("ai", "fast_lane.ai"),
    ("data", "ideal_line.ai"),
    ("ai", "pit_lane.ai"),
]

REC_SIZE = 20          # 每个点 20 字节
HEADER_SIZE = 16       # magic 之外：version + numPoints，点在 +16 开始
_MIN_POINTS = 20
_MAX_POINTS = 500_000


@dataclass
class AILine:
    """一条 AI 中心线。"""

    track: str
    layout: str
    path: Path
    version: int
    points: np.ndarray                 # (N, 3) float64，世界坐标 x/y/z
    dist: np.ndarray                   # (N,) 沿线纵向弧长 m

    # 缓存
    _length: float = field(default=0.0, repr=False)

    # -------------------------------------------------- 基本量
    @property
    def n(self) -> int:
        return len(self.points)

    @property
    def xz(self) -> np.ndarray:
        """平面坐标 (N, 2) = (x, z)。绘制赛道俯视图用这个。"""
        return self.points[:, [0, 2]]

    def length(self) -> float:
        """折线总长（米）。"""
        if self._length <= 0 and self.n >= 2:
            self._length = float(np.linalg.norm(
                np.diff(self.xz, axis=0), axis=1).sum())
        return self._length

    def median_spacing(self) -> float:
        """点间距中位数（米）—— 即这条中心线的空间分辨率。"""
        if self.n < 2:
            return 0.0
        seg = np.linalg.norm(np.diff(self.xz, axis=0), axis=1)
        return float(np.median(seg))

    def bounds(self) -> tuple[float, float, float, float]:
        """平面包围盒 (xmin, xmax, zmin, zmax)。"""
        x, z = self.points[:, 0], self.points[:, 2]
        return float(x.min()), float(x.max()), float(z.min()), float(z.max())

    # -------------------------------------------------- 采样
    def resample(self, n: int = 1000) -> np.ndarray:
        """沿弧长等距重采样，返回 (n, 2) 的 (x, z)。"""
        if self.n < 2:
            return self.xz.copy()
        seg = np.linalg.norm(np.diff(self.xz, axis=0), axis=1)
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        if cum[-1] <= 1e-9:
            return self.xz[:1].repeat(n, axis=0)
        grid = np.linspace(0.0, cum[-1], n)
        return np.stack([np.interp(grid, cum, self.points[:, 0]),
                         np.interp(grid, cum, self.points[:, 2])], axis=1)

    def nearest(self, x: float, z: float) -> tuple[int, float]:
        """
        找线上离 (x, z) 最近的点，返回 (下标, 距离 m)。

        用平面距离，不涉高程 —— 俯视分析只看平面。
        """
        d = np.hypot(self.points[:, 0] - x, self.points[:, 2] - z)
        i = int(np.argmin(d))
        return i, float(d[i])

    def lateral_offset(self, x: float, z: float, i: int | None = None) -> float:
        """
        点到中心线的【有符号】横向偏移（米）。正=左侧，负=右侧。

        做法：先用最近点定位下标，再用该点前后 5 点的切向算叉积。
        """
        if self.n < 3:
            return 0.0
        if i is None:
            i, _ = self.nearest(x, z)
        a = max(0, i - 5)
        b = min(self.n - 1, i + 5)
        if b <= a:
            return 0.0
        tx = self.points[b, 0] - self.points[a, 0]
        tz = self.points[b, 2] - self.points[a, 2]
        L = float(np.hypot(tx, tz))
        if L < 1e-9:
            return 0.0
        tx, tz = tx / L, tz / L
        # 叉积 t × (p - c) 的 z 分量 → 左正右负
        dx = x - self.points[i, 0]
        dz = z - self.points[i, 2]
        return float(tx * dz - tz * dx)


def _parse(path: Path) -> tuple[int, np.ndarray, np.ndarray] | None:
    """解析一个 ai 文件，返回 (version, points(N,3), dist(N))。"""
    try:
        b = path.read_bytes()
    except OSError:
        return None
    if len(b) < HEADER_SIZE:
        return None

    try:
        version, n = struct.unpack_from("<2i", b, 0)
    except struct.error:
        return None

    if not (_MIN_POINTS <= n <= _MAX_POINTS):
        return None
    if HEADER_SIZE + n * REC_SIZE > len(b):
        return None

    # 整块解析，比逐点 unpack 快两个数量级（圣保罗那种 22 万点也够快）
    raw = np.frombuffer(b, dtype=np.uint8,
                        count=n * REC_SIZE, offset=HEADER_SIZE)
    rec = raw.reshape(n, REC_SIZE)
    pts = np.frombuffer(rec[:, :12].tobytes(),
                        dtype="<f4").reshape(n, 3).astype(np.float64)
    dist = np.frombuffer(rec[:, 12:16].tobytes(),
                         dtype="<f4").astype(np.float64)

    ok = np.isfinite(pts).all(axis=1) & np.isfinite(dist)
    if not ok.all():
        pts, dist = pts[ok], dist[ok]
    if len(pts) < _MIN_POINTS:
        return None

    # 合理性：坐标不应超出 ±50 km，段长 0.01~100 m
    if np.abs(pts).max() > 50_000:
        return None
    seg = np.linalg.norm(np.diff(pts[:, [0, 2]], axis=0), axis=1)
    if len(seg) and (seg.min() < 0.01 or seg.max() > 100):
        return None

    return int(version), pts, dist


def _layout_variants(layout: str) -> list[str]:
    """
    布局目录名的候选写法。

    AC 的目录通常带 `layout_` 前缀（`layout_gp_a`），但
    `static.trackConfiguration` 实测两种都可能出现 —— 既见过
    `layout_gp_a` 也见过 `gp_a`。所以两个方向都要试，不做假设。
    """
    if not layout:
        return []
    out = [layout]
    if layout.startswith("layout_"):
        out.append(layout[len("layout_"):])
    else:
        out.append("layout_" + layout)
    return out


def load_ai_line(track: str, layout: str = "") -> AILine | None:
    """
    加载某赛道某布局的 AI 中心线。找不到返回 None。

    查找顺序：布局目录（含 layout_ 前缀的两种写法）优先，再赛道根目录。
    每个目录按 AI_FILES 优先级取第一个能解析的。
    """
    root_dir = ac_tracks_dir()
    if root_dir is None:
        return None
    base = root_dir / track
    if not base.exists():
        return None

    dirs: list[tuple[str, Path]] = []
    for name in _layout_variants(layout):
        d = base / name
        if d.is_dir():
            dirs.append((name, d))
    dirs.append(("", base))

    for name, d in dirs:
        for sub, fn in AI_FILES:
            p = d / sub / fn
            if not p.exists():
                continue
            r = _parse(p)
            if r is None:
                continue
            ver, pts, dist = r
            return AILine(track=track, layout=name, path=p,
                          version=ver, points=pts, dist=dist)

    # 最后兜底：赛道根目录没有任何 AI 线时，扫一层子目录找第一个能用的
    # （melbourne / ks_nurburgring 这类赛道 AI 线只存在于布局子目录里，
    #  而 static.trackConfiguration 可能与目录名对不上）
    for sub_dir in sorted(base.iterdir()):
        if not sub_dir.is_dir() or sub_dir.name in ("ui", "skins", "common",
                                                    "extension", "update"):
            continue
        p = sub_dir / "ai" / "fast_lane.ai"
        if not p.exists():
            continue
        r = _parse(p)
        if r is None:
            continue
        ver, pts, dist = r
        return AILine(track=track, layout=sub_dir.name, path=p,
                      version=ver, points=pts, dist=dist)
    return None


def ai_line_for_session(sess) -> AILine | None:
    """由 Session 的 static 信息找对应 AI 线。"""
    if sess is None or sess.static is None:
        return None
    return load_ai_line(sess.static.track, sess.static.trackConfiguration)
