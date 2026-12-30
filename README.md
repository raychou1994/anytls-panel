# AnyTLS 控制台 2.0 · Debian 部署

适用于 Debian 12、13，amd64 或 arm64，systemd，标准 rootful Docker Engine 与 Docker Compose 插件（支持 up --wait）。源码目录与运行目录分开。推荐在部署前为 VPS 做快照。所有命令均在目标机以 root 执行，SSH 隧道命令在客户端执行。默认仅限本机访问。需要远程访问时，请使用下方的独立 HTTPS 入口。

## 从 GitHub 部署和更新

安装下方依赖、Git 和 Docker Compose 后，在 VPS 使用只读部署密钥克隆私有仓库。请使用 GitHub 仓库页面 Code 下的 SSH 地址。勿将 GitHub 令牌写入脚本或提交到仓库。

```bash
read -rp "GitHub SSH URL > " repo
git clone "$repo" /root/anytls-panel
cd /root/anytls-panel
bash deploy.sh check
bash deploy.sh
```

已有原版 V1 节点时，最后一行换成 `bash deploy.sh migrate`，先按第 2 节备份。已有 V2 安装会按更新处理。后续更新只需运行以下命令。

```bash
cd /root/anytls-panel && git pull --ff-only && bash deploy.sh
```

只部署可信代码。升级期间不要同时操作面板的升级或移除功能。新脚本备份原有程序文件，保留 data、控制接口和密钥，更新后重建容器，检查容器健康及已初始化节点的本机 TLS。失败时尝试恢复源码和旧镜像。源码备份不含运行数据，升级前请单独备份 /opt/anytls-panel。当前更新流程适用于相同目录、数据库格式及 systemd 单元结构。

交互演示在 demo 目录。在开发机运行 `python3 -m http.server 8080 --bind 127.0.0.1 --directory demo` 后打开 http://127.0.0.1:8080 。仅使用浏览器本地示例数据，未连接真实节点。

![桌面版](preview-desktop.png)

## 1. 准备

