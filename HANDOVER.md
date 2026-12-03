# 交接文档 —— AC 遥测分析工具

> 接手者请先读这一份。它记录**做过什么、为什么这样做、哪里踩过坑、下一步该干什么**。
> 面向实现的详细说明见 `README.md`，本文档侧重交接信息。

---

## 1. 项目一句话

读取 **Assetto Corsa** 的共享内存遥测，做**离线回放分析**和**实时监控**。
Windows / Python 3.14 / PySide6 6.12 + pyqtgraph 0.14，单文件双击可运行（已打包 exe）。

位置：项目根目录（`app.py` 所在目录）

**最近变更（2026-12-03 下午，mini sector + 横轴对齐 + 缩放/纵轴限制）**：
1. **25 段 mini sector**：S1/S2/S3 按**赛道长度占比**细分，放在原
   sector 条**上方**，颜色规则同 S1/S2/S3（紫快/绿平/黄慢）。
   **仅在有 ≥2 个有效圈时显示**。见 6.36
   修了进度轴下 ncp 没 ×100 导致 25 段挤在左端 1% 的 bug；
   两条 bar 的格子都加了圆角（mini 4px / sector 5px）
2. **横轴对齐**：主曲线四联图四行的绘图区左右边界完全一致
   （原来有右轴的两行窄 52~53 px，X 刻度互相错开）。见 6.32
3. **X 轴缩放限制 1x~10x**：滚轮/拖拽都被夹住，1x = 完整一圈，
   10x = 放大到全宽 1/10。主曲线和轮胎面板都生效
4. **纵轴锁定**：Y 不许滚轮/拖拽缩放（原来只设 autoRange=False
   挡不住，滚轮后 Y 变成 150000 的鬼量程）。见 6.34
5. **sector 条跟随缩放**：放大曲线后，下方分段条按可见窗口
   重新换算位置，与曲线严格对应。见 6.35
6. 新增自检 `check_axis_align_zoom.py`、`check_y_lock_sector.py`、
   `check_mini_sector.py`

**最近变更（2026-12-03 晚，点击曲线放大单图 + 重新打包）**：
1. 三个面板都支持**点击某张曲线图放大它**（其它隐藏），再点一次还原
   - 主曲线（四联）：点哪张放大哪张，234 px → 838 px（3.6 倍）
   - 轮胎（2×3）：点哪张放大哪张，含同一行的另一列一起压掉
   - G-G（左右并排）：点左只看 G-G 图，点右只看加速度时序
2. 聚焦后线条自动加粗提亮（9 圈叠加时非最快圈 alpha 0.30 → 0.55）
3. 修了 4 个坑，见 6.31：`ev.double` 是方法不是属性、行高残留 50 px、
   列宽被循环覆盖、G-G 图元 z 值相同导致圆环被散点盖住
4. **重新打包 exe**（此前 12/2 的旧包不含以上改动，见 6.23b），
   并新增 `verify_exe_features.py` 做功能级验证
5. 新增启动参数 `--focus 键` / `--file 子串` / `--selftest` 供打包版验证

**最近变更（2026-12-03，赛道地图精度）**：
1. 查明 `map.ini` 只有 8 个标量、**推不出更高精度底图**（重拟合 SF 不变）
2. 修 `_is_white()` 两个 bug：只认深色线 + 3×3 邻域外扩 1px。
   **monza 边界宽度 6.00 m → 14.04 m**（真值 12~15 m），四赛道验证通过
3. 边界测量改亚像素定位，抖动 std 0.76 m → 0.26 m
4. 新增 `core/ai_line.py`：解析 `ai/fast_lane.ai`（float32 全精度中心线），
   60 赛道里 59 个有；赛道俯视页加「AI 中心线」开关
5. 修底图"看不见"的三层原因（autoRange / 散点尺寸 / 分辨率），见 6.30
6. 新增自检 `check_map_accuracy.py`、`check_map_and_ai.py`

**最近变更（2026-12-02，一整天的大改）**：
1. UI 从 tkinter + matplotlib 迁移到 PySide6 + pyqtgraph，实时页 30.47 ms → 2.81 ms
2. tkinter 版**已删除**，现在只有一套 UI
3. 新增：S1/S2/S3 分段、历史最快记录（跨会话）、sector 差值条、
   导出（PNG/CSV）、多圈差值视图、赛道地图底图、边界距离
4. 打包成 exe（onedir，278 MB）
5. **代码量从约 2400 行增到约 5200 行**，本文件 819 行

---

## 2. 现在能做什么

### 回放模式（读 json，不需要游戏）

| Tab 页 | 内容 |
|---|---|
| **主曲线** | 四联图：油门(绿)/刹车(红)、挡位(灰阶梯)/速度(紫)、电量、ERS 档位+放电功率；底部有 sector 条 |
| **轮胎** | 六联图：胎温内/中/外、胎芯温度、胎压、磨损，四轮分色 |
| **G-G** | 横向/纵向加速度散点（速度着色）+ 加速度时序 |
| **赛道俯视** | 三种模式：单圈 / 多圈叠加 / 差异；有 AC 地图的赛道会铺真实赛道平面图；可叠加 **AI 中心线**（高精度矢量）；可显示边界距离 |
| **差值** | 上图时间差（相对最快圈累计多用/少用多少秒）、下图速度差，按 ncp 对齐 |
| **● 实时** | 连接游戏采集，八项仪表 + 三联曲线 |

交互能力：
- 圈次自动分割，多选叠加，**自动高亮最快圈**（正常线宽+填充，其余圈细线淡显）
- **圈次表格带 S1/S2/S3 分段时间**，成绩四色：
  紫=刷新历史最快、绿=本次最快、黄=未刷新、蓝=维修区圈
- **历史最快记录跨会话持久化**（`records/records.json`），
  按 `<赛道>/<布局>|<车辆>` 分别记录圈速与各段最快值
- **曲线底部有 sector 条**：标出 S1/S2/S3 划分，每段显示用时与
  和历史最快同段的秒差（`31.982 (+1.982)`），差值紫=更快/绿=持平/黄=更慢
- **点表头单独显示**：「圈」/「用时」/「S1·S2·S3」按该列排序逐圈循环，
  「状态」切叠加⇄只看最快圈
- **X 轴双模式**：圈内时间 ↔ 赛道进度（多圈按 ncp 重采样对齐）
- **导出**：当前面板/整窗口 PNG、选中圈逐帧 CSV（55 列）、圈摘要 CSV
- 鼠标移动显示十字准线 + 各圈该时刻数值
- 维修区段落自动加底纹

### 实时模式（读游戏共享内存）

- 「● 实时」页签，点「连接游戏」开始采集
- 八项仪表：速度/挡位/转速/油门/刹车/电量/当前圈/最快圈
- 三联实时曲线（最近 40 秒滑动窗口）
- 采样率 10/20/30/60 Hz 可选，实测 30 Hz 无丢帧
- **按圈自动存档**：每完成一个有效圈写入 `<赛道>_<车辆>/laps/`
- **对比最快圈**：优先用跨会话历史最快，没有才退回本次会话最快

---

## 3. 跑起来

```bash
cd ac-telemetry-app
python app.py
```

**打包成 exe**（2026-12-02 已可发布）：

```bash
python build_exe.py              # -> dist/AC遥测分析/AC遥测分析.exe
python build_exe.py --no-data    # 不带 data/，小 120MB
python verify_exe.py             # 验证能启动（冒烟）
python verify_exe_features.py    # 验证"改动真的进了 exe"（功能级）
python verify_exe_tabs.py        # 逐个 Tab 截图验证
```

> **改完源码必须重新打包，而且要跑 `verify_exe_features.py`。**
> `verify_exe.py` 只查"窗口能出现"，旧 exe 也能通过 ——
> 2026-12-03 就因为只跑了冒烟测试，把没打包的改动当成已完成交付了。
> 详见 6.23b。

产物 **约 302 MB**（exe 6.4 + _internal 151 + data 144），onedir 模式秒开。
打包的三个坑见 6.22，自检方式见 6.23。

依赖：Python 3.10+、**PySide6 6.12.1 + pyqtgraph 0.14.0**、numpy。
（实测环境是 Python 3.14.7）

> **PySide6 迁移已于 2026-12-02 完成**
>
> 两个 UI 文件的绘图部分重写为 pyqtgraph。
> 实测性能（实时页连续 60 次 `_redraw()` 平均）：
>
> | 方式 | 耗时 |
> |---|---|
> | matplotlib 全量 `cla()` + 重绘（原实时页做法） | 30.47 ms |
> | **pyqtgraph `setData()` 增量刷新（现做法）** | **2.81 ms** |
>
> 快 **10.8 倍**，比交接时预估的 4~7 倍还好——关键是不用 `FillBetweenItem`，
> 改用原生 `fillLevel`（见 6.12）。
>
> **tkinter 版已删除**：`app_tk.py`、`ui/plots.py`、`ui/live_panel.py`、
> `ui/mainwindow.py` 均已移除。现在只有 PySide6 一套 UI。

自测脚本：

```bash
# 不需要游戏
python smoke_test.py          # 数据层：加载 + 圈次分割 + 完整性
python test_qt_panels.py      # 四个面板渲染，截图到 shots/
python test_qt_live.py        # 实时页（合成数据）+ 性能基准
python test_offline.py        # 逐圈存档 + 回读核对
python check_sectors.py       # 分段时间自洽性（干净圈 21/22）
python check_records.py       # 历史记录 + 四色配色
python check_integrity.py     # 圈完整性校验（拦截瞬移假圈）
python check_new_features.py  # 导出 / 差值视图 / 实时对比参照
python check_track_modes.py   # 赛道俯视三种模式
python check_map_accuracy.py  # 地图边界测量精度（对照 AI 线真值）
python check_map_and_ai.py    # 地图测量 + AI 中心线解析与叠加
python check_focus_zoom.py    # 点击曲线放大单图（含真实鼠标点击）
python check_axis_align_zoom.py # 横轴对齐 + 缩放 1x~10x
python check_y_lock_sector.py  # 纵轴锁定 + sector 跟随缩放
python check_mini_sector.py    # 25 段 mini sector
python check_bar_alignment.py  # 条形与图表/曲线左右对齐

# 需要游戏在跑
python test_qt_live_real.py   # 真游戏联调
python record_flag.py 420     # 后台记录 flag 变化

# 打包相关
python build_exe.py           # 打包（--no-data 可省 144MB 数据）
python verify_exe.py          # 验证 exe 能启动
python verify_exe_features.py # 验证改动真的进了 exe（功能级，必跑）
python verify_exe_tabs.py     # 逐个 Tab 截图验证
```

