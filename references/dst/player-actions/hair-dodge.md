# 现有玩家只加动作 · 回眸撩发闪避

适用于“给饥荒人物做个动作”“做某个游戏里的闪避梗”一类需求。先按[现有玩家动作流程](../../../skills/dst-modding/animation/07-现有玩家动作.md)确认播放者。本例在《饥荒联机版》Windows 765779 上验证，日期为 2026-12-12。下列帧号、基名、命令和验收数字限本例。

## 1. 先弄清要动什么

《释放阿凡达》提供了表演节奏。先侧滑避开，再放慢转头、闭眼捋发和挑眉的过程，最后甩腕收势。需要保留的是这段运动。原玩家继续提供脸、发型、衣装和手持物。没有新人物、专属贴图、镜头推近、实体位移或无敌判定。

从 `prefabs/player_common.lua` 查到普通玩家共用 `wilson` bank，Build 随玩家而变。核对 `SGwilson.lua`、`SGwilson_client.lua` 的待机和表情入口，以及帽子与手杖的装备回调。按[查帧与实际解包](../../../skills/dst-asset-tools/SKILL.md#玩家动作查帧与解包)解出两份参考，取不同的信息。

| 实际解包的动画 | 看到的证据 | 用到新动作的地方 |
|---|---|---|
| `player_idles.zip` 中的 `idle_loop` | 30 Hz，每向 66 帧。侧面 F0 有 45 个元素，含戴帽、空手、持物和衣装通道 | 确定站姿、地面、方向掩码、首末姿势和装备挂点 |
| `player_emotes_hat_tip.zip` 中的 `emote_hat_tip` | 30 Hz，47 帧，一条 `0xFF`。F0、F18、F46 的抬手分件分别取 `hand` 的 0、6、0 号素材 | 观察手靠近额头时的换图及遮挡。新动作仍按实际玩家朝向单独安排正、侧、背姿势 |

沿用查帧示例中的 `$animDir`、`$hero`、`$project`，工作目录为 `skills/dst-asset-tools`。先做示例中的待机解包，再查近似手势。两份解包使用独立的新目录。此处已核对外部换装和可选分件，允许参考工程透明占位，仍需复查警告。

```powershell
$tip = Join-Path $animDir 'player_emotes_hat_tip.zip'
$raw = python tools/action_reference.py $tip --anim emote_hat_tip --build-zip $hero --frame 0 --frame 18 --frame 46
if ($LASTEXITCODE -ne 0) { throw '扶帽动作查帧失败' }
$gesture = $raw | ConvertFrom-Json
$gesture.variants[0].poses[1].elements | Where-Object { $_.symbol -eq 'hand' } |
    Select-Object layer,occurrence,symbol_frame,matrix
$tipDir = Join-Path $project '_ai_work/refs/hat-tip'
python tools/decompile_anim.py $tip $tipDir --build-zip $hero --name hat_tip --missing-images placeholder --json
if ($LASTEXITCODE -ne 0) { throw '扶帽动作解包失败' }
```

`wilson.zip` 在这一步提供挂点和完整画布。动作 ZIP、人物 Build、编辑用示意分件分别保管。通用玩家动画交付时不复制游戏里的原版贴图。

## 2. 同一套姿势怎样适配不同角色

- 把头、脸、发型、帽子和辫子的挂点放在同一头部坐标系。由肩、肘、腕控制捋发手，发梢稍晚回摆。正面和背面分开排遮挡。背向回头时换侧脸，手掌需要从发型外缘读得出来。
- 一只手负责撩发，另一只手保留 `ARM_normal` 和 `ARM_carry` 两套互斥分支。`swap_object` 跟着握点走。因此本例每帧有三条 `hand` 引用，实机只显示两只手。按 layer 与 symbol 的组合及实际画面判断。双手另有任务时参见[专属道具例](bow-attack.md)。
- 运动控制骨负责侧滑幅度，腿部目标分开表示支撑和跟步。固定相机核对鞋底轨迹。将人物物理坐标另外记录，避免视觉侧滑误接成世界位移。

| 本例帧段 | 关键变化 | 验收重点 |
|---|---|---|
| F0–11 | 起势、快速侧滑 | 对照待机，检查支撑脚与肩髋错开 |
| F12–19 | 急停、头部稍迟回转 | 检查侧身转正面、背身转侧脸的换图 |
| F20–34 | 手触额头后扫向鬓角 | 侧向 F25 与 F31 的手均为 13 号，脸从 0 号换成 11 号 |
| F35–48 | 挑眉、短停、甩腕 | F37 选 28 号脸，F44 换 8 号手。检查帽沿、眼睛和手的位置 |
| F49–59 | 收步回到待机 | 复核脚位、装备、手型，检查下一次播放能否自然进入 |

## 3. 源文件和游戏资源分开

本例用可编辑 OpenSpine 骨架和按挂点配准的几何示意 PNG，保存重开后以 30 Hz 采样。烘焙 SCML 的 `object_ref` 保留全部活动分支。用 `round(F × 1000 / 30)` 产生毫秒时间，F0 至 F59 正好 2 秒。三条轨道共用 `avd_hair_dodge`，掩码为 `0x05`（右侧和整体镜像的左侧）、`0x08`（正）、`0x02`（背）。

1. **编辑工程**保留母版、绑定关系、烘焙 SCML、全部 85 个引用 PNG 和重建参数。示意图可检查姿势，最终外观另用实际玩家 Build 验证。
2. **编译输入**从同版 SCML 生成每帧的原版 symbol、素材帧、layer、矩阵和绘制顺序。按 [04 第 5.3 节](../../../skills/dst-modding/animation/04-验收导出与游戏接入.md#53-游戏实际贴图替换与原点验证)核对原点。使用官方 `buildanimation.py` 时，本例中间 ZIP 只写 `animation.xml`，不写 `build.xml` 或图片。
3. **游戏包**为 `anim/avd_hair_dodge.zip`，根目录只有 `anim.bin`。按[纯动作包检查](../../../skills/dst-asset-tools/SKILL.md#纯动作包检查)读回应有 3 组各 60 帧，共 7,902 个图元引用，动画事件 0 个。另与母版、SCML 和实际 Build 的顶点、层级、贴图对照。
4. **试播**在已有 `Assets` 表加入 `Asset("ANIM", "anim/avd_hair_dodge.zip")`。独立测试模组的 `/hairdodge` 在服务端校验玩家和当前状态后调用下方入口。由原版表情逻辑处理播放和正常退出，不改玩家 Build，不添加道具覆盖。

```lua
-- player 为服务端当前玩家。此处仅演示普通地面玩家的单次表情入口。
if player ~= nil and player.sg ~= nil and not player:HasTag("playerghost")
    and player.AnimState:GetCurrentBankName() == "wilson" then
    player:PushEvent("emote", { anim = "avd_hair_dodge", loop = false })
end
```

## 4. 如何知道是玩家能用的动作

先用一个角色空手常速播放，记录实际进入状态的时间、结束时间和位置，再测打断与重播。另起定帧用例，服务端保持姿势，客户端核对实际帧号和屏幕方向。切换镜头看四向，换第二个角色，戴帽、穿甲、持物，并在动作中换帽。动作退出后应保留最近一次装备状态。

本例离线检查了 19 个默认 Build。隔离专服与本机图形客户端分别用 `wilson`、`willow` 试播，两轮共 646 项断言通过，取得 22 张定帧图。用户看到的游戏截图、编辑用几何示意和实际动画包分别标明。跨设备联机、特殊变身、骑乘及其他自定义骨架未测。其他动作需重新选参考、确定帧数与通道，再按本次目标验证。
