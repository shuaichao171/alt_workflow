# alt_workflow

一套给 AI 编程助手（Claude Code、Codex 等）使用的个人工作流：入口文件 + 通用守则 + 可持续使用的工程 + 按任务选用的技能 + 可调用的子代理。

## 工作方式

```
AGENTS.md（启动入口）
 ├─ rules/        核心规则必读，专项规则按入口触发条件加载
 ├─ projects/     工程：按 INDEX.md 选工作区，每个工程一个目录
 ├─ skills/       技能：按 INDEX.md 路由表挑选最少数量
 ├─ agents/       画图子代理 painter，AI 按需调用
 │    └─ scripts/call_agent.py 统一调用，按 agent.json 依次尝试后端
 └─ private/      密钥、本机路径（不公开）
```

AI 读到 `AGENTS.md` 后：读取 `rules/00-general.md` 与 `rules/20-secrets.md` → 查 [工程索引](projects/INDEX.md) 并按需进入工程 → 按入口条件读取专项规则 → 根据 `skills/INDEX.md` 选择覆盖任务所需的最少技能。优先复用宿主能力，需要脚本代理时查 `agents/INDEX.md`；需要本机路径时查 `private/paths.md`。改动了仓库文件时，结束前按通用守则的「Git 提交」提交自己的改动。

Markdown 链接相对所在文件；正文中的工作流路径相对工作流根目录；命令输入、输出路径相对命令工作目录，明确指定的基准优先。已读且仍在上下文中的未变规则无需重复读取。

## 使用已有工程

用自然语言说“做一期《饥荒生物志》，这次讲蜜蜂”，或直接说“启用 gameintroduce_video”。助手会读取本机 `projects/gameintroduce_video/` 的项目约定和制作流程。新一期单独建分集，之前的工程、成片和发布记录保留。制作、整理和写文案都不会启动投稿。

从工作流根目录运行以下只读命令，也可以直接打开[工程索引](projects/INDEX.md)。

```powershell
python scripts/projects.py list
python scripts/projects.py check gameintroduce_video
```

工程决定在哪个目录继续工作，技能提供当前步骤所需的方法。新增或迁移工程见[工程启用与维护](rules/05-projects.md)。工作流 Git 只保存工程索引和空白模板。换电脑时要单独复制工程与所需的本机配置，克隆工作流不会下载成片或个人资料。

## 产物落位（重要）

工作流公共部分维护规则、工程索引、技能、子代理与复用参考素材。已选中的 `projects/<id>/` 是独立的本机工作区，按工程内的约定存放源文件与成品。参考素材统一放在 `references/`，饥荒素材见[参考库入口](references/dst/INDEX.md)，不放进 `private/`。

- 任务产物（脚本、报告、中间文件、生成物）一律放在**被操作的目标项目目录**内。工程已指定成品、源码目录时按其约定存放，未指定的临时资料可按下面的方式归档。

  ```
  <目标项目>/
   └─ _ai_work/          # 下划线开头，明确不是项目源码/配置
       ├─ README.md      # 任务报告
       ├─ *.py           # 任务脚本
       └─ out/           # 中间与最终产物
  ```

- `output/` 只用于**工作流自身调用的子代理**产生的临时输出（如生成的图片）；它不是任务工作区，任务结束时清理自己产生的文件。
  - 子代理的 `output/_runs/` 单独按历史缓存策略轮换。新调用默认保留最近 30 个已完成目录，`ALTWF_KEEP_RUNS=0` 清理所有可核实的旧记录，负数停用轮换。干跑不清理历史。未完成、无完成标记的旧版目录和混入其他文件或链接的目录保留。
- 不能确定产物该放哪里时，先问用户，不要默认丢进工作流目录。
- 需要跨任务复用工作流外部的固定目录时，把路径登记到 `private/paths.md`，公开文件里用占位名引用。
- 维护工作流本身时，本仓库就是目标项目；审查报告与临时文件放本仓库 `_ai_work/`，已被忽略。

## 快速开始

1. 复制模板并填写自己的配置：
   ```
   cp -r private.example private
   ```
   - `private/secrets.json`：OpenAI 兼容接口的地址和密钥。只用 Codex 后端的话可以不填，未配置的后端会被自动跳过。
   - `private/paths.md`：本机软件、游戏目录等路径。
2. 需要 Codex 后端时，安装并登录 Codex CLI：`npm i -g @openai/codex`，然后运行 `codex` 登录。
3. 检查子代理是否可用：
   ```
   python scripts/call_agent.py --list
   python scripts/call_agent.py --doctor   # 更全面的环境自检（Pillow、private 配置、子模块）
   ```