---

## 4. 代码结构

```
app.py                 入口
core/
  structures.py        三块结构体解析（physics/graphics/static）+ Physics.gearNum 等属性
  session.py           Frame/Lap/Session 模型、load_session()、圈次分割、进度重采样、分段提取
  live.py              实时接入：_Shm 封装、LiveSession（采样线程+切圈+存档）
  records.py           历史最快记录读写（records/records.json）
  export.py            导出：逐帧 CSV / 圈摘要 CSV / 控件 PNG
  track_map.py         AC 赛道地图读取（map.png + map.ini）、坐标换算、边界测量
  ai_line.py           AI 中心线解析（ai/fast_lane.ai，float32 全精度世界坐标）
  mini_sector.py       25 段 mini sector 计算（按赛道长度比例细分）
ui/
  theme.py             深色配色 C{}、LAP_COLORS、成绩四色 COL_HIST/COL_SESS/COL_SLOW/COL_PIT
  common.py            纯数据函数：ERS 功率、挡位补零、阶梯展开、速度分档
  sector_bar.py        曲线底部分段条（S1/S2/S3 + 与历史秒差）
  mini_sector_bar.py   25 段 mini sector 条（在 sector 条上方）
  qt_plots.py          PlotPanel / TyrePanel / GGPanel
  track_panel.py       赛道俯视（单圈 / 多圈叠加 / 差异 / 地图底图 / 边界距离）
  delta_panel.py       差值视图（时间差 / 速度差）
  qt_live_panel.py     LivePanel
  qt_mainwindow.py     App（主窗口 + 圈次列表 + Tab 容器）
records/
  records.json         历史最快记录（运行时生成）
exports/
  <赛道>_<车辆>/        导出的 PNG / CSV（运行时生成）
```

### 数据目录结构（2026-12-02 起）

`data/` 按 `<赛道>_<车辆>/` 分目录，单圈存档放各分组的 `laps/` 下：

```
data/
  monza_ks_ferrari_sf70h/monza_raw.json
  melbourne_f1_2025_ks_ferrari_sf70h/sf70h_raw.json
  ks_nurburgring_gp_a_gp_2026_sf26/{race,pit_brake,sf26_nurburgring}_raw.json
  spa_f1_2026_gp_2026_sf26/live_<时间戳>.json + laps/*.json
  melbourne_f1_2025_red_bull_rb16b/live_<时间戳>.json + laps/*.json
  vhe_interlagos_f1_2025_f1_2020_w11/live_<时间戳>.json + laps/*.json
  ks_red_bull_ring_gp_cim_2008_ferrari/live_<时间戳>.json
```

整理用 `python organize_data.py`（预演）/ `--apply`（执行）。
**分组依据是文件内 static 块的 track + carModel，不是文件名** ——
`monza_raw` / `race_raw` 这种名字看不出是哪台车。

### 核心数据结构

```python
Frame   34 个字段：t, kmh, rpm, gear, gas, brake, steer, ncp, dist,
        x/y/z, ersCharge/ersCharging/ersPowerLevel/ersRecoveryLevel,
        lap, inPit, inPitLane, flag, penalty,
        sector, lastSectorMs,          # 分段
        accGx/accGy/accGz,
        tyresPressure/tyresCoreTemp/tyresTempI/tyresTempM/tyresTempO/
        tyresWear/brakeTemp, accel

Lap     7 个字段：index, start_frame, end_frame, lap_time_s,
        reported_ms, valid, frames

Session 7 个字段：path, static, frames, laps, rate_hz, duration_s, warnings
```

### 关键接口

```python
# 回放
sess = load_session(path)                    # 自动识别 raw 格式 / parsed 格式 / 单圈 meta 格式
lap  = sess.laps[0]
d    = interp_at_progress(lap, 600)          # 按赛道进度重采样，用于多圈对齐
sec  = lap_sectors(lap, tail, track)         # S1/S2/S3 用时（秒），跑完的段才有值
sec2 = lap.sectors(track)                    # 同上，便捷写法

# 实时
live = LiveSession(sample_hz=30.0, auto_save_dir=None)
live.connect()                               # 抛 LiveError 表示游戏没开或没进赛道
live.stats()                                 # {frames, laps, latest, running, error}
live.best_lap()                              # 最快有效圈 or None
live.save(path)
live.flush_auto_save()                       # GUI 线程调用，把待存圈写盘
live.close()
```

---

## 5. 数据文件

### 目录结构（2026-12-02 起按 `<赛道>_<车辆>/` 分组）

`data/` 下 7 个分组、31 个 json、约 144 MB。单圈存档在各分组的 `laps/` 下。

| 分组目录 | 文件数 | 车辆 | 赛道 | 说明 |
|---|---|---|---|---|
| `monza_ks_ferrari_sf70h` | 1 | ks_ferrari_sf70h | monza | 最快圈 1:25.366 |
| `melbourne_f1_2025_ks_ferrari_sf70h` | 1 | ks_ferrari_sf70h | melbourne | 最快圈 1:32.133 |
| `ks_nurburgring_gp_a_gp_2026_sf26` | 4 | gp_2026_sf26 | 纽北 GP | 含 race / pit_brake / 雨天 |
| `spa_f1_2026_gp_2026_sf26` | 6 | gp_2026_sf26 | spa | 整段 + 5 个单圈存档 |
| `melbourne_f1_2025_red_bull_rb16b` | 8 | red_bull_rb16b | melbourne | 整段 + 5 个单圈（含 1 个假圈） |
| `vhe_interlagos_f1_2025_f1_2020_w11` | 11 | f1_2020_w11 | 圣保罗 | **9 个有效圈**，最快 1:09.665 |
| `ks_red_bull_ring_gp_cim_2008_ferrari` | 1 | cim_2008_ferrari | 红牛环 | 只有 184 帧的空数据 |

整理脚本：`python organize_data.py`（预演）/ `--apply`（执行）。
**分组依据是文件内 static 块的 track + carModel，不是文件名。**

### 两种 json 格式

**raw 格式**（`record*.py` 脚本产出，含原始字节）：
```json
{"duration_s", "rate_hz", "frames", "static_hex",
 "physics_hex": [...], "graphics_hex": [...], "timestamps": [...]}
```

**parsed 格式**（实时模式产出，只有解析值）：
```json
{"duration_s", "rate_hz", "frames", "static_hex",
 "physics_hex": [], "graphics_hex": [], "timestamps": [...],
 "parsed": {"kmh": [...], "rpm": [...], ...},
 "meta": {"lap_index": 2, "lap_time_s": 79.139, "valid": true}}   // 仅单圈存档有
```

`load_session()` 三条路径都支持，靠 `parsed` / `meta` 是否存在来区分。

> **重要限制**：实时保存的是 parsed 格式，**没有 `tyreContactPoint`**
> （四轮接地点不在 parsed 字段里）。要做精确车身姿态分析（轮距/轴距/偏航角）
> 必须用 raw 格式重新采集。圣保罗那 9 圈也是 parsed，拿不到接地点。

---

## 6. ⚠️ 踩过的坑（重要，别再踩）

这些都是**实际调试出来的**，公开文档和直觉都可能误导。

### 6.1 结构体偏移：文档不可信，必须实测

AC 1.16.4 / smVersion 1.7 实测结果：

| 项 | 文档/直觉 | 实际 |
|---|---|---|
| static 块首字段 | `packetId` | **没有 packetId**，首字段直接是 `smVersion`(+0) |
| `penaltiesEnabled` | +480 | **+464**（+480 是 `aidAllowTyreBlankets`） |
| graphics `currentTime` | +8 | **+12** |
| graphics `tyreCompound` | 靠前 | **+176** |

全部偏移由**运行时逐字段比对**确认，不是照抄。想改解析逻辑必须先核对 `core/structures.py` 的注释。

### 6.2 挡位编码是 0=R / 1=N / 2=1挡

原始 `gear` 值要 **减 1** 才是显示挡位。证据：`gear=2` 对应 0~124 km/h（1 挡起步），`gear=9` 对应 266~336 km/h（最高挡）。

代码里用 `Physics.gearNum` 属性统一转换，`Frame.gear` 已经是转换后的值。**不要在别处再减一次**。

### 6.3 normalizedCarPosition 有假回绕

该字段偶尔会瞬时写成残值：ncp 大幅回落（如 0.578→0.042）但**车辆坐标完全没动**（距 0.03 m）。

判据必须同时满足：
- ncp 从 >0.9 落到 <0.1
- **且坐标距离 < 50 m**

只判 ncp 会把一圈切成多段。`_split_laps()` 里有完整实现。

### 6.4 ersMaxJ 在 MOD 车上是垃圾值

实测 `red_bull_rb16b` 读到 **40000 MJ**（正常 4 MJ）。乘上去算出兆瓦级功率，Y 轴显示 `1e7`。

`_ers_power_kw()` 里做量程钳制：超出 1~10 MJ 就按 4 MJ 算，再夹到 ±1000 kW。

### 6.5 ersCharge 是离散阶梯，不能直接微分

它不是每帧连续变化，而是隔几帧跳一次。逐帧微分会得到一串 0 和尖刺。必须用 **0.5 秒滑动窗口**平滑。

### 6.6 实时保存的 static 必须提前缓存

