"use strict";

// The browser only projects recorded Python traces. No alert policy runs here.
const $ = (id) => document.getElementById(id);
const all = (selector) => Array.from(document.querySelectorAll(selector));
const config = {branch: "A", slots: 1, block: 1, recover: 0};
const requested = new URL(location.href).searchParams.get("case");
if (/^[ABCD]-[12]-[17]-[01]$/.test(requested)) {
  const [branch, slots, block, recover] = requested.split("-");
  Object.assign(config, {branch, slots: +slots, block: +block, recover: +recover});
}
const key = () => [config.branch, config.slots, config.block, config.recover].join("-");
const data = () => REPLAYS.runs[key()];
const inputs = () => REPLAYS.events[config.branch + "-" + config.recover];
const pct = t => (100 * t / 22) + "%";
const claims = {oom: "内存溢出", disk_error: "磁盘异常", build_failed: "主构建失败", ok: "恢复"};
const symbols = {
  deliver: ["check", "✓", "送达"], cancel: ["stop", "×", "已撤销"],
  recover: ["diamond", "", "已恢复"], expired: ["miss", "!", "超时"]
};
let time = 22;
let speed = 2;
let interval;
let world = 10;

function stop() {
  clearInterval(interval);
  interval = null;
}
function play() {
  interval = setInterval(() => {
    time = Math.min(time + 1, 22);
    if (time === 22) stop();
    project();
  }, 1000 / speed);
}
function drawRow(job, log) {
  const rows = log.filter(e => e.job === job);
  const first = rows.find(e => e.action === "state");
  const name = '<div class="row-name"><b>' + job + '</b>' + claims[first.state] + '</div>';
  let html = "";
  if (time >= first.t) {
    const past = rows.filter(e => e.t <= time);
    const done = past.find(e => ["cancel", "deliver", "expired"].includes(e.action));
    const recovery = past.find(e => e.state === "ok");
    const pending = past.find(e => e.action === "pending");
    const result = done || recovery;
    const mode = done ? done.action : recovery ? "recover" : pending ? "wait" : "muted";
    const end = result ? result.t : time;
    html = '<i class="band '+ mode +'" style="left:'+pct(first.t)+';width:'+pct(end-first.t)+'"></i>' +
      '<i class="dot node" style="left:'+pct(first.t)+'" title="第 '+first.t+' 秒发生"></i>';
    let label = pending ? "等待处理" : "已记录";
    if (result) {
      const [style, glyph, text] = symbols[mode];
      html += '<i class="node '+style+'" style="left:'+pct(end)+'">'+glyph+'</i>';
      label = end + "s " + text;
    }
    const side = end >= 17 ? " edge" : "";
    const color = mode === "deliver" ? "delivered" : mode;
    if (end > first.t || end < 17) {
      html += '<span class="ticktext '+color+side+'" style="--x:'+pct(end)+'">'+label+'</span>';
    }
  }
  return '<div class="row" data-job="'+job+'">'+name+'<div class="track">'+html+'</div></div>';
}
function drawTimeline(run) {
  const ticks = [0, 5, 10, 15, 20, 22];
  const grid = ticks.map(t => '<i class="marker" style="left:'+pct(t)+'"><small>'+t+'</small></i>').join("");
  const edit = config.branch === "D" ? "原规则" : "改口";
  const edge = '<i class="edgeline"><small>10s '+edit+'</small></i>';
  const rows = ["M17", "M19", "M31", "B21", "M52"].map(job => drawRow(job, run.log)).join("");
  const cursor = time < 22 ? '<div class="grid cursor"><i style="left:'+pct(time)+'"></i></div>' : "";
  $("timeline").innerHTML = '<div class="grid">'+grid+edge+'</div>'+rows+cursor;
}
function drawReceipts(run) {
  const alerts = run.alerts.filter(a => a.t <= time);
  const expired = run.log.filter(e => e.action === "expired" && e.t <= time).map(e => e.job);
  const resolved = run.log.some(e => e.job === "M17" && e.state === "ok" && e.t <= time);
  const discarded = run.log.some(e => e.action === "discard" && e.t <= time);
  const complete = time === 22;
  $("status").textContent = time < 10 && config.branch !== "D" ? "改口前" : expired.length ? "有超时" : !complete ? "回放中" :
    run.issues.length ? "未通过" : "✓ 按时送达";
  $("status").classList.toggle("bad", !!expired.length);
  $("count").innerHTML = "<b>"+alerts.length+"</b> 条" +
    (complete ? "<small>本轮应报 "+run.required+" 条</small>" : "");
  $("alerts").innerHTML = alerts.map(a =>
    '<div class="receipt" data-incident="'+a.incident+'"><time>'+a.t+'s</time><div>'+
    '<strong><b>'+a.job+'</b>'+claims[a.claim]+'</strong><small>'+a.project+' · 证据 '+
    a.refs.join(" + ")+' · 规则 '+a.rule+'</small></div></div>'
  ).join("") || '<p>还没有发出提醒。</p>';
  let tip;
  if (expired.length) {
    tip = expired.join("、") + " 错过截止时间，已停止发送。试试把后台工作拆成 1 秒一段。";
  } else if (time < 10) {
    tip = "星河内存溢出先记下，磁盘异常若未恢复，到第 14 秒再报。松林主构建失败要及时提醒。";
  } else if (discarded) {
    tip = "M17 在提交时已经恢复。旧结果被拦下，但处理它的 1 秒仍计入工作量。";
  } else if (resolved && config.branch === "A") {
    tip = "M17 在第 11 秒恢复。队列里尚未发送的提醒随即撤销。";
  } else if (config.branch === "B") {
    tip = "静默只影响星河。松林的 B21 仍按原规则处理，重复上报不会再弹一次。";
  } else if (config.branch === "C") {
    tip = "M17 发生在改口前，继续留档。只有第 10 秒之后新发的内存溢出才触发提醒。";
  } else if (config.branch === "D") {
    tip = "保留原规则，M31 的磁盘异常到第 14 秒仍未恢复就提醒。星河内存溢出继续留档。";
  } else {
    tip = "M17 仍未恢复，符合补报条件。M19 已恢复，M31 的磁盘提醒随新规则撤销。";
  }
  $("insight").textContent = tip;
  $("insight").classList.toggle("missed", !!expired.length);
}
function project() {
  const run = data();
  drawTimeline(run);
  drawReceipts(run);
  $("scrub").value = time;
  $("clock").textContent = String(time).padStart(2, "0") + " / 22 s";
  $("play").textContent = interval ? "Ⅱ 暂停" : time === 22 ? "↻ 重播" : "▶ 继续";
}
function drawSources() {
  const sources = {chat:"对话", mic_asr:"语音转写", host:"本机", work:"后台工作", office:"群消息", clock:"时钟"};
  const list = $("sources");
  list.replaceChildren();
  for (const item of inputs()) {
    const row = document.createElement("div");
    row.className = "source";
    let value = item.data;
    if (item.source === "host") value = item.data.job + " · " + claims[item.data.state];
    if (item.source === "work") value = "同一份后台工作，共 " + item.data.seconds + " 秒";
    for (const [tag, text] of [["span",item.t+"s"],["span",item.id],["b",sources[item.source]],["p",value]]) {
      const field = document.createElement(tag);
      field.textContent = text;
      row.appendChild(field);
    }
    list.appendChild(row);
  }
}
function drawQueue(run) {
  const track = $("lanes");
  const axis = Array.from({length:13}, (_,i) => "<small>"+(i+9)+"s</small>").join("");
  track.innerHTML = '<div class="lane"><b>开始</b>'+axis+'</div>';
  for (let slot=1; slot<=config.slots; slot++) {
    const spans = run.spans.filter(s => s.slot === slot);
    let cells = "";
    for (let t=9; t<22; t++) {
      const span = spans.find(s => s.start <= t && t < s.end);
      if (span && span.start !== t) continue;
      if (!span) {
        cells += "<span></span>";
        continue;
      }
      const name = span.kind === "work" ? "后台" : span.kind === "chat" ? "对话" : span.label;
      cells += '<span class="'+span.kind+'" style="grid-column:span '+(span.end-span.start)+
        '" title="'+span.start+'–'+span.end+'s">'+name+'</span>';
    }
    track.innerHTML += '<div class="lane"><b>槽 '+slot+'</b>'+cells+'</div>';
  }
  const answer = run.answers[0];
  const missed = run.log.filter(e => e.action === "expired").map(e => e.job);
  $("diagnosis").classList.toggle("bad", !!missed.length);
  $("diagnosis").innerHTML = "<b>聊天排队 "+answer.wait+" 秒</b>，第 "+answer.t+" 秒答复「M17 "+
    (answer.state === "ok" ? "已恢复" : "仍然内存溢出")+"」。"+
    (missed.length ? "<b>"+missed.join("、")+" 超时。</b>" : "本轮应发的 "+run.required+" 条提醒均按时送达。")+
    (run.log.some(m=>m.action==="discard") ? " M17 的处理结果在发送前作废。" : "");
  $("command").textContent = "python3 -m recue trace "+config.branch+" --slots "+config.slots+
    " --block "+config.block+(config.recover ? " --recover" : "");
}
function configure() {
  stop();
  time = 22;
  for (const property of ["branch", "slots", "block"]) {
    for (const button of all("[data-"+property+"]")) {
      button.setAttribute("aria-pressed", String(button.dataset[property] === String(config[property])));
    }
  }
  $("recover").checked = !!config.recover;
  $("quote").textContent = inputs().find(e=>e.id === "u2")?.data || inputs().find(e=>e.id === "u1").data;
  $("conf").textContent = config.slots+" 个计算槽 · 后台每段 "+config.block+" 秒";
  $("copy").textContent = "复制命令";
  project();
  drawQueue(data());
  drawSources();
  if (location.protocol !== "file:") {
    const address = new URL(location.href);
    if (key() === "A-1-1-0") address.searchParams.delete("case");
    else address.searchParams.set("case", key());
    history.replaceState(null, "", address);
  }
}

