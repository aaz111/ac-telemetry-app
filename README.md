# AC 遥测分析

Assetto Corsa 共享内存遥测的离线分析与可视化工具。


## 快速开始

```bash
git clone <this-repo>
cd ac-telemetry-app
pip install PySide6 pyqtgraph numpy
python app.py
```

### 你需要准备的两样东西

**1. 遥测数据**（必需）

仓库**不含任何驾驶数据**。程序从 `data/` 读 json，你需要自己采集或放入：

```
data/<赛道>_<车辆>/xxx_raw.json        # 整段采集
data/<赛道>_<车辆>/laps/*.json         # 单圈存档
```

没有数据时程序能启动，只是下拉列表为空。用「● 实时」页接上游戏采集即可生成。

**2. Assetto Corsa 安装**（可选）

只有两个功能需要它，其余功能不受影响：
- 赛道俯视页的**地图底图**（读 `content/tracks/*/map.png`）
- **AI 中心线**叠加（读 `ai/fast_lane.ai`）

程序会自动探测常见 Steam 安装位置。装在别处的话设环境变量：

```bash
set AC_ROOT=D:\Games\assettocorsa      # Windows
export AC_ROOT=/path/to/assettocorsa    # Linux/Wine
```

探测不到时这两个功能自动禁用，不会报错。

### 数据与隐私

`.gitignore` 排除了 `data/`、`records/`、`exports/`、`shots/`、`probes/` ——
这些目录一旦产生都含**个人驾驶记录**（圈速、时间戳、赛道与车型）。
如果你要提交自己的数据，请先确认不介意公开。


## 当前状态：回放 + 实时

**界面**：iOS 风格 —— 纯色分层卡片、大圆角、分段控件页签、胶囊开关，
**深色 / 浅色两套主题**，右上角按钮三态循环切换（浅色 → 深色 → 跟随系统），
选择会记住（存 `records/ui_state.json`）。
数据文件下拉**最多显示 15 条**，超出用滚动。

**回放模式**（读已保存的 json，不依赖游戏运行）：

- 自动识别**赛道**与**车辆**信息（名称、长度、圈数、DRS/ERS 能力）
- 圈次自动分割，可单选/多选/全选，多圈叠加对比
- **圈次表格带 S1/S2/S3 分段时间**，并按成绩四色标记：
  | 颜色 | 含义 |
  |---|---|
  | 紫 | 刷新**历史最快**（跨会话记录，存 `records/records.json`）|
  | 绿 | 本次会话最快，但没刷新历史 |
  | 黄 | 未刷新最快 |
  | 蓝 | 维修区圈（不参与记录评比）|
  没跑完的段显示 `–`。左栏顶部显示该赛道+车辆的历史最快圈与分段。
- **无效圈不会污染记录**：除了 `valid`，还做物理完整性校验
  （赛道进度覆盖 ≥95%、实际里程 ≥ 赛道长度 85%、平均速度 ≤400 km/h），
  拦住瞬移/暂停造成的假圈。这类圈状态显示「数据异常」。
- **曲线底部有 sector 条**：标出 S1/S2/S3 的划分，每段显示用时和
  与历史最快同段的秒差（`31.982 (+1.982)`）。差值配色：紫=更快、绿=持平、黄=更慢。
- **差值视图**（「差值」Tab）：上图是时间差（同一赛道进度点上，各圈比
  最快圈多用/少用多少秒），下图是速度差。按 ncp 对齐，不是按时间。
- **导出**：顶部「导出 ▾」菜单，可存当前面板 PNG、整窗口 PNG、
  选中圈逐帧 CSV（55 列，四轮数据展开）、圈摘要 CSV。
  输出到 `exports/<赛道>_<车辆>/`。
- **多圈叠加时自动高亮最快圈**：最快圈正常线宽 + 色块填充 + 图例标 ★，其余圈细线淡显
- **点表头单独显示**：
  - 「圈」/「用时」/「S1·S2·S3」：按该列排序逐圈单独显示，再点一次回叠加
  - 「状态」：叠加 ⇄ 只看最快圈
- **X 轴双模式**：圈内时间 ↔ **赛道进度**（多圈按 ncp 重采样对齐）
- **点击任一曲线图放大它**（主曲线 / 轮胎 / G-G 三个页都支持）：
  点哪张就只显示哪张、占满整个绘图区，再点一次还原。
  放大后线条自动加粗提亮（多圈叠加时更是明显）
