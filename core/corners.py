"""
弯道识别：用 AI 中心线的曲率划分弯道区间，并给出弯急程度分级。

为什么用曲率而不是刹车点
-----------------------
**曲率是赛道本身的几何属性**：同一条赛道，无论谁开、开哪台车、快圈慢圈，
弯都长在同一个位置。而刹车点反映的是"这一次驾驶怎么处理这个弯"——
慢弯可能只松油门不刹车、高速弯甚至全油门通过，单独用它必然漏弯。

实测（2026-12-06，monza / spa / ks_silverstone）：
  曲率 vs 该段最低速的相关系数 **-0.72 / -0.70 / -0.83**
  （负相关=越弯越慢，符合物理，说明曲率确实对应"车在这里慢下来"）

而"用刹车点识别出的弯"只能覆盖曲率弯的 8/10、7/12、9/14，
漏掉的全是大半径高速弯（R>100 m）。

几何自洽性也验证过：曲率沿弧长的积分与该段切向累计转角误差 < 4%。

不追求"官方弯数"
---------------
各来源对"几个弯"的口径不同（是否计入 kink、复合弯算 1 个还是 2 个）。
silverstone 的 Abbey→Farm→Village 是连续高速弯，曲率没有明显谷值，
任何阈值都在"并成大弯"和"拆成 3 个"之间摇摆。
所以本模块**不声称"这条赛道有 N 个弯"**，而是给出：
  - 每个转弯区间的起止 ncp 与弯心
  - 该区间的最小半径
  - 按半径分级（发夹 / 慢速 / 中速 / 高速）

**连续弯分开算**：不做"相邻弯合并成大弯"，只合并因噪声断开的
极小间隙（默认 15 m）。S 弯会输出多个区间。

用法
----
    from core.corners import corners_for_session, corner_at

    cs = corners_for_session(sess)          # list[Corner]
    c = corner_at(cs, 0.37)                 # 该进度处在哪个弯

    c.ncp_apex, c.radius_min, c.grade, c.direction
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

from .ai_line import AILine, ai_line_for_session

# ---------------------------------------------------------------- 参数
# 平滑：中位数滤波去尖刺 + 滑动平均抑制二阶差分噪声。
# 实测 AI 线本身很干净（逐点转角 P99 = 2.6°，点间距 1.53±0.05 m），
# 不做滤波时曲率峰值也有噪声。这两个窗口是实测定的：
#   中位 9   → 去掉单点跳变
#   均值 15  → 压制梯度差分的放大
# ⚠ 不能用 `np.convolve(..., mode="same")`：它在首尾补零，
# 会制造 R≈0.7 m 的假尖刺（实测踩到，一度误判为 AI 线噪声）。
_DEFAULT_MEDIAN = 9
_DEFAULT_SMOOTH = 15

# 判定阈值：曲率 > 1/300 即半径 < 300 m 算"在转弯"。
#
# 为什么是 300 m（实测标定，2026-12-06）
# ------------------------------------
# 判据不是"和官方弯数对得上"（各来源口径不同，不可靠），而是
# **曲率与物理的一致性**：识别出的弯里"半径越小、实际最低速越低"，
# 说明这些区间确实是弯；把直道误判成弯会拉低这个相关性。
#
# 三赛道实测（相关系数，越接近 1 越好）：
#   R阈值    monza    spa    silverstone
#   500 m    +0.569  +0.786  +0.721   ← 含直道伪弯
#   400 m    +0.776  +0.859  +0.791
#   350 m    +0.873  +0.964  +0.735
#   300 m    +0.778  +0.964  +0.835   ← 选这个
#   250 m    +0.881  +0.946  +0.848
#   200 m    +0.880  +0.934  +0.984   ← 相关性更高，但代价见下
#
# 200~250 m 的相关性更高，但会把**高速弯全部丢掉**
# （silverstone 高速弯数量 4 → 0、spa 6 → 0），等于放弃"半径分级"里
# 最有价值的一档。300 m 保住 0.78 以上的物理一致性，同时保留高速弯。
_DEFAULT_RADIUS = 300.0

# 一个弯至少持续这么长（米）才算数，否则当噪声
_DEFAULT_MIN_LEN = 30.0

# 允许合并的最大间隙（米）：只合并"同一弯被噪声切断"的情况。
#
# ⚠ 光看间隙宽度是不够的（2026-12-06 用户指出紧凑连续弯被并成一个）
# ------------------------------------------------------------------
# 闭合间隙（曲率掉回阈值以下的那一小段）有两种截然不同的含义：
#   ① 噪声断点：间隙内曲率**仍在阈值附近**，只是抖动掉下去一两个点
#   ② 真正的分界：间隙内曲率**几乎归零**（接近直道），是两弯之间的短连接
#
# monza T1(Rettifilo) 实测：
#   两个弯之间间隙只有 **3.0 m**（≈2 个点），但谷内半径达 **3257 m**
#   —— 按宽度判会合并（3 < 15），按深度判必须分开。
#
# 所以判据改为**双条件**：间隙窄 **且** 谷不够深，才合并。
#   `gap < max_gap`  AND  `r_gap < radius * deep_ratio`
# 其中 `r_gap` 是间隙内最大半径（曲率最低点对应的半径）。
_DEFAULT_MAX_GAP = 150.0       # 间隙宽度上限（m）—— 浅谷才合并，见下
# 谷深判定倍数：间隙内最大半径 > 判定阈值 × 此倍数 → 两弯之间的**真分界**
#
# 实测标定（2026-12-06，与 F1 官方弯号 + 用户实车确认对照）
# ----------------------------------------------------------
# 各处"间隙内半径 / 判定阈值(300m)"的实测值：
#   monza T3/T4   1.37×  ← 同一个长缓弯（应合并，剖面全程 278~405 m）
#   spa  T15 内部  2.92×  ← **两个弯**（Bus Stop 官方 18/19，应分开）
#   spa  T2/T3     21.3×  ← 两个弯
#   silver T7/T8   16.9×  ← 两个弯
#   monza Rettifilo 10.9× ← 两个弯
#
# 所以分界必须落在 (1.37×, 2.92×] 之间。原来取 3.0 恰好卡在 2.92× 之上，
# 把 spa Bus Stop 并成了一个（用户截图指出）。
# 取 **2.5** 留两侧余量：> 1.37（monza T3/T4 仍合并）、< 2.92（spa 仍分开）。
_DEFAULT_DEEP_RATIO = 2.5

# 为什么放宽到 150 m（2026-12-06 实测标定）
# ----------------------------------------
# 合并的**唯一实质判据是谷深**，宽度只是兜底。实测相邻区间的间隙：
#   间隙(m)  谷内半径   /阈值  判定
#    3.0     3257 m     10.9   深谷 → 两弯（monza Rettifilo）
#    6.1    13947 m     46.5   深谷 → 两弯（monza Lesmo）
#   **96.3     411 m      1.4** 浅谷 → **同一个弯**（monza T3/T4）
#    75.6     6403 m     21.3   深谷 → 两弯（spa T2/T3）
#   229.4     5078 m     16.9   深谷 → 两弯（silverstone T7/T8）
#
# 若 max_gap 只给 25 m，monza T3/T4 那 96.3 m 的**浅谷**间隙会被当成
# "距离太远不算同一弯"而保留为两个 —— 但剖面显示该段半径全程在
# 278~405 m 之间、从未回落到直道，明显是一个长缓弯。
# 放开宽度上限后由谷深决定，结果正确（monza 12→11 个）、
# 而 spa/silverstone 不受影响（它们那两处都是深谷）。

# 区间总转角下限（度）：`∫κds` 换算成度，小于此值的不算弯。
#
# ⚠ 默认 **0 = 不启用**（2026-12-06 用户确认）
# ------------------------------------------
# 曾想用它滤掉"只转 11° 的缓弧"，但实测三个赛道的转角分布：
#   monza T3/T4 11.1°/11.0°  ← 用户确认是**同一个弯**（应合并，不是删除）
#   spa   T3    10.7°        ← 用户确认**现实中是弯**，必须保留
#   silver T8   11.5°        ← 用户确认**现实中是弯**，必须保留
# 这三者的转角几乎相同（10.7~11.5°），总转角**无法区分**它们。
# 真正的区别在谷深（monza 那处 1.4×、另两处 21~30×），已由合并判据处理。
# 所以这条保持关闭（阈值 0），只在需要进一步收紧时手动传参。
_DEFAULT_MIN_TURN_DEG = 0.0

# 间隙内"浅谷"也算同一弯的判据
# ----------------------------
# 原来的合并只看间隙宽度，漏掉了 monza T3→T4：
#   间隙 **96.3 m**（远超 25 m 上限，所以没合并）
#   但谷内半径只有 **411 m**（1.4× 阈值），剖面全程在 278~405 m 之间，
#   **从未回落到直道** —— 这明显是同一个长缓弯被切成了两段。
# 而其它真分界的谷内半径都在 5.8× 阈值以上（1749 m 起）。
#
# 所以合并条件改成：**浅谷就合并，不看宽度**；
# 只有谷足够深（> deep_ratio 倍阈值）才算真分界。
# 宽度上限只用来防止跨越极长的直道（那里谷一定很深，本就不会合并）。
_DEFAULT_SHALLOW_ONLY = True

# ---------------------------------------------------------------- 第二阶段
# 第二阶段：补「大半径但总转角显著」的弯
# ====================================
#
# ⚠ 为什么必须有这一阶段（2026-12-06 用户指出纽北缺失多个弯）
# ----------------------------------------------------------
# 第一阶段的第一句是 `runs = _runs(k > 1/300)` —— **硬阈值取连续段**。
# 这意味着**半径全程大于 300 m 的弯根本不会成为一个"段"**，在第一步就被
# 整体丢弃；后面的谷深合并、转角过滤都碰不到它。
#
# 实测纽北（25.18 km）被这样丢掉的区间：
#   弧长 13279 m  ncp 0.527  **转角 155°**  长 1694 m  最急 R=281 m
#   弧长  8223 m  ncp 0.327  **转角  80°**  长  941 m  最急 R=259 m
#   弧长 21814 m  ncp 0.866  **转角  68°**  长 2749 m  最急 R=301 m
#   共 14 处「转角≥20° 且长≥100 m 且最急 R<1200 m」未被标定
# 这些是纽北典型的高速缓弯（Flugplatz / Schwedenkreuz / Kesselchen 一类）：
# 半径一路 300~700 m，但**累计转过几十度**，肉眼和实车都明确是弯。
#
# 为什么不能直接把 radius 放宽
# ----------------------------
# 放宽到 800 m 会让纽北 71→93，但同时也把直道噪声放进来 ——
# 实测新增的弯里有 **转角仅 3.1°/2.8°** 的近平直路段，
# 且 monza 11→12、spa 16→19、勒芒 26→29、银石 16→18 全部变动
# （这些数字都是用户/历史验证过的，不能动）。
#
# 所以拆成两阶段：**第一阶段原样不动**（保证已验证结果一个不变），
# 第二阶段只在「第一阶段没覆盖到」的区间里找新弯，判据换成
# **积分转角**（∫κds）而不是瞬时半径 —— 半径大不代表没转，转角才是
# "这段路到底弯不弯"的实质度量。
_DEFAULT_FILL_RADIUS = 800.0    # 第二阶段只在最急半径小于此值的区间里找
_DEFAULT_FILL_TURN_DEG = 20.0   # 且该区间总转角至少这么大才算一个弯
_DEFAULT_FILL_MIN_LEN = 100.0   # 且持续长度至少这么长（滤掉短抖动）

# ---------------------------------------------------------------- 弯内再拆分
# 「连续两个同向弯被识别成一个」—— 弯内 W 形半径分界（2026-12-07）
# ==================================================================
#
# 用户实测指出（截图 6 处）：拉斯维加斯、阿布扎比、赞德沃特、巴塞罗那、
# 铃鹿都有把**连续两个同向弯**标成同一个弯。用户的猜想：
#   「同一个弯道应该有固定曲率，曲率改变就可以认定为另一个弯」
#
# 实测证实猜想（弯内半径剖面）：
#   拉斯维加斯 T1  46 → 39 → **71** → 66     中间回升 = 两个弯
#   拉斯维加斯 T4 187 → 238 → 134 → 187 → 102 → 44   多个台阶
#   银石 T5      296 → 112 → 155 → 242 → 237 → 302 → 278 → 190 → 118 → 94
#                （Abbey→Farm→Village，官方就是 3 个弯）
#
# ⚠ 但不能只看「半径回升」—— 会把**双曲率单弯**误拆
# --------------------------------------------------
# monza T11（Parabolica）半径 277 → 81 → **138**，也回升了，
# 但它是标准双曲率单弯（入口急、弯心慢、出弯放出来），
# 回升后**不再降下去**。按"回升"判会把它拆成 5 段（实测过）。
#
# 真正的两弯相连是 **W 形**：降到谷 → 回升 → **再降下去**。
# 所以判据要求「回升之后半径再次下降」，见 `_split_inner_corners`。
#
# 阈值标定（K = 回升倍数，实测对比）
# ---------------------------------
#   K     monza    spa    拉斯维加斯  阿布扎比  赞德沃特  铃鹿   银石
#   1.3   12(+1)   17(+1)   23(+11)   21(+8)   25(+11)  33(+19) 24(+8)
#   1.5   11(+0)   17(+1)   23(+11)   21(+8)   25(+11)  31(+17) 23(+7)
#   **2.0  11(+0)   16(+0)   22(+10)   19(+6)   23(+9)   25(+11) 22(+6)**
#   2.5   11(+0)   16(+0)   20(+8)    17(+4)   22(+8)   24(+10) 22(+6)
#
# 取 **2.0**：monza 保持 11（T3/T4 那处用户确认的合并**没被破坏**）、
# spa 保持 16，同时用户指出的各赛道都补上了漏掉的弯。
# 1.3/1.5 会动 monza（多拆 1 个），1.3 连 spa 也动。
_DEFAULT_INNER_SPLIT = True
_DEFAULT_INNER_RATIO = 2.0      # 回升需达到两侧谷值较小者的倍数
_DEFAULT_INNER_MIN_RISE = 15.0  # 且至少回升这么多米（滤掉噪声）
# 两侧谷值的**差异倍数**：两个弯的半径必须明显不同，才算两个弯。
#
# ⚠ 这条是踩出来的（2026-12-07，用户第二次指出"反而把一个弯切碎"）
# ------------------------------------------------------------------
# 赞德沃特 U 形大弯的半径剖面：
#   264 → 92 94 82 89 → 119 148 155 166 151 → 220 273 → 197 → 85 48 48 46
# 前半段是 80~90 m 的缓弧，后半段是 42 m 的急弯，中间夹 273 m 的过渡。
# 只看"回升"会把前半段的 92/94/82/89（波动仅 ±10%）当成好几种弯，
# 一路切成 4 段（22°+45°+28°+144°）—— 每段转角都"合格"，但视觉上
# 就是一个连续 U 形弯。用户截图指出这是切碎。
#
# 真正的两个弯，半径量级应当**明显不同**（如拉斯维加斯 41 m 与 70 m、
# 铃鹿 71 m 与 250 m）。所以要求两侧谷值比 >= 1.5。
_DEFAULT_INNER_MIN_DIFF = 1.5
# 拆出来的**每一段**自身转角下限（度）。
#
# ⚠ 这条是踩出来的（2026-12-07，用户两次截图反馈）
# ---------------------------------------------
# ① 只按「半径 W 形」判会切出碎片，实测被切碎处的最小子段转角：
#    银石 T5（Abbey/Farm/Village）  12° / 7° / **4°** / 39°
#    阿布扎比 T9                    19 / **4** / **2** / **2** / 44
# ② 门槛设 15° 仍然太松 —— 实测全库 328 段拆分产物里，转角 15~20° 的
#    有 20 多段，多数是碎片（拉斯维加斯 T6 64 m/15°、银石 T9 55 m/11°）。
#    分布：P5=17° P10=18° P25=29° P50=61°，碎片集中在 P10 以下。
#
# 取 **25°**：把 P10 以下的碎片滤掉，同时保住真正该拆的
# （拉斯维加斯 T1/T2 是 138°/35°、铃鹿 T7 是 107°/56°、T14 是 187°/21°）。
# 注意这个值**只约束拆分产物**，不约束阶段一原本就有的弯 ——
# 阶段一有大量 10~20° 的缓弯（那是既有行为，不该被这条影响）。
_DEFAULT_INNER_MIN_TURN = 25.0

# ---------------------------------------------------------------- 赛道级开关
# 第二阶段默认 **关闭**，按赛道手动开启（2026-12-06 用户定）
# ==========================================================
#
# 为什么需要赛道级开关
# ------------------
# 第二阶段的几何判据**无法区分「真正的高速缓弯」和「大半径直道微弯」**。
# 实测两边的数值区间完全重叠：
#
#   赛道   补入的弯                      R       长      总转角
#   纽北   T5（用户确认是弯）            340 m   433 m   35.4°
#   勒芒   T1（**用户确认是直道**）      309 m   571 m   25.3°
#   勒芒   T10（**直道**）               309 m  1981 m   39.4°
#
# 勒芒的"转角"大是因为路本来就长（1981 m 缓弧），不是因为它弯。
# **接口除非引入人工标注，否则只能按赛道整体取舍** ——
# 这属于"要不要把这条赛道的大半径弧算作弯"的领域判断，
# 由用户按赛道决定，代码不猜。
#
# 默认关闭的理由
# ------------
# 已通过人工验证的四种赛道（monza/spa/silverstone/**勒芒**）中，
# 勒芒被用户明确判定"多出来的那些是直道"。也就是说第二阶段**并非普适**，
# 贸然默认开启会污染已验证的结果。所以默认 `False`，需要的赛道显式开启。
#
# 怎么开启
# --------
# 1) 代码里传参：`detect_corners(line, fill_sweepers=True)`
# 2) 用户偏好（持久化在 `records/ui_state.json` 的 `corners_sweepers` 列表）：
#       {"corners_sweepers": ["ks_nordschleife:endurance"]}
#    键格式 `track:layout`（layout 为空时只写 track）。
# 见 `sweepers_enabled_for()`。
SWEEPERS_DEFAULT = False

# 偏好键名（写进 ui_state.json）
UI_KEY_SWEEPERS = "corners_sweepers"


def sweeper_key(track: str, layout: str = "") -> str:
    """赛道级开关的键：`track:layout`，layout 为空时只用 track。"""
    t = (track or "").strip().lower()
    l = (layout or "").strip().lower()
    if l.startswith("layout_"):
        l = l[len("layout_"):]
    return f"{t}:{l}" if l else t


def sweepers_enabled_for(track: str, layout: str = "") -> bool:
    """
    该赛道是否开启了第二阶段的缓弯补充。

    偏好存在 `records/ui_state.json` 的 `corners_sweepers`（list[str]），
    元素是 `sweeper_key()` 的格式。同时接受只写 track 的通配写法
    （如 `"ks_nordschleife"` 对任意布局生效）。
    """
    from .records import load_ui_state

    state = load_ui_state()
    raw = state.get(UI_KEY_SWEEPERS) or []
    if not isinstance(raw, (list, tuple)):
        return SWEEPERS_DEFAULT

    def _variants(item: str) -> set[str]:
        """
        一个偏好项可能对应的所有键写法。

        ⚠ 关键点：`sweeper_key()` 会把 layout 的 `layout_` 前缀**去掉**，
        但用户在 ui_state.json 里很可能就照目录名写成
        `ks_nordschleife:layout_endurance`。两边都要归一化，否则对不上
        （2026-12-06 实测：写成 layout_endurance 时开关完全失效）。
        """
        k = item.strip().lower()
        if not k:
            return set()
        head, tail = (k.split(":", 1) + [""])[:2] if ":" in k else (k, "")
        out = {k}
        if not tail:                       # 只写了 track → 通配所有布局
            out.add(head)
            return out
        bare = tail[len("layout_"):] if tail.startswith("layout_") else tail
        out.add(f"{head}:{bare}")
        out.add(f"{head}:layout_{bare}")
        return out

    want = _variants(sweeper_key(track, layout))
    want |= _variants(sweeper_key(track, ""))      # track 通配写法也认
    for item in raw:
        if isinstance(item, str) and (_variants(item) & want):
            return True
    return SWEEPERS_DEFAULT

# 半径分级（米）。按赛车通行习惯：
#   发夹 <40 / 慢速 40~90 / 中速 90~150 / 高速 150~300
# 上界 300 与第一阶段的判定阈值一致 —— 第一阶段出来的弯必然 <300 m，
# 所以"高速弯"是 150~300 m 这一档。
# 另有 `GRADE_SWEEPER_MIN = 300`：>=300 m 且转角显著的归「高速缓弯」，
# 只由第二阶段（补缓弯）产生，见 `_DEFAULT_FILL_RADIUS` 的说明。
#
# ⚠ 中速/高速的分界 180 → **150**（2026-12-08 用户要求）
# ------------------------------------------------------
# 改之前高速弯（180~300 m）每赛道只有 1~2 个 —— 这一档几乎形同虚设：
#   monza 1 / spa 1 / 银石 2 / 纽北 8
# 因为 300 m 是"算不算弯"的硬上界，180~300 这段本身就很窄，
# 再把下界压到 180，能落进去的只有极少数大半径弯。
# 降到 150 后这一档宽了一倍，中速弯相应收窄到 90~150。
GRADE_HAIRPIN = 40.0
GRADE_SLOW = 90.0
GRADE_MEDIUM = 150.0
GRADE_SWEEPER_MIN = 300.0

# ---------------------------------------------------------------- 刹车区延申
# 低速/中速弯向前（入弯方向）延申，把刹车区包进弯区间（2026-12-08 用户要求）。
#
# 为什么延申
# ---------
# 曲率识别的弯区间是"曲率超阈值"的那一段，起点在**真正开始转向**的地方。
# 但车手看弯看的是"从哪开始刹车"—— 刹车点比入弯点早几十米。
# 延申后弯区间能覆盖"刹车 → 入弯 → 弯心 → 出弯"的完整过程，
# 配合弯速统计（入弯速变成"刹车前的速度"）才有实际意义。
#
# 规则（用户指定）：
#   低速弯（发夹 + 慢速，R < 90 m）  向前 100 m
#   中速弯（90 <= R < 150 m）        向前 50 m
#   高速弯（R >= 150 m）             不延申
#   **连续弯只有第一个延申**（同 group 的后续弯不动）
#   遇到前一个弯截断，且留 5 m 间隙
_DEFAULT_EXTEND_LOW = 100.0     # 低速弯延申距离 m
_DEFAULT_EXTEND_MED = 50.0      # 中速弯延申距离 m
_DEFAULT_EXTEND_GAP = 5.0       # 与前一个弯之间保留的间隙 m

GRADE_NAMES = {
    "hairpin": "发夹弯",
    "slow": "慢速弯",
    "medium": "中速弯",
    "fast": "高速弯",
    "sweeper": "高速缓弯",
}


def grade_of(radius: float) -> str:
    """
    按最小半径给出弯急程度分级。

    `>= 300 m` 归为「高速缓弯」（`sweeper`）—— 第一阶段的弯全部来自
    `k > 1/300` 的连续段，半径必 <300 m，所以不会落到这一档；
    这一档只由第二阶段（补缓弯）产生，用来在图上**区分"大半径但转角显著"**
    与真正的"高速弯"，避免把两者混为一谈。
    """
    if radius < GRADE_HAIRPIN:
        return "hairpin"
    if radius < GRADE_SLOW:
        return "slow"
    if radius < GRADE_MEDIUM:
        return "medium"
    if radius < GRADE_SWEEPER_MIN:
        return "fast"
    return "sweeper"


@dataclass
class Corner:
    """一个转弯区间。"""

    index: int                  # 1 起
    ncp_start: float            # 进弯（曲率首次超阈值）
    ncp_apex: float             # 弯心（曲率最大处）
    ncp_end: float              # 出弯（曲率回到阈值以下）
    s_start: float              # 弧长 m
    s_apex: float
    s_end: float
    radius_min: float           # 弯心处最小半径 m
    direction: str              # "L" / "R"
    i_start: int = 0            # AI 线点下标
    i_apex: int = 0
    i_end: int = 0
    turn_deg: float = 0.0       # 本区间总转角 ∫κds（度）
    source: str = "core"        # "core" = 第一阶段；"sweeper" = 第二阶段补的
    # 同源弯分组（2026-12-08 新增）。同一个弯被 `_split_inner_corners`
    # 拆成几段时，这几段共享同一个 group 值（原弯的序号）；未拆分的是 -1。
    # 用途：刹车区延申时「连续弯只有第一个延申」，判据就是 group 相同。
    group: int = -1

    # -------------------------------------------------- 派生
    @property
    def grade(self) -> str:
        return grade_of(self.radius_min)

    @property
    def grade_name(self) -> str:
        return GRADE_NAMES[self.grade]

    @property
    def is_sweeper(self) -> bool:
        """是否是第二阶段补进来的「大半径但转角显著」的缓弯。"""
        return self.source == "sweeper"

    @property
    def length(self) -> float:
        return self.s_end - self.s_start

    def contains(self, ncp: float, pad: float = 0.0) -> bool:
        """该进度是否落在这个弯里（pad 可按圈长比例放宽）。"""
        return (self.ncp_start - pad) <= ncp <= (self.ncp_end + pad)

    def label(self) -> str:
        """简短标识，如 `T7 · 慢速弯 · R42m · L`。"""
        return (f"T{self.index} · {self.grade_name} · "
                f"R{self.radius_min:.0f}m · {self.direction}")

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "ncp_start": round(self.ncp_start, 4),
            "ncp_apex": round(self.ncp_apex, 4),
            "ncp_end": round(self.ncp_end, 4),
            "s_start": round(self.s_start, 1),
            "s_apex": round(self.s_apex, 1),
            "s_end": round(self.s_end, 1),
            "radius_min": round(self.radius_min, 1),
            "direction": self.direction,
            "grade": self.grade,
            "grade_name": self.grade_name,
            "length": round(self.length, 1),
            "turn_deg": round(self.turn_deg, 1),
            "source": self.source,
        }


# ---------------------------------------------------------------- 数值工具
def _median_filter(v: np.ndarray, k: int) -> np.ndarray:
    """
    一维中位数滤波（k 为奇数，纯 numpy，不依赖 scipy）。

    ⚠ 必须向量化（2026-12-06 实测）
    ------------------------------
    最初写成 `for i in range(len(v)): out[i] = np.median(pad[i:i+k])`，
    逻辑正确但**每个点都要走一次 Python 循环 + 一次 np.median 调用**。
    点的数量决定耗时，在长赛道上直接爆炸：

        AI 线点数    track                旧循环     向量化    加速
        3 750        monza                ~35 ms     ~0.2 ms    166x
        **224 875    shuto_revival**      **2 071 ms  →  12.5 ms**  166x

    shuto 全长 351 km（东京首都高环线），22.5 万点，`detect_corners()`
    旧实现要 **8.5 秒** —— 远超本模块文档标称的 100~200 ms，
    接到界面上就是卡死。向量化后降到 ~0.5 s。

    用 `sliding_window_view` 做（numpy ≥1.20），结果与循环版**逐位相同**
    （实测 max|diff| = 0.0，含 n<k 的边界情况），所以判据不变。
    """
    if k <= 1 or len(v) < 3:
        return v.copy()
    k = k if k % 2 == 1 else k + 1
    h = k // 2
    pad = np.pad(v, h, mode="edge")
    try:
        win = np.lib.stride_tricks.sliding_window_view(pad, k)
    except AttributeError:            # numpy < 1.20 的兜底（不常见）
        out = np.empty_like(v)
        for i in range(len(v)):
            out[i] = np.median(pad[i:i + k])
        return out
    return np.median(win, axis=-1)


def _smooth(v: np.ndarray, k: int) -> np.ndarray:
    """滑动平均，**edge 补边**（不能用 mode="same"，理由见模块头注释）。"""
    if k <= 1 or len(v) < 3:
        return v.copy()
    h = k // 2
    pad = np.pad(v, h, mode="edge")
    return np.convolve(pad, np.ones(k) / k, mode="valid")[:len(v)]


def curvature_xy(x: np.ndarray, z: np.ndarray) -> np.ndarray:
    """
    平面曲率 κ = |x'z'' − z'x''| / (x'²+z'²)^1.5，单位 1/m。

    输入应已是**等距或近等距**采样的点（AI 线即如此，间距 1.5 m）。
    非等距时梯度法会有偏差，但 1.53±0.05 m 这种抖动可以忽略。
    """
    dx = np.gradient(x)
    dz = np.gradient(z)
    ddx = np.gradient(dx)
    ddz = np.gradient(dz)
    den = np.power(dx * dx + dz * dz, 1.5)
    den = np.where(den < 1e-12, 1e-12, den)
    return np.abs(dx * ddz - dz * ddx) / den


# ---------------------------------------------------------------- 主入口
def curvature_profile(line: AILine, median: int = _DEFAULT_MEDIAN,
                       smooth: int = _DEFAULT_SMOOTH
                       ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    算某条 AI 线的曲率剖面。

    返回 `(s, kappa, ncp)`：
      s      (N,) 累计弧长 m
      kappa  (N,) 曲率 1/m
      ncp    (N,) 归一化进度 0..1 —— 实测与遥测的 ncp **完全对齐**
                 （monza/spa/silverstone 三赛道最佳偏移均为 0.0000 圈长、
                  中位残差 0.0001，见 2026-12-06 验证）
    """
    pts = line.points
    x = _smooth(_median_filter(pts[:, 0].astype(float), median), smooth)
    z = _smooth(_median_filter(pts[:, 2].astype(float), median), smooth)
    d = np.diff(pts[:, [0, 2]], axis=0)
    seg = np.hypot(d[:, 0], d[:, 1])
    s = np.concatenate([[0.0], np.cumsum(seg)])
    total = s[-1] if len(s) else 0.0
    ncp = s / total if total > 0 else np.zeros_like(s)
    return s, curvature_xy(x, z), ncp


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """布尔数组 → 连续 True 的 [起, 止] 闭区间列表。"""
    out: list[tuple[int, int]] = []
    i, n = 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and mask[j + 1]:
            j += 1
        out.append((i, j))
        i = j + 1
    return out


