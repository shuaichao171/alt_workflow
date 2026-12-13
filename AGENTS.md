# alt_workflow · AI 工作流入口

> 这是工作流的**启动文件**。任何 AI（Claude、Codex 等）开始工作前，先完整读完本文件，再按「启动流程」执行。
> **路径约定**：Markdown 链接相对于链接所在文件；正文中的工作流路径相对于本文件所在目录（工作流根目录）。命令的输入、输出路径相对于命令的工作目录，另有明确说明时按该说明解析。

## 启动流程

1. **加载核心规则**：先读 [通用守则](rules/00-general.md) 与 [敏感信息](rules/20-secrets.md)。其余规则只在下表条件触发时读取；适用的规则优先于技能，不把专项流程用于无关任务。
2. **先定位工程**：查 [工程索引](projects/INDEX.md)。用户点名工程、明确续作或任务命中用途时，先按下表进入对应工程，再选技能。例如“做一期饥荒生物介绍视频”会进入 `gameintroduce_video`。未命中时沿用当前工作区。
3. **选择技能**：根据当前任务内容，在 [skills/INDEX.md](skills/INDEX.md) 中选择覆盖任务所需的最少技能；动手前完整读取选中技能的 `SKILL.md`，参考资料按需读取。没有匹配技能时直接使用现有能力。
4. **调用子代理**：优先使用当前宿主足够胜任的工具和原生子代理；需要补充能力或指定后端时，再查 [agents/INDEX.md](agents/INDEX.md) 使用脚本代理。技能明确要求的独立复核按其流程执行；位图生成按所选技能执行。
5. **本机环境信息**：需要本机软件路径、游戏目录等信息时，查 [private/paths.md](private/paths.md)。该文件不存在时，参照 [private.example/](private.example/) 提示用户补充，不要自己猜测路径。
   - 涉及**远程服务器**（新增登记、部署、更新、数据迁移、备份回滚、Nginx/宝塔、巡检排障）时：先查 `private/servers/INDEX.md` 确认服务器与服务归属；连接凭据在 [private/secrets.json](private/secrets.json) 的同名服务器条目里（由脚本读取，不要读值或复述），方法与铁律读 [skills/server-ops/SKILL.md](skills/server-ops/SKILL.md)。清单缺失时用 `python scripts/server.py list` 离线列出条目，不猜目标。
6. **任务内容变化时**：重新判断目标工程、适用规则、技能与子代理；已读且仍在上下文中的未变内容无需重复加载。
7. **任务收尾**：本次改动了 Git 仓库里的文件时，按 [通用守则](rules/00-general.md) 的「Git 提交」把自己改动的文件提交到当前分支并在结束语里报告，默认不推送。

| 触发条件 | 操作前读取 |
| --- | --- |
| 命中工程、接入新工程或迁移已有工程 | [工程启用与维护](rules/05-projects.md) |
| 操作 Windows 应用界面 | [桌面操作](rules/10-computer-use.md) |
| Android 真机 USB 测试、截图或界面自动化 | [真机调试](rules/12-android-usb-debugging.md) |
| 命令确实需要 Windows 管理员权限 | [UAC / 管理员权限](rules/30-elevation.md) |
| 工坊写入、上传方案或目标核对 | [工坊授权](rules/40-workshop-upload.md)；只有明确发布指令才执行写入 |
| 所需工具缺失，准备下载或安装 | [工具安装](rules/50-tool-installation.md) |

## 目录结构

| 路径 | 作用 | 是否公开 |
| --- | --- | --- |
| `AGENTS.md` | 启动入口（本文件） | 公开 |
| `CLAUDE.md` | 让 Claude Code 自动加载本文件 | 公开 |
| `rules/` | 核心规则必读，专项规则按上表加载 | 公开 |
| `projects/` | [工程索引](projects/INDEX.md)与长期工作区，每个工程一个目录 | 仅索引与空白模板公开，工程留在本机 |
| `skills/` | 按任务选用的方法，`INDEX.md` 为路由表 | 公开 |
| `agents/` | 子代理定义：`INDEX.md` 为清单，每个代理一个子目录 | 公开 |
| `scripts/` | 工程检查、工作流校验、子代理调用与其他工具 | 公开 |
| `references/` | 工作流复用的参考素材与索引；饥荒入口见 [参考库](references/dst/INDEX.md) | 公开 |
| `private/` | **敏感内容**：密钥、本机路径等，已被 `.gitignore` 忽略 | 不公开 |
| `private.example/` | `private/` 的模板，供他人复制后自行填写 | 公开 |
| `output/` | 子代理产生的**临时**输出（生图/识图等），已被忽略；**不是任务工作区** | 不公开 |

## 维护约定

- 新增工程：按[工程规则](rules/05-projects.md)接入已有目录或复制 [projects/_template/](projects/_template/)，在[工程索引](projects/INDEX.md)登记用途与边界。
- 新增技能：复制 [skills/_template/](skills/_template/)，并在 [skills/INDEX.md](skills/INDEX.md) 登记。
- 规则写明适用条件；区分必须遵守的边界、可调整的默认做法与带版本/日期的实测经验。新增专项规则在上方触发表登记。
- 新增子代理：复制 [agents/_template/](agents/_template/)，并在 [agents/INDEX.md](agents/INDEX.md) 登记。
- 密钥、账号、本机绝对路径一律只写进 `private/`；公开文件里只用占位名引用（如 `DST_DATA_DIR`），具体值在 [private/paths.md](private/paths.md) 中查找。
- 工作流参考素材放在 `references/`，不放进 `private/`；本机来源路径仍在私有路径表登记，参考清单使用占位名。
- **任务产物（脚本、报告、中间文件）放在被操作的目标项目目录内**（惯例用 `<目标项目>/_ai_work/` 这类下划线子目录），已启用的 `projects/<id>/` 就是目标项目目录。不要散放在工作流根目录、`projects/` 顶层或其他工程中。`output/` 只放子代理临时输出。具体见 [README.md](README.md) 的「产物落位」一节。
