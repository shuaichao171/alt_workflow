# 02b API 细节检索（按关键词查询）

> 本文件存放单机与联机版引擎语义差异的详细条目，**不要整篇通读**。写代码前先读必读核心 [02-API差异速查](02-API差异速查.md)，涉及具体组件、动作、SG、UI、AI 或存档时再按关键词搜索本页。
> 维护约定：新增条目按主题归入对应小节，先查重再就地合并；旧结论被推翻时直接改正旧条目，不留“先写错、后更正”的叠床架屋；单次测试计数与临时脚本路径放 [08-案例索引](08-案例索引.md)。

## 动作与物品栏

- **海难和哈姆雷特配方批量注册**　`GetRecipe` 会经 `GetAllRecipes` 缓存合并结果。直接在 `Recipe(...)` 返回的表上设图集和图片。批量注册完成后，若 `Recipes_Merged` 已为真，调用一次 `GetAllRecipes(true)`，避免后注册的配方暂时不可见（薇诺娜 2026-12-19，源码和四版离线测试）。
- **专属蓝图的消耗**　单机 `Teacher:Teach` 执行 `UnlockRecipe` 后会移除物品，即使未学会配方。教学前检查角色、技能、已学列表和 `nounlock`。海难和哈姆雷特还有 `Builder:CanLearnRecipe`，智慧帽会阻止学习，需在调用原方法前拒绝（薇诺娜 2026-12-19，源码和四版离线测试）。

- **`Action()` 的距离是第 5 个位置参数**：`Action(data, priority, instant, rmb, distance)`。联机版写在数据表里的 `distance` 字段单机不读，动作距离会退回默认值约 1.2。
- **物品栏右键只执行 `actions[1]`**，且 `UseItemFromInvTile` / `GetInventoryActions` 请求物品栏动作时不带 `right` 标志（`right` 恒为 nil）：施法类动作要放在普通物品栏动作里，不要按 `right` 分支；多个指令做成轮盘或切换动作。
- **`GIVE` 动作要求物品有 `tradable` 或目标 `trader.acceptnontradable = true`**：直接调用 `trader:AcceptGift` 能成功，不代表鼠标收集动作和 `ACTIONS.GIVE.fn` 能成功。猪皮、牛毛、装备、胶带等交给建筑/NPC 时需补 `tradable` 或开启 `acceptnontradable`（沃特 2026-11-08、薇诺娜 2026-11-18，源码+实测）。
- `Lighter:Light(target)` 单机只有一个参数，doer 从物品栏主人或 `GetPlayer()` 取。
- `TakeFuelItem` / `ADDFUEL` 不传 doer。
- `Burnable:Ignite(immediate)` 单机只有一个参数，不能传 source。
- **可控燃烧掉落与巢穴烧完**：DST 可控燃烧保留掉落物并闷烧；单机要自己包装 `LootDropper`——SW/Hamlet 在 `CheckBurnable` 里变灰，Base/RoG 内联在 `DropLoot`。Base 没有 `StartWildfire`（无闷烧）。另外单机蜂巢（200 血，15 秒 × 12）和一级蜘蛛巢会先烧完，`DefaultBurntFn` 直接换成灰且不走掉落，需包装 `burnable.onburnt` 改为正常死亡（薇洛 2026-12-16，源码 + 离线模拟，未实机）。
- `PropagateFire` 阻止蔓延 → `propagator:StopSpreading` 并拦截 `StartSpreading`。
- `builder_tag` 单机不原生支持 → 钩 `Builder:KnowsRecipe` / `CanBuild` / `DoBuild`。只钩这些挡不住制作栏的灰色提示，等级还要加 `LOST` 或包装提示函数（见 [03](03-技能树配方与界面.md) 4.4）。
- 哈姆雷特 `ACTIONS.PICKUP` 会处理商店货架（`shelfer`）上的商品：任何自动拾取逻辑都要跳过 `shelfer`。
- **可部署物品**（机器人扫描仪 2026-11-16，源码+RoG 实测）：单机只有带 `deployable` 组件的物品在拿到光标上时才显示放置预览、右键地面出现 `DEPLOY`（`CollectPointActions` 只认 `right`）；没有该组件就只能左键丢在地上。预览实体名固定为 `<物品 prefab>_placer`（或 `deployable.placer`），要用 `MakePlacer` 一并注册；`MakePlacer` 第 5 个参数之后四份签名不同，只传前 4 个。`CanDeploy(pt)` 调 `test(inst, pt)` 不带 deployer，`Deploy` 才调 `test(inst, pt, deployer, rot)`；Base/RoG 的 `CanDeploy` 在 `test` 返回 false 时还会退回默认测试，SW/Hamlet 不会。
- **DST 光照半径不能照搬**（机器人照明电路 2026-11-16，源码+用户反馈）：DST 新版 WX 照明电路 `(1.25n)^0.8` 一块约 1.2 半径，单机下几乎看不见（单机火把 2、WX 过载 3、矿工帽 2.5）。改用 DST 旧版参数（首块 3.5、每块 +1.5），观感以实机确认为准。

## 组件事件时序