def _extend_brake_zone(corners: list[Corner], line,
                       gap: float = _DEFAULT_EXTEND_GAP) -> list[Corner]:
    """
    把低速/中速弯的区间**向前（入弯方向）延申**，覆盖刹车区。

    用户需求（2026-12-08）
    ---------------------
    - 低速弯（发夹 + 慢速，R < 90 m）：向前延申 **100 m**
    - 中速弯（90 <= R < 150 m）：向前延申 **50 m**
    - 高速弯（R >= 150 m）：不延申
    - **连续弯只有第一个弯延申**，后续同源弯不动
      （连续弯 = 同一个弯被 `_split_inner_corners` 拆出的多段，
       判据是 `Corner.group` 相同）
    - 遇到前一个弯要**截断并留 5 m 间隙**，不允许重叠

    为什么按"弧长"而不是 ncp
    -----------------------
    100 m / 50 m 是物理距离，ncp 是比例。同一条赛道上不同位置的
    100 m 对应的 ncp 增量完全不同（monza 5.8 km 上 100 m ≈ 0.017，
    纽北 20.8 km 上只有 0.005）。所以按 `s_start`（弧长）往前推，
    再用 `ncp` 数组反查下标。

    为什么用 AI 线的点下标反查而不是线性换算
    --------------------------------------
    `ncp` 是 `s / total`，在 AI 线上是严格线性的（`curvature_profile`
    里就是累加弧长算的），所以按弧长找点等价于按 ncp 找点。
    但**直接改 `s_start` 而不改 `i_start` 会让两者不一致** ——
    赛道图按 `i_start/i_end` 画、弯速按 `ncp` 取帧、长度按 `s` 算，
    三者必须同时更新，否则图上描边和表格长度对不上。
    所以这里三者一起改。

    ⚠ 延申会改变 `ncp_start`，进而影响：
      - 弯道表的"长度"列（变长）
      - 赛道图描边范围（往前包住刹车区）
      - 主曲线底纹（同上）
      - **弯速的入弯速**（用户明确要求包含刹车区，所以会变高）
    """
    if not corners:
        return corners
    pts = line.points
    total_len = _ai_total_len(line)

    # 先按 ncp 排序，延申时才能判断"前一个弯在哪"
    ordered = sorted(corners, key=lambda c: c.ncp_start)
    out: list[Corner] = []

    for i, c in enumerate(ordered):
        want = _extend_len_for(c)
        if want <= 0.0:
            out.append(c)
            continue

        # 连续弯：同组的只有第一个（组内 ncp_start 最小）延申
        if c.group >= 0 and _has_same_group_before(ordered, i, c.group):
            out.append(c)
            continue

        # 往前推 want 米，但不越过"前一个弯的出弯点 + gap"
        limit_s = c.s_start - want
        if i > 0:
            prev = ordered[i - 1]
            limit_s = max(limit_s, prev.s_end + gap)
        # 不能推到赛道起点之前
        limit_s = max(limit_s, 0.0)
        if limit_s >= c.s_start - 1e-6:
            # 没有可延申的空间（前一个弯紧贴着）
            out.append(c)
            continue

        # 按弧长反查 AI 线点下标。
        #
        # ⚠ **不能用"点数 × 中位间距"估算**（2026-12-08 实测踩到）
        # --------------------------------------------------
        # AI 线点间距是 1.53±0.05 m 的**抖动**值，不是精确等距。
        # 按中位间距乘点数，误差会随延申距离累积：拉斯维加斯 T10
        # 要延 50 m，估出来却是 52.5 m（超上限 5%）。
        #
        # 改成**精确按点累加弧长**找下标：从 c.i_start 往前走，
        # 累加到 >= want 就停。这样延申量误差 <= 一个点间距（1.5 m）。
        pts2 = pts[c.i_start::-1]              # 从入弯点往前，倒序
        if len(pts2) < 2:
            out.append(c)
            continue
        seg2 = np.diff(pts2[:, [0, 2]], axis=0)
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(seg2[:, 0],
                                                       seg2[:, 1]))])
        # 目标弧长：min(want, 到前弯的距离)
        target = float(c.s_start - limit_s)
        k = int(np.searchsorted(cum, target, side="right")) - 1
        k = max(0, min(k, len(cum) - 1))
        if k <= 0:
            out.append(c)
            continue
        new_i = c.i_start - k
        if new_i < 0 or new_i >= c.i_start:
            out.append(c)
            continue

        # 三个量一起改：点下标 / 弧长 / ncp
        added = float(cum[k])
        c.i_start = int(new_i)
        c.s_start = float(c.s_start - added)
        c.ncp_start = float(c.s_start / total_len) if total_len > 0 else c.ncp_start
        out.append(c)

    return out


