"""
跨文件圈速对比：把同一赛道布局（可选同一车型）的多个采集文件里的有效圈汇总起来。

为什么需要
----------
很多赛道**起终点不重合**（纽北 touristenfahrten、各种点对点/环线），
一次采集只能跑完一圈就回到维修区，单文件里永远只有一个有效圈 ——
"多圈对比"和"mini sector 对照"在单文件下完全用不上。

所以要把同一赛道布局下多个文件的圈放在一起比。

**必须锁定的东西**
------------------
① **赛道 + 布局**（`static.track` + `static.trackConfiguration`）：
   不同布局的 sector 边界、赛道长度、地图底图全不同，混在一起几何全错。
② **车辆**：默认锁定。用户在界面上可以解除（`same_car=False`），
   因为 GT3 这类赛事会做性能平衡（BoP），不同车型的圈速**仍有可比性**。
   但解除时要让用户知道这一点，不能悄悄混比。

缓存
----
一个采集文件 20 MB 左右，每次切文件都重新 `load_session` 会很慢。
这里按 `(路径, mtime, size)` 缓存已解析的 Session，并在扫描时带一个
轻量"元信息速读"（只读 json 的 static_hex + timestamps 尾部）来分组，
避免为了知道"这是哪条赛道哪台车"而完整解析所有文件。

不过实际上 `load_session` 的耗时主要在 `_load_from_parsed` 的逐帧构造，
纯 json 解析（`json.loads`）只占小部分。所以这里简单点：**缓存 Session**，
第一次扫描时解析所有文件，之后复用。数据量（十几个文件）可以接受。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .session import Lap, Session, load_session


def _is_best_file(s: Session) -> bool:
    """
    这个会话是不是"历史最快圈"存档（`records/best/` 下的文件）。

    按路径判断，不用读 json：`best_dir()` 的父目录叫 `records`，
    目录名 `best` —— 打包版同理（`app_root()` 跟着 exe 走）。
    """
    p = Path(s.path)
    return p.parent.name == "best" and p.parent.parent.name == "records"


# 最快圈文件 → 源文件路径缓存（避免反复读 json）
_best_src_cache: dict[str, str] = {}


def _best_source_of(s: Session) -> str:
    """
    读最快圈文件里记的 `meta.source_file`（这一圈原本来自哪个采集文件）。

    找不到就返回空串 —— 这时不做去重（宁可多一行，也不要漏掉真圈）。
    """
    p = str(s.path)
    if p in _best_src_cache:
        return _best_src_cache[p]
    src = ""
    try:
        rec = json.loads(Path(p).read_text(encoding="utf-8"))
        src = str((rec.get("meta") or {}).get("source_file") or "")
    except Exception:
        src = ""
    _best_src_cache[p] = src
    return src


@dataclass
class SessionGroup:
    """同一赛道布局（可选同一车型）的一组采集文件。"""

    track: str
    layout: str
    car: str                     # same_car=False 时为空（表示不限车型）
    sessions: list[Session] = field(default_factory=list)

    # -------------------------------------------------- 汇总
    @property
    def key(self) -> tuple[str, str, str]:
        return (self.track, self.layout, self.car)

    def all_laps(self) -> list[tuple[Session, Lap]]:
        """
        所有 (会话, 圈) 对，保持文件顺序。

        **去掉"历史最快圈文件"与其源文件的重复**（2026-12-05）：
        `records/best/` 里的圈来自某个采集文件，如果那个文件也在组里，
        同一圈会出现两次（圈速完全相同），圈次表多一行、曲线多一条，
        容易误读成"跑出了两个一样快的圈"。

        去重键：`(圈速, 帧数, 源文件标记)`。历史最快圈文件的 `meta`
        里记了 `source_file`，用它比对；普通文件按自身路径。
        """
        out: list[tuple[Session, Lap]] = []

        # 先收集"普通文件里已有哪些圈"，再判断最快圈文件要不要加
        sources: set[tuple[float, int, str]] = set()
        for s in self.sessions:
            if _is_best_file(s):
                continue
            for l in s.laps:
                sources.add((round(l.lap_time_s, 3), l.n_samples,
                             str(s.path)))

        for s in self.sessions:
            is_best = _is_best_file(s)
            src = _best_source_of(s) if is_best else ""
            for l in s.laps:
                if is_best and src:
                    # 源文件还在组里 → 这一圈已经算过了，跳过
                    key = (round(l.lap_time_s, 3), l.n_samples, src)
                    if key in sources:
                        continue
                out.append((s, l))
        return out

    def valid_laps(self) -> list[tuple[Session, Lap]]:
        """
        有效圈（`valid` + 通过完整性校验 + 时长 > 5 s）。

        完整性校验用各自会话的 `track_length`（同布局下都一样，
        但用会话自己的更稳妥）。
        """
        out = []
        for s, l in self.all_laps():
            if not l.valid or l.lap_time_s <= 5:
                continue
            if l.integrity(s.track_length):
                continue
            out.append((s, l))
        return out

    def best_lap(self) -> tuple[Session, Lap] | None:
        v = self.valid_laps()
        return min(v, key=lambda t: t[1].lap_time_s) if v else None

    def reference_session(self) -> Session | None:
        """画图用的"主会话"：取最快圈所在的那个。"""
        b = self.best_lap()
        if b:
            return b[0]
        return self.sessions[0] if self.sessions else None

    def lap_labels(self) -> dict[int, str]:
        """
        每圈的来源短标签，供圈次表显示。

        `live_20261204_170814.json` → `170814#圈号`；
        `monza_raw.json` → `monza#圈号`。

        **同组内必须唯一**：如果两个文件取到了同一个短名（不同目录下
        同名文件、或程序里构造的占位路径），自动加序号区分，
        否则表格里两圈显示同一个来源，没法知道是哪次采集。
        """
        # 先按文件算基础短名
        base: list[tuple[Session, str]] = []
        for s in self.sessions:
            base.append((s, _short_name(s.path)))
        # 同名冲突 → 追加序号（从 1 开始，按文件顺序）
        counts: dict[str, int] = {}
        for _, tag in base:
            counts[tag] = counts.get(tag, 0) + 1
        seen: dict[str, int] = {}
        final: list[tuple[Session, str]] = []
        for s, tag in base:
            if counts[tag] > 1:
                seen[tag] = seen.get(tag, 0) + 1
                tag = f"{tag}·{seen[tag]}"
            final.append((s, tag))

        out: dict[int, str] = {}
        for s, tag in final:
            for l in s.laps:
                out[id(l)] = f"{tag}#{l.index}"
        return out


def _short_name(path: str) -> str:
    """
    从文件路径取一个短标签。

    `live_20261204_170814.json` → `170814`
    `monza_raw.json` → `monza`
    `records/best/melbourne_layout__red_bull.json` → `★历史`
    """
    p = Path(path)
    # 历史最快圈存档 → 特殊标签，一眼能认出这是记录圈而不是普通采集
    if p.parent.name == "best" and p.parent.parent.name == "records":
        return "★历史"
    stem = p.stem
    if stem.startswith("live_"):
        # live_20261204_170814 → 取最后一段（时间）
        parts = stem.split("_")
        if len(parts) >= 2:
            return parts[-1][:6]
    return stem[:10]


class SessionCache:
    """
    按路径缓存已解析的 Session（避免重复加载 20 MB 的 json）。

    缓存键带 `mtime + size`：文件被重写（重新采集覆盖）时自动失效。
    """

    def __init__(self) -> None:
        self._cache: dict[tuple[str, float, int], Session] = {}
        self._errors: dict[str, str] = {}

    def get(self, path: Path) -> Session | None:
        try:
            st = path.stat()
        except OSError:
            return None
        key = (str(path), st.st_mtime, st.st_size)
        if key in self._cache:
            return self._cache[key]
        try:
            s = load_session(path)
        except Exception as e:
            self._errors[str(path)] = f"{type(e).__name__}: {e}"
            return None
        self._cache[key] = s
        # 清掉同一路径的旧版本（文件被覆盖后 key 变了）
        for k in [k for k in self._cache if k[0] == str(path) and k != key]:
            del self._cache[k]
        return s

    def error_of(self, path: Path) -> str:
        return self._errors.get(str(path), "")


def group_sessions(paths: list[Path], cache: SessionCache,
                   same_car: bool = True) -> dict[tuple, SessionGroup]:
    """
    把文件按（赛道, 布局[, 车型]）分组。

    `same_car=False` 时车型不参与分组（用户显式要求混比 —— GT3 之类
    有性能平衡的赛事仍然可比）。但**赛道布局永远参与分组**，
    不同布局的几何完全不同，混起来没有意义。

    ⚠ 这是**全库**分组接口（诊断/统计用），会把每个文件都完整解析 ——
    界面上的单组查询请用 `sessions_for()`，它先做轻量预筛。
    """
    groups: dict[tuple, SessionGroup] = {}
    for p in paths:
        s = cache.get(p)
        if s is None or s.static is None:
            continue
        st = s.static
        track = st.track or ""
        layout = st.trackConfiguration or ""
        car = (st.carModel or "") if same_car else ""
        key = (track, layout, car)
        g = groups.get(key)
        if g is None:
            g = SessionGroup(track=track, layout=layout, car=car)
            groups[key] = g
        g.sessions.append(s)
    return groups


def _read_static_hex(path: Path, head_bytes: int = 200_000) -> str:
    """
    只读文件头部，抠出 `static_hex`（不解析整个 json）。

    `static_hex` 是 json 靠前的长字符串，读前 200 KB 用正则就够：
    实测单文件 **0.26 ms**，而 `json.loads(read_text())` 解析一个
    20 MB 文件要 **~126 ms**（差 500 倍）。见 HANDOVER 6.56。
    """
    import re
    try:
        with Path(path).open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(head_bytes)
        m = re.search(r'"static_hex"\s*:\s*"([0-9a-fA-F]+)"', head)
        return m.group(1) if m else ""
    except Exception:
        return ""


def _static_of(path: Path):
    """只读头部拿到 static 结构（失败返回 None）。"""
    hexs = _read_static_hex(path)
    if not hexs:
        return None
    try:
        from .structures import parse_static
        return parse_static(bytes.fromhex(hexs))
    except Exception:
        return None


def sessions_for(sess: Session, paths: list[Path], cache: SessionCache,
                 same_car: bool = True) -> SessionGroup:
    """
    给定当前会话，找出同组（同赛道布局[, 同车型]）的全部会话。

    当前会话可能不在 `paths` 里（例如它是从别的路径载入的），
    这种情况下把它自己补进去。

    ⚠ **先用轻量头部预筛，再完整解析**（2026-12-05 修性能）
    -----------------------------------------------------
    原实现直接对 `paths` 里**每个**文件调 `cache.get(p)`（完整
    `load_session`），为了判断"是不是同赛道"而解析了全部 41 个文件
    （251 MB）—— 用户实测"勾跨文件对比要等很久"。

    现在先读头部 static（0.26 ms/个）比出赛道/布局/车型，**只解析
    真正同组的那几个**。不同组的文件一次都不完整解析。
    """
    st = sess.static
    track = (st.track or "") if st else ""
    layout = (st.trackConfiguration or "") if st else ""
    car = (st.carModel or "") if (st and same_car) else ""

    g = SessionGroup(track=track, layout=layout, car=car)
    seen_paths: set[str] = set()
    # 当前会话放最前面（它是用户正在看的）
    g.sessions.append(sess)
    seen_paths.add(str(sess.path))

    for p in paths:
        if str(p) in seen_paths:
            continue
        # ① 轻量预筛：只读头部
        cheap = _static_of(p)
        if cheap is not None:
            if (cheap.track or "") != track:
                continue
            if (cheap.trackConfiguration or "") != layout:
                continue
            if same_car and (cheap.carModel or "") != car:
                continue
        # ② 预筛通过（或读不到头部）才完整解析
        s = cache.get(p)
        if s is None or s.static is None:
            continue
        if (s.static.track or "") != track:
            continue
        if (s.static.trackConfiguration or "") != layout:
            continue
        if same_car and (s.static.carModel or "") != car:
            continue
        g.sessions.append(s)
        seen_paths.add(str(p))
    return g
