// Optional integration test. Run from the repository root with Playwright on NODE_PATH.
const { chromium } = require("playwright");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");

const url = process.argv[2] || pathToFileURL(resolve("docs/index.html")).href;
const fixture = JSON.parse(readFileSync("docs/traces.js", "utf8").split("const REPLAYS = ")[1].trim().slice(0, -1));

async function check(page, width) {
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("response", response => {
    if (response.status() >= 400) errors.push(response.status() + " " + response.url());
  });
  await page.goto(url);
  await page.waitForSelector(".receipt");
  await page.locator('[data-branch="C"]').click();
  assert.equal(await page.locator(".receipt").count(), 2);
  await page.locator(".toggle").click();
  await page.locator('[data-branch="A"]').click();
  assert.ok((await page.locator("#insight").innerText()).includes("被拦下"));
  await page.locator("#reset").click();
  await page.locator("#play").click();
  await page.waitForFunction(() => Number(document.getElementById("scrub").value) > 0);
  await page.locator("#play").click();
  await page.locator("#speed").click();
  assert.equal(await page.locator("#speed").innerText(), "4×");
  await page.locator("#inputs summary").click();
  await page.locator("#sources").waitFor();
  await page.locator("#inputs summary").click();

  // Independently compare the rendered receipts at each second with the exported trace.
  const problems = await page.evaluate(({ runs, evidence }) => {
    const bad = [];
    const el = id => document.getElementById(id);
    const select = (field, id) => document.querySelector('[data-'+field+'="'+id+'"]').click();
    const eq = (a,b,info) => {if (JSON.stringify(a) !== JSON.stringify(b)) bad.push([info,a,b]);};
    for (const [label, run] of Object.entries(runs)) {
      const [branch, slots, block, recover] = label.split("-");
      select("branch", branch); select("slots", slots); select("block", block);
      if (el("recover").checked !== Boolean(+recover)) el("recover").click();
      const layers = Array.from(document.querySelectorAll(".lane"));
      const axis = Array.from(layers.shift().querySelectorAll("small"));
      eq(layers.length, +slots, label);
      eq(document.documentElement.scrollWidth, window.innerWidth, label + " overflow");
      eq(el("lanes").scrollWidth, el("lanes").clientWidth, label + " hidden columns");
      for (const [i, layer] of layers.entries()) {
        const actual = [];
        let taken = 0;
        for (const cell of layer.querySelectorAll("span")) {
          const size = parseInt(cell.style.gridColumn.replace("span ", ""), 10) || 1;
          const target = axis[taken]?.getBoundingClientRect();
          const rect = cell.getBoundingClientRect();
          if (!target || Math.abs(rect.x - target.x) > 1) bad.push([label,"wrong cell",taken]);
          if (cell.className) actual.push([cell.className, taken+9, taken+9+size, cell.textContent]);
          taken += size;
        }
        eq(taken, 13, label + " columns");
        const planned = run.spans.filter(s => s.slot === i+1).map(s=>[
          s.kind, s.start, s.end, s.kind === "work" ? "后台" : s.kind === "chat" ? "对话" : s.label]);
        eq(actual, planned, label + " allocation");
      }
      for (let t=0; t<=22; t++) {
        el("scrub").value=t;
        el("scrub").dispatchEvent(new Event("input"));
        const visible = Array.from(document.querySelectorAll(".receipt"), r=>r.dataset.incident);
        eq(visible, run.alerts.filter(r=>r.t<=t).map(r=>r.incident), label + " t="+t);
      }
      eq(document.querySelectorAll(".node.check").length,run.alerts.length,label+" timeline");
      eq(el("status").classList.contains("bad"), Boolean(run.issues.length),label+" grade");
    }
    for (const [i, row] of evidence.rows.entries()) {
      select("world", i);
      const actual = Array.from(document.querySelectorAll("#verdict strong"),n=>n.textContent);
      const expected = [row.coverage,row.decisive,row.truth].map(v=>v===null?"待定":v?"提醒":"静默");
      eq(actual,expected,"truth table "+row.ABCD);
    }
    return bad.slice(0, 10);
  }, fixture);
  assert.deepEqual(problems, []);
  await page.locator("#reset").click();
  const downloaded = page.waitForEvent("download");
  await page.locator("#download").click();
  const output = JSON.parse(readFileSync(await (await downloaded).path(), "utf8"));
  assert.deepEqual(output.events, fixture.events["A-0"]);
  const {required, issues, ...trace} = output.result;
  assert.equal(required,3);
  assert.deepEqual(issues,[]);
  assert.deepEqual(output.result, fixture.runs["A-1-1-0"]);
  assert.equal(trace.alerts.length,3);
  assert.deepEqual(errors, []);
  console.log(width + "px PASS · 32 configurations × 23 ticks, lanes, 16 worlds, controls, JSON");
}

(async () => {
  const browser = await chromium.launch({headless:true});
  try {
    for (const width of [1280, 768, 390, 320]) {
      const page = await browser.newPage({viewport:{width, height:850}, locale:"zh-CN"});
      await check(page, width);
      await page.close();
    }
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode=1;});
