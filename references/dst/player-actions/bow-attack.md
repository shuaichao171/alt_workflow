# 玩家射箭动作复盘

《饥荒联机版》Windows 构建 765779，2026-12-12。复盘对象为普通地面玩家的一次性动作 `tf_bow_attack`。以后做别的动作，先用[现有玩家动作流程和开工模板](../../../skills/dst-modding/animation/07-现有玩家动作.md)。下文的帧数、姿势、资源名和测试结果只属于本例。

**最先解决的问题是换人。** 玩家换角色、戴帽、穿甲后，动作仍要成立。把工作拆成两部分。原版参考回答“引擎怎样把这个玩家拼起来”，新关键帧回答“怎样让人从四个方向都能看懂这个动作”。人物外观归玩家，动作包只增加运动和独有的道具图。

## 1. 为什么选这两个参考

在本机 `DST_DATA_DIR` 下核对原版脚本与资源。先看 `prefabs/player_common.lua` 的四向设置、`SetBank("wilson")` 和 `SetBuild(name)`，再查 `SGwilson.lua`、`SGwilson_client.lua` 的播放调用及 `prefabs/hats.lua` 的换装逻辑。

| 参考 | 实际查到的内容 | 用途 |
|---|---|---|
| `anim/player_idles.zip` | 只有 `anim.bin`。`idle_loop` 每向 66 帧、30 Hz | 确定正常站姿、身体比例、脚底位置、换装通道和收势基准 |
| `anim/wilson.zip` | 只有人物 Build 和图集 | 配合动作包读取画布、真实帧号和原点。游戏内仍使用所选玩家自己的 Build |
| `anim/player_actions_slingshot.zip` | `slingshot_pre` 每向 11 帧、`slingshot` 每向 15 帧。自带 Build 只有两个沙尘特效 symbol | 观察双臂何时分开、前后遮挡如何改变，核对状态图的动作分段 |
| `anim/player_bow.zip` | `bow_pre`、`bow_loop`、`bow_pst` 对应鞠躬。服务端 `bow` 状态里能看到向王室行礼的条件 | 排除同名误判。搜索候选时，回到实际播放者和状态用途核实 |

