const key='panel-demo-2',secret=()=>Array.from(crypto.getRandomValues(new Uint8Array(24)),x=>x.toString(16).padStart(2,'0')).join('');
function initial(){
 return {ready:true,host:'us-west.example.com',port:443,dual:true,strategy:'prefer_ipv4',doh:true,users:['Ray','iPhone','MacBook'],keys:[secret(),secret(),secret()],tcp:'bbr',running:true,bridge:true,version:'sing-box 1.14.12',arch:'amd64',tls:new Date(Date.now()+5*86400000).toISOString(),logs:['已加载 3 个用户','Google DoH 已启用 · 双栈监听正常','最近一次证书检查通过'],last:'',job:''}
}
let model=initial(),signed=true;
try{model=JSON.parse(localStorage.getItem(key))||model}catch{}
function save(){try{localStorage.setItem(key,JSON.stringify(model))}catch{}}
function record(msg){
 model.logs.push(new Date().toLocaleTimeString('zh-CN',{hour12:false})+'   '+msg);
 model.logs=model.logs.slice(-60);save()
}
async function api(op,d={}){
 const s=model,i=s.users.indexOf(d.name);
 if(op==='login'){signed=true;return {}}
 if(op==='logout'){signed=false;return {}}
 if(!signed)throw Error('已退出')
 if(op==='status')return structuredClone(s);
 if(op==='share'){
  const host=s.host.includes(':')?'['+s.host+']':s.host;
  const url='anytls://'+s.keys[i]+'@'+host+':'+s.port+'/'+(/^[a-z0-9-]+\./i.test(host)&&/[a-z]/i.test(host)?'?sni='+host:'')+'#Demo-'+d.name;
  const qr=qrcode(0,'M');qr.addData(url);qr.make();return {url,image:qr.createDataURL(6,24)}
 }
 let msg='';
 if(op==='add'){
  if(i!==-1)throw Error('用户名已存在');
  s.users.push(d.name);s.keys.push(secret());msg='已添加 '+d.name
 }else if(op==='reset'){s.keys[i]=secret();msg=d.name+' 的旧链接已失效'}
 else if(op==='delete'){if(s.users.length===1)throw Error('至少保留一个用户');s.users.splice(i,1);s.keys.splice(i,1);msg='已删除 '+d.name}
 else if(op==='network'){Object.assign(s,{dual:d.dual,doh:d.doh,strategy:d.strategy});msg='已应用网络设置 · '+(s.dual?'双栈':'IPv4')+' · '+(s.doh?'Google DoH':'系统 DNS')}
 else if(op==='bbr'||op==='restore'){s.tcp=op==='bbr'?'bbr':'cubic';msg='拥塞控制已切换为 '+s.tcp.toUpperCase()}
 else if(op==='remove'){s.running=false;s.ready=false;s.tls='';msg='演示服务已移除，点击恢复可保留用户';page='overview'}
 else {
  if(op==='issue'){
   if(!/^[a-zA-Z0-9.:-]{1,100}$/.test(d.host)||[80,8787].includes(+d.port))throw Error('请检查地址和端口');
   Object.assign(s,{host:d.host,port:+d.port,dual:d.dual||d.host.includes(':'),users:[d.name],keys:[secret()],doh:false,strategy:'prefer_ipv4'})
  }
  s.job=op;state=structuredClone(s);draw();
  await new Promise(done=>setTimeout(done,1300));
  s.job='';
  if(['issue','resume','renew'].includes(op))s.tls=new Date(Date.now()+160*3600000).toISOString();
  if(['issue','resume'].includes(op)){s.ready=true;s.running=true;page='overview'}
  if(op==='upgrade')s.version='sing-box · 演示镜像已更新';
  msg={issue:'证书已签发，节点已启动',resume:'已恢复原节点和用户',renew:'已模拟续签并加载新证书',test:'模拟续期通过，证书未替换',restart:'节点已重新上线',upgrade:'演示镜像已更新，健康检查通过'}[op];
 }
 record(msg);return {message:msg}
}
function confirmDemo(msg){
 const box=document.getElementById('confirm');
 document.getElementById('question').textContent=msg;
 box.returnValue='';box.showModal();
 return new Promise(resolve=>box.onclose=()=>resolve(box.returnValue==='ok'))
}
