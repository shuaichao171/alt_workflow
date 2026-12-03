# 饥荒联机版原版角色贴图参考库

覆盖本机安装源码列出的 **19 位可玩角色、54 个 build、5720 张部件 PNG**。

默认外观、年龄/体型/变形/开花状态、默认幽灵和胡须成长覆盖件分别登记。来源为安装版的官方角色列表及默认 skin 映射，未将收藏皮肤、物品或技能特效混入角色清单。

![默认头部/部件参考，非完整角色装配](default_heads_overview.png)

## 使用方法

- 先选角色与状态，打开对应拆件总览，再查看 symbol 文件夹里的原始尺寸 PNG。
- 普通头部不附脖子，保留下颌；头发、五官与衣领归属按实际模板检查。
- SCML 是从 Build 恢复的文件、画布与 pivot 参考；本库不提供完整动作或原始作者骨架。
- 保留透明画布、半透明像素和超界 pivot；不要为视觉居中而紧裁或改原点。
- `catalog.json` 提供角色/build映射与源码证据；每套 `_source_reference.json`、`_reference_audit.json` 保存来源与文件哈希。
- `_sources/` 为配对 build.bin 与图集后生成的完整本地资源包；游戏安装目录与先前用户提供的旺达/Wilson样本均未修改。

## 角色与部件