def _has_same_group_before(ordered: list[Corner], i: int,
                           group: int) -> bool:
    """在 `ordered` 的前 i 个弯里，有没有同 group 的弯（= 不是连续弯的第一个）。"""
    for k in range(i):
        if ordered[k].group == group:
            return True
    return False


def _ai_total_len(line) -> float:
    """AI 线总弧长（m）。`curvature_profile` 里就是 `s[-1]`。"""
    pts = line.points
    if len(pts) < 2:
        return 0.0
    seg = np.diff(pts[:, [0, 2]], axis=0)
    return float(np.hypot(seg[:, 0], seg[:, 1]).sum())


def _extend_len_for(c: Corner) -> float:
    """该弯向前延申多少米（用户规则，2026-12-08）。"""
    if c.radius_min < GRADE_SLOW:          # 发夹 + 慢速（R < 90）
        return _DEFAULT_EXTEND_LOW
    if c.radius_min < GRADE_MEDIUM:        # 中速（90 <= R < 150）
        return _DEFAULT_EXTEND_MED
    return 0.0                              # 高速 / 缓弯不延申


def detect_corners(line: AILine,
                   radius: float = _DEFAULT_RADIUS,
                   min_len: float = _DEFAULT_MIN_LEN,
                   max_gap: float = _DEFAULT_MAX_GAP,
                   deep_ratio: float = _DEFAULT_DEEP_RATIO,
                   min_turn_deg: float = _DEFAULT_MIN_TURN_DEG,
                   median: int = _DEFAULT_MEDIAN,
                   smooth: int = _DEFAULT_SMOOTH,
                   fill_sweepers: bool | None = None,
                   fill_radius: float = _DEFAULT_FILL_RADIUS,
                   fill_turn_deg: float = _DEFAULT_FILL_TURN_DEG,
                   fill_min_len: float = _DEFAULT_FILL_MIN_LEN,
                   inner_split: bool = _DEFAULT_INNER_SPLIT,
                   inner_ratio: float = _DEFAULT_INNER_RATIO,
                   inner_min_rise: float = _DEFAULT_INNER_MIN_RISE,
                   inner_min_turn: float = _DEFAULT_INNER_MIN_TURN,
                   extend_brake_zone: bool = True,
                   extend_gap: float = _DEFAULT_EXTEND_GAP
                   ) -> list[Corner]:
    """
    识别弯道，返回按 ncp 升序的 `Corner` 列表。

    参数
    ----
    radius        曲率超过 `1/radius` 即视为在转弯（默认 300 m）
    min_len       一个弯至少持续多少米（默认 30 m），更短的当噪声丢弃
    max_gap       间隙上限（m）；浅谷时用此限制，深谷不受限制
    deep_ratio    谷内半径 > `radius × deep_ratio` → 两弯之间的**真分界**
    min_turn_deg  区间总转角下限（默认 0=关闭），更小的视为缓弧不算弯
    fill_sweepers 是否执行第二阶段（补大半径缓弯）。
                  **默认 None = 按赛道级开关决定**（见 `sweepers_enabled_for`，
                  默认关闭，需在 ui_state.json 里显式开启该赛道）。
                  传 True/False 可强制覆盖。
    fill_radius   第二阶段的最急半径上限（默认 800 m）
    fill_turn_deg 第二阶段的积分转角下限（默认 20°）
    fill_min_len  第二阶段的最短长度（默认 100 m）
    inner_split   是否把「弯内 W 形半径分界」处的一弯拆成多个（默认开）
    inner_ratio   拆分所需的半径回升倍数（默认 2.0）
    inner_min_rise 拆分所需的最小回升量（默认 15 m）
    inner_min_turn 拆出的每一段自身的最小转角（默认 15°）；
                  低于它的段并回邻居，避免把一个弯切碎

    实现要点
    --------
    **两个阶段，互不改写。**

    阶段一：`阈值 → 连续段 →（按谷深合并）→ 丢弃过短 → 丢弃转角过小`
      ① 合并那一步看**谷深**而不是宽度（2026-12-06 修正）：
         只按宽度合并会把紧凑连续弯并成一个（monza Rettifilo 两弯间只有
         3 m，但谷内半径 3257 m，必须分开）；反过来只看宽度又会漏掉
         monza T3/T4（间隙 96 m，但谷内半径 411 m —— 同一个长缓弯被切开）。
      ② 转角那一步是"这一段到底像不像一个弯"的最终把关：
         半径阈值只管瞬时弯曲程度，R=275 m 的 56 m 小段只转 11°。

    阶段二（`fill_sweepers`）：**只在阶段一没覆盖的区间里**找
      最急半径 <`fill_radius` 且 ∫κds >= `fill_turn_deg` 且长 >=`fill_min_len`。
      因为阶段一第一句是 `k > 1/th` 的硬阈值 —— **半径全程大于阈值的长缓弯
      在第一步就被整体丢弃**，后面的判据碰不到它。纽北这类高速赛道
      因此系统性漏弯（实测 14 处，最大转角 155°），见 `_DEFAULT_FILL_RADIUS`。

    两阶段结果按 ncp 合并、统一重编号，并按来源标 `source`。
    """
    if line is None or line.n < 10:
        return []
    if fill_sweepers is None:
        fill_sweepers = sweepers_enabled_for(line.track, line.layout)
    s, k, ncp = curvature_profile(line, median, smooth)
    total = s[-1] if len(s) else 0.0
    if total <= 0:
        return []
    ds = line.median_spacing() or 1.0

    th = 1.0 / max(1e-6, radius)
    runs = _runs(k > th)
    if not runs:
        if not fill_sweepers:
            return []        # 整条赛道没有一个"瞬时半径 < radius"的段（如 yatabe/ks_drag），
        # 仍然要走第二阶段 —— 那里可能有转角显著的缓弯。
        out = _fill_sweepers([], line, s, k, ncp,
                             fill_radius, fill_turn_deg, fill_min_len)
        for n2, c in enumerate(out, 1):
            c.index = n2
        return out

    # ① 合并"同一弯被切开"的片段
    #    判据：间隙内曲率**没有跌落够深** → 还在同一个弯里
    #    （浅谷就合并，不看间隙宽度；深谷才是两弯之间的真分界）
    deep_th = th / max(1e-6, deep_ratio)   # 曲率低于此 = 谷足够深
    gap_idx = max(1, int(max_gap / ds))
    merged: list[list[int]] = []
    for a, b in runs:
        if merged:
            prev_b = merged[-1][1]
            gap_pts = a - prev_b - 1
            between = k[prev_b:a + 1]
            kmin = float(between.min()) if len(between) else th
            shallow = kmin > deep_th
            if shallow and gap_pts < gap_idx:
                # 浅谷且间隙不长 → 同一个弯
                merged[-1][1] = b
                continue
            if shallow and gap_pts >= gap_idx:
                # 浅谷但间隙很长：少见。只有当谷也接近阈值（仍在弯里）
                # 才合并，否则说明是一段平缓连接，保留为两个。
                # 若间隙内曲率始终高于 deep_th（= 半径小于 900 m），
                # 整段都在转弯，应当合并。
                if kmin > th * 0.8:
                    merged[-1][1] = b
                    continue
        merged.append([a, b])

    # ② 丢弃过短的（噪声）
    min_idx = max(1, int(min_len / ds))
    segments = [(a, b) for a, b in merged if b - a >= min_idx]

    # ③ 丢弃总转角过小的（缓弧，不像"一个弯"）
    if min_turn_deg > 0:
        kept = []
        for a, b in segments:
            deg = float(np.degrees(np.trapezoid(k[a:b + 1], s[a:b + 1])))
            if deg >= min_turn_deg:
                kept.append((a, b))
        segments = kept

    corners: list[Corner] = []
    for idx, (a, b) in enumerate(segments, 1):
        km = a + int(np.argmax(k[a:b + 1]))
        rmin = float(1.0 / max(k[km], 1e-12))
        # 转向：用弯心前后两点（各 8 点间距）行进方向的叉积符号判定
        q0 = max(0, km - 8)
        q1 = min(line.n - 1, km)
        q2 = min(line.n - 1, km + 8)
        v1x = line.points[q1, 0] - line.points[q0, 0]
        v1z = line.points[q1, 2] - line.points[q0, 2]
        v2x = line.points[q2, 0] - line.points[q1, 0]
        v2z = line.points[q2, 2] - line.points[q1, 2]
        cross = v1x * v2z - v1z * v2x
        direction = "L" if cross > 0 else "R"
        tdeg = float(np.degrees(np.trapezoid(k[a:b + 1], s[a:b + 1])))

        corners.append(Corner(
            index=idx,
            ncp_start=float(ncp[a]), ncp_apex=float(ncp[km]),
            ncp_end=float(ncp[b]),
            s_start=float(s[a]), s_apex=float(s[km]), s_end=float(s[b]),
            radius_min=rmin, direction=direction,
            i_start=int(a), i_apex=int(km), i_end=int(b),
            turn_deg=tdeg, source="core"))

    # ================= 阶段一补充：拆开弯内 W 形分界 =================
    # 必须在第二阶段之前 —— 第二阶段按「未被覆盖区间」找缓弯，
    # 先拆分能让覆盖范围更准确。
    if inner_split and corners:
        corners = _split_inner_corners(corners, line, s, k, ncp,
                                       inner_ratio, inner_min_rise,
                                       inner_min_turn)

    # ================= 第二阶段：补大半径但转角显著的缓弯 =================
    if fill_sweepers:
        extra = _fill_sweepers(corners, line, s, k, ncp,
                               fill_radius, fill_turn_deg, fill_min_len)
        if extra:
            corners = corners + extra

    # ================= 第三阶段：刹车区延申 =================
    # 必须在**重编号之前** —— 延申只改区间，不影响弯的顺序；
    # 而 `_extend_brake_zone` 里用 `c.index` 当同源组号，
    # 重编号会覆盖它（见 Corner.group 的说明）。
    if extend_brake_zone and corners:
        corners = _extend_brake_zone(corners, line, extend_gap)

    # 统一重编号 —— **无条件执行**。
    # 踩过：原来只在 `if extra:` 分支里重编号，于是「有拆分但没缓弯补充」
    # 的赛道，拆出来的段 index 仍是 0（图上显示一堆 T0）。
    corners = sorted(corners, key=lambda c: c.ncp_start)
    for n2, c in enumerate(corners, 1):
        c.index = n2
    return corners


