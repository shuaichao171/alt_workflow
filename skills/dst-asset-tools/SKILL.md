---
name: dst-asset-tools
description: 解析、转换或校验《饥荒》及《饥荒联机版》的动画、Build、贴图与音频二进制资源，包括原版玩家动作查帧、解包、纯动作包核验、SCML 与动画 ZIP 互转、图集与哈希工具。
---

# 《饥荒》二进制资产工具

> 何时使用：需要解析、修改或转换《饥荒》二进制资产——`anim.bin`、`build.bin`、`.tex`、`.fsb`、`.fev`，或做 Klei 哈希反查、碰撞盒重算、图集打包、资源名提取，或 **SCML ↔ 动画 ZIP 互转**。纯 Python 标准库；基础二进制工具来自 DMT 行为分析，SCML 主链路移植自 dst-lan，并按官方 SCML 规范修正采样。各模块验证范围见下文，不将历史全语料结论推广到新增功能。

## 前置条件

- Python 3.10+，无第三方依赖（`code/` 自带数据文件）
- ktech/krane（可选，作黄金参照）：路径见 `private/paths.md` 的 `KTOOLS_DIR`

## 功能 → 工具

`cd` 到本技能目录后运行；以下 `python tools/xxx.py` 均可直接使用。

| 功能 | 工具 | 示例 |
| --- | --- | --- |
| .tex → PNG | `tools/tex2png.py` | `python tools/tex2png.py atlas-0.tex out.png [--mip 3] [--raw]` |
| PNG → .tex | `tools/png2tex.py` | `python tools/png2tex.py in.png out.tex [--fmt dxt5\|rgb\|rgba] [--no-mips] [--no-premultiply]` |
| 动画改名/朝向/帧率（anim.bin/build.bin/zip） | `tools/anim_edit.py` | `--list` / `--rename-anim OLD NEW` / `--rename-symbol OLD NEW` / `--set-facing NAME 0x30` / `--framerate 30` |
| 只读查原版动作、换装图层与挂点 | [tools/action_reference.py](tools/action_reference.py) | `python tools/action_reference.py action.zip --anim idle_loop --build-zip player.zip --frame 0`，见[查帧与解包示例](#玩家动作查帧与解包) |
| 只读核验现有玩家的纯动作 ZIP | [tools/check_player_action.py](tools/check_player_action.py) | 核对包内只有 `anim.bin`、动作名、bank、方向、帧率和逐帧通道，见[纯动作包检查](#纯动作包检查) |
| 动画 ZIP → SCML + PNG（内置反编译） | `tools/decompile_anim.py` | `python tools/decompile_anim.py animation.zip 新目录 [--build-zip build.zip] [--missing-images placeholder] [--json]` |
| SCML + PNG → 动画 ZIP（内置编译） | `tools/compile_anim.py` | `python tools/compile_anim.py project.scml 新文件.zip [--size-limit 2048] [--format dxt5\|rgba] [--no-mips] [--json]` |
| SCML ↔ ZIP 统一入口 | `tools/scml_convert.py` | `scml2zip in.scml new.zip [--build 名称]` / `zip2scml in.zip 新目录 [--name SCML文件名]`，各子命令支持 `--help` |
| 碰撞盒重算（纯几何 C' 公式） | `tools/collision_calc.py` | `python tools/collision_calc.py anim.bin build.bin [--apply] [--anim NAME]`，按动画变体输出 |
| 图集打包（shelf 装箱） | `tools/atlas_pack.py` | `python tools/atlas_pack.py PNG目录 输出前缀 [--size 2048] [--gap 0]` |
| .fsb 音库提取 | `tools/fsb_extract.py` | 自动按格式出 .ogg/.wav/.mp3；`--list` 仅列清单 |
| .fev 声音工程解析 | `tools/fev_extract.py` | `--fdp out.fdp` 生成 FMOD Designer 骨架 XML |
| 资源名提取 | `tools/search_names.py` | `python tools/search_names.py scripts.zip out.json`；语言名称用 `names.po` 替换输入 |
| follow / anti_follow 矩阵算法 | `code/follow.py` | 见模块 docstring；`follow_symbol` 返回独立帧，`anti_follow` 原地修改 |

## 直用模块 API

```python
import sys; sys.path.insert(0, '<本技能>/code')
import build_bin, anim_bin, ktex, klei_hash, fsb, fev
bd = build_bin.Build.parse(open('build.bin','rb').read())   # 类方法 parse，不是模块级函数
ab = anim_bin.AnimBin.parse(open('anim.bin','rb').read())
ab.anims[0].name, ab.anims[0].facing, ab.anims[0].frame_rate
klei_hash.klei_hash('cb1'), klei_hash.resolve(0x31221732)  # 小写 SDBM；12,522 条内嵌字典
ktex.KTex.parse(data).decode_mip(0)                        # 返回 rgba bytes（已翻正行序）
from anim_decompile import decompile_zip, decompile_zip_to_directory
project = decompile_zip('animation.zip')                    # project.files: 相对路径 -> bytes
result = decompile_zip_to_directory('animation.zip', 'new_project')  # 输出目录必须不存在
from anim_compile import compile_scml, compile_scml_to_zip
packed = compile_scml('project.scml')                       # packed.files: anim.bin/build.bin/atlas-N.tex
compile_scml_to_zip('project.scml', 'new_animation.zip')     # 新路径，不覆盖已有 ZIP
import pngio
w, h, rgba = pngio.decode_png_bytes(data)                   # 保留本地旧字节接口，同样校验 CRC/预算
png_bytes = pngio.encode_png_bytes(w, h, rgba)
```

**API 名坑**（历史教训：错名被 except 吞掉得出"0 结果"假象）：
- `Build.parse` / `AnimBin.parse` / `KTex.parse` / `FsbBank.parse` 是类方法；模块没有同名顶层函数
- `klei_hash` 模块无 `strhash`；哈希函数也叫 `klei_hash`（`from klei_hash import klei_hash`）
- `AnimBin` 无 `bank_name`。逐条读取 `anim.root_hash`，用包内名称表交叉核对 bank。玩家的动画 bank 与提供贴图的 Build 名可能不同。
- 符号名优先查 `bd.hash_table.get(s.namehash)`（build 自带尾表），`s.resolved_name()` 只查全局字典
- `fsb.FsbBank` 的导出是方法 `b.to_ogg/to_wav/to_mp3(stream, data)`；格式在 `b.format`（15=Vorbis、11=MPEG、1-5=PCM）
- `Build.alphaverts` 是打包的 24 字节 blob，需 `struct.unpack('<6f', v)`
- `AnimBin.hashtab_present` / `Build.hashtab_present` 记录原文件是否带尾部名称表计数（含显式空表）；解析后清空 `hash_table` 仍保留计数字段，新对象默认不写空表。
- `scml.parse_scml` 是低层 XML bytes/str 解析器，不接文件路径；文件入口用 `compile_scml(path)`。旧本地 `Document(symbols,banks)` / `parse_package` / `write_scml` API 不再混入该模块，避免两套同名模型互相误用。

**贴图导出与音库校验（2026-12-05 修复）**：

- `tex2png` 默认按格式自动反预乘；`--raw` 显式禁止反预乘，仍会翻正行序。`--mip N` 从 0 起，只接受存在的非负层号；选项可放在路径前后，重复 `--mip` 取最后一个。省略输出路径时始终使用输入同名 `.png`，选项值不会变成输出文件名。
- `png2tex` 与 `fev_extract` 拒绝未知或缩写选项、缺少参数值和多余位置参数。PNG 编码仍默认 DXT5、完整 mip 链和预乘 alpha，省略输出时使用输入同名 `.tex`；选项可放在路径前后或两路径之间。FEV 无输出选项时只打印摘要；`--json` 与 `--fdp` 可同时使用。
- 这两个转换工具在写入前核对输入和全部输出的文件身份，拒绝同路径、路径别名、硬链接及链接指向造成的冲突。全部请求内容生成成功后，逐个用同目录临时文件刷新并替换独立输出；输出符号链接替换链接本身，不写其原目标。FEV 的第二个输出保存失败时可能已有第一个输出更新，会返回失败并列出已更新文件；不保证跨文件、并发路径替换或断电事务。
- `FsbBank.parse` 检查 FSB5 v0/v1 头部、流头/扩展块、名字表及声明数据区的完整性；偏移必须落在所属区域，截断统一报 `ValueError`。保留合法尾随字节、流间填充和零采样空流。`--list` 只做此结构检查，不代表音频包可导出或可播放。
- FSB 导出进一步检查 PCM 采样所需字节、Vorbis 长度前缀/包体和 MPEG 帧边界；坏输入及不支持的导出格式返回非零。全部音轨转换成功后才创建输出目录/文件，因此会同时持有源银行和各流输出；大银行需留出相应内存。路径链接/拒绝覆盖规则保持不变，磁盘 I/O 失败仍可能留下部分输出，不提供跨文件事务。
- MPEG 导出支持 MPEG-1/2 **Layer III** 的标准码率索引：按版本选择码率表和 144/72 帧长系数，并计入 padding 位；允许各帧变码率及 FSB 的帧间零填充。MPEG-2.5、保留版本、Layer I/II、free-format、无效索引和截断仍明确拒绝。依据 [FFmpeg 7 码率表](https://ffmpeg.org/doxygen/7.0/mpegaudiotabs_8h.html)与[帧头实现](https://www.ffmpeg.org/doxygen/7.0/mpegaudiodecheader_8c_source.html#l00091)；只做帧边界提取，不验证音频载荷或可选 CRC，也不保证可播放性。
- 旧 `dxt.encode_bc3_alpha` / `encode_bc23(..., 'bc3')` 的非常量 alpha 块使用降序端点，确保写出块按[Microsoft BC3 八值模式](https://learn.microsoft.com/en-us/windows/win32/direct3d10/d3d10-graphics-programming-guide-resources-block-compression#bc3)解码；常量 alpha 保持精确。该简单编码器仍为有损端点量化，不承诺最佳压缩误差；KTEX 主编码链路继续使用 `squish_port`。
- `search_names.py` 的 ZIP 输出是各类资源名的排序去重数组字典；逐项读取实际 Lua 成员，读取或 CRC 校验失败时整次扫描报错，不保存漏项清单。同名 ZIP 成员分别读取，不能只重复扫描最后一项。
- PO 输出为按原顺序排列的 `[内部名, 译名]` 数组，保留重复条目，空结果为 `[]`。UTF-8（可带 BOM）输入按所有条目分界，名称与译文只在同一条目配对，名称条目的空译文跳过。支持单行、无转义、非复数的 `STRINGS.NAMES.*` 条目；不支持或缺少 `msgstr` 字段的名称条目、无法可靠识别的 context 明确报错，不输出截断译文。普通多行 header、已明确是非名称的 UI 条目可忽略；这不是完整 gettext 解析器。
- 资源索引的输出不得与输入为同一文件，包含规范路径别名、硬链接及链接指向。扫描、序列化和暂存失败时保留输入与旧输出；完整结果在同目录排他暂存、刷新后替换输出。独立旧输出可更新；输出若是指向其他文件的符号链接，会替换链接本身，原目标文件不变。不支持运行期间并发替换输入、输出或父目录，也不承诺断电恢复事务。
- 新增回归只使用合成字节和临时文件，覆盖 raw/default 像素、mip 参数、上述截断边界、MPEG-1/2 帧长与拒绝范围、BC3 写出调色板、PO/ZIP 模型与错误传播、转换 CLI 参数、输入及输出间身份冲突、保存失败保护；未重跑历史游戏语料或执行音频解码。

**碰撞与跟随的接口约定（2026-12-05 修复）**：

- `collision_calc.calc` / CLI 的 JSON 为按 ANIM 原始索引排列的列表，每项包含 `index`、`name`、`root_hash`、`facing`、`quads`，替代旧的动画名字典。同名不同变体分别保留；`--anim NAME` 按完整字面名筛选，预览和 `--apply` 使用同一范围。
- 符号帧按 `num <= frame < num + duration` 唯一匹配；缺符号、缺帧或区间重叠拒绝写入。空元素/无顶点帧输出 `null` 并保留原包围盒。`--apply` 全部算完并重新解析后原子替换输入，普通保存失败不会截断原文件；不提供外部并发修改的文件系统事务。
- `follow_symbol` 复制帧、元素、事件及可变扩展字段，重复调用不会累积改动输入，输出可独立编辑。合成回归覆盖输入共享、重采样、多锚点和异常中断；这不扩大其他矩阵选项的验证范围。
- 后续部分继承修复按列向量使用 `T * R * S * Local * Child`，两个位置轴继承的是锚点世界坐标，不再被旋转/缩放；旋转圆平均仍保留各锚点自己的位置。合成回归覆盖位置/旋转/缩放开关、圆平均、镜像与非等比缩放、局部和子元素矩阵；默认全继承保留原始锚点矩阵（含剪切/退化矩阵）。未改 `anti_follow`，未重跑真实游戏或应用对照。

## 玩家动作查帧与解包

给[现有玩家制作动作](../dst-modding/animation/07-现有玩家动作.md)时，在本技能目录运行。先按本机路径表设置 `DST_DATA_DIR`。下例从原版普通玩家待机取一帧，换动作时先用 `anim_edit.py 包名.zip --list` 找实际动作名。

```powershell
$animDir = Join-Path $env:DST_DATA_DIR 'anim'
$pack = Join-Path $animDir 'player_idles.zip'
$hero = Join-Path $animDir 'wilson.zip'
$raw = python tools/action_reference.py $pack --anim idle_loop --build-zip $hero --frame 0
if ($LASTEXITCODE -ne 0) { throw '查帧失败' }
$ref = $raw | ConvertFrom-Json
$ref.variants | Select-Object bank,name,facing,fps,frame_count,events
$side = $ref.variants | Where-Object { $_.facing -eq 5 }
$side.poses[0].elements | Select-Object z_index,layer,occurrence,symbol,symbol_frame
$ref.unresolved | Group-Object symbol,reason | Select-Object Name,Count
```

- 命令只读 ZIP，向标准输出写 JSON。按 `--anim` 字面名保留所有 bank 和方向。省略 `--frame` 只看摘要。可重复指定 `--frame 0 --frame 6`，帧号从 0 起，须在每个匹配变体内有效。上例 `5` 是该待机的左右掩码。
- `elements` 按反编译器的 `z_index` 升序排列。`index` 为 BIN 原始下标，`occurrence` 为本帧同层第几次出现，从 0 起。`matrix` 的两行为 `[a,c,tx]`、`[b,d,ty]`。未知名称显示十六进制哈希。
- `matches` 分列动作自带的 `embedded` 与补充的 `external` Build。按素材帧号与持续区间匹配，`pivot_px` 从完整画布左上角向右、向下量取。结果不模拟装备覆盖优先级，也不检查纹理可见性。
- `unresolved` 汇总所选动作**所有帧**在给定 Build 中都未匹配的引用，区分缺 symbol 和帧号空档。无 Build 时为 `null`。查皮肤、装备、特效或角色差异后再判断，不能直接忽略或判定缺图。

**实际解包**另用下方反编译器。先将 `$project` 设为目标项目的绝对目录，输出到不存在的新目录。该命令处理整个 ZIP。下例仅供本地分析含外部换装通道的原版包，逐项复核 `warnings`。正常解包默认去掉 `--missing-images placeholder`，缺图即报错。

```powershell
$refDir = Join-Path $project '_ai_work/refs/idle-reference'
python tools/decompile_anim.py $pack $refDir --build-zip $hero --name idle_reference --missing-images placeholder --json
```

给反编译器传入 `--build-zip` 后，它只使用指定包的 Build。若原动作另有专属贴图，须单独核对原包。透明占位只帮助阅读轨道，不能据此验收实际外观。反编译出来的 `looping` 也要回到实际播放调用核对。

## 纯动作包检查

[现有玩家动作](../dst-modding/animation/07-现有玩家动作.md)复用游戏内现有分件时，按纯 ANIM 交付。下方的 `compile_anim.py` 和 `scml_convert.py scml2zip` 默认生成带 Build 与图集的完整包，不能直接用含人物示意图的工程来交付纯动作。官方链可从只含 `animation.xml` 的中间 ZIP 构建，详见[验收导出与游戏接入](../dst-modding/animation/04-验收导出与游戏接入.md#53-游戏实际贴图替换与原点验证)。

在本技能目录，令 `$runtimeZip` 指向已编译的游戏动作包。下面是[回眸撩发闪避](../../references/dst/player-actions/hair-dodge.md)的检查参数。按新动作实际契约修改。

```powershell
$checks = @(
    '--anim', 'avd_hair_dodge', '--bank', 'wilson',
    '--facing', '0x05', '0x08', '0x02', '--frames', '60', '--no-events',
    '--layers', 'HEAD', 'HEAD_HAT', 'HAT', 'ARM_normal', 'ARM_carry', 'SWAP_BODY', 'SWAP_BODY_TALL',
    '--symbols', 'headbase', 'headbase_hat', 'swap_hat', 'swap_object', 'torso', 'foot', 'foot', 'hand', 'hand', 'hand'
)
python tools/check_player_action.py $runtimeZip @checks
if ($LASTEXITCODE -ne 0) { throw '玩家纯动作包核验失败' }
```

- 仅用于根目录只有 `anim.bin` 的包。校验 ZIP、ANIM v4、目标基名的全部变体、指定 bank、方向集合、30 Hz 和非空帧。`--facing` 填实际掩码，`--bank` 默认 `wilson`。失败返回非零，成功输出 JSON、动画二进制 SHA-256 与同包尚未检查的其他动作名。多段动作需分段核对。
- `--frames`、`--no-events`、`--layers`、`--symbols` 均可省略。图层和符号分别按哈希统计每一帧，重复名称表示最少出现次数。示例中三条 `hand` 引用包含空手和持物两种互斥分支。只在部分帧出现的通道另用 `action_reference.py --frame` 定位。检查不判断显隐、姿势、素材是否存在或实机效果。
- 有专属道具 Build 的完整包走常规验包和实际装备核对，不适用此纯包检查。不能为了通过检查删除必需素材。

## 内置动画反编译

```sh
python tools/decompile_anim.py animation.zip new_project
python tools/decompile_anim.py anim_only.zip new_project --build-zip build.zip
# 缺图默认报错；只有明确接受不可恢复素材时才允许透明占位：
python tools/decompile_anim.py animation.zip new_project --missing-images placeholder --json
```

- 纯 Python 标准库，复用 `anim_bin` / `build_bin` / `ktex` / `pngio`；无需 Node、VS Code、DMT 或 krane。核心移植自 **dst-lan** 的 `anim2/decompile.ts`（MIT-0），不是根据 DMT 行为重新推断的实现。
- 接受 ANIM v4 / BILD v6；支持完整包、动画包 + 独立 Build、纯 Build；同一包若有多个 `anim.bin` 或 `build.bin` 则拒绝，避免任意挑选。图集相对 `build.bin` 所在目录定位。
- 恢复原画布、轴心、图集裁片、持续帧和稀疏帧编号；不只导出裁剪后的图片。支持 2D DXT3/DXT5/RGB888/RGBA8888 图集。DXT1 与应用扩展 ETC2/ASTC 暂不接受，避免继承尚未验证的解码行为。
- 使用辅助骨骼表达逐帧矩阵（包含镜像、剪切、奇异变换）；保留绘制层级、重复层、方向和事件顺序。原始骨骼命名、插值曲线等未写入 BIN 的信息不可恢复。
- 时间使用 `floor(frame_index * 1000 / fps + .5)` 的绝对帧量化；不累计 33ms。`dst_name` / `dst_facing` / `dst_fps` / `dst_frame_count` / `dst_hash` / `dst_z` / `dst_order` 是往返扩展，**不是标准 SCML 字段**，第三方编辑器保存时可能丢弃；它们与 dst-lan 的编译器兼容。
- 名称只使用包内与哈希一致的名称表；缺名以 `symbol_hash_...` 等占位并保留原始 hash，不靠全局字典猜原名。缺图默认失败；显式占位时输出 1×1 透明 PNG 并在摘要中逐项警告。
- 输出仅允许新目录；转换在内存完成后暂存发布，不覆盖输入、既有工程或转换期间出现的目录。若发布阶段 I/O 失败，报告部分目录供检查，不伪装成完整成功。
- 限制 ZIP 输入 256 MiB / 展开 512 MiB / 20000 条目，拒绝路径穿越、大小写重名、符号链接和 CRC 错误；限制单图 32M 像素、累计图集/素材各 128M 像素、100000 输出文件、1000000 SCML key、512 MiB 输出。纯 Python 像素重建速度可能低于原 Node 实现。
- DXT 像素复用本项目 `ktech` 解码约定（插值/反预乘舍入）；与 dst-lan 的 alpha 舍入约定不同，不能宣称任意 DXT 输入逐像素完全一致。透明像素的 RGB 归零，SCML 时序/矩阵/引用语义按源算法保留。2026-12 的反编译整合先修复 BC2/BC3 倒序端点四色规则；2026-12-05 后续修复 RGB888 编码的三通道缓冲、长度和 mip，以及 BC1 解码的透明分支。新增合成测试覆盖 RGB/RGBA 单层与多层往返、PNG→TEX CLI、两种解码约定下 BC1 的正序/倒序/相等端点及全部索引，并回归 BC2/BC3 四色规则；未重跑真实游戏语料。旧 BC3 alpha 编码修复的范围见上文。

## 内置 SCML 编译

```sh
python tools/compile_anim.py new_project/build_name.scml new_animation.zip
# 诊断用无损贴图（默认仍为游戏常用的 DXT5 + 全 mip 链）：
python tools/compile_anim.py project.scml lossless.zip --format rgba --no-mips --json
```

- 纯 Python 标准库，移植 dst-lan 的 SCML 解析、采样、几何和图集流水线，复用现有 ANIM/BILD/KTEX 编码器；不需要外部工具。产物包含 ANIM v4、BILD v6 和 `atlas-N.tex`，Build 名默认取 SCML 文件名，不含扩展名。`compile_anim.py --build` / `compile_scml(build_name=...)` 只覆盖 BILD 名称，不改 bank、素材路径或 `%(prefab)s` 的源文件名替换规则；`decompile_anim.py --name` / `decompile_zip(out_name=...)` 只改输出 SCML 文件名。
- 普通 SCML 沿用源工具 30fps / 每帧 33ms / `ceil(length/33)+1` 帧的旧规则；带 `dst_fps` / `dst_frame_count` 的工程按绝对帧时间采样，并校验 length 和完整 mainline 网格。编辑时长或关键帧后应同步调整元数据，不能保留过期值。`dst_name` / `dst_facing` / `dst_hash` / `dst_z` / `dst_order` 保留往返语义。
- 支持 sprite、父子 bone、线性/instant 插值、spin、方向后缀和多 entity。普通 timeline 名递归剥离数字后缀作为 layer（如 `hand_4_35` → `hand`）；显式 `dst_hash` 不拆字面层名。字面动画后缀需 `dst_name` / `dst_facing` 才能与普通方向命名区分。
- 按 [BrashMonkey 官方 SCML 参考](https://www.brashmonkey.com/ScmlDocs/ScmlReference.html)：缺省 `spin=1`，`spin=0` 保持前一关键帧角度，file pivot 缺省 `(0,1)`。普通 SCML 在循环采样超出 length 时取模，非循环采样钳制，不作越界外推；事件按采样时刻触发，不随上一 mainline 键重复。带 `dst_*` 精确帧网格的往返保留最后一帧。
- 图像以**实际 PNG 尺寸**和 file pivot 建立几何，32px 递归块切分透明区域；连续且内容/尺寸/pivot 完全相同的素材帧合并 duration，稀疏帧号不误合并。多页图集保持 pow2、4×4 压缩块对齐；`--size-limit` 为 16..8192 的 2 次幂，`--pad` 为 0..64 的 4 的倍数，默认 4。全透明帧仍存在但不占图集。
- PNG 输入支持无隔行的 8-bit RGB/RGBA/灰度/灰度 alpha/索引，以及合法 tRNS；校验 CRC、过滤器、边界和解压长度。低位深/16-bit/Adam7 不支持，需先转换；单图 32M 像素、累计源图/图集各 128M 像素。`%(prefab)s` 图片路径替换为源 SCML 文件名（不含扩展名），不受 `--build` 影响；图片只能位于工程目录内，路径穿越和逃逸 symlink 被拒绝，缺图不静默跳过。
- 对不能可靠表达的 soundline/tagline 等、非 linear/instant 曲线、动画透明度、与 file pivot 不同的 object pivot 显式报错，不伪装成完整 Spriter 支持。拒绝重复 ID、失效引用、父骨骼循环、同 bank/name/facing 重复变体、非有限或无法写入 f32 的数值。
- XML 限 32 MiB / 1000000 节点 / 64 层，拒绝 DTD/实体；单动画限 100000 帧，全部动画限 1000000 帧及 1000000 元素/事件；最多 100000 图片、4000000 Build 顶点、512 MiB 产物。纯 Python DXT5 编码可能较慢；输出等价不意味着图集压缩、mip 或归档字节与 DMT/dst-lan 相同。
- ZIP 仅写入**新路径**，暂存、fsync 后用同目录 hardlink 排他发布；已有文件/链接或转换期间出现的目标不覆盖。文件系统不支持 hardlink 时明确失败，临时文件会清理，不退化为覆盖式写入。此处“发布”只指本地文件，不执行网络上传。

## 动画读写回归测试

在本技能目录运行（纯合成样本，不需要游戏文件或外部工具）：

```sh
python -m unittest discover -s tests -p "test_*.py" -v
```

覆盖 ANIM/BILD 缺省尾表、显式空尾表、非空尾表、清空/新增名称、no-op 改写与不完整计数字段；包含事件、方向、矩阵、持续帧和顶点的样本执行字节级往返。CLI 测试实际运行 BIN/ZIP 编辑，验证未修改成员内容/ZIP 元数据、符号与根哈希联动、失败不覆盖输入，以及保存阶段 I/O 故障回滚。

新增反编译测试覆盖原画布/轴心/多页裁片/alpha/持续与稀疏帧、逐帧仿射变换、重复层/深度/朝向/事件、独立 Build、缺图、损坏包、预算与新目录发布。可选对照需将 `DST_LAN_REFERENCE` 设为已编译的源项目根目录（需 Node 与源项目依赖），测试同包 SCML/像素，以及 Python SCML → 源编译器 → ANIM 的 4 种帧率 × 901 帧语义往返。设置 `DST_DECOMPILE_ZIP` 可启用本地真实包检查，分离素材时再设 `DST_DECOMPILE_BUILD`。这些环境变量不写入仓库；默认测试不需要它们，不宣称重跑全部游戏语料。

编译测试进一步覆盖纯 Python ZIP → SCML → ZIP 的 4 种帧率 × 901 帧往返（名称/朝向/哈希/事件/矩阵/稀疏帧）、RGBA 像素无损回读、旧 SCML 线性/instant/spin/骨骼采样、多页图集、PNG 灰度/索引/透明与损坏输入、输出竞态/暂存 I/O 故障。相同可选环境变量还启用源编译器 ANIM/BILD 对照及本地真实包 Python 编译往返；真实包默认用 RGBA 验证几何/语义，不把 DXT 有损像素差误判为错误。

合并回归另覆盖两种素材不串图、24fps/镜像/剪切/奇异矩阵往返、SCML 缺省值和尾帧边界、单次事件、统一 CLI 的命名选项与拒绝覆盖，以及旧 PNG 字节接口的校验。

### 本地 SCML 实现整合结论（2026-12）

本地早期实现针对 DMT 样例行为对齐，不能作为一般 SCML 正确性的依据。合成反例确认：旧导出固定 `folder=0` 导致多素材串图，24fps 往返变 30fps，镜像及父骨骼丢失，`instant` 和 `spin` 被忽略。合并采用已补回归的 dst-lan 主链路，保留本地统一命令、`--build` / `--name` 和 PNG 字节 API；不保留第二套默认转换算法。此前 DMT 黄金样本的字节等同结果不适用于这条新链路，也不承诺第三方编辑器保留 `dst_*` 扩展或完整 Spriter 功能。

- `AnimBin.parse` 仅接受 ANIM v4：校验头部元素/帧/事件总数，按剩余字节限制各级计数，拒绝截断、非有限数值、非正帧率、无效 UTF-8 和重复名称哈希。
- `Build.parse` 仅接受 BILD v6：同样校验计数、截断、数值和名称，额外检查帧总数、重复符号哈希和顶点引用越界；不推断图集像素等外部依赖。
- 上述格式校验失败统一为 `ValueError`。这是合成样本的格式安全校验，不代表已对当前改动重跑历史全游戏语料。

### 动画 CLI 安全约定

- 动画名称按二进制里的**完整字面名称**匹配；`walk_up` 不是 `walk`。改名保留原始 facing 字节，不自动解析或拼接方向后缀。同名不同朝向会一起改名；若修改造成同 bank/name/facing 变体冲突，则拒绝保存。
- 符号改名按 SDBM 哈希定位，联动 BILD 符号、ANIM 根哈希、元素引用及两侧名称表；拒绝目标哈希冲突。无需依赖全局字典来定位符号。
- 编辑选项按输入顺序执行；未知参数、缺参、未命中目标、缺少所需 BIN、非法帧率或越界朝向均失败，不保存前面已在内存执行的改动。`--list` 只读且不能与编辑组合。
- 落盘前先序列化并重新解析全部 BIN；ZIP 拒绝重名成员，保留其余成员内容、时间和注释等元数据，但有实际修改时不承诺压缩后的归档字节相同。no-op 不重写文件。
- 使用同目录临时文件和 `os.replace`，检测加载后及暂存时输入变化。配对 BIN 保存普通 I/O 失败时尝试回滚；回滚失败保留原始备份并报告位置。**两个 BIN 不具备跨文件原子性，也不承诺断电/并发写入事务**。

## 注意事项（实测结论，2026-11-01）

- **byte 级还原范围**：build/anim 编码器与 Klei 官方导出器在全部 11,799 个 DST+DLC 档案上往返一致；.tex 容器层全语料（1012 张）一致，像素层 ktech 等价
- **贴图语义**：Klei 纹理 bottom-up 存储（工具已处理）；DXT5 默认预乘 alpha，`tex2png` 默认反预乘（`--raw` 保留）；DXT 有损再编码差 ~2.6% 属正常
- **朝向（facing）**：动画名后缀系统（`_up`/`_90s`/8 位二进制如 `_11010000`）；二进制位序是本实现的文档化约定（MSB-first），官方游戏动画名从无后缀、无数据影响
- **碰撞盒**：应用的重算含非确定性渲染态成分（同输入异出）；本工具的纯几何公式是其确定性内核，帧 0 逐位一致
- **图集**：应用原摆放启发式未从二进制恢复，本 shelf 装箱为等价实现
- `.fev` 深层语义（LGCY 全字段）与 FDP 完整重建为部分恢复（骨架级）
- **编码器**：PNG→.tex 用 squish ClusterFit（与 ktech 同源算法，2026-11 差分验证：alpha 块 100%、色彩块 ~99% 一致、往返 PSNR 持平；残差为 f32/f64 网格边界，属构建产物）
- **改名+krane 坑**：`--rename-symbol` 自动联动 anim 元素哈希与两个尾表；但新哈希若**跨越**其它符号哈希，krane 4.4 反编译会错裁 PNG（DST Mod Tool 导入不受影响，已验证逐位一致）——需要 krane 反编译时选不越序的名字
- ktech/krane 参照用法与坑见 [ktech-krane.md](ktech-krane.md)
