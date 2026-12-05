# Remotion 首次上手

Remotion 用 React 组件描述每一帧。Studio 提供可拖动的时间线，命令行可以把同一个合成导出为静帧或视频。2026-11-29 已实测 Windows x64 的完整流程：以 Remotion 4.0.547 调用现有 Chrome 渲染 24 秒游戏实录，按镜头入点剪辑并合入立体声配乐。成片为 1280 × 720、30 fps 的 H.264/AAC MP4。下文另附三秒静图入门示例。[官方入门](https://www.remotion.dev/docs/your-first-video)

## 选入口

- **已有 Remotion 工程**：先看 `package.json`、锁文件、调用 `registerRoot()` 的入口和已有合成 ID。复用现有包管理器、启动脚本和组件。用 `npx remotion versions` 检查 `remotion` 与 `@remotion/*` 的版本是否一致。[版本检查](https://www.remotion.dev/docs/version-mismatch)
- **新工程**：从一个位于 Git 仓库以外的目录运行下列命令。`--yes` 在已有 Git 仓库里会退出。若目标项目在 Git 仓库内，可以在仓库外创建空模板，再将模板源文件、清单和锁文件放入目标项目的视频子目录，在该处安装依赖。已有 React 工程也可按官方步骤直接接入。[创建工程](https://www.remotion.dev/docs/cli/create-video) · [接入已有工程](https://www.remotion.dev/docs/brownfield)
- **Codex 插件**（可选）：ChatGPT 桌面端的插件页搜索 Remotion。启用后在项目对话里用 `$remotion` 描述镜头、素材和交付格式。插件和命令行都使用本地工程。[官方插件说明](https://www.remotion.dev/docs/agents/codex-plugin)

准备下载创建器前，按[工具安装约定](../../rules/50-tool-installation.md)核实版本与授权；已有授权不重复询问。将下例 `<固定版本>` 替换为实际选定的版本，记录创建器及生成工程的依赖版本，不默认执行浮动最新版。

```powershell
npx "create-video@<固定版本>" --yes --blank my-video
cd my-video
```

以下命令都在视频工程目录执行。若工程依赖尚未安装，有 npm 锁文件用 `npm ci`，首次建 npm 工程且没有锁文件用 `npm install`。保留锁文件以便重现。首次安装依赖或渲染时可能需要联网获取平台组件及 Chrome Headless Shell，按工作流的[工具安装约定](../../rules/50-tool-installation.md)执行。[浏览器依赖](https://www.remotion.dev/docs/cli/browser)

## 三秒样片：从局部拉远到完整截图

在新建的空模板中，把一张横屏截图复制为 `public/shot.png`。例如图片地图项目可以使用已有的 `maps/map_final.png`。下面是空模板的 `src/Root.tsx` 示例。已有工程保留原合成，只添加需要的组件和合成注册。素材名相对于 `public/`。[素材路径](https://www.remotion.dev/docs/staticfile) · [按帧控制动画](https://www.remotion.dev/docs/use-current-frame)

```tsx
import {AbsoluteFill, Composition, Img, interpolate, staticFile, useCurrentFrame} from 'remotion';

const Reveal = () => {
  const frame = useCurrentFrame();
  const scale = interpolate(frame, [0, 59], [1.35, 1], {
    extrapolateRight: 'clamp',
  });
  return (
    <AbsoluteFill style={{backgroundColor: 'black', overflow: 'hidden'}}>
      <Img src={staticFile('shot.png')} style={{
        width: '100%', height: '100%', objectFit: 'contain',
        transform: `scale(${scale})`,
      }} />
    </AbsoluteFill>
  );
};

export const RemotionRoot = () => (
  <Composition id="Reveal" component={Reveal} width={1280} height={720}
    fps={30} durationInFrames={90} />
);
```

运行 `npm run dev` 打开 Studio，选择 `Reveal`。拖到第 0、59、89 帧，依次应看到放大画面、完整截图、相同的完整截图。最后一秒是留给观众看清全貌的停顿。CLI 导出可在第二个终端执行。

```powershell
npx remotion compositions src/index.ts
npx remotion still src/index.ts Reveal out/check.png --frame=59
npx remotion render src/index.ts Reveal out/reveal.mp4 --codec=h264
```

示例入口是 `src/index.ts`；其他模板使用本工程注册合成的入口和实际 ID。打开 MP4 确认片长约三秒、镜头逐渐拉远、末段停稳。这条静图试验预期无声。[列出合成](https://www.remotion.dev/docs/cli/compositions) · [导出静帧](https://www.remotion.dev/docs/cli/still) · [导出视频](https://www.remotion.dev/docs/cli/render)

## 接入实录、字幕和配乐

素材放在 `public/`，如 `play.mp4` 和 `music.wav`。项目若要用 `@remotion/media` 的 `Video`、`Audio`，可在工程内用 `npx remotion add @remotion/media` 添加匹配版本。[视频组件](https://www.remotion.dev/docs/media/video) · [音频组件](https://www.remotion.dev/docs/media/audio)

以 30 fps 为例：在合成中添加 `<Sequence from={30} durationInFrames={60}>`，里面放 `<Video src={staticFile('play.mp4')} trimBefore={90} />`，即可在成片第 1 至 3 秒播放素材从第 3 秒起的两秒。字幕可作为同一段的文字图层。将 `<Audio src={staticFile('music.wav')} volume={0.25} />` 放在片段外就能跨镜头播放；按试听结果调整音量。导出后检查入点、字幕退场和配乐是否与预览一致。[片段时间线](https://www.remotion.dev/docs/sequence)