- **`Pickable:Pick`**：只有采摘者有 `inventory` 时才生成产物；`picksomething` 事件在 `GiveItem` 和 `canbepicked = false` **之前**推送。在事件回调里采摘别的植物、读写目标状态时注意此时目标仍是可采状态。没有 `inventory` 的随从调用 `Pick` 只会走植物自身的记录（再生、`onpickedfn`），不会产出物品。
- **`Workable:WorkedBy`**：先扣 `workleft`，再推送 `working` 事件，最后才判断完成。在 `working` 回调里再对同一目标 `WorkedBy` 会嵌套执行，目标的完成回调执行两次（石头掉双倍并重复移除）。协助类逻辑用 `DoTaskInTime(0, ...)` 延后一帧，并重新检查目标有效、`workleft > 0`。
- **沙堆 `sandhill` 的工作量是离散阶段**：SW/Hamlet `prefabs/sandhill.lua` 用 `{ "low", "med", "full" }[workleft + 1]` 选择动画，再生直接 `+1`。全局劳作倍率 `0.75/1.5` 会使瘦弱挖后 `1.25` 当场传入 nil 动画名，或使强壮挖后 `0.5` 在再生到 `1.5` 时出错。对沙堆绕过倍率和暴击，并在原 prefab `OnLoad` **之前**把旧档小数规范化到 `0/1/2`（复制数据表只改 `workleft`，保留时间和其他字段；沃尔夫冈采用 `ceil` 后限界保留未挖完的一份沙子，2026-11-09，源码+离线回归）。
- **`Trader:AcceptGift`**：接收者没有 `inventory` 时，礼物在 `onaccept` 之前就被移除；`onaccept` 里再调用 `Eater:Eat` 会对已移除实体再走一次删除流程。Base 的 `test(inst, item)` 不传 giver，单机用 `GetPlayer()`；`AcceptGift` 每次只拿一个（`stackable:Get()`），要整组收取就在 `onaccept` 里再 `inventory:ConsumeByName` 剩余需要的数量（沃特鱼人王座 2026-11-08，源码）。
- **`Fueled` 的 section 回调只传 `(newsection, oldsection)`**：不能直接照搬 DST 需要第三个 `inst` 参数的函数，注册闭包捕获所属实体（薇诺娜 2026-11-18，源码+实测）。
- **`Hunger:SetMax` 会把当前值加满**；也没有 `burnratemodifiers`，只有标量 `burnrate`。中途改上限（DST `RefreshHungerParameters`）直接改 `hunger.max` 并夹住 `current`；存档时另存上限，在 `OnPreLoad` 里 `SetMax`（`SetPersistData` 顺序：`OnPreLoad` → 各组件 `OnLoad` → 实体 `OnLoad`）（沃特 2026-11-08，源码）。
- **`Hunger:DoDelta` 对无敌实体直接返回**：四份源码（DLC0001 用本体那份）都先判断 `health.invincible`（以及 `is_teleporting`），除非第 3 个参数 `ignore_invincible` 为真。坐骑/宠物设成 `SetInvincible(true)` 后，进食和随时间消耗都不再改变饥饿值；只给该实体的 hunger 包一层 `DoDelta`，固定传 `ignore_invincible = true`（沃尔特 2026-11-05，源码）。
- **`Health:DoDelta` 没有 afflicter 参数**：DST `deltamodifierfn` 靠 `afflicter ~= nil` 只处理攻击伤害；单机要在 `Combat:GetAttacked` 期间给目标置标志，否则火焰、饥饿等伤害也会被当成战斗伤害（沃特 2026-10-31，源码）。
- **`Health:DoDelta` 先走 `redirect` 再判无敌，`SetVal`/`Kill` 不看无敌**：DLC0003 `health.lua`：`redirect` 存在且未传 `skipredirect` 时交给 `redirect(inst, amount, overtime, cause, ignore_invincible)` 后直接返回（治疗也会被吃掉，除非重定向自己放行）；之后才判 `invincible` / `is_teleporting`。给重定向角色（旺达）设无敌只挡「结算」，挡不住伤害进入重定向的累计。`SetVal(val, cause)` 不检查无敌，直接写血量并在比例降到 ≤0 时推 `death`；`Kill(cause)` 就是 `currenthealth > 0` 时 `SetVal(0, cause)`（`keeponland` 溺水、`minotaur`、`rook` 等都用它），所以无敌挡不住溺水。`health.invincible` 不随存档保存，`OnLoad` 只恢复 `penalty`/`minhealth` 并 `SetVal(data.health, "file_load")`（旺达 2026-12-07，源码）。
- **名字覆盖分两处读**：`GetDisplayName` 四份都读实体的 `inst.nameoverride`；`GetDescription` 在 Base/RoG 只读 `inspectable.nameoverride`，SW/Hamlet 先读实体的。临时改名两个字段都设，取消时都清（沃特 2026-11-08，源码）。
- **prefab 后处理按名字挂**：`SpawnPrefab` 只跑 `Prefabs[name].modfns`。用 `Prefabs.merm.fn(Sim)` 派生新 prefab（如鱼人守卫）不会继承 `AddPrefabPostInit("merm")` 的改动，要对新名字再注册一次；大脑/状态图后处理按大脑、状态图名字挂，会共享（沃特 2026-11-08，源码）。
- **装备决定的持久组件要在人物读档前添加**：只在戴装备时才 `AddComponent`（如 `inspectaclesparticipant`），会因背包装备恢复时序丢失组件存档。人物构造阶段添加组件，`OnLoad` 保存实体引用，`LoadPostPass` 再关联 GUID（薇诺娜 2026-11-18，源码+重载实测）。
- **`Rideable` 死亡监听**会调用 `SetSaddle(nil)`，按真实鞍实体处理（`ReturnToScene`、`FlingItem`）。用占位表做鞍时要拦截这条路径，并给占位鞍补 `GetBonusSpeedMult`、`GetBonusDamage`（骑乘时每帧调用）。
- **死亡流程先掉落物品栏再判断复活**：依赖死亡时持有物的技能要在 `DropEverything` 前暂存物品。
- **`wormhole.lua` 不检查 `nowormholesanityloss`**：需要钩虫洞传送，只抵消那一次理智扣除。
- **`GetDistanceSqToPoint`**：在旧版单机接收一个 `Vector3`，不是三个数：`EntityScript:GetDistanceSqToPoint(point)` 直接拿参数当点用，传 `x, 0, z` 会报 `util.lua:373: attempt to index local 'v1' (a number value)`（`distsq` 只对“四个数”有特例），联机版才兼容 `(x, y, z)`；按平面距离筛选时手算 `dx*dx + dz*dz`（旺达 2026-12-08，源码+实测）。
- **`SoundEmitter`**：停止命名声音用 `KillSound`，没有 `StopSound`。
- **`GetString(character, key)` 的第一个参数是角色名字符串**：四份单机源码都先 `string.upper(character)`，传实体（DST 写法 `GetString(inst, ...)`）直接报错；传 `inst.prefab`（沃特 2026-10-31，源码）。
  - 自定义检查台词追加进度时，用 `GetDescription(viewer.prefab, inst, status)` 选出当前状态的台词。`GetString(viewer.prefab, "DESCRIBE", prefabKey)` 遇到含 `GENERIC`、`BURNT` 的条目会返回整张表，直接拼接会报错。无需追加内容时让 `inspectable` 的描述回调返回 `nil`，交给原版按状态处理（沃特皇家手工套装 2026-12-17，四版源码与离线复现）。