| 角色 | 类型 | Build | PNG | 拆件总览 | SCML |
| --- | --- | --- | ---: | --- | --- |
| wilson | 默认外观 | `wilson` | 132 | [查看](builds/wilson/_contact_sheet.png) | [打开](builds/wilson/wilson.scml) |
| wilson | 自然成长覆盖件 | `beard` | 27 | [查看](builds/beard/_contact_sheet.png) | [打开](builds/beard/beard.scml) |
| wilson | 默认幽灵 | `ghost_wilson_build` | 61 | [查看](builds/ghost_wilson_build/_contact_sheet.png) | [打开](builds/ghost_wilson_build/ghost_wilson_build.scml) |
| willow | 默认外观 | `willow` | 134 | [查看](builds/willow/_contact_sheet.png) | [打开](builds/willow/willow.scml) |
| willow | 默认幽灵 | `ghost_willow_build` | 62 | [查看](builds/ghost_willow_build/_contact_sheet.png) | [打开](builds/ghost_willow_build/ghost_willow_build.scml) |
| wolfgang | 默认外观 | `wolfgang` | 124 | [查看](builds/wolfgang/_contact_sheet.png) | [打开](builds/wolfgang/wolfgang.scml) |
| wolfgang | 基础状态 | `wolfgang_mighty` | 123 | [查看](builds/wolfgang_mighty/_contact_sheet.png) | [打开](builds/wolfgang_mighty/wolfgang_mighty.scml) |
| wolfgang | 基础状态 | `wolfgang_skinny` | 123 | [查看](builds/wolfgang_skinny/_contact_sheet.png) | [打开](builds/wolfgang_skinny/wolfgang_skinny.scml) |
| wolfgang | 默认幽灵 | `ghost_wolfgang_build` | 60 | [查看](builds/ghost_wolfgang_build/_contact_sheet.png) | [打开](builds/ghost_wolfgang_build/ghost_wolfgang_build.scml) |
| wendy | 默认外观 | `wendy` | 159 | [查看](builds/wendy/_contact_sheet.png) | [打开](builds/wendy/wendy.scml) |
| wendy | 默认幽灵 | `ghost_wendy_build` | 61 | [查看](builds/ghost_wendy_build/_contact_sheet.png) | [打开](builds/ghost_wendy_build/ghost_wendy_build.scml) |
| wx78 | 默认外观 | `wx78` | 148 | [查看](builds/wx78/_contact_sheet.png) | [打开](builds/wx78/wx78.scml) |
| wx78 | 默认幽灵 | `ghost_wx78_build` | 60 | [查看](builds/ghost_wx78_build/_contact_sheet.png) | [打开](builds/ghost_wx78_build/ghost_wx78_build.scml) |
| wickerbottom | 默认外观 | `wickerbottom` | 162 | [查看](builds/wickerbottom/_contact_sheet.png) | [打开](builds/wickerbottom/wickerbottom.scml) |
| wickerbottom | 默认幽灵 | `ghost_wickerbottom_build` | 60 | [查看](builds/ghost_wickerbottom_build/_contact_sheet.png) | [打开](builds/ghost_wickerbottom_build/ghost_wickerbottom_build.scml) |
| woodie | 默认外观 | `woodie` | 122 | [查看](builds/woodie/_contact_sheet.png) | [打开](builds/woodie/woodie.scml) |
| woodie | 基础状态 | `werebeaver_build` | 58 | [查看](builds/werebeaver_build/_contact_sheet.png) | [打开](builds/werebeaver_build/werebeaver_build.scml) |
| woodie | 基础状态 | `weregoose_build` | 108 | [查看](builds/weregoose_build/_contact_sheet.png) | [打开](builds/weregoose_build/weregoose_build.scml) |
| woodie | 基础状态 | `weremoose_build` | 170 | [查看](builds/weremoose_build/_contact_sheet.png) | [打开](builds/weremoose_build/weremoose_build.scml) |
| woodie | 默认幽灵 | `ghost_werebeaver_build` | 61 | [查看](builds/ghost_werebeaver_build/_contact_sheet.png) | [打开](builds/ghost_werebeaver_build/ghost_werebeaver_build.scml) |
| woodie | 默认幽灵 | `ghost_weregoose_build` | 61 | [查看](builds/ghost_weregoose_build/_contact_sheet.png) | [打开](builds/ghost_weregoose_build/ghost_weregoose_build.scml) |
| woodie | 默认幽灵 | `ghost_weremoose_build` | 61 | [查看](builds/ghost_weremoose_build/_contact_sheet.png) | [打开](builds/ghost_weremoose_build/ghost_weremoose_build.scml) |
| woodie | 默认幽灵 | `ghost_woodie_build` | 61 | [查看](builds/ghost_woodie_build/_contact_sheet.png) | [打开](builds/ghost_woodie_build/ghost_woodie_build.scml) |
| wes | 默认外观 | `wes` | 144 | [查看](builds/wes/_contact_sheet.png) | [打开](builds/wes/wes.scml) |
| wes | 默认幽灵 | `ghost_wes_build` | 60 | [查看](builds/ghost_wes_build/_contact_sheet.png) | [打开](builds/ghost_wes_build/ghost_wes_build.scml) |
| waxwell | 默认外观 | `waxwell` | 122 | [查看](builds/waxwell/_contact_sheet.png) | [打开](builds/waxwell/waxwell.scml) |
| waxwell | 默认幽灵 | `ghost_waxwell_build` | 107 | [查看](builds/ghost_waxwell_build/_contact_sheet.png) | [打开](builds/ghost_waxwell_build/ghost_waxwell_build.scml) |
| wathgrithr | 默认外观 | `wathgrithr` | 127 | [查看](builds/wathgrithr/_contact_sheet.png) | [打开](builds/wathgrithr/wathgrithr.scml) |
| wathgrithr | 默认幽灵 | `ghost_wathgrithr_build` | 61 | [查看](builds/ghost_wathgrithr_build/_contact_sheet.png) | [打开](builds/ghost_wathgrithr_build/ghost_wathgrithr_build.scml) |
| webber | 默认外观 | `webber` | 142 | [查看](builds/webber/_contact_sheet.png) | [打开](builds/webber/webber.scml) |
| webber | 自然成长覆盖件 | `beard_silk` | 27 | [查看](builds/beard_silk/_contact_sheet.png) | [打开](builds/beard_silk/beard_silk.scml) |
| webber | 默认幽灵 | `ghost_webber_build` | 60 | [查看](builds/ghost_webber_build/_contact_sheet.png) | [打开](builds/ghost_webber_build/ghost_webber_build.scml) |
| winona | 默认外观 | `winona` | 124 | [查看](builds/winona/_contact_sheet.png) | [打开](builds/winona/winona.scml) |
| winona | 默认幽灵 | `ghost_winona_build` | 61 | [查看](builds/ghost_winona_build/_contact_sheet.png) | [打开](builds/ghost_winona_build/ghost_winona_build.scml) |
| warly | 默认外观 | `warly` | 157 | [查看](builds/warly/_contact_sheet.png) | [打开](builds/warly/warly.scml) |
| warly | 默认幽灵 | `ghost_warly_build` | 61 | [查看](builds/ghost_warly_build/_contact_sheet.png) | [打开](builds/ghost_warly_build/ghost_warly_build.scml) |
| wortox | 默认外观 | `wortox` | 166 | [查看](builds/wortox/_contact_sheet.png) | [打开](builds/wortox/wortox.scml) |
| wortox | 默认幽灵 | `ghost_wortox_build` | 63 | [查看](builds/ghost_wortox_build/_contact_sheet.png) | [打开](builds/ghost_wortox_build/ghost_wortox_build.scml) |
| wormwood | 默认外观 | `wormwood` | 175 | [查看](builds/wormwood/_contact_sheet.png) | [打开](builds/wormwood/wormwood.scml) |
| wormwood | 基础状态 | `wormwood_stage_2` | 175 | [查看](builds/wormwood_stage_2/_contact_sheet.png) | [打开](builds/wormwood_stage_2/wormwood_stage_2.scml) |
| wormwood | 基础状态 | `wormwood_stage_3` | 166 | [查看](builds/wormwood_stage_3/_contact_sheet.png) | [打开](builds/wormwood_stage_3/wormwood_stage_3.scml) |
| wormwood | 基础状态 | `wormwood_stage_4` | 166 | [查看](builds/wormwood_stage_4/_contact_sheet.png) | [打开](builds/wormwood_stage_4/wormwood_stage_4.scml) |
| wormwood | 默认幽灵 | `ghost_wormwood_build` | 61 | [查看](builds/ghost_wormwood_build/_contact_sheet.png) | [打开](builds/ghost_wormwood_build/ghost_wormwood_build.scml) |
| wurt | 默认外观 | `wurt` | 146 | [查看](builds/wurt/_contact_sheet.png) | [打开](builds/wurt/wurt.scml) |
| wurt | 基础状态 | `wurt_powerup` | 145 | [查看](builds/wurt_powerup/_contact_sheet.png) | [打开](builds/wurt_powerup/wurt_powerup.scml) |
| wurt | 默认幽灵 | `ghost_wurt` | 63 | [查看](builds/ghost_wurt/_contact_sheet.png) | [打开](builds/ghost_wurt/ghost_wurt.scml) |
| walter | 默认外观 | `walter` | 135 | [查看](builds/walter/_contact_sheet.png) | [打开](builds/walter/walter.scml) |
| walter | 默认幽灵 | `ghost_walter` | 61 | [查看](builds/ghost_walter/_contact_sheet.png) | [打开](builds/ghost_walter/ghost_walter.scml) |
| wanda | 默认外观 | `wanda` | 150 | [查看](builds/wanda/_contact_sheet.png) | [打开](builds/wanda/wanda.scml) |
| wanda | 基础状态 | `wanda_old` | 176 | [查看](builds/wanda_old/_contact_sheet.png) | [打开](builds/wanda_old/wanda_old.scml) |
| wanda | 基础状态 | `wanda_young` | 149 | [查看](builds/wanda_young/_contact_sheet.png) | [打开](builds/wanda_young/wanda_young.scml) |
| wanda | 默认幽灵 | `ghost_wanda_build` | 61 | [查看](builds/ghost_wanda_build/_contact_sheet.png) | [打开](builds/ghost_wanda_build/ghost_wanda_build.scml) |
| wonkey | 默认外观 | `wonkey` | 148 | [查看](builds/wonkey/_contact_sheet.png) | [打开](builds/wonkey/wonkey.scml) |
| wonkey | 默认幽灵 | `ghost_wonkey_build` | 63 | [查看](builds/ghost_wonkey_build/_contact_sheet.png) | [打开](builds/ghost_wonkey_build/ghost_wonkey_build.scml) |

