"""AnyTLS control plane for a single Docker host."""
import os, time, secrets, threading, subprocess as sp, ssl, socket, re, signal
import json, tempfile, ipaddress, io, base64, hashlib, hmac, platform
from pathlib import Path
from collections import deque
from flask import Flask,request,jsonify,send_file,abort
import qrcode
from waitress import serve

os.umask(0o077)
base=Path(os.environ.get('NODE_DIR','/opt/anytls-node'))
base.mkdir(exist_ok=True,parents=True)
meta=base/'panel.json'
conf=base/'run.json'
live=base/'acme/live/node'
bridge=Path('/run/anytls-link/control')
app=Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=8192
lock=threading.RLock()
sessions={}
fails=deque(maxlen=10)
logs=deque(maxlen=100)
proc=None
job=''
last=''
stop=threading.Event()
def require(ok,msg):
    if not ok: raise ValueError(msg)
def write(p,data,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(data if isinstance(data,bytes) else data.encode())
        f.flush()
        os.fchmod(f.fileno(),mode)
    os.replace(f.name,p)
def read(p): return json.loads(p.read_text())
def dump(x): return json.dumps(x,indent=2)+'\n'

def checkhost(h):
    try: ip=ipaddress.ip_address(h)
    except ValueError:
        require(len(h)<=253 and '.' in h and re.fullmatch('[a-z]{2,63}',h.split('.')[-1]) and all(re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',s) for s in h.split('.')),'请填写公网 IPv4 或普通英文域名，不带协议和端口')
        return 'dns'
    require(ip.is_global and not ip.is_multicast,'需要公网单播 IP')
    return 'ip'
def username(s):
    require(re.fullmatch('[A-Za-z0-9_-]{1,32}',s),'用户名限 1–32 位英文字母、数字、_ 或 -')
    return s
def newuser(n): return dict(name=username(n),password=secrets.token_hex(24))

def link(m,u):
    h=m['host']
    query='?sni='+h if checkhost(h)=='dns' else ''
    if ':' in h: h='['+h+']'
    return f"anytls://{u['password']}@{h}:{m['port']}/{query}#AnyTLS-{u['name']}"
def log(s):
    s=re.sub(r'\x1b\[[0-9;]*m','',str(s))
    logs.append(time.strftime('%H:%M:%S  ')+re.sub(r'[a-f0-9]{48,}', '[hidden]',s.strip())[-400:])
def state():
    return read(meta) if meta.exists() else {}
def capture(cmd,timeout=30):
    p=sp.run(cmd,stdout=sp.PIPE,stderr=sp.STDOUT,text=True,timeout=timeout)
    if p.returncode:
        log(p.stdout)
        raise ValueError(cmd[0]+' 执行失败，请查看日志')
    return p.stdout
def version(): return capture(['sing-box','version']).splitlines()[0]
def makeconfig(m):
    tls=dict(enabled=True,certificate_path=str(live/'fullchain.pem'),key_path=str(live/'privkey.pem'))
    inbound=dict(type='anytls',tag='in',listen='::' if m['dual'] else '0.0.0.0',listen_port=m['port'],users=m['users'],tls=tls)
    dns_server=dict(type='local',tag='resolver')
    if m.get('doh'):
        dns_server=dict(type='https',tag='resolver',server='8.8.8.8',server_port=443,path='/dns-query',tls=dict(enabled=True,server_name='dns.google'))
    return dict(log=dict(level='warn'),inbounds=[inbound],outbounds=[dict(type='direct',tag='direct')],
        dns=dict(servers=[dns_server]),
        route=dict(default_domain_resolver='resolver',rules=[dict(action='resolve',strategy=m['strategy']),dict(ip_is_private=True,action='reject')],final='direct'))
def running(): return proc is not None and proc.poll() is None
def halt():
    if running():
        proc.terminate()
        try: proc.wait(5)
        except sp.TimeoutExpired: proc.kill();proc.wait()
def pump(p):
    for line in p.stdout: log(line)
    p.stdout.close()
def probe(m):
    ctx=ssl.create_default_context()
    addr='::1' if ':' in m['host'] else '127.0.0.1'
    with socket.create_connection((addr,m['port']),timeout=3) as raw:
        with ctx.wrap_socket(raw,server_hostname=m['host']) as s:
            require(s.getpeercert(True)==ssl.PEM_cert_to_DER_cert((live/'cert.pem').read_text()),'证书尚未加载')
            return s.getpeercert()['notAfter']
def start(m):
    global proc
    write(conf,dump(makeconfig(m)))
    capture(['sing-box','check','-c',str(conf)])
    if m['dual']:
        require(Path('/proc/sys/net/ipv6/bindv6only').read_text().strip()=='0','系统未允许双栈监听，请关闭双栈或检查 bindv6only')
    halt()
    proc=sp.Popen(['sing-box','run','-c',str(conf)],stdout=sp.PIPE,stderr=sp.STDOUT,text=True)
    threading.Thread(target=pump,args=(proc,),daemon=True).start()
    for _ in range(30):
        require(running(),'节点未启动，请检查端口及日志')
        try:
            probe(m)
            require(running(),'进程退出')
            return
        except (ConnectionRefusedError,ConnectionResetError): time.sleep(.15)
    raise ValueError('TLS 启动超时')
def apply(m):
    prev=state()
    try:
        start(m)
        write(meta,dump(m))
    except Exception:
        halt()
        if prev.get('ready'):
            log('变更失败，恢复上次配置')
            start(prev)
        raise
def cert(m,op):
    cmd=['certbot','certonly' if op=='issue' else 'renew','-n','--config-dir',str(base/'acme'),'--work-dir',str(base/'work'),'--logs-dir',str(base/'logs'),'--cert-name','node']
    if op=='issue':
        h=m['host']
        cmd+=['--standalone','--agree-tos','--email',m['email']]
        cmd+=['-d',h] if checkhost(h)=='dns' else ['--ip-address',h,'--preferred-profile','shortlived']
    else:
        cmd+=['--no-random-sleep-on-renew']
        if op=='test': cmd+=['--dry-run']
    capture(cmd,600)
def schedule(op,m):
    global job,last
    job=op
    last=''
    def worker():
        global job,last
        try:
            if op=='issue':
                if m['dual']:
                    require(Path('/proc/sys/net/ipv6/bindv6only').read_text().strip()=='0','系统未允许双栈监听')
                for family,addr in ([(socket.AF_INET,'0.0.0.0')]+([(socket.AF_INET6,'::')] if m['dual'] else [])):
                    with socket.socket(family) as s:
                        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                        s.bind((addr,m['port']))
                if (live/'cert.pem').exists():
                    check=capture(['openssl','x509','-in',str(live/'cert.pem'),'-noout','-checkhost' if checkhost(m['host'])=='dns' else '-checkip',m['host']])
                    require('does match' in check,'已有证书与输入地址不符，请使用原地址')
                else: cert(m,op)
                with lock: apply(m)
            else:
                cert(m,op)
                if op=='renew':
                    with lock:
                        try: probe(m)
                        except (ValueError,OSError): start(m)
            last={'issue':'节点已上线','renew':'续期检查完成','test':'模拟续期通过'}[op]
        except Exception as e: last='失败 · '+str(e)
        finally:
            with lock:
                log(last)
                job=''
    threading.Thread(target=worker,daemon=True).start()
def watch():
    due=time.monotonic()+60
    while not stop.is_set():
        try:
            with lock:
                m=state()
                if m.get('ready') and not job:
                    if time.monotonic()>=due:
                        due=time.monotonic()+43200
                        schedule('renew',m)
                    elif not running(): start(m)
        except Exception as e: log(e)
        stop.wait(10)
def hostop(op):
    require(bridge.is_socket(),'未启用宿主机管理服务')
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(15)
        s.connect(str(bridge))
        s.sendall((op+'\n').encode())
        ret=s.recv(1024).decode().strip()
        require(ret.startswith('OK'),ret or '宿主机未响应')
        return ret[2:].strip()
def status():
    m=state()
    ready=m.get('ready',False)
    tls=''
    if ready and running():
        try: tls=probe(m)
        except Exception: pass
    return dict(ready=ready,host=m.get('host',''),port=m.get('port'),dual=m.get('dual'),doh=m.get('doh',False),strategy=m.get('strategy'),
        users=[u['name'] for u in m.get('users',[])],tls=tls,running=running(),version=VERSION,
        arch=platform.machine(),bridge=bridge.is_socket(),job=job,last=last,logs=list(logs.copy()),
        tcp=Path('/proc/sys/net/ipv4/tcp_congestion_control').read_text().strip())
@app.after_request
def headers(r):
    r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"})
    return r
@app.before_request
def guard():
    requirehost=re.fullmatch(r'(localhost|127\.0\.0\.1)(:\d+)?',request.host)
    if not requirehost: abort(403)
    if request.method=='POST' and (request.headers.get('Origin')!='http://'+request.host or request.headers.get('X-Panel')!='1' or not request.is_json): abort(403)
@app.get('/')
def index(): return send_file('index.html')
@app.get('/<file>')
def static_file(file):
    if file not in ['ui.js','ui.css']: abort(404)
    return send_file(file)
@app.post('/api/<op>')
def api(op):
    with lock:
        try:
            data=request.get_json()
            require(type(data)==dict,'无效参数')
            now=time.monotonic()
            token=request.cookies.get('node_sid','')
            if op=='login':
                if len(fails)>=10 and now-fails[0]<60: return jsonify(error='请稍后再试'),429
                digest=hashlib.sha256(str(data.get('password','')).encode()).hexdigest()
                if not hmac.compare_digest(digest,Path(os.getenv('ADMIN_HASH','/run/admin.sha256')).read_text().strip()):
                    fails.append(now)
                    return jsonify(error='管理密钥错误'),401
                fails.clear()
                sessions.clear()
                token=secrets.token_urlsafe(32)
                sessions[token]=now+3600
                r=jsonify(ok=True)
                r.set_cookie('node_sid',token,httponly=True,samesite='Strict',max_age=3600)
                return r
            if sessions.get(token,0)<=now: return jsonify(error='请登录'),401
            if op=='logout':
                sessions.pop(token,None)
                r=jsonify(ok=True);r.delete_cookie('node_sid');return r
            if op=='status': return jsonify(status())
            m=state()
            if op=='share':
                u=next((u for u in m['users'] if u['name']==data['name']),None)
                require(u,'用户不存在')
                url=link(m,u)
                buf=io.BytesIO()
                qrcode.make(url).save(buf,format='PNG')
                return jsonify(url=url,image=base64.b64encode(buf.getvalue()).decode())
            require(not job,'已有任务运行中')
            if op=='issue':
                require(not m.get('ready') and data.get('agree') is True,'请阅读并接受订户协议')
                h=data['host'].strip().lower()
                kind=checkhost(h)
                port=int(data['port'])
                require(1<=port<=65535 and port not in [80,8787],'端口无效或保留')
                require(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',data['email']),'邮箱无效')
                m=dict(host=h,port=port,dual=bool(data['dual']) or ':' in h,email=data['email'],strategy='prefer_ipv4',ready=True,users=[newuser(data['name'])])
                schedule(op,m)
            elif op in ('bbr','restore','upgrade','remove'):
                require(data.get('confirm')==op,'缺少确认')
                return jsonify(message=hostop(op))
            else:
                require(m.get('ready'),'请先初始化')
                if op in ['test','renew']: schedule(op,m)
                elif op=='restart': start(m)
                elif op=='network':
                    require(data['strategy'] in ['prefer_ipv4','prefer_ipv6','ipv4_only','ipv6_only'],'无效策略')
                    m.update(strategy=data['strategy'],doh=bool(data.get('doh')),dual=bool(data['dual']) or ':' in m['host'])
                    apply(m)
                elif op in ('add','delete','reset'):
                    name=username(data['name'])
                    users=m['users']
                    u=next((u for u in users if u['name']==name),None)
                    if op=='add':
                        require(not u,'用户名已存在')
                        users.append(newuser(name))
                    else:
                        require(u,'用户不存在')
                        if op=='delete':
                            require(len(users)>1,'至少保留一个用户')
                            users.remove(u)
                        else: u.update(newuser(name))
                    apply(m)
                else: abort(404)
            log('已提交 '+op)
            return jsonify(ok=True)
        except (ValueError,OSError,TypeError,KeyError,AttributeError,sp.TimeoutExpired) as e:
            return jsonify(error=str(e)),400
VERSION=version()
if __name__=='__main__':
    def shutdown(*_):
        stop.set()
        with lock: halt()
        raise SystemExit()
    signal.signal(signal.SIGTERM,shutdown)
    threading.Thread(target=watch,daemon=True).start()
    serve(app,host='127.0.0.1',port=8787,threads=6,max_request_body_size=8192)
