---
name: server-ops
description: 登记与选择远程服务器，执行部署、更新、迁移、备份回滚、配置调整及巡检排障。
---

# 服务器运维

> 何时使用：在远程服务器（VPS / 云主机）上做部署、更新、容器与数据迁移、备份回滚、Nginx / 宝塔配置、只读巡检与排障时。

## 铁律（动手前先读完）

1. **只读侦察 → 备份 → 变更 → 验证**，四步不跳。事实没查清之前不要写任何东西。
2. 生产变更前先说清楚：改什么、影响哪些服务、预计停机多久。在本任务已授权的目标、变更范围和停机边界内连续执行，**不重复确认**。关键边界不明确时先澄清；新增目标、扩大范围、超出停机边界或出现未获授权的新风险时，再说明并确认相应变更。
3. 凭据（SSH 密钥、AK/SK、session、管理台密码、下游密钥）只从 `private/secrets.json` 由脚本读取；
   不打印、不复述、不写进日志与提交信息、不进公开文件。
4. 含明文凭据的中间文件（迁移载荷、导出包、临时脚本）**用完立刻删**，本机与服务器两端都清。
5. 改前必须备份并记下备份路径 + md5；交付时必须给出回滚命令。
6. **服务在跑时不要直改它的内存态数据文件**，见下文「数据一致性陷阱」。
7. 变更后按服务实际能力与影响范围验证：进程与健康、管理 API、端到端真实请求、依赖方、数据与日志。只检查实际存在且受影响的层级；不存在的管理 API 等标为不适用，不为验收新增接口。适用但未完成的验证须说明原因，不能当作通过，详见 [05-验证清单.md](05-验证清单.md)。
8. 新踩的坑与实测结论带日期写进 [07-踩坑与实测结论.md](07-踩坑与实测结论.md)，不要只留在会话里。
   只写可复用的通用经验，不写操作流水账；重复或被推翻的条目就地合并、改正。
   带端口、协议组合、网络拓扑等可识别个人服务器的记录，写进 `private/services/` 下对应服务的档案。

## 文档索引

| 文件 | 什么时候读 |
| --- | --- |
| [01-连接与只读巡检.md](01-连接与只读巡检.md) | 第一次连服务器、日常巡检、排障前收集事实 |
| [02-部署与更新.md](02-部署与更新.md) | 推代码、跑安装脚本、重启容器 |
| [03-数据与凭据迁移.md](03-数据与凭据迁移.md) | 迁移账号/密钥/配置，或把本机数据搬到服务器 |
| [04-备份与回滚.md](04-备份与回滚.md) | 任何写操作之前、需要回滚时 |
| [05-验证清单.md](05-验证清单.md) | 变更之后；选择适用层级，按目标服务调整命令示例 |
| [06-宝塔与-Nginx.md](06-宝塔与-Nginx.md) | 域名 / 反代 / 证书 / SSE 相关 |
| [07-踩坑与实测结论.md](07-踩坑与实测结论.md) | 动手前扫一眼，避免重复踩坑 |
| [services/](services/) | 具体服务的事实档案：目录、容器、数据文件、管理 API、依赖方 |
| `private/services/`（不公开） | 含端口、协议组合、网络拓扑的个人服务档案与实测记录，按服务名找；不含密钥值，可以直接读 |

## 环境与凭据

- 连接信息：`private/secrets.json` 里带 `host` 或 `ssh_alias` 的条目就是服务器条目（字段 `host` / `port` / `user` / `ssh_alias` / `key_path`），可以有多条。只用密钥认证，不保存 SSH 密码（脚本也不支持密码登录）。
  **不要读值、不要在回复里复述**；交给 `scripts/server.py` 或 `ssh <别名>` 用。
