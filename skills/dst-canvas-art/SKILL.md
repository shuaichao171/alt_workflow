---
name: dst-canvas-art
description: "为《饥荒》或《饥荒联机版》（Don't Starve、Don't Starve Together、DST）Mod 用 JavaScript 与 HTML Canvas 2D 原创手绘美术资源。用于新画、改画或评审世界物件、角色、生物、装备、物品图标、地皮、状态动画和特效，尤其适合校准游戏视距下的线重、材质、空间关系与动作。"
---

# 饥荒 Mod 手绘美术

> 何时使用：为《饥荒》/《饥荒联机版》模组新画、改画或评审美术资源（世界物件、角色、生物、装备、物品图标、地皮、状态动画、特效），或校准游戏视距下的线重、材质、空间关系与动作；用 JS + Canvas 2D 原创手绘，不调用生图模型。用户明确要 AI 生图时改用[生成/编辑位图](../image-gen/SKILL.md)。
>
> 本技能为外部导入（2026-11-28），正文与 `assets/`、`references/`、`scripts/` 保持原样；本工作流里的路径、工具衔接与实测记录见文末[本工作流衔接](#本工作流衔接)。

用 JavaScript 和 HTML Canvas 2D 从空白画布构形、落墨和设色。沿用项目已有的绘图代码、命名、导出器和游戏接口。原版资源用来观察形体规律、相机和动作节奏。新资产的路径、像素、纹理和构图自己画，不描摹、重着色或拼接原版贴图，不调用生图模型。

## 从需求落到画面

1. **找对参照。** 确认目标游戏、资源用途、正常游玩时的观看距离，以及需要表达的状态。已有项目先看当前画稿、游戏调用和已有预览。选同用途的原版资源定比例和占地，再选同材质的局部看落笔，两者可以来自不同物件。只为当前画面查资料。
2. **先画一张能判读的剪影。** 世界物件先标脚点、地面接触面和角色交互高度，穿戴件先标挂点，界面图标先定格内留白。用大色块画出承重、朝向和识别特征。把草图缩到游戏实际显示大小，与参照放在同一深度和底色下看。比例或俯视角有偏差时，先改几何。
3. **先立粗黑外轮廓，再画内部。** 画物件、生物或角色时，主体外沿默认用厚实的近黑墨线。缩到正常游戏视距，仍应看得见线身，粗细与同场同类原版相称，明显重于内部刻纹。背光转折、承重处和遮挡起点压重，受光边和尖端逐渐收锋。用搭接线交代前后，用疏密不同的内纹交代材质。烟雾、光晕等软边跟随同类特效的表现。画法和返修诊断见[笔墨与材质](references/ink-and-material.md)。
4. **按玩法拆件和选帧。** 先画清每个稳定状态，再决定哪些部分移动、哪些保持原位，哪个事件帧改变画面。图标、地皮、穿戴件和特效有各自的显示条件。按需看[分件、动画与游戏验证](references/motion-and-validation.md)。
5. **同场看一遍，再回源稿改。** 在目标视距并排看剪影、轮廓的轻重、脚下接触、相邻物的亮暗和动作节拍。发现差异时指到具体部位，回到路径、色面、挂点或时间轴修改，重新导出。交付时写清哪些在游戏里看过，哪些只做了等比例合成或文件检查。

## 开画和交付

- 新项目可以复制[离线画布样张](assets/study.html)与同目录的[Canvas 笔触和分件工具](assets/ink-canvas.js)，直接用浏览器打开 HTML。替换样张里的抽象笔触练习即可开始绘制。工具包含可变宽墨线、可复现的纹理随机数、带原点的透明分件裁切和固定锚点整帧。已有绘制管线时，只取缺少的部分。
- 有实景截图和透明画稿时，可在[同场校样工具](assets/scene-proof.html)里按真实像素比例放置新稿。点同一排地面定位，切回原图或按原像素查看，检查第一眼最突兀的部分。
- 返修时保留已获认可的设计和行为。调整主体比例时，单独核对挂点和交互位置。调整墨线时，在相同缩放下分别检查外沿和内纹。改完用同一帧并排复看，才能分辨差别来自哪一笔。
- 按用户需要交付可编辑画源、透明图、分件、帧表或游戏包。动画附帧序、时间和锚点，方便接入现有 Mod。游戏包走项目自己的编译和加载入口。需要核对规则图集时可用[图集检查脚本](scripts/check_sheet.py)，用法见分件指南。

## 本工作流衔接

正文没写到的本机路径和配套工具，在本工作流里按下面对应。

- **产物位置**：画源、导出图和校样都放在目标项目里。项目已有美术源目录就沿用，没有就用 `<目标项目>/_ai_work/art/`。复制样张时把 `ink-canvas.js` 放在同一目录。不要写进工作流目录。
- **游戏目录**：分件指南里“从 Steam 库定位安装”这一步，直接查 `private/paths.md` 的 `DST_DATA_DIR`（联机版数据目录）和 `DS_GAME_DIR`（单机版）。
- **测量参照**：原版 `.tex` 转 PNG、读 `build.bin`/`anim.bin` 的符号和帧，用[《饥荒》二进制资产工具](../dst-asset-tools/SKILL.md)。要批量统计原版贴图的有效边界、明暗和彩度，可以用 mod-skills 中 [dst-texture-style](../dst-modding/mod-skills/dst-texture-style/SKILL.md) 的 `scripts/analyze_textures.py`。只用它的测量功能，不走它的生图步骤。
- **原版角色同尺度拼帧**（2026-11-28 实测）：画角色时，可以用 dst-asset-tools 的 `build_bin` 和 `anim_bin` 拼出一帧原版角色站姿，画布单位直接用 build 像素来对照。要点如下：
  - 待机动画在 `anim/player_idles.zip` 的 `idle_loop`，按 facing 位选正面，`player_basic.zip` 里没有待机动画。
  - 帧内元素列表的第一个在最前面，绘制时要倒序。
  - 每帧的局部框和 UV 取自 alphaverts。UV 的 v 要按 `1 - v` 对应到 tex2png 转出的图集上。
  - 拼帧前先隐藏 `ARM_carry` 和各个 `HAT` 层。
  - 实测正面待机高度：Wendy 302、Willow 318、Wickerbottom 342 build 像素。外轮廓约 5～7 像素。
  - 游戏里的屏幕显示倍率仍要用实机截图校准。
- **拆件与动作**：人物部件参照 mod-skills 的 `dst-character-parts`，SCML 动作参照 `dst-make-scml-animation`。动作制作流程见 [animation/README.md](../dst-modding/animation/README.md)。
- **打包与声明**：PNG 转 `.tex` 和图集打包用 dst-asset-tools。Asset 声明和 bank/build/atlas 注册按 mod-skills 的 `dst-assets-animation-atlas` 做。
- **游戏内验证**：联机版用 mod-skills `dst-dedicated-server-testing` 的隔离客户端测试（`dst_client_run.py`），它会自动进服并截图，流程见 [client-workflow.md](../dst-modding/mod-skills/dst-dedicated-server-testing/references/client-workflow.md)。单机版见 [06-测试与存档安全](../dst-modding/ds-porting/06-测试与存档安全.md)。截图、透明稿或同场校样看不清时，调用识图子代理 `vision`（见 [agents/INDEX.md](../../agents/INDEX.md)），但它不能代替实机核对。
- **无界面导出 PNG**：样张里的“导出透明 PNG”按钮要人手点击。AI 自己导出时，按以下步骤（2026-11-28 用 Chrome 157 实测：样张导出 256×192 RGBA，四角 alpha 为 0）：
  1. 复制一份画源 HTML。在 `</body>` 前插入一段脚本，把目标画布的 `toDataURL("image/png")` 写进页面里的一个 `<pre>`。
  2. 用 `CHROME_EXE --headless --disable-gpu --no-first-run --user-data-dir=<临时目录> --dump-dom file:///<路径>/export.html > dom.html` 运行这份 HTML。
  3. 用 Python 从 `dom.html` 取出 base64 并解码成 PNG。

  要截预览页时，把第 2 步的 `--dump-dom` 换成 `--screenshot=<png> --window-size=W,H`。**必须带独立的 `--user-data-dir`**，否则页面可能交给用户正在运行的 Chrome 打开。Chrome 进程会自行退出，用完删掉临时目录。
- **图集检查脚本**：需要 Pillow。2026-11-28 用合成图集实测，通过、混入中间帧、切换后跳回旧帧、格尺寸不整除四种情况都判对。
