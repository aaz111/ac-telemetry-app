# AC 遥测分析

Assetto Corsa 共享内存遥测的离线分析与可视化工具。

## 安装 Windows 版（推荐）

从 [Releases](https://github.com/aaz111/ac-telemetry-app/releases) 下载最新安装包
`AC-Telemetry-Setup-v<版本>-win64.exe`，双击按向导安装：

- **按用户安装**（无需管理员权限），默认目录
  `%LOCALAPPDATA%\Programs\AC-Telemetry`
- 自动创建桌面 / 开始菜单快捷方式和卸载入口（设置 → 应用里也能卸载）
- 程序把 `data/` `records/` 写在自己的 exe 同级目录 —— 所以不要装到
  `Program Files`（那里运行期不可写）
- 卸载只删程序文件，`data/ records/` 里的用户数据保留
- 安装包没有代码签名证书：首次运行 Windows SmartScreen 提示时点
  「更多信息 → 仍要运行」即可
- 也可用便携 zip：解压 `AC-Telemetry-v<版本>-win64.zip` 后直接运行 exe

### 应用内更新

设置页（右上角「设置」）→「软件信息」→ **检查更新**：

- 从 GitHub Release 的 `latest.json`（失败则退回 GitHub Releases API；
  github.com 下载地址不通时改走 GitHub API 资产端点 `api.github.com → release-assets`）
  查最新版本；有新版本显示版本号与更新说明
- 「下载并安装」→ 进度条 → **SHA-256 + 大小校验** → 再次确认 →
  程序退出、静默安装、自动重新启动
- 校验失败会删掉下载文件并报错，不会安装
- 启动后 4 秒静默检查一次，有新版本时提示一次；可在
  设置 → 遥测选项 → 偏好设置 里关闭「启动时自动检查更新」
- 源码运行（`python app.py`）不会自动安装；未提供 SHA-256 的版本
  只显示「打开下载页」
- 更新脚本与日志在 `%TEMP%\AC-Telemetry-Update\`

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

**2. Assetto Corsa 安装**（连这个都没有要这个软件干嘛）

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

**设置页**（2026-12-19 新增）：右上角「设置」按钮打开（无边框窗口：按住顶部标题区拖动、
拖四边/四角调整大小、Esc 或右上「关闭」退出），左侧三个分类：
- **软件信息**：程序名 / 版本 / 仓库 / Python·PySide6·pyqtgraph·numpy 版本
- **主题选项**：浅色 / 深色 / 跟随系统，三个按钮分开横向排列（点即生效并记住）
- **遥测选项**：
  - 显示的页签：可隐藏工具栏上的大分类（如隐藏「姿态」入口；至少留一个）
  - 每个分类下的子图：可单独隐藏（如主曲线隐藏「电量」「ERS 档位 / 放电功率」、
    轮胎 6 张图任意隐藏、G-G / 差值 / 姿态各子图；同分类至少留一张）
  - 偏好：主曲线色块填充开关；X 轴默认模式（圈内时间 / 赛道进度）
  - 所有设置项由 `ui/app_settings.py` 的表（TAB_ITEMS / SUBPLOT_ITEMS /
    PREF_ITEMS / SECTIONS）定义 —— 新增或修改设置只改表（数据驱动），
    存 `records/ui_state.json` 的 `settings` 键

**回放模式**（读已保存的 json，不依赖游戏运行）：

- 自动识别**赛道**与**车辆**信息（名称、长度、圈数、DRS/ERS 能力）
- 圈次自动分割，可单选/多选/全选，多圈叠加对比
- **圈次表格带 S1/S2/S3 分段色块**（2026-12-07 从数值改为色块，
  具体秒数见下方「圈详情」），并按成绩四色标记：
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
- 六个 Tab 页：
  1. **主曲线**（四联，**左曲线 / 右上下分栏**）——
     - 油门(绿) / 刹车(红)：配色恒定，只有最快圈做色块填充
     - 挡位(灰细阶梯) / 速度(紫，最快圈紫、其他蓝)：速度带色块填充
     - 电量：ERS 剩余电量曲线
     - **ERS 档位 / 放电功率**：输出档位阶梯（青）+ 放电功率曲线（红=放电 橙=充电），右轴 kW
     - **右栏上部 = 赛道俯视图**，三种模式（`ui/track_panel.py`）：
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
       - **补缓弯已删除**（2026-12-19）：长缓弯改由下方「人工弯道标定」补充
       - **鼠标悬停轨迹**（2026-12-19）：显示该进度处 速度 / 油门·刹车 /
         ERS 挡位（整圈有变化才显示）/ 差距（多轨迹时相对最快圈同一进度的
         时间差，多圈时最多显示最快三圈数据）；字段定义集中在
         `ui/track_panel.py::HOVER_FIELDS`，以后改数据类型只动这张表
       - **人工弯道标定**（2026-12-19）：工具栏「标定弯道」→ 在轨迹上依次点
         弯起点、弯终点 → 按 AI 线几何自动算出弯号与弯道类型（发夹/慢速/
         中速/高速/缓弯），存 `records/manual_corners.json`（按赛道）；
         人工弯覆盖其弯心范围内的自动弯，弯道表/曲线底纹同步刷新；
         「清除人工弯道」可清掉本赛道人工弯
       - **点击赛道图 → 全屏**（再点还原；标定模式下单击不触发全屏）
     - **右栏下部 = 弯道表**（2026-12-08 新增）：
       弯号 / 半径 / 分级 / 方向 / 长度。**点某行 → 曲线与赛道图同时
       缩放到那个弯**，再点同一行两边一起还原。数据源 `core/corners.py`
       （AI 线曲率识别），默认开启；没有 `fast_lane.ai` 的赛道显示提示
       - **弯区间向前延申覆盖刹车区**（2026-12-08）：低速弯（R<90）
         延 100 m、中速弯（90≤R<150）延 50 m、高速弯不延；
         **连续弯只有第一个延**；遇前弯截断留 5 m 间隙。
         延申后"长度"列变长、"入弯速"变成**刹车前的速度** ——
         monza T1 实测 125 → 280 km/h
       - **弯速**（勾选，默认开）：再加三列 **入弯 / 最低 / 出弯**（km/h），
         取当前基准圈（单独显示的圈 → 本次最快圈 → 第一个有效圈）。
         分三列而不是只给最低速 —— 入弯 300 / 最低 90 / 出弯 100 是重刹发夹，
         入弯 120 / 最低 90 / 出弯 250 是连续弯，两者最低速一样但处理方式不同
       - **点某行 → 该弯的跨圈对比**：表下方显示这个弯在各有效圈的
         最低速（最快 / 最慢 / 均值 / 极差），用来找"最值得练的弯"
       - **底纹**（勾选，默认开）：把每个弯的区间在主曲线**四联图**上
         打成淡色底纹（按分级着色），一眼看出某个刹车点/最低速对应哪个弯
     - **mini sector 条可点**（2026-12-08）：点某段 → **曲线缩放到该段
       + 赛道图定位到该段**，再点同一段或点空白还原；选中段有白边框高亮
     - **「还原缩放」按钮**（曲线信息栏右侧）：只在手动缩放过时出现，
       一次还原曲线 + 赛道图 + mini 高亮
  2. **轮胎** —— 胎温（内/中/外）、胎芯、胎压、磨损，六图联动
  3. **G-G** —— 横向/纵向加速度散点（速度着色）+ 加速度时序
  4. **姿态**（2026-12-08 新增）—— 三张图：
     - **俯仰 / 侧倾**：pitch（黄，刹车点头/加速抬头）+ roll（紫，过弯侧倾），
       原始值是弧度，图上转成度。俯仰 ±1° 属正常，侧倾 3° 说明悬挂在吃载
     - **漂移角**：车身朝向 − 行进方向，正负表示往哪侧甩。
       正常驾驶 ±5° 内，超过 10° 就是明显甩尾
     - **四轮滑移率**：0=纯滚动，1=完全打滑，四轮分色。
       **这是判断轮胎有没有超出抓地极限的直接依据**（比 accG 更早暴露）
     - ⚠ **需要 v2.3.3+ 采集的数据**；更早的实时存档不含这些字段，
       页面会显示"无姿态数据"而不是画零线
  5. **差值** —— 时间差 / 速度差
  6. **● 实时** —— 连接游戏采集

**赛道俯视已并入主曲线页**（2026-12-08）：原来它单独占一个页签，
但和主曲线页右栏内容重复，合并后腾出一个页签位置。

**实时模式**（直接读游戏共享内存）：

- 「实时」页签，点「连接游戏」即开始采集
- **「仪表模式」勾选框**（2026-12-18）：切换为 F1 风格实时仪表（第二视图，
  原曲线保留）。连接后先显示 TRACK/CAR 的 loading 页再进主界面；未连接显示
  Not Connected 页。主界面：时速/计时/与历史最快圈差距（+红 −绿）；
  左蓝条单圈可用电量、右绿条电池电量；当前弯道/圈数/能量回收；
  刹车比/ERS 挡位/引擎模式；挡位表+当前挡位+DRS+四轮胎温（白）/胎压（蓝）；
  底部 mini sector 与 sector 条（颜色规则同回放）。
  ⚠ AC 共享内存没有独立的「单圈可用电量」与「引擎模式」字段：
  「单圈可用电量」= (车辆 data/ers.ini 的 MAX_KJ_PER_LAP − 共享内存
  physics.kersCurrentKJ 本圈已用 kJ) / MAX_KJ_PER_LAP；读不到车辆配额时退回燃油百分比。
  「引擎模式」用 engineBrake 近似。挡位表按车辆 drivetrain.ini 的 COUNT 显示
  实际挡位数（读不到退回会话最高挡）。BB/RC/ERS/EB 变化时全屏显示对应
  大数字约 1 秒。右侧第三格标签为 EB（engine brake，引擎制动档位）。
- **仪表风格**：F1（参考仪表图）与 **GT**（GT.png 布局，配色图二）两种；
  仪表模式右侧有「仪表」选项栏（名字+预览图），点击切换并同步悬浮窗。
  GT 含 TURN/LAP/SPEED/RPM 条、四轮胎压/胎温、中央挡位、BB/EB/TC/ABS
  （TC、ABS 显示档位：非零蓝底、为零红底；档位 = 共享内存 physics.tc /
  abs 的滑移率限值按同车型观测值从低到高排序映射，0=关；观测值存
  records/assists_levels.json）、底部 FASTEST LAP /
  DIFF / PREDICTED LAP（预测圈速 = 最快圈 + DIFF），最底两栏仍为 mini
  sector 与 sector 区；转速条与中央挡位格左右边距一致。
- **仪表悬浮窗**：勾选「仪表模式」时自动打开一个置顶、无边框、锁定
  359:239 比例、可调整大小的独立悬浮窗（按住拖动移动、拖边缘调大小、
  右键或 Esc 关闭；关闭即取消勾选）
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
python build_exe.py --release    # 公开发布：不带 data/、不复制 records/，
                                 # 打完自动压缩并逐条扫描，有 json 就删包报错
```

产物：`dist/AC遥测分析/AC遥测分析.exe`，整个 `dist/AC遥测分析/` 文件夹一起分发。

| 项 | 体积 |
|---|---|
| `AC遥测分析.exe` | 6.3 MB |
| `_internal/`（PySide6 + pyqtgraph + numpy） | 151 MB |
| `data/`（示例遥测，可省） | 120 MB |

采用 **onedir** 而非 onefile：onefile 每次启动要把 PySide6 的 DLL 解压到临时目录，
首启 5~10 秒；onedir 直接加载，秒开。

### 构建安装包（Inno Setup 6）

```bash
winget install --id JRSoftware.InnoSetup --exact   # 首次：安装 Inno Setup 6
python build_installer.py            # 先 build_exe.py --release，再编译安装包
python build_installer.py --skip-exe # 复用 dist/AC遥测分析
```

产物（`dist/`）：

| 文件 | 说明 |
|---|---|
| `AC-Telemetry-Setup-v<版本>-win64.exe` | 安装程序（按用户安装，约 45 MB） |
| `AC-Telemetry-v<版本>-win64.zip` | 便携 zip（`build_exe.py --release` 产出） |
| `latest.json` | 应用内更新元数据（version / url / sha256 / size / notes / published_at） |

脚本先调用 `build_exe.py --release`（不带 data/、不复制 records/，zip 逐条扫描
有 json 就删包报错），再把程序文件复制到 `build/installer_stage`（排除 data /
records / exports / shots / probes，且 staging 不能有任何 json），最后由
`ISCC.exe` 编译 `installer/ac-telemetry.iss`。中文安装界面语言包在
`installer/ChineseSimplified.isl`。发布时把安装包、便携 zip、`latest.json`
一起上传到 GitHub Release（tag `v<版本>` 与 `APP_VERSION` 一致，`latest.json`
的 `url` 指向该 tag 的安装包）。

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

会逐项检查核心能力是否就位（AI 中心线解析、弯道识别、主曲线页两栏布局、sector 色块、25 段 mini sector、
主题切换、文件下拉限 15 行、界面状态持久化、实时首圈圈速、
电量填充口径、快速扫描、三面板缩放、纵轴锁定、应用内更新等），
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
| `core/corners.py` | 弯道识别（三阶段：曲率硬阈值 + 弯内 W 形拆分 + 可选补缓弯 + **刹车区延申**）。缓弯补充默认关闭，赛道俯视页「补缓弯」按赛道开关。另含**弯速统计**（`corner_speeds` / `corner_speeds_for_laps`：入弯/最低/出弯速 + 跨圈对比）。**分级**：发夹 <40 m / 慢速 40~90 / 中速 90~150 / 高速 150~300 / 缓弯 ≥300。**延申**：低速弯（R<90）向前 100 m、中速弯（90≤R<150）50 m、高速弯不延，连续弯只延第一个 |
| `ui/common.py` | 纯数据函数（ERS 功率、挡位补零、阶梯展开、速度分档） |
| `ui/theme.py` | 深色/浅色两套色板 + 三态切换 + 成绩四色（紫/绿/黄/青）|
| `ui/sector_bar.py` | 曲线底部的分段条（S1/S2/S3 + 与历史秒差）|
| `ui/delta_panel.py` | 差值视图（时间差 / 速度差）|
| `ui/attitude_panel.py` | 车身姿态（俯仰/侧倾/漂移角/四轮滑移率）+ `drift_angle()` |
| `ui/track_panel.py` | 赛道俯视（单圈 / 多圈叠加 / 差异）+ 弯道叠加与定位 |
| `ui/qt_plots.py` | 主曲线 / 轮胎 / G-G / 赛道俯视。主曲线含**弯道底纹**（`set_corners` / `set_corner_shade`）|
| `ui/qt_live_panel.py` | 实时监控页（曲线视图 + 仪表模式切换）|
| `ui/dash_panel.py` | 实时仪表视图（DashPanel，未连接/loading/主仪表三态）|
| `ui/qt_mainwindow.py` | 主窗口 + 圈次列表 + Tab 容器 |
| `ui/app_settings.py` | 数据驱动设置表 + 设置页（含「检查更新」入口）|
| `ui/update_controller.py` | 应用内更新控制器（后台检查 / 下载 / 安装信号）|
| `core/updater.py` | 版本比较、GitHub Release/latest.json 解析、下载校验、更新脚本生成 |
| `build_installer.py` + `installer/ac-telemetry.iss` | Inno Setup 6 安装包构建与 `latest.json` 生成 |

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
  corners.py             弯道识别（曲率硬阈值 + 弯内拆分 + 补缓弯 + 刹车区延申）
                         + 弯速统计（入弯/最低/出弯，含跨圈对比）
  mini_sector.py         25 段 mini sector 计算
  updater.py             应用内更新（检查 Release / 下载 SHA-256 校验 / 更新脚本）
  app_info.py            程序名 / 版本号 / 仓库 URL / 安装器 AppId（唯一版本源）

ui/                      PySide6 界面
  theme.py               深色配色
  common.py              纯数据函数（ERS 功率、挡位补零、阶梯展开）
  sector_bar.py          S1/S2/S3 分段条
  mini_sector_bar.py     25 段 mini sector 条
  qt_plots.py            主曲线（四联，含弯道底纹）/ 轮胎 / G-G
  track_panel.py         赛道俯视（单圈 / 多圈叠加 / 差异）+ 弯道叠加
  delta_panel.py         差值视图
  attitude_panel.py      车身姿态（俯仰/侧倾/漂移角/四轮滑移率）
  qt_live_panel.py       实时监控面板
  qt_mainwindow.py       主窗口
  app_settings.py        设置页（主题 / 遥测选项 / 软件信息 / 检查更新）
  update_controller.py   更新控制器（后台线程 + Qt 信号）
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

**车身姿态**（`pitch` / `roll` / `heading` / `wheelSlip`）在 v2.3.3 才接入实时采集。两个实测细节：

- **AC 的 `heading` 以 +Z 为 0 基准**，与 `atan2(dz, dx)`（+X 为 0）**恒差 90°**。monza 全圈 6981 个位移样本实测差值中位数 -90.0°、std 仅 1.7° —— 漏掉这个偏移，漂移角会是一条恒为 -90° 的平线，而真实漂移信息全在被掩盖的 1.7° 里。
- **"有没有姿态数据"不能靠值是否为 0 判断**。水平直道上 pitch/roll 本来就是 0，与"老存档没有这个字段"同值不同义。改用 `Session.has_attitude`（看文件里有没有记录过该键）。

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
