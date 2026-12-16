# 本机路径（模板）

复制本目录为 `private/`，把下表路径改成你自己机器上的位置。公开文件里只用左列的占位名。

本模板只收录公开文件引用到的占位名；只在 `private/` 内部使用的条目直接加在你自己的 `private/paths.md` 里即可。

## 软件与工具

| 占位名 | 说明 | 路径 |
| --- | --- | --- |
| `IDA_PRO_DIR` | IDA Pro | `<安装目录>` |
| `KTOOLS_DIR` | ktools 4.4 | `<安装目录>` |
| `FMOD_DESIGNER_DIR` | FMOD Designer | `<安装目录>` |
| `DST_MOD_TOOLS_DIR` | 《饥荒》动画贴图打包工具目录 | `<安装目录>` |
| `OPENSPINE_DIR` | OpenSpine | `<安装目录>` |
| `PWSH_DIR` | PowerShell 7（优先使用，`pwsh.exe`） | `<安装目录>` |
| `POWERSHELL_DIR` | Windows PowerShell 5.1（兼容旧版，`powershell.exe`） | `<安装目录>` |
| `NODE_EXE` | Node.js 可执行文件（Chrome CDP 技能建议 22.4+） | `<node.exe 路径>` |
| `CHROME_EXE` | Google Chrome 可执行文件（现有会话连接要求 144+） | `<chrome.exe 路径>` |
| `CHROME_USER_DATA_DIR` | Chrome 数据根目录（包含 DevToolsActivePort，不是 Default 子目录） | `<数据根目录>` |
| `BLENDER_DIR` | Blender | `<安装目录>` |
| `QWEN3_TTS_DIR` | Qwen3-TTS 本地包（含 `model/` 与 `runtime/`；代码驱动视频的旁白配音用，可选） | `<安装目录>` |
| `CLAUDE_DESKTOP_DIR` | Claude Desktop 安装目录（可选） | `<安装目录>` |
| `REA_HOME` | REA（rea-agents）逆向工具本地源码（可选，逆向分析技能用） | `<目录>` |
| `ABAQUS_CMD` | Abaqus 版本命令入口（建模、求解与后处理） | `<版本批处理文件完整路径>` |
| `ABAQUS_CAE_LAUNCHER` | CAE 图形界面启动器（排查快捷方式时用） | `<launcher.bat 完整路径>` |
| `ABAQUS_WORK_DIR` | CAE 无项目启动时的可写工作目录 | `<用户工作目录>` |
| `ORIGIN_DIR` | Origin 2021（COM ProgID `Origin.Application`；origin-plot 技能用） | `<安装目录>` |

## 安卓

| 占位名 | 说明 | 路径 |
| --- | --- | --- |
| `ANDROID_SDK_DIR` | Android SDK 根目录 | `<SDK 目录>` |
| `ANDROID_EMULATOR_EXE` | Android Emulator | `<ANDROID_SDK_DIR>\emulator\emulator.exe` |
| `ANDROID_ADB` | adb（与 SDK platform-tools 同版本） | `<ANDROID_SDK_DIR>\platform-tools\adb.exe` |
| `ANDROID_AVD_NAME` | 默认 AVD 名（`emulator -list-avds` 查看） | `<AVD 名>` |
| `ANDROID_AVD_DIR` | 该 AVD 数据目录 | `<用户目录>\.android\avd\<AVD 名>.avd` |
| `ANDROID_REAL_DEVICE_SERIAL` | 常连真机的序列号（可选） | `<序列号>` |
| `LDPLAYER_DIR` | 雷电模拟器目录（可选，仅用于排查冲突） | `<安装目录>` |

## 《饥荒》

