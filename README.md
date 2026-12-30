# AnyTLS Panel 2.0

在 Debian VPS 上用 Docker Compose 部署 sing-box AnyTLS 节点。中文面板支持管理用户、生成 Shadowrocket 二维码、自动续期证书、配置双栈和切换 BBR。

**仓库已公开。** 通过 HTTPS 克隆无需登录 GitHub、配置部署密钥或提供令牌。管理面板默认只监听本机，公网 HTTPS 入口需要手动开启。

| 当前情况 | 从哪里开始 |
| --- | --- |
| 新 VPS，尚未运行节点 | [准备环境](#prepare) → [全新安装](#install) |
| 已用原版 V1 脚本搭建节点 | [准备环境](#prepare) → [备份和迁移](#migrate) |
| 已安装 Docker 版 V2 | [更新现有面板](#update) |
| 只想试用界面 | [本地演示](#demo) |

![AnyTLS 节点概览，使用示例数据](preview-desktop.png)

[查看手机界面](preview-mobile.png)

<a id="prepare"></a>
## 1. 准备环境

支持 Debian 12 / 13、amd64 / arm64、systemd 和标准 rootful Docker Engine。需要支持 `up --wait` 的 Docker Compose 插件。除 SSH 隧道和本地演示外，以下命令均在 VPS 上以 root 执行。

建议先做 VPS 快照，并确保 SSH 连接不依赖准备迁移的节点。未安装 Docker 时，请先按 [Docker 官方 Debian 指南](https://docs.docker.com/engine/install/debian/) 安装 Docker Engine 和 Compose 插件。

```bash
apt-get update
apt-get install -y ca-certificates git python3 openssl iproute2 procps kmod curl util-linux
docker info
docker compose version
ss -lntp 'sport = :80 or sport = :443 or sport = :8787 or sport = :8443'
```

| TCP 端口 | 用途 | 放行范围 |
| --- | --- | --- |
| 80 | Certbot 独立验证，签发和续期时需独占 | 公网可达，续期时仍需可用 |
| 443 | AnyTLS 节点，端口可自定义 | 节点客户端 |
| 8787 | 本机管理面板 | 仅 `127.0.0.1`，无需公网放行 |
| 8443 | 可选的 HTTPS 管理入口，端口可自定义 | 默认关闭，启用前限制为可信来源 |

保留 SSH 端口。脚本不会自动修改主机防火墙或云安全组，双栈需分别检查 IPv4 和 IPv6 规则。迁移时旧节点占用 443 属正常情况；其他服务占用 80 或节点端口时，先处理冲突。

### 获取源码

首次下载时执行一次。已有源码目录请跳到[更新说明](#update)。

```bash
git clone https://github.com/raychou1994/anytls-panel.git /root/anytls-panel
cd /root/anytls-panel && bash deploy.sh check
```

`check` 检查 Shell、Python 语法和 Compose 配置，已安装 Node.js 时还会检查 JavaScript。它不测试公网连通性或证书签发。检查通过后，以下两种安装方式只选一种。

<a id="install"></a>
## 2A. 全新安装

```bash
cd /root/anytls-panel && bash deploy.sh
```

**保存终端仅显示一次的管理密钥**，随后[打开面板](#login)创建节点。安装程序会配置数据权限、主机管理服务和容器，请使用部署脚本完成初始化。运行目录为 `/opt/anytls-panel`，专用 UID/GID 为 `19787`。

<a id="migrate"></a>
## 2B. 从 V1 迁移

仅支持原版 `/opt/anytls-node` 目录结构。先确认存在 `ready`、`node.json`、`config.json` 和 `acme/live/node/cert.pem`。备份包含密码及证书私钥，请加密保管，不要上传仓库。

```bash
umask 077
backup="/root/anytls-v1-$(date +%Y%m%d-%H%M%S).tgz"
tar -C /opt -czf "$backup" anytls-node &&
tar -tzf "$backup" >/dev/null &&
cd /root/anytls-panel &&
bash deploy.sh migrate
```

脚本先构建镜像，再停用旧节点和续期定时器，复制用户、密码、端口和证书。迁移会短暂断线，默认沿用 IPv4 入站。请保存新面板的管理密钥。原节点地址、端口和密码不变时通常无需重新扫码。

旧目录保留作回退。迁移成功后请使用新面板管理，避免两个版本同时监听端口或续签证书。

<a id="login"></a>
## 3. 登录和连接节点

在**自己的电脑**上执行，替换用户名、VPS 地址及 SSH 端口，保持终端连接。

```bash
ssh -N -L 127.0.0.1:8787:127.0.0.1:8787 -p 22 用户名@VPS地址
```

浏览器打开 [本地管理面板](http://127.0.0.1:8787)。iPhone 可在支持本地端口转发的 SSH 客户端中，将本地 `127.0.0.1:8787` 转发到远端 `127.0.0.1:8787`，再用 Safari 打开同一地址。

1. 使用管理密钥登录。新安装填写公网 IP 或直连域名、节点端口、首个用户名和邮箱，阅读订户协议后申请证书。迁移用户直接检查节点状态。
2. 在「节点概览」核对证书有效期，运行一次「模拟续期」。IP 证书有效期较短，需保持容器运行。首次检查约在启动 1 分钟后，此后每 12 小时检查一次，Certbot 判断是否需要续签。
3. 在「用户管理」显示二维码或复制链接，导入 Shadowrocket，保持证书验证开启。二维码和链接包含用户密码，请勿公开。
4. 从客户端实际访问网站，可分别核对 [IPv4 出口](https://ipv4.icanhazip.com) 和 [IPv6 出口](https://ipv6.icanhazip.com)。本机 TLS 检查无法代替公网连接测试。

### 可选的外网 HTTPS 入口

节点已上线且证书有效后，进入 **「网络设置」→「允许外网访问面板」**。先将安全组和防火墙限制为可信来源，再设置端口并确认开启。默认使用 `8443`，范围为 `1024–65535`，不能与节点端口、8787 或其他服务冲突。

- 使用页面显示的 HTTPS 地址登录，例如 `https://node.example.com:8443`。入口复用节点证书，续签后会加载新证书。
- 公网入口具有完整管理权限。使用 IP 时监听对应地址族的所有接口；使用域名时按系统能力监听双栈或 IPv4。公网和本机会话独立，登录会话有效期为一小时。
- 关闭开关会停止外网监听、注销外网会话，并保留本机 SSH 入口。修改端口前先关闭开关。开关状态保存在 `data/access.json`，重启后会尝试恢复。

若无法从面板关闭外网入口，可在 VPS 执行以下命令清除入口设置并重启容器。节点会短暂断线。

```bash
cd /opt/anytls-panel &&
docker compose stop panel &&
rm -f data/access.json &&
docker compose start panel
```

### 网络和用户设置

- **双栈**需要系统支持 IPv6，且 `net.ipv6.bindv6only=0`。单个 IP 证书只匹配申请时的地址。要通过同一域名接入两种网络，配置指向本机的 A 和 AAAA 记录并申请域名证书。
- **DNS** 默认优先 IPv4，可启用 Google DoH，需能访问 `8.8.8.8:443`。解析偏好只作用于服务端解析的域名，客户端 DNS 单独配置。节点拒绝访问私网目的地址。
- **用户管理**支持增删用户和重置密码，至少保留一个用户。变更会短暂重启节点，重置后需重新导入链接。
- **BBR** 在「系统维护」开启，影响整台主机，依赖内核支持。面板只能恢复自己记录的旧值。若旧版已经启用 BBR，请保留对应的 sysctl 配置。

<a id="update"></a>
## 4. 更新现有面板

**面板内的「升级镜像」只重建镜像，不拉取 GitHub 上的面板代码。** 要获得新功能，请在 VPS 的源码目录更新。升级前单独备份运行目录，避免同时在面板执行升级或移除。

旧版若使用专用 SSH 密钥克隆，仍可继续使用。要改为免登录的 HTTPS 拉取，仅在该目录确实对应本仓库时执行一次。

```bash
cd /root/anytls-panel &&
git remote set-url origin https://github.com/raychou1994/anytls-panel.git
```

日常更新执行以下命令。若之前通过 ZIP 安装且没有 Git 工作区，先将仓库克隆到独立的空目录，在新目录中执行 `bash deploy.sh`。脚本会识别已安装的 V2。

```bash
cd /root/anytls-panel && git pull --ff-only && bash deploy.sh
```

更新会保留数据和管理密钥，备份旧程序文件，重建容器并检查健康状态及已初始化节点的 TLS。切换期间会短暂断线。切换失败会尝试恢复旧源码和镜像。程序备份不包含用户和证书数据，当前脚本适用于运行目录、数据格式及 systemd 单元结构兼容的版本。

## 5. 运维和恢复

在运行目录 `/opt/anytls-panel` 中执行下列命令。

| 命令 | 作用 |
| --- | --- |
| `bash manage status` | 查看容器和主机管理服务状态 |
| `bash manage verify` | 节点初始化后检查本机 TLS、TCP、用户数和续期配置 |
| `bash manage logs` | 查看最近的容器日志 |
| `bash manage password` | 重置管理密钥并重建容器，会短暂断线 |
| `bash manage restore` | 恢复面板修改前的 TCP 拥塞控制 |
| `bash manage remove` | 移除容器并停用主机接口，保留数据、镜像和服务文件 |
| `bash manage up` | 恢复已移除的服务 |

证书失败时检查 TCP 80、DNS 记录和 `data/logs`。主机功能异常时查看以下日志。

```bash
journalctl -u anytls-panel-link -u anytls-panel-upgrade -u anytls-panel-remove -n 60 --no-pager
sysctl net.ipv4.tcp_congestion_control
```

**备份与权限。** 源码在 `/root/anytls-panel`，运行文件在 `/opt/anytls-panel`。请用 root 管理运行目录，备份时保留文件权限、软链接及密钥摘要。容器使用宿主机网络，应用以非 root 身份运行，未挂载 Docker socket。主机接口仅接受 BBR、恢复、升级和移除操作。不要公开运行目录、日志、管理密钥或备份。

**退回原版 V1。** 仅在保留完整 V1 目录和服务文件时使用。旧目录不会自动同步迁移后的用户或证书变更，请先检查证书有效期。

```bash
cd /opt/anytls-panel &&
bash manage remove &&
systemctl enable --now anytls-node.service anytls-renew.timer
```

**彻底移除。** 如需恢复 BBR，先执行 `bash manage restore`。备份后执行 `bash manage remove`，再清理本项目的 `/etc/systemd/system/anytls-panel-{link,upgrade,remove}.service` 并运行 `systemctl daemon-reload`。确认无需恢复后再清理运行目录、源码和本地镜像。移除不会撤销已签发的证书。

<a id="demo"></a>
## 本地演示

在开发机的仓库根目录运行以下命令，然后打开 [演示页面](http://127.0.0.1:8080)。演示仅使用浏览器本地示例数据，不连接 VPS，功能可能与正式版不同。

```bash
python3 -m http.server 8080 --bind 127.0.0.1 --directory demo
```

## 验证范围

已校验 Compose 配置和 sing-box 1.14.12 的 16 组配置组合。浏览器交互、用户管理和错误回退使用本地测试服务验证。外网开关已测试 HTTPS 登录、关闭监听及会话失效，测试时用回环连接代替容器内的 Unix 套接字。截图使用示例数据。

镜像构建、systemd、BBR、V1 迁移、真实证书签发和续期、容器内公网入口、AnyTLS 转发及 Shadowrocket 真机连接仍需在目标 VPS 上验证。
