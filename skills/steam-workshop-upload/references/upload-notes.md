# 上传器经验整理

来源：KleiWorkshopUploader v2.8 的上传、查询与文件暂存代码，2026-10-29 提取；此技能保留该部分源码及 MulanPSL-2.0 许可，移除了 WinForms 界面、图片浏览和删除功能，保留命令行只读列表用于按名称寻找目标。

## 接口与依赖

| 项目 | 联机版 | 单机版 |
| --- | --- | --- |
| 目标 AppID | `322330` | `219740` |
| 提交接口 | Steam UGC：CreateItem / StartItemUpdate / SubmitItemUpdate | RemoteStorage：PublishWorkshopFile / CommitPublishedFileUpdate |
| 上传内容 | 文件目录，重新生成根目录 `mod.manifest` | 根部直接包含模组文件的 ZIP，保留已有 `mod.manifest` |
| 版本 | `modinfo.lua` 的 version → metadata 与 version Tags | version Tags；兼容性 Tags 从 modinfo 同步 |
| 更新说明 | 支持 change_note | 旧接口忽略更新说明 |

- Steamworks 初始化使用**工具 AppID `245850`**，目标游戏 ID 另行传递。不能简单把 `steam_appid.txt` 换成目标游戏 ID。
- 只读列表同样使用 creator AppID `245850`，consumer AppID 为游戏；实测旧接口把游戏 ID 当 creator 会使 CreateQueryUserUGCRequest 失败。分页遍历所有结果，中英文查询后按 ID 去重；返回结果还校验当前账号和目标游戏。
- 原生 DLL 为 x86，所以命令行也编译为 x86。单文件程序仍需要 .NET 10 x86 运行时；配套 `steam_api.dll` 已随技能放在 `assets/win-x86/`，脚本自动复制。精简核心不依赖 Windows Forms/Windows Desktop Runtime。
- 内置 DLL 与 v2.8 上传器使用的文件一致，SHA-256：`D99D425793F588FBC15F91C7765977CDD642B477BE01DAC41C0388AB6A5D492D`。
- Steam 必须在线登录且具有相应游戏、工具与物品发布权限。中文标题简介通过 UTF-8 原生封送传递。
- 单机版 RemoteStorage 写入并分享文件时，旧接口可能返回 FileNotFound 或 Busy，这时改用唯一远程文件名重试一次。分享在提交之前，重试不会重复发布。提交回调异常可能已提交，必须查询结果后判断。
  - 实测（2026-11-07）：连续上传三个单机模组时，第三个对固定文件名 `mod_publish_data_file.zip` 的 FileShare 一直返回 Busy（偶尔是 NotLoggedOn），重启 Steam、等几分钟都没用。改用唯一文件名后一次就成功了。
  - 同一次上传里，`CommitPublishedFileUpdate` 回调被标记为失败，但二次检查确认已经提交成功。所以回调失败不等于没提交，以回查结果为准。
  - 单机只改可见性（私有→公开，2026-11-08 沃特）：工具要求至少开一个更新项，只能连同不变的标题简介一起提交；内容没变时工坊更新时间不推进，工具报“未能确认生效”并退出 1，但 `list` 回查 `visibility` 已经变成 0。这种情况用 `list` 核对可见性，不要重复提交。
  - 判断是否进入工坊发布边界应看 schema 2 的 `submission_state`，并检查 `previous_receipt`。只有**本次** `not_started` 说明本次尚未调用创建/提交接口；旧版本的 `submitted=false` 写入时机太晚，不能提供此证明。`unknown` / `request_sent` 都先回查，不能直接重发。
  - 历史实测（2026-11-09，连续更新五个单机模组）：20 MB 的包在 FileShare 返回 `Timeout`。查 `Steam/logs/cloud_log.txt` 的 `[AppID 245850]` 行，原因是 UGC 的 HTTP 上传（`steamugcquincy.blob.core.windows.net`）60 秒超时，当时上行约 210 KB/s。之后 Steam 会自动重新同步这个文件，同步期间所有上传的 `FileWrite` 都直接失败（看起来像配额满了，其实不是）。当时在 `inspect` 确认版本没变、cloud_log 出现 `Upload complete` 后逐个重试成功。该案例中的旧 `submitted=false` 不能独立证明未提交；当前应结合新回执的阶段、完整历史与实际回查判断，不并发或连续重试。
  - 从 Git Bash 调 `powershell`（5.x）运行 `workshop.ps1` 会被执行策略拦截；用 pwsh 7 运行。

## 文件规则

