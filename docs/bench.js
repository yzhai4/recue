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
                   original:"原逐条", dense:"原合批", indexed:"只改行号", pooled:"同筛合问", isolated:"ReCue 单问",
                   pressure:"原行号合批", topic:"话题＋复核", screen:"加单条初筛", verify:"加复核", single:"初筛后单问", guarded:"初筛＋复核"};
  const sources = {group:"群聊", bot:"构建机器人", telemetry:"本机"};
  const status = {false:"误打扰", hit:"按时送达", late:"超时未发", miss:"漏报"};
  const modes = {A:"补报",B:"只记录",C:"仅新增"};
  const profiles = ["quiet","burst","repeat","rush"];
  const kinds = ["相对稀疏","消息突发","重复投递","急件插队"];
  const q = new URLSearchParams(location.search);
  let n = q.get("slots") === "2" ? "2" : "1";
  let profile = profiles.includes(q.get("profile")) ? q.get("profile") : "all";
  let study = ["initial","transfer","isolation","confirm","fresh"].includes(q.get("study")) ? q.get("study") : "confirm";
  const target = () => BENCH[study].candidate;
  const ref = () => $("against").value || "direct";
  let comparator = q.get("against");
  let scene = Math.max(0, BENCH[study].cases.indexOf(q.get("case")));
  $("branch").value = ["A","B","C"].includes(q.get("branch")) ? q.get("branch") : "A";
  $("rep").value = q.get("rep") === "2" ? "2" : "1";

  function save() {
    const url = new URL(location.href);
    url.search = new URLSearchParams({study, slots:n, profile, case:BENCH[study].cases[scene],
                                       branch:$("branch").value, rep:$("rep").value});
    if ($("trace").open) url.searchParams.set("trace","1");
    if ($("minute").open) {
      url.searchParams.set("window",String(minuteIndex+1));
      url.searchParams.set("round",$("minute-round").value);
    }
    if (study==="fresh" && $("probe").open) url.searchParams.set("probe","1");
    if (ref() !== "direct") url.searchParams.set("against",ref());
    // Some viewers restrict history rewrites on local files.
    try {history.replaceState({}, "", url);} catch (_) { /* routing remains optional */ }
  }
  const key = () => [n,scene,$("branch").value,$("rep").value].join("-");
  const allowed = i => profile === "all" || profiles[+i%4] === profile;
  const label = k => k === "recue" ? ((study === "isolation" || target()==="guarded") ? "原行号合批" :
                      study === "initial" ? "ReCue 初版" : "ReCue 合批") : methods[k];
  const summary = (title, value, detail) =>
    '<div><span>'+title+'</span><strong>'+value+'</strong><small>'+detail+'</small></div>';
  function values(labels, rows, focus=target()) {
    return '<div class="values headings" aria-hidden="true"><b>方法</b>' +
      labels.map(x => '<span>'+x+'</span>').join("") + '</div>' +
      rows.map(([k, ...r])=>'<div class="values '+(k===focus?"focus":"")+'"><b>'+label(k)+'</b>'+
        r.map((x,i)=>'<span><small>'+labels[i]+'</small>'+x+'</span>').join("")+'</div>').join("");
  }
  function bar(k, row, max) {
    const a = [row.route_tokens, row.edit_tokens, row.chat_tokens];
    const description = "事件 " + a[0] + "，改口 " + a[1] + "，普通问答 " + a[2];
    return '<div class="data-row '+(k===target()?"focus":"")+'"><div>'+label(k)+'</div>'+
      '<div class="bars" role="img" aria-label="'+description+'" title="'+description+'">'+
      a.map(x => '<span style="width:'+100*x/max+'%"></span>').join("")+
      '</div><b>'+format.format(row.tokens)+'</b><span>'+format.format(row.calls)+' 次调用</span></div>';
  }
  function overview() {
    const second = study === "transfer", third = study === "isolation";
    const latest = target()==="guarded", fresh=study==="fresh";
    const options = Object.keys(BENCH[study].examples["1-0-A-1"]).filter(k=>k!==target());
    $("option").hidden = options.length<2;
    $("against").replaceChildren(...options.map(k=>new Option(label(k),k)));
    $("against").value = options.includes(comparator) ? comparator : "direct";
    const rows = BENCH[study].slots[n][profile];
    const {direct:d, alone:a} = rows, r = rows[target()];
    const keys = latest ? (fresh?["direct","recue","screen","guarded"]:
                  ["direct","recue","screen","verify","single","guarded"]) : third ? ["direct","recue","pooled","isolated"] : second ? ["original", "dense", "direct", "indexed", "recue"] :
                          ["direct","dedup","filtered","recue"];
    for (const [attr,val] of Object.entries({n, study, p:profile})) {
      document.querySelectorAll("[data-"+attr+"]").forEach(b =>
        b.setAttribute("aria-pressed", String(b.dataset[attr] === val)));
    }
    $("scope").textContent = (latest ?
      (fresh ? "换用未参与方案设计的新文案，包含间接描述的故障。" : "在原文案上实测单条初筛与复核。")+
      "下方比较「初筛＋复核」和逐条推理。" : third ? "第三批文案。先筛普通群消息，再对候选逐条提问。以下与每个信号都推理的做法比较。" : second ? "复验用新群消息，逐条和新版都让模型返回失败行号。" :
                                       "初测对每条消息填一个分类字母，批量格式错误时逐条重问。")+
      "每个主方法 "+r.runs+" 次回放，含 "+format.format(r.external)+" 条外部信号、"+
      r.chat_calls+" 次问答与 "+r.edit_calls+" 次改口。";
    const change = r.saved_pct >= 0 ? "总 Token 节省" : "总 Token 增加";
    $("totals").innerHTML = summary(change, pct(Math.abs(r.saved_pct)),
        format.format(d.tokens)+" → "+format.format(r.tokens))+
      summary("聊天首段 P95",ms(r.ms.chat_ttft.p95)+" ms","逐条 "+ms(d.ms.chat_ttft.p95)+" ms")+
      summary("误打扰率",pct(r.false_pct),r.false+" 次误扰 / "+r.visible+" 次提醒")+
      summary("按时召回率",pct(r.recall_pct),r.hit+" 次命中 / "+r.required+" 次应报");
    $("probe").hidden=!fresh;
    if (fresh) {
      const probe=BENCH.fresh.probe, table=probe.slots[n], delta=probe.changes[n];
      $("probe-stats").innerHTML=values(["总 Token","节省率","首段","答完","提醒","误扰 / 实发","命中 / 应报"],
        ["direct","guarded","topic"].map(k=>{
          const g=table[k];
          return [k,format.format(g.tokens),k==="direct"?"基线":pct(g.saved_pct),
            ...["chat_ttft","chat_complete","alert"].map(v=>ms(g.ms[v].p95)),
            g.false+" / "+g.visible,g.hit+" / "+g.required];
        }),"topic");
      const diff=table.topic.tokens-table.guarded.tokens;
      $("probe-delta").textContent=(n==="1"?"单并发":"双并发")+"，话题初筛比同时重跑的故障词初筛"+
        (diff>0?"多用 ":"少用 ")+format.format(Math.abs(diff))+" Token，挽回 "+delta.gained+
        " 项，新增漏报 "+delta.lost+" 项，新增误扰 "+delta.new_false+" 次。";
    }
    $("changes").hidden=!latest;
    $("sensitivity").hidden=!(latest && profile==="all");
    if (latest && profile==="all") {
      const rep=BENCH[study].slots[n].repeat;
      const a=d.tokens-rep.direct.tokens, b=r.tokens-rep.guarded.tokens;
      $("omit-repeat").textContent="若去掉重投组的 "+rep.direct.runs+" 条回放，余下 "+(d.runs-rep.direct.runs)+
        " 条合计节省 "+pct(100*(a-b)/a)+"。";
      $("read-fresh").hidden=fresh;
      $("read-fresh").textContent="同一并发换文案后，新增漏报 "+BENCH.fresh.changes[n].all.lost+" 项。查看结果 →";
    }
    if (latest) {
      const change=BENCH[study].changes[n][profile];
      const over=r.tokens*5>d.tokens;
      $("changes").classList.toggle("has-error", !!(change.lost || change.new_false || over));
      $("paired").textContent="剩余 "+(100*r.tokens/d.tokens).toFixed(3)+"%，"+(over?"超出八成目标 ":"比八成目标少用 ")+
        format.format(Math.abs(r.over_target))+" Token。与逐条逐项核对，新增漏报 "+change.lost+"，挽回 "+change.gained+
        "，新增误扰 "+change.new_false+"，消除误扰 "+change.fixed_false+"。";
      $("newmiss").hidden=!change.lost;
    }
    $("total-note").textContent = latest?"输入与输出合计 · 含重试和复核":"输入与输出合计 · 含重试";
    const max = Math.max(...keys.map(k=>rows[k].tokens));
    $("chart").innerHTML = keys.map(k=>bar(k,rows[k],max)).join("");
    $("reading").textContent = latest ?
      "原行号合批只在多条普通群消息成批时筛故障词。「初筛＋复核」也筛单条。若模型从实际多行里选出故障，再单独问一遍。"+
      "本组单条初筛跳过 "+r.screened_singles+" 条，另有 "+r.confirmations+" 次真实复核，耗用 "+
      format.format(r.confirmation_tokens)+" Token，确认 "+r.confirmed_positive+" 条。":
      third ?
      "前版合批只在多行时筛查异常。最后两行都检查话题和故障线索，交给模型的候选集合相同。合问允许一次提交多条，单问每次只给一条。":
      second ?
      "前两行用初版四分类，后三行用同一套行号提示。“只改行号”保留原有组批，ReCue 再对普通批次初筛。此处节省率对比第三行逐条推理。":
      "只去重按上游修订号跳过重投。过滤再处理固定句式、已知状态和未订阅项目。初版再将普通群聊合为最多 6 行。各方法都优先处理对话。";
    $("ledger").innerHTML = values(["调用","输入","输出","合批","格式错误","逐条重试","本地任务"],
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
    $("reference").textContent = (latest ?
      "聊天、改口和复核共用模型槽位。只有多行中被选中的候选才复核，未选中的故障不会被补回。" : third ?
      "单问初筛跳过 "+r.screened+"/"+r.eligible_rows+" 条普通群消息，包含 "+r.screened_goals+" 条应报消息。" :
      "单独聊天（"+a.chat_calls+" 问）的首段和完整答复 P95 分别为 "+
      ms(a.ms.chat_ttft.p95)+" 和 "+ms(a.ms.chat_complete.p95)+" ms。")+label(target())+
      " 的短答规则核对通过 "+r.chat_ok+"/"+r.chat_calls+"，改口分类正确 "+r.edit_ok+"/"+
      r.edit_calls+"。提醒延迟只统计按时送达的事项。";
    $("decoder").textContent = (second || third || latest ?
      "群消息返回应报行号，0 表示没有。行号按实际发给模型的顺序计算。" :
      "F 表示主构建仍失败，N 表示其他，O 表示内存溢出，M 表示任务归属。字母依次对应各行。")+
      "点开问答可看原答和耗时。在线地址保留当前选择。";
    $("report-command").textContent = "python3 -m recue.live report"+
      (latest?" results/"+study+"-v1":third?" results/isolation-v1":second?" results/transfer-v1":"");
    $("protocol").href = "https://github.com/yzhai4/recue/blob/main/notes/"+
      (latest?"confirmation.md":third?"isolation.md":second?"transfer-protocol.md":"protocol.md");
    const stress=BENCH.pressure[n];
    $("stress-note").textContent = (n==="1"?"单并发":"双并发")+" · 各两次 · 毫秒";
    $("pressure").innerHTML = values(["总 Token","峰值积压","最长排空","首段 P95","答完 P95","误扰 / 实发","命中 / 应报"],
      ["direct","recue","guarded"].map(k=>{
        const g=stress[k];
        return [k==="recue"?"pressure":k,format.format(g.tokens),g.queue_peak.max,ms(g.ms.drain.max),
          ms(g.ms.chat_ttft.p95),ms(g.ms.chat_complete.p95),g.false+" / "+g.visible,g.hit+" / "+g.required];
      }),"guarded");
    const base=stress.direct, batched=stress.guarded;
    $("stress-detail").textContent="初筛＋复核相对逐条总 Token "+(batched.saved_pct>=0?"节省 ":"增加 ")+
      pct(Math.abs(batched.saved_pct))+"。两轮中，已经判对但错过时限的应报事项，逐条有 "+
      base.expired_required+" 条，原行号合批有 "+stress.recue.expired_required+" 条，初筛＋复核有 "+batched.expired_required+
      " 条。排空从最后一条消息的预定到达时刻起算。";
    minute();
    if (!allowed(scene)) scene=profiles.indexOf(profile);
    $("scene").replaceChildren(...BENCH[study].cases.flatMap((name,i)=>
      allowed(i)?[new Option(kinds[i%4]+" · "+name,i)]:[]));
    $("scene").value=String(scene);
    sample();
  }
  const kindsOfCall={event:"事件", bot:"机器人", chat:"聊天",edit:"改口",check:"复核",retry:"重试"};
  let receipts=[], chosen=0;
  function inspectCall(number) {
    if (!receipts.length) return;
    chosen=(number+receipts.length)%receipts.length;
    const [method,call]=receipts[chosen];
    const [start,end,,role,prompt,out,jobs]=call;
    $("tracks").querySelectorAll("[data-call]").forEach(b=>{
      const active = +b.dataset.call===chosen;
      b.setAttribute("aria-pressed", String(active));
      b.tabIndex = active ? 0 : -1;
    });
    $("receipt").textContent=label(method)+" · "+kindsOfCall[role]+" "+jobs+" · "+
      ms(start)+"–"+ms(end)+" ms · 输入 "+prompt+" + 输出 "+out+" = "+(prompt+out)+" Token";
  }
  function timeline() {
    if (!$("trace").open) return;
    const pair=BENCH[study].examples[key()];
    const methods=[ref(),target()];
    const limit=Math.max(500,Math.ceil(Math.max(...methods.flatMap(k=>pair[k].trace.map(c=>c[1])))/500)*500);
    receipts=[];
    let firstCheck,firstChat;
    const roles=new Set();
    $("tracks").innerHTML=methods.map(k=>{
      const lanes=Array.from({length:+n},()=>[]);
      pair[k].trace.forEach(c=>{
        const [start,end,lane,kind,prompt,out,jobs]=c;
        const id=receipts.length;
        receipts.push([k,c]);
        if(k===target() && kind==="check" && firstCheck===undefined) firstCheck=id;
        if(k===target() && kind==="chat" && firstChat===undefined) firstChat=id;
        roles.add(kind);
        const name=label(k)+" "+kindsOfCall[kind]+" "+jobs+" "+ms(start)+" 到 "+ms(end)+
          " 毫秒 "+(prompt+out)+" Token";
        lanes[lane].push('<button class="request '+kind+'" data-call="'+id+'" aria-label="'+safe(name)+
          '" title="'+safe(name)+'" style="left:'+start/limit*100+'%;width:'+(end-start)/limit*100+'%"></button>');
      });
      return '<div class="track-name"><b>'+label(k)+'</b><span>'+pair[k].calls+' 次调用 · '+
        format.format(pair[k].tokens)+' Token</span></div>'+
        lanes.map(row=>'<div class="track">'+row.join("")+'</div>').join("");
    }).join("")+'<div class="ruler">'+[0,.25,.5,.75,1].map(x=>'<span>'+ms(x*limit)+'</span>').join("")+'</div>';
    $("trace-key").innerHTML=Object.entries(kindsOfCall).filter(([k])=>roles.has(k))
      .map(([k,v])=>'<span><i class="'+k+'"></i>'+v+'</span>').join("")+'<small>毫秒</small>';
    inspectCall(firstCheck ?? firstChat ?? 0);
  }
  $("tracks").addEventListener("click",e=>{
    if (e.target.dataset.call!==undefined) inspectCall(+e.target.dataset.call);
  });
  $("tracks").addEventListener("keydown",e=>{
    if (e.key!=="ArrowLeft" && e.key!=="ArrowRight") return;
    e.preventDefault();
    inspectCall(chosen+(e.key==="ArrowLeft"?-1:1));
    $("tracks").querySelector('[aria-pressed="true"]').focus();
  });
  $("prevcall").addEventListener("click",()=>inspectCall(chosen-1));
  $("nextcall").addEventListener("click",()=>inspectCall(chosen+1));
  $("trace").open=q.get("trace")==="1";
  $("trace").addEventListener("toggle",()=>{timeline();save();});
  function resultCard(k, data) {
    const headline = '<div class="method"><h3>'+label(k)+'</h3><span>'+format.format(data.tokens)+
      ' Token · '+data.calls+' 次调用</span></div>';
    const edit = '<p class="mode '+(data.mode===$("branch").value?"ok":"issue")+'">改口识别为'+
      safe(modes[data.mode] || "未解析")+'</p>';
    const alerts = data.alerts.map(a => {
      const why = a.labels.map(([raw,pos,total,phase]) => raw == null ? "初筛跳过" :
        phase==="confirm"?"单条复核返回「"+safe(raw)+"」":phase==="retry"?"重问返回「"+safe(raw)+"」":
        "第 "+pos+" / "+total+" 行，模型返回「"+safe(raw)+"」").join('<span class="next-label"> · </span>') || "由本地规则判断";
      return '<li class="'+(a.status==="hit"?"":"issue")+'"><div class="method"><strong>'+
        safe(a.job)+' · '+safe(sources[a.source])+'</strong><span class="label">'+status[a.status]+
        (a.delay==null?"":" · "+ms(a.delay)+" ms")+'</span></div><p>'+safe(a.message)+
        '</p><small>'+why+'</small></li>';
    }).join("");
    const checks = data.checks.length ? '<div class="checks"><b>真实复核 · '+data.checks.length+' 条</b>'+
      data.checks.map(c=>'<div>'+safe(c.job)+'　'+safe(c.text)+'<small>复核返回「'+safe(c.raw)+'」 · '+
        (c.confirmed?"确认":"未确认")+' · '+c.tokens+' Token · 到达后 '+ms(c.elapsed)+' ms</small></div>').join("")+'</div>' : "";
    const chat = data.chat.map(([question,reply,first,end]) =>
      '<div class="answer"><div class="question">'+safe(question)+'</div><p>'+safe(reply)+
      '</p><small>首段 '+ms(first)+' ms · 完成 '+ms(end)+' ms</small></div>').join("");
    return '<article class="sheet" data-arm="'+k+'">'+headline+edit+'<ul class="alert-list">'+alerts+
      '</ul>'+checks+'<details><summary>查看 '+data.chat.length+' 次问答</summary>'+chat+'</details></article>';
  }
  function errors() {
    return Object.keys(BENCH[study].examples).filter(id=>{
      const [slots, i] = id.split("-");
      const item = BENCH[study].examples[id];
      return slots === n && allowed(i) && (item[ref()].problems || item[target()].problems);
    });
  }
  let minuteIndex = /^(?:[1-9]|1[012])$/.test(q.get("window")) ? +q.get("window") - 1 : 11;
  $("minute-round").value=q.get("round")==="2"?"2":"1";
  $("minute").open=q.has("window") || location.hash==="#minute";
  function minute() {
    if (!$("minute").open) return;
    $("minute-slots").value=n;
    const windows=BENCH.pressure.minute[n][$("minute-round").value];
    const peak=Math.max(...windows.flatMap(w=>[w.direct.wait,w.guarded.wait]));
    const step=peak>2000?1000:peak>300?100:50;
    const scale=Math.max(1,Math.ceil(peak/step))*step;
    $("minute-scale").textContent="柱高上限 "+ms(scale)+" ms · 每格 5 秒";
    $("windows").innerHTML=windows.map(({direct:a,guarded:b},i)=>{
      const caption=a.status==="hit" ? b.status==="hit"?"均按时":"新增漏报" :
                    b.status==="hit"?"挽回":"均漏报";
      const cls=caption==="均按时"?"":caption==="挽回"?" recovered":" missed";
      const waiting=g=>'<i style="height:'+100*g.wait/scale+'%"></i>';
      const time=i*5+"–"+(i+1)*5;
      const desc=time+" 秒，逐条等待 "+ms(a.wait)+" 毫秒，初筛加复核等待 "+ms(b.wait)+" 毫秒，"+caption;
      return '<button type="button" class="window'+cls+'" data-window="'+i+'" aria-pressed="'+(minuteIndex===i)+
        '" aria-label="'+desc+'"><small>'+time+'s</small><span aria-hidden="true">'+waiting(a)+waiting(b)+
        '</span><b>'+caption+'</b></button>';
    }).join("");
    selectWindow(minuteIndex);
  }
  function selectWindow(i) {
    minuteIndex=i;
    const w=BENCH.pressure.minute[n][$("minute-round").value][i];
    $("windows").querySelectorAll("button").forEach(b=>{
      const active=+b.dataset.window===i;
      b.setAttribute("aria-pressed",String(active));
      b.tabIndex=active?0:-1;
    });
    function result(k) {
      const g=w[k];
      const state=g.status==="hit"?"按时提醒 · "+ms(g.elapsed)+" ms":
        g.status==="late"?"判对但已超时 · "+ms(g.elapsed)+" ms，未发出":"未发出提醒";
      return '<div data-minute-method="'+k+'"><strong>'+methods[k]+'</strong><p>首段 '+ms(g.first)+
        ' ms · 答完 '+ms(g.complete)+' ms</p><p class="plain">'+safe(g.answer)+'</p><p>群故障等待 '+
        ms(g.wait)+' ms 才开始处理</p><b class="'+(g.status==="hit"?"ok":"issue")+'">'+state+'</b></div>';
    }
    const events=[
      [w.asked,"短问",w.question],
      [w.at,"群聊 "+w.job,w.body]
    ].sort((a,b)=>a[0]-b[0]).map(([t,title,s])=>'<p><b>'+t/1000+' s · '+safe(title)+'</b> '+safe(s)+'</p>').join("");
    $("minute-case").innerHTML=events+'<div class="minute-pair">'+result("direct")+result("guarded")+'</div>';
  }
  $("minute").addEventListener("toggle",()=>{minute();save();});
  $("minute-round").addEventListener("change",()=>{minute();save();});
  $("minute-slots").addEventListener("change",()=>{n=$("minute-slots").value;overview();});
  $("windows").addEventListener("click",e=>{
    const button=e.target.closest("button[data-window]");
    if(button){selectWindow(+button.dataset.window);save();}
  });
  $("windows").addEventListener("keydown",e=>{
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    e.preventDefault();
    const next=e.key==="End"?11:e.key==="Home"?0:(minuteIndex+(e.key==="ArrowRight"?1:11))%12;
    selectWindow(next);
    $("windows").querySelector('[aria-pressed="true"]').focus();
    save();
  });
  function renderProbe() {
    const show=study==="fresh" && $("probe").open;
    const example=show?BENCH.fresh.probe.examples[key()]:null;
    $("probe-example").innerHTML=show?resultCard("guarded",example.guarded)+resultCard("topic",example.topic):"";
  }
  $("probe").open=q.get("probe")==="1" && study==="fresh";
  $("probe").addEventListener("toggle",()=>{renderProbe();save();});
  function sample() {
    const selected = BENCH[study].examples[key()];
    $("instruction").textContent = "用户说「"+selected.direct.edit+"」";
    $("comparison").innerHTML = resultCard(ref(),selected[ref()])+resultCard(target(),selected[target()]);
    timeline();
    renderProbe();
    const bad = errors();
    $("problem").disabled=!bad.length;
    $("problem").textContent=bad.length ? "查看错误样例（"+bad.length+" 组）↓" : "本组未检出错误";
    save();
  }
  $("read-fresh").addEventListener("click",()=>{
    const tab=document.querySelector('[data-study="fresh"]');
    tab.click();
    tab.focus();
    tab.scrollIntoView({block:"center"});
  });
  $("newmiss").addEventListener("click",()=>{
    const data=BENCH[study].examples;
    const changes=Object.keys(data).filter(id=>{
      const [slots,i]=id.split("-");
      if (slots!==n || !allowed(i)) return false;
      return data[id].direct.alerts.some(a=>a.status==="hit" &&
        !data[id][target()].alerts.some(b=>b.job===a.job && b.status==="hit"));
    });
    if (!changes.length) return;
    const parts=changes[(changes.indexOf(key())+1)%changes.length].split("-");
    scene=+parts[1];
    $("scene").value=parts[1];
    $("branch").value=parts[2]; $("rep").value=parts[3];
    comparator=$("against").value="direct";
    sample();
    $("sample").scrollIntoView({block:"start"});
  });
  $("problem").addEventListener("click",()=>{
    const bad=errors();
    if (!bad.length) return;
    const parts=bad[(bad.indexOf(key())+1)%bad.length].split("-");
    scene=+parts[1];
    $("scene").value=String(scene);
    $("branch").value=parts[2]; $("rep").value=parts[3];
    sample();
  });
  for (const id of ["scene","branch","rep","against"]) $(id).addEventListener("change",()=>{
    scene=+$("scene").value;
    comparator=ref();
    sample();
  });
  document.querySelectorAll(".filters button").forEach(b=>b.addEventListener("click",()=>{
    n=b.dataset.n || n;
    profile=b.dataset.p || profile;
    if (b.dataset.study && study!==b.dataset.study) comparator="direct";
    study=b.dataset.study || study;
    overview();
  }));
  overview();
})();
