"""Post-hoc checks of wording stability, prompt identity and real candidate confirmations."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import transfer
from .analysis import require
from .comparison import blocks

DEST = Path("notes/neighbors.md")


def first_pass(rows):
    """Use only first-pass, actually submitted ordinary messages with valid row labels."""
    observations = defaultdict(list)
    for row, events in rows:
        index = {e.id:e for e in events}
        for c in row["calls"]:
            if (c["kind"] != "route" or c["retry"] or c.get("confirm")
                    or not c["kept"] or c["text"] == "?" or index[c["ids"][0]].channel != "group"):
                continue
            tested = [index[c["ids"][pos]] for pos in c["kept"]]
            for line, (pos, item) in enumerate(zip(c["kept"], tested),1):
                observations[item.body].append(dict(label=c["text"][pos], raw=c["raw"], line=line,
                    request=c["request"], case=row["scenario"], job=item.job,
                    prompt=[x.body for x in tested]))
    return observations


def counts(observations):
    stats = Counter()
    examples = {}
    for body, facts in sorted(observations.items()):
        if len(facts)<2:
            continue
        stats["repeated"] += 1
        by_prompt = defaultdict(set)
        for f in facts:
            by_prompt[f["request"]].add(f["label"])
        stats["different_prompt"] += len(by_prompt)>1
        stats["same_prompt_flips"] += any(len(x)>1 for x in by_prompt.values())
        if len({f["label"] for f in facts})>1:
            stats["changed"] += 1
            examples[body] = [next(f for f in facts if f["label"]==label) for label in ("F","N")]
    return stats, examples


def collect(root):
    rows, examples, checks = [], {}, []
    catalog = {transfer.case_id(i,b):transfer.build(i,b)[0] for i in range(12) for b in "ABC"}
    for slots,rep in ((1,1),(2,1),(2,2),(1,2)):
        with gzip.open(root/"transfer-v1"/f"r{rep}-n{slots}.jsonl.gz","rt",encoding="utf8") as f:
            data = [json.loads(line) for line in f]
        for arm in ("direct","recue"):
            obs = first_pass((r,catalog[r["scenario"]]) for r in data if r["arm"]==arm)
            c, flips = counts(obs)
            rows.append(("原行号实验",slots,rep,arm,c))
            if (rep,slots,arm)==(1,1,"recue"):
                examples=flips
    for study, title in (("confirm","复核原文案"),("fresh","复核新文案"),("pressure","连续输入")):
        pool = defaultdict(list)
        tally = defaultdict(Counter)
        for data,events,truth,_ in blocks(root/(study+"-v1"),study):
            direct = {c["ids"][0]:c for c in data["direct"]["calls"]}
            index = {x.id:x for x in events}
            required = {g["refs"][-1] for g in truth["goals"]}
            for arm in ("direct","recue","guarded"):
                row = data[arm]
                slot,rep = row["slots"],row["rep"]
                pool[slot,rep,arm].append((row,events))
                if arm!="guarded":
                    continue
                stats = tally[slot]
                for call in row["calls"]:
                    if not call.get("confirm"):
                        continue
                    key = call["ids"][0]
                    old = direct[key]
                    require((old["request"],old["prompt"])==(call["request"],call["prompt"]),"different prompt")
                    truth_needed = index[key].ref in required
                    stats.update(checks=1, different=int(old["raw"]!=call["raw"]),
                                 required=int(truth_needed),
                                 blocked_required=int(truth_needed and call["text"]!="F"),
                                 blocked_noise=int(not truth_needed and call["text"]!="F"),
                                 allowed_noise=int(not truth_needed and call["text"]=="F"))
        for (slot,rep,arm), inputs in sorted(pool.items()):
            rows.append((title,slot,rep,arm,counts(first_pass(inputs))[0]))
        for slot in (1,2):
            checks.append((title,slot,tally[slot]))
    return rows,examples,checks


def export():
    rows, examples, checks = collect(Path("results"))
    lines = ["# 同一句话会被判断成两种结果吗？", "",
        "[回到实测](local.md) · [逐项变化](comparison.md) · [分析程序](../recue/live/neighbors.py)", "",
        "这是一项事后诊断。只看普通群消息第一遍**实际进入模型且能解析**的行，按完整正文分组。"
        "同一句话有时在第一行，有时在后面，旁边的文字和行数也可能改变。"
        "从未进模型的行、格式错误、重试和复核另计。", "",
        "## 同样的正文，不同的判断", "",
        "每行单独计算。分母是同一方法、并发和轮次下至少出现两次的不同正文数。"
        "翻转指既被选中又未被选中。同提示翻转还要求完整请求散列相同。"
        "被初筛挡住的文字可能更容易或更难，不能跨方法直接比较翻转比例。", "",
        "|试验|并发|轮次|方法|重复正文|出现多个提示|判断翻转|其中同提示也翻转|",
        "|---|---:|---:|---|---:|---:|---:|---:|"]
    for title,n,r,k,c in rows:
        lines.append(f"|{title}|{n}|{r}|{k}|{c['repeated']}|{c['different_prompt']}|{c['changed']}|{c['same_prompt_flips']}|")
    lines.extend(["","## 复核时用的同一条提示","",
        "复核与同一投递在逐条参照里的输入散列、提示用量均须一致，分别调用本机模型。"
        "应报候选按预置目标中的原始修订号判断。表中只看第二次判断，尚未执行出口检查。"
        "即使两次单问的答案一样，也有可能一起误判。", "",
        "|试验|并发|真实复核|与逐条原答不同|应报候选数|复核挡住应报|挡住非目标|仍选非目标|",
        "|---|---:|---:|---:|---:|---:|---:|---:|"])
    for title,n,q in checks:
        lines.append(f"|{title}|{n}|{q['checks']}|{q['different']}|{q['required']}|{q['blocked_required']}|{q['blocked_noise']}|{q['allowed_noise']}|")
    lines.extend(["","## 从第一批观察到的翻转查原文","",
        f"取 L2 单并发第一轮原合批，列出全部 {len(examples)} 种发生翻转的正文。"
        "每种取日志中两类判断各自首次出现的位置，加粗当前行。行号按初筛后实际提交的顺序计算。"
        "0 表示没有选中任何行。相邻内容、调度时刻和行号一起变化，不能据此归因给某一个因素。"])
    for i,(text,samples) in enumerate(examples.items(),1):
        lines.extend(["",f"### {i}. {text}",""])
        for s in samples:
            verb = "选中" if s["label"]=="F" else "没选中"
            lines.extend([f"**{verb}** · {s['case']}，{s['job']}。模型返回 `{s['raw']}`。",""])
            for j,body in enumerate(s["prompt"],1):
                lines.append(f"{j}. "+(f"**{body}**" if j==s["line"] else body))
            lines.append("")
    lines.extend(["后续可单独固定正文与时点，只替换邻居或位置。再固定消息、只改变用户订阅规则，"
                  "检验无关变化时判断是否稳定、规则改变时通知是否跟着变化。这里没有运行这两项干预。"])
    return ("\n".join(lines)+"\n").encode()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    args = cli.parse_args()
    raw = export()
    if args.check:
        require(DEST.read_bytes()==raw,"outdated wording diagnostic")
        print("PASS: repeated wording and confirmation diagnostics rebuilt.")
    else:
        DEST.write_bytes(raw)


if __name__ == "__main__":
    main()
