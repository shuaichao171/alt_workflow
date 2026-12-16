# 技能路由表

根据当前任务内容，选择覆盖任务所需的最少技能；动手前完整读取选中技能的 `SKILL.md`，参考资料只按需读取。无匹配项时直接使用现有能力，不硬套技能。任务内容变化时重新判断，已读且仍在上下文中的未变内容无需重复加载。

| 技能 | 何时使用 | 文件 |
| --- | --- | --- |
| 视频制作（探索中） | 使用实录、图片或代码动画剪视频、加字幕和配乐，或用 Remotion 预览与导出成片；没有素材时用代码画面 + 字幕 + 代码合成音效与配乐做讲解/纪录类短片（如人物生平、技术史、游戏机制；默认不配音） | [video-production/SKILL.md](video-production/SKILL.md) |
| 生成/编辑位图 | 需要制作或修改位图时使用 ImageGen，包括《饥荒》/《饥荒联机版》的模组贴图、角色分件和图标。给已有玩家做动作先走下方「《饥荒》开发」，只对确需新增或改画的素材使用本项。有三视图或设定图时，作为生图参考。Codex 优先使用宿主 `imagegen` 技能和内置 `image_gen` 工具。 | [image-gen/SKILL.md](image-gen/SKILL.md) |
| Chrome CDP 直连 | 在 Windows 上操作用户的真实 Chrome、复用现有标签页或登录态，或用户明确要求 CDP／不使用 computer-use 或 MCP server | [chrome-cdp/SKILL.md](chrome-cdp/SKILL.md) |
| Windows 应用跨桌面启动 | 用户明确要求在另一个虚拟桌面启动应用，或启动后立即移走窗口；普通启动不自动移动 | [windows-app-launch/SKILL.md](windows-app-launch/SKILL.md) |
| 饥荒工坊上传 | 用户明确要求上传、发布或更新《饥荒》/《饥荒联机版》工坊物品，或需要只读查询本人已发布列表/ID（授权规则见 rules/40） | [steam-workshop-upload/SKILL.md](steam-workshop-upload/SKILL.md) |
| 《饥荒》开发 | 制作《饥荒》/《饥荒联机版》模组、动作、贴图，调试日志、无头测试、隔离客户端测试（客户端模组/UI/RPC/贴图动画截图），或将联机版内容移植到单机版、修复和测试移植模组（含 48 个模组专项技能）。**“饥荒人物动画”“做人物动作”“给玩家加动作”“照原版 idle 做”“照某游戏的梗做闪避”默认走现有玩家动作流程，先解包原版参考，保留当前玩家外观。** | [dst-modding/SKILL.md](dst-modding/SKILL.md) |
| 饥荒手绘美术 | 用户明确要求用 JS + Canvas 2D 手绘、维护既有 Canvas 画源，或需要按游戏视距校样现有美术。常规贴图制作走「生成/编辑位图」。 | [dst-canvas-art/SKILL.md](dst-canvas-art/SKILL.md) |
| 《饥荒》二进制资产 | 查帧、解包原版玩家动作、验收纯动作包，或需要解析、修改或转换《饥荒》动画/贴图/音频/声音工程二进制文件（anim.bin、build.bin、.tex、.fsb、.fev），或 Klei 哈希反查、碰撞重算、图集打包、资源名提取，或 SCML↔动画 zip 互转（Spriter 工程与游戏包互导，含无 GUI 打包/反编译工程） | [dst-asset-tools/SKILL.md](dst-asset-tools/SKILL.md) |
| 服务器运维 | 新增服务器、维护多服务器清单与服务归属，或在远程服务器上部署/更新服务、迁移容器与账号数据、备份回滚、改 Nginx/宝塔配置、只读巡检与排障 | [server-ops/SKILL.md](server-ops/SKILL.md) |
| 安卓模拟器 | 需要在安卓环境安装/运行 APK、adb 调试、抓 logcat、截图、root 读写应用数据或 frida 动态分析，且用户没指定真机或雷电模拟器（默认用本机 Android Studio AVD） | [android-emulator/SKILL.md](android-emulator/SKILL.md) |
| 逆向分析 | 任务结论依赖无源码的已发布产物：反编译/分析二进制、安装包（APK/IPA/DMG/MSIX）、Electron/ASAR/打包 JS、.NET 程序集、固件、HAR 抓包，或已发布版本行为对比；用前检测本会话有无 rea 工具（MCP 优先，CLI 回退）。**有完整源码的普通分析不用** | [rea/SKILL.md](rea/SKILL.md) |
| Abaqus 有限元仿真 | 使用 Abaqus/CAE 建模、提交或核查有限元作业、提取 ODB 位移与云图、对比静载试验，或排查 Abaqus 启动和求解报错。仅讨论力学理论或处理实验照片时无需启用。 | [abaqus-simulation/SKILL.md](abaqus-simulation/SKILL.md) |
| Origin 画图 | 需要用 Origin 画科研/论文曲线图（统一默认样式批量出图、重绘旧图），或从 .opju/.opj 导出数据和图，或抽取 PPT/Word 内嵌的 Origin 图及数据 | [origin-plot/SKILL.md](origin-plot/SKILL.md) |

> 新增技能：复制 [_template/](_template/) 为新目录，填写 `SKILL.md`，然后在上表加一行。
> 「何时使用」写清触发条件，AI 只靠这一列判断要不要读该技能。
