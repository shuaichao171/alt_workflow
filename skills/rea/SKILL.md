# 逆向分析（REA）

> 何时使用：任务结论依赖**无源码的已发布产物**——反编译/分析原生二进制（PE/ELF/Mach-O）、安装包（APK/IPA/DMG/MSIX）、Electron/ASAR/打包 JS、.NET 程序集、固件、HAR 抓包文件，或对比两个已发布版本的行为差异。**有完整可读源码的普通代码/架构分析不用本技能**。

## 前置条件

用之前先检测 REA 工具在本会话是否可用，来源二选一：

1. **MCP 工具（首选）**：当前会话存在 rea 的 MCP 工具就直接用——pi 中为 `mcp__rea` 命名空间（或 mcp 网关里名为 `rea` 的服务器），Claude Code 等客户端中为 `mcp__rea__*` 工具。能用就**不要**先跑诊断/doctor，直接分析。
2. **CLI 回退（会话里没有 MCP 工具时）**：`npx -y rea-agents@latest <命令> --json`。JS/Electron 静态分析零引擎依赖，例如：
   ```bash
   npx -y rea-agents@latest analyze-javascript-application <绝对路径> --json
   ```

- REA 本地源码在 `REA_HOME`（查 [private/paths.md](../../private/paths.md)）；深入用法读 `REA_HOME\skill-src\reverse-engineer-anything\SKILL.md` 及其 `references\`，按需选读不全读。
- 需要 Node.js ≥22.19。

## 步骤

1. 按前置条件检测可用性，选定 MCP 或 CLI 路径。
2. 按目标类型选第一个工具：

   | 目标 | 第一个工具 |
   | --- | --- |
   | ASAR / 解包的 JS/Electron 目录 | `analyze_javascript_application` |
   | ZIP/APK/IPA/MSIX/DMG 成员清单 | `open_binary`（传本地路径） |
   | Android APK 代码/类/方法 | `inspect_android_package` |
   | .NET（托管 PE）程序集 | `inspect_managed_artifact` |
   | 用户已打开的浏览器页面 | `list_browser_targets` |
   | 用户已运行的 Electron 应用 | `list_electron_targets` |
   | 原生二进制 / 分析数据库 | `open_binary`，需要概览再 `binary_overview` |

3. 目标不明确时问用户要哪个文件/应用，不要自己挑示例。工具不可用时查会话内 `binary_session` 的 `tool_availability` 了解原因，不要调用未列出的工具。
4. 结论写法：区分**观察 / 推断 / 未知**；引用返回的 Evidence ID；静态分析结论不得说成“运行时观察到”。
5. 满足下节触发条件时调用独立子代理复核，处理完审查意见后再交付。
6. 原生会话用完 `close_binary` 收尾。

## 交付前子代理复核

### 1. 何时必须复核 / 何时可跳过

- **必须复核**：交付内容包含**推断性结论**（机制/逻辑还原、控制流或协议解释、版本行为差异原因、安全/漏洞判断、反编译总结等）时，交付前至少由独立子代理复核一轮。
- **可跳过**：仅输出原始查询结果且不含推断性结论（如列 APK/ZIP/ASAR 成员清单、列浏览器/Electron 目标、原样导出字符串/符号列表）时，不必复核。

### 2. 用什么子代理（不要用 `scripts/call_agent.py`）

`scripts/call_agent.py` 下的 `painter` / `vision` / `glm-代码审查` 无法访问本地产物与 REA 工具，**不用于**本节复核。必须调用能够直接访问目标产物并调用 REA 工具（MCP 或 CLI）的宿主原生独立子代理：

- **Claude Code**：使用内置 `Agent` 工具启动独立子代理（保留文件读取、Bash 与 `mcp__rea__*` 权限），只提供下方「复核包」，不要把主代理整段探索过程灌给它，避免顺着主代理思路确认偏误。
- **Codex**：使用原生子代理能力（`spawn_agent`，授予文件读取、命令执行及 REA MCP/CLI 访问权限）；若当前宿主不支持独立子代理或子代理无权调用 REA，须在交付结论中显式标注「未做独立子代理复核」并说明受限原因。
- **原生二进制会话注意**：`binary_session` 通常绑定在主会话内；子代理复核原生产物时需传产物路径让其独立 `open_binary`（复核后 `close_binary`）或走 `npx -y rea-agents@latest ... --json` 重新查证。

### 3. 交给复核者的材料（复核包）

调用复核子代理时必须一次提供以下 4 项：

1. **产物路径**：被分析文件的本地路径（版本对比任务提供双方路径；有版本/哈希一并写明）。
2. **结论清单**：逐条编号，明确标出每条属于「观察」还是「推断」。
3. **证据索引**：每条结论对应的 Evidence ID、反编译/源码定位（类/方法/符号/地址/文件与行号）以及所用的 REA 工具与关键参数。
4. **已知边界**：「未知」项与未检查范围，供复核者核对是否存在越界结论。

### 4. 复核方法与输出格式

要求复核子代理用 REA 工具对关键证据独立重跑/抽检，重点核查：Evidence ID 与反编译内容是否一致、是否把静态推断写成运行时观察、是否遗漏关键分支或替代解释。

复核输出须按结论编号逐条给出判定：

| 编号 | 判定 | 说明 |
| --- | --- | --- |
| 1 | `成立` | 独立查证证据一致，推导无跳跃 |
| 2 | `存疑` | 证据不足或存在未验证分支（写明缺什么证据） |
| 3 | `不成立` | 与实际反编译/分析结果矛盾（附反证与定位） |

### 5. 处理意见

- 标为 `不成立` 或 `存疑` 的条目，主代理须补充查证、修正结论或降级为「未知」；有实质改动的条目须再复核一轮。
- 交付时不得留有未处理的 `不成立` 项；仍为 `存疑` 的条目必须在最终回复中如实标出。

## 注意事项

- 本机 Windows 边界（依据 REA 官方文档，未实测）：Hopper 仅 macOS；Ghidra 在 Windows 为实验性只读；JS/Electron 静态分析、.NET、APK、HAR 抓包分析**不依赖**这些引擎，本机可直接用。
- `npx rea-agents setup` 会往各 AI 客户端安装 REA 自带技能指引，与本技能并存时以本路由表为唯一入口，避免双重触发。
- REA 本地运行，不需要密钥。