| 占位名 | 说明 | 路径 |
| --- | --- | --- |
| `DST_DATA_DIR` | 《饥荒联机版》数据目录 | `<Steam>\steamapps\common\Don't Starve Together\data` |
| `DST_WANDA_YOUNG_REFERENCE_DIR` | 本地旺达年轻态 PNG 与 SCML 拆件参考目录 | `<参考素材目录>` |
| `DST_WILSON_REFERENCE_DIR` | 本地 Wilson PNG 与 SCML 拆件参考目录 | `<参考素材目录>` |
| `DST_CHARACTER_REFERENCE_DIR` | 本地全角色 PNG/SCML 拆件参考库，含 INDEX.md 与 catalog.json | `<参考库目录>` |
| `DST_WANDA_YOUNG_SOURCE_DIR` | 用户提供的旺达年轻态原始素材来源 | `<原始素材目录>` |
| `DST_WILSON_SOURCE_DIR` | 用户提供的 Wilson 原始素材来源 | `<原始素材目录>` |
| `DS_GAME_DIR` | 《饥荒》单机版目录 | `<Steam>\steamapps\common\dont_starve` |
| `DST_CLIENT_LOG` | 《饥荒联机版》客户端日志 | `<文档>\Klei\DoNotStarveTogether\client_log.txt` |
| `DST_GAME_HOME` | 《饥荒联机版》安装根目录（`DST_DATA_DIR` 的上两级） | `<Steam>\steamapps\common\Don't Starve Together` |
| `DST_SCML_ANALYZER` | 已审核的 SCML 分析器脚本（animation/ 流程用） | `<脚本路径>` |
| `DS_LOG` | 《饥荒》单机版日志 | `<文档>\Klei\DoNotStarve\log.txt` |
| `DS_STEAM_CLOUD_DIR` | 《饥荒》单机版 Steam 云存档目录 | `<Steam>\userdata\<账号 ID>\219740` |
| `DS_PORT_KIT_DIR` | 早期移植技能包（port-tools.py、DST Mod Tool、详细工具命令；ds-porting/ 流程引用，可选） | `<目录>` |

## 服务器（VPS）

每台服务器按 ID 分组，服务器清单见 [servers/INDEX.md](servers/INDEX.md)。新增目录占位名使用 `SRV_<ID大写>_<用途>_DIR`；只在私有档案中引用的新增占位名无需加入本公开模板。

下列旧 `VPS_*` 固定属于其原有服务器，在该机档案中明确归属。新增机器不能覆盖这些值，即使两台机器的目录字符串恰好相同。

| 占位名 | 说明 | 路径 |
| --- | --- | --- |
| `VPS_LA_ALIAS` | 服务器 SSH 别名（配合 `~/.ssh/config` 使用） | `<别名，如 vps-la>` |
| `VPS_DOCKER_ROOT` | 服务器上 docker 项目根目录 | `<如 /www/wwwroot/docker>` |
| `VPS_LOOMY_SRC_DIR` | loomy-proxy 源码目录（推包目标） | `<VPS_DOCKER_ROOT>/loomy-proxy-src` |
| `VPS_LOOMY_DEPLOY_DIR` | loomy-proxy 部署目录（`.env`/`config`/`data`/`backups`） | `<VPS_DOCKER_ROOT>/loomy-proxy-deploy` |
| `VPS_SUB2API_DEPLOY_DIR` | sub2api 部署目录 | `<VPS_DOCKER_ROOT>/sub2api-deploy` |
| `VPS_BT_VHOST_DIR` | 宝塔 Nginx vhost 目录 | `<如 /www/server/panel/vhost/nginx>` |
| `VPS_BT_CERT_DIR` | 宝塔证书目录 | `<如 /www/server/panel/vhost/cert>` |

> 连接信息（host / port / user / ssh_alias / key_path / known_hosts_path）由 `secrets.json` 的对应服务器条目提供，本表只登记路径与用途。日常连接只用密钥认证；本表不存 SSH 密码，首次接入的临时密码处理见 [服务器登记流程](../skills/server-ops/00-服务器登记与多机管理.md)。
