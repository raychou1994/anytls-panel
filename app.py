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
# The public listener terminates TLS and only relays to a private WSGI socket.
# The local HTTP service always has its own listener, origin and cookie.
import asyncio
from waitress import create_server
access_file=base/'access.json'
public_auth=deque(maxlen=10)
public_sessions={}
public_url=''
public_error=''
public_server=None
public_clients=set()
public_loop=asyncio.new_event_loop()
public_context=None
public_socket=None
public_thread=None

def access_settings():
    return read(access_file) if access_file.exists() else {'enabled':False,'port':8443}

def tls_context():
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(live/'fullchain.pem',live/'privkey.pem')
    return ctx

async def forward(reader,writer):
    while True:
        data=await asyncio.wait_for(reader.read(32768),45)
        if not data: return
        writer.write(data)
        await asyncio.wait_for(writer.drain(),15)

async def relay(reader,writer):
    if not public_url or len(public_clients)>=64:
        writer.close()
        return
    public_clients.add(writer)
    tasks=[]
    upstream=None
    try:
        peer,upstream=await asyncio.wait_for(asyncio.open_unix_connection(public_socket),4)
        tasks=[asyncio.create_task(forward(reader,upstream)),asyncio.create_task(forward(peer,writer))]
        await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
    except (OSError,asyncio.TimeoutError):
        pass
    finally:
        for task in tasks: task.cancel()
        if tasks: await asyncio.gather(*tasks,return_exceptions=True)
        if upstream: upstream.close()
        writer.close()
        public_clients.discard(writer)

async def close_public():
    global public_server
    if public_server:
        public_server.close()
        # Waiting here would also wait for the HTTPS disable request itself.
        public_server=None
    # Let the disable response finish before dropping existing keep-alive connections.
    for client in list(public_clients):
        public_loop.call_later(1,client.close)

async def open_public(m,port,ctx):
    global public_server
    v6=':' in m['host'] or (checkhost(m['host'])=='dns' and socket.has_dualstack_ipv6())
    sock=socket.create_server(('::' if v6 else '0.0.0.0',port),
        family=socket.AF_INET6 if v6 else socket.AF_INET,
        dualstack_ipv6=v6 and ':' not in m['host'])
    try:
        public_server=await asyncio.start_server(relay,sock=sock,ssl=ctx,ssl_handshake_timeout=6)
    except BaseException:
        sock.close()
        raise

def run_listener(coro):
    future=asyncio.run_coroutine_threadsafe(coro,public_loop)
    try: future.result(timeout=8)
    except Exception:
        future.cancel()
        raise

def public_backend():
    global public_socket,public_thread
    if public_thread is not None and public_thread.is_alive(): return
    public_socket=str(Path(tempfile.mkdtemp(prefix='panel-'))/'https.sock')
    backend=create_server(app,unix_socket=public_socket,unix_socket_perms='600',
        url_scheme='https',threads=4,max_request_body_size=8192,channel_timeout=45)
    public_thread=threading.Thread(target=backend.run,daemon=True)
    public_thread.start()
    if not public_loop.is_running():
        threading.Thread(target=public_loop.run_forever,daemon=True).start()

def set_public(enabled,port,persist=True):
    global public_url,public_context,public_error
    m=state()
    require(type(enabled) is bool and type(port) is int,'请指定开关和端口')
    require(1024<=port<=65535 and port not in (8787,m.get('port')),'端口须为 1024–65535，不能与节点或 8787 冲突')
    if enabled:
        require(not public_url,'请先关闭现有入口')
        require(m.get('ready') and running(),'请先启动节点')
        probe(m)
        public_backend()
        public_context=tls_context()
        # Swap to a renewed certificate on the next TLS handshake, including IP clients without SNI.
        ctx=tls_context()
        def select_context(conn,name,default):
            conn.context=public_context
        ctx.sni_callback=select_context
        run_listener(open_public(m,port,ctx))
        h=m['host']
        if ':' in h: h='['+str(ipaddress.ip_address(h))+']'
        public_url=f'https://{h}:{port}'
    else:
        public_url=''
        public_sessions.clear()
        if public_server: run_listener(close_public())
    if persist:
        try: write(access_file,dump(dict(enabled=enabled,port=port)))
        except OSError:
            if enabled:
                public_url=''
                run_listener(close_public())
            raise
    public_error=''
    log('公网 HTTPS 已开启' if enabled else '公网 HTTPS 已关闭')