- **地面加速只认 ROAD/COBBLEROAD**：`LocoMotor:UpdateGroundSpeedMultiplier` 每 0.5 秒先把 `groundspeedmultiplier` 重置为 1 再判断蛛网、道路、洪水。DST 的 `SetFasterOnGroundTile` 要包装这个方法、只在结果为 1 时升档，不要另开轮询去写字段（会互相覆盖并无视蛛网/洪水减速）（沃特 2026-10-31，源码）。
- **潮湿滑落只看物品 `notslippery` 标签**：单机 `player_common` 的 `OnWork`/攻击回调里，手持物没有 `notslippery` 就可能滑落；DST 的 `stronggrip` 标签单机不读，改为装备时给手持物临时加 `notslippery`、卸下时移除（沃特 2026-10-31，源码）。
- **素食**：Base `SetVegetarian()` 只设 `foodprefs = {VEGGIE, ROUGHAGE}`；RoG+ `SetVegetarian()` 不传 `human` 时 `ablefoods = {VEGGIE}`，种子、GENERIC 都吃不了。对齐 DST `FOODGROUP.VEGETARIAN` 要同时设 `foodprefs` 和 `ablefoods`（单机没有 BERRY/GOODIES 类型）（沃特 2026-10-31，源码）。
- **单机没有 `foodaffinity`、`itemaffinity`、`preserver` 组件**：饱食加成钩 `Edible:GetHunger(eater)`（四份签名一致；SW/Hamlet 另有 `eater.gethungermultfn`，两者别同时用）；`perishable` 不查询持有者的 `preserver`（沃特 2026-10-31，源码）。
- **`Reader:Read` 总是施法**：DST 沃特的 `aspiring_bookworm` 只翻阅（说 `ANNOUNCE_READ_BOOK` 台词、扣 1 次耐久、加减 `peruse_sanity`）。单机要包装 `Reader.Read` 按标志改走翻阅（沃特 2026-11-07，源码）。
- **事件监听器参数**：单机事件监听器收到的参数和联机版闭包假设可能不同，回调里显式捕获真实实例。`EntityScript:DoTaskInTime(time, fn, ...)` 回调参数是 `(inst, ...)`。
- **Hamlet `IsPointInInteriorBounds(pt)` 不是“是否在室内”**：原版 helper 在 `interiorspawner.current_interior == nil` 时也返回 true。必须先确认当前有已加载室内，再用它判断点的边界；否则室外扫描会被禁用、室外水面可能绕过陆地检查（薇诺娜 2026-11-18，源码+实测）。
- **`SetBrain(brainfn)` 不保证立即创建大脑**：单机在 `inst.brain == nil` 时只保存构造函数，通常等苏醒回调 `RestartBrain`。已经醒着、关机后再启动的实体不会再收到苏醒事件，需要在设置后检查并 `RestartBrain()`（薇诺娜 2026-11-18，源码+实测）。
- **库存球体切回角色胶囊时，已唤醒刚体可能不再移动**：保存位置，`Physics:SetActive(false)` → 重设质量/胶囊/碰撞 → `SetActive(true)` → `Physics:Teleport` 恢复位置后搬运恢复。只用于需要切换刚体形状的实体，不作为通用移动故障处理（薇诺娜 2026-11-18，实测）。
- **DST 法术轮盘（spellbook + aoetargeting）的单机还原模式**（麦斯威尔 2026-11-07/08，源码+实测）：
  - **轮盘是 HUD 控件，不是 Screen**：DST `PlayerHud:OpenSpellWheel` 把 `widgets/wheel` 挂在 `controls.spellwheel`（屏幕中心、比例缩放），世界照常运行、玩家仍能走动；图标 0.25 s 飞出，悬停外弹并在图标上方 50 处显示名称；关闭条件为右键世界且无右键动作、ESC（先关轮盘不暂停）、地图/暂停、物品失效或离手、死亡，执行后按 `closeonexecute` 关闭。单机写法见各模组 `main/spellwheel_dst.lua`（按模组加前缀：`controls.<mod>_spellwheel`、全局 `<MOD>_SPELLWHEEL`）。单机缺 `UIAnimButton`（用透明 `ImageButton`）、`CancelMoveTo`（清 `uianim.pos_t`/`pos_whendone`）、`SetRadiusForRayTraces`（改方形命中区）；`PlayerController.OnLeftClick/OnRightClick` 仅需吞掉“轮盘开着时点世界”。不跟物品走的轮盘（沃比）用 `notheld` + `canuse` 距离判断。
  - **开轮盘与施法**：开轮盘用 `Action({mount_enabled=true}, 2, true)` 即时动作；施法用非即时动作 + `AddStategraphActionHandler("wilson", ActionHandler(动作, "book"))` 复用读书动画（58 帧 `PerformBufferedAction`）；准星用移植的 `reticuleaoe`（`ANIM_ORIENTATION.OnGroundFixed` 单机没有，改 `OnGround`）+ 每帧跟随 `TheInput:GetWorldPosition()` 并按距离钳制；左键施放、右键取消靠包装 `PlayerController.OnLeftClick/OnRightClick`（down 被吞后对应吞 up）。
  - **物品栏右键按下即触发**：单机 `invslot` 在 RMB down 调 `UseItemFromInvTile`，Screen 版轮盘的“右键关闭”会在抬起时把刚开的轮盘关掉；改用 HUD 控件版可彻底规避。