- **X 轴缩放 1x ~ 10x**：滚轮/拖拽放大被夹在 1x（完整一圈）到
  10x（放大到全宽 1/10），不会缩放过头迷路
- **四联图横轴严格对齐**：四条曲线的左右边界完全一致，
  可以纵向对照同一时刻的各路数据
- **25 段 mini sector**：S1/S2/S3 按赛道长度比例细分成 25 段，
  画在下方分段条上方，颜色规则同 S1/S2/S3（紫=更快 / 绿=持平 / 黄=更慢），
  悬停看该段用时与秒差。**仅在有 ≥2 个有效圈时显示**
  两条 bar 的对齐目标随 X 轴模式变化：**赛道进度下贴图表右边界，
  圈内时间下贴曲线右端**（曲线画的是帧时刻/墙钟；起终点不重合的赛道
  上它比游戏圈速长 30+ 秒，所以基准取曲线自己的数据终点）
- 四个 Tab 页：
  1. **主曲线**（四联）——
     - 油门(绿) / 刹车(红)：配色恒定，只有最快圈做色块填充
     - 挡位(灰细阶梯) / 速度(紫，最快圈紫、其他蓝)：速度带色块填充
     - 电量：ERS 剩余电量曲线
     - **ERS 档位 / 放电功率**：输出档位阶梯（青）+ 放电功率曲线（红=放电 橙=充电），右轴 kW
  2. **轮胎** —— 胎温（内/中/外）、胎芯、胎压、磨损，六图联动
  3. **G-G** —— 横向/纵向加速度散点（速度着色）+ 加速度时序
  4. **赛道俯视** —— 三种模式（`ui/track_panel.py`）：
     - **单圈**：carCoordinates 轨迹按速度着色，标记起点/终点/最高速/最慢弯
     - **多圈叠加**：各圈不同颜色叠画，最快圈粗线突出，底部显示各圈平均偏离
     - **差异**：以最快圈为基准，把其他圈偏离的位置按距离分档着色
       （0~0.5 / 0.5~1.5 / 1.5~3 / 3~6 / ≥6 m），并给出最大偏离位置
     - **地图底图**：读 AC 的 `map.png` + `map.ini`，把真实赛道平面图铺在下面，
       轨迹与赛道线精确重合（实测偏差 3~4 m）
     - **AI 中心线**：勾选后叠加 AC 的 `ai/fast_lane.ai` 中心线
       （float32 全精度世界坐标，点间距约 1.5 m，60 个赛道里 59 个有），
       精度远高于栅格底图，可用来对比实际走线与理想线
     - **显示边界距离**：勾选后按「距最近边界的相对位置」给轨迹点着色
       （绿=居中、黄=贴边、红=压线）。赛道宽度实测 monza 14.0 m、
       spa 13.0 m、imola 12.0 m，抖动 σ≈0.3 m

**实时模式**（直接读游戏共享内存）：

- 「实时」页签，点「连接游戏」即开始采集
- 顶部仪表：速度 / 挡位 / 转速 / 油门 / 刹车 / 电量 / 当前圈 / 最快圈
- 三联实时曲线（最近 40 秒滑动窗口）：油门刹车、挡位速度、电量功率
- 采样率可选 10/20/30/60 Hz，实测 30 Hz 无丢帧
- **切圈以游戏内计时为准**（`completedLaps` 递增即切），圈速取游戏
  `iLastTime` —— 与保存后回放看到的一致。采集从赛道中段开始时，
  那一段（半截前圈 + 完整本圈）会判为**不完整圈**，不会冒充最快圈
- **按圈自动存档**：勾选后每完成一个有效圈自动写入 `data/laps/`，
  文件名形如 `live_<时间戳>.json`，可直接用回放模式打开
- **对比最快圈**：勾选后把当前圈与最快圈叠画——当前圈亮色实线+填充，
  最快圈淡色虚线作参照，一眼看出每个弯的差距
- 「保存数据」把整段采集写进 `data/live_<时间戳>.json`
- 鼠标移动显示十字准线与该时刻各圈数值
- 维修区段落自动加底纹
- 数据异常诊断（如 `normalizedCarPosition` 假回绕）

## 打包成 exe

```bash
python build_exe.py              # 打包，附带 data/
python build_exe.py --no-data    # 打包，不带 data/（体积小 120 MB）
```

产物：`dist/AC遥测分析/AC遥测分析.exe`，整个 `dist/AC遥测分析/` 文件夹一起分发。

| 项 | 体积 |
|---|---|
| `AC遥测分析.exe` | 6.3 MB |
| `_internal/`（PySide6 + pyqtgraph + numpy） | 151 MB |
| `data/`（示例遥测，可省） | 120 MB |