`save()` 可能在**断开连接之后**才调用，此时共享内存已关闭、读不到 static →
文件里 `static_hex` 为空 → 回放时车辆和赛道显示"(未知)"。

解法：`connect()` 时就把 static 原始字节缓存进 `self._static_hex`，保存时回退用它。

（`live_<时间戳>.json` 就是这么坏的，已用同场次单圈存档的 static 修复。）

### 6.7 逐圈存档不能在采样线程里写盘

一个圈约 850 KB，同步写会阻塞采样导致丢帧。

做法：采样线程只把完成的圈放进 `_pending_save` 队列，**GUI 线程**在 `_tick()` 里调 `flush_auto_save()` 真正落盘。

### 6.8 采样线程绝不能碰 matplotlib

Tk 不是线程安全的。采样线程只做「读字节 → 转 Frame」，绘图全部在 GUI 线程用 `after(100ms)` 驱动。

### 6.9 accG 有远超物理的尖刺

碰撞/上路肩/坡顶时会读到横向 8.8g、纵向 -6.15g。G-G 图坐标轴**必须用 P99 分位定界**，取 max 会把整张图压扁。

### 6.10 换挡瞬间 gear 会掉到 0

直接画会在图上拉出到底部的竖线。`_fill_zero()` 只填充连续 ≤3 帧的瞬态，长时间空挡（驻车）保留原值。

### 6.11 速度的填充必须画在挡位线下层

速度带面积填充，如果不设 zorder，会把挡位的灰色阶梯完全盖住。
正确顺序：速度填充 zorder=1 → 速度线 zorder=2 → 挡位线 zorder=3。

### 6.12 pyqtgraph 的五个坑（迁移时实际踩到的）

**① `plot(x, y, pen)` 三位置参数会静默丢数据**

第三个位置参数不会被当成 pen，结果 `xData` 是 `None`，曲线画不出来但不报错。
症状：G-G 时序图 Y 轴跑到 ±400 且带 `×0.001` 前缀（那是 ViewBox 的空默认值）。
必须写成 `plot(x, y, pen=...)`。

**② `FillBetweenItem` 太慢，要用原生 `fillLevel`**

`FillBetweenItem` 每次 `setData` 都要重算多边形，实测 **2 ms/条**。
实时页有 6 条填充，光这一项就 12 ms，整页刷新被拖到 26.8 ms。
换成 `PlotDataItem(..., fillLevel=0)` 后单条 **0.056 ms**，整页降到 2.8 ms。

**③ `glw.clear()` 不会清掉手动加到 scene 的 ViewBox**

双 Y 轴的右轴 ViewBox 是 `pi.scene().addItem(vb)` 加的，`clear()` 只清 PlotItem。
不显式 `removeItem` 就会在重建后叠出第二套刻度、X 轴范围错乱。
`_PlotBox.clear()` 里调 `_RightAxis.detach()` 处理。

**④ autoRange 默认开启，会覆盖手工设的范围**

每 `addItem` 一次就重算一次范围。表现为踏板轴不再是 0~100、胎压轴变成 5~30。
固定范围必须同时 `enableAutoRange(enable=False)`，见 `_PlotBox.freeze_y()` / `freeze_x()`。

**⑤ 双 Y 轴的正确做法**

不能用 `setParentItem()` + `addItem()`，那会把 X 轴算成 `-60000` 这类错乱值。
正确：建独立 `ViewBox` → 挂到同一 scene → `linkToView` → 每次尺寸变化手动同步几何
（`_RightAxis.sync`）。

### 6.13 换挡空档最长到 4 帧

原来 `_fill_zero` 的阈值是 3 帧，实测 live 存档在 32.12s 处有连续 **4 帧** 空档没被填，
图上仍留一根到底的竖线。阈值已放到 6 帧（约 0.2s@30Hz）。

### 6.15 分段时间的四个坑（2026-12-02 接入 S1/S2/S3 时踩到）

字段本身早就在 `parse_graphics()` 里解析了（`currentSectorIndex` +164、
`lastSectorTime` +168、`sectorCount` +400），但一直没进 `Frame`。
接进 UI 时踩到四个坑：

**① `lastSectorTime` 是「上一段」不是「当前段」**

它只在 sector 切换的瞬间更新成刚结束那段的用时。在 S1 行驶途中读到的仍是
上一圈的 S2 值。要算当前段用时必须用 `t - 段起点时刻` 自己算。

**② 圈末段（S3）的用时写在下一圈开头几帧**

那时 `sector` 已经回绕成 0，但 `lastSectorMs` 变成了上一圈末段的值。
落点还不固定：sf70h 墨尔本在第 1 帧、sf26 纽北在第 2 帧。
所以 `lap_sectors(lap, lap_tail)` 要扫整个 tail 而不是只看某一帧。

**③ 上一圈的残留值会冒充本圈分段**

判据必须用「分段用时 <= 该段实际经过时间 + 1s」。实测两个反例：

| 文件 | 现象 | 原因 |
|---|---|---|
| `race_raw` 第2圈 | t=42.4s 才切到 S2，却读出 46.965s | 上一圈残留 |
| `monza` 第3圈 | 12.7s 的中断圈，却读出 26.253s | 上一圈 S3 |

**④ 进站圈的三段之和本来就 ≠ 圈速**

游戏的分段计时包含进站停车时间，和圈速不等是正常的，不要拿「三段之和==圈速」
当校验条件。干净圈才用这个判据。

### 6.16 老存档没有 sector 字段

2026-12-02 之前保存的 parsed 格式没有 `sector` / `lastSectorMs`，
`lap_sectors()` 会退回按 ncp 固定边界切三段（`_SECTOR_BOUNDS`，
实测边界 monza 0.368/0.674、纽北 0.286/0.645、墨尔本 0.315/0.558）。
回退值三段之和精确等于圈速，但分段位置是估计的，不如实测值准。

### 6.17 历史最快记录的三个设计点

**① 记录文件不能放 `data/`**

回放模式把 `data/*.json` 全部当遥测载入，`records.json` 放那里会让
`smoke_test.py` 报 `KeyError: 'physics_hex'`（已踩过一次，同 6.7 的坑）。
改放 `<程序根>/records/records.json`。

**② 记录键必须带车辆**

键是 `<赛道>/<布局>|<车辆>`。不同车的最快圈没有可比性，混在一起
会让「刷新记录」失去意义（sf70h 的 monza 1:25 和 rb16b 的没法比）。

**③ 维修区圈判定用 5% 阈值**

`Lap.is_pit_lap` 要求本圈 >5% 的帧在维修区。实测依据：

| 场景 | 占比 | 判定 |
|---|---|---|
| 正常比赛圈 | 0% | 否 |
| 路过维修区入口（race_raw 第2圈，集中在 ncp 0.983~1.0）| 3% | 否 ✓ |
| 真正进站（pit_brake 第2/3圈）| 19% | 是 |
| 出场圈（monza 第1圈）| 7.8% | 是 |

维修区圈不参与记录评比 —— 进站圈必然更慢，让它进记录没意义，
而且会把「未刷新」全染成蓝色。

**四色判定顺序**：维修区 → 历史最快 → 本次最快 → 未刷新。
注意"历史值为 0"（首次跑）时，本次最快直接算紫，因为确实建立了记录。

### 6.18 曲线底部 sector 条的四个坑

**① 不能用 pyqtgraph 画，要用独立 QWidget + QPainter**

原因：它要跟绘图区的**像素**边界严格对齐，而绘图区左右边界由 pyqtgraph
内部布局决定（左轴宽度、右边距）。做法是读 `pi.vb.sceneBoundingRect()`，
用 `view.mapFromScene()` 转成控件像素，再 `set_alignment(left, right)`。
`TextItem` 会跟着缩放变形，QPainter 画最稳。

**② 圈末的 sector 回绕不能当分段点**

一圈里 sector 号会从 2 回绕到 0，若把所有变化都当边界，S1 会被压成
0.0003 宽度（实测踩到）。只认"朝后走"的切换：`cur == (prev + 1) % 3`。

**③ 分段用时必须带下一圈的 tail**

`lap.sectors(track)` 不带 tail，圈末段（通常 S3）取不到，显示 0.000。
必须用 `lap_sectors(lap, laps[i+1].frames[:8], track)`（见 6.15 ②）。

**④ 老存档没有 sector 字段，要退回 ncp 切分**

2026-12-02 之前的 live 存档 `sector` 全是 0。这时按 `_SECTOR_BOUNDS`
的 ncp 边界反推分段时刻。判据：`len({f.sector for f in fs}) > 1`。

### 6.19 历史记录必须做完整性校验（2026-12-02 踩到）

`meta.valid` / `Lap.valid` 只反映"游戏认为这圈有效"，**抓不到瞬移、暂停、
重载造成的假圈**。

实测案例：melbourne 一份单圈存档 `lap01_040.376s.json`
- 圈速 40.376 s，赛道 5241 m → 平均 **467 km/h**，物理上不可能
- ncp 在 15.0 s 处从 `0.0000` 直接跳到 `0.8892`
- 坐标同时从 `(0, 0)` 跳到 `(320, 689)`
- 实际只跑了 1339 m
- 但 `meta.valid = true`

结果：历史最快被污染成 40.376，表格里显示「★ 最快」，
底部 sector 条显示 `S1 15.072 (-0.000)`，整个记录失去意义。

**解法**：`Lap.integrity(track_length)` 返回空串表示通过，判据三条：

| 判据 | 阈值 | 说明 |
|---|---|---|
| ncp 覆盖率 | ≥ 95% | 一整圈应走完 0..1 |
| 实际行驶里程 | ≥ 赛道长度 × 85% | 逐帧位移累加，抖动会略微高估所以放宽 |
| 平均速度 | ≤ 400 km/h | 超过一定不是正常跑出来的 |

**不要用单帧位移判瞬移**：30Hz 采样有抖动，正常圈也会出现 2~7 m 的
单帧跳变（实测 monza 正常圈就有 7 m / 33 ms），拿单帧判会把正常圈全误杀。

