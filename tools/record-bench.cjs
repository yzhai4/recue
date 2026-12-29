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
  const url=pathToFileURL(resolve("docs/bench.html"));
  url.search="?study=initial&slots=1&case=notify&branch=B&rep=1";
  const video=page.video();
  const n1=data.transfer.slots["1"].all;
  const n2=data.transfer.slots["2"].all;
  const init=data.initial.slots["1"].all;
  const rate=g=>g.saved_pct.toFixed(2)+"%";
  const ms=g=>Math.round(g.ms.chat_ttft.p95);
  const cues=[];
  try {
    await page.goto(url.href);
    await page.waitForSelector(".alert-list li.issue");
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
    async function cue(label,text,focus,where,hold=4100) {
      const id=String(cues.length+1).padStart(2,"0");
      await page.evaluate(({label,text,focus,where,id})=>{
        const one=s=>document.querySelector(s);
        one("#cap b").textContent=label;
        one("#cap p").textContent=text;
        one("#cap small").textContent=id+" / 11";
        document.querySelectorAll(".called").forEach(x=>x.classList.remove("called"));
        if(focus)document.querySelectorAll(focus).forEach(el=>el.classList.add("called"));
        if(where)window.scrollTo(0,window.scrollY+one(where).getBoundingClientRect().top-40);
        else window.scrollTo(0,0);
        if(one("#cap p").clientHeight>83)throw Error("long caption");
      },{label,text,focus,where,id});
      cues.push({id,label,text,hold});
      await page.waitForTimeout(hold);
    }
    async function click(selector) {
      await page.locator(selector).click();
      await page.mouse.move(5,5);
    }
    await cue("ReCue","在 Mac 上用 Qwen3-4B 回放合成信号。这里展示真实推理记录，含输入、输出与重问。");
    await cue("初测 · 单槽","初版省了 "+rate(init.recue)+" 的总 Token，却有 "+init.recue.false+
      " 次误打扰。逐条处理和合批都要核对漏报。","#totals",null,4400);
    await cue("看一批原答","B586 报告的是主构建失败。逐条推理时，它被正确识别。",'[data-arm="direct"] li:nth-child(2)',"#sample");
    await cue("错报与漏报","合批回答长度正确，失败标签却给了第 4 行 B825。一次漏报，又多了一次打扰。",
              '[data-arm="recue"] .alert-list',"#sample",4900);
    await click('[data-study="transfer"]');
    await cue("换一批文案","改成只返回失败消息的行号。逐条基线也换成相同的问题，另测普通批次初筛。",'[data-study="transfer"]');
    await cue("复验 · 单槽","总 Token 比匹配的逐条基线省 "+rate(n1.recue)+"。首段 P95 从 "+
      ms(n1.direct)+" 变为 "+ms(n1.recue)+" 毫秒。","#totals",null,4500);
    await click('[data-n="2"]');
    await cue("复验 · 双槽","双并发节省 "+rate(n2.recue)+"。首段 P95 从 "+ms(n2.direct)+" 变为 "+
      ms(n2.recue)+" 毫秒。","#totals");
    await cue("速度与质量","对照聊天排队、完整答复和按时送达。提醒延迟只统计命中的事项。",
              "#performance .focus","#performance",4700);
    await click('[data-p="quiet"]');
    await cue("相对稀疏","每条流只有 12 条外部信号，普通聊天和改口的开销仍然存在。",'[data-p="quiet"]');
    await click('[data-p="repeat"]');
    await cue("重复投递","60 条外部信号中有 48 条是重投。这个负载的节省率不能代表总量。",'[data-p="repeat"]');
    await click('[data-p="all"]');
    await cue("离线复算","仓库中可逐次核对两批记录。下一步还要检验原始多模态信号与真人偏好。",
              ".info",".info",4600);
  } finally {
    await context.close();
    await browser.close();
  }
  copyFileSync(await video.path(),join(dir,"source.webm"));
  writeFileSync(join(dir,"cues.json"),JSON.stringify(cues,null,2));
})().catch(e=>{console.error(e);process.exitCode=1});
