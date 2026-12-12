---
name: image-gen
description: 生成或编辑位图、贴图、图标、插画与透明素材；《饥荒》模组贴图默认使用此入口，按宿主能力调用 ImageGen 或 painter。
---

# 生成或编辑位图

> 何时使用：需要生成、修改图片，制作贴图、图标、插画、透明素材。此技能是《饥荒》/《饥荒联机版》模组贴图的默认入口。

## 饥荒模组贴图

用户只要求“饥荒人物动画”或“给玩家做动作”时，转到[现有玩家动作流程](../dst-modding/animation/07-现有玩家动作.md)，先解包原版参考。沿用玩家已有的身体、外观和换装，不为动作生成新人物、三视图或整人序列帧。确认需要新增或改画的部件后，只为这些部件执行下列步骤。

- Codex 先读取宿主的 `imagegen` 技能，再调用内置 `image_gen` 工具生成或编辑位图。把用户提供的三视图或设定图作为参考，分件需要透明时请求透明背景。
- 画人物分件前，使用 [DST 人物拆件](../dst-modding/mod-skills/dst-character-parts/SKILL.md)，从[原版全角色参考库](../dst-modding/mod-skills/dst-character-parts/references/vanilla-character-library.md)按实际结构选看 PNG 与 SCML。**原版角色只作位置参考**（部件位置、肢体大致大小与摆放形状），部件外观一律按用户三视图设计；传给生图的位置引导须是去掉内部细节和原版配色的中性灰剪影或包围框，不传原版 PNG/拼装渲染图作画面参考，也不写“重画该部件只改颜色”。头部止于完整下颌，不得带脖子、颈柱、衣领或肩膀；不要把“接头覆盖余量”写成给头部增加一截脖子。旺达与 Wilson 的边界对照由人物拆件技能提供。
- 无宿主 `imagegen` 技能时，通过下文的 `painter` 并指定 `--backend codex_image`，让 Codex CLI 调用其内置生图工具。生图能力不可用时，向用户说明情况。贴图主体由 ImageGen 生成；后续图像编辑遵循宿主的工具要求，允许脚本处理时再用脚本裁剪、修整透明边缘或合成，资产对齐与打包按项目需要执行。

## painter 调用方式

使用画图子代理 `painter` 时，调用方式如下。代理定义见 [agents/painter](../../agents/painter/)。

```
python <工作流根目录>/scripts/call_agent.py painter "<英文提示词>" -i 参考图1.png -i 参考图2.png --transparent -o <输出目录>
```

- 当前目录就是工作流根目录时可简写为 `python scripts/call_agent.py …`；`-i`、`-o` 的相对路径相对于当前目录。
- 同一时间只跑一个 Codex 生图任务：脚本会自动排队（锁文件 `output/_runs/.codex_image.lock`），不要为了提速并发启动多个。
- 脚本为每次调用创建独占交付目录，并要求 CLI 只导出本次工具返回的图片；不会按修改时间扫描共享 `generated_images`，旧配置里的 `generated_images_dir` 不再用于取图。生成或导出失败、交付文件缺失、链接路径或 CLI 非零退出均视为失败，再按已配置后端顺序处理。仅有回复文字或其他会话的新图不能证明本次成功。

- 脚本按 [agent.json](../../agents/painter/agent.json) 里的顺序尝试后端：**首选 Codex CLI**（走用户已登录的 ChatGPT / Codex 账号额度）；Codex 不可用（未登录、额度用完、调用失败）时自动退回 OpenAI 兼容接口（需在 `private/secrets.json` 配置 `painter_api`）。
- 也可用 `--backend codex_image` / `--backend openai_images` 强制指定后端。
- 结果以 JSON 打印到标准输出，`files` 字段是生成图片的路径。
- 既往 Codex 调用约 3～5 分钟，仅作耗时参考；在 Claude Code 中可用较长超时（10 分钟）或后台运行。曾出现 `failed to refresh available models: request timed out` 后仍成功出图的情况；再次遇到时检查执行结果与实际文件，确认图片存在且可打开后再判定成功，不凭这条历史经验忽略失败。

## 工作流程

1. 写英文提示词，附参考图并说明风格、尺寸、视角；使用 `painter` 时用 `-i` 传入参考图，宿主工具按其参数传入。
2. 生成后用可用的图片查看工具检查结果，不满意就调整提示词迭代。
3. 按宿主图像编辑要求完成必要处理，并验证预览。用户已授权接入项目或打包时，完成后直接交付，无需重复确认；仅在用户要求先预览再决定，或接入目标、修改范围不明确时询问，不把单纯生图请求扩大为项目修改。

## 透明图

- 加 `--transparent`：Codex 后端会在提示词里追加透明背景要求，接口后端会传 `background=transparent`。
- 实测 2026-10-09：一批 Codex 输出为 RGBA PNG，背景 alpha 为 0、边缘干净；这不保证后续产物相同。透明像素的 RGB 可以为 0，不凭回复文字或黑色预览判定背景不透明。检查实际图片的 alpha 通道并查看效果；脚本返回的 `checks` 或 Python 只读检查可辅助判断，四角透明不代表整张背景都透明。
- 同批产物曾出现应不透明的主体 alpha 最高仅 254。只有当前图片确有此问题、目标资产需要完全不透明时才修正，并保留有意设计的半透明与边缘。遵循宿主图像编辑要求；允许脚本处理且已确认阈值修正适用时，可用 `--fix-alpha` 将 alpha ≥250 调到 255（需要 Pillow），处理后复查。
- 透明效果不理想时，先调整透明背景要求并检查新产物；必要时可生成纯色背景（如 `#FF00FF` 品红），再用宿主允许的图像编辑方式去除背景。

## 约束

- 提示词里写明用 `gpt-image-2.5-sunburst` 生图（用户要求，脚本已自动追加）。内置工具没有模型参数，这句话只是偏好、不能保证实际模型；不要因此改走需要 `OPENAI_API_KEY` 的 imagegen CLI 回退方式。
- 走 Codex CLI 后端时只用官方 CLI 的 `codex exec`，不要用脚本或浏览器操控 ChatGPT 网页；不批量循环刷图，不把账号额度用于用户以外的人。
- 不要读取、输出或改动 `~/.codex` 下的登录凭据，也不要读取或输出 `private/secrets.json` 里的密钥。
