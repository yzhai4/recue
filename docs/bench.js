/* Read-only viewer for the measurements. No inference or analytics in the browser. */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const format = new Intl.NumberFormat("zh-CN");
  const pct = n => n == null ? "—" : n.toFixed(2) + "%";
  const ms = n => n == null ? "—" : (n > 0 && n < 1 ? "<1" : format.format(+n.toFixed(1)));
  const safe = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;")
                                     .replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const methods = {direct:"逐条推理", dedup:"只去重", filtered:"去重＋过滤", recue:"ReCue",
                   original:"原逐条", dense:"原合批", indexed:"只改行号"};
  const sources = {group:"群聊", bot:"构建机器人", telemetry:"本机"};
  const status = {false:"误打扰", hit:"按时送达", late:"超时未发", miss:"漏报"};
  const modes = {A:"补报",B:"只记录",C:"仅新增"};
  const profiles = ["quiet","burst","repeat","rush"];
  const kinds = ["相对稀疏","消息突发","重复投递","急件插队"];
  const q = new URLSearchParams(location.search);
  let n = q.get("slots") === "2" ? "2" : "1";
  let profile = profiles.includes(q.get("profile")) ? q.get("profile") : "all";
  let study = q.get("study") === "initial" ? "initial" : "transfer";
  let scene = Math.max(0, BENCH[study].cases.indexOf(q.get("case")));
  $("branch").value = ["A","B","C"].includes(q.get("branch")) ? q.get("branch") : "A";
  $("rep").value = q.get("rep") === "2" ? "2" : "1";

  function save() {
    const url = new URL(location.href);
    url.search = new URLSearchParams({study, slots:n, profile, case:BENCH[study].cases[scene],
                                       branch:$("branch").value, rep:$("rep").value});
    // Some viewers restrict history rewrites on local files.
    try {history.replaceState({}, "", url);} catch (_) { /* routing remains optional */ }
  }
  const key = () => [n,scene,$("branch").value,$("rep").value].join("-");
  const allowed = i => profile === "all" || profiles[+i%4] === profile;
  const label = k => study === "initial" && k === "recue" ? "ReCue 初版" : methods[k];
  const summary = (title, value, detail) =>
    '<div><span>'+title+'</span><strong>'+value+'</strong><small>'+detail+'</small></div>';
  function values(labels, rows) {
    return '<div class="values headings" aria-hidden="true"><b>方法</b>' +
      labels.map(x => '<span>'+x+'</span>').join("") + '</div>' +
      rows.map(([k, ...r])=>'<div class="values '+(k==="recue"?"focus":"")+'"><b>'+label(k)+'</b>'+
        r.map((x,i)=>'<span><small>'+labels[i]+'</small>'+x+'</span>').join("")+'</div>').join("");
  }
  function bar(k, row, max) {
    const a = [row.route_tokens, row.edit_tokens, row.chat_tokens];
    const description = "事件 " + a[0] + "，改口 " + a[1] + "，普通问答 " + a[2];
    return '<div class="data-row '+(k==="recue"?"focus":"")+'"><div>'+label(k)+'</div>'+
      '<div class="bars" role="img" aria-label="'+description+'" title="'+description+'">'+
      a.map(x => '<span style="width:'+100*x/max+'%"></span>').join("")+
      '</div><b>'+format.format(row.tokens)+'</b><span>'+format.format(row.calls)+' 次调用</span></div>';
  }
  function overview() {
    const second = study === "transfer";
    const rows = BENCH[study].slots[n][profile];
    const {direct:d, recue:r, alone:a} = rows;
    const keys = second ? ["original", "dense", "direct", "indexed", "recue"] :
                          ["direct","dedup","filtered","recue"];
    for (const [attr,val] of Object.entries({n, study, p:profile})) {
      document.querySelectorAll("[data-"+attr+"]").forEach(b =>
        b.setAttribute("aria-pressed", String(b.dataset[attr] === val)));
    }
    $("scope").textContent = (second ? "复验用新群消息，逐条和新版都让模型返回失败行号。" :
                                       "初测对每条消息填一个分类字母，批量格式错误时逐条重问。")+
      "每个主方法 "+r.runs+" 次回放，含 "+format.format(r.external)+" 条外部信号、"+
      r.chat_calls+" 次问答与 "+r.edit_calls+" 次改口。";
    const change = r.saved_pct >= 0 ? "总 Token 节省" : "总 Token 增加";
    $("totals").innerHTML = summary(change, pct(Math.abs(r.saved_pct)),
        format.format(d.tokens)+" → "+format.format(r.tokens))+
      summary("聊天首段 P95",ms(r.ms.chat_ttft.p95)+" ms","逐条 "+ms(d.ms.chat_ttft.p95)+" ms")+
      summary("误打扰率",pct(r.false_pct),r.false+" 次误扰 / "+r.visible+" 次提醒")+
      summary("按时召回率",pct(r.recall_pct),r.hit+" 次命中 / "+r.required+" 次应报");
    $("total-note").textContent = "输入与输出合计 · 含重试";
    const max = Math.max(...keys.map(k=>rows[k].tokens));
    $("chart").innerHTML = keys.map(k=>bar(k,rows[k],max)).join("");
    $("reading").textContent = second ?
      "前两行用初版四分类，后三行用同一套行号提示。“只改行号”保留原有组批，ReCue 再对普通批次初筛。此处节省率对比第三行逐条推理。":
      "只去重按上游修订号跳过重投。过滤再处理固定句式、已知状态和未订阅项目。初版再将普通群聊合为最多 6 行。各方法都优先处理对话。";
    $("ledger").innerHTML = values(["调用","输入","输出","合批","格式错误","逐条重试","本地整批"],
      keys.map(k=>[k,...["calls","prompt","output","batches","invalid","retries","local_batches"]
        .map(name=>format.format(rows[k][name]))]));
    $("budget").textContent = "若要减少至少 80%，这组流量可用 "+format.format(r.target_tokens)+
      " 个 Token。实际"+(r.over_target>0?"超出 ":"剩余 ")+format.format(Math.abs(r.over_target))+
      " 个。普通群消息消耗 "+format.format(r.route_group_tokens || 0)+" 个，其他调用消耗 "+
      format.format(r.other_than_group)+" 个。";
    $("performance").innerHTML = values(["排队","首段","答完","改口","提醒","误扰 / 实发","命中 / 应报"],
      keys.map(k=>{
        const g=rows[k];
        return [k,...["chat_wait","chat_ttft","chat_complete","edit_complete","alert"]
          .map(name=>ms(g.ms[name].p95)),g.false+" / "+g.visible,g.hit+" / "+g.required];
      }));
    $("reference").textContent = "单独聊天（"+a.chat_calls+" 问）的首段和完整答复 P95 分别为 "+
      ms(a.ms.chat_ttft.p95)+" 和 "+ms(a.ms.chat_complete.p95)+" ms。"+label("recue")+
      " 的短答规则核对通过 "+r.chat_ok+"/"+r.chat_calls+"，改口分类正确 "+r.edit_ok+"/"+
      r.edit_calls+"。提醒延迟只统计按时送达的事项。";
    $("decoder").textContent = (second ?
      "群消息返回应报行号，0 表示没有。行号按实际发给模型的顺序计算。" :
      "F 表示主构建仍失败，N 表示其他，O 表示内存溢出，M 表示任务归属。字母依次对应各行。")+
      "点开问答可看原答和耗时。在线地址保留当前选择。";
    $("report-command").textContent = "python3 -m recue.live report"+(second?" results/transfer-v1":"");
    if (!allowed(scene)) scene=profiles.indexOf(profile);
    $("scene").replaceChildren(...BENCH[study].cases.flatMap((name,i)=>
      allowed(i)?[new Option(kinds[i%4]+" · "+name,i)]:[]));
    $("scene").value=String(scene);
    sample();
  }
  function resultCard(k, data) {
    const headline = '<div class="method"><h3>'+label(k)+'</h3><span>'+format.format(data.tokens)+
      ' Token · '+data.calls+' 次调用</span></div>';
    const edit = '<p class="mode '+(data.mode===$("branch").value?"ok":"issue")+'">改口识别为'+
      safe(modes[data.mode] || "未解析")+'</p>';
    const alerts = data.alerts.map(a => {
      const why = a.labels.map(([raw,pos,total]) => raw == null ? "批内筛掉" :
        "第 "+pos+" / "+total+" 行，模型返回「"+safe(raw)+"」").join(" · ") || "由本地规则判断";
      return '<li class="'+(a.status==="hit"?"":"issue")+'"><div class="method"><strong>'+
        safe(a.job)+' · '+safe(sources[a.source])+'</strong><span class="label">'+status[a.status]+
        (a.delay==null?"":" · "+ms(a.delay)+" ms")+'</span></div><p>'+safe(a.message)+
        '</p><small>'+why+'</small></li>';
    }).join("");
    const chat = data.chat.map(([question,reply,first,end]) =>
      '<div class="answer"><div class="question">'+safe(question)+'</div><p>'+safe(reply)+
      '</p><small>首段 '+ms(first)+' ms · 完成 '+ms(end)+' ms</small></div>').join("");
    return '<article class="sheet" data-arm="'+k+'">'+headline+edit+'<ul class="alert-list">'+alerts+
      '</ul><details><summary>查看 '+data.chat.length+' 次问答</summary>'+chat+'</details></article>';
  }
  function errors() {
    return Object.keys(BENCH[study].examples).filter(id=>{
      const [slots, i] = id.split("-");
      const item = BENCH[study].examples[id];
      return slots === n && allowed(i) && (item.direct.problems || item.recue.problems);
    });
  }
  function sample() {
    const selected = BENCH[study].examples[key()];
    $("instruction").textContent = "用户说「"+selected.direct.edit+"」";
    $("comparison").innerHTML = resultCard("direct",selected.direct)+resultCard("recue",selected.recue);
    const bad = errors();
    $("problem").disabled=!bad.length;
    $("problem").textContent=bad.length ? "查看错误样例（"+bad.length+" 组）↓" : "本组未检出错误";
    save();
  }
  $("problem").addEventListener("click",()=>{
    const bad=errors();
    if (!bad.length) return;
    const parts=bad[(bad.indexOf(key())+1)%bad.length].split("-");
    scene=+parts[1];
    $("scene").value=String(scene);
    $("branch").value=parts[2]; $("rep").value=parts[3];
    sample();
  });
  for (const id of ["scene","branch","rep"]) $(id).addEventListener("change",()=>{
    scene=+$("scene").value;
    sample();
  });
  document.querySelectorAll(".filters button").forEach(b=>b.addEventListener("click",()=>{
    n=b.dataset.n || n;
    profile=b.dataset.p || profile;
    study=b.dataset.study || study;
    overview();
  }));
  overview();
})();
