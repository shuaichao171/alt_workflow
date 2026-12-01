# 《饥荒》二进制资产工具

> 何时使用：需要解析、修改或转换《饥荒》二进制资产——`anim.bin`、`build.bin`、`.tex`、`.fsb`、`.fev`，或做 Klei 哈希反查、碰撞盒重算、图集打包、资源名提取。纯 Python 实现，无第三方依赖（2026-11 从 DST Mod Tool v1.1.13 逆向提取，十五轮全语料验证）。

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
| 动画 ZIP → SCML + PNG（内置反编译） | `tools/decompile_anim.py` | `python tools/decompile_anim.py animation.zip 新目录 [--build-zip build.zip] [--missing-images placeholder] [--json]` |
| 碰撞盒重算（纯几何 C' 公式） | `tools/collision_calc.py` | `python tools/collision_calc.py anim.bin build.bin [--apply]`（f0 与应用逐位一致） |
| 图集打包（shelf 装箱） | `tools/atlas_pack.py` | `python tools/atlas_pack.py PNG目录 输出前缀 [--size 2048] [--gap 0]` |
| .fsb 音库提取 | `tools/fsb_extract.py` | 自动按格式出 .ogg/.wav/.mp3；`--list` 仅列清单 |
| .fev 声音工程解析 | `tools/fev_extract.py` | `--fdp out.fdp` 生成 FMOD Designer 骨架 XML |
| 资源名提取 | `tools/search_names.py` | `python tools/search_names.py scripts.zip out.json`（约 2130 prefab / 2046 build / 1399 bank） |
| follow / anti_follow 矩阵算法 | `code/follow.py` | 见模块 docstring（与应用运行时逐位一致） |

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
```

**API 名坑**（历史教训：错名被 except 吞掉得出"0 结果"假象）：
- `Build.parse` / `AnimBin.parse` / `KTex.parse` / `FsbBank.parse` 是类方法；模块没有同名顶层函数
- `klei_hash` 模块无 `strhash`；哈希函数也叫 `klei_hash`（`from klei_hash import klei_hash`）
- `AnimBin` 无 `bank_name`（anim.bin 无 bank 层，bank 名来自 build/实体名）
- 符号名优先查 `bd.hash_table.get(s.namehash)`（build 自带尾表），`s.resolved_name()` 只查全局字典
- `fsb.FsbBank` 的导出是方法 `b.to_ogg/to_wav/to_mp3(stream, data)`；格式在 `b.format`（15=Vorbis、11=MPEG、1-5=PCM）
- `Build.alphaverts` 是打包的 24 字节 blob，需 `struct.unpack('<6f', v)`
- `AnimBin.hashtab_present` / `Build.hashtab_present` 记录原文件是否带尾部名称表计数（含显式空表）；解析后清空 `hash_table` 仍保留计数字段，新对象默认不写空表。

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
- DXT 像素复用本项目 `ktech` 解码约定（插值/反预乘舍入）；与 dst-lan 的 alpha 舍入约定不同，不能宣称任意 DXT 输入逐像素完全一致。透明像素的 RGB 归零，SCML 时序/矩阵/引用语义按源算法保留。反编译依赖的 BC2/BC3 倒序端点四色规则已修复，未混入 BC1/RGB888 编码修复。

## 动画读写回归测试

在本技能目录运行（纯合成样本，不需要游戏文件或外部工具）：

```sh
python -m unittest discover -s tests -p "test_*.py" -v
```

覆盖 ANIM/BILD 缺省尾表、显式空尾表、非空尾表、清空/新增名称、no-op 改写与不完整计数字段；包含事件、方向、矩阵、持续帧和顶点的样本执行字节级往返。CLI 测试实际运行 BIN/ZIP 编辑，验证未修改成员内容/ZIP 元数据、符号与根哈希联动、失败不覆盖输入，以及保存阶段 I/O 故障回滚。

新增反编译测试覆盖原画布/轴心/多页裁片/alpha/持续与稀疏帧、逐帧仿射变换、重复层/深度/朝向/事件、独立 Build、缺图、损坏包、预算与新目录发布。可选对照需将 `DST_LAN_REFERENCE` 设为已编译的源项目根目录（需 Node 与源项目依赖），测试同包 SCML/像素，以及 Python SCML → 源编译器 → ANIM 的 4 种帧率 × 901 帧语义往返。设置 `DST_DECOMPILE_ZIP` 可启用本地真实包检查，分离素材时再设 `DST_DECOMPILE_BUILD`。这些环境变量不写入仓库；默认测试不需要它们，不宣称重跑全部游戏语料。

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
