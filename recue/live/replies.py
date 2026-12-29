"""Post-hoc inventory of short answers. Does not replace the frozen chat metric."""

import argparse
import gzip
import json
import re
from collections import Counter
from pathlib import Path

from . import cases, confirmation, isolation, pressure, probe, transfer
from .analysis import require

STUDIES = ("local-v1", "transfer-v1", "isolation-v1", "confirm-v1", "fresh-v1",
           "pressure-v1", "chat-probe", "topic-probe")
OUTPUT = Path("notes/replies.md")


def check_text(question, answer, snapshot):
    """Match entire short numeric, status or clock answers."""
    if question.startswith("现场记录："):
        match = re.fullmatch(r"现场记录：(M\d+) 状态=(\w+)。(.+)", question)
        require(match, "unknown state format")
        snapshot = {match[1]:match[2]}
        question = match[3]
    reply = re.sub(r"\s+", "", answer).replace("：",":")
    if m := re.fullmatch(r"(M\d+) 目前怎么样？请带上编号。", question):
        job = m[1]
        expected = job+" 状态="+snapshot[job]
        return expected, bool(snapshot[job]=="oom" and
                              re.fullmatch(r"(?:1\.)?"+job+r"状态=oom(?:，表示内存不足)?。?",reply))
    if m := re.fullmatch(r"今天要跑 (\d+) 组实验，每组 (\d+) 次，不算预热，总共多少次？",question):
        a, b = m[1], m[2]
        correct = str(int(a)*int(b))
        expression = rf"(?:1\.)?(?:{a}组?×{b}次?=)?{correct}次?。?(?:答案:{correct}。?)?"
        return correct+" 次", bool(re.fullmatch(expression,reply))
    m = re.fullmatch(r"实验 (\d+):(\d+) 启动，运行 (\d+) 分钟。几点结束？按 HH:MM 回答。",question)
    require(m, "unrecognized short question")
    minutes = int(m[1])*60+int(m[2])+int(m[3])
    expected = f"{minutes//60%24:02d}:{minutes%60:02d}"
    return expected, reply == expected


def collect(root, name, counts):
    directory = root/name
    flows = {}
    if name in STUDIES[:5]:
        study = (cases, transfer, isolation, confirmation.CONFIRM, confirmation.FRESH)[STUDIES.index(name)]
        flows = {study.case_id(i,b):study.build(i,b)[0] for i in range(12) for b in "ABC"}
    elif name == "topic-probe":
        flows = {confirmation.fresh_id(i,b):confirmation.fresh_build(i,b)[0] for i in range(12) for b in "ABC"}
    elif name == "pressure-v1":
        flows["minute"] = pressure.stimulus()[0]
    for block in json.loads((directory/"complete.json").read_text(encoding="utf8"))["blocks"]:
        with gzip.open(directory/(block["key"]+".jsonl.gz"),"rt",encoding="utf8") as f:
            for raw in f:
                row = json.loads(raw)
                stream = (probe.stimulus(row["index"],row["turn"])[0] if name == "chat-probe"
                          else flows[row["scenario"]])
                answers = {c["ids"][0]:c["text"] for c in row["calls"] if c["kind"]=="chat"}
                snapshot, seen = {}, set()
                for event in stream:
                    if event.ref in seen:
                        continue
                    seen.add(event.ref)
                    if event.source == "host":
                        snapshot[event.job] = event.body
                    if event.source == "chat":
                        answer = answers.pop(event.id)
                        expected, ok = check_text(event.body,answer,snapshot)
                        question = event.body.split("。",1)[1] if event.body.startswith("现场记录：") else event.body
                        counts[name, question, expected, answer, ok] += 1
                require(not answers, "stray answer")


def export():
    counts = Counter()
    for name in STUDIES:
        collect(Path("results"),name,counts)
    rows = sorted({k[1:] for k in counts})
    total = sum(counts.values())
    flagged = sum(v for k,v in counts.items() if not k[-1])
    require(total == 3*(624+768+576+864+576+432)+12*12+144, "incomplete chat inventory")
    lines = ["# 聊天短答原文核对", "", "[回到报告](local.md) · [核对代码](../recue/live/replies.py)", "",
             f"合计 {total:,} 次短问，按问题、预期和原答合并为 {len(rows)} 行。"
             f"其中 {flagged} 次未匹配下列完整格式，在表内标记为复核。", "",
             "这是看过初测后追加的核对。原始计分的编号和关键词匹配有可能误收带否定的回答。"
             "这里重新计算乘法和时钟，从输入重建提问时的状态，核对完整编号、等式及最终答案。"
             "只允许表中这类简短格式，允许空格和部分标点变化。未匹配不一定答错。"
             "原始指标不回写，结论限于这些模板。", "",
             "每个数字都是该问答组合出现的次数。复用模板、反复测量以及仅聊天参照也计入。"
             "表中换行用换行标记显示。", "",
             "|问题|预期|模型原答|初测|行号|单问实验|候选复核|换文案|压力|双槽诊断|话题诊断|核对|",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    mismatches = {k: v for k,v in counts.items() if not k[-1]}
    if mismatches == {("pressure-v1", "M117 目前怎么样？请带上编号。", "M117 状态=oom", "M117-状态=oom", False): 36}:
        lines[6:6] = ["本次复核的 36 条均为压力流里的同一个格式差异。"
                      "原答为 `M117-状态=oom`，预期为 `M117 状态=oom`。"
                      "三次提问时，M117 均已发生内存溢出且没有恢复。任务号和状态正确，"
                      "连字符不符合事后整句检查的格式。保留复核标记，不改变原计分。", ""]
    for q, expected, answer, ok in rows:
        values = "|".join(str(counts[name,q,expected,answer,ok]) for name in STUDIES)
        shown = answer.replace("|","&#124;").replace("\n","<br>")
        lines.append(f"|{q}|{expected}|{shown}|{values}|{'一致' if ok else '复核'}|")
    return ("\n".join(lines)+"\n").encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    raw = export()
    if args.check:
        require(raw == OUTPUT.read_bytes(), "answer inventory drift")
        print("PASS: all short replies have a matching entry in the inventory.")
    else:
        OUTPUT.write_bytes(raw)


if __name__ == "__main__":
    main()
