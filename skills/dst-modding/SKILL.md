---
name: dst-modding
description: 制作《饥荒》及《饥荒联机版》模组、人物动画、动作与贴图，调试、隔离测试或移植到单机版。做人物动作、角色动画或模仿某个动作梗时，默认先解包原版参考，沿用现有玩家外观。
---

# 《饥荒》开发

> 何时使用：制作《饥荒》/《饥荒联机版》模组、动作、贴图，调试测试或移植。给玩家做人物动画时，从[现有玩家动作](animation/07-现有玩家动作.md)开始。

下文的大写占位名（如 `DST_DATA_DIR`）对应的实际路径记录在 [../../private/paths.md](../../private/paths.md)。

## 游戏目录

- **《饥荒联机版》数据目录**：`DST_DATA_DIR`
- **《饥荒》单机版目录**：`DS_GAME_DIR`

## 日志位置

- **《饥荒联机版》客户端日志**：`DST_CLIENT_LOG`
- **主机日志和洞穴日志**：与客户端日志位于同级目录。
- **《饥荒》单机版日志**：`DS_LOG`。

## 联机版 → 单机版移植

- 把《饥荒联机版》的角色、技能树、物品、界面、音效移植到《饥荒》单机版（Base / RoG / SW / Hamlet），或修复、审查、测试已有的单机移植模组时，使用 [ds-porting/README.md](ds-porting/README.md)，按其中的文件分工只读当前需要的部分。
- 写或审查移植代码前必读其中的 [02-API差异速查](ds-porting/02-API差异速查.md)（必读核心，控制在 10 KB 内）；启动单机游戏、操作存档前必读 [06-测试与存档安全](ds-porting/06-测试与存档安全.md)。[02b-API细节检索](ds-porting/02b-API细节检索.md) 和 [07-常见坑速查](ds-porting/07-常见坑速查.md) 只按关键词/报错检索，**不要整篇通读**。
- mod-skills 以联机版源码为基线，移植时只用来理解联机版一侧的原始设计，单机一侧的写法以 ds-porting 和单机源码为准。
- 每完成一个移植或修完一个新坑，按 [08-案例索引](ds-porting/08-案例索引.md) 末尾的说明维护经验：先查重并就地合并，被推翻的旧结论直接改正或删除，保持 `02` 精简必读。

## 模组开发

- 编写《饥荒》模组前，必须根据具体内容选择并使用对应的技能。
- 《饥荒》模组技能目录：[mod-skills/](mod-skills/)，分类速查见 [mod-skills/SKILL-CATALOG.md](mod-skills/SKILL-CATALOG.md)。
- 根据当前任务从该目录中选择最少数量的相关 Skill；采取任务行动前，完整读取每个选中 Skill 的 `SKILL.md`。
- 不要读取与当前任务无关的其他 Skill。后续任务的内容发生变化时，重新判断需要使用的 Skill。
- Skill 里的源码与工具路径用 `DST_DATA_DIR`、`DST_GAME_HOME` 占位；其中的 PowerShell 脚本先读同名环境变量，也可用 `-Root` 显式传入。

## 工坊上传

- 只有用户明确要求上传/发布，或需要只读查询工坊时，才使用 [../steam-workshop-upload/SKILL.md](../steam-workshop-upload/SKILL.md)；授权条件以 [rules/40-workshop-upload.md](../../rules/40-workshop-upload.md) 为准。仅开发模组时不加载上传技能，也不追加发布步骤。

## 无头测试与隔离客户端测试