接入点（三处必须一致）：
- `_update_records()` —— 不完整的圈不计入历史
- `_pick()` —— 不选它当「★ 最快」
- `Session.best_lap_time_text()` —— 顶部最快圈跳过它

表格里这类圈状态显示「数据异常」，诊断区写明原因
（如「第1圈 实际行驶 1339 m / 赛道 5241 m」）。

### 6.20 空态提示层会盖住按钮（2026-12-02 踩到）

`_empty_hint()` 原本用一个 `QLabel` 盖住**整个 widget**。实时页早期版本因此
把工具栏和仪表卡一起盖住了，「连接游戏」按钮看不见也点不到 ——
截图里只剩一行"未连接 —— 点「连接游戏」开始采集"的提示。

**解法**：`_empty_hint(widget, text, target=...)` 加 `target` 参数，
只覆盖指定控件。实时页传 `target=self.glw`（只盖绘图区）。
`_Overlay` 里用 `mapTo` 把 target 的位置换算到父控件坐标系。

### 6.21 实时保存没跟着数据分组走（2026-12-02 踩到）

数据目录按 `<赛道>_<车辆>/` 分组之后，**实时保存仍然写到 `data/` 根目录**，
新采的文件全堆在根下，下拉列表又乱回去。

**解法**：`ui/qt_live_panel.py` 加 `group_dir(static)`，规则与
`organize_data.py` 完全一致（赛道 + 去掉 `layout_` 前缀的布局 + 车辆）。
三处都要用它：
- 「保存数据」→ `group_dir(st) / live_<时间戳>.json`
- 「按圈自动存档」→ `group_dir(st) / laps/`
- 连接时恢复自动存档设置 → 同上

### 6.22 PyInstaller 打包的三个坑（2026-12-02 实际踩到）

**① 不能排除 `PySide6.QtOpenGL`**

为了减体积我把 QtOpenGL / QtOpenGLWidgets 加进了 `excludes`，结果打包版一启动就崩：

```
File "pyqtgraph\graphicsItems\PlotCurveItem.py", line 13, in <module>
File "pyqtgraph\Qt\OpenGLHelpers.py", line 13, in <module>
ModuleNotFoundError: No module named 'PySide6.QtOpenGL'
```

pyqtgraph 的 `PlotCurveItem` 会无条件 import `Qt.OpenGLHelpers`，跟用不用 3D 无关。
**排除后必须实测启动**，不能只看打包成功。

**② `turbo.csv` 是数据文件，必须显式收集**

pyqtgraph 的 colormap（`colors/maps/turbo.csv`）不是代码，PyInstaller 不会自动收。
漏掉的话 G-G 图和赛道俯视图的速度着色会在打包后抛 `FileNotFoundError`。
解法：`datas += collect_data_files("pyqtgraph")`。

**③ 打包后 `__file__` 指向 `_internal`，data/ 定位全错**

源码里用 `Path(__file__).parent.parent / "data"`，打包后变成
`_internal/data`，程序找不到任何遥测文件（界面显示「(data 目录下没有 json)」）。

解法：`core/session.py` 加了 `app_root()`，判断 `sys.frozen` 后改用
`Path(sys.executable).parent`。所有 `DATA_DIR` 都改为 `data_dir()`。

### 6.23 打包版自检不能靠模拟点击

想用 PostMessage 点 Tab 标签截图验证，实测点不动——窗口有 DPI 缩放，
按 1500 宽算的坐标对不上实际客户区。

改成给程序加 `--tab N --shot 路径` 启动参数（`ui/qt_mainwindow.py` 的 `main()`），
由程序自己切 Tab、自己 `grab()`、自己退出。确定性验证，不受 DPI 影响。

2026-12-03 又加了两个参数，配合上面的：

| 参数 | 用途 |
|---|---|
| `--tab N --shot 路径` | 切到第 N 页并截图 |
| `--focus 键 --shot 路径` | 切页后再触发单图聚焦（主曲线 `pedal/gear/ers/pwr`，轮胎 `0~5`，G-G `0/1`） |
| `--selftest` | 不启动界面，检查关键能力是否在，输出 `SELFTEST <名> OK\|FAIL` |

### 6.23b 改了源码必须重新打包 —— 而且冒烟测试查不出来

**2026-12-03 实际发生**：改完赛道地图和点击放大，直接跟用户说"已完成"，
但 `dist/AC遥测分析/AC遥测分析.exe` 还是 **12/2 23:38** 打的包，
源码改动是 **12/3 00:52**。用户打开 exe 看到的仍是旧行为。

**为什么没早发现**：`verify_exe.py` 只验证"窗口能出现、截图非纯色"，
**旧 exe 完全能通过**。冒烟测试测不出"功能有没有更新"。

**解法**：`app.py --selftest` + `verify_exe_features.py`。

```bash
python build_exe.py              # 先打包
python verify_exe_features.py    # 再验证"改动真的在 exe 里"
```

`--selftest` 检查的都是"源码有、忘了打包就没有"的东西：
- `core/ai_line.py` 能导入并解析出 monza 3750 点（旧 exe 没这模块）
- `TrackMap.road_mask()` 存在（修 bug 时新增的接口）
- `TrackPanel.chk_ai` 存在（新增的「AI 中心线」勾选框）
- `PlotPanel/TyrePanel/GGPanel` 都有 `set_focus`（点击放大）

**判据不能只看"能启动"**，要看**只有新代码才有的具体特征值**
（比如 `monza=3750` 这个数字，旧版本给不出来）。

顺带一个坑：打包版是 `console=False`，子进程 stdout 不是 UTF-8，
中文会乱码。`selftest()` 开头 `sys.stdout.reconfigure(encoding="utf-8")`。

### 6.24 `interp_at_progress()` 的 `x` 是 ncp 展开值，不是坐标

做赛道俯视的多圈对比时踩到：`interp_at_progress()` 返回的 `x` 是
**展开后的 ncp**（0..N），不是平面坐标 X。直接拿它画轨迹会得到一条直线。

要平面坐标必须自己按 ncp 配对插值：`ui/track_panel.py` 的 `_track_xy()`
把帧的 `(x, z)` 按展开后的 ncp 线性插到等距网格上。

### 6.25 AC 赛道地图可以当地图底图（2026-12-02 实现，2026-12-03 大幅修正）

**这是最大的发现**：AC 每个赛道目录下都有 `map.png` + `data/map.ini`。
60 个赛道里 **60 个有**（2026-12-03 重新统计，交接时写的 31 个是旧数）。

> ⚠ **2026-12-03 修正**：本节的原始描述有两处错误，下面是实测后的正确版本。
> ① 地图**不是**"白底黑线"，是**透明底 + 深色描边 + 白色路面填充**；
> ② 有地图的赛道是 **60/60**，不是 31/60。旧描述害得 `_is_white()`
> 只认深色线、把白色路面当背景丢掉，宽度测量偏窄 58%（见 6.28）。

**map.ini 的真实语义**（容易理解错，我试错三次）：

```ini
WIDTH=927.422      # 图片的【像素】宽度，不是世界范围
HEIGHT=1575.82     # 图片的【像素】高度
X_OFFSET=232.866   # 世界原点 x=0 到图片左边缘的距离（米）
Z_OFFSET=1297.7    # 世界原点 z=0 到图片上边缘的距离（米）
SCALE_FACTOR=1.4   # 【米/像素】，不是缩放倍率
MARGIN=20
MAX_SIZE=1600
DRAWING_SIZE=10    # 后三个只影响出图，与几何无关
```

**map.ini 只有这 8 个标量，不含任何赛道几何** —— 所以它推不出比
`map.png` 更细的底图，精度上限由像素网格决定（每像素 `SCALE_FACTOR` 米）。
2026-12-03 用 monza 的 `fast_lane.ai` 精确中心线重拟合 `SF/XO/ZO` 验证过：

| | score | SCALE_FACTOR | X_OFFSET | Z_OFFSET |
|---|---|---|---|---|
| 出厂值 | 0.000112 | 1.4000 | 232.866 | 1297.700 |
| 最优重拟合 | 0.000080 | 1.4000 | 232.670 | 1297.700 |

`SF` 完全不动、`XO` 只差 0.2 m（≈0.14 px）。**没有系统性配准误差可修**，
剩余残差全部来自光栅化。

全库 180 张地图的 `SCALE_FACTOR` 分布：**0.31 ~ 5.00，中位 1.00**
（最差 Pikes Peak 5 m/px，画不出弯道）。另有 **50/180 张地图的 `WIDTH`
声明值与实际像素宽不一致**（melbourne 声明 1521、实际 1253），ini 自身不自治。

换算：
```python
px = (x + X_OFFSET) / SCALE_FACTOR
py = (z + Z_OFFSET) / SCALE_FACTOR
```

**验证方法（不要靠肉眼看）**：算每个轨迹点到最近地图线像素的距离。

| 赛道 | 中位偏差 | 说明 |
|---|---|---|
| monza | 2.84 px (3.98 m) | 257/257 点在图内 |
| spa | 3.45 px (3.45 m) | 255/255 |
| melbourne | 3.64 px (3.64 m) | 253/253 |

同时穷举 8 种坐标变换（水平/垂直翻转、轴交换），**只有原始 (x,z) 可行**，
其余全部大幅出界 —— 所以**不需要翻转或旋转**。

### 6.26 三个渲染坑（地图底图相关，都实际踩到）

**① `pg.ImageItem(arr)` 把数组 axis0 当宽度**

我们拿到的数组是 `(height, width, 4)`，直接传进去宽高就反了 ——
地图被旋转 90° 且变形，与轨迹完全对不上。`setRect()` 也救不回来。

```python
# 错误：ImageItem 认为 w=1575, h=927
item = pg.ImageItem(arr)          # arr.shape = (1575, 927, 4)

# 正确：转置成 (width, height, 4)
arr_t = np.transpose(arr, (1, 0, 2)).copy()
item = pg.ImageItem(arr_t)
item.setRect(0, 0, w, h)
```