def _find_inner_cuts(seg_r: np.ndarray, ratio: float,
                     min_rise: float,
                     min_diff: float = _DEFAULT_INNER_MIN_DIFF,
                     seg_s: np.ndarray | None = None,
                     seg_k: np.ndarray | None = None,
                     min_len: float = 30.0,
                     min_turn: float = _DEFAULT_INNER_MIN_TURN
                     ) -> list[int]:
    """
    在一个弯的半径序列里找「两弯分界」的下标（W 形的中间峰）。

    判据：
      ① 该点是半径**局部极大**（回升）
      ② 回升幅度 >= 两侧谷值较小者 × `ratio`，且至少 +`min_rise` 米
      ③ 回升之后，右侧**要能再形成一个新的谷**（右谷明显低于该峰）——
         这一条排除双曲率单弯的出弯过渡（如 monza Parabolica
         `277→81→138`，回升后一路升到 277，右侧没有谷）
      ④ 两侧谷值都 < 300 m（各自确实是个弯）
      ⑤ 两侧谷值不应**过于接近**（差比 >= `min_diff`）——
         但这条**只用于候选点去重时的排序**，不作硬否决，理由见下

    ⚠ ③ 的阈值是踩出来的（2026-12-07，铃鹿 T7）
    ------------------------------------------
    原来写 `rmin > v * 0.7` 就否决（要求右谷 < 峰值的 70%）。
    铃鹿 T7（半径剖面 `R71 → R216 → R167 → R71`）因此被漏掉：
    右谷 167 相对峰值 216 是 0.77，只差一点点，但它**确实是个弯**——
    实测在 1837 m 处拆开后是「158 m / 87°」+「298 m / 76°」两个完整弯。
    改成「右段里存在一个明显低于峰值的局部谷」（<= 峰值 × 0.85），
    Parabolica 依然被排除（它右段最低就是 81，但那 81 是**同一个谷**，
    其后再无谷；这里要求谷出现在峰之后的下行区间里）。

    ⚠ ⑤ 为什么降级为排序依据（2026-12-07）
    ------------------------------------
    原来把"两侧谷值差比 >= 1.5"当硬否决，用来挡赞德沃特 U 形弯的碎切。
    但它同时误杀了「两个半径相近的独立弯」——铃鹿 T7 两侧是 71 m 与 80 m，
    差比仅 1.13，可它们**确实是两个弯**。
    真正挡住碎切的是下面「一个弯最多拆 2 个」，所以 ⑤ 不再当硬门槛。
    """
    n = len(seg_r)
    if n < 12:
        return []
    cuts: list[int] = []
    for i in range(4, n - 4):
        v = float(seg_r[i])
        if not (v >= seg_r[max(0, i - 3):i].max()
                and v >= seg_r[i + 1:min(n, i + 4)].max()):
            continue
        lmin = float(seg_r[:i].min())
        rmin = float(seg_r[i + 1:].min())
        base = max(min(lmin, rmin), 1e-9)
        if v < base * ratio or (v - base) < min_rise:      # ②
            continue
        # ③ 右侧要再形成一个新的谷：右段最低点明显低于峰值
        if rmin > v * 0.85:
            continue
        if lmin > 300.0 or rmin > 300.0:                   # ④
            continue
        # ⑥ 分界点必须让**两侧都成为合格的弯**。
        # 踩过（铃鹿 T7）：段末 2081 m 处有个回升 7.16 的峰，
        # 它得分最高（回升 × 差比 = 25），把真正的分界点（1831 m）挤掉；
        # 但那个位置切出来是「401 m/153°」+「55 m/10°」——
        # 右段只有 10° 根本不是弯。**在候选阶段就按"切完两边都得够格"
        # 筛掉**，比事后靠子段门槛合并更可靠（后者会整段放弃拆分）。
        if seg_s is not None and seg_k is not None:
            left_len = float(seg_s[i] - seg_s[0])
            right_len = float(seg_s[-1] - seg_s[i])
            if min(left_len, right_len) < min_len:         # ⑥a 长度
                continue
            left_turn = float(np.degrees(np.trapezoid(seg_k[:i + 1],
                                                      seg_s[:i + 1])))
            right_turn = float(np.degrees(np.trapezoid(seg_k[i:],
                                                       seg_s[i:])))
            if min(left_turn, right_turn) < min_turn:      # ⑥b 转角
                continue
        cuts.append(i)
    # 去重 + **一个弯最多拆成 2 个**。
    #
    # ⚠ 这是拦住「把一个弯切碎」的**主力**（2026-12-07 实测）
    # ------------------------------------------------------
    # 其余几条判据（W 形、回升倍数、子段转角门槛）单独看都拦不住
    # 过度切分，因为一个连续 U 形弯内部会有好几个曲率峰：
    #   赞德沃特 T10（半径 264→92 82 89→148 273→197→85 48 46）
    #   产生 6 个候选切分点（间隔只有 16~31 m），被切成 4 段。
    #
    # 而「连续两个同向弯」是绝对主流（用户指出的各处全是 2 个）。
    # 所以：**候选点 >1 时只保留最显著的一个**。
    #
    # 排序用「回升倍数 × 谷值差比」—— 两个因子都要：
    #   回升倍数大 = 中间确实退出了弯
    #   谷值差比大 = 两侧是半径不同的两个弯
    # 实测铃鹿 T7 的候选点里，1837 m 处回升 3.05、差比 2.35，
    # 而段末那个回升 7.16、差比 0.96（右侧 250 m 还没形成谷），
    # 只看回升倍数会选错。
    if len(cuts) > 1:
        def _score(idx):
            v = float(seg_r[idx])
            lm = float(seg_r[:idx].min())
            rm = float(seg_r[idx + 1:].min())
            rise = v / max(min(lm, rm), 1e-9)
            diff = max(lm, rm) / max(min(lm, rm), 1e-9)
            return rise * diff
        cuts = [max(cuts, key=_score)]
    out: list[int] = []
    for c in cuts:
        if not out or c - out[-1] > 8:
            out.append(c)
    return out