4. 需要连服务器时（可选）：每台服务器在 `private/secrets.json` 使用独立、稳定的条目名，在 `private/servers/INDEX.md` 登记用途与服务归属。
   先运行 `python scripts/server.py list` 和 `python scripts/server.py check` 离线检查，再对目标运行 `python scripts/server.py --server <条目名> doctor`。
   新增步骤见 [服务器登记与多机管理](skills/server-ops/00-服务器登记与多机管理.md)；运维方法与铁律见 [服务器运维](skills/server-ops/SKILL.md)。

## 接入其他项目

工作流内部全部使用相对路径，所以整个文件夹可以放在任何位置。让某个项目使用它，在该项目的 `AGENTS.md`（或 `CLAUDE.md`）里加一句：

```
开始工作前，先阅读并遵循 <alt_workflow 所在目录>/AGENTS.md。
```

也可以把这句话写进全局配置，让所有项目默认使用：Codex 读 `~/.codex/AGENTS.md`；Claude Code 只自动读 `~/.claude/CLAUDE.md`（不读 `AGENTS.md`），可在其中写 `@AGENTS.md` 导入同目录的 `AGENTS.md`。

## 扩展

- **工程**：每个工程一个 `projects/<id>/`，在 [projects/INDEX.md](projects/INDEX.md) 写明启用场景和例外。
- **技能**：复制 `skills/_template/`，在 `skills/INDEX.md` 登记。
- **Windows 应用跨桌面启动**：见 [skills/windows-app-launch/SKILL.md](skills/windows-app-launch/SKILL.md)。仅在用户明确要求时，应用窗口出现后立即移至另一个虚拟桌面；支持指定程序路径、启动器换进程和后续新窗口，记录耗时及桌面 ID，不自动切换当前桌面。
- **Chrome CDP 直连**：见 [skills/chrome-cdp/SKILL.md](skills/chrome-cdp/SKILL.md)。用 Node.js 原生 WebSocket 连接已开启远程调试的真实 Chrome，不依赖 computer-use 或 MCP server；配套脚本支持只读检查、临时页验证和执行任务脚本，动态发现端口，完成后断开连接并清理临时页。
- **饥荒贴图生成**默认使用 ImageGen。Codex 通过宿主的 `imagegen` 技能调用内置生图工具。见 [生成/编辑位图](skills/image-gen/SKILL.md)。
- **饥荒手绘美术**用于明确指定的 Canvas 手绘、既有画源维护和游戏视距校样，附带变宽墨线、分件工具、离线样张和图集检查脚本。见 [饥荒手绘美术](skills/dst-canvas-art/SKILL.md)。
- **子代理**：复制 `agents/_template/`，在 `agents/INDEX.md` 登记；需要新的调用方式时在 `scripts/backends/` 加后端。
- Python 脚本使用 Python 3.9+ 标准库；图片检查与 `--fix-alpha` 需要 Pillow。
- **服务器运维**：技能在 `skills/server-ops/`，私有服务器清单在 `private/servers/INDEX.md`；新建部署档案按 `private/services/<服务器条目名>/<服务名>.md` 区分同名服务的不同实例。配套 `scripts/server.py` 提供离线 `list` / `check` 和显式 `--server` 选择（只读优先，写操作要 `--yes`，凭据由脚本读取）。
- **饥荒工坊上传**：技能在 `skills/steam-workshop-upload/`，配套 `scripts/workshop.ps1`（精简 C# 核心 + Klei 的 32 位 `steam_api.dll`，需要 .NET 10 SDK 与 x86 运行时）。授权规则只在 [rules/40-workshop-upload.md](rules/40-workshop-upload.md) 维护；任务配置、快照和构建产物放在目标项目的 `_ai_work/workshop/`。

## 公开前检查

- `skills/dst-modding/mod-skills/` 是 Git 子模块（见 `.gitmodules`）。修改它时先在子模块目录里提交并推送，再回到本仓库提交新的子模块指针；只推本仓库会让别人拉到不存在的提交。
- 克隆本仓库用 `git clone --recursive`，已克隆的用 `git submodule update --init`。
- `private/`、`output/` 和本机工程已在 `.gitignore` 中；提交前运行 `python scripts/check_public.py` 自动检查（敏感目录未入库、模板为占位值、公开文件无真实密钥、工作流一致性）。
- 公开文件引用到的新增敏感配置同步加到 `private.example/`（只放占位值）；仅在 `private/` 内部使用的条目无需进模板。