**② 纵横比必须锁，否则轨迹和地图都会被拉伸**

`setAspectLocked(True)` 会按**窗格**比例约束数据范围，而不是把数据塞进窗格。
monza 地图 927x1575（竖长）、面板横宽，锁定后 X 会扩到 2732 ——
这是**正确行为**，图像不变形只是左右留白。

顺序必须：`setAspectLocked(True)` → `setRange(..., disableAutoRange=True)`，
且**之后不能再调 autoRange**，否则范围被重置、比例失效。

验收方法：比较「数据跨度比」和「窗格宽高比」，两者应完全相等
（实测 monza 都是 1.409）。

**③ 地图线是深色不是白色**

原始 map.png 是**白底黑线**。按"RGB>200 判白"取像素会取到背景，
量出来的宽度全是线宽。正确判据是取深色且三通道接近的像素（排除彩色路缘石）。

### 6.27 多圈配色要够多、线宽要拉开

圣保罗 9 圈实测：
- 原 `LAP_COLORS` 只有 8 色，第 9 圈会回到第 1 色 → 扩到 16 色
- 线宽都差不多时，9 条线叠在弯心糊成一团 → 最快圈 3.2、其他 1.6
- QLabel 里的普通空格会被压缩，图例用 `&nbsp;&nbsp;` 分隔

### 6.28 地图边界测量偏窄 58% 的两个 bug（2026-12-03 修复）

用户问"map.ini 能否推出更高精度底图"，查证过程中发现**真正的精度问题是
测量代码的 bug，不是地图分辨率**。交接文档 6.25 把偏窄归因于"地图分辨率"
是错的。

**实测数据**（monza，用 `fast_lane.ai` 的精确中心线做法向剖面）：

| 判据 | 测得宽度 | 说明 |
|---|---|---|
| 旧 `_is_white()` 只认深色线 | **6.00 m** | 偏窄 58% |
| 亚像素加权质心 | 11.68 m | — |
| 正确判据（整条道路带） | **14.35 m** | 符合 monza 真值 12~15 m |

**根因两条**：

① **只认深色线**：`map.png` 是「深描边 + **白色路面填充** + 透明底」，
`max(r,g,b) < 120` 把白面判成背景丢掉了。扫描从"路面"直接跳到对面那条
描边，两侧都只量到半个路面。

② **3×3 邻域容错**：`_is_white()` 用 3×3 邻域兜底，等价于把边界向外扩
1 像素。monza 1.4 m/px 就是**每条边多算 1.4 m**，而且方向随机。

**修法**（`core/track_map.py`）：
- `road_mask()` 取 `alpha >= 128` 的全部不透明像素当道路带
- `boundary_distance()` 沿法向找**道路带外缘**（进入/离开），
  用 0.02 m 细步长插值出 0.5 覆盖率等值点做亚像素定位
- 抖动 std 从 0.76 m 降到 **0.26~0.36 m**（理论量化极限 ±0.70 m）

修后实测（`check_map_accuracy.py`，对照已知真值）：

| 赛道 | m/px | 中位宽 | std | 参考真值 | 判定 |
|---|---|---|---|---|---|
| monza | 1.40 | 14.04 m | 0.30 | 12~15 | OK |
| spa | 1.30 | 13.01 m | 0.36 | 10~15 | OK |
| imola | 1.20 | 12.01 m | 0.29 | 9~14 | OK |
| magione | 1.00 | 10.03 m | 0.33 | 8~12 | OK |

**精度上限仍受 map.png 约束**：宽度能修准，但每个边界点的**绝对位置**
仍有 ±`scale/2` 的不确定性（monza ±0.70 m）。要更高精度只能用 AI 线（6.29）。

### 6.29 AI 中心线是最高精度的赛道几何（2026-12-03 新增）

`ai/fast_lane.ai` 是 **float32 全精度世界坐标中心线**，没有栅格化、
没有配准误差。**60 个赛道里 59 个有**（只有 `drift` 没有）。

**二进制格式**（monza / spa / nordschleife 三份一致的实测反推）：

```
偏移 0:  int32  version      = 7
偏移 4:  int32  numPoints    = 3750
偏移 8:  （8 字节，全 0）
偏移 16: 点记录数组，每点 20 字节：
           +0   float32 x      世界坐标 x (m)
           +4   float32 y      世界坐标 y (m) —— 注意 y 是【高程】
           +8   float32 z      世界坐标 z (m)
          +12   float32 dist   沿线纵向弧长 (m)
          +16   int32   index  自增序号，与数组下标一致
```

**踩坑：`y` 是高程，平面图要用 `(x, z)`。** 这和 `Frame.x/y/z`
（`graphics.carCoordinates`）语义一致。

验证 `dist` 字段：与"逐点折线累计长度"的相关系数 **1.000000**，
中位差 3.18 m（单调偏移而非随机误差）→ 确认是纵向弧长。

实测质量：

| 赛道 | 点数 | 总长 | 点间距 | 官方长度 | 差 |
|---|---|---|---|---|---|
| monza | 3750 | 5753.3 m | 1.53 m | 5793 m | 0.7% |
| spa | 4470 | 6934.2 m | 1.54 m | 7004 m | 1.0% |
| melbourne | 5237 | 5235.2 m | 1.00 m | 5278 m | 0.8% |
| imola | 3166 | 4858.6 m | 1.53 m | 4909 m | 1.0% |

**布局目录名有两种写法**：`static.trackConfiguration` 实测既见过
`layout_gp_a` 也见过 `gp_a`，目录可能叫 `layout_gp_a`。`load_ai_line()`
两个方向都试，最后还兜底扫一层子目录（melbourne / ks_nurburgring 的
AI 线只在布局子目录里）。

**限制**：它**只是一条中心线，不含赛道宽度**。要真两侧边界只能解析
`kn5` 路面 mesh（monza.kn5 有 316 MB，`sc_6969` v6 格式，本模块不做）。

自检：`check_map_accuracy.py`（A）、`check_map_and_ai.py`（A+B）。

### 6.30 底图铺好了却"看不见"的三层原因（2026-12-03 排查记录）

地图底图接入后截图里看不到赛道，排查出三层，**都不是底图没画**：

① **`setRange(disableAutoRange=True)` 只管一次调用**
后续 `addItem`（散点/文字）照样触发重算，视图扩展到轨迹范围，
底图只占一角。必须**额外** `enableAutoRange(enable=False)`
（这是 6.12④ 的同一个坑，在 track_panel 里又踩了一次）。

② **散点尺寸盖住了 1~2 px 的边线**
单圈模式用 24 档速度散点铺满赛道，尺寸 6.0 时把底图上相邻的两条
1~2 px 边线整条盖住。有底图时必须缩到 3.4 并降到 alpha 200。

③ **1.4 m/px 下赛道真的只有 6 px 宽**
monza 道路在垂直于赛道方向只有 6 个像素。即使看得见，也只是两条
挨在一起的细线 —— 这不是 bug，是 `map.png` 的分辨率上限。
`map_to_qimage()` 已做处理：路面填充用 `is_pave & ~thick`
（膨胀后的边线不覆盖路面），保证两条边线之间留出真实宽度。

**教训**：验证底图是否渲染，不要靠肉眼看截图。正确做法是查
`ImageItem.boundingRect()` + `pi.getViewBox().viewRange()` +
`it.image.shape`，再看 `np.unique(it.image)` 里的颜色数。

### 6.31 点击曲线放大单图的四个坑（2026-12-03 实现时踩到）

**① `ev.double` 是方法，不是属性**（最坑的一个）

pyqtgraph 0.14 的 `MouseClickEvent.double` 是个**方法**。写成
`getattr(ev, "double", False)` 拿到的是绑定方法对象，**永远为真**，
于是所有点击都在第一行被当成双击丢掉：

```python
# 错误：永远 return，点击完全没反应
if getattr(ev, "double", False):
    return

# 正确：必须调用
d = getattr(ev, "double", False)
if (d() if callable(d) else d):
    return
```

排查难点：`sigMouseClicked` 明明收到了事件、`_on_click` 也确实进来了、
`set_focus()` 单独调也完全正常 —— 只有走真实点击才失效。
**所以自检必须包含真实点击路径（`QTest.mouseClick`），
只测 `set_focus()` 是测不出这个 bug 的。**
正确的事件目标也不是 `glw` 本身，而是 `glw.scene().views()[0].viewport()`。

**② 隐藏 PlotItem 后行高残留 50 px**

只 `setVisible(False)` 时，QGraphicsGridLayout 会给隐藏项保留一个最小行高
（实测 50.5 px），放大后底下仍留一条空白。必须同时：

```python
lay.setRowMaximumHeight(i, 0)      # 关键
lay.setRowStretchFactor(i, 0)
```

| 做法 | 聚焦图高度 | 其它行残留 |
|---|---|---|
| 只 setVisible(False) | 141 | 141（没变） |
| + stretch=0 | 266 | 50.5 |
| **+ setRowMaximumHeight(0)** | **416** | **0.5** |

**③ 列宽在循环里被反复覆盖**

轮胎是 2 列布局。`for i, box in enumerate(boxes)` 里按 `i` 设
`setColumnMaximumWidth`，同一列的第二张图（隐藏）会把该列又设回 0，
结果聚焦的那张宽度只剩 8~60 px，曲线全挤在左边。列是**共享**的，
必须在循环外按列一次性设。

**④ G-G 图的参考圆环被散点盖住**

散点和圆环默认都是 `z=0`，散点后加到 scene 就在顶层，圆环整条被盖住 ——
表现为"参考圆环消失了"。给圆环 `z=10` 即可。顺带修了两个相关问题：
- 圆环原来只画到 3.0g，`lim > 3`（撞车/路肩数据常见）时外圈没有参考环
  → 改成按 0.5g 递增一直画到 `lim`