## 来源与复建

清单依据：`databundles/scripts.zip` 中 `scripts/constants.lua` 的 `DST_CHARACTERLIST`，以及 `scripts/prefabs/skinprefabs.lua` 中各 `*_none` 的 skins 表；具体行号和安装包 SHA-256 见 `roster_plan.json`。

使用工作流 `dst-asset-tools` 的 Build 反编译器；动态图集适配来自 MIT 开源实现，版本和完整许可证保存在 `_tools/decode_dyn_sources.txt`、`_tools/decode_dyn_LICENSE.txt`。

复建工具位于 `_tools/`，路径由参数提供。导出器仅接受显式角色清单，验证输入哈希，不覆盖来源变化或未验证的已有目录。先运行导出，再运行独立 audit，最后生成索引。

在本库根目录运行以下命令；占位路径从工作流私有路径表取得，导出到新的目录以保留当前快照：

```powershell
python -X utf8 _tools/export_character_library.py --data "<DST_DATA_DIR>" --asset-skill "<工作流根>/skills/dst-asset-tools" --plan roster_plan.json --output "<新库目录>"
python -X utf8 _tools/audit_reference_library.py --library "<新库目录>"
python -X utf8 _tools/finalize_reference_library.py --library "<新库目录>"
```

自动检查覆盖 PNG 解码、SCML 引用/尺寸/路径、透明状态、文件哈希及原点元数据；不等于每帧目视、官方 Spriter 加载或游戏内验证。
