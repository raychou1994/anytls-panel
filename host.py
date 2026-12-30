"""Root-side allowlist. No shell, user arguments or writable scripts from container."""
import socket,subprocess as sp,os,signal,time,fcntl
from pathlib import Path
root=Path('/opt/anytls-panel')
sock=root/'control/control'
old=root/'previous-tcp'
cfg=Path('/etc/sysctl.d/96-anytls-panel.conf')
key='net.ipv4.tcp_congestion_control'
line=key+' = bbr\n'
def run(*a):
    return sp.check_output(a,text=True,timeout=12).strip()
def tcp(enable):
    now=run('sysctl','-n',key)
    if enable:
        if now=='bbr': return '已在使用 BBR'
        if cfg.exists() or old.exists(): raise ValueError('已有配置，请先恢复或检查冲突')
        sp.run(['modprobe','tcp_bbr'],timeout=8)
        if 'bbr' not in run('sysctl','-n','net.ipv4.tcp_available_congestion_control').split(): raise ValueError('当前内核不支持 BBR')
        old.write_text(now)
        try:
            cfg.write_text(line)
            run('sysctl','-w',key+'=bbr')
        except Exception:
            cfg.unlink(missing_ok=True);old.unlink();raise
        return 'BBR 已启用'
    if not old.exists(): return '没有本面板修改的设置'
    if cfg.exists() and cfg.read_text()!=line: raise ValueError('配置已被外部修改')
    if now=='bbr': run('sysctl','-w',key+'='+old.read_text().strip())
    cfg.unlink(missing_ok=True);old.unlink()
    return '已恢复'
def operate(op):
    if op in ('bbr','restore'): return tcp(op=='bbr')
    if op not in ('upgrade','remove'): raise ValueError('拒绝请求')
    run('systemctl','start','--no-block','anytls-panel-'+op+'.service')
    return '主机已接收任务，升级需数分钟，面板将断开。请通过 SSH 查看完成状态。'
if __name__=='__main__':
    os.chdir(root)
    sock.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as s:
        s.bind(str(sock));os.chown(sock,0,19787);os.chmod(sock,0o660)
        s.listen(4)
        while True:
            c,_=s.accept()
            with c:
                c.settimeout(2)
                try: msg='OK '+operate(c.recv(32).decode('ascii').strip())
                except Exception as e: msg='操作失败 '+str(e)
                try: c.sendall(msg.encode())
                except OSError: pass