- `_refit_gg()` 里**不能调 `vb.boundingRect()`**：会触发
  sizeHint → axis.boundingRect → linkedView.boundingRect 递归，
  栈溢出刷屏 `Internal C++ object (ViewBox) already deleted`。
  也**不能自己按控件尺寸算 ratio 扩 X**：`setAspectLocked(True)`
  本身就会扩，手算等于扩两次（实测 X 从 ±3 扩到 ±10）。
  正确做法就是先设 ±lim，再锁纵横比，让 pyqtgraph 自己算。

**自检补充两条判据**（`check_focus_zoom.py`）：
- 布局变更后要 `processEvents` 足够多次（实测 25 次不够、60 次才稳），
  否则量到的是中间态
- 量高度前要**重新取 `self._boxes[key]`**：`set_focus` 会触发 `draw()`，
  而 `draw()` 里的 `_build_axes()` 会重建所有 `_PlotBox` 对象，
  拿旧引用量到的是已脱离布局的旧 ViewBox（停在旧值）

### 6.32 四联图横轴对不齐：有右轴的行窄 52 px（2026-12-03 修复）

用户截图指出四条曲线的 X 轴刻度互相错开，纵向没法对照同一时刻。

**实测原因**：有右轴的行（挡位/速度、ERS 功率）右边界向内缩：

| 行 | 左 px | 右 px | 宽 px | 右轴 |
|---|---|---|---|---|
| pedal | 56.0 | 1059.0 | 1003.0 | 无 |
| gear | 56.0 | 1006.0 | **950.0** | 有 |
| ers | 56.0 | 1059.0 | 1003.0 | 无 |
| pwr | 56.0 | 1007.0 | **951.0** | 有 |

差 52~53 px，正好是右轴宽度（`_RightAxis` 里 `ax.setWidth(52)`）。
右轴占掉了 PlotItem 的右侧空间，ViewBox 就窄了。

**修法**：**所有行都挂一个右轴**，没数据的行把刻度值和轴线隐藏，
只留 52 px 的占位：

```python
for key in ("pedal", "ers"):
    b.pi.showAxis("right")
    ax = b.pi.getAxis("right")
    ax.setWidth(52)              # 与 _RightAxis 一致
    ax.setStyle(showValues=False)  # 不画刻度值
    ax.setPen(pg.mkPen(None))      # 不画轴线
    ax.setTextPen(pg.mkPen(None))
```

修后四行宽度 **1051/1051/1051/1051，极差 0.0 px**，X 范围完全相同。

> 备选方案是给无右轴的行 `setContentsMargins(0,0,52,0)`，实测也能到 0 px，
> 但要硬编码同一个宽度常量，不如"都挂右轴"自洽（宽度自动跟着 `_RightAxis` 走）。

**注意**：光"隐藏刻度"不会让右轴不占宽度（实测隐藏后仍占 52 px）——
这正好是我们要的效果，别以为是 bug 去修掉。

### 6.33 缩放限制 1x~10x 用 setLimits，不要自己拦 wheelEvent

需求：X 轴最小 1x（完整一圈）、最大 10x（放大到全宽 1/10）。

**别自己拦 `wheelEvent`**。pyqtgraph 的 `ViewBox.setLimits` 原生支持，
滚轮和拖拽都会自动被夹住：

```python
span = hi - lo
vb.setLimits(xMin=lo, xMax=hi,
             minXRange=span / 10.0,   # 放大 10x 时的可见宽度
             maxXRange=span / 1.0)    # 1x 时的可见宽度
```

实测结果（圣保罗第 2 圈，全宽 74.502 s）：

| 请求 | 实际跨度 | 实际倍数 |
|---|---|---|
| 1x | 74.502 | 1.00x |
| 5x | 14.900 | 5.00x |
| 12x | 7.450 | **10.00x**（夹住）|
| 30x | 7.450 | **10.00x**（夹住）|
| 0.3x | 74.502 | **1.00x**（夹住）|

真实滚轮 40 格 → 10.00x，反向 80 格 → 1.00x。

**两个要点**：
① 四行 XLink 到 pedal，只需给 pedal 设 limits，缩放会自动同步到其余三行
② 每次 `draw()` 都要重设（重建 axes 会丢 limits），放在 `freeze_x` 之后

### 6.34 只设 autoRange=False 挡不住 Y 轴缩放（2026-12-03 修复）

**症状**：用户截图里 Y 轴出现 `150000`、`-5000`、`-15000` 这种鬼量程，
曲线被压成一条平线。

**根因**：`autoRange=False` 只关闭「自动重算范围」，**手动缩放照样有效**。
pyqtgraph 的 `ViewBox.state['mouseEnabled']` 默认是 `[True, True]`，
滚轮两轴一起缩，Shift+滚轮专缩 Y —— 用户一滚就把 Y 拉飞了。

```python
# 不够：只挡自动缩放
target.enableAutoRange(axis=pg.ViewBox.YAxis, enable=False)

# 必须加：禁掉 Y 的鼠标缩放
target.setMouseEnabled(x=True, y=False)
```

**覆盖面**（逐处加）：
| 位置 | 做法 |
|---|---|
| `_PlotBox.freeze_y()` | 设范围 + 关 autoRange + `setMouseEnabled(x=True,y=False)` |
| `_PlotBox.limit_zoom()` | 顺带设 `setMouseEnabled(x=True,y=False)` |
| 新增 `_PlotBox.lock_y()` | Y 范围已由别处算好时，只锁交互 |
| G-G 主图 `_refit_gg()` | 双向全锁 `setMouseEnabled(x=False,y=False)`（锁了纵横比） |
| G-G 时序图 | `x=True, y=False` |

**实测**（`check_y_lock_sector.py`）：四行 + 两个右轴的
`mouseEnabled` 全部是 `[True, False]`，Shift+滚轮 10 次后 Y 范围
**一点都没变**（`[-3.0, 108.0]` → `[-3.0, 108.0]`）。

### 6.35 sector 条要跟随 X 缩放（2026-12-03 新增）

**问题**：放大曲线后，下方 S1/S2/S3 分段条还停在全圈视图，
段边界和曲线上的时间对不上。

**做法**：`SectorBar` 增加"当前可见窗口"概念：

```python
sb.set_view_range(xlo, xhi, total_lo, total_hi)
# 全局比例 frac → 数据坐标 val = total_lo + frac*(total_hi-total_lo)
# → 窗口内像素 x = x0 + (val - xlo)/(xhi - xlo) * w
```

三处接线：
1. `_build_axes()` 里把 `pedal.vb.sigRangeChanged` 连到 `_on_x_range_changed`
   （只连 pedal，其余三行 XLink 到它，范围一定同步）
2. `_update_sectors()` 末尾调 `_sync_sector_range()`
3. `_sync_sector_range()` 从 `vb.state['limits']['xLimits']` 取**数据完整范围**
   作为 `total`（不是当前可见范围），这样放大后比例换算才有参照

**放大时需要额外处理**：边缘段会超出窗口，要 `max(x0, pa)` / `min(x1, pb)`
裁掉；段太窄（< 46 px）时省略段名，避免文字挤成一坨。

**实测**：S1 段像素宽度 1x = 332.8、4x = 1331.3，**比值精确 4.00**。

### 6.36 25 段 mini sector（2026-12-03 新增）

**需求**：S1/S2/S3 太粗（一圈只有 3 个反馈点），按赛道长度比例细分成
25 段，放在原 sector 条上方，颜色同 S1/S2/S3，仅在有 ≥2 有效圈时生效。

**① 按长度分，不按时间分**

25 段按各 sector 的**长度占比**分配（用最大余数法保证和精确等于 25）：

| 赛道 | sector 占比 | 原始分配 | 取整 |
|---|---|---|---|
| monza | 36.82 / 30.56 / 32.62% | 9.21 / 7.64 / 8.15 | **9 / 8 / 8** |
| 圣保罗 | 32.0 / 32.0 / 36.0% | 8.0 / 8.0 / 9.0 | 8 / 8 / 9 |

按长度分的好处：每段的**物理位置**在所有圈、所有会话里完全一致，
快圈和慢圈的第 7 段指的是同一段路，用时才有可比性。
按时间分的话慢圈每段都变长，第 7 段的位置就漂了。

长度占比的来源：sector 切换点的 `ncp` 就是累计里程比例
（2026-12-03 用 `distanceTraveled` 交叉验证：monza 差 0~1 m，
墨尔本差 2~6 m）。

**② 时间轴不能用 ncp 换算（重要）**

`MiniSectorBar` 原来把 ncp 按"ncp × 圈速"线性换成时间，这是**错的**：

| ncp | 真实时刻 | 线性假设 | 差 |
|---|---|---|---|
| 0.25 | 16.588 s | 17.416 s | -0.83 s |
| 0.50 | 31.983 s | 34.832 s | **-2.85 s（-4.1%）** |
| 0.75 | 56.226 s | 52.249 s | **+3.98 s（+5.7%）** |

弯道慢、直道快，时间与赛道进度严重非线性。**时间轴直接用每段的
`t_lo/t_hi`（由 ncp 在帧序列里插值算出），进度轴才用 ncp。**

**③ 老存档必须回退，否则多数场景不显示**

实测本项目里**所有 ≥2 有效圈的数据都是老存档**（`sector` 字段全 0）：

| 数据 | 有效圈 | sector 字段 |
|---|---|---|
| 圣保罗 live_220923 | **9** | 全 0 → 无 |
| 墨尔本 rb16b live_235803 | **4** | 全 0 → 无 |
| Spa live_234658 | **4** | 全 0 → 无 |
| monza_raw / melbourne sf70h | 1 | 有 |
| 纽北 pit_brake_raw | 2 | 有 |

`core/mini_sector.sector_bounds()` 做了回退：没有真实 sector 字段时
按 `_SECTOR_BOUNDS` 的实测 ncp 边界估算（同 6.16 的做法）。
不回退的话，mini sector 在最典型的"多圈回放"场景里根本不出现。

