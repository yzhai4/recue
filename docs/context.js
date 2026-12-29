"use strict";
(() => {
  const {examples, fixed, orders, same, totals} = POSITIONS;
  const $ = id=>document.getElementById(id);
  const block = (tag,value,cls) => {
    const el=document.createElement(tag);
    if(cls) el.className=cls;
    if(value!=null) el.textContent=value;
    return el;
  };
  const ids=Object.keys(examples).sort((a,b)=>Number(a.startsWith("fresh"))-Number(b.startsWith("fresh")));
  const buttons=[...document.querySelectorAll("[data-example]")];
  const query=new URLSearchParams(location.search);
  for(const id of ids) {
    const x=examples[id];
    $("text").add(new Option(x.title+" "+id.split("-")[1]+" · "+x.text,id));
  }
  const choose=(id,value)=>{
    if(Array.from($(id).options).some(o=>o.value===value)) $(id).value=value;
  };
  $("text").value="transfer-t03";
  choose("text",query.get("text"));
  choose("round",query.get("round"));
  choose("pair",query.get("pair"));

  const label=(x,y)=>y ? x.required?"目标选对":"目标误选":x.required?"目标漏选":"正确排除";
  const read=(item,order)=>item.calls[order][+$("round").value-1];
  const different=(item,a,b)=>read(item,a).selected!==read(item,b).selected;
  const heading={
    "TP-PT":["目标在前","目标在后"], "TN-NT":["目标在前","目标在后"],
    "TN-TP":["后一句是个人分支","后一句是主线故障"],
    "NT-PT":["前一句是个人分支","前一句是主线故障"],
    "NTP-PTN":["个人分支在前","主线故障在前"]
  };
  function card(item,order,name) {
    const call=read(item,order);
    const card=block("article",null,"sheet");
    const head=block("div",null,"result-head");
    head.append(block("h2",name),block("span",label(item,call.selected),call.selected!==item.required?"error":"ok"));
    const body=block("div",null,"body");
    const selected=call.raw.trim().split(/[,，、]/).map(Number);
    Array.from(order).forEach((code,idx)=>{
      const focus=code==="T", n=idx+1;
      const line=block("div",null,"msg"+(focus?" target":""));
      line.append(block("b",n+"."),block("p",focus?item.text:fixed[code]),
        block("small",selected.includes(n)?"已选":"未选"));
      body.append(line);
    });
    const bill=block("div",null,"bill");
    const answer=block("span","模型原答");
    answer.append(block("strong",call.raw));
    bill.append(answer,block("span","输入 "+call.prompt+" ＋ 输出 "+call.output+" Token"));
    card.append(head,body,bill);
    card.dataset.order=order;
    return card;
  }
  function render(){
    const id=$("text").value, pair=$("pair").value, x=examples[id];
    const [a,b]=pair.split("-");
    const titles=heading[pair];
    buttons.forEach(btn=>btn.setAttribute("aria-pressed",String(id===btn.dataset.example && pair==="TP-PT")));
    $("panes").replaceChildren(card(x,a,titles[0]),card(x,b,titles[1]));
    $("verdict").textContent=(x.required?"目标应选":"目标不应选")+" · "+
      (different(x,a,b)?"判断发生翻转":"两次判断相同")+
      (!different(x,a,b)&&read(x,a).selected!==x.required?"，都判错了":"");
    $("single").textContent="单独问这条，原答 "+read(x,"T").raw+"，"+label(x,read(x,"T").selected)+"。";
    const changed=ids.filter(k=>different(examples[k],a,b));
    const left=changed.filter(k=>examples[k].pool==="transfer").length;
    $("counts").textContent="相同对照下，原文案有 "+left+"/36 条目标改变判断，新文案有 "+
      (changed.length-left)+"/36 条。"+(changed.length?"可逐条查看不同结果。":"这一对照中没有翻转。");
    $("next").disabled=changed.length===0 || (changed.length===1 && changed[0]===id);
    $("next").onclick=()=>{
      $("text").value=changed.find(k=>ids.indexOf(k)>ids.indexOf(id)) || changed[0];
      render();
    };
    const table=$("every");
    const header=block("div");
    header.append(...["顺序","原答","目标","总 Token"].map(t=>block("b",t)));
    table.replaceChildren(header);
    for(const order of orders){
      const call=read(x,order);
      const row=block("div",null,[a,b].includes(order)?"used":"");
      row.append(block("code",order),block("span",call.raw),block("span",label(x,call.selected)),
                 block("span",call.prompt+call.output));
      table.append(row);
    }
    const url=new URL(location.href);
    url.search=new URLSearchParams({text:id,pair,round:$("round").value});
    try{history.replaceState({},"",url);}catch(_){ /* Local file history can be disabled. */ }
  }
  buttons.forEach(btn=>btn.addEventListener("click",()=>{
    $("text").value=btn.dataset.example;
    $("pair").value="TP-PT";
    render();
  }));
  ["text","round","pair"].forEach(k=>$(k).addEventListener("change",render));
  $("scope").textContent="72 条目标各测 7 种排列，第二轮反序重测。相同提示的模型原答有 "+same+
    "/504 对完全一致。两轮共用 "+(totals.prompt+totals.output).toLocaleString("zh-CN")+" Token，含输入和输出。";
  render();
})();
