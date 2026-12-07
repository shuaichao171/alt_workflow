# 02 API 差异速查（必读核心）

> 写或审查任何移植代码前先读本页（控制在 10 KB 内）。具体组件、SG、UI、AI、存档的细枝末节已拆到 [02b-API细节检索](02b-API细节检索.md)（按关键词 grep，不要整篇通读）。遇到表里没有的 API，先在单机四份源码里搜索定义再动笔。

## 1. 全局与网络层

| 联机版 | 单机版 | 说明 |
|---|---|---|
| `TheWorld` | `GetWorld()` | 世界实例 |
| `ThePlayer` / `AllPlayers` | `GetPlayer()` | 只有本地玩家 |
| `TheNet` / RPC / `ismastersim` | 删除 | 全部本地执行 |
| `player_classified` / `net_*` / Replica | 本地组件字段 + 事件 | 技能 XP、形态值等 |
| `TheInventory`（皮肤） | 删除 | 单机无皮肤系统 |
| `TheWorld.state.isfullmoon` 等 | `GetClock()` 的方法 | 月相、昼夜用 `GetClock()` |
| `entity:SetPristine()` | 空函数垫片 | |
| `AnimState:AnimateWhilePaused` | 存在才调用 | 技能树界面常需要 |
| `FrameEvent(n, fn)` | `TimeEvent(n * FRAMES, fn)` | SG 帧事件 |
| `inst:HasAnyTag` / `HasOneOfTags` | 自行实现 | |
| `inst:AddComponent()` 返回值 | 单机不返回组件 | 用 `inst.components.<名字>` 取 |
| `Inventory:ForEachItem` | 自行实现（含哈姆雷特 overflow 容器） | |
| `MakeHauntableLaunch` 等闹鬼 | 空实现 | 单机无闹鬼 |
| `GLOBAL.XXX` 直接读 | 先确认字段存在 | 避免 `__STRICT` 报错，用 `rawget(_G, "XXX")` |

## 2. 战斗、阵营、伤害

| 联机版 | 单机版 |
|---|---|
| `damagetypebonus` / `damagetyperesist` | 增伤钩 `Combat:GetAttacked`（护甲前）；抗性钩 `Inventory:ApplyDamage`（护甲后，先在 `GetAttacked` 暂存 `weapon`） |
| 平面伤害 / 平面防御 | 单机没有：改为普通伤害加成、固定减伤或省略 |
| `shadow_aligned` / `lunar_aligned` | 暗影映射 `shadow`、`shadowcreature`、`nightmarecreature`；单机几乎没有月亮阵营怪 |
| `shadow_item` 标签 | 单机暗夜剑、夜甲等按 prefab 名识别 |
| `customdamagemultfn` | 钩 `Combat:CalcDamage` |
| 世界事件 `entity_droploot` | 常不存在：用 `entity_death` + `combat.lastattacker` |
| 死亡事件 `data.afflicter` | 常为空：用 `combat.lastattacker` |
| `FindEntities` 必需标签 `_combat` | 单机标签是 `hascombatcomponent`，或不加必需标签、改为组件判断 |
| `Combat:TargetIs(x)` | Base 没有：比较 `combat.target == x` |
| `Combat:TryAttack` | 单机会读 `inst.sg`：无 SG 的炮塔用周期任务调 `StartAttack()` + `DoAttack(target)` |
| `AddDamageModifier(key, 2)` | SW/Hamlet 修正值是相对 1 的加数：×2 要传 `+1` |
| `AddBurnRateModifier` | 同上，传 `mult - 1`；Base/RoG 用 `hunger:SetRate`，别写 `hunger.burnrate`（被腰带占用） |

阵营伤害三点语义（威尔逊 2026-10-31，源码）：① 增伤在护甲**前**（`Combat:GetAttacked`）；② 抗性必须在护甲**后**（钩 `Inventory:ApplyDamage` 返回值），写进 `GetAttacked` 会与护甲固定吸收叠乘导致过强；③ 单机四份 `Combat` 调 `ApplyDamage(damage, attacker)` 都不传 `weapon`，须在 `GetAttacked` 暂存到目标（如 `inst._xxx_incoming_weapon`）再读。

## 3. 各 DLC 之间的分叉