安装 Docker 可参考 [Debian 官方安装步骤](https://docs.docker.com/engine/install/debian/)。确认磁盘可用，有权使用本机网络和内核 TCP 参数，且能连通 Docker Hub、Debian、SagerNet、PyPI 和 Let's Encrypt。

```bash
apt-get update
apt-get install -y git python3 openssl iproute2 procps kmod curl unzip
docker compose version
docker info

```

在服务商安全组和主机防火墙允许 TCP 80 以及节点 TCP 端口（默认 443），双栈分别放行。80 必须可供 Certbot standalone 独占，签发与续期均需要。若已有网站或其他服务占用，先解决冲突。本程序不关闭网站、不自动修改防火墙。面板固定监听 127.0.0.1:8787，无需对外放行。保留原 SSH 端口。

## 2. 只选一种安装方式

**从原版脚本迁移**。仅适用于原版默认的 /opt/anytls-node，且包含 ready、node.json、config.json 和 acme/live/node。先备份，例如执行下方命令。备份含密码及私钥，请离线加密保管。旧版 anytls 命令不要再使用。

```bash
umask 077
tar -C /opt -czf "/root/anytls-v1-$(date +%Y%m%d-%H%M%S).tgz" anytls-node
bash manage migrate
```

先构建镜像，随后停用旧服务及旧定时器，复制用户、端口、密码和 ACME 目录，默认沿用 IPv4 入站。短暂断线。测试容器健康和本机 TLS，启动阶段命令报错会尝试退回旧服务。旧文件保留。旧版已有 BBR 会沿用。升级后访问私有地址或直连内网的需求不在本版范围内。旧节点地址和密码不变时无需重新扫码。

**全新安装**。无旧版数据时执行下方命令。其他来源的节点不自动迁移，请避免同端口运行。

```bash
bash manage install
```

记下终端仅展示一次的随机管理密钥。项目安装目录为 /opt/anytls-panel，脚本使用独立 UID/GID 19787。请勿手动将该身份分配给其他服务。不要直接在解压目录执行 docker compose up，安装程序负责初始化密钥、数据权限和主机接口。

## 3. 打开管理面板

在自己的电脑上执行，替换用户名、主机名和 SSH 端口，保持终端连接。

```bash
ssh -N -L 127.0.0.1:8787:127.0.0.1:8787 -p 22 用户名@VPS地址
```

浏览器打开 http://127.0.0.1:8787 。iPhone 使用支持本地端口转发的 SSH 客户端，设置本地 127.0.0.1 端口 8787，远端目标 127.0.0.1 端口 8787，保持隧道在线，再用 Safari 打开同一地址。使用本地入口时，浏览器本地端的 HTTP 由 SSH 隧道保护。本地入口只接受 localhost 和 127.0.0.1，要求同源。登录会使旧会话失效，会话一小时到期。忘记密钥可运行 bash /opt/anytls-panel/manage password，容器会重建并短暂断线。

全新安装时在面板填写公网 IP 或域名、节点端口、用户和邮箱，阅读订户协议后提交。IP 证书为短期证书。域名应为直连 A / AAAA 记录。证书标识公开可查。双栈监听需要系统 IPv6 可用且 net.ipv6.bindv6only=0。选择一个地址申请证书，不会自动覆盖另一地址。要从两种网络接入同一证书，使用同时指向该 VPS 的双栈域名。不要关闭客户端证书验证。

### 可选的外网 HTTPS 入口

默认关闭，升级后也不会自动开启。节点上线并拥有有效证书后，从 SSH 隧道进入「网络设置」，设置 HTTPS 端口（默认 TCP 8443，可选 1024–65535，避开节点端口、8787 和已占用端口），开启「允许外网访问面板」并确认。开关立即生效，独立于节点重启和双栈设置。请只使用页面显示的 HTTPS 地址。VPS 使用 IPv4 或 IPv6 字面地址时，面板监听对应地址族的所有接口，使用域名时按系统能力监听双栈或 IPv4。面板复用节点证书，续期后自动更新。

**公网入口拥有完整管理权限。** 请预先在安全组和主机防火墙将该端口限制为可信来源，包括 IPv6。脚本不改防火墙，不要对公网开放 8787。外网和本机的登录会话相互独立。关闭后停止监听，并注销外网会话。本机 8787 始终保留。修改 HTTPS 端口前先关闭开关。

设置存入 data/access.json。若外网入口故障，请从 SSH 本地入口关闭。紧急情况下在 VPS 上运行以下命令，仅删除公网入口设置并重启容器，节点会短暂断线。

```bash
cd /opt/anytls-panel && docker compose stop panel && rm -f data/access.json && docker compose start panel
```

## 4. 日常使用

- 节点概览可查看本机 TLS 握手结果、到期时间，执行模拟续期、检查续期和重启。运行时首次约 1 分钟，随后每 12 小时检查一次，Certbot 判断是否到期。容器停止时不续签。新证书与运行中的证书不一致时自动重启。首次安装后执行一次模拟续期。失败请检查 80、防火墙、域名解析和 data/logs。
- 用户管理可添加用户、删除、重置密码、扫码或复制链接。密码随机生成，删除或重置后旧链接失效。最后一个用户不能删除。二维码仅在本地生成。重启会中断现有连接。
- 网络设置控制入站监听和域名解析策略，默认优先 IPv4。可切换服务器使用 Google DoH，要求 VPS 可访问 8.8.8.8 的 TCP 443。关闭时使用系统 DNS。客户端 DNS 和 VPS DNS 分别配置。仅解析 IPv6 不会屏蔽已给出 IPv4 地址的请求。私网目的地址通过路由规则拒绝。
- 系统维护可开启或恢复 BBR、升级镜像、移除服务。BBR 影响整个主机，依赖内核支持。原本已是 BBR 时不会覆盖原设置。面板仅恢复自己记录的旧值。若迁移前已用旧脚本启用 BBR，请保留原来的 sysctl 文件。升级重新构建 sing-box 稳定版及基础镜像，Python 依赖版本固定。构建期间旧容器继续服务，切换时断开，启动或 TLS 验证失败时尝试回退本地 previous 镜像。升级不下载面板新源码。
- 面板使用 host 网络，容器内应用以非 root 用户运行，保留绑定低端口能力。未挂载 Docker socket。主机 systemd 服务通过只允许 bbr、restore、upgrade、remove 的 Unix 套接字接收指令。仅应给可信管理员访问，普通节点用户只接收自己的链接。安装目录及其父目录须由 root 控制，勿把 control、data 或管理密钥共享给其他人。
- 日志仅展示最近 100 条内存记录，可能包含目的地址。数据、证书和用户密码保存在主机 data 目录，不要公开。备份请保留权限、软链接和管理密钥摘要。

## 5. 验收与故障处理

```bash
cd /opt/anytls-panel
bash manage status
bash manage verify
bash manage logs
journalctl -u anytls-panel-link -u anytls-panel-upgrade -n 60 --no-pager
sysctl net.ipv4.tcp_congestion_control
```

verify 检查本地 TLS、TCP、用户数和续期配置。手机使用 Shadowrocket 导入后，再分别访问 https://ipv4.icanhazip.com 与 https://ipv6.icanhazip.com 核对实际出口。请另行测试从公网连接、实际应用访问和续签。若选择的节点地址为 IP 且客户端不接受证书，请核对地址和客户端版本。

移除前如需恢复 BBR，先在面板恢复或执行 bash manage restore。面板的移除操作相当于 bash manage remove，移除容器并停用主机接口，保留数据、镜像和 unit 文件。要恢复服务，执行 bash manage up。升级、移除是异步任务，分别查看 journalctl -u anytls-panel-upgrade 或 journalctl -u anytls-panel-remove。若要彻底移除，先确认备份，执行 remove 后删除 /etc/systemd/system/anytls-panel-{link,upgrade,remove}.service，再 systemctl daemon-reload。确认无需恢复后再手动清理项目目录与 local/anytls-panel 镜像。移除不撤销已签发证书。

若迁移后想回旧版，先在 /opt/anytls-panel 执行 bash manage remove，再执行 systemctl enable --now anytls-node.service anytls-renew.timer 。原目录为迁移时快照，后续用户变更与新证书不会自动同步回旧版。若旧证书已过期，先在旧版重新续期。切勿同时运行两个续期程序。

## 6. 测试边界

已用 Docker Compose 插件校验配置，用 sing-box 1.14.12 校验 16 组配置。使用测试证书和本地 TLS 替身检查浏览器登录、增删用户、二维码、密码重置、出站切换与失败回退。示例截图使用测试数据。实际镜像构建、主机 systemd 与 BBR 变更、V1 实机迁移、真实签发续期、真实 AnyTLS 连接和 Shadowrocket 扫码尚未在 VPS 上验证。
