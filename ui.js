const $=id=>document.getElementById(id), nav=[...document.querySelectorAll('nav button')];
let page='overview',state={},timer,dirty=false,waiting=false;
function toast(msg){clearTimeout(timer);$('toast').textContent=msg;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,4800)}
function logout(){ $('login').hidden=false;$('shell').hidden=true;$('qr').close();$('logs').textContent='';$('rows').replaceChildren();state={};page='overview';dirty=false }
async function api(op,body={}){
 const r=await fetch('/api/'+op,{method:'POST',headers:{'Content-Type':'application/json','X-Panel':'1'},body:JSON.stringify(body)});
 if(r.status===401)logout();
 const d=await r.json();if(!r.ok)throw Error(d.error||'请求失败');return d
}
function el(tag,text,cls=''){const e=document.createElement(tag);e.textContent=text;e.className=cls;return e}
function draw(){
 const s=state;
 $('login').hidden=true;$('shell').hidden=false;
 for(const b of nav){
  const id=b.dataset.page;b.disabled=!s.ready&&['network','users'].includes(id);
  b.classList.toggle('on',page===id);$(id).hidden=page!==id||(!s.ready&&id!=='system');
  if(id===page)$('title').textContent=b.textContent
 }
 $('setup').hidden=s.ready||page!=='overview';$('activity').hidden=!['overview','system'].includes(page);
 $('logs').textContent=s.logs.slice().reverse().join('\n')||'暂无记录';
 $('notice').textContent=s.job?'任务执行中 · '+({issue:'申请证书',renew:'检查续期',test:'模拟续期'})[s.job]:s.last;
 $('notice').hidden=!$('notice').textContent;
 $('info').textContent=s.version+'  /  '+s.arch+'  /  TCP '+s.tcp+'  /  主机接口'+(s.bridge?'已连接':'未启用');
 document.querySelectorAll('main button:not(#refresh)').forEach(b=>b.disabled=!!s.job||(!s.bridge&&b.closest('#system')!==null));
 if(!s.ready)return;
 const access=s.access;
 $('allow').setAttribute('aria-checked',String(access.enabled));
 $('allow').disabled=waitingAccess||(!access.enabled&&!!s.job);
 $('webport').disabled=access.enabled||waitingAccess;
 if(!portEdited||access.enabled)$('webport').value=access.port;
 $('entry').textContent=s.public_error|| (s.public_url?'外网已开启 · '+s.public_url:'外网已关闭 · 仅本机和 SSH 隧道可访问');

 $('badge').textContent=s.tls?'●  TLS 验证通过':s.running?'◌  TLS 待检查':'○  节点离线';
 $('host').textContent=s.host;$('summary').textContent='AnyTLS　/　TCP '+s.port+'　/　'+(s.dual?'双栈监听':'IPv4 监听');
 const metrics=$('metrics');metrics.replaceChildren();
 for(const [k,v] of [['用户数量',s.users.length],['拥塞控制',s.tcp.toUpperCase()],['入站端口',s.port]]){
  let box=el('div','','card');box.append(el('small',k),el('b',v));metrics.append(box)
 }
 $('cert').textContent=s.tls?'有效期至 '+new Date(s.tls).toLocaleString('zh-CN')+'（本地时间）':'无法验证当前证书，请查看日志';
 if(!dirty){$('net').elements.doh.checked=s.doh;$('net').elements.dual.checked=s.dual;$('net').elements.strategy.value=s.strategy}
 $('net').elements.dual.disabled=s.host.includes(':');
 const rows=$('rows');rows.replaceChildren();
 for(const name of s.users){
  const row=el('div','','row'),buttons=el('div','','actions');row.append(el('b',name),buttons);
  for(const [op,label] of [['share','二维码'],['reset','重置密码'],['delete','删除']]){
   let b=el('button',label,op==='delete'?'red':'');b.disabled=(op==='delete'&&s.users.length===1)||!!s.job;
   b.onclick=()=>action(op,{name});buttons.append(b)
  }
  rows.append(row)
 }
}
async function refresh(){try{state=await api('status');draw()}catch(e){if(!$('shell').hidden)toast('无法刷新，请检查 SSH 连接')}}
async function action(op,data={}){
 if(waiting)return;
 const warning={bbr:'更改整台 VPS 的 TCP 拥塞控制为 BBR？',restore:'恢复原 TCP 拥塞控制？',upgrade:'重新构建并升级镜像？期间连接将断开。',delete:'删除用户 '+data.name+'？',reset:'重置 '+data.name+' 的密码？旧链接会失效。',restart:'重启将断开现有连接，继续？'};
 if(warning[op]&&!confirm(warning[op]))return;
 if(op==='remove'&&prompt('将移除容器并停用管理接口，保留数据。输入 REMOVE 继续')!=='REMOVE')return;
 waiting=true;
 try{
  const d=await api(op,{...data,confirm:op});
  if(op==='logout'){logout();return}
  if(op==='share'){
   $('image').src='data:image/png;base64,'+d.image;$('url').value=d.url;$('who').textContent=data.name;$('qr').showModal();return
  }
  if(op==='login')$('auth').reset();
  if(op==='add')$('add').reset();
  dirty=false;await refresh();
  if(op!=='login')toast(d.message||'操作已提交')
 }catch(e){toast(e.message)}finally{waiting=false}
}
let portEdited=false,waitingAccess=false,disconnected=false;
$('webport').oninput=()=>portEdited=true;
$('allow').onclick=async()=>{
 if(waitingAccess||waiting)return;
 const enabled=!state.access.enabled;
 if(enabled&&!$('webport').reportValidity())return;
 const port=enabled?Number($('webport').value):state.access.port;
 const warning=enabled?'确认允许通过 HTTPS 端口 '+port+' 从外网访问面板？请先确保管理密钥安全，并限制来源 IP。':'确认关闭外网入口？所有外网会话都会失效，重新开启需通过本地入口。';
 if(!confirm(warning))return;
 waitingAccess=true;
 $('allow').disabled=true;
 try{
  const result=await api('access',{enabled,port,confirm:'access'});
  portEdited=false;
  if(!enabled&&location.protocol==='https:'){
   disconnected=true;logout();
   $('auth').replaceChildren(el('h2','外网入口已关闭'),el('p','请通过 SSH 隧道访问 http://127.0.0.1:8787'));
   return;
  }
  await refresh();toast(result.message)
 }catch(e){toast(e.message)}
 finally{waitingAccess=false;if(state.ready&&!disconnected)draw()}
};
nav.forEach(b=>b.onclick=()=>{page=b.dataset.page;draw()});
document.querySelectorAll('[data-op]').forEach(b=>b.onclick=()=>action(b.dataset.op));
for(const [id,op] of [['auth','login'],['create','issue'],['add','add'],['net','network']]){
 $(id).onsubmit=e=>{e.preventDefault();const f=e.target,d=Object.fromEntries(new FormData(f));for(const input of f.querySelectorAll('[type=checkbox]'))d[input.name]=input.checked;action(op,d)}
}
$('net').onchange=()=>dirty=true;
$('refresh').onclick=refresh;$('logout').onclick=()=>action('logout');
$('close').onclick=()=>$('qr').close();
$('qr').onclose=()=>{$('image').removeAttribute('src');$('url').value=''};
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('url').value);$('qr').close();toast('链接已复制')}catch{$('url').select()}};
refresh();setInterval(()=>{if(!disconnected&&!document.hidden&&!$('shell').hidden&&!waiting&&!$('qr').open)refresh()},6000)