| 项目 | Base / RoG | SW / Hamlet | 处理 |
|---|---|---|---|
| `Recipe` 构造函数 | 无 `game_type` 参数 | 第 5 个参数是 `game_type` | 见 [03](03-技能树配方与界面.md) 4.1 探测 |
| 移速倍率 `walkspeedmult` | 乘算（手杖 1.15 → ×1.15） | 加算（+0.15） | 按 `CANE_SPEED_MULT` 探测 |
| 装备减速通道 | `Equippable:GetWalkSpeedMult` | `locomotor.speed_modifiers_mult["equipslot_<槽>"]` | 两条都要处理 |
| 世界碰撞掩码 | `COLLISION.WORLD` | 哈姆雷特没有 `COLLISION.WORLD` | 用 `GetWorldCollision()`，或 `COLLISION.WORLD or COLLISION.WORLD_01 or COLLISION.GROUND` |
| 准星 `SetValidateFn` / `NeedsValidation` | 没有 | 仅哈姆雷特有 | 存在性检查 |
| `ComplexProjectile` | 可能无 `SetGravity`；补 `yOffset`/`horizontalSpeed` | | 落地后移除 `complexprojectile`，否则 SW/Hamlet `DoAttack` 当投掷武器 |
| 投掷物 | `complexprojectile` + 自定义 TOSS | 优先 `throwable` | |
| 武器伤害读取 | `weapon.damage` | `Weapon:GetDamage()` | 按方法存在性回退读字段（`FiniteUses:GetMaxUses` 同理） |
| 弹药/投射物时机 | | 投射物可能在选定弹药前就生成 | 发射前先确定弹药 |
| 船 `driver`、`keeponland`、`poisonable` | 无 | 有 | 形态变化、跳跃、死亡要处理；变身期间抑制 `keeponland` |
| 湿度 `moisture` | Base 无物品湿度 | 有 | 防水钩 `Inventory:GetWaterproofness` |
| 室内 `interiorspawner` | 无 | 哈姆雷特 | 远程传送、地图跳跃禁室外越界；先查 `current_interior ~= nil` 再调 `IsPointInInteriorBounds` |
| `RegisterInventoryItemAtlas` | 本体有，RoG（DLC0001）没有 | 有 | 存在性检查 |
| 原版物品栏图标图集 | `inventoryimages` | 哈姆雷特部分挪到 `inventoryimages_2` | 按实际图集查找 |
| 额外语音事件 | | SW/Hamlet 会请求 `sinking_death`、`gasmask_hurt`、`gasmask_talk` | 重映射到本角色已有语音 |
| `Builder:KnowsRecipe` | 直接按等级 / `recipes` 判断 | `jellybrainhat or KnowsRecipeWithoutJellyBrainHat(recname)` | 专属配方两个方法都包装（沃特 2026-11-07，源码） |
| `fishmeat` 标签 | 无 | 打在所有海鲜上（蛙腿、贻贝、帽贝、鲸脂、鲨鱼鳍…） | 对应 DST `fishmeat` 按 prefab 名单判断（沃特 2026-11-07，源码） |

## 4. 单机没有的系统

| 联机版 | 单机替代（案例） |
|---|---|
| 鬼魂、作祟复活、他人复活 | 死亡时自动触发复活（旺达第二次机会表）；接入 `resurrector`（机器人备份躯体） |
| 分片、洞穴跨服 | 记录存档模式（RoG/SW/火山/哈姆雷特/洞穴号）与房间名，跨世界按航海门方式切换（旺达） |
| Boss 忠诚门槛（织影者、天体英雄） | 技能点门槛（常用 12 点）+ 两阵营互斥 |
| 法术轮盘 spellbook / AOE 准星 | DST 式 HUD 轮盘控件（挂 `controls` 下，非 Screen）+ `reticuleaoe`/`reticuleline`（麦斯威尔/薇洛/温蒂/薇诺娜/沃尔特） |
| 角色专属制作筛选 | 角色专属制作栏，与薇克巴顿书本栏同一机制（旺达/沃特） |
| `pethealthbar` | 自建徽章（温蒂） |
| VFX 粒子 | 省略、换动画特效，或改单机 `ParticleEmitter` + `EmitterManager`；模组贴图必传 `resolvefilepath(...)`（沃托克斯 2026-11-23，实测） |
| `rooted` 组件 | 移速归零 + 障碍碰撞（麦斯威尔石柱） |
| hauntable 恐慌 | 暂停 AI、丢失目标、外逃、减速 |
| `tackler` | 自定义动作 + SG（伍迪麋鹿冲撞） |
| `channelcastable` 持续施法 | 物品栏动作瞬时生效（薇洛） |
| 单物品腐烂倍率 | 给容器加 `fridge` 标签（温蒂骨灰罐） |
| 联机版独有物品 / 材料 | 用单机已有材料替代，或省略配方（威尔逊彩虹宝石、沃姆伍德亮茄材料） |