def _split_inner_corners(corners: list[Corner], line, s: np.ndarray,
                         k: np.ndarray, ncp: np.ndarray,
                         ratio: float, min_rise: float,
                         min_turn: float = _DEFAULT_INNER_MIN_TURN
                         ) -> list[Corner]:
    """
    把「弯内 W 形半径分界」处的一个弯拆成多个。

    用户实测：连续两个同向弯会被识别成一个（拉斯维加斯 T1/T4、
    阿布扎比、赞德沃特、巴塞罗那、铃鹿均如此）。原因见模块里
    `_DEFAULT_INNER_RATIO` 的说明：现有合并判据只看「间隙处有没有
    回到 750 m 以上的直道」，而两个同向弯之间常常只隔着 300~500 m
    的缓连接，于是被并成一段。

    这里在**每个已识别的弯内部**找 W 形回升，切开后各段重新计算
    弯心、半径、转向。

    ⚠ 拆出来的每一段都必须**自己像个弯**：长度 >=30 m **且** 转角 >=15°。
    不达标的段并回邻居。只按半径 W 形判而不加这两个门槛，会把一个弯
    切成一堆 2°~7° 的碎片（2026-12-07 用户截图：银石 Abbey/Farm/Village、
    赞德沃特 U 形弯、阿布扎比连续弧都被切碎了）。
    """
    if not corners:
        return corners
    min_len = 30.0

    def _pturn(p):
        ia, ib = c.i_start + p[0], c.i_start + p[1]
        return float(np.degrees(np.trapezoid(k[ia:ib + 1], s[ia:ib + 1])))

    out: list[Corner] = []
    for c in corners:
        seg_r = 1.0 / np.maximum(k[c.i_start:c.i_end + 1], 1e-12)
        seg_k = k[c.i_start:c.i_end + 1]
        seg_s = s[c.i_start:c.i_end + 1]
        cuts = _find_inner_cuts(seg_r, ratio, min_rise,
                                seg_s=seg_s, seg_k=seg_k,
                                min_len=min_len, min_turn=min_turn)
        if not cuts:
            out.append(c)
            continue
        bounds = [0] + cuts + [len(seg_r) - 1]
        pieces = list(zip(bounds[:-1], bounds[1:]))

        def _plen(p):
            return s[c.i_start + p[1]] - s[c.i_start + p[0]]

        def _bad(p):
            """该段是否**不够格单独算一个弯**。"""
            return _plen(p) < min_len or _pturn(p) < min_turn

        # 反复把不合格的段并进邻居，直到所有段都够格。
        # ⚠ 必须循环：合并后得到的新段可能仍然不合格（实测踩到两次：
        # 一次是 28 m 的短段，一次是 2°~7° 几乎不转的段）。
        # 首/尾段要并进相邻的那一侧，不能一律"并回前一段"。
        merged = list(pieces)
        guard = 0
        while len(merged) > 1 and guard < 60:
            guard += 1
            bad = next((i for i, p in enumerate(merged) if _bad(p)), None)
            if bad is None:
                break
            if bad == 0:
                merged[1] = (merged[0][0], merged[1][1])
                merged.pop(0)
            elif bad == len(merged) - 1:
                merged[-2] = (merged[-2][0], merged[-1][1])
                merged.pop()
            else:
                # 并进"更差"的那个邻居（它的转角更小，更该被吞并）
                if _pturn(merged[bad - 1]) <= _pturn(merged[bad + 1]):
                    merged[bad - 1] = (merged[bad - 1][0], merged[bad][1])
                    merged.pop(bad)
                else:
                    merged[bad + 1] = (merged[bad][0], merged[bad + 1][1])
                    merged.pop(bad)
        if len(merged) <= 1:
            out.append(c)
            continue
        # 同源标记：这一段弯被拆成了多段，用**原弯的序号**当组号。
        # `c.index` 此时还没重编号（detect_corners 最后统一编），
        # 所以它唯一标识"拆分前的那个弯"。见 Corner.group 的说明。
        grp = c.index if c.group < 0 else c.group
        for a, b in merged:
            ia = c.i_start + a
            ib = c.i_start + b
            sub_k = k[ia:ib + 1]
            km = ia + int(np.argmax(sub_k))
            p = line.points
            q0 = max(0, km - 8)
            q2 = min(len(p) - 1, km + 8)
            v1x = p[km, 0] - p[q0, 0]
            v1z = p[km, 2] - p[q0, 2]
            v2x = p[q2, 0] - p[km, 0]
            v2z = p[q2, 2] - p[km, 2]
            cross = v1x * v2z - v1z * v2x
            out.append(Corner(
                index=0,
                ncp_start=float(ncp[ia]), ncp_apex=float(ncp[km]),
                ncp_end=float(ncp[ib]),
                s_start=float(s[ia]), s_apex=float(s[km]), s_end=float(s[ib]),
                radius_min=float(1.0 / max(k[km], 1e-12)),
                direction="L" if cross > 0 else "R",
                i_start=int(ia), i_apex=int(km), i_end=int(ib),
                turn_deg=float(np.degrees(np.trapezoid(k[ia:ib + 1],
                                                       s[ia:ib + 1]))),
                source=c.source, group=grp))
    return out