- **选择目标服务器**：`scripts/server.py` 用 `--server <条目名>` 指定目标，写在子命令前后都可以。只有一个服务器条目时可以省略；有多个时必须写，否则脚本报错退出，并列出可选的条目名。
  每条命令开头会打印「目标服务器：<条目名>」，执行写操作前先核对。哪个服务部署在哪个条目上，看服务档案。
- 服务器目录：占位名写在 `private/paths.md` 的「服务器」小节（`VPS_DOCKER_ROOT`、`VPS_LOOMY_DEPLOY_DIR`、
  `VPS_BT_VHOST_DIR` …）；本文件与子文件里一律只用占位名。
- 统一用 `ssh <alias>`（别名定义在 `~/.ssh/config`）与密钥认证，不要在文档里散落 IP。
- 先核实本机与目标服务器当前的 shell、运行时和命令可用性。历史 Windows + MSYS 环境曾没有 `rsync` / `sshpass`，不能把该记录当成当前或其他机器的事实。本机缺少 `rsync`、但具备 `tar` / `scp` 且服务器具备 `rsync` 时，可本机打包上传，再在服务器侧同步；工具变化不改变上述密钥认证要求。
  通过 Git Bash / MSYS 执行命令时，还需注意它会改写 POSIX 路径参数（把 `/www/...` 变成 Git 安装目录下的路径）。
  优先交给 `scripts/server.py` 处理远程路径；在该 shell 中手工执行 ssh/scp 时加 `MSYS_NO_PATHCONV=1` 前缀，不把这个 shell 专属设置套用到其他环境。

## 常用入口

命令中的 `scripts/` 相对于工作流根目录；在其他项目里工作时写成 `python <工作流根目录>/scripts/server.py …`。

下例的 loomy-proxy 部署在 `vps_la` 条目上；换服务时把 `--server` 换成该服务所在的条目名。

```bash
# 只读，随时可跑
python scripts/server.py --server vps_la doctor     # 本机依赖 + 连通性 + 服务器基线 + 容器状态
python scripts/server.py --server vps_la ps
python scripts/server.py --server vps_la health --port 8787
python scripts/server.py --server vps_la logs --container loomy-proxy --tail 100

# 写操作：默认只打印要执行的命令，必须加 --yes 才真跑
python scripts/server.py --server vps_la exec    --yes -- 'cd <VPS_LOOMY_DEPLOY_DIR> && docker-compose ps'
python scripts/server.py --server vps_la backup  --yes --dir <VPS_LOOMY_DEPLOY_DIR> --files data/accounts.json data/keys.json
python scripts/server.py --server vps_la push    --yes --src E:/path/to/project --dest <VPS_LOOMY_SRC_DIR>
```

脚本只用标准库 + 本机 `ssh` / `scp` / `tar`，`--help` 看全部参数。

## 数据一致性陷阱（通用）

带状态的服务常把 `data/*.json` **整表读进内存**，之后每次写盘都是**整表覆盖**：

- 服务在跑 → 增删改一律走**管理台 / 管理 API**（进程内改，再落盘）；
- 必须直接改文件 → **先停容器**，改完再起；否则新数据会被内存快照抹掉
  （症状：`list` 里看得见，过一会儿就没了）。

## 新增服务器 / 服务

1. `private/secrets.json` 加一条连接凭据。只有公开文件会引用这个条目名时，才在 `private.example/secrets.json` 加同名占位条目（见 [rules/20](../../rules/20-secrets.md)）。
2. `private/paths.md` 的「服务器」小节补目录占位名；同样只有被公开文件引用的占位名才进 `private.example/paths.md`。
3. 建服务档案（目录、容器或 systemd 单元、数据文件、管理 API、依赖方、更新与回滚）：
   - 不含可识别个人服务器的信息时，写 `services/<服务名>.md`，由本文「文档索引」的 services/ 一行统一覆盖；
   - 含端口、协议组合、网络拓扑时，写 `private/services/<服务名>.md`，公开文件里不要链接它。
4. `python scripts/server.py --server <条目名> doctor` 确认能连上并看到该服务。
