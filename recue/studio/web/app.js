'use strict';
const $ = id => document.getElementById(id);
const all = q => document.querySelectorAll(q);
const node = (tag, className='', value='') => {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = value;
  return element;
};
const sources = {office:'办公消息',system:'本机状态',voice:'语音'};
const routes = {alert:'立即提醒',digest:'延后汇总',record:'静默记录',ignore:'忽略',pending:'处理中'};
const roles = {assistant:'ReCue',user:'我',alert:'主动提醒',digest:'消息汇总',system:'系统'};
const label = (map,key) => Object.hasOwn(map,key) ? map[key] : String(key ?? '');
const fmt = n => Number.isFinite(n) ? n.toLocaleString('zh-CN') : '—';
const time = n => n ? new Date(n*1000).toLocaleTimeString('zh-CN',{hour12:false}) : '';
const duration = ms => Number.isFinite(ms) ? (ms<1000 ? Math.round(ms)+' ms' : (ms/1000).toFixed(2)+' 秒') : '—';
function actionButton(name,func,cls='link') {
  const b = node('button',cls,name);
  b.type = 'button'; b.onclick = func;
  return b;
}
let selected=null;
let state, online=false, timer, route='all', unseen=0, previous='', generation=0;
const pending = new Set();
const messages = new Map(), events = new Map(), welcome=$('welcome');
function notice(text,error=false){
  clearTimeout(timer);
  $('notice').textContent=text;
  $('notice').classList.toggle('bad',error);
  $('notice').hidden=false;
  timer=setTimeout(()=>$('notice').hidden=true,error?6000:2500);
}
function controls(){
  const offline=!online || !state;
  const busy=(state?.chatting ?? state?.busy) || pending.has('chat');
  const playing=!!state?.playing;
  $('online').classList.toggle('online',online);
  $('chatSend').hidden=!!busy;
  $('chatSend').disabled=offline || !$('chatText').value.trim() || busy;
  $('stop').hidden=!busy;
  $('stop').disabled=offline || pending.has('stop');
  $('signalSend').disabled=offline || pending.has('signal') || !$('signalText').value.trim();
  $('release').disabled=offline || !state.model?.loaded || !!state.model?.active || !!busy || !!state.busy || playing || pending.has('release');
  $('play').hidden=playing;
  $('play').disabled=offline || pending.has('play');
  $('pause').hidden=!playing;
  $('pause').disabled=offline || pending.has('pause');
  $('scenario').disabled=playing;
  $('systemSample').disabled=$('voiceSample').disabled=offline || pending.has('sample');
  $('digest').disabled=offline || pending.has('digest');
  $('usage').disabled=!state;
}
async function action(payload,done){
  if(pending.has(payload.type)) return;
  pending.add(payload.type); controls();
  try {
    const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const result=await r.json();
    if(!r.ok || result.error)throw new Error(result.error || '操作未成功');
    done?.(result);
    await refresh();
  }catch(e){notice(e.message,true)}
  finally{pending.delete(payload.type);controls()}
}
function dialog(title,...items){
  $('detailTitle').textContent=title;
  $('detailBody').replaceChildren(...items);
  $('detailBody').scrollTop=0;
  if(!$('detail').open) $('detail').showModal();
}
function eventInfo(e){
  const automatic=String(e.key||'').startsWith(e.source+'/');
  const parts=[time(e.at),label(sources,e.source),!automatic && e.key,e.urgent?'急件':'','规则 v'+e.version];
  const items=[node('div','meta',parts.filter(Boolean).join(' · ')),node('p','copy',e.text)];
  if(e.evidence && e.evidence!==e.text)items.push(node('div','meta','原始依据'),node('p','copy',e.evidence));
  items.push(node('div','meta','处理依据'),node('p','copy',e.reason || '等待处理结果'));
  if(e.summarized)items.push(node('p','meta','此事项已经汇总。'));
  else if(e.route==='digest' && e.due && !e.withdrawn)items.push(node('p','meta','计划汇总时间 '+time(e.due)));
  const missing=state.calls.some(c=>c.event_id===e.id&&c.missing);
  const amount=missing?'部分用量缺失':'用量 '+fmt(e.tokens)+' Token';
  items.push(node('p','meta',amount+' · 耗时 '+duration(e.ms)));
  if(e.id!=null && !e.withdrawn)items.push(actionButton('撤回这条信号',()=>{
    $('detail').close();
    action({type:'retract',id:e.id},()=>notice('已撤回，停止后续提醒与汇总'));
  },'danger'));
  dialog(e.withdrawn?'已撤回':label(routes,e.route),...items);
  selected=e;
}
$('detail').onclose=()=>{selected=null};
function evidenceFor(m){
  if(m.event_ids){
    const rows=m.event_ids.map(id=>state.events.find(e=>e.id===id)).filter(Boolean);
    const items=rows.map(e=>actionButton(e.text,()=>eventInfo(e),'evidence-row'));
    if(rows.length<m.event_ids.length)items.push(node('p','meta','部分原始信号已超出最近记录范围。'));
    dialog('汇总依据',...items);
    return;
  }
  const e=state.events.find(v=>v.id===m.event_id);
  if(e)eventInfo(e);
  else dialog('提醒依据',node('p','copy',m.reason || ''),node('p','copy',m.evidence || '原始信号已超出最近记录范围。'));
}
function viewUsage(){
  const table=node('table');
  const tr=table.insertRow();
  for(const title of ['调用','时间','输入','输出','首段','总耗时'])tr.append(node('th','',title));
  for(const call of [...(state.calls||[])].reverse()){
    const row=table.insertRow();
    const kind=label({chat:'对话',edit:'改规则',route:'事件'},call.kind);
    for(const value of [kind+(call.canceled?' · 已停止':''),time(call.at),call.missing?'—':fmt(call.input),call.missing?'—':fmt(call.output),duration(call.first_ms),duration(call.ms)])row.insertCell().textContent=value;
  }
  dialog('模型用量',node('p','copy','累计 '+(state.missing?'≥':'')+fmt(state.tokens)+' Token · 输入 '+fmt(state.input)+' · 输出 '+fmt(state.output)),
    node('p','meta','最近 '+fmt(state.calls.length)+' 次调用 · 累计缺失用量 '+fmt(state.missing)+' 次'),table);
}
function drawMessage(box,m){
  box.className='message '+(Object.hasOwn(roles,m.role)?m.role:'system');
  const meta=node('div','meta');
  meta.append(node('strong','',label(roles,m.role)),node('span','',time(m.at)));
  if(m.source)meta.append(node('span','',label(sources,m.source)));
  const text=node('div','copy',m.text || (m.streaming?'正在生成…':''));
  box.replaceChildren(meta,text);
  const details=[];
  if(m.engine==='local')details.push('本地规则');
  if(m.first_ms!=null)details.push('首段 '+duration(m.first_ms));
  if(m.ms!=null)details.push('耗时 '+duration(m.ms));
  if(m.tokens!=null && !m.streaming)details.push(state.calls.some(c=>c.missing && c.event_id && (c.event_id===m.event_id || c.event_id===m.reply_to))?'用量缺失':fmt(m.tokens)+' Token');
  if(details.length)box.append(node('small','',details.join(' · ')));
  if(m.evidence || m.event_id!=null || m.event_ids?.length)box.append(actionButton('查看依据 ›',()=>evidenceFor(m)));
}
function drawEvent(box,e){
  const head=node('div','meta');
  const tag=node('span','tag '+(Object.hasOwn(routes,e.route)?e.route:''),e.withdrawn?'已撤回':e.summarized?'已汇总':label(routes,e.route));
  head.append(tag,node('span','',label(sources,e.source)));
  if(e.key && !e.key.startsWith(e.source+'/'))head.append(node('span','key',e.key));
  if(e.urgent)head.append(node('b','','急件'));
  head.append(node('time','',time(e.at)));
  box.type='button';
  box.className='event';
  box.replaceChildren(head,node('p','',e.text));
  box.onclick=()=>eventInfo(e);
}
function syncRows(container,cache,list,tag,draw){
  const ids=new Set();
  let index=0;
  for(const row of list){
    const id=row.id ?? index, sig=JSON.stringify(row);
    ids.add(id);
    let entry=cache.get(id);
    if(!entry){entry={box:node(tag)};cache.set(id,entry)}
    if(entry.sig!==sig){draw(entry.box,row);entry.sig=sig}
    const pos=container.children[index];
    if(pos!==entry.box)container.insertBefore(entry.box,pos||null);
    index++;
  }
  for(const [id,item] of cache)if(!ids.has(id)){item.box.remove();cache.delete(id)}
}
function drawEvents(){
  const list=state.events.filter(e=>route==='all'||e.route===route).reverse();
  $('eventCount').textContent=fmt(state.events.length);
  const area=$('events');
  const top=area.scrollTop<5;
  area.querySelector('.empty')?.remove();
  syncRows(area,events,list,'button',drawEvent);
  if(!list.length)area.append(node('div','empty',route==='all'?'投递消息或开始回放后，在这里查看处理依据。':'这个分类还没有记录。'));
  if(top)area.scrollTop=0;
}
function latest(){
  $('messages').scrollTop=$('messages').scrollHeight;
  $('jump').hidden=true;
  $('unread').textContent='';
  unseen=0;
}
function render(s){
  const prev=state;
  state=s;
  const model=s.model||{};
  $('modelName').textContent=model.model?.split('/').pop()?.replace(/-Instruct-2507[-_].*$/i,'').replace(/\.gguf$/i,'')||'本机模型';
  $('modelName').title=[model.model,model.backend].filter(Boolean).join(' · ');
  $('load').textContent=model.active?'推理中':model.backend==='openai-local'?'外部服务':model.loaded?'已加载':'按需加载';
  $('slots').textContent=fmt(model.active)+' / '+fmt(model.slots)+' 并发';
  $('release').title=model.backend==='openai-local'?'请在外部服务中管理模型':'空闲 '+fmt(model.idle)+' 秒后自动释放';
  $('tokens').textContent=(s.missing?'≥':'')+fmt(s.tokens);
  $('activity').textContent=(s.chatting ?? s.busy)?'正在回复…':s.playing?'回放中 · 可继续聊天':'可随时提问';
  $('queue').textContent=s.queue?'待处理 '+fmt(s.queue)+' 条':'队列空闲';
  $('version').textContent='v'+s.version;
  $('rule').textContent=s.rule||'尚未指定关注内容，直接在对话中告诉我。';
  if(s.playing && [...$('scenario').options].some(o=>o.value===s.playing))$('scenario').value=s.playing;
  const area=$('messages'), atEnd=area.scrollHeight-area.scrollTop-area.clientHeight<66;
  if(s.messages.length)welcome.remove();
  else if(!welcome.isConnected)area.append(welcome);
  const changed=prev && s.messages.at(-1)?.id!==prev.messages.at(-1)?.id;
  syncRows(area,messages,s.messages,'article',drawMessage);
  if(changed && !area.clientWidth)$('unread').textContent=++unseen;
  if(!prev || atEnd || (changed && s.messages.at(-1)?.role==='user')){if(area.clientWidth)latest()}
  else if(changed)$('jump').hidden=false;
  drawEvents();
  if(selected && $('detail').open){
    const current=s.events.find(e=>e.id===selected.id);
    if(current && JSON.stringify(current)!==JSON.stringify(selected))eventInfo(current);
  }
}
async function refresh(){
  const id=++generation;
  try{
    const r=await fetch('/api/state',{cache:'no-store',signal:AbortSignal.timeout(7000)});
    if(!r.ok)throw new Error();
    const text=await r.text();
    if(id!==generation)return;
    if(text!==previous){render(JSON.parse(text));previous=text}
    online=true;
  }catch(e){if(id!==generation)return;online=false}
  $('offline').hidden=online;
  controls();
}
function pane(signals){
  document.querySelector('main').classList.toggle('signals',signals);
  $('toChat').setAttribute('aria-pressed',String(!signals));
  $('toSignals').setAttribute('aria-pressed',String(signals));
  if(!signals)latest();
}
$('toChat').onclick=()=>pane(false);
$('toSignals').onclick=()=>pane(true);
$('usage').onclick=viewUsage;
$('release').onclick=()=>action({type:'release'},()=>notice('模型已释放，下次使用时重新加载'));
$('stop').onclick=()=>action({type:'stop'},()=>notice('已请求停止本轮对话'));
$('play').onclick=()=>action({type:'play',scenario:$('scenario').value},()=>notice('已开始回放，可同时聊天'));
$('pause').onclick=()=>action({type:'pause'},()=>notice('已停止回放'));
$('digest').onclick=()=>action({type:'digest'},({result})=>notice(result==null?'规则正在更新，请稍后再试':result?'已汇总 '+fmt(result)+' 条事项':'当前没有待汇总的事项'));
for(const source of ['system','voice'])$(source+'Sample').onclick=()=>action({type:'sample',source},()=>notice('已投递样本'));
$('listen').onclick=()=>{const a=$('audio');if(a.paused)a.play().catch(()=>notice('语音样本不可用',true));else a.pause()};
$('audio').onplay=()=>{$('listen').setAttribute('aria-pressed','true');$('listen').textContent='暂停'};
$('audio').onpause=()=>{$('listen').setAttribute('aria-pressed','false');$('listen').textContent='试听'};
$('jump').onclick=latest;
$('messages').onscroll=()=>{const a=$('messages');if(a.scrollHeight-a.scrollTop-a.clientHeight<30)$('jump').hidden=true};
all('[data-route]').forEach(b=>b.onclick=()=>{
  route=b.dataset.route;
  all('[data-route]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
  if(state){drawEvents();$('events').scrollTop=0}
});
function prompt(text){
  $('chatText').value=text;
  $('chatText').focus();
  controls();
}
$('changeRule').onclick=()=>{if(!$('chatText').value)prompt('只提醒我主线发布受阻，其他消息静默记录');else $('chatText').focus()};
all('[data-chat]').forEach(b=>b.onclick=()=>prompt(b.dataset.chat));
const samples={deploy:'主线正式发布受阻，签字凭据过期，仍未恢复。请你立即确认是否回滚。',meeting:'今天的项目评审会议改期，原定下午三点，现改为四点。',noise:'休息区放了新到的杂志，感兴趣可以看看。'};
all('[data-example]').forEach(b=>b.onclick=()=>{
  $('source').value='office';$('signalText').value=samples[b.dataset.example];$('urgent').checked=false;
  $('key').value='';$('signalText').focus();controls();
});
$('chatText').oninput=$('signalText').oninput=controls;
$('chatText').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$('chatSend').disabled)$('chatForm').requestSubmit()}};
$('chatForm').onsubmit=e=>{
  e.preventDefault();
  const text=$('chatText').value.trim();
  if(text && !$('chatSend').disabled)action({type:'chat',text},()=>{
    if($('chatText').value.trim()===text)$('chatText').value='';
    latest();
  });
};
$('signalForm').onsubmit=e=>{
  e.preventDefault();
  const text=$('signalText').value.trim();
  if(!text || $('signalSend').disabled)return;
  const data={type:'signal',source:$('source').value,text,urgent:$('urgent').checked};
  if($('key').value.trim())data.key=$('key').value.trim();
  action(data,()=>{
    if($('signalText').value.trim()===text){$('signalText').value='';$('urgent').checked=false}
    document.querySelector('[data-route="all"]').click();
    notice('已投递到处理队列');
  });
};
async function poll(){await refresh();setTimeout(poll,document.hidden?2500:500)}
poll();
