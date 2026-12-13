# 敏感信息

- 密钥、令牌、账号、本机绝对路径只存放在 `private/` 目录。
- `private.example/` 是给别人复制的通用模板：只收录**公开文件引用到的**占位名和 secrets 条目，值一律用 `<...>` 占位。只在 `private/` 内部使用的条目、个人服务的细节不要放进模板。
- 含端口、协议组合、网络拓扑等可识别个人服务器的服务档案和实测记录，放 `private/services/`；公开文件只写通用做法和经验。
- 不要在回复、日志、提交信息或公开文件中输出 `private/secrets.json` 里的密钥值。需要用密钥时由脚本读取，AI 不直接读取或复述。
- 不要读取、输出或改动各 CLI 自身的登录凭据（如 `~/.codex/auth.json`、`.env`）。
- 提交或公开前运行 `python scripts/check_public.py`，它会检查：
  - `private/`、`output/` 没有被跟踪或暂存；
  - `projects/` 只公开 [工程索引](../projects/INDEX.md) 和 [空白模板](../projects/_template/)，不读取或提交本机工程内容；
  - 模板仍是占位值；
  - 公开文件（包括还没 `git add` 的新文件）里没有 secrets 的任何真实值，也没有本机绝对路径；
  - 工作流一致性：相对链接有效、模板覆盖公开文件引用到的占位名、技能和子代理已登记（见 `scripts/lint_workflow.py`）。
