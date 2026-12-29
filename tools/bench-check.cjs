// Optional Playwright test. Run at the repository root. No model or credentials required.
const { chromium } = require("playwright");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const base = process.argv[2] || pathToFileURL(resolve("docs/bench.html")).href;
const url = new URL("bench.html",base);
const fixture = JSON.parse(readFileSync("docs/metrics.js","utf8").split("const BENCH = ")[1].trim().slice(0,-1));

async function check(page, width) {
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("response", res => {if (!res.ok() && res.status()!==304) errors.push(res.url());});
  await page.goto(url.href);
  await page.waitForSelector("#comparison article");
  const checks = await page.evaluate(data=>{
    const bad=[];
    const test=(value, expected, text)=>{if (value!==expected) bad.push([text,value,expected]);};
    const select=(attr,value)=>document.querySelector('[data-'+attr+'="'+value+'"]').click();
    const choose=(id,val)=>{
      const input = document.getElementById(id);
      input.value=val;
      input.dispatchEvent(new Event("change"));
    };
    let combos=0, pairs=0, extra=0;
    test(document.querySelector('[data-study][aria-pressed="true"]').dataset.study,"confirm","default");
    document.getElementById("read-fresh").click();
    test(document.querySelector('[data-study][aria-pressed="true"]').dataset.study,"fresh","sensitivity link");
    for (const [study,row] of Object.entries(data)) {
      if (study==="pressure") continue;
      select("study",study);
      for (const [n,groups] of Object.entries(row.slots)) {
        select("n",n);
        for (const [key,arms] of Object.entries(groups)) {
          select("p",key); combos++;
          const g=arms[row.candidate];
          const prefix=[study,n,key].join(" ");
          test(document.querySelector("#totals strong").textContent, Math.abs(g.saved_pct).toFixed(2)+"%",prefix+" saving");
          test(document.querySelector("#totals div:nth-child(3) small").textContent,
               g.false+" 次误扰 / "+g.visible+" 次提醒",prefix+" false");
          test(document.querySelector("#totals div:nth-child(4) small").textContent,
               g.hit+" 次命中 / "+g.required+" 次应报",prefix+" recall");
          test(document.querySelectorAll(".data-row").length,Object.keys(arms).filter(k=>k!=="alone").length,prefix+" methods");
          test(document.getElementById("scene").options.length,key==="all"?12:3,prefix+" choices");
          test(document.documentElement.scrollWidth,innerWidth,prefix+" overflow");
          test(document.querySelector("#option").hidden,["initial","transfer"].includes(study),prefix+" compare choices");
          for (const [k,details] of Object.entries(row.examples[[n,row.cases.findIndex((x,i)=>key==="all"||["quiet","burst","repeat","rush"][i%4]===key),"A",1].join("-")])) {
            test(details.trace.length,details.calls,prefix+" "+k+" count");
            test(details.trace.reduce((sum,x)=>sum+x[4]+x[5],0),details.tokens,prefix+" "+k+" charged");
          }
          test(document.getElementById("sensitivity").hidden,!(row.changes && key==="all"),prefix+" omit repeat");
          if (row.changes && key==="all") {
            const d=groups.all.direct.tokens-groups.repeat.direct.tokens;
            const c=groups.all.guarded.tokens-groups.repeat.guarded.tokens;
            test(document.getElementById("omit-repeat").innerText.includes((100-100*c/d).toFixed(2)+"%"),true,prefix+" no repeat");
            test(document.getElementById("read-fresh").hidden,study==="fresh",prefix+" check fresh");
          }
          if (row.changes) {
            const change=row.changes[n][key];
            test(document.getElementById("newmiss").hidden,!change.lost,prefix+" paired miss warning");
            test(document.getElementById("paired").innerText.includes("新增漏报 "+change.lost+"，"),true,prefix+" paired losses");
            if (change.lost) {
              document.getElementById("newmiss").click();
              const got=[n,document.getElementById("scene").value, document.getElementById("branch").value,document.getElementById("rep").value].join("-");
              const s=row.examples[got];
              test(s.direct.alerts.some(a=>a.status==="hit"&&!s.guarded.alerts.some(b=>a.job===b.job&&b.status==="hit")),true,prefix+" paired miss example");
            }
          }
          for (const [i,method] of ["direct","recue","guarded"].entries()){
            const stress=data.pressure[n][method];
            const cells=document.querySelectorAll("#pressure .values")[i+1].querySelectorAll("span");
            const scalar=idx=>cells[idx].lastChild.textContent.replaceAll(",","");
            test(scalar(0),String(stress.tokens),prefix+" pressure tokens");
            test(scalar(1),String(stress.queue_peak.max),prefix+" pressure peak");
            test(scalar(6),stress.hit+" / "+stress.required,prefix+" pressure alerts");
          }
        }
        select("p","all");
        for (let i=0;i<row.cases.length;i++) {
          choose("scene",i);
          for (const b of ["A","B","C"]) {
            choose("branch",b);
            for (const r of [1,2]) {
              choose("rep",r); pairs++;
              const id=[n,i,b,r].join("-");
              const sample=row.examples[id];
              for (const arm of ["direct",row.candidate]) {
                const root=document.querySelector('[data-arm="'+arm+'"]');
                const item=sample[arm];
                test(root.querySelector(".method span").textContent.replaceAll(",",""),
                     item.tokens+" Token · "+item.calls+" 次调用",study+id+" charges");
                test(root.querySelectorAll("li").length,item.alerts.length,id+" alerts");
                test(root.querySelectorAll(".answer").length,3,id+" chat");
                test(root.querySelectorAll("li.issue").length,item.alerts.filter(x=>x.status!=="hit").length,id+" mistakes");
              }
              if (row.changes) {
                const checks=document.querySelectorAll('[data-arm="guarded"] .checks div');
                test(checks.length,sample.guarded.checks.length,id+" actual checks");
                checks.forEach((check,i)=>test(check.textContent.includes(sample.guarded.checks[i].job),true,id+" check source"));
              }
              if (study==="isolation" || row.changes) {
                for(const key of Object.keys(sample).filter(k=>k!=="direct" && k!==row.candidate)) {
                  choose("against",key);
                  extra++;
                  const head=document.querySelector("#comparison article");
                  test(head.dataset.arm,key,id+" change comparator");
                  test(head.querySelector(".method span").textContent.replaceAll(",",""),
                    sample[key].tokens+" Token · "+sample[key].calls+" 次调用",id+" alternative charge");
                  test(head.querySelectorAll("li.issue").length,
                    sample[key].alerts.filter(x=>x.status!=="hit").length,id+" alternative mistakes");
                }
                choose("against","direct");
              }
              test(document.getElementById("instruction").textContent,"用户说「"+sample.direct.edit+"」",id+" edit");
            }
          }
        }
      }
    }
    return {bad:bad.slice(0,6),combos,pairs,extra};
  }, fixture);
  assert.deepEqual(checks, {bad:[],combos:50,pairs:720,extra:1152});
  const trial = new URL(url);
  trial.search = "?study=fresh&slots=1&case=harbor&branch=B&rep=1&probe=1";
  trial.hash = "probe";
  await page.goto(trial.href);
  await page.waitForSelector("#probe-example article");
  assert.ok(await page.locator("#probe").evaluate(el=>el.open && !el.hidden));
  const reviewed=await page.evaluate(probe=>{
    const failures=[];
    function change(id,v) {
      const el=document.getElementById(id);
      el.value=v; el.dispatchEvent(new Event("change"));
    }
    for(const [id,sample] of Object.entries(probe.examples)) {
      const [n,i,b,r]=id.split("-");
      document.querySelector('[data-n="'+n+'"]').click();
      change("scene",i);change("branch",b);change("rep",r);
      for(const key of ["guarded","topic"]){
        const el=document.querySelector('#probe-example [data-arm="'+key+'"]'), v=sample[key];
        if(el.querySelector(".method span").textContent.replaceAll(",","")!==v.tokens+" Token · "+v.calls+" 次调用" ||
            el.querySelectorAll("li.issue").length!==v.alerts.filter(x=>x.status!=="hit").length ||
            el.querySelectorAll(".checks div").length!==v.checks.length) failures.push([id,key]);
      }
      if(!document.getElementById("probe-delta").innerText.includes("挽回 "+probe.changes[n].gained+" 项"))failures.push(id);
    }
    return [Object.keys(probe.examples).length,failures.slice(0,3),document.documentElement.scrollWidth];
  },fixture.fresh.probe);
  assert.deepEqual(reviewed,[144,[],width]);
  await page.locator('[data-study="confirm"]').click();
  assert.equal(await page.locator("#probe").isVisible(),false);
  const hit = Object.entries(fixture.confirm.examples).find(([key,pair])=>
      key.startsWith("2-") && pair.guarded.checks.length);
  assert.ok(hit,"no example of real two-slot confirmation");
  const [[n,i,b,r],sample] = [hit[0].split("-"),hit[1]];
  const trace = new URL(url);
  trace.search = new URLSearchParams({study:"confirm",slots:n,case:fixture.confirm.cases[+i],
                                      branch:b,rep:r,trace:"1",against:"recue"});
  trace.hash="trace";
  await page.goto(trace.href);
  await page.waitForSelector('#tracks [aria-pressed="true"]');
  assert.equal(await page.locator('#tracks .request').count(),sample.recue.calls+sample.guarded.calls);
  assert.equal(await page.locator('#tracks .track').count(),4);
  assert.equal(await page.locator('#tracks .request.check').count(),sample.guarded.checks.length);
  assert.equal(await page.locator('#comparison article').first().getAttribute("data-arm"),"recue");
  const line = await page.locator('#receipt').innerText();
  assert.ok(line.includes("复核") && line.includes(sample.guarded.checks[0].job));
  await page.locator('#nextcall').click();
  assert.notEqual(line,await page.locator('#receipt').innerText());
  await page.locator('#prevcall').click();
  assert.equal(line,await page.locator('#receipt').innerText());
  await page.locator('#tracks [aria-pressed="true"]').press("ArrowRight");
  assert.notEqual(line,await page.locator('#receipt').innerText());
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  const minute=new URL(url);
  minute.search="?study=confirm&slots=1&window=12&round=1";
  minute.hash="minute";
  await page.goto(minute.href);
  await page.waitForSelector('#minute-case [data-minute-method="direct"]');
  assert.match(await page.locator("#minute-case").innerText(),/B2197/);
  assert.equal(await page.locator("#windows .recovered").count(),5);
  await page.locator('#windows [aria-pressed="true"]').press("ArrowLeft");
  assert.match(await page.locator("#minute-case").innerText(),/B2070/);
  await page.locator('#windows [aria-pressed="true"]').press("End");
  assert.match(await page.locator("#minute-case").innerText(),/B2197/);
  const windows=await page.evaluate(minuteData=>{
    let counter=0;
    const errors=[];
    for(const [n, measurements] of Object.entries(minuteData)){
      for(const [r, windows] of Object.entries(measurements)){
        for(const [key,value] of [["minute-slots",n],["minute-round",r]]){
          const element=document.getElementById(key);
          element.value=value; element.dispatchEvent(new Event("change"));
        }
        windows.forEach((w,i)=>{
          document.querySelector('[data-window="'+i+'"]').click();
          const selected=document.getElementById("minute-case");
          if(!selected.innerText.includes(w.job) || !selected.innerText.includes(w.question) ||
             !selected.innerText.includes(w.body) || !document.querySelector('[data-n="'+n+'"][aria-pressed="true"]'))errors.push(w.job);
          for(const k of ["direct","guarded"]){
            const section=selected.querySelector('[data-minute-method="'+k+'"]');
            const raw=section.innerText.replaceAll(",","");
            const g=w[k];
            const status={hit:"按时提醒",late:"判对但已超时",miss:"未发出"};
            if(section.querySelector(".plain").textContent!==g.answer || !raw.includes(status[g.status]) ||
               ![g.first,g.complete,g.wait,g.elapsed].filter(x=>x!==null && x>=1)
                 .every(x=>raw.includes(String(+x.toFixed(1))+" ms"))) errors.push([w.job,k]);
          }
          counter++;
        });
      }
    }
    return [counter,errors.slice(0,3),document.documentElement.scrollWidth];
  },fixture.pressure.minute);
  assert.deepEqual(windows,[48,[],width]);
  if(url.protocol!=="file:"){
    await page.reload();
    assert.equal(await page.locator("#minute-round").inputValue(),"2");
    assert.equal(await page.locator("#minute-slots").inputValue(),"2");
    assert.match(await page.locator("#minute-case").innerText(),/B2197/);
  }
  const example = new URL(url);
  example.search = "?study=initial&slots=1&profile=rush&case=notify&branch=B&rep=1";
  example.hash = "sample";
  await page.goto(example.href);
  await page.waitForSelector('[data-arm="recue"] li.issue');
  assert.match(await page.locator('[data-arm="recue"]').innerText(),/B586/);
  assert.match(await page.locator('[data-arm="recue"]').innerText(),/B825/);
  await page.locator('[data-arm="recue"] summary').click();
  await page.locator('[data-arm="recue"] .answer').first().waitFor({state:"visible"});
  await page.locator("#problem").click();
  assert.ok(await page.locator("#comparison li.issue").count());
  if (url.protocol!=="file:") {
    const state=await page.locator("#instruction").innerText();
    await page.reload();
    assert.equal(await page.locator("#instruction").innerText(),state);
  }
  assert.deepEqual(errors,[]);
  console.log(width+"px PASS · 50 metric views, 720 pairs, 1152 alternatives, 144 gate diagnostics, 48 pressure pairs, issue example and controls");
}

(async()=>{
  const browser=await chromium.launch({headless:true,args:["--disable-gpu"]});
  try {
    for (const width of [1280,768,390,320]) {
      const page=await browser.newPage({viewport:{width,height:860},locale:"zh-CN"});
      await check(page,width);
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(e=>{console.error(e); process.exitCode=1;});
