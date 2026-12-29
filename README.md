# mcsm-py

用 Python 从终端管理 MCSManager 10。支持按实例昵称或 UUID 查询状态、读日志、发控制台指令和传输文件。非官方客户端，不需要在游戏服安装插件。

## 快速开始

Linux / Python 3.11+。在仓库根目录运行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
mkdir -p ~/.config/mcsm-py
(umask 077; cp -n config.example.toml ~/.config/mcsm-py/config.toml)
chmod 600 ~/.config/mcsm-py/config.toml
# 编辑配置，把 panel_url 改成自己的 HTTPS 面板地址
read -rsp 'API key: ' MCSM_API_KEY; echo
export MCSM_API_KEY
python mcsm.py nodes
python mcsm.py --json list
```

环境变量优先于配置中的 `api_key`。使用最小权限账号；面板 API 使用查询参数传递密钥，请在代理和服务端日志中隐藏查询串。只支持 HTTPS 根地址，不支持路径前缀。不跟随重定向。不要上传配置、日志或实例文件。

## 常用命令

```bash
python mcsm.py --help
python mcsm.py overview
python mcsm.py status Survival
python mcsm.py players Survival
python mcsm.py log Survival --size 4096
python mcsm.py ls Survival /
python mcsm.py find Survival properties /
python mcsm.py read Survival /server.properties
python mcsm.py download Survival /server.properties ./backup.properties
```

`find` 只搜索指定目录。`players` 可在 `[games]` 中按实例配置 Java 或基岩版状态协议；未配置时使用面板数据，探测无效不当作零人。上传、下载需在 `[nodes]` 中单独指定可信守护端 HTTPS 地址，不能直接照抄面板返回的回环地址。

### 会改变远端的操作

```bash
python mcsm.py --yes cmd Survival 'list'
python mcsm.py --yes replace Survival /server.properties 'max-players=20' 'max-players=30'
python mcsm.py --yes upload Survival ./plugin.jar /plugins
```

启停用 `start`、`stop`、`restart`，文件管理另有 `touch`、`mkdir`、`rm`、`write`。`--yes` 表示允许执行，不是预览。`cmd` 受理后请核对日志，不要盲目重试。编辑前先备份，`replace` 要求唯一匹配，写前复读、写后核对，但并非原子操作。`write` 覆盖完整 UTF-8 文本，可用 `-` 从标准输入读取。避免将敏感内容放进命令行。上传上限 128 MiB，遇同名文件拒绝覆盖；下载拒绝覆盖本地目标并核对大小。重要文件请另行比对内容。

## 开发

`python -m unittest -v` 运行离线测试，无需面板或凭据。`SKILL.md` 是可选的 Agent 操作指南。接口参考 [MCSManager 官方文档](https://github.com/MCSManager/Documentation/tree/main/zh_cn/apis)。

MIT License
