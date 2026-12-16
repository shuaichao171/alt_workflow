# 正方形悬臂板的端到端验证

用于检查版本命令、CAE 建模、Standard 许可与求解、ODB 读数和绘图能否连通。该算例不代表任何真实样件。

## 运行

在 PowerShell 7 中进入**目标项目**。将 `$skill` 设为当前 `SKILL.md` 所在目录，取工作流索引实际指向的位置。输出目录应为尚不存在的新路径。

~~~powershell
$run = Join-Path (Get-Location) ('_ai_work/abaqus-square-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
& (Join-Path $skill 'scripts/run_square.ps1') -OutputDir $run -Refine
Get-Content -LiteralPath (Join-Path $run 'summary.json') -Raw
~~~

- 默认仅跑 `mesh20`，`-Refine` 再跑 `mesh40`。每次一核、依次求解。`-SkipPlot` 仅在无需云图时使用。
- 命令入口按 `-Abaqus` 参数、当前进程的 `ABAQUS_CMD`、工作流私有路径表的 `ABAQUS_CMD`、PATH 上的 `abq2020.bat` 顺序选取。指定路径失效时先查证版本，避免改用不同版本的默认命令。
- 每档都复制源码到独立子目录。仅在所有请求阶段通过后生成根目录 `summary.json`。若缺少汇总，先读失败阶段日志，保留原目录，在新目录重跑。日志可能包含本机路径及许可证信息，交付前按需脱敏。

| 阶段 | 代码或命令 | 应检查的输出 |
| --- | --- | --- |
| 建模 | [build_square.py](../scripts/build_square.py) | `SquarePlate.cae`、`SquarePlate.inp`、`model_ready.txt` |
| 求解 | `job=SquarePlate cpus=1 interactive` | `solve.log`、`.sta`、`.msg`、`.dat`、`SquarePlate.odb` |
| 校核 | [check_square.py](../scripts/check_square.py) | `checks.json` 的 `passed`、`nodes.csv`、`midline.csv` |
| 视口出图 | [view_square.py](../scripts/view_square.py) | `SquarePlate_U3.png`，核对图例和变形方向 |

在 `mesh20` 或 `mesh40` 目录按[主技能](../SKILL.md)的示例从 `TIPMID` 独立导出位移。本例只有一个静力增量，预期导出初始和末尾两帧。步内时间 0、1 表示加载进程，不能据此推断实际运动时长。可用同一测点的 `Tip-U3` 历史输出复核。要检查可编辑性，可在新会话打开生成的 CAE，核对 `Square` 模型、`Plate` 部件、`Bend` 分析步及 `SquarePlate` 作业。

## 可复查的量

XY 平面 100 × 100 × 1 mm，线弹性各向同性，E = 210000 MPa，ν = 0.30。x = 0 整边固支，x = 100 mm 整边沿负 Z 施加总计 1 N 的均布线载。每边 n 等分时，内部边节点各承担 1/n N，端点各承担 1/(2n) N。两个端点共计一份，总力随加密保持不变。采用 S4R、线性静力、不计自重。

2026-12-16 在 Windows、Abaqus 2020、Python 2.7.15 下实测，以下是复核参考值。

| 网格 | 节点数 | 自由边中点 U3 / mm | 两角 U3 / mm | 固端 RF3 / N | 固端 My / (N·mm) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 × 20 | 441 | −0.180632 | −0.176109 | +1 | −100 |
| 40 × 40 | 1681 | −0.180720 | −0.176215 | +1 | −100 |

自由边中点在 (100, 50, 0) mm。以细网格为分母，中点 U3 相对差约 0.04852%。固定端位移应接近零，两个自由角点应对称。云图将变形几何放大 100 倍，数值及图例仍为实际 U3，单位 mm。

校核脚本对单实例、节点集、总载荷、反力矩和合理位移范围有本例专用假设。改变材料、结构或工况后，应重新制定判据。两档网格差只反映这两个网格下的中点结果，不能据此判定其他问题的网格已收敛。
