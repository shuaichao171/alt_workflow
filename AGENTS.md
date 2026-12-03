# alt_workflow · AI 工作流入口

> 这是工作流的**启动文件**。任何 AI（Claude、Codex 等）开始工作前，先完整读完本文件，再按「启动流程」执行。
> 本工作流内所有路径都是**相对于本文件所在目录（工作流根目录）** 的相对路径。

## 启动流程

1. **加载通用守则**：读取 [rules/](rules/) 下全部 `*.md`。这些规则对每个任务都生效，优先级高于技能。
2. **选择技能**：根据当前任务内容，在 [skills/INDEX.md](skills/INDEX.md) 的路由表里挑选**最少数量**的相关技能；动手前完整读取每个选中技能的 `SKILL.md`。与当前任务无关的技能不要读。
3. **调用子代理**：技能明确要求调用子代理时，按技能规定执行（例如 [REA 逆向分析](skills/rea/SKILL.md) 在含推断性结论时的交付前复核，使用宿主原生子代理而非 `call_agent.py`）。其他任务需要补充能力（识图、代码审查等）时，查 [agents/INDEX.md](agents/INDEX.md)，通过 `python scripts/call_agent.py <代理名> ...` 调用。位图生成按所选技能的调用方式执行。
4. **本机环境信息**：需要本机软件路径、游戏目录等信息时，查 [private/paths.md](private/paths.md)。该文件不存在时，参照 [private.example/](private.example/) 提示用户补充，不要自己猜测路径。
   - 涉及**远程服务器**（部署、更新、数据迁移、备份回滚、Nginx/宝塔、巡检排障）时：连接凭据在 [private/secrets.json](private/secrets.json) 的服务器条目里（由脚本读取，不要读值或复述），方法与铁律读 [skills/server-ops/SKILL.md](skills/server-ops/SKILL.md)。
5. **任务内容变化时**：重新执行第 2、3 步，重新判断需要的技能和子代理。

## 目录结构

| 路径 | 作用 | 是否公开 |
| --- | --- | --- |
| `AGENTS.md` | 启动入口（本文件） | 公开 |
| `CLAUDE.md` | 让 Claude Code 自动加载本文件 | 公开 |
| `rules/` | 通用工作守则，每个任务都加载 | 公开 |
| `skills/` | 按任务选用的方法，`INDEX.md` 为路由表 | 公开 |
| `agents/` | 子代理定义：`INDEX.md` 为清单，每个代理一个子目录 | 公开 |
| `scripts/` | 子代理统一调用脚本及各后端实现 | 公开 |
| `references/` | 工作流复用的参考素材与索引；饥荒入口见 [参考库](references/dst/INDEX.md) | 公开 |
| `private/` | **敏感内容**：密钥、本机路径等，已被 `.gitignore` 忽略 | 不公开 |
| `private.example/` | `private/` 的模板，供他人复制后自行填写 | 公开 |
| `output/` | 子代理产生的**临时**输出（生图/识图等），已被忽略；**不是任务工作区** | 不公开 |

## 维护约定

- 新增技能：复制 [skills/_template/](skills/_template/)，并在 [skills/INDEX.md](skills/INDEX.md) 登记。
- 新增子代理：复制 [agents/_template/](agents/_template/)，并在 [agents/INDEX.md](agents/INDEX.md) 登记。
- 密钥、账号、本机绝对路径一律只写进 `private/`；公开文件里只用占位名引用（如 `DST_DATA_DIR`），具体值在 [private/paths.md](private/paths.md) 中查找。
- 工作流参考素材放在 `references/`，不放进 `private/`；本机来源路径仍在私有路径表登记，参考清单使用占位名。
- **任务产物（脚本、报告、中间文件）放在被操作的目标项目目录内**（惯例用 `<目标项目>/_ai_work/` 这类下划线子目录），不要写进工作流目录；`output/` 只放子代理临时输出。具体见 [README.md](README.md) 的「产物落位」一节。