先按[查帧与解包示例](../../../skills/dst-asset-tools/SKILL.md#玩家动作查帧与解包)解出待机，换包后再查双手参考。以下命令沿用示例里已设置的 `$animDir` 和 `$hero`，工作目录为 `skills/dst-asset-tools/`。

```powershell
$twoHands = Join-Path $animDir 'player_actions_slingshot.zip'
python tools/action_reference.py $twoHands --anim slingshot_pre --build-zip $hero
$raw = python tools/action_reference.py $twoHands --anim slingshot --build-zip $hero --frame 0 --frame 7 --frame 14
if ($LASTEXITCODE -ne 0) { throw '双手参考查帧失败' }
$side = ($raw | ConvertFrom-Json).variants | Where-Object { $_.facing -eq 5 }
$side.poses[1].elements | Where-Object { $_.layer -in 'ARM_normal','ARM_carry' } |
    Select-Object layer,occurrence,symbol,symbol_frame,z_index,matrix
```

**值得记住的一帧**。原版侧面 `idle_loop` 的 F0 有 45 个元素。名为 `hand` 的层上有 `torso` 和 `torso_pelvis`，`Layer 66` 上是 `face` 的第 4 号图，`ARM_carry` 同时保留多件手臂素材和 `swap_object`。按层名猜身体部位，或把同名层存成一个字典值，都会丢信息。核对素材语义、挂点、同层序号和画面，再建自己的骨架。

## 2. 先让动作在小尺寸下读得懂

先排待机、下沉、双手靠拢、轮廓展开、停顿、突变和回收几个姿势。先看侧面两手间距、重心和留白，再分别处理正背面缩短。为避免背面道具被帽沿遮住，把相关控制点一起移到轮廓外，保持接点一致。只挪道具图片会让手掌和道具分离。

| 帧号 | 画面目标 | 检查点 |
|---|---|---|
| F0–4 | 从待机下沉 | 前一段切入无跳动，头、衣装和髋部一起响应 |
| F5–10 | 道具升起、双手靠拢 | F6 起让手与道具图层共享接触点 |
| F11–15 | 两手拉开，重心后移 | 侧面轮廓展开，正背面仍能分清前后手 |
| F16–17 | 满弓短停 | 给玩家时间辨认主姿势，检查帽子遮挡和手腕连续性 |
| F18 | 离弦，600 ms | 画面突变与事件对齐，手部从这里转入独立回收轨迹 |
| F19–23 | 短促回弹 | 幅度逐次减小，头部、发辫和尾部稍迟跟进 |
| F24–35 | 收势 | 恢复脚位和待机轮廓，退出后重新看到当前持物 |

每向 36 帧，30 Hz，时长 1.2 秒。末姿从 1.1667 秒起保持一帧，不导出 F36。原生向右的 `side` 掩码为 `0x05`，向左整体镜像。正面 `down` 为 `0x08`，背面 `up` 为 `0x02`。三条动画共用事件时刻，正背有独立的姿势和遮挡。调用基名 `tf_bow_attack`，由引擎选择方向。

## 3. 按接触关系建骨架，按来源拆资源

- 支撑脚保持接地，另一脚在 F1–7 跨步、F28–34 收步。两条腿用 IK 控制，原版的一段腿图仍按髋踝连线配准。检查鞋底实际顶点，单看目标坐标会漏掉脚图旋转。
- 头、脸、发型、帽子共用头部控制。按正、侧、背顺序，基础头图和帽位用 0、1、2，躯干用 0、3、6。面部基准为 0、4，背面省略。眨眼另选图。换个动作或人物仍要重新查可用帧。
- 通过肩、肘、腕、手心和道具挂点控制双手。一侧的五个 `ARM_normal` 对象烘焙时另发同变换的 `ARM_carry`，由原装备逻辑选一组。此段双手被占用，省去普通 `swap_object` 的绘制引用，实际物品仍在装备栏。
- 新增的上、下弓图分别转动，两段弦共用一张图和相接的端点。箭图只在 F6–20 可见。用独立的闪光强调 F18。道具和玩家共用动作时间轴，保持接触的帧段从同一组坐标求姿势。
- 可编辑母版使用 OpenSpine 原生采样，保存重开后比较骨骼和附件四角。SCML 由 XML 接口逐帧烘焙，毫秒按绝对帧号取整。源工程用几何示意图和透明换装通道。编译中间包的 `animation.xml` 保留人物与道具的全部活动引用，`build.xml` 和 PNG 只收 `tf_upper`、`tf_lower`、`tf_cord`、`tf_shaft`、`tf_glint`。
- 本例用官方 `buildanimation.py` 编译后读回 ANIM v4、BILD v6 与 TEX。导出中间层时按 SCML 的 `z_index` 从高到低写，读回再对照实际遮挡。复核三个方向各 36 帧、4,920 个对象引用、真实人物原点和贴图。不可把包含示意图的全量 SCML 直接当作最终人物 Build。

## 4. 在游戏中怎样播放和验收

资源声明为 `Asset("ANIM", "anim/tf_bow.zip")`。下方是本例已有玩家 State 的调用位置，需配合对应资源和退出处理。

```lua
-- onenter
inst.AnimState:AddOverrideBuild("tf_bow")
inst.AnimState:PlayAnimation("tf_bow_attack", false)

-- onexit，正常结束、打断与超时均从这里清理该状态启用的覆盖
inst.AnimState:ClearOverrideBuild("tf_bow")
```

试播模组的 `/tfbow` 只负责请求表演。服务端状态在 `TimeEvent(18 * FRAMES, ...)` 发一次 `tf_bow_release`，动画里同帧有 `tf_release` 标记。两者各有用途，接入玩法时只选一个逻辑入口。原试播未增加物品、伤害或实体投射物。另接实体时还要核对 F18–20 是否会重复显示。

| 实测发现 | 下次怎么查 |
|---|---|
| 戴帽后头部消失 | 同时看头部素材、`HEAD_HAT` 等活动层、帽子回调和画面。补齐缺失的戴帽通道后，换装重测 |
| 请求已发出，状态还没进入 | 等实际 StateGraph 进入后再计时。完整播放检查一次通知，提前打断检查零次，后段打断检查无重复 |
| 客户端刚定帧就被服务端覆盖 | 常速用例单测时间。定帧用例由隔离服务端保持姿势，客户端在截图前后复核动画名和实际帧号 |
| 世界画面被出生门或界面挡住 | 在隔离世界的空地复测。UIAnim 四向采样看方向与逐帧节奏，世界玩家验收换装、切入和恢复。相机旋转后复查屏幕实际朝向 |

**验证范围**。19 套默认人物 Build 做过离线帧号、原点和可用部件接缝检查。隔离客户端连接本地专服时，`wilson` 用例通过 306 项断言，`willow` 换装与定帧用例通过 73 项。未覆盖互联网多人延迟、骑乘、特殊变身和任意工坊自定义骨架。新任务根据当前授权与资源重新验证。

## 5. 换一个需求，哪些决定要重做

整理工作流时，用同版原包和 `willow.zip` 又做了两组只读查帧。两组的动画 bank 仍为 `wilson`。以下是离线读包结果。

| 新需求 | 可以先查什么 | 下一步决定 |
|---|---|---|
| 挥手礼 | `player_emotes.zip` 的 `emote_waving` 是一条 `0xFF` 变体，59 帧 | 先查播放朝向，再定挥动次数、空闲手是否持物、首尾衔接。没有新增配件时无需本例的道具 Build |
| 坐下并保持 | `player_emotes_sit.zip` 的 `emote_pre_sit1`、`emote_loop_sit1`、`emote_pst_sit1` 分别为 19、80、11 帧 | 核对进入、循环、起身三段的坐姿与脚位，单测循环接缝和中途退出 |

继续沿用从原版参考到可编辑新姿势、编译读回和实机验收的顺序。动作名、方向数量、分段和事件按新任务重新确定。
