# 代码驱动视频：Canvas 画面 + AI 旁白 + 合成配乐

适合不依赖实拍素材的讲解或纪录类短片，比如人物生平、技术史、知识科普。画面全部由一个 HTML Canvas 页面按时间 `t` 绘制，用无头 Chrome 逐帧截图交给 FFmpeg。配音由本机 TTS 生成，配乐由代码合成。可复用脚本在 [code-video/](code-video/) 里，复制到目标项目的视频目录（如 `_ai_work/video/<片名>/`）再改。

已验证（2026-12，Windows 10，Node 24，Chrome 无头，FFmpeg 9，Qwen3-TTS 1.7B）：
- 《曹操的一生》101 秒，做了两个画面方向：水墨卷轴，以及水墨山河地图加足迹火线。
- 《大语言模型简史》123 秒，画面是神经网络星图。

两条片都是 1920×1080、30 fps 的 H.264 视频加 AAC 音频。

## 核心思路：旁白就是时钟

先有配音，再按配音的真实时长排画面。

1. 旁白统一加速后测出每句时长。
2. 字幕短句按标点切分，再吸附到句内的静音停顿上。
3. 镜头切点取两段旁白之间空隙的中点。关键词节拍取对应字幕短句的开始时刻。
4. 画面页和配乐脚本读同一份 `timeline.js` 和 `beats.js`，画面、字幕、配乐重拍就天然同步。改文案只需重跑配音和时间轴。

## 文件

| 文件 | 作用 |
| --- | --- |
| `script.example.json` | 旁白稿格式：`text` 是字幕文字；`say` 可选，是给配音读的写法 |
| `tts_batch.py` | 一次加载 Qwen3-TTS，逐句生成 `audio/sXX.wav` 与 `durations.json` |
| `build_timeline.mjs` | 加速（环境变量 `TEMPO`）、测停顿、切字幕，输出 `timeline.js` 与拼好的 `audio/voice.wav` |
| `beats.js` | 画面与配乐共用的节拍表：哪段、哪个字幕关键词、能量、是否重拍 |
| `page.html` + `lib.js` | 画面页骨架与工具（噪声、宣纸、胶片颗粒、泛光、墨晕显现、远山、竖排字、字体加载） |
| `music.mjs` | 按节拍合成配乐（和弦铺底、FM 钟音琶音、轻鼓、上升音效与冲击音、混响），输出 `audio/music.wav` |
| `mix.sh` | 旁白在上，配乐侧链避让，整体响度归一到 -16 LUFS，输出 `audio/mix.wav` |
| `render.mjs` | `stills` 渲染静帧 PNG；`video` 多标签并行逐帧渲染无声 MP4。每次调用 Chrome 都有 90 秒超时 |
| `render_chunks.sh` | 长片分段渲染。失败的段自动重试，已完成的段留 `.ok` 标记，重跑时跳过，最后无损拼接 |
| `sheet.sh` | 把 9 张静帧拼成 3×3 检查图 |

## 步骤

1. **问清需求**：画面风格、时长、旁白声音、内容侧重，每项给一个推荐选项。时长和配音语速一起定。Qwen3-TTS 原速中文约 4.5 字每秒，加速 1.15～1.25 后听感仍自然。
2. **写旁白稿**：一段一个 `id`。
   - 年份写成汉字，如「一九五〇年」。
   - 英文缩写在 `say` 里写成空格分开的字母（`G P T 3`）。
   - 不常见的外文名给中文音译（ELIZA 写作「伊莉莎」）。
   - 史实类内容交付时说明是否联网核对过。
3. **配音**：用 `QWEN3_TTS_DIR` 下 runtime 的 python 运行 `tts_batch.py`，见下方命令。说话人里，`Uncle_Fu` 是沉稳男声，适合历史纪录；`Vivian` 是明快女声，适合科技题材。第 4 个参数是语气描述。
4. **时间轴**：`TEMPO=1.2 node build_timeline.mjs`，打印总时长和每句字幕时间。总时长不合适时，回到第 2 步删改文案，或调 `TEMPO`。
5. **方向稿**（可选）：风格未定时，每个方向先做一张关键帧给用户选。
6. **画面页**：从 `page.html` 改起。
   - 必须遵守的约定：`window.ready()` 负责加载字体和做预计算；`window.renderFrame(t)` 只由 `t` 决定画面，随机数用固定种子，不读系统时间。
   - 需要平滑跟随的镜头，用「从 0 按固定步长积分」的写法（见骨架里的 `camera(t)`），任意一帧单独渲染结果都一致。
