// Optional. Capture a walkthrough of the static experiment viewer using Playwright.
// node tools/record-bench.cjs /path/to/empty-output (no model or network required)
const {chromium}=require("playwright");
const {mkdirSync, readFileSync, copyFileSync, writeFileSync}=require("node:fs");
const {resolve,join}=require("node:path");
const {pathToFileURL}=require("node:url");

(async()=>{
  const dir=resolve(process.argv[2]);
  mkdirSync(dir,{recursive:false});
  const data=JSON.parse(readFileSync("docs/metrics.js","utf8").split("const BENCH = ")[1].trim().slice(0,-1));
  const browser=await chromium.launch({headless:true,args:["--disable-gpu"]});
  const view={width:1440,height:900};
  const context=await browser.newContext({viewport:view,locale:"zh-CN",recordVideo:{dir,size:view}});
  const page=await context.newPage();
  const started=performance.now();
  const url=pathToFileURL(resolve("docs/bench.html"));
  url.search="?study=confirm&slots=1&case=receipt&branch=B&rep=1";
  const video=page.video();
  const n1=data.confirm.slots["1"].all;
  const n2=data.confirm.slots["2"].all;
  const f2=data.fresh.slots["2"].all;
  const init=data.initial.slots["1"].all;
  const final1=data.isolation.slots["1"].all;
  const rate=g=>g.saved_pct.toFixed(2)+"%";
  const ms=g=>Math.round(g.ms.chat_complete.p95);
  const cues=[];
  try {
    async function openWithCaptions(href,selector) {
      await page.goto(href);
      await page.waitForSelector(selector);
      await page.addStyleTag({content:`
        #cap {position:fixed;bottom:0;left:0;right:0;height:88px;background:#082f29;display:flex;
              align-items:center;padding:0 55px;gap:28px;color:white;z-index:10}
        #cap b {color:#ffcf97;font-size:20px;white-space:nowrap}
        #cap p {font-size:23px;font-weight:500;flex:1;line-height:1.5}
        #cap small {font:16px var(--mono);color:#c9e3da}
        .called {outline:3px solid #e09a40;outline-offset:4px;border-radius:8px}
        html {scroll-behavior:auto}
      `});
      await page.evaluate(()=>{
        const cap=document.createElement("div");
        cap.id="cap";
        cap.innerHTML="<b></b><p></p><small></small>";
        document.body.appendChild(cap);
      });
    }
    await openWithCaptions(url.href,"#totals strong");
    async function cue(label,text,focus,where,hold=4100) {
      const id=String(cues.length+1).padStart(2,"0");
      await page.evaluate(({label,text,focus,where,id})=>{
        const one=s=>document.querySelector(s);
        one("#cap b").textContent=label;
        one("#cap p").textContent=text;
        one("#cap small").textContent=id+" / 20";
        document.querySelectorAll(".called").forEach(x=>x.classList.remove("called"));
        if(focus)document.querySelectorAll(focus).forEach(el=>el.classList.add("called"));
        if(where)window.scrollTo(0,window.scrollY+one(where).getBoundingClientRect().top-40);
        else window.scrollTo(0,0);
        if(one("#cap p").clientHeight>83)throw Error("long caption");
      },{label,text,focus,where,id});
      const start=cues.length ? Math.round(performance.now()-started) : 0;
      cues.push({id,label,text,hold,start});
      await page.waitForTimeout(hold);
    }
    async function click(selector) {
      await page.locator(selector).click();
      await page.mouse.move(5,5);
    }
    async function choose(id,val) {
      await page.locator("#"+id).selectOption(String(val));
    }
    await cue("ReCue","在 Mac 上用本地 Qwen3-4B 处理合成信号。这里回看真实推理记录，先看单并发。");
    await cue("逐条对照","初筛和复核一共省下 "+rate(n1.guarded)+" 的 Token。应报 "+n1.guarded.required+" 项，逐条命中 "+
              n1.direct.hit+" 项，新方案命中 "+n1.guarded.hit+" 项。","#totals",null,4900);
    await click('[data-n="2"]');
    await cue("双并发","总 Token 节省 "+rate(n2.guarded)+"。短答完成 P95 从 "+ms(n2.direct)+" 变为 "+ms(n2.guarded)+
              " 毫秒。请同时核对误扰和漏报。","#performance .focus","#performance",5000);
    await click('[data-n="1"]');
    await choose("against","recue");
    await cue("用户改口","用户只想记录星河的故障，松林的主构建失败仍要报。左侧是原合批，右侧加了单条初筛和复核。",
              "#instruction","#sample",5200);
    await click('#trace summary');
    await cue("复核要排队","同一时间刻度下，每条横线都对应一次实际请求。橙红色是把多行里选出的候选单独问一遍。",
              "#receipt","#trace",5100);
    await click('#trace summary');
    await cue("真的少打扰了吗","三次复核共花 284 个 Token。B145、B813 都不是主线故障。B263 仍然要报。",
              '[data-arm="guarded"] .checks',"#comparison",5200);
    await choose("scene",5);
    await choose("branch","A");
    await cue("漏掉的 B925","原合批认出了主线编译故障。单问却返回了 0，这条真提醒也被挡住。逐条基线同样漏了它。",
              '[data-arm="guarded"] li.issue',"#comparison",5300);
    await openWithCaptions(new URL("context.html",url).href,"#panes article");
    await cue("交换两行","单独做位置对照。把书架同步排到另一条主线故障后面，模型从只选第 2 行变为两条都选。",
              "#panes",null,5800);
    await click('[data-example="fresh-t15"]');
    await cue("也可能误选","这次改动还没合进主线。它排在第二行时却被选中了。两轮相同提示的原答全部一致。",
              "#panes",null,5300);
    await openWithCaptions(url.href,"#totals strong");
    await click('[data-study="fresh"]');
    const lost=data.fresh.changes["1"].all.lost;
    await cue("换文案再测","沿用原来的筛选条件。这次相对逐条有 "+lost+" 项新增漏报。挽回别的事项不能抵消这笔损失。",
              "#changes",null,5100);
    if(lost)await click("#newmiss");
    else await click("#problem");
    await cue("读一条原文","比较同一事项的模型原答与初筛记录。跳过一条消息后，后续复核就再也看不到它。",
              '[data-arm="guarded"] li.issue',"#comparison",5100);
    await click('[data-n="2"]');
    const x=data.fresh.probe;
    await click("#probe > summary");
    await cue("放宽筛选","看过漏报以后，另跑一次对照。双并发下，改筛工程话题比筛故障词挽回 "+
              x.changes["2"].gained+" 项，较逐条省 "+rate(x.slots["2"].topic)+"。","#probe-stats .focus","#probe",5400);
    await click("#probe > summary");
    await cue("换文案 · 双槽","总 Token 节省 "+rate(f2.guarded)+"，短答完成 P95 为 "+ms(f2.guarded)+
              " 毫秒。按时提醒 "+f2.guarded.hit+" / "+f2.guarded.required+"。","#totals",null,4800);
    await click('[data-n="1"]');
    await cue("连续一分钟","每秒 20 条办公消息，没有重投。单并发省 72.62%，积压峰值从 149 降到 4，挽回 10 次超时。",
              "#pressure","#stress",4900);
    await click("#minute > summary");
    const end=data.pressure.minute["1"]["1"][11];
    if(end.job!=="B2197" || end.direct.status!=="late" || end.guarded.status!=="hit")
      throw Error("the closing alert example needs review");
    await cue("首轮最后 5 秒","逐条答完短问用了 "+Math.round(end.direct.complete)+" 毫秒，B2197 却等到 "+
              (end.direct.elapsed/1000).toFixed(2)+" 秒才判对。初筛加复核在 "+Math.round(end.guarded.elapsed)+
              " 毫秒时发出提醒。","#minute-case","#minute",5500);
    await click("#minute > summary");
    await click('[data-study="initial"]');
    await choose("scene",data.initial.cases.indexOf("notify"));
    await choose("branch","B");
    await cue("为什么要改合批","初版单并发省了 "+rate(init.recue)+"。六个标签的数量正确，模型却把第 2 行故障报到了第 4 行。",
              '[data-arm="recue"] .alert-list',"#comparison",5100);
    await click('[data-study="isolation"]');
    await cue("候选逐个问","另一批文案上，候选集合相同。分开问省 "+rate(final1.isolated)+"，合问省 "+rate(final1.pooled)+"，两者都没有误扰。","#chart .focus","#bars",4800);
    await click('[data-study="confirm"]');
    await click('[data-p="quiet"]');
    await cue("负载会改变结论","稀疏组只有 12 条外部信号。聊天和改口开销仍然存在，八成目标会更难。",'[data-p="quiet"]');
    await click('[data-p="repeat"]');
    await cue("重投很多时","60 条信号里有 48 条重投。只用这一组估计全天节省率会误导。",'[data-p="repeat"]');
    await click('[data-p="all"]');
    await cue("复算与试用","用仓库里的原始记录离线复算，或在本机执行 recue-live example。语音接入和真人打扰偏好仍待验证。",
              ".info",".info",5600);
    if(cues.length!==20)throw Error("wrong chapter count");
  } finally {
    await context.close();
    await browser.close();
  }
  copyFileSync(await video.path(),join(dir,"source.webm"));
  writeFileSync(join(dir,"cues.json"),JSON.stringify(cues,null,2));
  const metadata=[";FFMETADATA1","title=ReCue · 本机实测回放"];
  cues.forEach(({id,label,start,hold},i)=>{
    const end=cues[i+1]?.start ?? start+hold-200;
    if (/[=;#\\]/.test(label) || end<=start) throw Error("unexpected chapter title or duration");
    metadata.push("[CHAPTER]","TIMEBASE=1/1000","START="+start,"END="+end,"title="+id+" · "+label);
  });
  writeFileSync(join(dir,"chapters.ffmeta"),metadata.join("\n")+"\n");
})().catch(e=>{console.error(e);process.exitCode=1});
