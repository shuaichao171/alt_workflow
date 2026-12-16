# Windows 上的 Abaqus 启动与排障

先区分用户点击的入口、CAE 内核和求解器。图形界面能打开不能证明求解成功，命令行测试成功也不能代替对原快捷方式的检查。

## 确认实际入口

1. 查[本机路径表](../../../private/paths.md)。`ABAQUS_CMD` 是选定版本的命令，`ABAQUS_CAE_LAUNCHER` 是安装目录中的图形启动包装脚本，`ABAQUS_WORK_DIR` 是本机无项目启动时使用的可写目录。多个版本可能同时留有快捷方式和批处理，逐级检查目标是否存在。
2. 对给定的 `.lnk`，先验证文件存在，再读取目标、参数和起始位置。下面的 `$linkPath` 为用户指出的具体快捷方式。不要将用户的项目路径或许可证信息写回技能。

~~~powershell
Get-Command abaqus.bat -All -ErrorAction SilentlyContinue | Select-Object Source
$linkFile = Get-Item -LiteralPath $linkPath -ErrorAction Stop
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName)
$link | Select-Object TargetPath, Arguments, WorkingDirectory
Test-Path -LiteralPath $link.TargetPath -PathType Leaf
~~~

3. 从新的可写目录运行 `& $abq information=release`。确认实际版本及路径，检查内置解释器。需要区分界面和内核问题时先用 `cae noGUI=probe.py` 在独立目录运行最小脚本。以下代码只报告模型数量。用本次新生成的文件确认执行已到达脚本末端。

~~~python
from abaqus import mdb
with open('kernel_ok.txt', 'w') as f:
    f.write('Models: %d\n' % len(mdb.models))
~~~

## 根据第一条具体错误处理

| 现象 | 处理 |
| --- | --- |
| `Command line option "job" must have a value` | 查看是否直接双击了只转发 `%*` 的批处理。用版本命令加 `cae` 启动图形界面。提交分析作业时才需要指定真实作业名。 |
| 已取得许可，随后 `IOError: abaqus.rpy.N: Permission denied` | 查启动时所在目录、已有回放文件的只读属性和占用。起始位置为空时可能继承系统目录。优先用起始位置明确的用户快捷方式，指向可写工作目录。无需删除系统目录下的旧记录或提升系统目录权限。 |
| 找得到快捷方式或版本命令，但目标程序不存在 | 检查包装脚本最终调用的程序、安装位置和版本。仅在用户允许时更换版本。不要把残留注册项当成可用安装。 |
| 许可检出失败 | 分开看 CAE 与 Standard 的检出消息。记录报错阶段，按用户实际授权环境核对许可可用性，不修改授权机制。 |
| 内核启动成功，作业或出图失败 | 分开查看建模、输入处理、求解、读取和图形阶段。校验脚本语法、输出路径、帧与场变量。图像成功时还需检查单位、色标、遮挡和变形倍率。 |
| 残留 `.lck` 或结果文件正被写入 | 先确认是否仍有求解或 CAE 窗口使用该作业。保留现有数据，优先在新目录使用新的作业名。 |

## 本机复盘与验证

2026-12-16 在 Windows 的 Abaqus 2020 上验证过两个不同入口。无参数双击 `launcher.bat` 曾报缺少 job。开始菜单的快捷方式传入 `cae || pause`，但起始位置为空，曾在已检出许可后因系统目录的回放文件无法写入而退出。本机修复过包装脚本，软件更新后应重新确认。不要在其他环境自动复制这项修改。

用户要求修复指定入口时，优先选择可逆的小范围处理。确需更改启动器，先备份并核对原始内容。只给无参或从受保护目录启动的纯 `cae` 调用设置可写工作目录。保留项目快捷方式的起始目录及带参命令的所有参数、引号、原工作目录和返回码。修复后分别核对原入口、项目入口、版本查询和 noGUI 脚本。确认 CAE 已进入开始任务或建模页，新的 `abaqus.rpy` 落在预期目录，原系统目录文件未变。仅清理自己开的测试实例。

本机曾遇到脚本抛出异常但外层批处理返回 0。每次使用新输出目录，同时检查本次日志、文件和数值，不让陈旧产物或空文件通过验收。