- 官方规则只把 `.illegaldummyformat` 当作非法扩展名；**不会禁止 DLL、EXE、BAT、CMD、PS1、ZIP 等格式**。
- 冗余格式仅为小写 `.png`、`.jpg`、`.jpeg`、`.gif`、`.bmp`、`.fla`、`.scml`、`.mp3`、`.wav`，比较区分大小写。`upload_redundant_files=true` 可包含它们；包含/排除规则仍生效。
- 跳过点开头的文件/目录、符号链接和目录联接。工作流另外排除 `_ai_work/` 及本次任务目录，避免把构建和快照递归装进上传内容。
- AI 的文件选择与官方格式过滤分别生效：先决定本次需要什么，再生成快照。可用 `include` 给出完整文件列表，不需要复制整个软件或修改源模组。
- 联机版 `mod.manifest` 是二进制：ASCII `MNFS`、小端 uint32 版本 `1`、条目数、逐项 SDBM 哈希。哈希输入为实际暂存文件相对路径的**小写 UTF-8**，用 `/` 分隔；不包含 manifest 自身。先当前目录文件，再递归子目录，每层按忽略大小写的文件名排序。
- 单机 ZIP 不增加外层模组目录。生成物只存在任务工作目录；不修改源模组清单。

## 不能省略的检查

- 所有工坊写入必须有本次任务中用户明确的上传指令；开发、打包、查 ID 或仅确认 ID 不算。执行入口先检查独立 upload_authorization（缺少或不匹配返回 `5`），再检查列表目标确认；force 均不绕过。JSON 记录不能证明真实意图，AI 必须核实原始对话及条件。
- 上传前确认游戏、物品 ID、版本、实际文件与更新开关；更新时尽量保留已有标题简介、封面、可见性和普通 Tags。
- Tags 的逐条读取有任何失败即为未知，不把固定长度的详情 Tags 字符串当完整后备；同轮双语失败或冲突也不会被另一成功结果掩盖。自动合并前必须完整，显式替换时由任务提供完整数组；原生上传核心另设标签准备标记，未经完整性处理不能覆盖。
- `modinfo.lua` 仅静态读取字符串和布尔字面量，不执行 Lua。计算或引用变量的版本需由 AI 核实后在任务里显式提供；显式版本不得与可读字面版本冲突。
- Steam 预览图控制在 1 MiB 内，且只在要求更新封面时提交；封面可以独立于模组内容过滤规则。
- 需要找 ID 时，`list` 读取当前账号已发布列表（分页、双语、去重），按名称给出候选；列表取得的目标必须得到本次任务的用户明确确认。提交后回查直接按物品 ID 查询，检查更新时间推进、版本、可见性与预期 Tags，最多查三次，不重复读取完整列表。
- 若 Steam 要求接受法律协议，或提交后查不到新版本，应报告待确认状态；查询重试和重复上传是不同操作。新建得到 ID 后先落回执，避免因为后续失败重复创建。
- 失败后保留任务 JSON、计划、快照、日志和回执；无需重新填写标题简介或更新说明。
- 四个发布边界（联机 CreateItem/SubmitItemUpdate，单机 PublishWorkshopFile/CommitPublishedFileUpdate）在调用前先写 `unknown`，取得有效句柄后写 `request_sent`；等待超时、回调读取/结果失败不会退回 `not_started`。已知新建 ID 会先保存，即使后续内容提交失败也保留。FileWrite/FileShare 是准备阶段，不是工坊发布；准备失败时本次可为 `not_started`，但并不表示没有任何 Steam Cloud 写入。

## 本次验证范围

离线测试覆盖文件规则、路径/链接处理、中文路径、DST manifest、DS manifest 保留、源文件与快照变更检测；上传授权覆盖缺失、pending、操作/游戏/ID 不匹配、指令为空，以及仅确认 ID、新建、只改元数据和 force 均不能绕过的情况；列表目标覆盖缺少确认、待确认和游戏/ID 不匹配。有效记录的正向路径通过故意失效的计划在访问 Steam 前停止。原生接口曾通过已有物品详情、本人单机/联机已发布列表、名称匹配查询验证；没有为了接入工作流向 Steam 发布或更新物品。实际提交逻辑沿用原上传器核心，下一次用户授权发布时再验收真实提交与回查。2026-11-07 起，单机版 FileShare 遇到 Busy 时也会换唯一文件名重试：改完后离线测试 48 项全部通过，并在一次用户授权的真实单机更新中验证过，触发了换名，回查结果为 verified。

需要回归这些行为时，从任意目录运行下面的测试；`$testWorkspace` 应指向目标项目的 `_ai_work/` 子目录，测试不会提交 Steam 更新：

```powershell
& "$workflowRoot/skills/steam-workshop-upload/tests/offline.ps1" -Workspace $testWorkspace
```

发布状态和 Tags 保护的离线回归使用相同 C# 源码的 AnyCPU 测试宿主，并阻断所有原生 DLL 加载。只使用已安装的 .NET 10 SDK 与本地缓存，NuGet 包源为空；不会登录、查询或提交 Steam：

```powershell
& "$workflowRoot/skills/steam-workshop-upload/tests/logic.ps1" -Workspace $testWorkspace
```

该入口还运行既有 CLI 离线用例；它不代替原版 x86 构建、Steam ABI、实际回调及工坊回查验证。`confirmed` 的复查范围仍限当前实现，不等于逐项确认全部元数据变更。
