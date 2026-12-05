"""聊天室 + 自主循环的家：标准库 HTTP 服务，后台线程跑她的生活节律。

页面布局（Tsuki 2026-11-29 手绘定的）：左边是院子（四个房间，
她在哪间、哪间就亮起来放她的动画），右边是聊天框。公网入口是
两道口令门（gate.py），本体只绑 127.0.0.1。
"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>赛博小院</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei UI","Microsoft YaHei",sans-serif;margin:0;padding:0;background:radial-gradient(ellipse at 50% -10%,#2b1f2e,#140d12 60%,#1a1410 100%);background-color:#1a1410;color:#f3e9e4;height:100dvh;display:flex;flex-direction:column;overflow:hidden;box-sizing:border-box}
h3{margin:10px 12px 2px;padding:7px 16px;flex:none;align-self:flex-start;background:rgba(26,18,22,.55);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border:1px solid rgba(255,255,255,.08);border-radius:16px;color:#ffd9a8;font-size:17px;letter-spacing:.5px;text-shadow:0 0 12px rgba(255,157,92,.5);box-shadow:0 4px 18px rgba(0,0,0,.35);z-index:6}
#layout{position:relative;flex:1;min-height:0;margin-bottom:78px;overflow:hidden}
.scenebg{position:absolute;inset:-24px;background:url(/assets/rooms/media-generation-yard-map-fei-0-cf892774-63a1-4d25-b84b-e97d0895798a.webp) center/cover;filter:blur(18px) brightness(.5) saturate(1.15);z-index:0}
#housewrap{position:absolute;z-index:1;top:50%;left:calc((100% - 400px)/2);transform:translate(-50%,-50%);width:min(calc(100% - 416px),calc((100dvh - 120px)*1.7778));aspect-ratio:16/9}
#housepic{width:100%;display:block;border-radius:14px;box-shadow:0 10px 34px rgba(0,0,0,.45);transition:opacity .25s}
#maptabs{position:absolute;left:10px;top:8px;z-index:5;display:flex;gap:6px}
.mtab{font:inherit;font-size:12px;color:#ffe9c9;background:rgba(20,16,28,.55);border:1px solid rgba(255,255,255,.25);border-radius:999px;padding:2px 10px;cursor:pointer}
.mtab.on{background:rgba(255,176,102,.88);color:#2a1608;border-color:transparent;font-weight:600}
.mtab .cnt{opacity:.8;font-size:11px}
.zone{position:absolute;border-radius:6px;background:rgba(8,12,20,.34);transition:background .5s ease,box-shadow .5s ease;pointer-events:none;z-index:1}
.zone.here{background:rgba(0,0,0,0);box-shadow:inset 0 0 0 2px rgba(245,158,11,.75),inset 0 0 26px rgba(245,158,11,.22)}
.zname{position:absolute;z-index:2;font-size:11px;background:rgba(0,0,0,.38);color:#fff;padding:1px 7px;border-radius:999px;pointer-events:none;transform:translate(-50%,-100%);transition:background .4s}
.zname.here{background:rgba(245,158,11,.8)}
#daynight{position:absolute;inset:0;border-radius:14px;pointer-events:none;z-index:1;transition:background 2.5s ease}
#wxcanvas{position:absolute;inset:0;width:100%;height:100%;border-radius:14px;pointer-events:none;z-index:1}
#wxlabel{position:absolute;left:10px;bottom:8px;z-index:2;font-size:11px;color:rgba(255,255,255,.85);background:rgba(0,0,0,.35);padding:1px 8px;border-radius:999px;pointer-events:none}
#stage{position:absolute;width:7%;z-index:2;text-align:center;transform:translate(-50%,-100%);transition:opacity .35s ease}
.rchip{position:absolute;z-index:3;transform:translate(-50%,-100%);text-align:center}
.rchip .avaimg{width:40px;height:40px;border-radius:50%;border:2px solid rgba(255,255,255,.85);object-fit:cover;display:block;margin:0 auto;background:#fff}
.rchip span{font-size:10px;color:#fff;background:rgba(0,0,0,.45);padding:0 5px;border-radius:6px}
.rfig{position:absolute;z-index:3;transform:translate(-50%,-100%);text-align:center}
.rfig .fname{position:absolute;left:50%;bottom:calc(100% + 6px);transform:translateX(-50%);white-space:nowrap;font-size:10px;color:#fff;background:rgba(0,0,0,.45);padding:0 5px;border-radius:6px}
.rfig .figbob{position:relative}
.rfig .figimg{display:block;margin:0 auto;will-change:transform}
.rfig .fsh{position:absolute;left:50%;bottom:-3px;transform:translateX(-50%);width:58%;height:8px;border-radius:50%;background:radial-gradient(ellipse at center,rgba(0,0,0,.4),transparent 70%)}
#stage .vwrap{max-width:none;max-height:none}
#bubble{position:absolute;bottom:calc(100% + 3px);left:50%;translate:-50% 0;white-space:nowrap;background:rgba(58,36,32,.92);border-radius:999px;padding:3px 12px;font-size:12.5px;box-shadow:0 2px 8px rgba(0,0,0,.35),0 0 0 1px rgba(255,157,92,.35)}
#bubble.pop{animation:pop .35s ease}
@keyframes pop{0%{transform:scale(.92)}55%{transform:scale(1.05)}100%{transform:scale(1)}}
.vwrap{position:relative;width:100%;max-width:225px;aspect-ratio:1;max-height:150px;margin:0 auto}
.svid{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;opacity:0;transition:opacity .26s ease;/* v7 透明 webm：真 alpha，不再正片叠底+羽化遮罩 */}
.svid.on{opacity:1}
.vshadow{width:55%;height:10px;margin:1px auto 0;border-radius:50%;background:radial-gradient(ellipse at center,rgba(0,0,0,.45),transparent 70%)}
#netdot{position:fixed;top:10px;right:12px;background:rgba(38,28,36,.9);border:1px solid rgba(255,255,255,.15);color:#ffd9a8;font-size:12px;padding:4px 10px;border-radius:999px;z-index:6}
#chatwrap{position:absolute;top:0;right:0;bottom:0;width:clamp(360px,30vw,440px);z-index:2;background:rgba(38,28,36,.62);backdrop-filter:blur(18px) saturate(120%);-webkit-backdrop-filter:blur(18px) saturate(120%);border-radius:20px 0 0 20px;box-shadow:-24px 0 48px -16px rgba(0,0,0,.45),inset 1px 0 0 rgba(255,255,255,.04);display:flex;flex-direction:column;padding:0 12px;box-sizing:border-box}
#chatwrap::before{content:"";position:absolute;left:0;top:0;bottom:0;width:1px;background:linear-gradient(180deg,transparent,rgba(255,157,92,.55) 20%,rgba(92,225,255,.55) 60%,transparent);opacity:.55;pointer-events:none}
#msgs{display:flex;flex-direction:column;gap:8px;flex:1;overflow-y:auto;margin:0;padding:12px 2px;scrollbar-width:thin;scrollbar-color:rgba(255,157,92,.4) transparent;-webkit-mask-image:linear-gradient(180deg,transparent,#000 20px);mask-image:linear-gradient(180deg,transparent,#000 20px)}
#msgs::-webkit-scrollbar{width:6px}
#msgs::-webkit-scrollbar-track{background:transparent}
#msgs::-webkit-scrollbar-thumb{background:linear-gradient(180deg,rgba(255,157,92,.35),rgba(92,225,255,.35));border-radius:10px}
.mrow{display:flex;gap:8px;align-items:flex-start;max-width:92%}
.mrow.me{align-self:flex-end;flex-direction:row-reverse}
.mrow.fish,.mrow.other{align-self:flex-start}
.ava{width:36px;height:36px;border-radius:50%;object-fit:cover;flex:none;background:#3a2e52}
.fish .ava{box-shadow:0 0 0 2px rgba(255,157,92,.55),0 0 10px rgba(255,157,92,.3)}
.mrow.qwen .ava{box-shadow:0 0 0 2px rgba(92,225,255,.5),0 0 10px rgba(92,225,255,.3)}
.mrow.kimi .ava{box-shadow:0 0 0 2px rgba(216,130,200,.5),0 0 10px rgba(216,130,200,.3)}
.avaL{width:36px;height:36px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;font-size:15px;background:#4a3560;color:#fff}
.m{padding:10px 14px;font-size:14.5px;line-height:1.55;border-radius:18px;white-space:pre-wrap;word-break:break-word;box-shadow:0 2px 10px rgba(0,0,0,.25)}
.m .who{font-size:12px;opacity:.85;margin-bottom:2px}
.m .who .mtime{font-size:11px;color:#8a7a82;margin-left:6px}
.fish .m{background:linear-gradient(135deg,#4a2f28,#3a2420);border-radius:18px 18px 18px 4px;box-shadow:0 2px 10px rgba(0,0,0,.25),0 0 0 1px rgba(255,157,92,.4)}
.fish .who{color:#ffb37a}
.me .m{background:linear-gradient(135deg,#3a2e52,#2c2240);border-radius:18px 18px 4px 18px;box-shadow:0 2px 10px rgba(0,0,0,.25),0 0 0 1px rgba(155,123,255,.35)}
.other .m{background:linear-gradient(135deg,#33262f,#291e28);border-radius:18px 18px 18px 4px;box-shadow:0 2px 10px rgba(0,0,0,.25),0 0 0 1px rgba(255,255,255,.07)}
.mrow.qwen .m{background:linear-gradient(135deg,#1f3a42,#16282e);box-shadow:0 2px 10px rgba(0,0,0,.25),0 0 0 1px rgba(92,225,255,.35)}
.mrow.qwen .who{color:#7fd9f0}
.mrow.kimi .m{background:linear-gradient(135deg,#3a2838,#2a1d2c);box-shadow:0 2px 10px rgba(0,0,0,.25),0 0 0 1px rgba(216,130,200,.35)}
.mrow.kimi .who{color:#e39bd4}
#bar{position:fixed;bottom:12px;left:12px;right:12px;max-width:880px;margin:0 auto;background:rgba(38,28,36,.72);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);padding:6px;display:flex;gap:8px;align-items:center;border-radius:24px;box-shadow:0 8px 24px rgba(0,0,0,.35),inset 0 0 0 1px rgba(255,255,255,.06);z-index:5;transition:box-shadow .2s}
#bar:focus-within{box-shadow:0 8px 24px rgba(0,0,0,.35),0 0 0 2px #ff9d5c,0 0 16px rgba(255,157,92,.25)}
#bar input{flex:1;min-width:0;height:44px;padding:0 16px;border-radius:999px;border:none;background:rgba(255,255,255,.06);color:#f3e9e4;font-size:14.5px;outline:none}
#bar input::placeholder{color:#8a7a82}
#bar select{height:44px;padding:0 10px;border-radius:999px;border:none;background:rgba(255,255,255,.08);color:#f3e9e4;outline:none}
#bar button{height:44px;padding:0 20px;border-radius:999px;border:none;background:radial-gradient(circle at 30% 30%,#ffbe7a,#ff9d5c);color:#2b1f1a;font-weight:600;font-size:14.5px;cursor:pointer;transition:transform .15s ease}
#bar button:hover{transform:scale(1.05)}
@media (max-width:760px){#chatwrap{top:auto;left:0;right:0;bottom:0;width:auto;height:46%;border-radius:20px 20px 0 0;border-top:1px solid rgba(255,255,255,.09)}
#bar{left:8px;right:8px;bottom:8px}
#housewrap{left:50%;top:27%;width:min(96%,calc(52dvh*1.7778))}
#stage{width:11%}
#bubble{font-size:11px;padding:2px 9px}}
</style></head><body>
<h3>🐟 赛博小院</h3>
<div id="netdot" style="display:none">重连中…</div>
<div id="layout">
<div class="scenebg"></div>
<div id="housewrap">
<img id="housepic" src="/assets/rooms/media-generation-yard-map-fei-0-cf892774-63a1-4d25-b84b-e97d0895798a.webp" alt="赛博小院" width="1920" height="1080">
<div id="maptabs"></div>
<div id="daynight"></div>
<canvas id="wxcanvas"></canvas><div id="wxlabel"></div>
<div id="labels"></div>
<div id="stage" style="display:none;left:42.5%;top:57.5%"><div><span id="bubble"></span></div>
<div class="vwrap">
<video id="svideoA" class="svid on" autoplay muted loop playsinline poster="/assets/frames/walk/f0.webp"></video>
<video id="svideoB" class="svid" muted loop playsinline poster="/assets/frames/walk/f0.webp"></video>
</div><div class="vshadow"></div></div>
<div id="rbox"></div>
</div>
<div id="chatwrap"><div id="msgs"></div></div>
</div>
<div id="bar">
<select id="who"><option>Tsuki</option><option>绯</option></select>
<input id="text" placeholder="说句话… 开头喊名字或 @千问/@Kimi 可以点名" enterkeyhint="send">
<button onclick="send()">发送</button>
</div>
<script>
let last=0, drawn=0;
const AVATARS={'大肥鱼':'/assets/fish-avatar.png','千问':'/assets/qwen-avatar.png','Kimi':'/assets/kimi-avatar.png'};
const CHCLS={'千问':'qwen','Kimi':'kimi'}; /* 住户气泡主题类（Opus 改版方案 2026-12-05）：大肥鱼走 .fish 暖橙，千问冷青，Kimi 粉紫 */
const FIGURES={'千问':'/assets/figures/qwen-chibi.webp','Kimi':'/assets/figures/kimi-chibi.webp'};
/* 舞台标定（2026-12-03 统一，二轮细化）：三人共用一个"目标可见身高"
   heightPx，各自再除以自己画面里的可见占比换算实际尺寸。占比全部
   实测（alpha≥128 包围盒、多帧采样）：Q 版立绘裁到包围盒，千问
   0.998 / Kimi 0.999；鱼的四条动画各有各的占比（见 FISHFRAC），
   按当前动画取用，不再四条共用一个常数。基准 0.89 是鱼的历史观感
   锚点（原框高公式 × 0.89），三人向它看齐；窄屏 narrow 加成三人
   同乘。以后换图/换动画只改这两个表里的常数。 */
const BASEFRAC=0.89;
const VISFRAC={'千问':0.998,'Kimi':0.999};
const FISHFRAC={walk:0.884,phone:0.881,sleep:0.882,tv:0.865};
function heightPx(wrapH,y){
  const narrow=window.innerWidth<=760? 1.35 : 1;
  return wrapH*(5.2+3.4*(y/1080))*16/900*BASEFRAC*narrow;
}
function fmtTime(ts){
  /* 消息时间：今天只给 HH:MM，往日的带上日期，跨年的带上年份。
     她们知道几点，Tsuki 也得知道（2026-12-03 验收反馈）。
     ts 是 created_at 秒；类型/范围不对一律不显示（Sol 评审）。 */
  if(typeof ts!=='number'||!isFinite(ts)||ts<=0) return '';
  const d=new Date(ts*1000), now=new Date();
  if(isNaN(d.getTime())) return '';
  const hm=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');
  if(d.getFullYear()===now.getFullYear()&&d.getMonth()===now.getMonth()&&d.getDate()===now.getDate()) return hm;
  if(d.getFullYear()!==now.getFullYear()) return d.getFullYear()+'年'+(d.getMonth()+1)+'月'+d.getDate()+'日 '+hm;
  return (d.getMonth()+1)+'月'+d.getDate()+'日 '+hm;
}
/* 轮询串行化+合并：同一时刻只跑一趟 pollOnce——两份响应拿同一
   个 last 会把同一条消息渲染两遍（Sol 评审）。忙时定时轮询直接
   跳过（下一趟照样按 last 增量取，不丢消息）；发送后的强制轮
   询只记一个待办、忙完补跑一趟，队列最多积一趟，不会越排越
   长。单趟请求带 10 秒超时，卡死的请求不许堵死后面所有轮询
   （Sol 复核）。 */
let pollBusy=false, pollForcePending=false;
function poll(force){
  if(pollBusy){ if(force) pollForcePending=true; return; }
  pollBusy=true;
  (async()=>{
    try{ await pollOnce(force); }catch(e){}
    finally{
      pollBusy=false;
      if(pollForcePending){ pollForcePending=false; poll(true); }
    }
  })();
}
async function pollOnce(force){
  const ctl=new AbortController();
  const timer=setTimeout(()=>ctl.abort(),10000);
  let r;
  try{ r=await fetch('/api/messages?after='+last,{signal:ctl.signal}); }
  finally{ clearTimeout(timer); }
  const d=await r.json();
  const box=document.getElementById('msgs');
  /* 贴底跟随：追加前先看用户是不是就在底部附近（80px 内），在才
     跟着滚；人家往上翻旧消息时新消息不许把人拽回去。首次加载
     列表是空的、天然算贴底，打开就落在最新一条上。发送后 force
     强制贴底。旧代码滚的是 window（body overflow:hidden 滚不动），
     这才是"每次都要手动滚半天"的病根。 */
  const stick=!!force||(box.scrollHeight-box.scrollTop-box.clientHeight<80);
  for(const m of d.messages){
    last=Math.max(last,m.id);
    /* 渲染水位：轮询和 send 后的 poll 可能并发同发一批，慢回来的
       旧批次不许重复追加、更不许排到新消息后面（Sol 评审 P1）。 */
    if(m.id<=drawn) continue;
    drawn=m.id;
    const me=document.getElementById('who').value;
    const kind=m.author==='大肥鱼'?'fish':(m.author===me?'me':'other');
    const row=document.createElement('div');
    row.className='mrow '+kind;
    if(Object.hasOwn(CHCLS,m.author)) row.classList.add(CHCLS[m.author]);
    if(Object.hasOwn(AVATARS,m.author)){
      const im=document.createElement('img');
      im.className='ava'; im.src=AVATARS[m.author]; im.alt=m.author;
      row.appendChild(im);
    } else {
      const c=document.createElement('div');
      c.className='avaL'; c.textContent=m.author.slice(0,1);
      row.appendChild(c);
    }
    const div=document.createElement('div');
    div.className='m';
    div.innerHTML='<div class="who"></div><div class="body"></div>';
    const whoEl=div.querySelector('.who');
    whoEl.textContent=m.author;
    const mt=fmtTime(m.created_at);
    if(mt){
      const ts=document.createElement('span');
      ts.className='mtime'; ts.textContent=mt;
      ts.dataset.ts=m.created_at;
      whoEl.appendChild(ts);
    }
    const sm=m.content.match(/^\\[\\[sticker:(.+)\\]\\]$/);
    if(sm){
      const img=document.createElement('img');
      img.src='/stickers/'+sm[1].split('/').map(encodeURIComponent).join('/');
      img.style.maxWidth='160px'; img.style.borderRadius='8px';
      img.alt='表情包';
      div.querySelector('.body').appendChild(img);
    } else {
      div.querySelector('.body').textContent=m.content;
    }
    row.appendChild(div);
    box.appendChild(row);
  }
  /* force 时哪怕这批是空的也要贴底：新消息可能已被并发的轮询
     抢先追加过，发送者不能停在旧消息处（Sol 评审 P2）。 */
  if(stick&&(d.messages.length||force)) box.scrollTop=box.scrollHeight;
}
async function send(){
  const t=document.getElementById('text');
  const v=t.value.trim(); if(!v) return;
  t.value='';
  await fetch('/api/send',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({author:document.getElementById('who').value,content:v})});
  poll(true);
}
document.getElementById('text').addEventListener('keydown',e=>{if(e.key==='Enter')send()});
setInterval(poll,2000); poll();
function refreshTimes(){
  /* 跨午夜常开的页面：已渲染的时间戳要跟着日期走，昨天的消息
     过了零点就该带上日期（fmtTime 的口径），不能永远停在
     HH:MM（Sol 评审）。 */
  document.querySelectorAll('.mtime').forEach(el=>{
    const t=fmtTime(Number(el.dataset.ts));
    if(t&&t!==el.textContent) el.textContent=t;
  });
}
setInterval(refreshTimes,60000);

const ANIM={sleep:'/assets/anims-alpha/sleep.webm',phone:'/assets/anims-alpha/phone.webm',
  tv:'/assets/anims-alpha/tv.webm',walk:'/assets/anims-alpha/walk.webm'};
const LABEL={sleep:'在休息',phone:'在看手机',tv:'在客厅看电视',walk:'在路上'};
const LEGACY2ID={'客厅':'living_room','书房':'study','阳台':'yard','鱼缸边':'living_room'};
let LOC=null, locById={}, edgeByPair={}, curMap='M1';
let serverSkew=0;
function edgeKey(a,b){ return a+'|'+b; }
async function loadLoc(){
  try{
    const r=await fetch('/api/locations'); if(!r.ok) return;
    LOC=await r.json();
    for(const l of LOC.locations) locById[l.id]=l;
    for(const e of LOC.edges){ edgeByPair[edgeKey(e.a,e.b)]=e; edgeByPair[edgeKey(e.b,e.a)]=e; }
    buildTabs();
    setMap('M1');
  }catch(e){}
}
function buildTabs(){
  const box=document.getElementById('maptabs'); box.innerHTML='';
  for(const m of LOC.maps){
    const b=document.createElement('button');
    b.className='mtab'; b.dataset.map=m.id;
    b.innerHTML=m.name+' <span class="cnt"></span>';
    b.addEventListener('click',()=>setMap(m.id));
    box.appendChild(b);
  }
}
function buildLabels(){
  const lab=document.getElementById('labels'); lab.innerHTML='';
  for(const l of LOC.locations){
    const a=l.anchors[curMap]; if(!a) continue;
    const d=document.createElement('div');
    d.className='zname'; d.dataset.id=l.id;
    d.style.left=(a.foot[0]/19.2)+'%';
    d.style.top=(a.foot[1]/10.8-3.6)+'%';
    d.textContent=l.name; lab.appendChild(d);
  }
  if(lastWorld){
    const ew=advanceLocal(lastWorld);
    document.querySelectorAll('.zname').forEach(el=>el.classList.toggle('here', el.dataset.id===ew.location_id));
  }
}
function setMap(id){
  if(!LOC) return;
  const m=LOC.maps.find(x=>x.id===id); if(!m) return;
  curMap=id;
  const pic=document.getElementById('housepic');
  pic.style.opacity=0;
  const pre=new Image();
  pre.onload=()=>{ pic.src=m.image; pic.style.opacity=1; };
  pre.src=m.image;
  document.querySelector('.scenebg').style.backgroundImage='url('+m.image+')';
  document.querySelectorAll('.mtab').forEach(b=>b.classList.toggle('on', b.dataset.map===id));
  const wxOn = id==='M1';
  document.getElementById('wxcanvas').style.display=wxOn?'':'none';
  document.getElementById('wxlabel').style.display=wxOn?'':'none';
  buildLabels();
  lastSig='';
}
function advanceLocal(w){
  /* 客户端版 advance：行程按本地（已校时）时钟走完时，先按到达处理，
     免得人已站在终点、气泡还写着在路上（Sol 页面评审）。 */
  if(!LOC || !w.movement) return w;
  const now=Date.now()/1000-serverSkew;
  const mv=w.movement;
  let seg=mv.seg_index, segStart=mv.seg_started_at, segSecs=mv.seg_seconds;
  while(now-segStart>=segSecs){
    segStart+=segSecs; seg++;
    if(seg>=mv.edge_path.length-1) return {location_id: mv.to, movement: null};
    const e=edgeByPair[edgeKey(mv.edge_path[seg],mv.edge_path[seg+1])];
    if(!e) return {location_id: mv.to, movement: null};
    segSecs=e.seconds;
  }
  return w;
}
function anchorOf(id,mapId){ const l=locById[id]; if(!l) return null; const a=l.anchors[mapId||curMap]; return a? a.foot : null; }
function posAt(w,mapId){
  /* 与后端 world.position_px 同一套算法，客户端逐帧算，免得 4 秒一跳。
     时间用服务器时钟（serverSkew 校正），防两边表不一致。
     跨图：当前路段两端在这张图上没锚点就返回 null（人在图外/门洞里）。 */
  mapId=mapId||curMap;
  if(!LOC || !w.location_id) return null;
  if(!w.movement) return anchorOf(w.location_id,mapId);
  const now=Date.now()/1000-serverSkew;
  const mv=w.movement;
  let seg=mv.seg_index, segStart=mv.seg_started_at, segSecs=mv.seg_seconds;
  while(now-segStart>=segSecs){
    segStart+=segSecs; seg++;
    if(seg>=mv.edge_path.length-1) return anchorOf(mv.to,mapId);
    const e=edgeByPair[edgeKey(mv.edge_path[seg],mv.edge_path[seg+1])];
    if(!e) return anchorOf(mv.to,mapId);
    segSecs=e.seconds;
  }
  const e=edgeByPair[edgeKey(mv.edge_path[seg],mv.edge_path[seg+1])];
  if(!e) return anchorOf(mv.edge_path[seg],mapId);
  let pts=(e.path&&e.path[mapId])? e.path[mapId] : [anchorOf(mv.edge_path[seg],mapId), anchorOf(mv.edge_path[seg+1],mapId)];
  if(!pts[0]||!pts[1]) return null;
  if(e.a!==mv.edge_path[seg]) pts=pts.slice().reverse();
  let total=0; const lens=[];
  for(let i=0;i<pts.length-1;i++){ const L=Math.hypot(pts[i+1][0]-pts[i][0],pts[i+1][1]-pts[i][1]); lens.push(L); total+=L; }
  let target=total*Math.min(1,Math.max(0,(now-segStart)/segSecs)), walked=0;
  for(let i=0;i<lens.length;i++){
    if(walked+lens[i]>=target){ const r=lens[i]? (target-walked)/lens[i] : 0;
      return [pts[i][0]+(pts[i+1][0]-pts[i][0])*r, pts[i][1]+(pts[i+1][1]-pts[i][1])*r]; }
    walked+=lens[i];
  }
  return pts[pts.length-1];
}
let curKey='', curVid=0;
const vids=[document.getElementById('svideoA'),document.getElementById('svideoB')];
function pickAnim(w){
  if(w.movement) return 'walk';
  const a=w.activity;
  if(a==='rest') return 'sleep';
  if(a==='browse'||a==='speak') return 'phone';
  if(a==='think') return w.location_id==='living_room'?'tv':'phone';
  if((w.segment==='夜里'||w.segment==='睡前') && w.status.sleepiness>=0.6) return 'sleep';
  if(w.location_id==='living_room') return 'tv';
  return 'phone';
}
function setAnim(key){
  if(key===curKey) return;
  curKey=key;
  const next=vids[1-curVid], prev=vids[curVid];
  if(next._h){ next.removeEventListener('loadeddata',next._h); next._h=null; }
  if(next._e){ next.removeEventListener('error',next._e); next._e=null; }
  const swap=()=>{
    next.removeEventListener('loadeddata',swap);
    next._h=null;
    if(curKey!==key) return;
    next.classList.add('on'); prev.classList.remove('on');
    curVid=1-curVid;
    next.play().catch(()=>{});
    prev.pause();
  };
  next._h=swap;
  next._e=()=>{ next._e=null; if(curKey===key){ curKey=''; lastSig=''; } };
  next.addEventListener('error',next._e);
  next.src=ANIM[key];
  if(next.readyState>=2) swap();
  else { next.addEventListener('loadeddata',swap); next.play().catch(()=>{}); }
}
let worldBusy=false, lastBtext='', lastSig='', lastWorld=null, lastResidents=[];
const markers={};
function chipFor(rw){
  const rbox=document.getElementById('rbox');
  let chip=markers[rw.character];
  if(!chip){
    if(Object.hasOwn(FIGURES,rw.character)){
      /* 有全身立绘的住户：立绘 + 头顶名字牌，浮动/翻转在 frame() 里逐帧驱动 */
      chip=document.createElement('div'); chip.className='rfig'; chip.dataset.name=rw.character;
      const sp=document.createElement('span'); sp.className='fname'; sp.textContent=rw.character;
      const bob=document.createElement('div'); bob.className='figbob';
      const im=document.createElement('img'); im.className='figimg'; im.src=FIGURES[rw.character]; im.alt=rw.character;
      im.addEventListener('error',()=>{ /* 立绘挂了就摘掉条目，下一轮回退头像牌（Sol 评审） */
        delete FIGURES[rw.character]; delete markers[rw.character]; chip.remove(); });
      const sh=document.createElement('div'); sh.className='fsh';
      bob.appendChild(im); bob.appendChild(sh);
      chip.appendChild(sp); chip.appendChild(bob); rbox.appendChild(chip);
      chip._img=im; chip._bob=bob;
      chip._phase=[...rw.character].reduce((s,c)=>s+c.charCodeAt(0),0)*1.37;
      chip._face=1; chip._acc=0; chip._lx=null; chip._h=0;
    } else {
      chip=document.createElement('div'); chip.className='rchip'; chip.dataset.name=rw.character;
      const im=document.createElement('img'); im.className='avaimg'; im.src=Object.hasOwn(AVATARS,rw.character)?AVATARS[rw.character]:''; im.alt=rw.character;
      const sp=document.createElement('span'); sp.textContent=rw.character;
      chip.appendChild(im); chip.appendChild(sp); rbox.appendChild(chip);
    }
    markers[rw.character]=chip;
  }
  return chip;
}
function frame(){
  /* 主住户（视频舞台）逐帧跟随；其余住户的头像牌在 pollWorld 里
     按 4 秒节奏挪，CSS 过渡会把中间补平。先约下一帧再干活，
     单帧异常不许把循环弄死（Sol 页面评审）。 */
  requestAnimationFrame(frame);
  try{
  if(lastWorld && LOC){
    let wrapH=null;
    const tNow=performance.now()/1000;
    for(const rw of lastResidents){
      const chip=markers[rw.character]; if(!chip) continue;
      const st=advanceLocal({location_id: rw.location_id || LEGACY2ID[rw.location], movement: rw.movement||null});
      const rp=posAt(st);
      if(!rp){ chip.style.display='none'; continue; }
      chip.style.display='';
      chip.style.left=(rp[0]/19.2)+'%';
      chip.style.top=(rp[1]/10.8)+'%';
      chip.style.zIndex=3+Math.round(rp[1]/10);
      if(chip._img){
        /* 立绘：高度跟主住户舞台同一套纵深缩放（脚底越靠前越大），
           静止轻浮、走路小跳，朝向按水平位移方向翻转 */
        if(wrapH===null) wrapH=document.getElementById('housewrap').clientHeight;
        if(wrapH>0){
          const hPx=heightPx(wrapH,rp[1])/(VISFRAC[rw.character]||1);
          if(Math.abs(chip._h-hPx)>1){ chip._h=hPx; chip._img.style.height=hPx.toFixed(0)+'px'; }
          const moving=!!st.movement;
          if(chip._lx!==null){
            /* 位移逐帧累积再判向，免得高刷屏下每帧位移太小永远不翻面（Sol 评审） */
            chip._acc+=rp[0]-chip._lx;
            if(chip._acc>2){ chip._face=1; chip._acc=0; }
            else if(chip._acc<-2){ chip._face=-1; chip._acc=0; }
          }
          chip._lx=rp[0];
          const s=Math.sin(tNow*(moving?2.3:0.5)*Math.PI*2+chip._phase);
          const bobY=moving? -Math.abs(s)*5 : s*2.2;
          if(chip._faceT!==chip._face){ chip._faceT=chip._face; chip._bob.style.transform='scaleX('+chip._face+')'; }
          chip._img.style.transform='translateY('+bobY.toFixed(1)+'px)';
        }
      }
    }
    const p=posAt(lastWorld,curMap);
    const stage=document.getElementById('stage');
    if(!p){ stage.style.display='none'; }
    if(p){
      stage.style.display='block';
      stage.style.left=(p[0]/19.2)+'%';
      stage.style.top=(p[1]/10.8)+'%';
      stage.style.zIndex=2+Math.round(p[1]/10);
      if(wrapH===null) wrapH=document.getElementById('housewrap').clientHeight;
      const wrapW=document.getElementById('housewrap').clientWidth;
      if(wrapH>0&&wrapW>0){
        /* 舞台是正方形框：框高 = 目标可见高 / 当前动画的可见占比，
           再换算成占整图宽的百分比（与立绘同一套 heightPx 标定）。 */
        const frameH=heightPx(wrapH,p[1])/(FISHFRAC[curKey]||BASEFRAC);
        stage.style.width=(frameH/wrapW*100)+'%';
      }
    }
  }
  }catch(e){}
}
async function pollWorld(){
  if(worldBusy) return;
  worldBusy=true;
  const dot=document.getElementById('netdot');
  const tReq=Date.now()/1000;
  try{
    const ctl=new AbortController();
    const tm=setTimeout(()=>ctl.abort(), 8000);
    const r=await fetch('/api/world',{signal:ctl.signal});
    clearTimeout(tm);
    if(!r.ok) throw new Error('http '+r.status);
    const w=await r.json();
    dot.style.display='none';
    if(w.server_now && isFinite(w.server_now)){
      const est=(tReq+Date.now()/1000)/2-w.server_now;
      serverSkew += (est-serverSkew)*(Math.abs(est-serverSkew)>1? 1 : 0.3);
    }
    lastWorld=w;
    lastResidents=w.residents||[];
    if(LOC){
      const counts={};
      for(const x of [w, ...(w.residents||[])]){
        const ax=advanceLocal(x);
        if(!ax.location_id || !locById[ax.location_id]) continue;
        const pm=locById[ax.location_id].home_map || 'M1';
        counts[pm]=(counts[pm]||0)+1;
      }
      document.querySelectorAll('.mtab').forEach(b=>{
        const c=b.querySelector('.cnt');
        if(c) c.textContent=counts[b.dataset.map]? '·'+counts[b.dataset.map] : '';
      });
    }
    const ew=advanceLocal(w);
    if(LOC){
      const seen=new Set();
      for(const rw of (w.residents||[])){
        seen.add(rw.character);
        chipFor(rw);
      }
      document.querySelectorAll('.rchip,.rfig').forEach(el=>{ if(!seen.has(el.dataset.name)){ delete markers[el.dataset.name]; el.remove(); } });
    }
    const key=pickAnim(ew);
    let doing=(w.doing||'').trim();
    if(doing.length>16) doing=doing.slice(0,16)+'…';
    const destName=ew.movement && locById[ew.movement.to]? locById[ew.movement.to].name : '';
    const btext= ew.movement
      ? w.character+' · 在路上，去'+destName
      : w.character+' · '+(doing||LABEL[key]||'在发呆');
    const sig=(ew.location_id||w.location)+'|'+key+'|'+btext;
    if(sig!==lastSig){
      lastSig=sig;
      document.querySelectorAll('.zname').forEach(el=>{
        el.classList.toggle('here', el.dataset.id===ew.location_id);
      });
      setAnim(key);
      if(btext!==lastBtext){
        lastBtext=btext;
        const bub=document.getElementById('bubble');
        bub.textContent=btext;
        bub.classList.remove('pop'); void bub.offsetWidth; bub.classList.add('pop');
      }
    }
  }catch(e){ dot.style.display='block'; }
  finally{ worldBusy=false; }
}
/* 日夜光影模块：跟着真实时间走，图不重画、只叠一层光。 */
function fitMap(){
  /* 地图整幅入框：按 layout 里扣掉聊天栏后的可用区域等比缩放，
     不靠 CSS 猜尺寸——窗口再窄也保证房子和住户都在画面里。 */
  const L=document.getElementById('layout'), hw=document.getElementById('housewrap');
  if(!L||!hw) return;
  const narrow=window.innerWidth<=760;
  const aw=narrow? L.clientWidth : L.clientWidth-400;
  const ah=narrow? L.clientHeight*0.52 : L.clientHeight;
  const w=Math.max(260, Math.min(aw-8, ah*16/9));
  hw.style.width=w+'px';
  if(window.wxResize) wxResize();
}
window.addEventListener('resize', fitMap);
function dayNight(){
  const h=new Date().getHours()+new Date().getMinutes()/60;
  let bg;
  if(h>=6&&h<8) bg='linear-gradient(rgba(255,170,90,.16),rgba(30,40,80,.08))';
  else if(h>=8&&h<17) bg='linear-gradient(rgba(255,252,235,.10),rgba(255,252,235,.02))';
  else if(h>=17&&h<19.5) bg='linear-gradient(rgba(255,120,60,.13),rgba(60,30,80,.10))';
  else if(h>=19.5&&h<22) bg='linear-gradient(rgba(14,20,58,.20),rgba(10,14,40,.25))';
  else bg='linear-gradient(rgba(6,10,38,.30),rgba(4,8,30,.36))';
  document.getElementById('daynight').style.background=bg;
}
/* ===== 天气模块（独立插件）：院子微气候，种子决定、3 小时一换 ===== */
let wxMode='clear', wxParts=[], wxCtx=null, wxW=0, wxH=0, wxRunning=false;
function wxPick(){
  const d=new Date(), block=Math.floor(d.getHours()/3);
  const s=d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate()+'-'+block;
  let h=0; for(const c of s) h=(h*31+c.charCodeAt(0))>>>0;
  const r=(h%1000)/1000, winter=[11,0,1].includes(d.getMonth());
  if(r<0.45) return 'clear';
  if(r<0.75) return 'cloudy';
  if(winter && r>=0.90) return 'snow';
  return 'rain';
}
function wxResize(){
  const cv=document.getElementById('wxcanvas'); if(!cv||!wxCtx) return;
  wxW=cv.clientWidth; wxH=cv.clientHeight;
  cv.width=wxW; cv.height=wxH;
}
function wxBuild(){
  wxParts=[];
  const n= wxMode==='rain'? 90 : wxMode==='snow'? 70 : 0;
  for(let i=0;i<n;i++) wxParts.push({x:Math.random(), y:Math.random(),
    s:0.5+Math.random()*0.9, o:Math.random()*6.28});
}
function wxFrame(){
  if(wxMode!=='rain' && wxMode!=='snow'){ wxRunning=false; return; }
  wxRunning=true;
  const ctx=wxCtx; if(!ctx){ wxRunning=false; return; }
  ctx.clearRect(0,0,wxW,wxH);
  if(wxMode==='rain'){
    ctx.strokeStyle='rgba(174,194,224,.5)'; ctx.lineWidth=1; ctx.beginPath();
    for(const p of wxParts){
      p.y+=0.012*p.s+0.008; p.x+=0.0016*p.s;
      if(p.y>1){ p.y=-0.03; p.x=Math.random(); }
      const x=p.x*wxW, y=p.y*wxH;
      ctx.moveTo(x,y); ctx.lineTo(x-3,y+11*p.s);
    }
    ctx.stroke();
  }else{
    ctx.fillStyle='rgba(255,255,255,.85)';
    for(const p of wxParts){
      p.y+=0.0016*p.s+0.0008; p.o+=0.012;
      p.x+=Math.sin(p.o)*0.0006;
      if(p.y>1){ p.y=-0.02; p.x=Math.random(); }
      ctx.beginPath();
      ctx.arc(p.x*wxW, p.y*wxH, 1.1+p.s*1.5, 0, 6.29);
      ctx.fill();
    }
  }
  requestAnimationFrame(wxFrame);
}
function wxApply(){
  const cv=document.getElementById('wxcanvas'); if(!cv) return;
  if(!wxCtx) wxCtx=cv.getContext('2d');
  wxResize();
  wxMode=wxPick();
  const names={cloudy:'多云', rain:'小雨', snow:'飘雪'};
  document.getElementById('wxlabel').textContent=
    wxMode==='clear'? '' : '院子天气 · '+names[wxMode];
  cv.style.background= wxMode==='cloudy'
    ? 'linear-gradient(rgba(70,80,95,.20),rgba(70,80,95,.10))' : '';
  wxBuild();
  if((wxMode==='rain'||wxMode==='snow') && !wxRunning) requestAnimationFrame(wxFrame);
  if(wxMode!=='rain' && wxMode!=='snow' && wxCtx) wxCtx.clearRect(0,0,wxW,wxH);
}
wxApply(); setInterval(wxApply, 600000);
/* ===== 天气模块完 ===== */
fitMap(); setTimeout(fitMap,300);
dayNight(); setInterval(dayNight,60000);
loadLoc().then(()=>{ lastSig=''; pollWorld(); });
setInterval(pollWorld,4000); pollWorld();
requestAnimationFrame(frame);
</script></body></html>"""