**④ 只有 1 圈时隐藏，但 solo 单圈仍显示**

生效条件是**会话里有 ≥2 个有效圈**，不是"当前显示几圈"。
所以 solo 到单圈时 mini 条仍在（还有别的圈可比），
这符合"对照"的语义。`_apply_focus()` 里要同时判断聚焦态和圈数，
不能简单写 `setVisible(f is None)` —— 会把圈数条件推翻。

**⑤ 自检踩的坑：`interlagos` 会匹配到单圈存档**

数据目录里既有整段采集 `live_<时间戳>.json`（9 圈），
也有单圈存档 `live_..._lap01_045.549s.json`（1 圈）。
自检里只按 `interlagos` 匹配会选中后者 → 1 圈 → mini 条隐藏 →
误报"功能坏了"（实际踩到过）。必须 `exclude="_lap"`。

**实测**：25 段用时之和 = 圈速（差 0.0000 s）；基准圈全绿 25/25；
慢圈（圣保罗第 2 圈 73.401s）紫 9 / 黄 16，合计 +3.736 s，
与圈速差 73.401-69.665=3.736 s 完全一致。

**⑥ 进度轴下 ncp 必须 ×100（2026-12-03 修复）**

`MiniSectorBar._bounds()` 在进度轴返回 `ncp_lo/ncp_hi`（0..1），
但进度轴的 X 坐标单位是 **0..100（百分比）**，`_vis` 也是 0..100。
漏了 ×100 的结果：所有段挤在左端 1% 宽度里 —— 实测绘图区
51~1165 px（宽 1114），25 段全挤在 **51~62 px**。

修后覆盖率 100%，段宽 41.3~46.4 px 均匀铺开。
`sector_bar` 没这个问题（它的 `_to_x(frac)` 内部走
`t0 + frac*(t1-t0)`，进度轴下 t1=100 自动处理了）。

**⑧ 两条 bar 的对齐目标随 X 轴模式变化（2026-12-03 修复）**

用户要求："进度模式下与图表左右对齐，圈内时间下与曲线左右对齐"。

一度以为两个说法是一回事，实测才发现不同：

| 模式 | X 轴设成 | 曲线右端 | bar 应画到 |
|---|---|---|---|
| 赛道进度 | 0~100 | 100（铺满） | 绘图区右边界 |
| 圈内时间 | 0~**最长圈**74.5s | **当前圈**69.7s | 69.7s 处（不是 74.5s） |

时间轴下 X 轴按最长圈留了余量，曲线在 69.7s 就结束、右边是空白。
bar 若仍铺到 X 轴尽头，末段会比曲线**多出 68.2 px**。

修法（`_sync_sector_range`）：把传给 bar 的"数据完整范围"终点收窄到
**当前圈圈速**（进度轴用 100）。`MiniSectorBar._map()` 里
`val` 与 `_vis` 都是当前轴坐标，直接线性映射，**不要**拿 `_fullhi`
参与除法 —— 那样 2x 会算出 `x0+2w`、10x 算出 `x0+10w`（实测 9889 px
飞出控件）。

**⑨ 切换 X 轴模式后 bar 偏移 11/52 px（2026-12-03 修复）**

`draw()` 里调 `_sync_sector_bar()` 时 `glw` 布局还没结算完
（PlotItem 刚重建、Y 轴标签宽度刚变），读到的 ViewBox 位置是旧值。
首次绘制有 `eventFilter` 的 Resize 补偿，但**切模式只触发重绘、
没有 Resize 事件**，于是偏移一直不恢复。

修法：`draw()` 末尾加
```python
QTimer.singleShot(0, self._sync_sector_bar)
QTimer.singleShot(0, self._sync_sector_range)
```
把对齐推到本轮事件处理之后，此时布局已稳。

**⑩ 缩放倍数的基准是 X 轴跨度，不是当前圈圈速**

`check_y_lock_sector.py` 曾用 `_total`（69.66s）当分母算期望值，
而 X 轴实际跨度是 74.5s，导致 10x 期望算成 6.97（实际 7.45）误报。
X 轴的 `minXRange` 还会夹住过小的请求，判断时要
`want = max(full/factor, minXRange)`。

**⑦ 格子圆角**

两处都用 `drawRoundedRect`：

| 控件 | 格子高 | 半径 |
|---|---|---|
| `MiniSectorBar` | 14 px | `CORNER_R = 4.0` |
| `SectorBar` | 22 px | `CORNER_R = 5.0` |

半径必须取 `min(CORNER_R, 段宽/2 - 0.5, 格子高/2)`：段变窄时自动收小，
否则圆角会吃掉整个格子，窄段看起来像一条虚化细线
（10x 放大时靠边段只有几像素宽）。


---

## 7. 已验证 / 未验证

### 已高置信验证（约 118 个字段）

7 轮实车采集，交叉验证过：

- 速度、运动学、姿态
- 轮胎（四轮 11 组：温度/压力/磨损/滑移/载荷/外倾/悬挂）
- 计时与圈速
- 赛道字段（长度 0.11% 自洽度）
- 环境与天气（雨天验证）
- 电控（ERS/DRS/KERS）
- 可调参数（brakeBias 步长 0.005、engineBrake 0~12）
- 进站状态（isInPit / isInPitLane 父子关系）
- 正赛专属（flag 6 种状态、penaltyTime 累加+倒计时）

### 分段时间实测（2026-12-02 接入 S1/S2/S3）

`currentSectorIndex` / `lastSectorTime` / `sectorCount` 三个字段全部验证。
四条赛道 `sectorCount` 都是 3，切换点 ncp 在同赛道内每圈完全一致：

| 赛道 | S1→S2 | S2→S3 | 数据源 |
|---|---|---|---|
| monza | 0.3682 | 0.6738 | monza_raw |
| 纽北 GP | 0.2863 | 0.6452 | race / pit_brake / sf26_nurburgring（三份一致）|
| 墨尔本 | 0.3147 | 0.5582 | sf70h_raw |

自洽性：干净圈三段之和与圈速差 **0.000~0.011 s**（monza 第2圈
31.662+27.512+26.253=85.427 vs 85.366）。进站圈不等是正常的（见 6.15 ④）。
校验脚本 `check_sectors.py`。

### flag 全状态实测（2026-12-02 补测）

一场墨尔本 4 圈正赛，10 Hz 轮询 `graphics.flag`，捕获到 4 种状态：

| flag | 名称 | 触发场景 | 实测细节 |
|---|---|---|---|
| 0 | NO_FLAG | 常态 | 发车格、正常行驶 |
| 2 | YELLOW | 赛中短暂黄旗 | 持续约 0.6 s，10 Hz 采样能抓到 |
| 5 | **CHECKERED** | 冲线瞬间 | ncp=0.9982、车速 0.7 km/h 时置位，**26.7 s 后**才归零（车停住后仍在） |
| 6 | **PENALTY** | 切弯/超界 | 与 `penaltyTime=10.0` 同时出现；4.1 s 后 flag 归零但罚时继续倒计 |

结论：`graphics.flag` 偏移 **+268** 正确，取值与 `AC_FLAG_TYPE` 枚举一致，
`FLAG_NAMES` 映射无需修改。原始记录见 `probes/flag_probe.jsonl`，
结论汇总见 `probes/flag_probe_result.json`，采集脚本 `record_flag.py`。

> 探查产物放 `probes/` 而不是 `data/` —— `data/*.json` 会被回放模式当遥测载入，
> 放错位置会让下拉菜单出现无法解析的条目（已踩过）。

**注意 `PENALTY(6)` 是独立状态，不是 `BLACK(3)`** —— 罚时并不走黑旗。

### 未验证 / 已知不可用

| 项 | 状态 |
|---|---|
| `flag` = BLUE(1) / BLACK(3) / WHITE(4) | 仍未测到（需要蓝旗被套圈、黑旗被罚下、白旗最后一圈） |
| `mandatoryPitDone` | 未测（用户明确要求不测强制进站） |
| `mz` / `fx` / `fy` | 本版本恒 0，无数据 |
| `sessionTimeLeft` | **圈数制正赛下是未初始化内存**，值为 1e5 级垃圾数，不可用 |
| `brakeTemp` | rb16b 有值（500~670℃），f2004 恒 10.0（该车不写） |
| CSP 扩展共享内存 | 探测 19 个候选名，**只有三块标准内存**，无 `acpmf_extra` |

### 车辆与赛道边界的相对位置（2026-12-02 探查）

**结论：能算出车在哪儿、朝哪儿，算不出距边界多少米。**

遥测里确实有、且质量很好（`core/structures.py` 已解析，但未进 `Frame`）：

| 字段 | 偏移 | 实测质量 |
|---|---|---|
| `tyreContactPoint` | physics +420，四轮 ×12B | **100% 帧有效**（7200/7200） |
| `tyreContactNormal` | physics +468 | 有效，法向≈(0,1,0) 说明在水平路面 |
| `tyreContactHeading` | physics +516 | 有效 |

实测能算出的量（monza / 纽北各验证一次）：
- 轮距 **1.50~1.66 m**、轴距 **3.40~3.58 m** —— 与 F1 真实尺寸吻合
- 四轮接地点中心与 `carCoordinates` 相差 < 0.7 m
- 车身偏航角 = 前后接地点连线方向

遥测里**没有**的：赛道左右边界坐标、路缘石位置、白线、赛道宽度字段。
`surfaceGrip` 只是抓地系数，`wheelSlip` 是滑移率 —— 都不含位置信息。

**折中方案**：多圈轨迹的横向散布可近似赛道宽度（`estimate_boundary.py`）。

| 赛道 | 圈数 | 估计宽度 | 参考值 |
|---|---|---|---|
| spa | 6 | **12.3 m** | F1 赛道 12~15 m ✓ |
| monza | 3 | **10.6 m** | 偏窄（含出场圈）|
| 纽北 GP | 4 | 27.6 m | 偏大（含进站圈）|