## 5. 引擎语义高频红线（细节按关键词查 02b）

写钩子、动作、SG、动画、AI 前必须守住以下通用红线：

- **动作与 SG**：`Action(data, priority, instant, rmb, distance)` 距离是第 5 位置参数；`instant=true` 绕过 SG；带 `pos`/`target` 的非即时动作会先寻路；物品栏右键只执行 `actions[1]` 且 `right` 恒为 nil。
- **加载与注册**：动作文件必须在 SG 文件前 `modimport`；构造期 `inst.prefab` 为 nil（`SpawnPrefab` 返回后才设）；`AddPrefabPostInit` 按名字挂，派生 prefab 需单独注册。
- **常用签名**：`GetString(character, key)` 第一参传角色名字符串（`inst.prefab`）；`GetDistanceSqToPoint` 旧版只收 `Vector3`；停命名音用 `SoundEmitter:KillSound`。
- **受击、图层与跟随**：霸体用 `not_hit_stunned`（忽略 `nointerrupt`）；自建帽子只切 `HEAD_HAIR` 不藏 `HEAD_HAT`；符号跟随单独用 `FollowSymbol`，不叠 `SetParent`；判状态查 `inst.sg.sg.states[name]`。
- **无敌与随从存档**：`Health/Hunger:DoDelta` 对无敌实体直接返回（需 `ignore_invincible = true`）；但 `DoDelta` 先执行 `health.redirect` 再判无敌，`SetVal`/`Kill` 不受无敌影响（细节见 02b `Health:DoDelta`）。自管宠物跨洞穴/火山须包装 `SaveGameIndex:GetSaveFollowers` 临时移出 `followers` 防复制。

按子系统检索细节（**不要整篇读**）→ [02b-API细节检索](02b-API细节检索.md)：[动作与物品栏](02b-API细节检索.md#动作与物品栏)（`Action`/`deployable`/`GIVE`）、[组件事件时序](02b-API细节检索.md#组件事件时序)（`Pickable`/`Workable`/`Trader`/`Hunger`/`Fueled`/`ComplexProjectile`/轮盘/`PushScreen`）、[状态图与表现](02b-API细节检索.md#状态图与表现)（HUD/`HookCallback`/`FollowSymbol`/地图与 TMI/`wilsonbrain`/`HEAD_HAIR`）、[随从与 AI](02b-API细节检索.md#随从与-ai)（无人机/`IsWater`/拾取过滤/`merm`/`GetLeader`）、[存档与世界身份](02b-API细节检索.md#存档与世界身份)（`GetSaveFollowers`/水上跟随/室内切世界）。

## 6. 常用兼容垫片

按需裁剪，放在**带模组前缀**的文件里（见 [01](01-流程与模组结构.md) 第 3 节，避免同路径 `dst_functions.lua` 冲突）：

- `Inventory:ForEachItem` / `ForEachItemSlot`（含 overflow）；`Container:ForEachItem` / `DropItemAt`
- `EntityScript:HasOneOfTags` / `HasAnyTag`；`Equippable:IsRestricted` + 动作收集拦截
- `Follower:KeepLeaderOnAttacked` / `LoseLeaderOnAttacked`；`FiniteUses:SetDoesNotStartFull` + OnSave
- `FrameEvent`、`MakeHauntableLaunch`、`Entity.SetPristine`、`AnimState.AnimateWhilePaused`、`PI2`/`TWOPI`、`Combat:TargetIs`、`table.removearrayvalue`

每个垫片先判断目标是否已存在（`if X == nil then`），不覆盖单机或其他模组已有的实现。

> 维护约定：本页保持必读精简（目标 <10 KB），只收录多数移植都会用到的通用对照与红线；单个组件或子系统的细节追加到 [02b-API细节检索](02b-API细节检索.md) 对应小节，新增前先查重并就地合并。
