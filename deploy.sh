#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
src=$PWD
root=/opt/anytls-panel
case ${1:-deploy} in
check)
    bash -n manage
    bash -n deploy.sh
    python3 -c "import ast,pathlib; [ast.parse(pathlib.Path(f).read_text()) for f in ['app.py','host.py']]"
    docker compose config -q
    if command -v node >/dev/null; then
        for f in ui.js demo/*.js; do node --check "$f"; done
    fi
    exit 0;;
migrate) exec bash manage migrate;;
deploy) ;;
*) echo 'bash deploy.sh [deploy|migrate|check]'; exit 2;;
esac
[[ $EUID == 0 && "$src" != "$root" ]] || { echo '请从独立源码目录以 root 执行';exit 1; }
if [[ ! -e "$root" ]];then exec bash manage install;fi
[[ -f "$root/admin.sha256" && -d "$root/data" && -f "$root/manage" ]] || { echo '已有目录不完整，已停止';exit 1; }
exec 9>/run/anytls-panel-deploy.lock
flock -n 9 || { echo '部署正在进行';exit 1; }
bash deploy.sh check
files=(manage compose.yaml .dockerignore Dockerfile sagernet.asc app.py host.py index.html ui.css ui.js README.md)
for f in "${files[@]}"; do [[ -f "$f" && ! -L "$f" ]]; done
snapshot=$(mktemp -d "$root/source-backup.XXXXXXXX")
cp -a -- "${files[@]/#/$root/}" "$snapshot/"
echo "旧版源码备份 $snapshot"
image=local/anytls-panel
docker tag "$image:current" "$image:before-deploy"
dc(){ docker compose -f "$root/compose.yaml" "$@"; }
rollback(){
    trap - ERR
    set +e
    echo '更新失败，尝试恢复源码及镜像'
    cp -a "$snapshot/." "$root/"
    docker tag "$image:before-deploy" "$image:current"
    systemctl restart anytls-panel-link
    dc up -d --no-build --force-recreate --wait --wait-timeout 100
    echo '请检查 docker compose ps 及节点 TLS 状态'
    exit 1
}
docker compose build --pull
trap rollback ERR
for f in "${files[@]}";do install -m600 "$f" "$root/$f";done
chmod 700 "$root/manage"
systemctl restart anytls-panel-link
dc up -d --force-recreate --no-build --wait --wait-timeout 100
dc exec -T --user 19787:19787 panel python -c 'import app; m=app.state(); m.get("ready") and app.probe(m)'
trap - ERR
echo '部署完成'