def restore_public():
    global public_error
    try:
        settings=access_settings()
        if settings['enabled']: set_public(True,settings['port'],False)
    except Exception as e:
        public_error='公网入口未启动，请从本地检查端口和证书。'+str(e)
        log(public_error)

def schedule(op,m):
    global job,last
    job=op
    last=''
    def worker():
        global job,last,public_context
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
                        if public_url: public_context=tls_context()
            last={'issue':'节点已上线','renew':'续期检查完成','test':'模拟续期通过'}[op]
        except Exception as e: last='失败 · '+str(e)
        finally:
            with lock:
                log(last)
                job=''
    threading.Thread(target=worker,daemon=True).start()
def watch():
    restore=True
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
                    if restore and running():
                        restore=False
                        restore_public()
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
    return dict(public_url=public_url,access=access_settings(),public_error=public_error,ready=ready,host=m.get('host',''),port=m.get('port'),dual=m.get('dual'),doh=m.get('doh',False),strategy=m.get('strategy'),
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
    if request.is_secure:
        if not public_url or 'https://'+request.host!=public_url: abort(403)
    elif not requirehost: abort(403)
    if request.method=='POST' and (request.headers.get('Origin')!=request.scheme+'://'+request.host or request.headers.get('X-Panel')!='1' or not request.is_json): abort(403)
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
            remote=request.is_secure
            if remote and (not public_url or 'https://'+request.host!=public_url): abort(403)
            jar=public_sessions if remote else sessions
            attempts=public_auth if remote else fails
            cookie='__Host-anytls' if remote else 'node_sid'
            token=request.cookies.get(cookie,'')
            if op=='login':
                if len(attempts)>=10 and now-attempts[0]<60: return jsonify(error='请稍后再试'),429
                digest=hashlib.sha256(str(data.get('password','')).encode()).hexdigest()
                if not hmac.compare_digest(digest,Path(os.getenv('ADMIN_HASH','/run/admin.sha256')).read_text().strip()):
                    attempts.append(now)
                    return jsonify(error='管理密钥错误'),401
                attempts.clear()
                jar.clear()
                token=secrets.token_urlsafe(32)
                jar[token]=now+3600
                r=jsonify(ok=True)
                r.set_cookie(cookie,token,secure=remote,httponly=True,samesite='Strict',max_age=3600)
                return r
            if jar.get(token,0)<=now: return jsonify(error='请登录'),401
            if op=='logout':
                jar.pop(token,None)
                r=jsonify(ok=True);r.delete_cookie(cookie,secure=remote,httponly=True,samesite='Strict');return r
            if op=='status': return jsonify(status())
            m=state()
            if op=='share':
                u=next((u for u in m['users'] if u['name']==data['name']),None)
                require(u,'用户不存在')
                url=link(m,u)
                buf=io.BytesIO()
                qrcode.make(url).save(buf,format='PNG')
                return jsonify(url=url,image=base64.b64encode(buf.getvalue()).decode())
            if op=='access':
                require(data.get('confirm')=='access','缺少确认')
                enabled=data.get('enabled')
                if enabled is False:
                    set_public(False,access_settings()['port'])
                else:
                    require(not job,'已有任务运行中')
                    set_public(enabled,data.get('port'))
                return jsonify(ok=True,message='公网 HTTPS 已开启' if enabled else '公网 HTTPS 已关闭')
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
