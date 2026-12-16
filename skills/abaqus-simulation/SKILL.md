---
name: abaqus-simulation
description: 使用 Abaqus/CAE 建模、提交或核查有限元作业、提取 ODB 位移与云图、对比静载试验，或排查 Abaqus 启动和求解报错。仅讨论力学理论或处理实验照片时无需启用。
---

# Abaqus 有限元仿真

先按任务选入口。仅排障或读取已有结果时，保留原件，不启动额外算例。只有用户要求仿真或验证环境时才提交相应作业，说明是否会启动界面、占用求解许可。

| 任务 | 入口 |
| --- | --- |
| 启动失败、版本混用、`job` 缺失、`abaqus.rpy` 拒绝访问 | [启动与排障](references/startup.md)，用用户实际入口复测 |
| 验证整条链路、演示悬臂板、复查本机是否能算 | [正方形板算例](references/square.md)和[运行脚本](scripts/run_square.ps1) |
| 新建或修改模型、批量静载、对照实验 | 按下文执行。涉及自重、挂点和照片时读[静载对照](references/static-comparison.md) |
| 从结果库提取时程、指定分量或云图 | 见下方“读取已有结果”。仅有 ODB 时无需重建 CAE |

## 版本和运行方式

在[本机路径表](../../private/paths.md)查 `ABAQUS_CMD`，优先调用已核验的版本命令。下例从**目标项目中新建的可写目录**运行，`$abq` 为该命令的完整路径，`$skill` 为本技能目录。用户指定版本时先确认实际版本，缺少指定版本应说明，不静默换版。安装位置或许可状态变化时重新检查。

~~~powershell
& $abq information=release
& $abq python -c "import sys; print(sys.version)"
~~~

Windows 上实测 Abaqus 2020 内置 Python 2.7.15。建模和视口导出需要 CAE 内核，读取 ODB 可用 Abaqus Python。不要用系统 Python 直接导入 `abaqus` 或 `odbAccess`。兼容旧解释器时避免 f-string、类型注解、`pathlib`，序列化坐标前将数值逐项转为 `float`。新版本先检查解释器和可用 API。

- **后台**用 `cae noGUI=模型脚本.py` 生成模型和输入文件，`job=作业名 cpus=1 interactive` 等待求解返回。`interactive` 在此表示命令行等待，不会显示建模界面。
- **前台**可用 `cae database=模型名.cae` 查看模型，用 `viewer database=作业名.odb` 查看结果。需要观看建模时在新会话用 `cae script=建模脚本.py`，脚本按阶段切换视口对象并刷新。只启动 GUI 不保证每个中间步骤可见。操控窗口前读[桌面操作规则](../../rules/10-computer-use.md)。
- **产物**放在目标项目内，给每次试算、不同网格和独立工况分配新目录。优先短英文作业名。模型和结果用副本处理，旧数据库若需升级，保留原版。不要在工作流或安装目录内提交求解。

## 建模、求解和判定

1. 从用户已有几何、模型和试验记录确定尺寸、单位、材料、方向、截面、约束、接触、加载区域及输出点。区分已知值和假设。已有 `.inp` 可直接作为输入，需同步其 include 文件。示例的材料、载荷与刚度校核范围只适用于示例。
2. 编写或调整脚本，用集合保留施力区、支座和测点，避免用会随重划网格改变的节点号。按用途申请场输出和历史输出。保存可编辑 `.cae` 与 `.inp` 后检查单元、载荷总量、方向和边界，避免脚本提交后又从命令行重复提交。
3. 例如在含 `Case01.inp` 的新目录执行 `& $abq job=Case01 cpus=1 interactive *> solve.log`。核对本次日志、`.sta` 终止状态、`.msg` 与 `.dat` 的警告和错误，确认 ODB 最终步、帧及目标载荷确实达到。失败时保留诊断，找到具体原因再重跑。单有 ODB 或退出码 0 不足以确认成功。
4. 依据问题核查支反力、力矩、位移方向和量级、网格敏感性。报告实测或假定的输入、求解版本、工况、单位、关键数值、校核结果与剩余限制，链接模型、结果和复算脚本。云图标明变量、分量、帧、单位和变形放大倍数。

## 读取已有结果

[extract_u.py](scripts/extract_u.py) 以只读方式提取时间域实数节点场 `U`。先确认集合归属、大小写和竖向分量。下例从正方形板的 `TIPMID` 取值，负 Z 向下。

~~~powershell
& $abq python (Join-Path $skill 'scripts/extract_u.py') --odb SquarePlate.odb --set TIPMID --step Bend --component U3 --down-negative --out tip.csv
~~~

- 默认选装配级单点集、全部分析步，`--instance PLATE-1` 改选实例级集合，`--all-nodes` 允许多点逐行输出。按实例名和节点号共同识别，绝不默认平均。缺字段、复数场、非时间步、节点不齐或同名输出会拒绝导出。
- 脚本只读已保存的场输出帧。用户需要更密的时程时，先查对应步的 `historyRegions` 和节点 `historyOutputs`。核对测点、分量及采样频率，不能把插值当作额外的计算帧。
- 成功须同时看到 `EXTRACT_U_OK rows=N` 和**新建** CSV，核对行数及末帧。`step_time` 为步内时间，`raw_u` 是原始分量，`signed_u` 仅在指定 `--down-negative` 时反号。单位沿用模型，未扣除任何基线。
- [云图示例](scripts/view_square.py) 固定读取示例的最后帧。处理其他模型时先改副本中的文件、步帧、变量、方向、相机与放大倍率，检查导出图的色标和视角。不要用图上放大后的几何读位移。
