# GitHub Release 发布说明 —— v1.0.1

> 这是给你复制粘贴用的。全部内容已准备好，按顺序操作即可。

---

## 一、附件文件

**路径**：`E:\AGENTS\DSH\ac-telemetry-app\dist\AC遥测分析-v1.0.1-win64.zip`

- 大小：**64.9 MB**
- 内容：157.9 MB 解压后（exe 6.4 MB + _internal 151.5 MB）
- 已确认：**不含任何个人驾驶数据**

---

## 二、网页操作步骤

1. 打开 https://github.com/aaz111/ac-telemetry-app/releases/new
2. **Choose a tag** 下拉里选 `v1.0.1`（已推送，会出现在列表里）
3. **Release title** 填：

```
v1.0.1 — 首个公开版本
```

4. **Describe this release** 粘贴下面第三节的内容
5. **Attach binaries** 拖入或选择那个 zip 文件
6. 点 **Publish release**

---

## 三、Release 说明正文（复制这整段）

```markdown
首个公开版本。

## 功能

**回放模式**（读已保存的 json，不需要游戏运行）

- 圈次自动分割，多选叠加对比，自动高亮最快圈
- 圈次表格带 S1/S2/S3 分段时间，四色标记（紫=刷新历史最快 / 绿=本次最快 / 黄=未刷新 / 蓝=维修区圈）
- **25 段 mini sector**：按赛道长度比例细分，每段单独着色，悬停看用时与秒差
- 曲线四联：油门刹车 / 挡位速度 / 电量 / ERS 档位与放电功率
- 轮胎六联：胎温内中外 / 胎芯温度 / 胎压 / 磨损
- G-G 图（速度着色散点）+ 加速度时序
- 赛道俯视：单圈 / 多圈叠加 / 走线差异三种模式
- 差值视图：按赛道进度对齐的时间差与速度差
- 导出：面板 PNG、整窗口 PNG、逐帧 CSV（55 列）、圈摘要 CSV
- 跨会话最快圈记录，带物理完整性校验（拦截瞬移造成的假圈）

**实时模式**（直接读游戏共享内存）

- 八项仪表 + 三联实时曲线（40 秒滑动窗口）
- 采样率 10/20/30/60 Hz
- 按圈自动存档，可直接用回放模式打开
- 对比最快圈：当前圈与参照圈叠画

**需要 Assetto Corsa 安装才能用的两项**（可选）

- 赛道俯视的地图底图（读 `map.png` + `map.ini`）
- AI 中心线叠加（读 `ai/fast_lane.ai`，全精度世界坐标）

程序自动探测常见 Steam 安装位置。装在别处就设环境变量 `AC_ROOT`。
探测不到时这两项自动禁用，其余功能不受影响。

## 安装

下载 `AC遥测分析-v1.0.1-win64.zip`，解压后运行 `AC遥测分析.exe`。

**不要只复制 exe** —— 它依赖同目录的 `_internal/`，必须整个文件夹一起用。

首次启动后：
- `data/` 为空是正常的，这个包不含示例数据
- 用「● 实时」页接上游戏采集，或把你自己的 json 放进 `data/<赛道>_<车辆>/`

## 环境要求

- Windows 10/11 64 位
- 不需要装 Python（已打包）
- 从源码运行需要 Python 3.10+、PySide6 6.12+、pyqtgraph 0.14+、numpy

## 已知限制

- 只在 Windows 上验证过（依赖 Windows 共享内存 API）
- 地图底图精度受 `map.png` 分辨率限制（1~5 米/像素），越界距离为估算值
- 老存档（2026-12 之前保存的）没有 sector 字段，分段位置按赛道实测边界估算

## 校验

```bash
AC遥测分析.exe --version    # 打印版本与依赖
AC遥测分析.exe --selftest   # 逐项检查核心能力
```
```

---

## 四、发布后建议（可选）

在仓库右侧 **About** 里填：

- **Description**: `Assetto Corsa shared-memory telemetry viewer — offline replay + live capture`
- **Topics**: `assetto-corsa`, `telemetry`, `pyside6`, `pyqtgraph`, `racing`, `motorsport`

---

## 五、我这边的收尾状态

已完成并推送：

- 分支统一为 `main`（本地与远程一致）
- tag `v1.0.1` 已推送
- 最新 commit `399a78e`：`--version` 与 `--release` 打包模式

发布包已生成在 `dist/AC遥测分析-v1.0.1-win64.zip`（64.9 MB）。
你上传完成后告诉我，我可以帮你核对 Release 页面的附件大小是否一致。