**算法要点**：必须先把点投影到**法向**再统计。第一版直接算点到质心距离，
把沿赛道方向的位移也算进去了（每 1% ncp 的箱沿赛道有几十米长），
估出 50~67 m 的离谱值；改成先求切向再求法向才得到合理的 12.3 m。

局限：这是「车手实际走过的范围」，不是真实路缘石。跑得越保守估得越窄，
弯心最准、直道最不准。

**要拿到真实边界**只能：① 解析 AC 赛道模型 `.kn5` 的路面 mesh；
② 读 AI 线的 lateral offset（`ai/fast_lane.ai`）。两者都在遥测范围外。

### 圣保罗 9 圈实测（2026-12-02，`vhe_interlagos_f1_2025` / `f1_2020_w11`）

数据：`data/vhe_interlagos_f1_2025_f1_2020_w11/`，1 个整段采集 + 10 个单圈存档。

**圈速进步曲线**（9 个有效圈全部通过完整性校验）：

| 圈 | 圈速 | S1 | S2 | S3 |
|---|---|---|---|---|
| 2 | 73.401 | 23.697 | 29.388 | 20.315 |
| 5 | 71.002 | 21.422 | 28.890 | 20.690 |
| **10** | **69.665** | 22.042 | 27.783 | 19.840 |

第 1 圈（出场圈，只跑 2086/4225 m）和第 11 圈（中断）被完整性校验正确拦下。

**走线差异**（以第 10 圈为基准，`ui/track_panel.py` 差异模式）：

| 圈 | 平均偏离 | 最大偏离位置 |
|---|---|---|
| 2 | 2.40 m | 11.9 m @ ncp 7% |
| 4 | 2.50 m | 11.5 m @ ncp 7% |
| 5 | 2.08 m | 10.4 m @ ncp 15% |
| 7 | 1.71 m | 7.8 m @ ncp 15% |

最大偏离集中在 **ncp 7% 和 15%**（发车直道和第一个弯），符合"直道末端刹车点
差异最大"的常识。

**横向摆动范围**（每个 ncp 位置车手实际走过的法向跨度）：
P50 = 6.00 m，P90 = 11.42 m，max = 17.51 m。
最宽在 ncp 6~7%（发车直道 17.5 m），最窄在 ncp 71~72%（Senna S 弯 1.72 m）。

**重要限制**：这批数据是 **parsed 格式**（实时保存），`physics_hex` 为空，
`tyreContactPoint` 拿不到。做精确车身姿态分析需要在游戏里用 raw 格式重新采集。

---

## 8. 下一步可做

按价值排序（2026-12-02 核对过一次状态）：

1. ~~**迁移到 PySide6**~~ —— **已完成**。实测快 10.8 倍，tkinter 版已删除。
2. ~~**补测 CHECKERED 旗**~~ —— **已完成**。见第 7 节 flag 实测表。
3. ~~**整理 data 目录**~~ —— **已完成**。已按 `<赛道>_<车辆>/` 分组，
   脚本 `organize_data.py`。见第 4 节的目录结构。
4. ~~**导出功能**~~ —— **已完成**（2026-12-02）。
   顶部「导出 ▾」菜单：当前面板 PNG / 整窗口 PNG / 选中圈逐帧 CSV /
   圈摘要 CSV / 全导。输出到 `exports/<赛道>_<车辆>/<时间戳>_*`。
   实现见 `core/export.py`。
5. **实时页加 G-G 小图** —— 现在实时页只有三联曲线（油门刹车 / 挡位速度 /
   电量功率）。**未做**，`ui/qt_live_panel.py` 里没有任何 accG 相关代码。
6. ~~**多圈对比增强：差值视图**~~ —— **已完成**（2026-12-02）。
   新增「差值」Tab（`ui/delta_panel.py`）：上图画时间差（同一赛道进度点
   累计多用/少用多少秒），下图画速度差。参照圈取本次最快有效圈。
   注意对齐必须按 ncp，按时间对齐会把同一弯道错开。

### 其他可做（不在原清单里）

7. **`flag` 剩余三种状态** —— BLUE(1) / BLACK(3) / WHITE(4) 仍未实测，
   见第 7 节的未验证表。要触发分别需要：被套圈、被罚下、最后一圈。
8. **`mandatoryPitDone`** —— 未测。之前明确要求不测强制进站。
9. ~~**实时页接历史记录**~~ —— **已完成**（2026-12-02）。
   实时页「对比最快圈」现在优先用跨会话历史最快（`_best_ref()`），
   历史圈不在这份数据里时退回本次会话最快，并在提示里说明来源。
10. **单圈存档的完整性标记** —— 保存时就把 `integrity()` 的结果写进
    `meta`，而不是回放时才现算。见下面的坑。
11. **`integrity()` 依赖 `track_length`** —— 不传赛道长度时只剩 ncp 覆盖率
    一条判据，**拦不住瞬移假圈**。实测那份 40.376s 的假圈 ncp 覆盖率是
    99.97%（0 跳到 0.8892 再跑完剩余部分），只有"实际行驶里程"判据能识破。
    调用方必须传 `session.track_length`；`core/live.py` 的 `_save_lap()`
    目前拿不到这个值，所以存档里的 `meta.valid` 仍是原始值，靠回放时
    重新校验来兜底。
12. ~~**AC 赛道地图做底图**~~ —— **已完成**（2026-12-02，2026-12-03 修正）。
    见 6.25 / 6.26 / 6.30。`ui/track_panel.py` 已接入，**60/60 个赛道有地图**
    （交接时写的 31/60 是旧数，重查后是 60/60）。
13. ~~**距离赛道边界多少米**~~ —— **已完成**（2026-12-02，2026-12-03 修 bug）。
    `TrackMap.boundary_distance()` 沿法向扫描道路带外缘。
    赛道俯视页勾选「显示边界距离」即可看到着色与统计。
    **2026-12-03 修正**：原先"偏窄约 30%（monza 测出 6.2 m）"的归因是错的，
    真因是测量判据的两个 bug（见 6.28），不是地图分辨率。
    修后 monza 测得 **14.04 m**（真值 12~15 m），四赛道全部通过。
    剩余精度上限是 ±`scale/2`（monza ±0.70 m）。
14. ~~**用 map.ini 推更高精度底图**~~ —— **已查证：做不到**（2026-12-03）。
    `map.ini` 只有 8 个标量、不含几何，重拟合后 SF 完全不变。
    替代方案是 `core/ai_line.py`（AI 中心线，float32 全精度），已完成，见 6.29。
15. **解析 kn5 路面 mesh 拿真两侧边界** —— **未做**。
    这是唯一能同时给出「真边界坐标 + 真赛道宽度」的源，
    但要写 `sc_6969` v6 解析器，单文件 316 MB（monza.kn5）。
    目前边界靠 `map.png`，中心线靠 AI 线，两者拼起来够用。

---

## 9. 关键决策记录

| 决策 | 原因 |
|---|---|
| 首版用 tkinter 而非 Qt | 当时 PySide6 下载停滞装不上 |
| 迁移到 PySide6 | 性能快 10.8 倍 |
| **删除 tkinter 版** | 迁移验证通过后不再维护双实现，避免同一 bug 修两遍 |
| 纯数据函数抽到 `ui/common.py` | 与 UI 解耦，便于测试和复用 |
| 填充用原生 `fillLevel` 而非 `FillBetweenItem` | 后者 2 ms/条，实时页会被拖垮 |
| 保存 parsed 值而非原始字节 | 实时模式无法回溯当时的原始内存 |
| 存档交给 GUI 线程写 | 采样线程写盘会丢帧 |
| 圈次用 ncp+坐标双判据 | ncp 有假回绕 |
| 对比模式用圈内时间对齐 | 绝对时间下两圈错开一个圈速，没法比 |
| 功率轴用 P95 定界 | MOD 车假峰值会撑爆量程 |
| Y 轴范围一律 freeze 而非 autoRange | pyqtgraph 的 autoRange 会把手设范围改掉 |
| 分段用 `lastSectorTime` 而非自己积分 | 游戏用内部高精度计时，比 30Hz 采样准 1~30 ms |
| 分段做「用时 <= 实际经过时间」校验 | 否则上一圈的残留值会冒充本圈分段 |
| 历史记录按「赛道+车辆」分别存 | 不同车的最快圈不可比，混在一起记录就失去意义 |
| 记录文件放 `records/` 而非 `data/` | `data/*.json` 会被回放模式当遥测载入 |
| 维修区圈不参与记录评比 | 进站圈必然更慢，且会把「未刷新」全染蓝 |
| 圈号/状态列不跟着成绩染色 | 整行同色会看不清哪个数字才是最快的 |
| 边界判据用「整条道路带」而非深色线 | map.png 有白色路面填充，只认深线会丢掉一半宽度 |
| 边界测量加亚像素插值 | 像素级定位抖动 0.76 m，亚像素 0.26 m |
| AI 中心线用 `(x, z)` 不用 `(x, y)` | AC 的 y 是高程，平面图必须用 x/z |
| AI 线布局名两个方向都试 | `trackConfiguration` 有时带 `layout_` 前缀有时不带 |
| 底图看不见先查 autoRange 和散点尺寸 | 底图没画是假象，两层都是覆盖问题（见 6.30） |
| 点图放大用「隐藏其它 PlotItem + 行高设 0」 | 只 setVisible 会残留 50px 空白（见 6.31②） |
| 判断双击必须调用 `ev.double()` | 它是方法不是属性，`getattr` 永远为真（见 6.31①） |
| 自检必须含真实鼠标点击 | 直接调 set_focus 测不出事件处理的 bug |

---

## 10. 联系上下文

这个项目的前置工作是一次**遥测接口探查**，7 轮实车采集验证了 AC 共享内存的全部可用字段。
探查产物是一次独立的遥测接口探查（`ac_telemetry.py` + 5 份原始 json），
可以认为它是本项目的"数据字典"来源。

如果对某个字段的语义有疑问，先查那里的实测记录，再动手改代码。
