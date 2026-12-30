/* Record only a clean, isolated Studio. No screenshots of the host desktop. */
'use strict';
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {mkdirSync, renameSync} = require('node:fs');
const {join, resolve} = require('node:path');
const {chromium} = require(process.env.RECUE_PLAYWRIGHT || 'playwright');

const origin = 'http://127.0.0.1:28523';
const size = {width: 1536, height: 960};
const ffmpeg = process.env.FFMPEG || 'ffmpeg';
const directory = resolve(process.argv[2] || 'runs/studio-video');
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function read(path) {
  const r = await fetch(origin + path, {redirect:'error', signal:AbortSignal.timeout(6000)});
  assert.equal(r.status, 200, 'Studio in the isolated workspace must be running');
  return r.json();
}

function addPresentation() {
  const css = document.createElement('style');
  css.textContent = `
    #app{height:calc(100dvh - 88px)}
    #notice{bottom:111px}
    #tourStrip{position:fixed;inset:auto 0 0 0;background:#102f29;color:#f6fbf7;
      height:88px;display:flex;align-items:center;gap:22px;z-index:2147483645;
      padding:0 48px;pointer-events:none;font-size:23px;line-height:1.35}
    #tourStrip b{font-size:19px;white-space:nowrap;color:#9fe4c7;letter-spacing:1px}
    #tourStrip span{font-size:16px;white-space:nowrap;color:#c4e0d5;margin-left:auto}
    #tourStrip i{position:absolute;height:4px;top:0;left:0;
      background:#d6ad5b;transition:width .45s ease}
    #tourPoint{position:fixed;left:410px;top:170px;box-sizing:border-box;width:28px;
      height:28px;z-index:2147483646;border-radius:50%;border:2px solid #c06520;
      background:#ffca7552;transform:translate(-50%,-50%);pointer-events:none;
      box-shadow:0 0 0 2px #fff9;transition:background .15s ease}
    #tourPoint.down{background:#ffaf44d0;box-shadow:0 0 0 10px #ffca7566}
    #detail{max-height:75dvh;bottom:88px}
    .tourFocus{outline:3px solid #bd762c;outline-offset:3px;border-radius:8px}
  `;
  document.head.append(css);
  const strip = document.createElement('div');
  const point = document.createElement('div');
  point.id = 'tourPoint';
  strip.id = 'tourStrip';
  strip.innerHTML = '<i></i><b></b><div></div><span></span>';
  const attach = () => (document.querySelector('#detail[open]') || document.body).append(strip, point);
  new MutationObserver(attach).observe(document.querySelector('#detail'), {attributes:true, attributeFilter:['open']});
  attach();
  document.addEventListener('mousemove', e => {
    point.style.left=e.clientX+'px';
    point.style.top=e.clientY+'px';
  }, true);
  document.addEventListener('mousedown', () => point.classList.add('down'), true);
  document.addEventListener('mouseup', () => point.classList.remove('down'), true);
}

async function capture(page) {
  const failures = [];
  page.on('pageerror', e => failures.push(e.message));
  const at = Date.now();
  page.setDefaultTimeout(28000);
  await page.goto(origin + '/', {waitUntil:'domcontentloaded'});
  await page.locator('#voiceSample:enabled').waitFor();
  await page.evaluate(addPresentation);
  let step = 0;
  const cue = async (label, text, selector) => {
    console.log(Math.round((Date.now()-at)/100)/10, ++step, label);
    await page.evaluate(({step,label,text,selector}) => {
      const bar=document.querySelector('#tourStrip');
      bar.querySelector('b').textContent=label;
      bar.querySelector('div').textContent=text;
      bar.querySelector('span').textContent='ReCue  1.0   ·   '+String(step).padStart(2,'0')+' / 09';
      bar.querySelector('i').style.width=step*100/9+'%';
      document.querySelectorAll('.tourFocus').forEach(el=>el.classList.remove('tourFocus'));
      if(selector)document.querySelector(selector).classList.add('tourFocus');
      if(bar.querySelector('div').clientHeight>73)throw Error('caption exceeds strip');
    },{step,label,text,selector});
  };
  let x=410,y=170;
  async function click(selector) {
    const loc = typeof selector === 'string' ? page.locator(selector) : selector;
    await loc.waitFor({state:'visible'});
    await loc.scrollIntoViewIfNeeded();
    const box=await loc.boundingBox();
    const endX=box.x+box.width*.53, endY=box.y+box.height*.51;
    for (let i=1; i<=13; i++) {
      const t=(1-Math.cos(Math.PI*i/13))/2;
      await page.mouse.move(x+(endX-x)*t, y+(endY-y)*t);
      await pause(16);
    }
    x=endX; y=endY;
    await loc.click({delay:170});
  }
  async function type(text) {
    await click('#chatText');
    for (const c of text) {
      await page.keyboard.insertText(c);
      await pause(54);
    }
    await pause(450);
    await click('#chatSend');
  }

  await cue('默认规则','先看默认偏好。主线发布受阻要立即提醒，会议改期留到稍后汇总。','.policy');
  await pause(4100);
  await cue('第一次投递','投递一段模拟麦克风录音。工作台核对 WAV 并读取配套转写。','#voiceSample');
  await pause(820);
  await click('#voiceSample');
  await page.locator('#events .tag.digest').first().waitFor();
  await pause(2600);
  await cue('延后汇总','右侧先记录了改期消息。现在点「立即汇总」，提早查看这批内容。','#digest');
  await pause(810);
  await click('#digest');
  await page.locator('#messages .message.digest').first().waitFor();
  await pause(3190);
  await cue('对话改规则','在同一个对话里追加关注事项，观察上方的规则版本。','#chatText');
  await type('以后也提醒我会议改期');
  await page.waitForFunction(() => document.querySelector('#version').textContent==='v2');
  await pause(3120);
  await cue('第二次投递','再次投递相同的语音样本，检查新规则下的提醒。','#voiceSample');
  await pause(700);
  await click('#voiceSample');
  const voice = page.locator('#messages .message.alert').filter({hasText:'语音'}).first();
  await voice.waitFor();
  await pause(2500);
  await cue('查看依据','打开提醒，核对信号来源、转写、规则版本和本次实际用量。');
  await click(voice.locator('.link'));
  await page.locator('#detail[open]').waitFor();
  await pause(4300);
  await click('#detail form button');

  await cue('多源回放','开始多源混合回放。消息和模拟系统采样陆续到达，同时在左侧提问。','#play');
  await page.selectOption('#scenario','mixed');
  await pause(880);
  await click('#play');
  await page.locator('#pause:visible').waitFor();
  await type('下午三点评审提前半小时，改到几点？只回答 HH:MM。');
  await page.locator('#messages .message.assistant').filter({hasText:/14[:：]30/}).first().waitFor();
  await page.locator('#messages .message.alert').filter({hasText:'A-83'}).first().waitFor();
  await pause(950);
  await click('[data-route="alert"]');
  await page.locator('#release:enabled').waitFor();
  await pause(2190);
  await cue('逐次用量','打开账单，逐次核对对话、规则变更和事件处理的输入输出。','#usage');
  await pause(670);
  await click('#usage');
  await page.locator('#detail[open] table td').first().waitFor();
  await pause(4250);
  await click('#detail form button');
  await cue('释放模型','本轮结束。释放模型后，历史和关注规则仍保存在本机。','#release');
  await pause(830);
  await click('#release');
  await page.waitForFunction(() => document.querySelector('#load').textContent==='按需加载');
  await pause(3100);
  assert.deepEqual(failures, []);
  assert.equal(step,9);
}

