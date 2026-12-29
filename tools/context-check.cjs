// Optional. Run from the repository root after exporting context-data.js.
const {chromium}=require("playwright");
const {readFileSync}=require("node:fs");
const {pathToFileURL}=require("node:url");
const {resolve}=require("node:path");
const assert=require("node:assert/strict");
const root=process.argv[2]||pathToFileURL(resolve("docs/context.html")).href;
const url=new URL("context.html",root);
const expected=JSON.parse(readFileSync("docs/context-data.js","utf8").split("const POSITIONS = ")[1].trim().slice(0,-1));
(async()=>{
  const browser=await chromium.launch({headless:true,args:["--disable-gpu"]});
  try{
    for(const width of [1280,768,390,320]){
      const errors=[];
      const page=await browser.newPage({viewport:{width,height:860},locale:"zh-CN"});
      page.on("pageerror",e=>errors.push(e.message));
      page.on("response",r=>{if(!r.ok()&&r.status()!==304)errors.push(r.url());});
      await page.goto(url.href);
      await page.waitForSelector("#panes > article");
      assert.equal(await page.locator("#text").inputValue(),"transfer-t03");
      assert.deepEqual(await page.locator("#panes .bill strong").allTextContents(),["2","1,2"]);
      assert.match(await page.locator("#verdict").innerText(),/翻转/);
      await page.locator("#next").click();
      assert.notEqual(await page.locator("#text").inputValue(),"transfer-t03");
      assert.match(await page.locator("#verdict").innerText(),/翻转/);
      await page.locator('[data-example="fresh-t15"]').click();
      assert.match(await page.locator("#panes article").nth(1).innerText(),/误选/);
      await page.locator('[data-example="transfer-t10"]').click();
      assert.match(await page.locator("#verdict").innerText(),/相同/);
      const link=new URL(url);
      link.search="?text=fresh-t15&pair=NT-PT&round=2";
      await page.goto(link.href);
      await page.waitForSelector("#panes > article");
      assert.equal(await page.locator("#text").inputValue(),"fresh-t15");
      assert.equal(await page.locator("#round").inputValue(),"2");
      assert.equal(await page.locator("#pair").inputValue(),"NT-PT");
      await page.locator("summary").click();
      assert.equal(await page.locator("#every>div").count(),8);
      const result=await page.evaluate(d=>{
        const $=id=>document.getElementById(id);
        const fail=[];
        let count=0;
        for (const n of [0,1]){
          $("round").value=String(n+1);
          for(const both of d.pairs){
            const [a,b]=both;
            $("pair").value=both.join("-");
            for(const [id,x] of Object.entries(d.examples)){
              $("text").value=id;
              $("text").dispatchEvent(new Event("change"));
              count++;
              const err=what=>{if(fail.length<4)fail.push([id,n,a,b,what]);};
              const comparison=x.calls[a][n].selected!==x.calls[b][n].selected;
              if($("verdict").textContent.includes("翻转")!==comparison)err("decision");
              const cards=Array.from($("panes").children);
              if(cards.length!==2)err("cards");
              cards.forEach((pane,i)=>{
                const layout=both[i],call=x.calls[layout][n];
                if(pane.dataset.order!==layout ||
                  pane.querySelector(".bill strong").textContent!==call.raw ||
                  pane.querySelector(".target small").textContent!==(call.selected?"已选":"未选") ||
                  pane.querySelector(".target p").textContent!==x.text ||
                  pane.querySelectorAll(".msg").length!==layout.length ||
                  !!pane.querySelector(".error")!==(call.selected!==x.required))err("displayed request");
              });
              d.orders.forEach((layout,k)=>{
                const call=x.calls[layout][n], fields=$("every").children[k+1].children;
                if(fields[0].textContent!==layout || fields[1].textContent!==call.raw ||
                   +fields[3].textContent!==call.prompt+call.output)err("bill");
              });
              if(count%16===1 && document.documentElement.scrollWidth>innerWidth)err("overflow");
            }
          }
        }
        return {fail,count};
      },expected);
      assert.deepEqual(result,{fail:[],count:720});
      assert.deepEqual(errors,[]);
      console.log(width+"px PASS · 720 layout comparisons, all 1,008 answers, example buttons and deep link");
      await page.close();
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