- **带 `pos` 的非即时动作会先走过去**：单机 `LocoMotor:PushAction` 对非即时动作有 target 就走向 target、只有 pos 就走向 pos。遥控/远程落点施法不要把落点塞进 `BufferedAction` 的 `pos`，先存到物品或专用字段上，再推无 target/pos 的动作播施法动画（薇诺娜 2026-11-08，源码）。
- **`FrontEnd:PushScreen` 的焦点链会触发旧屏 `OnLoseFocus`**（麦斯威尔 2026-11-07，源码+实测）：`OnBecomeActive → default_focus:SetFocus() → SetFocusFromChild → ClearFocus` 逐级上抛，旧活动屏（HUD）的 `OnLoseFocus` 在新屏入栈过程中就被调用（widget 级失焦，与 `ClearScreens` 的前端栈机制不同）。不要在 HUD 失焦钩子里关闭刚推入的自建 Screen。
- **`ComplexProjectile` 推不动掉在地上的物品**：四份单机源码的 `CalculateTrajectory` 都算世界坐标 x/z 速度、`OnUpdate` 每帧 `Physics:SetMotorVel`。原版只用在专门生成的抛射体上。把物品栏物品 `DropItem` 后再 `Launch`（如 DST 蚊子炸弹 TOSS）会悬停不爆（加 `locomotor` 也不动）；Base/RoG/SW 命中还要求 `y <= 0`（哈姆雷特 0.25）。做法：`Launch` 后 `StopUpdatingComponent(projectile)`，用组件算出的世界速度每帧 `DoPeriodicTask(FRAMES)` + `Transform:SetPosition` 积分重力，落地调 `Hit()` 并加超时兜底（沃特 2026-11-08，实测）。
- **哈姆雷特的 `COLLISION` 表没有 `WORLD`**（拆成 `WORLD_01` / `WORLD_02`，另增 `INTWALL`）：`CollidesWith(COLLISION.WORLD)` 报 `bad self (number expected, got nil)`。写 `COLLISION.WORLD or COLLISION.WORLD_01 or COLLISION.GROUND`（沃特 2026-11-08，实测）。

## 状态图与表现

