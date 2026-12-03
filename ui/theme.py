"""深色主题配色（PySide6 版）。"""
from __future__ import annotations

C = {
    "bg":        "#14161a",
    "panel":     "#1c1f26",
    "panel2":    "#232732",
    "border":    "#2e3440",
    "text":      "#d8dee9",
    "text_dim":  "#7b8394",
    "accent":    "#4fc3f7",
    "gas":       "#4caf50",
    "brake":     "#ef5350",
    "speed":     "#a78bfa",      # 速度主色（紫）
    "speed_dim": "#5b7cfa",      # 多圈非最快圈的速度（蓝）
    "gear_line": "#8b93a7",      # 挡位阶梯线（灰）
    "rpm":       "#ba68c8",
    "ers":       "#26c6da",
    "ers_reg":   "#ffa726",
    "ers_out":   "#ef5350",      # 放电
    "grid":      "#2a2f3a",
    "plotbg":    "#1a1d24",
}

# 多圈对比色 —— 与"速度紫 / 速度蓝"错开，避免混淆。
# 16 色一轮，够覆盖常见圈数（圣保罗 9 圈实测不会重色）。
LAP_COLORS = [
    "#4fc3f7",   # 青
    "#66bb6a",   # 绿
    "#ffa726",   # 橙
    "#f06292",   # 粉
    "#26c6da",   # 蓝青
    "#d4e157",   # 黄绿
    "#ba68c8",   # 紫
    "#8d6e63",   # 棕
    "#ff7043",   # 深橙
    "#9ccc65",   # 浅绿
    "#42a5f5",   # 蓝
    "#ec407a",   # 玫红
    "#ffca28",   # 黄
    "#7e57c2",   # 深紫
    "#26a69a",   # 青绿
    "#bdbdbd",   # 灰
]

# 分段/圈速的"成绩色"语义（圈次表格用）
#   HIST_BEST  历史最快（跨会话记录）—— 紫
#   SESSION_BEST 本次会话最快 —— 绿
#   NOT_BEST   未刷新最快 —— 黄
#   PIT        维修区圈 —— 蓝
# 都取高明度色，深色底(#14161a)上要够清楚
COL_HIST = "#c792ea"        # 紫
COL_SESS = "#66bb6a"        # 绿
COL_SLOW = "#ffd54f"        # 黄
COL_PIT = "#4fc3f7"         # 蓝