def _fill_sweepers(corners: list[Corner], line, s: np.ndarray,
                   k: np.ndarray, ncp: np.ndarray,
                   fill_radius: float, fill_turn_deg: float,
                   fill_min_len: float) -> list[Corner]:
    """
    第二阶段：在**第一阶段没覆盖到**的区间里补「大半径但转角显著」的弯。

    为什么需要它、为什么不能直接放宽 radius，见 `_DEFAULT_FILL_RADIUS`
    上面那段实测说明（纽北有 14 处转角 20°~155° 的弯被硬阈值整段丢掉）。

    判据（三条全满足才算）
    --------------------
    ① 段内**最急**半径 < `fill_radius`（默认 800 m）——排除接近直线的路段
    ② 段内**积分转角** ∫κds >= `fill_turn_deg`（默认 20°）——
      这是核心：半径大不代表没转，转角才度量"这段路弯不弯"
    ③ 长度在 `[fill_min_len, 赛道全长 × fill_max_frac]` 之间（默认 100 m ~ 35%）

    ⚠ ③ 的长度上限是踩出来的（2026-12-06，yatabe 暴露）
    --------------------------------------------------
    只按 ①② 判，`yatabe`（一条 5.18 km 的**闭合环**，全赛道没有任何
    R<300 的段）会让"未被覆盖区间"变成**整条赛道**：5177 m、∫κds 375°，
    于是整条赛道被判成一个"弯"。
    **一个弯不可能占整条赛道的三分之一**，加长度上限即解决。

    为什么**不用「净转角」判**（试过，更糟）
    ------------------------------------
    自然想到"闭合环的净转角为 0，用它排除"。但实测纽北被它误杀 5 处
    **真正的复合弯**：
      弧长 13759 m  ∫κds **155°**  长 1703 m  ← 纽北最长的一段连续弯
      弧长 21828 m  ∫κds **68°**   长 2774 m
      弧长 13279 m  ∫κds  35° ...
    这些是 S 弯 / 连续弯组合：**转角累加很大，但首末方向可能相近**
    （转过去又转回来）。拿净转角当否决条件会把它们全部丢掉。
    所以只用长度上限 —— 它只排除"整条赛道"这一种荒谬情况，
    对任何真实弯（哪怕 2.7 km 的纽北长复合弯）都没有影响。

    ⚠ 阶段一已覆盖的区间**一律跳过**，绝不改写已有结论。
    """
    ds = line.median_spacing() or 1.0
    n = len(k)
    total_len = float(s[-1]) if len(s) else 0.0
    covered = np.zeros(n, dtype=bool)
    for c in corners:
        covered[c.i_start:c.i_end + 1] = True

    max_len = total_len * 0.35
    out: list[Corner] = []
    i = 0
    while i < n:
        if covered[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and not covered[j + 1]:
            j += 1
        seg_k = k[i:j + 1]
        seg_s = s[i:j + 1]
        seglen = float(seg_s[-1] - seg_s[0]) if len(seg_s) > 1 else 0.0
        if (seglen >= fill_min_len and seglen <= max_len
                and len(seg_k) >= 2):
            deg = float(np.degrees(np.trapezoid(seg_k, seg_s)))
            rmin_in = 1.0 / max(float(seg_k.max()), 1e-12)
            if deg >= fill_turn_deg and rmin_in < fill_radius:
                km = i + int(np.argmax(seg_k))
                p = line.points
                q0 = max(0, km - 8)
                q2 = min(line.n - 1, km + 8)
                v1x = p[km, 0] - p[q0, 0]
                v1z = p[km, 2] - p[q0, 2]
                v2x = p[q2, 0] - p[km, 0]
                v2z = p[q2, 2] - p[km, 2]
                cross = v1x * v2z - v1z * v2x
                out.append(Corner(
                    index=0,          # 排序后统一重编号
                    ncp_start=float(ncp[i]), ncp_apex=float(ncp[km]),
                    ncp_end=float(ncp[j]),
                    s_start=float(seg_s[0]), s_apex=float(s[km]),
                    s_end=float(seg_s[-1]),
                    radius_min=rmin_in,
                    direction="L" if cross > 0 else "R",
                    i_start=int(i), i_apex=int(km), i_end=int(j),
                    turn_deg=deg, source="sweeper"))
        i = j + 1
    return out


def corners_for_session(sess, **kw) -> list[Corner]:
    """
    由 Session 找对应赛道的 AI 线并识别弯道。找不到 AI 线返回 []。
    """
    line = ai_line_for_session(sess)
    if line is None:
        return []
    return detect_corners(line, **kw)


def corner_at(corners: Iterable[Corner], ncp: float,
              pad: float = 0.0) -> Corner | None:
    """该进度落在哪个弯里；不在任何弯内返回 None。"""
    for c in corners:
        if c.contains(ncp, pad):
            return c
    return None


def next_corner(corners: list[Corner], ncp: float) -> Corner | None:
    """按进度找**下一个**即将进入的弯（含环绕）。"""
    for c in corners:
        if c.ncp_start > ncp:
            return c
    return corners[0] if corners else None


def grade_counts(corners: Iterable[Corner]) -> dict[str, int]:
    """各分级的数量，如 `{"hairpin": 2, "slow": 4, ...}`。"""
    out = {k: 0 for k in GRADE_NAMES}
    for c in corners:
        out[c.grade] += 1
    return out


# ====================================================================
# 弯速统计（2026-12-08 新增）
# ====================================================================
@dataclass
class CornerSpeed:
    """
    某个弯在**某一圈**上的速度特征。

    为什么不用 ncp 插值而用"帧里 ncp 落在区间内"的直接筛选
    ------------------------------------------------------
    帧的 ncp 是游戏给的 0..1 原始进度，与 AI 线的 ncp 已实测对齐
    （见 `curvature_profile` 的说明）。直接在 0..1 区间里比较，
    **天然不受圈首回绕影响** —— 不需要 `_unroll_ncp`，也不会有
    "展开值 0.99~1.99 和 0~1 对不上"这类偏移问题。
    弯区间本身也保证 `ncp_start < ncp_end`（AI 线 ncp 单调），
    所以没有跨 0 点的区间需要特殊处理。
    """

    index: int                  # 对应 Corner.index
    ncp_in: float               # 进弯进度（= Corner.ncp_start）
    ncp_min: float              # 弯内最低速所在的进度
    ncp_out: float              # 出弯进度（= Corner.ncp_end）
    speed_in: float = 0.0       # 入弯速 km/h
    speed_min: float = 0.0      # 弯内最低速 km/h
    speed_out: float = 0.0      # 出弯速 km/h
    n_frames: int = 0           # 区间内落到的帧数

    @property
    def valid(self) -> bool:
        """是否拿到了可用的数据（帧数够且速度非零）。"""
        return self.n_frames >= 2 and self.speed_min > 0.0

    @property
    def drop(self) -> float:
        """入弯到弯心的速度落差 km/h（越大说明这个弯越"吃速度"）。"""
        return max(0.0, self.speed_in - self.speed_min)

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "ncp_in": round(self.ncp_in, 4),
            "ncp_min": round(self.ncp_min, 4),
            "ncp_out": round(self.ncp_out, 4),
            "speed_in": round(self.speed_in, 1),
            "speed_min": round(self.speed_min, 1),
            "speed_out": round(self.speed_out, 1),
            "drop": round(self.drop, 1),
            "n_frames": self.n_frames,
        }


