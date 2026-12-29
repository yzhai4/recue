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
    let combos=0, pairs=0;
    for (const [study,row] of Object.entries(data)) {
      select("study",study);
      for (const [n,groups] of Object.entries(row.slots)) {
        select("n",n);
        for (const [key,arms] of Object.entries(groups)) {
          select("p",key); combos++;
          const g=arms.recue;
          const prefix=[study,n,key].join(" ");
          test(document.querySelector("#totals strong").textContent, Math.abs(g.saved_pct).toFixed(2)+"%",prefix+" saving");
          test(document.querySelector("#totals div:nth-child(3) small").textContent,
               g.false+" 次误扰 / "+g.visible+" 次提醒",prefix+" false");
          test(document.querySelector("#totals div:nth-child(4) small").textContent,
               g.hit+" 次命中 / "+g.required+" 次应报",prefix+" recall");
          test(document.querySelectorAll(".data-row").length,Object.keys(arms).length-1,prefix+" methods");
          test(document.getElementById("scene").options.length,key==="all"?12:3,prefix+" choices");
          test(document.documentElement.scrollWidth,innerWidth,prefix+" overflow");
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
              for (const arm of ["direct","recue"]) {
                const root=document.querySelector('[data-arm="'+arm+'"]');
                const item=sample[arm];
                test(root.querySelector(".method span").textContent.replaceAll(",",""),
                     item.tokens+" Token · "+item.calls+" 次调用",study+id+" charges");
                test(root.querySelectorAll("li").length,item.alerts.length,id+" alerts");
                test(root.querySelectorAll(".answer").length,3,id+" chat");
                test(root.querySelectorAll("li.issue").length,item.alerts.filter(x=>x.status!=="hit").length,id+" mistakes");
              }
              test(document.getElementById("instruction").textContent,"用户说「"+sample.direct.edit+"」",id+" edit");
            }
          }
        }
      }
    }
    return {bad:bad.slice(0,6),combos,pairs};
  }, fixture);
  assert.deepEqual(checks, {bad:[],combos:20,pairs:288});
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
  console.log(width+"px PASS · 20 metric views, 288 pairs, issue example and controls");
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