7. **关键帧自评**：渲染约 9 个时刻的静帧，用 `sheet.sh` 拼图查看。从六项给自己打分，任一项低于 8 分就改，改完再出一轮：
   - 前 2 秒抓不抓人
   - 字幕是否清楚、有无重叠
   - 构图
   - 声画同步
   - 氛围
   - 信息是否准确
8. **配乐与混音**：`node music.mjs && sh mix.sh`，再用 `ebur128` 看响度。`music.mjs` 默认是科技风（A 小调）。古风片可换成五声音阶、拨弦（Karplus-Strong）、太鼓和锣，节拍接口不变。
9. **样片**：渲染前 15 秒左右，合上 `mix.wav` 发给用户确认，再渲染全片。
10. **全片与验片**：
    1. 用 `render_chunks.sh` 渲染，再合上音频。
    2. 用 `ffprobe` 核对时长、分辨率、帧数和音轨。
    3. 从成片里抽 9 帧拼图检查。
    4. 交付时说明未核实项，比如声音未经人工试听、地图是示意图。

```bash
# 在视频工程目录执行；CHROME_EXE、QWEN3_TTS_DIR 的本机值见 private/paths.md
"<QWEN3_TTS_DIR>/runtime/Scripts/python.exe" tts_batch.py "<QWEN3_TTS_DIR>/model" script.json audio Vivian "清晰明快的科技纪录片旁白，语速适中，句间自然停顿"
TEMPO=1.15 node build_timeline.mjs
export CHROME_EXE="<CHROME_EXE>"
node render.mjs stills page.html out/k1 2 10 20 30 40 50 60 70 80 && sh sheet.sh out/k1 out/k1.png
node music.mjs && sh mix.sh
node render.mjs video page.html out/sample.mp4 0 15
sh render_chunks.sh page.html <总时长> 8 out/full_silent.mp4
ffmpeg -y -i out/full_silent.mp4 -i audio/mix.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest out/成片.mp4
```

## 实测经验（2026-12）

- **长片要分段渲染**：一次渲染 3700 帧时，某个标签页失去响应，CDP 调用没有超时，进程空等了一个多小时。`render.mjs` 已经加了超时。长片改用 `render_chunks.sh`，那次有一段失败一次，重试后成功。不要把渲染输出用管道交给 `tail`，否则看不到进度，也看不出卡住。
- **渲染速度**：1080p、4 个标签并行，简单页面约 22 帧每秒。画 5000 个节点的星图，每段 462 帧约 17 秒。
- **字幕切分**：
  - 规则是按标点切，「」内不拆，两字以内的短句并入下一句。
  - 每句只在自己的 `[a, b]` 内显示，两头各留 0.12 秒淡入淡出，否则相邻句会叠在一起。
  - 画面字幕直接用 `text`，配音用 `say`，两者可以写得不同。
- **转场遮罩**：用 `destination-in` 做遮罩显现时，`drawFn` 留下的阴影状态会让遮罩合成两次，效果变成整体半透明淡入。画完要 `restore` 并清空阴影（`lib.js` 的 `inkReveal` 已处理）。
- **卡片底板**：信息卡片后面的底板不透明度要够，约 0.8，才能盖住背景的时间轴和连线。否则小图会和背景线条交叉，看着乱。
- **地图片**：
  - 经纬度是手工给的近似值，交付时要说明是示意图。
  - 海岸线要用 Catmull-Rom 平滑，再沿法线加少量噪声，否则像折线。
  - 底图范围要比镜头能到的范围大，否则全景时会露出直边。
  - 镜头跟随火头时，长途行军按路程自动拉远，到达后再推近。
- **字体**：
  - 水墨风可用华文行楷、华文楷体、隶书。
  - 科技风可用微软雅黑，数字用 Bahnschrift，代码用 Cascadia Mono。
  - 全部用 `loadFonts` 预加载，否则第一帧可能落到默认字体。
- **FFmpeg**：本机这版的 `drawtext` 会因 Fontconfig 报错崩溃，图片输入也不支持 `-pattern_type glob`。文字一律画在 Canvas 里；拼图时先把文件复制成连续序号（`sheet.sh` 已处理）。
