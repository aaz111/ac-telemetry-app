"""
AC 赛道地图：读取 map.png + map.ini，提供世界坐标 ↔ 像素的双向映射。

map.ini 的真实语义（实测反推，容易理解错）
------------------------------------------
```ini
WIDTH=927.422          # 图片的【像素】宽度（不是世界范围）
HEIGHT=1575.82         # 图片的【像素】高度
X_OFFSET=232.866       # 世界原点 x=0 对应图片左边缘右移多少米
Z_OFFSET=1297.7        # 世界原点 z=0 对应图片上边缘下移多少米
SCALE_FACTOR=1.4       # 【米/像素】，不是缩放倍率
MARGIN / MAX_SIZE / DRAWING_SIZE   # 出图用，与几何无关
```

换算：
    像素 = (世界坐标 + OFFSET) / SCALE_FACTOR
    世界 = 像素 * SCALE_FACTOR - OFFSET

**map.ini 只有这 8 个标量，不含任何赛道几何**，所以它推不出比 map.png
更细的底图 —— 精度上限由 map.png 的像素网格决定（每像素 scale 米）。
2026-12-03 用 monza 的 fast_lane.ai 精确中心线重拟合 SF/XO/ZO 验证过：
最优解与出厂值几乎相同（SF 完全不变，XO 只差 0.2 m ≈ 0.14 px），
说明没有系统性配准误差可修，剩余残差全部来自光栅化。

map.png 的真实画法（2026-12-03 逐像素剖面实测）
-----------------------------------------------
**透明底 + 深色描边 + 白色路面填充**，不是"白底黑线"：

    r=-7.8m 深线 | r=-6.4 深线 | r=-5.0 中灰 | r=-3.6..+2.0 白面 |
    r=+3.4 中灰 | r=+4.8 深线

整条道路在垂直于赛道的方向上只有 6 个像素宽（monza 1.4 m/px）。
可见像素只占全图 2.8%，其余全透明。

**所以判据必须是"整条道路带"（任何不透明像素）**。旧版只认深色线，
把白色路面当成背景丢掉，量出的宽度只有真值一半 —— monza 实测 6.0 m，
真值 14.4 m，偏窄 58%。旧版的 3×3 邻域容错还额外引入 1 像素（1.4 m）
误差。见 `boundary_distance()`。

更高精度的几何源不在 map.ini，而在同一赛道目录的 `ai/fast_lane.ai`
（精确世界坐标中心线，见 core/ai_line.py）。
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# 常见 Steam 库位置（按优先级探测）。用户装了多个盘也能命中。
_STEAM_ROOTS = [
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\assettocorsa"),
    Path(r"C:\Program Files\Steam\steamapps\common\assettocorsa"),
    Path(r"D:\SteamLibrary\steamapps\common\assettocorsa"),
    Path(r"E:\SteamLibrary\steamapps\common\assettocorsa"),
    Path(r"F:\SteamLibrary\steamapps\common\assettocorsa"),
    Path(r"G:\SteamLibrary\steamapps\common\assettocorsa"),
]

_cached_root: Path | None = None
_probed = False


def ac_root() -> Path | None:
    """
    找 Assetto Corsa 安装目录。找不到返回 None（不抛异常）。

    优先级：
      1. 环境变量 `AC_ROOT`（用户显式指定，最高优先）
      2. 常见 Steam 库路径（`_STEAM_ROOTS`）
      3. 从 `steamapps/libraryfolders.vdf` 里读用户自定义库路径

    找不到时返回 None，调用方（赛道地图 / AI 中心线）降级为"无地图"，
    其余功能不受影响 —— 这是能公开发布的前提：不能把某台机器的
    绝对路径写死在代码里。
    """
    global _cached_root, _probed
    if _probed:
        return _cached_root
    _probed = True

    env = os.environ.get("AC_ROOT")
    if env:
        p = Path(env)
        if p.is_dir():
            _cached_root = p
            return p

    for p in _STEAM_ROOTS:
        if p.is_dir():
            _cached_root = p
            return p

    # 从 Steam 的库清单里找（覆盖装在其它盘的情况）
    for vdf in _library_vdf_candidates():
        found = _scan_library_vdf(vdf)
        if found is not None:
            _cached_root = found
            return found

    return None


def _library_vdf_candidates() -> list[Path]:
    """Steam 的 libraryfolders.vdf 常见位置。"""
    return [
        Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
        Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
    ]


def _scan_library_vdf(vdf: Path) -> Path | None:
    """从 libraryfolders.vdf 里逐行找 "path" 条目，看哪个库有 AC。"""
    try:
        text = vdf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    import re
    for m in re.finditer(r'"path"\s+"([^"]+)"', text):
        lib = Path(m.group(1).replace("\\\\", "\\"))
        cand = lib / "steamapps" / "common" / "assettocorsa"
        if cand.is_dir():
            return cand
    return None


def ac_tracks_dir() -> Path | None:
    """AC 的赛道目录；AC 未安装时返回 None。"""
    root = ac_root()
    if root is None:
        return None
    return root / "content" / "tracks"


@dataclass
class TrackMap:
    """一张赛道地图 + 它的坐标映射参数。"""

    track: str
    layout: str
    png: Path
    ini: Path
    width_px: int
    height_px: int
    x_offset: float
    z_offset: float
    scale: float          # 米 / 像素
    source: str = ""      # "layout:<名>" / "root" / "gen"，用于显示与诊断

    # 缓存：道路带掩码 + 道路像素坐标（首次使用时提取）
    _road: np.ndarray | None = field(default=None, repr=False, compare=False)
    _road_pts: np.ndarray | None = field(default=None, repr=False, compare=False)

    # -------------------------------------------------- 坐标换算
    def world_to_pixel(self, x, z):
        """世界坐标(m) → 像素坐标。"""
        x = np.asarray(x, dtype=float)
        z = np.asarray(z, dtype=float)
        return ((x + self.x_offset) / self.scale,
                (z + self.z_offset) / self.scale)

    def pixel_to_world(self, px, py):
        """像素坐标 → 世界坐标(m)。"""
        px = np.asarray(px, dtype=float)
        py = np.asarray(py, dtype=float)
        return (px * self.scale - self.x_offset,
                py * self.scale - self.z_offset)

    def bounds_world(self) -> tuple[float, float, float, float]:
        """地图覆盖的世界范围 (xmin, xmax, zmin, zmax)。"""
        return (-self.x_offset,
                self.width_px * self.scale - self.x_offset,
                -self.z_offset,
                self.height_px * self.scale - self.z_offset)

    # -------------------------------------------------- 像素分类
    def road_mask(self) -> np.ndarray:
        """
        道路带掩码（bool[H, W]）：路面 + 两侧描边，即所有不透明像素。

        **不要只取深色像素**。map.png 是「深描边 + 白色路面填充 + 透明底」，
        只认深色线（旧版 `_is_white`）会把白色路面当背景丢掉，量出的赛道
        宽度只有真值一半。

        返回 (height, width)，索引方式 mask[y, x]。
        """
        if self._road is not None:
            return self._road

        from PySide6.QtGui import QImage

        img = QImage(str(self.png)).convertToFormat(QImage.Format_RGBA8888)
        w, h = img.width(), img.height()
        ptr = img.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4)
        arr = arr.reshape((h, w, 4))
        # alpha>=128 即"不透明"，包含深描边和白色路面
        self._road = np.ascontiguousarray(arr[:, :, 3] >= 128)
        return self._road

    def white_pixels(self) -> np.ndarray:
        """
        道路上所有像素，返回 (N, 2) 的 (px, py)。

        名字沿用旧接口，实际语义已改为"道路带"而非"深色边线"。
        """
        if self._road_pts is None:
            ys, xs = np.nonzero(self.road_mask())
            self._road_pts = (np.stack([xs, ys], axis=1).astype(float)
                              if len(xs) else np.zeros((0, 2)))
        return self._road_pts

    def has_white(self) -> bool:
        return len(self.white_pixels()) > 100

    # -------------------------------------------------- 边界测量
    def boundary_distance(self, x: float, z: float, heading: tuple[float, float],
                          max_search: float = 30.0) -> tuple[float, float] | None:
        """
        给定位置和行进方向，量出到左右边界的距离（米）。

        2026-12-03 重写。旧版两个 bug 导致宽度系统性偏窄：

        ① **只认深色线**：白面被 `max(r,g,b)<120` 判掉，扫描从"路面"
           直接跳到对面那条描边，两侧都只量到半个路面
           —— monza 得 6.0 m，真值 14.4 m。
        ② **3×3 邻域容错**：等价于把边界向外扩 1 像素，monza 1.4 m/px
           就是每条边多算 1.4 m，且方向随机。

        现做法：在道路带掩码上沿法向扫描，取"道路带外缘"，再用亚像素
        插值定位 0.5 覆盖率等值点，把抖动从 0.76 m 压到 0.26 m。

        heading 是 (dx, dz)，法向 = (-dz, dx)/|..|。
        返回 (左距离, 右距离)，量不到返回 None。
        """
        dx, dz = heading
        L = (dx * dx + dz * dz) ** 0.5
        if L < 1e-9:
            return None
        nx, nz = -dz / L, dx / L

        cx, cy = self.world_to_pixel(x, z)
        mask = self.road_mask()
        h, w = mask.shape

        step_m = 0.15           # 粗扫步长，够密又不太慢
        start_m = 1.0           # 车身半宽约 1 m，起步跳过

        def scan(sign: int) -> float | None:
            inside = _sample(mask, cx, cy, h, w) > 0.5
            first_in = None
            last_hit = None
            prev_inside = inside
            for k in range(int(start_m / step_m), int(max_search / step_m)):
                r = k * step_m
                px = cx + sign * nx * r / self.scale
                py = cy + sign * nz * r / self.scale
                hit = _sample(mask, px, py, h, w) > 0.5
                if hit:
                    if not prev_inside and first_in is None:
                        first_in = r
                    last_hit = r
                    prev_inside = True
                else:
                    if prev_inside and last_hit is not None:
                        # 从路面走出去：这里就是该侧边界
                        return _subpixel_edge(mask, cx, cy, nx, nz, sign,
                                              last_hit, r, self.scale, h, w)
                    if first_in is not None and not inside:
                        # 起点在路外，第一次进入就是边界
                        return _subpixel_edge(mask, cx, cy, nx, nz, sign,
                                              first_in - step_m, first_in,
                                              self.scale, h, w)
                    prev_inside = False
            # 一直没出去（例如整块路面比 max_search 还宽）：取边缘
            if last_hit is not None:
                return last_hit
            return None

        left = scan(+1)
        right = scan(-1)
        if left is None or right is None:
            return None
        return left, right


def _sample(mask: np.ndarray, px: float, py: float, h: int, w: int) -> float:
    """双线性采样道路带掩码，返回 0~1 的覆盖率（越界算 0）。"""
    x0, y0 = int(np.floor(px)), int(np.floor(py))
    if x0 < 0 or y0 < 0 or x0 >= w - 1 or y0 >= h - 1:
        xi, yi = int(round(px)), int(round(py))
        if 0 <= xi < w and 0 <= yi < h:
            return 1.0 if mask[yi, xi] else 0.0
        return 0.0
    fx, fy = px - x0, py - y0
    m = mask
    return float(m[y0, x0] * (1 - fx) * (1 - fy)
                 + m[y0, x0 + 1] * fx * (1 - fy)
                 + m[y0 + 1, x0] * (1 - fx) * fy
                 + m[y0 + 1, x0 + 1] * fx * fy)


def _subpixel_edge(mask: np.ndarray, cx: float, cy: float,
                   nx: float, nz: float, sign: int,
                   r_in: float, r_out: float, scale: float,
                   h: int, w: int) -> float:
    """
    在 [r_in, r_out] 这一小段里加密扫描，线性插值出 0.5 覆盖率的穿越点。

    只对这一小段加密，代价可忽略；抖动从像素级（scale/2）降到亚像素。
    """
    fine = 0.02
    prev_r = r_in
    prev_v = _sample(mask,
                     cx + sign * nx * r_in / scale,
                     cy + sign * nz * r_in / scale, h, w)
    r = r_in + fine
    while r <= r_out + 1e-9:
        v = _sample(mask, cx + sign * nx * r / scale,
                    cy + sign * nz * r / scale, h, w)
        if abs(v - prev_v) > 1e-9:
            t = (0.5 - prev_v) / (v - prev_v)
            if 0.0 <= t <= 1.0:
                return prev_r + t * (r - prev_r)
        prev_r, prev_v = r, v
        r += fine
    return 0.5 * (r_in + r_out)


# ------------------------------------------------------ 查找与加载
def _load_ini(ini: Path) -> dict[str, float] | None:
    """
    读 map.ini 的 [PARAMETERS]，失败返回 None。

    **不能要求所有值都是浮点数**：`gen_map.ini` 里还带一个
    `GENERATION_HASH=<40 位十六进制>`，它对几何没用，但会让
    `float(v)` 抛异常、整张图被丢弃（实测踩到 —— lasvegas23 的
    gen_map 因此一直没被选中）。只保留能解析成数字的键。
    """
    try:
        cp = configparser.ConfigParser()
        cp.read(ini, encoding="utf-8")
        if "PARAMETERS" not in cp:
            return None
        out: dict[str, float] = {}
        for k, v in cp["PARAMETERS"].items():
            try:
                out[k.upper()] = float(v)
            except (TypeError, ValueError):
                continue        # GENERATION_HASH 这类非数值项跳过
        return out or None
    except Exception:
        return None


def _candidate_dirs(base: Path, layout: str) -> list[tuple[str, str, Path]]:
    """
    一张赛道图的所有候选目录，按**先验**优先级排列。

    返回 [(source 标签, 用于 TrackMap.layout 的名字, 目录)]。

    顺序不是随便定的（2026-12-04 实测）：
      1. **gen_map**（`<track>/gen_map.png` + `gen_map.ini`）：AC 自己从真实
         路面 mesh 生成的几何，最可信。全库 60 个赛道只有 lasvegas23 有。
      2. 布局目录：`<track>/<layout>/map.png`
      3. 赛道根目录：`<track>/map.png`（老赛道、或布局图缺失时的回退）

    实测 lasvegas23：布局图的 map.png 在 ncp 0.04~0.12、0.24~0.40 两段
    有 20~64 px 的系统偏移（作者手画的示意图，不是真实路面），
    而 gen_map.png 在这些段只有 1~21 px。见 HANDOVER 6.39。
    """
    out: list[tuple[str, str, Path]] = []

    # ① gen_map：AC 从路面 mesh 生成，几何最可信
    if (base / "gen_map.png").exists() and (base / "gen_map.ini").exists():
        out.append(("gen", layout or "", base))

    # ② 布局目录（两种写法都试，见 ai_line._layout_variants 的说明）
    seen: set[str] = set()
    for name in _layout_variants(layout):
        if name in seen:
            continue
        seen.add(name)
        d = base / name
        if d.is_dir():
            out.append((f"layout:{name}", name, d))

    # ③ 赛道根目录
    out.append(("root", "", base))
    return out


def _layout_variants(layout: str) -> list[str]:
    """
    布局目录名的候选写法。

    `static.trackConfiguration` 实测既见过 `layout_gp_a` 也见过 `gp_a`，
    目录可能叫 `layout_gp_a`。两个方向都试，不做假设。
    """
    if not layout:
        return []
    out = [layout]
    if layout.startswith("layout_"):
        out.append(layout[len("layout_"):])
    else:
        out.append("layout_" + layout)
    return out


def _open_map(base: Path, source: str, layout_name: str, d: Path) -> TrackMap | None:
    """从候选目录建一个 TrackMap（gen_map 与 map 的 ini 文件名不同）。"""
    if source == "gen":
        mp, ini = d / "gen_map.png", d / "gen_map.ini"
    else:
        mp, ini = d / "map.png", d / "data" / "map.ini"
    if not (mp.exists() and ini.exists()):
        return None

    prm = _load_ini(ini)
    if prm is None:
        return None

    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    img = QImage(str(mp))
    if img.isNull():
        return None

    return TrackMap(
        track=base.name, layout=layout_name, png=mp, ini=ini,
        width_px=img.width(), height_px=img.height(),
        x_offset=prm.get("X_OFFSET", 0.0),
        z_offset=prm.get("Z_OFFSET", 0.0),
        scale=prm.get("SCALE_FACTOR", 1.0) or 1.0,
        source=source,
    )


def score_map(m: "TrackMap", pts_xz: np.ndarray) -> float:
    """
    给一张底图打分：世界坐标点落在道路带上的比例（0~1，越高越准）。

    这是"底图准不准"的**客观判据** —— 不靠肉眼。做法是把点换算成像素后
    在道路带掩码上做双线性采样，统计覆盖率均值。膨胀 2 像素是为了容忍
    栅格化误差（2 px 在 monza 才 2.8 m，远小于赛道宽度）。

    点集应该来自独立的高精度源（AI 中心线或遥测轨迹），不能用底图自己。
    """
    pts = np.asarray(pts_xz, dtype=float)
    if len(pts) < 20:
        return 0.0
    # 抽稀，避免大图 + 多点时慢
    if len(pts) > 3000:
        pts = pts[:: max(1, len(pts) // 3000)]

    mask = _dilated(m, 2)
    w, h = m.width_px, m.height_px
    px = (pts[:, 0] + m.x_offset) / m.scale
    py = (pts[:, 1] + m.z_offset) / m.scale

    x0 = np.floor(px).astype(np.int64)
    y0 = np.floor(py).astype(np.int64)
    fx, fy = px - x0, py - y0
    ok = (x0 >= 0) & (y0 >= 0) & (x0 < w - 1) & (y0 < h - 1)
    if not ok.any():
        return 0.0
    x0c = np.clip(x0, 0, w - 2)
    y0c = np.clip(y0, 0, h - 2)
    mf = mask.astype(np.float32)
    v = (mf[y0c, x0c] * (1 - fx) * (1 - fy)
         + mf[y0c, x0c + 1] * fx * (1 - fy)
         + mf[y0c + 1, x0c] * (1 - fx) * fy
         + mf[y0c + 1, x0c + 1] * fx * fy)
    v = np.where(ok, v, 0.0)
    return float(v.mean())


def _dilated(m: "TrackMap", it: int) -> np.ndarray:
    """道路带掩码按 4 邻域膨胀 it 次（缓存）。"""
    key = f"_dil{it}"
    cache = m.__dict__.setdefault("_dcache", {})
    if key in cache:
        return cache[key]
    mask = m.road_mask().copy()
    for _ in range(it):
        p = np.zeros_like(mask)
        p[1:, :] |= mask[:-1, :]
        p[:-1, :] |= mask[1:, :]
        p[:, 1:] |= mask[:, :-1]
        p[:, :-1] |= mask[:, 1:]
        mask = p | mask
    cache[key] = mask
    return mask


def find_map(track: str, layout: str = "",
             ref_points: np.ndarray | None = None) -> TrackMap | None:
    """
    找某赛道某布局的地图。找不到返回 None。

    目录结构：`content/tracks/<track>/<layout>/map.png` + `data/map.ini`
    老赛道可能直接放在 `content/tracks/<track>/` 下。

    **候选择优**（2026-12-04 新增）
    ------------------------------
    同一个赛道可能有不止一张底图，而且它们不一定都对得上实际路面。
    实测 lasvegas23：布局目录的 map.png 是作者手画的示意图，在
    ncp 0.04~0.12 / 0.24~0.40 两段偏离真实路面 20~64 px；而赛道根目录的
    `gen_map.png`（AC 从路面 mesh 生成）只有 1~21 px。

    所以不能"按目录优先级取第一个"，而要**逐个候选打分取最优**：

    | 候选 | 来源 | 先验 |
    |---|---|---|
    | `gen_map.png` + `gen_map.ini` | AC 从路面 mesh 生成 | 最可信 |
    | `<layout>/map.png` + `data/map.ini` | 作者提供的布局图 | 次之 |
    | `map.png` + `data/map.ini` | 赛道根目录的通用图 | 兜底 |

    `ref_points` 是独立的高精度参照点（AI 中心线或遥测轨迹的 (x,z)）。
    给了就按 `score_map()` 择优；没给就退回先验顺序 —— 因为**不能拿
    底图自己的几何给自己打分**，那样永远选第一张。

    **注意**：只有候选数 >1 时才需要 `ref_points`；单候选直接返回。
    """
    root_dir = ac_tracks_dir()
    if root_dir is None:
        return None
    base = root_dir / track
    if not base.exists():
        return None

    cands: list[TrackMap] = []
    for source, layout_name, d in _candidate_dirs(base, layout):
        m = _open_map(base, source, layout_name, d)
        if m is not None:
            cands.append(m)

    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]

    # 多候选：有参照点就打分择优，否则按先验顺序（gen → layout → root）
    if ref_points is not None and len(np.asarray(ref_points)) >= 20:
        scored = [(score_map(m, ref_points), i, m) for i, m in enumerate(cands)]
        scored.sort(key=lambda t: (-t[0], t[1]))
        best_score, _, best = scored[0]
        # 记录所有候选得分，便于诊断（挂在对象上，不参与比较）
        best.__dict__["scores"] = [(m.source, s) for s, _, m in scored]
        if best_score <= 0.0:
            # 所有候选都打不出分（参照点全出界）→ 退回先验顺序
            return cands[0]
        return best
    return cands[0]


def ref_points_for_session(sess) -> np.ndarray | None:
    """
    给底图择优用的参照点：优先 AI 中心线，其次遥测轨迹。

    AI 线是 float32 全精度世界坐标，不受采样影响，最适合当"真值"；
    没有 AI 线时才用轨迹（轨迹是车手实际走线，本身有横向偏移，
    但仍然足以区分"差 60 px"和"差 5 px"这两种情况）。
    """
    if sess is None:
        return None
    # ① AI 中心线
    try:
        from .ai_line import ai_line_for_session
        ai = ai_line_for_session(sess)
        if ai is not None and ai.n >= 20:
            return ai.xz
    except Exception:
        pass
    # ② 遥测轨迹
    pts = []
    for lap in (getattr(sess, "laps", None) or []):
        for f in lap.frames[::4]:
            pts.append((f.x, f.z))
    return np.asarray(pts, dtype=float) if len(pts) >= 20 else None


def map_source_label(m: "TrackMap") -> str:
    """底图来源的中文短标签，用于界面标题与诊断。"""
    s = m.source or ""
    if s == "gen":
        return "AC生成"
    if s == "root":
        return "赛道根图"
    if s.startswith("layout:"):
        return "布局图"
    return s or "未知"


def available_tracks() -> list[str]:
    """列出有地图的赛道数（用于诊断）。"""
    root = ac_tracks_dir()
    if root is None or not root.exists():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        if (d / "map.png").exists() or any(
                (p / "map.png").exists() for p in d.iterdir() if p.is_dir()):
            out.append(d.name)
    return out


def track_map_for_session(sess) -> "TrackMap | None":
    """由 Session 的 static 信息找对应地图（多候选时按 AI 线/轨迹择优）。"""
    if sess is None or sess.static is None:
        return None
    return find_map(sess.static.track, sess.static.trackConfiguration,
                    ref_points=ref_points_for_session(sess))


def lap_boundaries(m: "TrackMap", lap, step: int = 5) -> list[tuple]:
    """
    算一圈各处的距边界距离。

    返回 [(ncp, 左距, 右距, x, z)]，每 step 帧取一个点。
    step 越小越密，但每个点都要扫描像素，太密会慢。
    """
    fs = lap.frames
    n = len(fs)
    if n < 20:
        return []
    out = []
    for i in range(10, n - 11, step):
        # 前后 10 帧算切向，基线长一点方向更稳
        dx = fs[i + 10].x - fs[i - 10].x
        dz = fs[i + 10].z - fs[i - 10].z
        d = m.boundary_distance(fs[i].x, fs[i].z, (dx, dz))
        if d is None:
            continue
        out.append((fs[i].ncp, d[0], d[1], fs[i].x, fs[i].z))
    return out


def _mask_edge(mask: np.ndarray, width_px: int = 2) -> np.ndarray:
    """
    由实心掩码求"边缘带"：mask 减去自身腐蚀 width_px 次。

    用于没有描边的底图（gen_map）。纯 numpy，不用 scipy
    （本项目不依赖 scipy）。
    """
    core = mask.copy()
    for _ in range(max(1, width_px)):
        p = core.copy()
        p[1:, :] &= core[:-1, :]
        p[:-1, :] &= core[1:, :]
        p[:, 1:] &= core[:, :-1]
        p[:, :-1] &= core[:, 1:]
        core = p
    return mask & ~core


def map_to_qimage(m: TrackMap, dark_bg: str | None = None,
                  line_color: str | None = None) -> object:
    """
    把地图转成适合深色界面的底图 QImage。

    map.png 是「透明底 + 深色描边 + 白色路面填充」。旧版只把深色线
    画成亮灰，白色路面被当成背景丢掉 —— 底图上只剩两条细线，路面是空的。
    现做法：
      - 深描边 → 亮灰（边界看得清）
      - 白色路面 → 中等灰蓝半亮（填充感，且不抢轨迹的颜色）
      - 彩色像素（路缘石）→ 保留原色压暗
      - 透明区 → 深色背景

    用 numpy 批量处理而不是逐像素 drawPoint —— 大图逐点 QPainter 要几秒。

    **两种底图的画法不同，要自适应**（2026-12-04 实测）：
      - `map.png`：透明底 + **深色描边** + 白色路面 → 描边本身就是边界
      - `gen_map.png`：透明底 + **整块实心白路面、没有描边**
        （lasvegas23 实测 59772 个不透明像素里只有 146 个是暗的）
    对 gen_map 若照搬"深色=边线"，边界一条也画不出来，整条赛道变成
    一片糊掉的暗色块。所以深色像素太少时，**从实心路面反推边界**：
    用道路带的形态学边缘（路面减去腐蚀后的路面）当边线。

    **配色跟随主题**（2026-12-05 加浅色主题）：不传参数时按当前主题
    （`ui.theme.C`）取 `map_bg` / `map_line` / `map_pave` / `map_dim`。
    浅色下必须是"浅底 + 深边线"，照搬深色那套会在白面板上糊成一块黑。
    缓存键要带上主题，否则切主题后仍复用旧图（`track_panel` 已处理）。
    """
    from PySide6.QtGui import QImage

    # 主题配色（调用方传了就用传入值；不传则读当前色板）
    dim = 0.72
    try:
        from ui.theme import C as _C
        if dark_bg is None:
            dark_bg = _C.get("map_bg", "#12161c")
        if line_color is None:
            line_color = _C.get("map_line", "#a8b2c4")
        _pave_hex = _C.get("map_pave", "#2e3848")
        dim = float(_C.get("map_dim", 0.72))
    except Exception:
        if dark_bg is None:
            dark_bg = "#12161c"
        if line_color is None:
            line_color = "#a8b2c4"
        _pave_hex = "#2e3848"

    src = QImage(str(m.png)).convertToFormat(QImage.Format_RGBA8888)
    w, h = src.width(), src.height()

    ptr = src.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4)
    arr = arr.reshape((h, w, 4)).copy()
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    a = arr[:, :, 3]

    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    opaque = a >= 128
    is_line = (mx < 160) & ((mx - mn) < 40) & opaque     # 深描边
    is_pave = (mn > 200) & opaque                        # 白色路面
    is_color = ((mx - mn) >= 40) & opaque                # 彩色路缘石

    # gen_map 这类"实心路面无描边"的图：深色像素占比极低 → 自己求边界
    n_op = int(opaque.sum())
    _derived_edge = False
    if n_op > 0 and int(is_line.sum()) < max(64, n_op * 0.02):
        is_line = _mask_edge(opaque, width_px=2) & opaque
        is_pave = opaque & ~is_line
        _derived_edge = True

    def rgb(hexstr: str) -> tuple[int, int, int]:
        hs = hexstr.lstrip("#")
        return int(hs[0:2], 16), int(hs[2:4], 16), int(hs[4:6], 16)

    bg = rgb(dark_bg)
    fg = rgb(line_color)
    pave = rgb(_pave_hex)            # 路面：介于背景与边线之间的亮度

    out = np.empty((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = bg[0]
    out[:, :, 1] = bg[1]
    out[:, :, 2] = bg[2]
    out[:, :, 3] = 255

    # 边界线：加粗一圈（8 邻域膨胀），否则 1~2px 细线在缩放下几乎看不见。
    # 自己求出来的边缘（gen_map 那类）本身已有 2px 宽，不再膨胀 ——
    # 再膨胀会让 635x1024 这种小图上的赛道被边线吃掉一半。
    if _derived_edge:
        thick = is_line.copy()
    else:
        thick = is_line.copy()
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                if ox == 0 and oy == 0:
                    continue
                shifted = np.zeros_like(is_line)
                ys = slice(max(0, oy), h + min(0, oy))
                yd = slice(max(0, -oy), h + min(0, -oy))
                xs = slice(max(0, ox), w + min(0, ox))
                xd = slice(max(0, -ox), w + min(0, -ox))
                shifted[yd, xd] = is_line[ys, xs]
                thick |= shifted

    # 路面填充 = 道路带 减去 边界线，**再按膨胀后的边线向内收一圈**，
    # 这样两条边线之间留出的路面宽度就是真实的赛道宽度（不是被线吃掉的宽度）。
    # 低分辨率赛道（monza 1.4 m/px 只有 6px 路面）尤其需要这个区分：
    # 如果路面被边线全吃掉，界面上就只剩两条挨在一起的线，看不出宽度。
    pave_mask = is_pave & ~thick

    out[:, :, 0][pave_mask] = pave[0]
    out[:, :, 1][pave_mask] = pave[1]
    out[:, :, 2][pave_mask] = pave[2]

    out[:, :, 0][thick] = fg[0]
    out[:, :, 1][thick] = fg[1]
    out[:, :, 2][thick] = fg[2]

    # 彩色斑块（路缘石）保留原色，按主题压暗（深色下要压暗，浅色下保持）
    for ch in (0, 1, 2):
        out[:, :, ch][is_color] = np.clip(
            arr[:, :, ch][is_color] * dim, 0, 255).astype(np.uint8)

    out = np.ascontiguousarray(out)
    img = QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888)
    # 必须 copy，否则 out 被回收后 QImage 指向野内存
    return img.copy()