- 用户要求《饥荒联机版》无头测试、客户端测试、UI/贴图/动画验证、专服验证或自动运行游戏回归时，使用 [mod-skills/dst-dedicated-server-testing/SKILL.md](mod-skills/dst-dedicated-server-testing/SKILL.md)。
- 修改影响引擎运行的逻辑（如组件、动作、AI、状态机、碰撞、存档、世界生成）时，按该技能选择相关无头用例；执行前完整阅读其通用流程。纯文档、静态资源修改按实际需要验证。
- 单分片离线回归直接用该技能的 `scripts/dst_headless_run.py`（快照 → 独立集群 → 行为脚本 → 判定 → 清理），只需写行为脚本；改动后先跑 `mod-skills/dst-debugging-testing/scripts/dst_lua_check.py` 做语法和组件方法静态检查。
- 通用流程见 [mod-skills/dst-dedicated-server-testing/references/headless-workflow.md](mod-skills/dst-dedicated-server-testing/references/headless-workflow.md)，覆盖隔离环境、场景驱动、结果判定、修复复测与进程清理。具体用例由当前模组定义。
- 纯客户端模组、UI、客户端↔服务端 RPC、物品栏/制作栏贴图、手持贴图、地面动画与贴地，用该技能的 `scripts/dst_client_run.py` 做隔离客户端测试：在无头专服之外以独立存储启动图形客户端，自动进服、跑两端行为脚本、断言并截图，结束清理，不改本机存档、设置和模组启用列表。执行前完整读 [mod-skills/dst-dedicated-server-testing/references/client-workflow.md](mod-skills/dst-dedicated-server-testing/references/client-workflow.md)；截图观感交给人工或识图子代理 `vision` 复核。运行会开一个游戏窗口，可与你正在玩的客户端并存（不激活、置底、归还焦点、低优先级），需 Steam 已登录。
- 无头测试不能验收贴图显示、界面、真实客户端预测或网络同步；这些用隔离客户端测试补测，多人与真实网络延迟仍需手工客户端验证，并明确未执行项。《饥荒》单机版没有专服，不套用联机版专服命令，改用游戏内自动测试模组，见 [ds-porting/06-测试与存档安全](ds-porting/06-测试与存档安全.md)。
- Windows 单机测试需要减少声音干扰时，可按 [06 第 5 节](ds-porting/06-测试与存档安全.md#5-单机测试可选静音windows) 接入按应用静音和原状态恢复。

## 饥荒动作制作

- 先读[动作流程入口](animation/README.md)和 [00-注意事项](animation/00-注意事项.md)，按用户要改变的对象选路线。
- **“饥荒人物动画”“角色动作”“人物能用的动作”默认给现有玩家加动作**，直接读 [07-现有玩家动作](animation/07-现有玩家动作.md)。提到其他游戏、人物、视频或梗时提取动作节奏和姿势。先查播放调用、实际解包同形态原版待机或近似动作，再排关键帧。沿用玩家的 Bank、当前 Build 与换装。没有新增美术需求时跳过人物设计、三视图、拆件生图和新人物注册。
  - 从[二进制资产工具的查帧与解包示例](../dst-asset-tools/SKILL.md#玩家动作查帧与解包)开始，按 [SCML 动作制作](mod-skills/dst-make-scml-animation/SKILL.md)检查轨道。需要接入时查[动画、Build 与图集](mod-skills/dst-assets-animation-atlas/SKILL.md)，实机按上节选测试流程。
  - 按资源需求选案例。只动现有分件先看[回眸撩发闪避](../../references/dst/player-actions/hair-dodge.md)，默认交付仅含 `anim.bin` 的动作包。新增专属道具再看[玩家射箭](../../references/dst/player-actions/bow-attack.md)，只为新增部件制作贴图和 Build。帧数、触发方式与测试结果不可照搬。
- 制作**新人物外观或新生物**时走 01、02 的外观与拆件流程。只有换皮需求时先查[玩家 Build 兼容要点](mod-skills/dst-character-parts/references/player-build-compatibility.md)。
- 相关工具（ktools、FMOD Designer、动画贴图打包工具、OpenSpine 等）路径见 `private/paths.md`。
- animation/ 流程按可独立发布设计，内部用 `*_HOME` 环境变量名引用工具路径；在本工作流内使用时按下表映射到 `private/paths.md` 的占位名取实际路径：

  | animation/ 里的名字 | `private/paths.md` 占位名 |
  | --- | --- |
  | `OPENSPINE_HOME` | `OPENSPINE_DIR` |
  | `DST_MOD_TOOLS_HOME` | `DST_MOD_TOOLS_DIR` |
  | `DST_GAME_HOME` | `DST_GAME_HOME`（同名条目） |
  | `DST_SCML_ANALYZER` | `DST_SCML_ANALYZER`（同名条目） |

> `mod-skills/` 是独立的 Git 仓库（子模块），在其目录里提交、推送；`animation/` 和 `ds-porting/` 是本工作流的普通文件。

## 贴图与美术

- 生成或改画模组贴图时，按[生成/编辑位图](../image-gen/SKILL.md)使用 ImageGen 生成位图素材，并按 mod-skills 的 `dst-texture-style` 把风格要求写进提示词。根据三视图制作角色贴图时，三视图是唯一的外观参考，按需要生成各朝向和透明分件；原版角色素材只提供位置、肢体大致大小和摆放形状，不作画面参考（规则见人物拆件技能「原版参考的使用边界」）。
- SVG、Canvas 和其他程序绘图仅在用户明确要求相应画源时用于绘制贴图主体。生图后的裁剪、对齐、合成预览和打包可以用脚本完成。维护既有 Canvas 画源或校样时，参照[饥荒手绘美术](../dst-canvas-art/SKILL.md)。
- 解析、转换 `.tex`、`build.bin`、`anim.bin`，或打包图集，用 [../dst-asset-tools/SKILL.md](../dst-asset-tools/SKILL.md)。

## 全局对象访问

- 直接访问 `GLOBAL.XXXX` 可能触发《饥荒》的 `__STRICT` 检查并导致报错。
- 访问全局对象前，应先确认目标字段存在，并根据具体场景采用安全的访问方式。