- **受击打断**：单机受击处理忽略 `nointerrupt` 标签，不能被打断的状态改用 `not_hit_stunned`（旺达回溯、跳门、复活）。
- **挂在玩家身上的特效**：单机不把父实体朝向传给子实体，特效要每帧复制玩家朝向，否则左右反转。
- **联机版独有动画**：`useitem_pre/pst`、`death_reverse` 等在单机 bank 里不存在，按实际 bank 列表核对，缺的导出或换现有动画。
- **HUD 右上布局**：单机（含 SW/HAM）`controls.sidepanel` 在右缘 -80、`status` 在 `(0,-110)`，徽章 stomach `(-40,20)` / heart `(40,20)` / brain `(0,-40)`。DST `UpgradeModulesDisplay` 坐标可直接照搬——**`column1` 取 1P 值 `+60`**（`-60` 是分屏 2P 镜像），正确位置为 `status` 相对 `(60,-133)`，七格时 `(60,-145)`（WX-78 2026-11-07，实机截图确认）。
- **单机 Widget 回调与 `AnimState:GetBuild`**：单机有 `Widget:HookCallback`（本体 `widgets/widget.lua:298`，三个 DLC 均不覆盖），但无 `UnhookCallback`/`HasCallback`（DST-only），解钩自行 `RemoveEventCallback(event, widget.callbacks[event])` 后置 nil；单机 `AnimState` 无 `GetBuild`，用已知 build 名常量替代（WX-78 2026-11-06/16，源码+RoG 实测）。
- **DST 护盾/状态特效的动画包可直接复制**：`wx78_shield_fx.zip`、`status_meter_wx_shield.zip` 原样放进 mod `anim/` 单机可正常渲染；按符号染色先判 `AnimState.SetSymbolMultColour ~= nil`，否则退回整体 `SetMultColour`（机器人护盾 2026-11-16，RoG 实测）。
- **Inspectacles 的正式题型池与动画 bank**：DST build 762172 的 `constants.lua` 只启用 WIRES / FREE1（GEARS / TAPE 为注释原型）；接线图用 bank `UI_inspectacles`、build `inspectacles`（只按 build 名设 bank 会丢棋盘）；旋转时先把世界边转换回局部端口再查导线类型（薇诺娜 2026-11-18，源码+实测）。
- **`SetParent` + `FollowSymbol` 组合不等效 DST**：单机 `SetParent` 把子实体钉在父实体原点并破坏 Follower 的符号跟随；正确做法是 `FollowSymbol` 单独用（torch 火焰范式），父实体清理靠 `ListenForEvent("onremove")`。单机 Follower 只改渲染位置不改 transform，判定以截图为准（WX-78 2026-11-06，实机+截图）。
- **`locomote` 事件无 `data.dir`**（DST 添加）：判“玩家想移动”用 `locomotor:WantsToMoveForward()`。测试模拟按住方向键必须每帧调 `RunInDirection(angle)`，裸设 `wantstomoveforward` 会被 locomotor 清掉（WX-78 2026-11-06，实机）。
- **SG 事件是缓冲式**：`EntityScript:PushEvent` 经 `IsListeningForEvent` 门控后入 `sg.bufferedevents`（附 `data.state`=当前状态名），下一帧 `HandleEvents` 才派发；push 后同帧改组件状态在派发时读新值，先改后 push 读旧值（WX-78 2026-11-06）。
- **vanilla bug：`EntityScript:PushBufferedAction` 的 dupe 检查比较不存在的 `inv_obj` 字段**（恒 nil）：失败动作未清时，同动作类型的下一次 push 会被静默丢弃；脚本连续推动作前先 `player.bufferedaction = nil`（WX-78 2026-11-06，实机）。
- **循环动画后 `PushAnimation`**：单机当前动画是循环时，排队动画会立刻接上，不等这一圈播完。要播完当前圈再收招，用短状态按剩余帧数等待后再 `PlayAnimation`（WX-78 2026-11-06，实测）。
- **攻击接近距离**：DST `LocoMotor` 对 ATTACK 用 `combat:LocomotorCanAttack`（攻击距离 + 目标半径）；单机只认固定 `distance = 2`，`combat:SetRange` 只影响玩家大脑 `ChaseAndAttack` 的后续出手。需远距离起手时给 ATTACK 的 `bufferedaction.distance` 放宽。
- **`Talker:IgnoreAll()`**：单机是布尔开关（无来源参数），`StopIgnoringAll` 会清掉别人设的忽略；只在 `talker.ignoring` 为假时接管并自己记账。
- **纯 `onupdate` 状态不可靠**：动画事件缺失时在 `timeout` 兜底；纯 `onupdate` 状态在单机调度器下可能只被唤醒几次且 `dt=0`，逐帧效果优先用 timeline `TimeEvent`（薇格弗德 2026-10-29）。
- **单机 `instant` 动作绕过 SG**：`Action.instant=true` 时 `PushBufferedAction` 直接 `Do()`，不查 ActionHandler。要播动画用非 instant；必须 instant 的在 action fn 里显式 `GoToState`（薇格弗德 2026-10-29）。
- **地图图标不自带动作入口**：单机 `mapscreen` 不收集 SceneAction。按 DST 地图专用动作分开实现 LMB/RMB 提示与选择模式，原版 `hoverer` 右键文字跟随鼠标，自定义标记承担图标悬停反馈；要动画的远程动作用无 target/pos 的非 instant `BufferedAction`，已验证实体放专用字段、SG 执行帧重验（WX-78 2026-11-17，源码+四世界实测）。
- **地图坐标的 TMI 兼容回退**：不要写入通用 `GetWorldMousePosition`；模组用自定义前缀方法，每次调用动态检测现有接口（存在即委托，不存在按 TMI 平移/缩放/朝向公式换算）。原版 `MapWidget:OnUpdate` 以 `0.25` 鼠标差直接调原生 `MiniMap:Offset`，TMI 改 `0.2` 并走 `Widget:Offset`；包装后按本帧 `Offset` 调用序号消重避免拖图重复累计，缩放乘 `旧 zoom / 新 zoom`，重开地图清零（沃托克斯 2026-11-17，源码+四世界实测）。
- **状态图实例无 `HasState` / `states`**：查状态用 `inst.sg.sg.states[name] ~= nil`（模板的 `.sg` 字段才是状态表）；`GoToState` 对非法名字自会打印 INVALID STATE（薇格弗德 2026-10-29）。
- **玩家逐帧位移与滑行**：玩家电机速度被 locomotor 每帧覆写，`Physics:SetMotorVel` 无效——冲锋/突进用 timeline 事件分帧 `Transform:SetPosition`（薇格弗德 2026-10-29）；需要碰撞的持续滑行用 `Physics:SetMotorVelOverride(vx, 0, vz)`（先按 `Transform:GetRotation()` 转局部坐标），离开状态时 `ClearMotorVelOverride()` + `Stop()`，状态自循环时不要清（机器人 2026-11-06，源码）。
- **引导时侧移（DST `strafedir`）**：单机 `LocoMotor` 把身体朝向当移动方向，且 `OnUpdate` 每帧重写 `SetMotorVel(speed,0,0)`，有目的地时 `x < 0` 还会翻转朝向。包装 `WalkForward`/`RunForward`/`WalkInDirection`/`RunInDirection`/`OnUpdate`：调用前把身体转到移动方向并把电机速度还原为正向，调用后恢复面向，再按夹角旋转电机速度。见 `willow/main/willow_pyromancy.lua`（薇洛 2026-12-16，源码 + 离线模拟，未实机）。
- **改写原版 `ActionHandler` / 全局事件**：`ActionHandler` 构造时把字符串目标包成函数，替换 `sg.actionhandlers[ACTIONS.X].deststate` 并在不接管时调旧函数；全局事件在 `sg.events[name].fn`。`deststate` 返回 nil 时 `PushBufferedAction` 让动作 `Fail()`。给包装打标记防 `AddStategraphPostInit` 重复包装（机器人 2026-11-06，源码）。
- **单机 `AnimState` 无 `SetFrame` / `GetCurrentAnimationFrame`**（四 DLC 均无，只有 `SetTime`、`GetCurrentAnimationLength`、`IsCurrentAnimation`）：DST 中途切帧改为时间轴边界切动画，循环时长用实测帧数常量（机器人 2026-11-06，源码）。
- **动画按 bank 名跨 zip 合并**：把 DST 玩家动画以同名 bank 导出成 mod zip 后，单机玩家 `PlayAnimation` 可直接命中无需切 bank；角色专属符号用 `AddOverrideBuild`（薇格弗德 2026-10-29）。
- **`modimport` 顺序**：`AddStategraphActionHandler(ACTIONS.X, ...)` 在 `ACTIONS.X` 为 nil 时报 `table index is nil`——动作定义文件必须在 SG 文件之前 `modimport`（薇格弗德 2026-10-29）。
- **玩家的攻击循环在 `wilsonbrain` 里**：`ACTIONS.ATTACK` 只 `SetTarget`，由 `ChaseAndAttack(max_attacks = 1)` 反复 `TryAttack` 推 `doattack` 并持续 `locomotor:Stop()`，直到收到 `onattackother`/`onmissother` 才结束。自建攻击状态若某分支不出手（如弹弓没子弹只空响），须 `combat:SetTarget(nil)` 退出，提示音/台词加冷却（沃尔特 2026-11-05，源码）。
- **戴帽子的头部图层是 `HEAD_HAIR`，不是 `HEAD_HAT`**：四份 `hats.lua` 装备时 `Hide("HEAD")` + `Show("HEAD_HAIR")`，卸下反过来，从不动 `HEAD_HAT`（`headbase_hat` 画在该图层）。照搬 DST 帽子卸下时 `Hide("HEAD_HAT")` 会导致换戴原版帽子后头部透明只剩五官（沃尔特 2026-11-05，源码+图层解析）。
- **其他 SG/表现注意**：`SGwilson` 某些动作只认特定物品标签（如 `PLAY` 只认笛子/号角），用 `AddStategraphPostInit` 包装路由；地面标记设排序高于地皮；`customidleanim` 接入 `funnyidle` 注意温度、饥饿、理智、中毒（哈姆雷特 `poisonable`）条件。