async function main() {
  assert(process.argv.length<=3 && !/https?:|28520/.test(process.argv[2]||''), 'Only an output directory is accepted');
  const health=await read('/health');
  assert(health.app==='ReCue' && health.ready);
  const init=await read('/api/state');
  assert(init.version===1 && !init.messages.length && !init.events.length && !init.calls.length &&
         !init.playing && !init.busy && init.model.backend==='llama.cpp' && !init.model.loaded,
         'Start an empty local Studio with a new --home on 127.0.0.1:28523');
  execFileSync(ffmpeg,['-version'],{stdio:'ignore'});
  assert.match(execFileSync(ffmpeg,['-hide_banner','-encoders'],{encoding:'utf8'}),/\blibx264\b/);
  mkdirSync(resolve(directory,'..'), {recursive:true});
  mkdirSync(directory,{mode:0o700});
  const browser=await chromium.launch({headless:true,executablePath:process.env.RECUE_CHROMIUM||undefined});
  const context=await browser.newContext({viewport:size, recordVideo:{dir:directory,size},locale:'zh-CN',serviceWorkers:'block'});
  let video;
  try {
    await context.route('**/*', route => {
      const req=route.request(), u=new URL(req.url());
      if(u.origin!==origin || req.redirectedFrom()) return route.abort();
      if(req.method()==='GET' && ['/', '/app.js','/style.css','/api/state','/favicon.ico'].includes(u.pathname))return route.continue();
      if(req.method()==='POST' && u.pathname==='/api/action') {
        const data=req.postDataJSON();
        if(['digest','chat','release'].includes(data.type) ||
           (data.type==='sample' && data.source==='voice') ||
           (data.type==='play' && data.scenario==='mixed'))return route.continue();
      }
      return route.abort();
    });
    const page=await context.newPage();
    video=page.video();
    await capture(page);
    const s=await read('/api/state');
    assert(s.version===2 && s.tokens>0 && !s.missing && !s.model.loaded && !s.busy && !s.playing);
    assert(s.events.every(e=>e.key!=='local-metrics'));
    assert(s.events.some(e=>e.source==='voice' && e.summarized));
    assert(s.events.some(e=>e.source==='voice' && e.route==='alert' && e.version===2));
    const user=s.messages.filter(m=>m.role==='user').at(-1);
    const mixed=s.events.slice(2);
    assert(mixed.length>=3 && user.at>mixed[0].at && user.at<mixed.at(-1).at);
    assert(s.messages.some(m=>m.role==='alert' && m.text.includes('A-83')));
    console.log('Checked',s.events.length,'events,',s.calls.length,'model calls,',s.tokens,'tokens');
  } finally {
    await context.close();
    await browser.close();
  }
  const webm=join(directory,'recue-studio.webm');
  renameSync(await video.path(), webm);
  execFileSync(ffmpeg,['-hide_banner','-loglevel','error','-n','-i',webm,'-an','-c:v','libx264',
    '-pix_fmt','yuv420p','-crf','19','-preset','veryfast','-movflags','+faststart',join(directory,'recue-studio.mp4')]);
  console.log('Saved',directory);
}
main().catch(e=>{console.error(e);process.exitCode=1});