def corner_speeds(corners: Iterable[Corner], lap, pad: float = 0.0
                  ) -> list[CornerSpeed]:
    """
    给一圈算每个弯的入弯速 / 弯内最低速 / 出弯速。

    pad   区间两侧各放宽多少进度（默认 0）；用来在帧太稀时多兜一点样本。
    返回与 `corners` 同序的列表；**拿不到数据的弯也返回一项**，
    只是 `valid=False` —— 调用方据此显示"—"，不能因为没数据就少一行
    （少行会让弯号和表里的其它列错位）。

    ⚠ 无效圈也能算
    --------------
    这里**不判 lap.valid**：残段、出场圈的速度数据本身是真实的，
    只是不适合记成绩。要不要过滤由调用方决定（UI 只对有效圈做对比）。
    """
    fs = getattr(lap, "frames", None) or []
    cs = list(corners)
    if not fs or not cs:
        return [CornerSpeed(index=c.index, ncp_in=c.ncp_start,
                            ncp_min=c.ncp_apex, ncp_out=c.ncp_end)
                for c in cs]

    ncp = np.asarray([getattr(f, "ncp", 0.0) for f in fs], dtype=float)
    kmh = np.asarray([getattr(f, "kmh", 0.0) for f in fs], dtype=float)
    ok = np.isfinite(ncp) & np.isfinite(kmh)
    if not ok.any():
        return [CornerSpeed(index=c.index, ncp_in=c.ncp_start,
                            ncp_min=c.ncp_apex, ncp_out=c.ncp_end)
                for c in cs]
    ncp, kmh = ncp[ok], kmh[ok]

    out: list[CornerSpeed] = []
    for c in cs:
        lo = float(c.ncp_start) - pad
        hi = float(c.ncp_end) + pad
        m = (ncp >= lo) & (ncp <= hi)
        idx = np.flatnonzero(m)
        if idx.size < 2:
            out.append(CornerSpeed(index=c.index, ncp_in=c.ncp_start,
                                   ncp_min=c.ncp_apex, ncp_out=c.ncp_end,
                                   n_frames=int(idx.size)))
            continue
        k_min = int(idx[int(np.argmin(kmh[idx]))])
        i_in = int(idx[int(np.argmin(np.abs(ncp[idx] - lo)))])
        i_out = int(idx[int(np.argmin(np.abs(ncp[idx] - hi)))])
        out.append(CornerSpeed(
            index=c.index,
            ncp_in=float(c.ncp_start), ncp_min=float(ncp[k_min]),
            ncp_out=float(c.ncp_end),
            speed_in=float(kmh[i_in]), speed_min=float(kmh[k_min]),
            speed_out=float(kmh[i_out]),
            n_frames=int(idx.size)))
    return out


def corner_speeds_for_laps(corners: Iterable[Corner],
                           laps: Iterable) -> list[list[CornerSpeed]]:
    """
    多圈批量：返回与 `laps` 同序的二维表（每圈一项，每项与 corners 同序）。

    跨圈对比就是这么用的：把同一列（同一个弯）的各圈 `speed_min`
    并排看，就知道哪个弯在哪一圈掉得最多。
    """
    cs = list(corners)
    return [corner_speeds(cs, lap) for lap in laps]