## 随从与 AI

- **地图派遣既要处理水平碰撞，也要处理高度**：清除碰撞不能保证悬停，到达断言须分开检查 X/Z 与 Y（`GetDistanceSqToPoint(Vector3)` 包含高度）。单机无 `Physics:SetGravity`；用 Transform 显式积分且不靠电机跟随的地图无人机可 `Physics:SetActive(false)` 并保持高度（如 `y=1.5`），同时禁用原生 `follower:StartLeashing` 防休眠拉回；依赖物理电机的随从不能停用物理（WX-78 2026-11-17，源码+四世界实测）。
- **单机水面判定用 `world.Map:IsWater(tile)`**：四份 Lua 源码无通用全局 `IsWater`。SW/Hamlet 调 `Map:IsWater`，兼容 Base 时先查方法存在，并始终拒绝 `GROUND.IMPASSABLE` / `GROUND.INVALID`（WX-78 2026-11-17，源码+实测）。单机 `Map` 上没有 `IsPassableAtPoint` 方法：四份源码只有 `simutil.IsPassableAtPoint(x, y, z)` 这个 Lua 全局函数（只排除 `IMPASSABLE`/`INVALID`，海面也算可通行），原版脚本没有任何 `Map:IsPassableAtPoint` 调用，实测直接调用报 `attempt to call method 'IsPassableAtPoint' (a nil value)`；带 `map.IsPassableAtPoint == nil` 兜底的“判陆地”则在所有版本都直接返回 true。判「可行走的陆地」直接看地块：`Map:GetTileAtPoint` 取 tile，非 `IMPASSABLE`/`INVALID` 且 `Map:IsWater(tile)` 为假（旺达 2026-12-07/08，源码+实测）。
- **随从主人读取**：单机原版无 `follower:GetLeader()`，优先探测 `GetLeader`、回退 `follower.leader`；炮弹等友方过滤不能只看 `companion` 标签（薇诺娜 2026-11-18，源码+离线断言）。
- **自动拾取 / 采集 AI**：完整照搬联机版过滤条件（`FindPickupableItem_filter`、`PICKUP_CANT_TAGS`）：跳过 `leader:GetBufferedAction().target`、装备/武器/工具/护甲、容器、陷阱与诱饵、生物、着火物、`INLIMBO`/`NOCLICK`/`irreplaceable`/光源/暖石/建筑等，单机额外跳过哈姆雷特货架 `shelfer`。
- **`FindEntities` / `FindEntity`**：`FindEntities` 至少带排除标签避免全量扫描；`FindEntity(inst, radius, fn, musttags, canttags, mustoneoftags)` 四份单机源码都支持第 6 个参数（沃特 2026-11-07，源码）。
- **单机 `merm` 不能雇佣且白天睡觉**：原版无 `trader`/`follower`，`mermbrain` 无 leader 节点。补组件并在 `AddBrainPostInit` 往 `self.bt.root.children` 插节点（设 `.parent`，插在 `ShouldGoHome` 之前；`WhileNode` 为 `ParallelNode{ConditionNode(cond, name), node}`，按名字找看 `children[1].name`；`behaviours/follow` 在回调里 `require`）。原版鱼人白天睡觉（`ShouldSleep = GetClock():IsDay()`），要白天做事（跟随、候选走王座、守卫巡逻）须包装 `sleeper.sleeptestfn` / `waketestfn` 并在进入流程时 `WakeUp()`（沃特 2026-11-07/08，源码）。
- **生物对 `merm` 的态度和 DST 不同**：单机青蛙打任何有物品栏的目标（含沃特），单机猪人只打 `monster` 且谁喂都跟。单机 `combat.targetfn` 是普通字段，猪人变身会再调 `SetRetargetFunction`，两处一起包装（沃特 2026-11-07，源码）。
- **随从的 `death` 回调里可能已无 leader**：单机 `PushEvent` 按监听实体 `pairs` 遍历，Leader 的 `RemoveFollower` 可能先跑。死亡时要用 leader 的逻辑，在 `Follower:SetLeader` 时记到实例上，死亡后不清除（沃特 2026-11-07，实测）。
- **`TUNING.RESEARCH_MACHINE_DIST` 单机只有 4**：`Builder:EvaluateTechTrees` 每帧只找 4 格内的 `prototyper`（沃特 2026-11-07，实测）。

