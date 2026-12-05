# GitHub Release 发布说明 —— v1.0.2

> 这是给你复制粘贴用的。

---

## 一、附件文件

**路径**：`E:\AGENTS\DSH\ac-telemetry-app\dist\AC遥测分析-v1.0.2-win64.zip`

- 大小：**64.9 MB**（解压后 157.9 MB）
- 已确认：**不含任何个人驾驶数据**

---

## 二、网页操作

1. 打开 https://github.com/aaz111/ac-telemetry-app/releases/new
2. **Choose a tag** 选 `v1.0.2`
3. **Release title**：

```
v1.0.2 — 修复实时采集数据无法识别
```

4. **Describe this release** 粘贴下面第三节
5. **Attach binaries** 拖入 zip
6. Publish

---

## 三、Release 说明正文（复制这段）

```markdown
修复实时采集的数据保存后无法识别的问题。

## 问题现象

实时采集保存的文件落到 `data/unknown_unknown/`，回放列表里看不到赛道和车辆。

## 根因

连接游戏共享内存那一刻，如果 AC 还在加载赛道，`static` 块只写了一半
（`track` 字段还是空串）。程序把这个残缺快照一直用下去，保存时
`group_dir()` 拿到空赛道名，就生成了 `unknown_unknown` 目录。

文件里的 `static_hex` 其实是完好的 —— 重新解析就能读出正确的赛道车辆。

## 修复

- **保存前重读 static**：`LiveSession._refresh_static()` 在每次保存前
  重新从共享内存读取，断开时退回缓存字节重新解析。只在新的解析结果
  更完整时才覆盖，不会把有效值改成空。
- **连接时重试**：`connect()` 发现 track 为空时最多重试 2 秒，
  避免整个会话都用残缺数据。
- **逐圈存档同步修复**：`flush_auto_save()` 使用刷新后的 static。
- **不再造假目录**：`group_dir()` 遇到不完整的 static 时保存到 `data/`
  根目录，而不是生成 `unknown_unknown`。
- **旧文件可读**：已经存进 `unknown_unknown` 的文件，现在会从自身
  `static_hex` 反查真实赛道车辆，下拉列表显示可读名称。

## 升级建议

如果你之前用实时模式采集过数据，检查 `data/unknown_unknown/` 目录 ——
里面的文件数据是完整的，只是归错了目录。新版本能正确识别它们，
也可以手动移到 `data/<赛道>_<车辆>/`。

## 校验

```bash
AC遥测分析.exe --version    # 应显示 1.0.2
AC遥测分析.exe --selftest   # 逐项检查核心能力
```
```

---

## 四、我这边的状态

已推送：

- commit `9be7f10`：修复 + 版本号 1.0.2
- tag `v1.0.2` 已推送
- 分支 `main` 同步

发布包：`dist/AC遥测分析-v1.0.2-win64.zip`（64.9 MB）

上传完告诉我，我核对附件大小。