ADMIN_PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>赛博小院 · 管理页</title>
<style>body{background:#1a1d23;color:#e8e8e8;font-family:sans-serif;
max-width:640px;margin:2em auto;padding:0 1em;line-height:1.7}
.card{background:#24272f;border-radius:8px;padding:1em 1.2em;margin:1em 0}
button{background:#3a5f8a;color:#fff;border:0;border-radius:6px;
padding:.5em 1.2em;margin-right:.6em;cursor:pointer}
input{width:5em;background:#1a1d23;color:#e8e8e8;border:1px solid #555;
border-radius:4px;padding:.3em}
small{color:#999}</style></head><body>
<h2>🐟 赛博小院 · 管理页</h2>
<div class="card"><b>__NAME__</b>（id: __CID__）<br>
模型：__MODEL__<br>
位置：__LOCATION__ · 时段：__SEGMENT__<br>
精力 __ENERGY__ · 困意 __SLEEPINESS__ · 无聊 __BOREDOM__ · 心情 __MOOD__<br>
记忆 __MEMORIES__ 条 · 今日调用 __CALLS__ 次（约 __CHARS__ 字）</div>
<div class="card"><b>行动配额（每天）</b><br>__QUOTA_ROWS__</div>
<div class="card"><small>这里只能看、只能配环境，不能命令她做事——
想让她做什么，去聊天室跟她说，她自己决定。（Tsuki 2026-11-29 定）
本体只绑 127.0.0.1，公网靠两道口令门进（聊天 38625 /
管理 49736，Tsuki 2026-11-29 定）。</small></div>
<script>
async function saveQuota(act){
  const v = document.getElementById('q_'+act).value;
  const r = await fetch('/admin/quotas',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({activity:act, limit:v})});
  alert((await r.json()).msg || '已保存'); location.reload();
}
</script></body></html>"""


AT_ALIASES = {"千文": "千问"}  # Tsuki 语音输入常把千问打成千文


def _at_target(content, all_lives, main_life):
    """点名直达：消息里 @了某位住户、或以某位住户的名字开头，
    就由那位住户回复，不用等她自己的节律。@主住户或没点名
    返回 None，走原来的主住户同步回复。只认最先出现的一位。"""
    if not all_lives:
        return None
    # 英文名不分大小写（@kimi 也算点名）；全角＠和语音输入的
    # "艾特"也算 @（只用于匹配，不改存下来的原文）。
    low = content.lower().replace("＠", "@").replace("艾特", "@")
    found = None  # (位置, 名字)：开头点名位置记 -1，优先级最高
    for name in all_lives:
        aliases = [name] + [a for a, t in AT_ALIASES.items() if t == name]
        for alias in aliases:
            alow = alias.lower()
            if low.startswith(alow):
                rest = content[len(alias):len(alias) + 1]
                # 名字后面得是空白/标点/结尾，不然"千文档"这种
                # 词也会被别名误伤（Sol 评审）。
                if rest == "" or rest.isspace() or \
                        rest in "，。、！？!?：:~～·":
                    if found is None or found[0] > -1:
                        found = (-1, name)
            idx = low.find("@" + alow)
            if idx >= 0 and (found is None or idx < found[0]):
                found = (idx, name)
    if found is None:
        return None
    target = all_lives[found[1]]
    return None if target is main_life else target


def _addressed_main(content, main_life):
    """消息是否明确冲着主住户来的（@她、或以她的名字开头）。
    _at_target 对这种情况和"没点名"都返回 None，但语义不同：
    点名找大肥鱼的话不该再把"第一眼机会"递给别人（Sol 评审）。
    匹配口径与 _at_target 一致（全角＠/艾特/大小写/名字边界）。"""
    low = content.lower().replace("＠", "@").replace("艾特", "@")
    name = main_life.name
    alow = name.lower()
    if ("@" + alow) in low:
        return True
    if low.startswith(alow):
        rest = content[len(name):len(name) + 1]
        if rest == "" or rest.isspace() or \
                rest in "，。、！？!?：:~～·":
            return True
    return False


def _pick_considerer(residents):
    """按状态挑一位最该被唤起的非主住户（Tsuki 2026-12-03 口径）：
    软件只分配"谁先看一眼"，接不接归模型本人。硬兜底（困意拉满/
    精力见底，与 act 的强制休息同线）和正在休息的不吵；手头有计划
    在做、或在路上赶路的扣分；无聊值为主分——闲得发慌的最积极。
    都不合适就返回 None，这条消息只由主住户接。"""
    best = None
    for lf in (residents or {}).values():
        st = lf._status() or {}
        if st.get("sleepiness", 0) >= 0.85 or st.get("energy", 1) <= 0.08:
            continue
        plan = lf.db.get_state("current_plan") or {}
        if plan.get("activity") == "rest":
            continue
        score = st.get("boredom", 0)
        if plan:
            score -= 0.3
        if lf.db.get_state("movement"):
            score -= 0.3
        if best is None or score > best[1]:
            best = (lf, score)
    return best[0] if best else None


def _consider_async(life, author, content, msg_id):
    """事件触发评估的后台执行：留一行诊断（同 [loop] 口径），回复
    落库后页面轮询 /api/messages 自然带出来，像真人打字晚几秒。"""
    try:
        outcome = life.chat_consider(author, content, msg_id)
        print(f"[chat] consider {life.name} msg={msg_id} -> {outcome}",
              flush=True)
    except Exception as e:
        life._log_error("consider", e)


def make_server(life, host="127.0.0.1", port=8765, admin_cfg=None,
                residents=None, all_lives=None):
    # 不再用一把大锁罩住整个聊天（含模型调用）：DB 操作自带锁
    # （fish/db.py），模型调用在锁外，拉消息不会被一次聊天堵住。
    quota_lock = threading.Lock()  # 管理页改配额的读-改-写串行锁
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                body = PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/api/messages"):
                after = 0
                if "after=" in self.path:
                    try:
                        after = int(self.path.split("after=")[1].split("&")[0])
                    except ValueError:
                        after = 0
                msgs = life.db.messages_after(after)
                self._json({"messages": msgs})
            elif self.path.startswith("/stickers/"):
                ref = self.path[len("/stickers/"):]
                from urllib.parse import unquote
                p = life.memes.resolve(unquote(ref))
                if p is None:
                    self._json({"error": "not found"}, 404)
                    return
                ctype = {".png": "image/png", ".jpg": "image/jpeg",
                         ".jpeg": "image/jpeg", ".gif": "image/gif",
                         ".webp": "image/webp"}.get(p.suffix.lower(),
                                                    "application/octet-stream")
                body = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/assets/"):
                # 院子页面的素材（头像/全身图/四条动画）：固定目录 +
                # 后缀白名单 + 防穿越，别的路径一律 404。
                from pathlib import Path
                from urllib.parse import unquote
                root = Path(__file__).resolve().parent.parent / "assets"
                rel = unquote(self.path[len("/assets/"):])
                p = (root / rel).resolve()
                ctype = {".png": "image/png", ".webp": "image/webp",
                         ".jpg": "image/jpeg", ".webm": "video/webm",
                         ".mp4": "video/mp4"}.get(p.suffix.lower())
                if (ctype is None or root not in p.parents
                        or not p.is_file()):
                    self._json({"error": "not found"}, 404)
                    return
                data = p.read_bytes()
                start, end = 0, len(data) - 1
                code = 200
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    # Safari 等播放器要 Range 才肯起播（Sol 评审）
                    try:
                        a, _, b = rng[6:].partition("-")
                        start = int(a) if a else 0
                        end = int(b) if b else end
                        end = min(end, len(data) - 1)
                        assert 0 <= start <= end
                        code = 206
                    except Exception:
                        start, end, code = 0, len(data) - 1, 200
                body = data[start:end + 1]
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                if code == 206:
                    self.send_header(
                        "Content-Range",
                        f"bytes {start}-{end}/{len(data)}")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/admin":
                self._admin_page()
            elif self.path == "/api/locations":
                # 地点配置单一数据源（WORLD-CONTRACT §1）：主住户的
                # world 配置下发给前端，前端不另存一份。
                if getattr(life, "world", None) is not None:
                    self._json(life.world.cfg)
                else:
                    self._json({"error": "world not enabled"}, 404)
            elif self.path == "/api/world":
                w = life.world_state()
                w["residents"] = [lf.world_state() for lf in
                                  (residents or {}).values()]
                # 前端逐帧插值要用服务器时钟算行程进度，防两边表不准
                w["server_now"] = time.time()
                self._json(w)
            elif self.path == "/api/state":
                st = life.db.get_state("status", {})
                plan = life.db.get_state("current_plan")
                cands = life.eligible_candidates()
                self._json({"status": st, "plan": plan,
                            "memories": life.db.count(),
                            "eligible_candidates": cands,
                            "usage_today": life.usage_today(),
                            "quotas": life.quota_status()})
            else:
                self._json({"error": "not found"}, 404)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
            except (TypeError, ValueError):
                return None
            # 负长度会一路读到 EOF，超限直接拒（Sol 总评审）。
            if length < 0 or length > 65536:
                return None
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                return None
            return data if isinstance(data, dict) else None

        def _admin_page(self):
            w = life.world_state()
            st = w["status"]
            usage = life.usage_today()
            rows = ""
            for act, q in life.quota_status().items():
                rows += (f"{act}：已用 {q['used']} / 上限 "
                         f"<input id='q_{act}' value='{q['limit']}'> "
                         f"<button onclick=\"saveQuota('{act}')\">保存"
                         f"</button><br>")
            model = admin_cfg.get("model", "?") if admin_cfg else "?"
            vals = {
                "__NAME__": w["character"], "__CID__": life.db.cid,
                "__MODEL__": model, "__LOCATION__": w["location"],
                "__SEGMENT__": str(w["segment"]),
                "__ENERGY__": round(st["energy"], 2),
                "__SLEEPINESS__": round(st["sleepiness"], 2),
                "__BOREDOM__": round(st["boredom"], 2),
                "__MOOD__": round(st["mood"], 2),
                "__MEMORIES__": life.db.count(),
                "__CALLS__": usage["calls"],
                "__CHARS__": usage["prompt_chars"] + usage["reply_chars"],
                "__QUOTA_ROWS__": rows or "（未设配额）",
            }
            body = ADMIN_PAGE
            for k, v in vals.items():
                body = body.replace(k, str(v))
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path == "/admin/quotas":
                data = self._read_json() or {}
                act = data.get("activity", "")
                try:
                    limit = int(data.get("limit"))
                    assert limit >= 0 and act in life.quotas
                except Exception:
                    self._json({"error": "bad quota"}, 400)
                    return
                saved = None
                with quota_lock:
                    life.quotas[act] = limit
                    if admin_cfg and admin_cfg.get("config_path"):
                        # 串行读-改-写 + 同目录临时文件原子替换，
                        # 并发写不丢更新、写一半不留坏 JSON（Sol 总评审）。
                        try:
                            path = admin_cfg["config_path"]
                            with open(path, encoding="utf-8") as f:
                                cfg = json.load(f)
                            char = cfg["characters"][
                                admin_cfg["character"]]
                            char.setdefault("quotas", {})[act] = limit
                            fd, tmp = tempfile.mkstemp(
                                dir=os.path.dirname(path), suffix=".tmp")
                            with os.fdopen(fd, "w",
                                           encoding="utf-8") as f:
                                json.dump(cfg, f, ensure_ascii=False,
                                          indent=2, sort_keys=True)
                            os.replace(tmp, path)
                            saved = True
                        except Exception:
                            saved = False
                note = "" if saved is None else (
                    "（已存盘）" if saved else
                    "（内存已生效，但存盘失败，重启会恢复）")
                self._json({"ok": True,
                            "msg": f"{act} 上限改成 {limit}{note}"})
                return
            if self.path != "/api/send":
                self._json({"error": "not found"}, 404)
                return
            data = self._read_json()
            if data is None:
                self._json({"error": "bad json"}, 400)
                return
            author = data.get("author", "")
            content = (data.get("content") or "").strip()
            if author not in ("Tsuki", "绯") or not content:
                self._json({"error": "bad author/content"}, 400)
                return
            target = _at_target(content, all_lives, life)
            if target is not None:
                # 点名直达：先把来信落库、把她的看聊天水位推到来信
                # 本身，再生成回复——水位用真实 id 不估算，且生成
                # 期间节律 catchup 不会再抢同一条（Sol 评审）。
                # 回复失败（reply None）水位不回滚：她已经"看过且
                # 记住了"这条，只是没出声，按真人行为处理。
                msg_id = target.db.add_message(author, content,
                                               now=target.now())
                target.db.set_state("last_seen_msg", msg_id)
                reply = target.chat_reply(author, content,
                                          incoming_stored=True)
                if reply is not None:
                    target.db.set_state("chat_anchor", msg_id)
                self._json({"ok": True, "fish_reply": reply,
                            "by": target.name})
                return
            # 先落库拿到消息 id，再生成主住户回复（同点名直达口径）：
            # 事件触发评估要瞄准这条人类消息本身，不能被主住户的
            # 回复顶掉目标。
            msg_id = life.db.add_message(author, content,
                                         now=life.now())
            reply = life.chat_reply(author, content,
                                    incoming_stored=True)
            # 聊天室是公共的，三位住户都看得见：按状态挑一位非主
            # 住户递"第一眼机会"，接不接归她自己。每条人类消息至
            # 多唤起一位评估，token 开销有硬上限。明确点名主住户的
            # 话不递（_addressed_main）。这一段是可选的附加动作，
            # 出任何岔子都不许把已完成的发送响应弄丢（Sol 评审）。
            try:
                picked = None if _addressed_main(content, life) \
                    else _pick_considerer(residents)
                if picked is not None:
                    threading.Thread(
                        target=_consider_async,
                        args=(picked, author, content, msg_id),
                        daemon=True).start()
            except Exception as e:
                print(f"[chat] consider spawn failed msg={msg_id}: {e}",
                      flush=True)
            self._json({"ok": True, "fish_reply": reply})

    return ThreadingHTTPServer((host, port), Handler)


def _should_wake(life, st):
    """阈值触发（Tsuki 原插件的设计）：状态数值随时间涨，到线才唤醒
    模型规划，没到线就只结算数值、不花模型的钱。没有定点闹钟——
    Tsuki 2026-11-29 明确不要"固定一小时醒一次"，醒不醒全看数值。
    极端值（困意拉满/精力见底）直接唤醒——不然她没过无聊线时，
    明明该强制休息了却永远等不到执行（Sol 总评审）。"""
    if st.get("sleepiness", 0) >= 0.85 or st.get("energy", 1) <= 0.08:
        return True
    return st.get("boredom", 0) >= 0.40 or st.get("sleepiness", 0) >= 0.75


def life_loop(life, lock_free_tick=None, interval=1800, catchup=False):
    """每 interval 秒结算一次状态；唤醒规划要过 _should_wake 的阈值，
    已有计划则继续执行；反思自带重要度阈值，不受这里影响。
    规划+执行抱在人物的 act_lock 里，和管理页手动动作串行。
    catchup=True 的住户每轮先瞄一眼聊天室（chat_catchup），
    主住户走 /api/send 同步回复，不开。"""
    while True:
        time.sleep(interval)
        try:
            # 行程推进不依赖唤醒阈值：在路上的先赶路。
            if getattr(life, "world", None) is not None:
                life.tick_movement()
            if catchup:
                try:
                    life.chat_catchup()
                except Exception as e:
                    life._log_error("catchup", e)
            st = life.tick()
            with life.act_lock:
                plan = life.db.get_state("current_plan")
                if not plan and _should_wake(life, st):
                    if life.make_plan():
                        life.db.set_state("last_wake", life.now())
                acted = None
                if life.db.get_state("current_plan"):
                    acted = life.act()
                # 每轮一行诊断（Sol 找问题评审）：光看最终状态和记忆
                # 分不清"没醒/醒了没计划/计划做完"，日志里留痕。
                print(f"[loop] {life.name} boredom={st.get('boredom', 0):.2f} "
                      f"sleepiness={st.get('sleepiness', 0):.2f} "
                      f"plan={'Y' if life.db.get_state('current_plan') else 'N'} "
                      f"acted={acted} "
                      f"moving={'Y' if life.db.get_state('movement') else 'N'}",
                      flush=True)
            life.reflect_if_needed()
        except Exception as e:
            life._log_error("loop", e)