采用 **onedir** 而非 onefile：onefile 每次启动要把 PySide6 的 DLL 解压到临时目录，
首启 5~10 秒；onedir 直接加载，秒开。

## 运行

```bash
cd ac-telemetry-app
python app.py
```

依赖：Python 3.10+、**PySide6 6.12.1 + pyqtgraph 0.14.0**、numpy。

启动自检（不需要游戏、不需要数据）：

```bash
python app.py --selftest
```

会逐项检查核心能力是否就位（AI 中心线解析、25 段 mini sector、
主题切换、文件下拉限 15 行、界面状态持久化、实时首圈圈速、
电量填充口径、快速扫描、三面板缩放、纵轴锁定等），
输出 `SELFTEST <名称> OK`。

截图与验证参数（自检/排障用）：

```bash
python app.py --tab 0 --shot shot.png      # 切到第 N 页并截图
python app.py --file monza --tab 3 --shot shot.png   # 指定数据文件
python app.py --theme light --shot shot.png  # 强制主题（不写偏好）
```

辅助工具：

```bash
python organize_data.py        # 预演：把 data/ 按「赛道_车辆」分目录
python organize_data.py --apply   # 真正移动
python record_flag.py 420      # 后台记录 flag 全程变化（方格旗等场景补测）
```

## 代码结构

`core/` 与 `ui/common.py` 是纯逻辑层，不依赖任何 GUI：

| 文件 | 说明 |
|---|---|
| `core/records.py` | 历史最快记录读写（`records/records.json`）+ 界面状态（`records/ui_state.json`）|
| `core/export.py` | 导出：逐帧 CSV / 圈摘要 CSV / 控件 PNG |
| `core/track_map.py` | AC 赛道地图（map.png + map.ini）、坐标换算、边界测量 |
| `core/ai_line.py` | AI 中心线（ai/fast_lane.ai）解析，float32 全精度世界坐标 |
| `ui/common.py` | 纯数据函数（ERS 功率、挡位补零、阶梯展开、速度分档） |
| `ui/theme.py` | 深色/浅色两套色板 + 三态切换 + 成绩四色（紫/绿/黄/青）|
| `ui/sector_bar.py` | 曲线底部的分段条（S1/S2/S3 + 与历史秒差）|
| `ui/delta_panel.py` | 差值视图（时间差 / 速度差）|
| `ui/track_panel.py` | 赛道俯视（单圈 / 多圈叠加 / 差异）|
| `ui/qt_plots.py` | 主曲线 / 轮胎 / G-G / 赛道俯视 |
| `ui/qt_live_panel.py` | 实时监控页 |
| `ui/qt_mainwindow.py` | 主窗口 + 圈次列表 + Tab 容器 |

## 实时接入说明

「实时」页签的工作方式：

1. 点「连接游戏」→ 打开 `Local\acpmf_physics/graphics/static` 三块共享内存
2. 后台线程按设定频率采样，只做「读字节 → 转 Frame」，不碰绘图和磁盘
3. GUI 用 `after(100ms)` 定时取快照重绘，避免在采样线程里操作 matplotlib
4. 曲线只保留最近 40 秒滑动窗口，防止越画越慢
5. 点「保存数据」把帧序列写成 json（解析后的数值形式），可用「主曲线」页当回放打开

**前置条件**：Assetto Corsa 必须正在运行且**已进入赛道**。在菜单或加载界面时三块共享内存不存在。

## 数据来源

`data/` 按 **`<赛道>_<车辆>/`** 分目录存放，单圈存档放在各分组的 `laps/` 下：

```
data/
  monza_ks_ferrari_sf70h/
    monza_raw.json
  ks_nurburgring_gp_a_gp_2026_sf26/
    race_raw.json  pit_brake_raw.json  sf26_nurburgring_raw.json
  spa_f1_2026_gp_2026_sf26/
    live_<时间戳>.json
    laps/live_<时间戳>.json …
  melbourne_f1_2025_red_bull_rb16b/
    live_<时间戳>.json
    laps/…
```

整理脚本：`python organize_data.py`（预演）/ `--apply`（执行）。
分组依据是文件内 static 块的 `track` + `carModel`，不是文件名。

json 格式：
```json
{
  "duration_s": 240, "rate_hz": 30, "frames": 7200,
  "static_hex": "…",
  "physics_hex": ["…", "…"],
  "graphics_hex": ["…", "…"],
  "timestamps": [0.0, 0.033, …]
}
```

