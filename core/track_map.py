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
def find_map(track: str, layout: str = "") -> TrackMap | None:
    """
    找某赛道某布局的地图。

    目录结构：content/tracks/<track>/<layout>/map.png + data/map.ini
    老赛道可能直接放在 content/tracks/<track>/ 下。
    """
    root_dir = ac_tracks_dir()
    if root_dir is None:
        return None
    base = root_dir / track
    if not base.exists():
        return None

    cands: list[tuple[str, Path]] = []
    if layout:
        cands.append((layout, base / layout))
    cands.append(("", base))

    for name, d in cands:
        mp, ini = d / "map.png", d / "data" / "map.ini"
        if not (mp.exists() and ini.exists()):
            continue
        try:
            cp = configparser.ConfigParser()
            cp.read(ini, encoding="utf-8")
            prm = {k.upper(): float(v) for k, v in cp["PARAMETERS"].items()}
        except Exception:
            continue

        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        img = QImage(str(mp))
        if img.isNull():
            continue

        return TrackMap(
            track=track, layout=name, png=mp, ini=ini,
            width_px=img.width(), height_px=img.height(),
            x_offset=prm.get("X_OFFSET", 0.0),
            z_offset=prm.get("Z_OFFSET", 0.0),
            scale=prm.get("SCALE_FACTOR", 1.0) or 1.0,
        )
    return None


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
    """由 Session 的 static 信息找对应地图。"""
    if sess is None or sess.static is None:
        return None
    return find_map(sess.static.track, sess.static.trackConfiguration)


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


def map_to_qimage(m: TrackMap, dark_bg: str = "#12161c",
                  line_color: str = "#a8b2c4") -> object:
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
    """
    from PySide6.QtGui import QImage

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

    def rgb(hexstr: str) -> tuple[int, int, int]:
        hs = hexstr.lstrip("#")
        return int(hs[0:2], 16), int(hs[2:4], 16), int(hs[4:6], 16)

    bg = rgb(dark_bg)
    fg = rgb(line_color)
    pave = (0x2e, 0x38, 0x48)        # 路面：比背景亮、比边线暗

    out = np.empty((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = bg[0]
    out[:, :, 1] = bg[1]
    out[:, :, 2] = bg[2]
    out[:, :, 3] = 255

    # 边界线：加粗一圈（8 邻域膨胀），否则 1~2px 细线在缩放下几乎看不见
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

    # 彩色斑块（路缘石）保留原色但压暗
    for ch, k in ((0, 0.72), (1, 0.72), (2, 0.72)):
        out[:, :, ch][is_color] = (arr[:, :, ch][is_color] * k).astype(np.uint8)

    out = np.ascontiguousarray(out)
    img = QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888)
    # 必须 copy，否则 out 被回收后 QImage 指向野内存
    return img.copy()