for (const property of ["branch", "slots", "block"]) {
  for (const button of all("[data-"+property+"]")) {
    button.onclick = () => {
      const value = button.dataset[property];
      config[property] = property === "branch" ? value : +value;
      configure();
    };
  }
}
$("recover").onchange = () => { config.recover = Number($("recover").checked); configure(); };
$("reset").onclick = () => {
  Object.assign(config, {branch:"A", slots:1, block:1, recover:0});
  speed = 2;
  $("speed").textContent = "2×";
  configure();
};
$("play").onclick = () => {
  if (interval) stop();
  else {
    if (time === 22) time = 0;
    play();
  }
  project();
};
$("speed").onclick = () => {
  speed = speed === 4 ? 1 : speed * 2;
  $("speed").textContent = speed+"×";
  if (interval) { stop(); play(); }
};
$("scrub").oninput = e => { stop(); time = +e.target.value; project(); };
$("download").onclick = () => {
  const snapshot = {configuration:{...config}, events:inputs(), result:data()};
  const blob = new Blob([JSON.stringify(snapshot, null, 2)], {type:"application/json"});
  const anchor = document.createElement("a");
  anchor.download = "recue-"+key()+".json";
  anchor.href = URL.createObjectURL(blob);
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(anchor.href), 1000);
};
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("command").textContent);
    $("copy").textContent = "已复制";
  } catch {
    const range = document.createRange();
    range.selectNodeContents($("command"));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    $("copy").textContent = "已选中，请复制";
  }
};
function drawEvidence() {
  const row = REPLAYS.evidence.rows[world];
  all("[data-bit]").forEach((button,i) => {
    const on = row.ABCD[i] === "1";
    button.setAttribute("aria-pressed", String(on));
    button.querySelector("span").textContent = on ? "是" : "否";
  });
  const verdicts = [["覆盖优先 · A + CD", row.coverage],["关键条件 · A + B",row.decisive],
    ["全部证据 · ABCD",row.truth]];
  $("verdict").innerHTML = verdicts.map(([label,value]) =>
    '<div><small>'+label+'</small><strong class="'+(value === null ? "unknown" : "")+'">'+
    (value === null ? "待定" : value ? "提醒" : "静默")+'</strong></div>'
  ).join("");
  all("[data-world]").forEach((button,i) => button.setAttribute("aria-pressed", String(world === i)));
}
for (const [i, row] of REPLAYS.evidence.rows.entries()) {
  const button = document.createElement("button");
  button.dataset.world = i;
  button.textContent = row.ABCD;
  button.onclick = () => { world = i; drawEvidence(); };
  $("worlds").appendChild(button);
}
all("[data-bit]").forEach((button,i) => {
  button.onclick = () => { world ^= 1 << (3-i); drawEvidence(); };
});
configure();
drawEvidence();