## 结构

```
app.py                   入口（也支持 --selftest 自检）
build_exe.py             一键打包成 exe
ac_telemetry.spec        PyInstaller 配置
organize_data.py         按「赛道_车辆」整理 data/ 目录
record_flag.py           后台记录 flag 字段变化（补测用）

core/                    纯逻辑层，不依赖 GUI
  structures.py          physics/graphics/static 三块结构体解析
  session.py             Session/Lap/Frame 模型、加载、圈次分割、进度重采样
  live.py                实时接入：共享内存读取 + 后台采样线程 + 落盘
  records.py             跨会话最快圈记录读写
  export.py              导出 PNG / CSV
  track_map.py           AC 赛道地图（map.png + map.ini）、边界测量
  ai_line.py             AI 中心线解析（ai/fast_lane.ai，全精度世界坐标）
  mini_sector.py         25 段 mini sector 计算

ui/                      PySide6 界面
  theme.py               深色配色
  common.py              纯数据函数（ERS 功率、挡位补零、阶梯展开）
  sector_bar.py          S1/S2/S3 分段条
  mini_sector_bar.py     25 段 mini sector 条
  qt_plots.py            主曲线（四联）/ 轮胎 / G-G
  track_panel.py         赛道俯视（单圈 / 多圈叠加 / 差异）
  delta_panel.py         差值视图
  qt_live_panel.py       实时监控面板
  qt_mainwindow.py       主窗口
```

## 关键实现要点

这些细节来自 7 轮实车验证，不是照抄文档：

**结构体偏移**全部实测确认（AC 1.16.4，smVersion 1.7）。公开文档与实际有多处不符，例如 static 块没有 `packetId`、`penaltiesEnabled` 在 `+464` 而非 `+480`。

**挡位编码**是 `0=R / 1=N / 2=1挡`，显示时要减 1。实测佐证：原始值 2 对应 0~124 km/h（1 挡起步），原始值 9 对应 266~336 km/h（最高挡）。

**圈次分割**必须过滤 `normalizedCarPosition` 假回绕：该字段偶尔会瞬时写成残值（ncp 大幅回落但车辆坐标完全没动）。判据同时要求 ncp 从 >0.9 落到 <0.1 且坐标距离 <50 m。

**赛道进度轴**用 `np.interp` 把一圈重采样到等距 ncp 点。挡位是阶梯量，必须用最近邻而非线性插值（否则会出现 1.76 挡）。重采样后两圈的时间差与圈速差精确吻合（实测 -11.900s vs -11.900s）。

**G-G 图**的坐标轴用 P99 分位定界而非最大值：`accG` 在碰撞/上路肩/坡顶会出现远超物理的尖刺（实测横向到 8.8g），取 max 会把整张图压扁。

**多圈叠加配色**：油门/刹车始终保持绿/红（不随圈变色），只有最快圈做色块填充；速度曲线多圈时最快圈紫、其他圈蓝。这样既保留驾驶信号的固定语义，又能区分圈次。

**ERS 放电功率**由 `ersCharge` 帧间变化折算：功率 = Δcharge × ersMaxJ / Δt / 1000（kW）。注意 `ersCharge` 是**离散阶梯**更新，直接逐帧微分会得到一串 0 和尖刺，所以用 0.5s 滑动窗口平滑。实测 sf70h 放电约 -32 kW、充电约 +80 kW，与 F1 真车 MGU-K 量级吻合。

**MOD 车的 ERS 数值不可信**：sf26（gp_2026_sf26）折算出的充电功率高达 853 kW，远超物理上限。这是 MOD 建模问题，不是遥测接口问题。功率轴因此用 P95 分位定界而非 max。

**挡位曲线**需要清理换挡瞬间的 0 值，否则会在图上拉出到底部的竖线。只填充连续 ≤6 帧的瞬态，长时间空挡保留。速度的色块填充要画在挡位线**下层**（zorder），否则会盖住挡位阶梯。

**pyqtgraph 双 Y 轴**不能用 `setParentItem()` + `addItem()`，那会把 X 轴算成 -60000 这类错乱值。正确做法是建独立 `ViewBox`，挂到同一个 scene，`linkToView` 后手动同步几何（`_RightAxis.sync`）。

**pyqtgraph 的 `plot(x, y, pen)` 三位置参数会丢数据**：第三个位置参数不会被当成 pen 处理，结果是 `xData` 为 None、曲线画不出来。必须写成 `plot(x, y, pen=...)`。这个坑在 G-G 时序图上表现为 Y 轴跑到 ±400 且带 `×0.001` 前缀。