## 存档与世界身份

- **跨世界身份**：用 `SaveGameIndex` 区分：`GetCurrentMode`、`GetSlotWorld`、`GetCurrentCaveNum`、`GetCurrentCaveLevel`（洞穴号是第二个参数，易写反）。
- **进出洞穴、火山会带走全部随从**：`SaveIndex:GetSaveFollowers`（只在本体 `saveindex.lua`）对 `leader.followers` 里每个活着的随从 `GetPersistData` 后 `Remove()`，到新世界再生成并 `SetLeader`。如果宠物另由角色组件 `OnSave`/`OnLoad` 管理，每走一次洞穴就多一只（或触发 `onremove` 导致羁绊归零）。包装 `GetSaveFollowers`：调用前把自管宠物与正在骑的坐骑临时移出 `followers` 表、调用后放回，并合并已有副本（沃尔特 2026-11-05、温蒂 2026-11-11，源码）。
- **SW/Hamlet 随从水上跟随三件套**：`amphibious` 标签（否则 `driver` 上船时 `HibernateLandFollowers` 清掉 `follower.leader`）、`follower:SetFollowExitDestinations({EXIT_DESTINATION.LAND, EXIT_DESTINATION.WATER})`、两栖物理 `MakeAmphibiousGhostPhysics`（Base/RoG 无这些 API，先探测）。原版 `entitysleep` 牵引仅在距离 > 40 时触发，地图回绕与跨世界读档后补周期距离检查（温蒂 2026-11-11，源码）。
- **哈姆雷特室内切世界**：同一时间只加载一个室内，跨世界存档前先离开当前房间（同原版 `TravelBetweenWorlds`）；室内传送不能当成「出到室外」处理，否则掉进虚空黑屏。
- **读档应用顺序**：组件尽早 `AddComponent`，`OnLoad` 兼容旧字段名，读档后延迟一帧再应用技能效果。
- **每 tick 的更新顺序**：`update.lua` 的 `Update(dt)` 先 `RunScheduler`（`DoTaskInTime(0)` 的任务落在下一 tick，并在同一 tick 内先于所有组件的 `OnUpdate`），再依次跑静态组件、`ProcessStopUpdatingComponents`、实体的 `cmp:OnUpdate`（`keeponland`、`oldager` 在这里）、`SGManager`、`BrainManager`。`EntityScript:LongUpdate(dt, ignore_player)` 不是调度器轮询：只跑 `StaticComponentLongUpdates` 和各实体的 `LongUpdate`，不会触发待执行任务，`ignore_player = true` 时跳过玩家及其拥有/跟随的实体。读档后的 tick 在淡入回调 `SetPause(false)` 之前是冻结的（旺达 2026-12-07，源码+实测：跨世界读档时读档任务在 tick 1 跑、早于 `keeponland` 首次更新）。
- **自定义 `direction` 的跨世界读档**：`LoadSlot` → `DoLoadWorld` 把 `modes[world].playerdata`（`EnterWorld` 存的玩家记录）交给 `PopulateWorld`，出生坐标取目标世界 `savedata.playerinfo` 的 x/z；只有 `SaveGameIndex:GetDirectionOfTravel()` 命中原版分支（`ascend` / `descend` / `shipwrecked` / `sailhome` / `ascend_volcano` / `descend_volcano`）才换到对应入口实体并（火山）重新挂船。`EnterWorld` 先把 `modes[world].file` 置 nil，再用 `CheckPersistentStringExists` 决定读档还是生成；`HasWorld` 只看 `file ~= nil`。追时钟 `LongUpdateOrSync` 只对四个原版方向置 `ExecutingCaveCatchup` 并 `LongUpdate(delta, true)`，其他方向的 delta 按玩家年龄与时钟出发日计算且不忽略玩家（玩家组件会收到 `LongUpdate`）（DLC0002/0003 `gamelogic.lua`，旺达 2026-12-07，源码）。
- **读档时序**：`InteriorSpawner:OnLoad` 在玩家读档前同步设好 `current_interior`；`Inventory:OnLoad` 在玩家 `SetPersistData` 内立即 `SpawnSaveRecord` 生成背包物品，所以背包物品组件的 `OnLoad`（如 `recallmark`）早于世界实体的 `LoadPostPass` 循环（船的 `drivable` 重挂在其后）；`LoadSavedFollowers` 在 `LoadPostPass` 之后。玩家状态图不随存档保存，读档后从 `idle` 开始。需要在「任何组件更新前」落位的逻辑放在随玩家读档的组件 `OnLoad` 里（旺达 2026-12-07，源码+实测）。
- **SW 的 `keeponland`**：玩家没在开船、状态图不忙、存活时，`OnUpdateSw` 用 `FindGroundOffset`（半径 1 再 5）找落脚点并把人拉过去，找不到就 `health:Kill("drowning")`；`volcano.lua` 登火山前 `ForceStopUpdating()`。海面上的到账、落点逻辑要把它算在内（DLC0002 `keeponland.lua`，旺达 2026-12-07，源码）。
- **海面落点与回到船上（SW）**：单机的船不是可站立平台，人被传到海面坐标而没在开船时，`keeponland` 会把人拉到 5 格内的陆地，否则 `Kill("drowning")`（无视无敌）。联机版里能在船上做的标记/落点，移植后要在开船时拒绝做标记；旧存档里的海面标记，落点先按地块判可站立（`Map:GetTileAtPoint` + `Map:IsWater`），跨世界到账在延迟一拍的任务里（世界实体已生成）用 `TheSim:FindEntities(x, 0, z, r)` 找 `drivable.driver == nil` 的船，`driver:OnMount(boat)` + `drivable:OnMounted(player)` 上船（原版 `descend_volcano`/`keeponland` 作弊分支的同一对调用），找不到船就 `FindGroundOffset` 半径逐级放大找最近陆地；同世界传送只落最近陆地不上船。`driver.lastvehicle` 是 GUID 引用，`Driver:LoadPostPass` 只在当前世界能解析，经火山再回海难时为 nil，不能只靠它。不要在模组状态图状态里上船：`SetStateGraph` 会换掉状态图实例，旧状态的 `onexit`（恢复无敌、影子）不再执行（DLC0002 `driver.lua`/`drivable.lua`/`keeponland.lua`，旺达 2026-12-08，源码+实测）。
