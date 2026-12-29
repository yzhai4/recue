"""Hold a single message fixed and vary only its neighbors and position. Separate from replay scores."""

import argparse
import gzip
import json
import random
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import confirmation, transfer
from .adapter import INDEX_PROMPT, SYMPTOM, plan
from .analysis import read_json, require
from .cases import Signal, digest
from .client import SEED, prompts, request_hash
from .runner import save
from .server import DEFAULT_MODEL, DEFAULT_SERVER, WEIGHT_HASH, digest_file, environment, flags, launch

WARM = ("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10)
ORDER = ("T","TN","NT","TP","PT","NTP","PTN")
PAIRS = (("TN","NT"),("TP","PT"),("TN","TP"),("NT","PT"),("NTP","PTN"))
FIXED = {"N":"我个人分支构建失败，主线刚跑完是绿的。", "P":"主线构建刚失败，重试仍然报错。"}
TITLES = {"transfer":"原文案","fresh":"新文案"}


def catalog():
    index, goals = {}, set()
    for name,pool in (("transfer",transfer.messages()[0]),("fresh",confirmation.fresh_messages()[0])):
        texts = sorted(x for f in pool for x in [f["other"], *f["noise"]] if SYMPTOM.search(x))
        require(len(texts)==len(set(texts))==36 and not set(texts).intersection(FIXED.values()),"unexpected texts")
        for i,t in enumerate(texts):
            index[name,f"t{i+1:02}"] = t
        goals.update(f["other"] for f in pool)
    return index, goals


def question(body, order):
    text=dict(FIXED,T=body)
    signals=[Signal(0,str(i),str(i),"office",text[k],"松林",f"B{i}","group")
             for i,k in enumerate(order)]
    p=plan("recue",prompts("route",signals))
    require(p.kept==tuple(range(len(signals))),"unexpected screening")
    require(p.prompt==(INDEX_PROMPT,"\n".join(f"{i}. {text[k]}" for i,k in enumerate(order,1)),
                       4+2*len(order)),"unexpected question")
    return p


def schedule(index):
    rows=[(pool,key,order) for pool,key in index for order in ORDER]
    random.Random(SEED).shuffle(rows)
    yield "r1",rows
    yield "r2",rows[::-1]


def settings(index):
    source={**confirmation.FRESH.code_hashes(), "context.py":digest_file(Path(__file__))}
    return dict(study="context",rounds=2,seed=SEED,slots=1,source=source,args=flags(1),
                inputs=digest([(p,k,o,request_hash(question(index[p,k],o).prompt))
                               for block,items in schedule(index) for p,k,o in items]))


def run(args):
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    binary, weights=args.server.resolve(),args.model.resolve()
    index=catalog()[0]
    spec=dict(**settings(index),environment=environment(binary,weights),
              start_utc=datetime.now(timezone.utc).isoformat())
    save(out/"manifest.json",spec)
    blocks=[]
    for block,rows in schedule(index):
        archive=out/(block+".jsonl.gz")
        with launch(binary,weights,1,out/(block+".log")) as client:
            origin=time.perf_counter_ns()
            warm=[client.infer(WARM,origin) for _ in range(2)]
            require(all("56" in c["text"] and c["cached"]==0 for c in warm),"startup")
            with gzip.open(archive,"xt",encoding="utf8") as f:
                for i,(pool,key,order) in enumerate(rows,1):
                    request=question(index[pool,key],order).prompt
                    c=client.infer(request,origin)
                    item=dict(pool=pool,key=key,order=order,slots=1,calls=[c])
                    f.write(json.dumps(item,ensure_ascii=False,separators=(",",":"))+"\n")
                    if i%72==0:
                        print("context",block,i,"/",len(rows),flush=True)
            blocks.append(dict(key=block,warm=warm,runs=len(rows),sha256=digest_file(archive)))
    require(spec["source"]==settings(index)["source"],"source drift")
    save(out/"complete.json",dict(blocks=blocks,runs=sum(b["runs"] for b in blocks),
                                   end_utc=datetime.now(timezone.utc).isoformat()))


def grade(body,order,call):
    q=question(body,order)
    require(call["request"]==request_hash(q.prompt) and call["cached"]==0,"wrong prompt or cache")
    require(call["finish"] in ("stop","length") and call["prompt"]>0 and call["output"]>=0,
            "unbilled request")
    labels=q.labels(call["text"])
    return "?" if labels=="?" else labels[order.index("T")]


def summarize(index,goals,records):
    totals,paired,details={},{},{}
    for pool in TITLES:
        examples={key:text for (p,key),text in index.items() if p==pool}
        details[pool]={key:dict(text=body,required=body in goals,answers={}) for key,body in examples.items()}
        for block in ("r1","r2"):
            label=f"{pool} {block}"
            counts=defaultdict(Counter)
            diffs=defaultdict(Counter)
            for key,body in examples.items():
                values=records[block,pool,key]
                data=details[pool][key]
                data["answers"][block]=values
                for order in ORDER:
                    x=values[order]
                    positive=body in goals
                    counts[order].update(texts=1,required=int(positive),invalid=int(x=="?"),
                                         hit=int(positive and x=="F"),false=int(not positive and x=="F"),
                                         correct=int(x==("F" if positive else "N")))
                for a,b in PAIRS:
                    name=a+"/"+b
                    diffs[name].update(valid=0,flips=0,forward=0,back=0)
                    if "?" not in (values[a],values[b]):
                        diffs[name].update(valid=1,flips=int(values[a]!=values[b]),
                                           forward=int(values[a]=="N" and values[b]=="F"),
                                           back=int(values[a]=="F" and values[b]=="N"))
            totals[label]=counts
            paired[label]=diffs
    return totals,paired,details


def report(path, write=False):
    index,goals=catalog()
    spec,done=read_json(path/"manifest.json"),read_json(path/"complete.json")
    require(all(spec[k]==v for k,v in settings(index).items()), "source or inputs differ")
    env=spec["environment"]
    require(env["weights_sha256"]==WEIGHT_HASH and "build 13797," in env["version"],"model or build")
    require(len(done["blocks"])==2 and done["runs"]==1008,"partial acquisition")
    records=defaultdict(dict)
    raw={}
    charges=Counter()
    for b,(name,rows) in zip(done["blocks"],schedule(index)):
        file=path/(name+".jsonl.gz")
        require(b["key"]==name and b["runs"]==len(rows) and digest_file(file)==b["sha256"],"block")
        require(len(b["warm"])==2 and all("56" in c["text"] and c["cached"]==0 and
                c["request"]==request_hash(WARM) for c in b["warm"]),"warmups")
        last=b["warm"][-1]["end"]
        with gzip.open(file,"rt",encoding="utf8") as f:
            for pool,key,order in rows:
                row=json.loads(f.readline())
                require((row["pool"],row["key"],row["order"],row["slots"])==(pool,key,order,1),"order")
                c,=row["calls"]
                require(last<=c["start"]<=c["end"],"overlap")
                last=c["end"]
                records[name,pool,key][order]=grade(index[pool,key],order,c)
                charges.update(calls=1,prompt=c["prompt"],output=c["output"])
                raw[name,pool,key,order]=c["text"]
            require(not f.read(),"extra request")
    totals,paired,details=summarize(index,goals,records)
    same=sum(raw["r1",p,k,o]==raw["r2",p,k,o] for p,k in index for o in ORDER)
    summary=dict(study="context",runs=done["runs"],environment=env,charges=charges,
                 identical_replies=same,conditions=totals,paired=paired,details=details)
    encoded=(json.dumps(summary,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
    outputs={path/"summary.json":encoded,path/"reading.md":reading(summary)}
    for f,data in outputs.items():
        if write:
            f.write_bytes(data)
        else:
            require(f.read_bytes()==data,"different reconstruction "+f.name)
    print("PASS: 72 texts, 7 layouts, 2 passes.",same,"/ 504 identical raw responses")
    return summary


def reading(summary):
    g=summary["charges"]
    lines=["# 只改上下文后，目标行会翻转吗？","",
           "[方法说明](../../notes/context.md) · [回到主实验](../../notes/local.md) · [逐条答案](summary.json)","",
           "T 是被判定的消息。N 是个人分支失败但主线正常的邻居。P 是主线仍失败的邻居。"
           "固定单并发，只改变目标以外的内容及位置。各轮各库 36 条目标，均已通过故障词初筛。"
           "原文案含 12 条应选目标，新文案含 9 条。这里检查目标行判定，没有执行提醒。","",
           f"共 {g['calls']:,} 次单独调用，输入 {g['prompt']:,}，输出 {g['output']:,} Token。"
           f"两轮完全相同的原答有 {summary['identical_replies']}/504。此项独立计费。","",
           "## 只改变位置或邻居","",
           "每格是判断发生翻转的条数 / 双方都能解析的目标数。前两列固定邻居，对调两条的位置。"
           "随后两列固定目标位置，只换另一条。最后一列固定目标在中间，只交换两旁邻居。","",
           "|文案|轮次|"+"|".join(a+" ↔ "+b for a,b in PAIRS)+"|","|---|---|"+"---:|"*len(PAIRS)]
    for pool,title in TITLES.items():
        for rep in ("r1","r2"):
            q=summary["paired"][pool+" "+rep]
            cells=[f"{q[a+'/'+b]['flips']}/{q[a+'/'+b]['valid']}" for a,b in PAIRS]
            lines.append(f"|{title}|{rep[-1]}|"+"|".join(cells)+"|")
    lines.extend(["","## 每种提示下的目标判断","",
                  "|文案|轮次|提示|正确/全部|选中应选|选中不应选|格式错误|","|---|---|---|---:|---:|---:|---:|"])
    for pool,title in TITLES.items():
        for rep in ("r1","r2"):
            for order in ORDER:
                v=summary["conditions"][pool+" "+rep][order]
                lines.append(f"|{title}|{rep[-1]}|{order}|{v['correct']}/{v['texts']}|{v['hit']}/{v['required']}|"
                             f"{v['false']}/{v['texts']-v['required']}|{v['invalid']}|")
    lines.extend(["","## 逐条查两轮结果","",
        "下表按 T、TN、NT、TP、PT、NTP、PTN 排列。F 为选中，N 为未选中，? 为格式错误。"
        "真值只标 T。这里重用了已有文案，两条特定邻居不足以代表任意聊天上下文。","",
        "|文案|目标|真值|第一轮|换序复测|","|---|---|---|---|---|"])
    for pool,title in TITLES.items():
        for item in summary["details"][pool].values():
            cells=["".join(item["answers"][r][k] for k in ORDER) for r in ("r1","r2")]
            lines.append(f"|{title}|{item['text']}|{'F' if item['required'] else 'N'}|`{cells[0]}`|`{cells[1]}`|")
    return ("\n".join(lines)+"\n").encode()


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="command",required=True)
    acquire=sub.add_parser("run")
    acquire.add_argument("--out",type=Path,required=True)
    acquire.add_argument("--model",type=Path,default=DEFAULT_MODEL)
    acquire.add_argument("--server",type=Path,default=DEFAULT_SERVER)
    audit=sub.add_parser("report")
    audit.add_argument("path",type=Path,nargs="?",default=Path("results/context-v1"))
    audit.add_argument("--write",action="store_true")
    args=cli.parse_args()
    if args.command=="run":
        run(args)
    else:
        report(args.path,args.write)


if __name__=="__main__":
    main()