**填充要用原生 `fillLevel` 而不是 `FillBetweenItem`**：后者每次 `setData` 都要重算多边形，实测 2 ms/条，实时页六条填充就是 12 ms，直接把刷新拖到 26 ms。改用 `PlotDataItem(fillLevel=...)` 后单条 0.056 ms，实时页整体从 26.8 ms 降到 2.8 ms。

**`glw.clear()` 不会清掉手动加到 scene 的 ViewBox**：右轴 ViewBox 是 `pi.scene().addItem(vb)` 加的，`clear()` 只清 PlotItem。不显式 `removeItem` 就会在重建后叠出第二套刻度、X 轴范围错乱。`_PlotBox.clear()` 里调 `_RightAxis.detach()` 处理。

**pyqtgraph 的 autoRange 默认开启**：每 `addItem` 一次就重算一次范围，会把手工设的 Y 范围改掉（表现为踏板轴变成 0~100 以外、胎压轴变成 5~30）。固定范围必须同时 `enableAutoRange(enable=False)`，见 `_PlotBox.freeze_y()`。

**表头图标**用 `▾` 而不是 `⇅`：后者在 ttk Treeview 表头里会渲染成异常字形（仅 tkinter 版相关）。

**无 ERS 的车**（如 f2004）电量图自动切换为提示文案。

**实时接入的线程模型**：采样在后台线程，只做读字节 + 转 Frame；绘图在 GUI 线程用 `after()`（tkinter）/ `QTimer`（Qt）驱动。两者靠 `threading.Lock` 保护的帧列表通信。采样线程绝不碰绘图库，否则会因 GUI 非线程安全而崩。

**逐圈存档不能在采样线程里写盘**：一个圈约 850KB，同步写会阻塞采样导致丢帧。做法是采样线程只把完成的圈放进 `_pending_save` 队列，GUI 线程在 `_tick()` 里调 `flush_auto_save()` 真正落盘。

**对比模式的两圈对齐**：用圈内时间（各自从 0 开始），而不是绝对时间——绝对时间下两圈会错开一个圈速的差距，没法比。X 轴范围取两圈中较长者。

**实时保存格式**：与 record 脚本的 raw 格式不同（那需要原始 physics/graphics 字节），实时只能保存**解析后的数值**（`parsed` 字段）。单圈存档额外带 `meta.lap_index` / `meta.lap_time_s`，`load_session()` 遇到带 `meta` 的文件会直接当作一整圈，不再做切圈。

**static 必须缓存**：`save()` 可能在断开连接之后才调用，此时共享内存已关闭、读不到 static，导致文件里 `static_hex` 为空、回放时车辆和赛道都显示"未知"。所以 `connect()` 时就把 static 原始字节缓存进 `self._static_hex`，保存时作为回退。

**ersMaxJ 在 MOD 车上可能是垃圾值**：实测 rb16b 读到 `40000 MJ`（正常 4 MJ），乘上去会算出兆瓦级功率、Y 轴显示 `1e7`。`_ers_power_kw()` 里对 `ersMaxJ` 做合理性检查（超出 1~10 MJ 视为脏数据退回 4 MJ），再夹到 ±1000 kW。修正后 rb16b 的 P95 从 2000 kW 降到 89 kW。

## 已知限制

- 实时模式需要游戏已进入赛道；在菜单/加载界面时共享内存不存在
- 对比模式需要至少完成一个有效圈才有"最快圈"可比
- 实时曲线只显示最近 40 秒（对比模式下改为整圈时间轴）
- 实时保存的是解析值（不是原始字节），比 raw 格式精度略低（已按显示精度取整）
- MOD 车的 `ersMaxJ` 常是脏数据，已做量程钳制，但功率数值仍只能作相对参考
- 圈速以采样时间计算，与游戏内显示可能有 ±0.1s 偏差（采样 30Hz 量化）
- `sessionTimeLeft` 在圈数制正赛下是未初始化内存（AC 自身行为），未做特殊处理
- 轮胎页固定用时间轴，不随 X 轴切换（胎温本质是时间过程量）
- 实时页的「对比最快圈」在合成数据下两圈重合时看不出来，真实数据才有差异
- `flag` 只实测过 NO_FLAG(0) / YELLOW(2) / CHECKERED(5) / PENALTY(6)，
  BLUE(1) / BLACK(3) / WHITE(4) 尚未在游戏中触发验证
