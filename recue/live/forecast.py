"""Check where the original L2 paper estimate diverged from the live L4 queue."""

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path

from . import transfer
from .adapter import SYMPTOM
from .analysis import require
from .comparison import matrix, outcomes, static_estimate
from .runtime import accepts_reply

REPORT = Path("notes/forecast.md")


def cost(c):
    return c["prompt"] + c["output"]


def load(path, n, rep, arm):
    rows = {}
    with gzip.open(path/f"r{rep}-n{n}.jsonl.gz", "rt", encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["arm"] == arm:
                key = row["scenario"]
                require(key not in rows and (row["slots"], row["rep"]) == (n, rep), "unpaired stream")
                rows[key] = row
    require(len(rows) == 36, "missing scenario")
    return rows


def compare(before, direct, live, events, truth):
    for field in ("inputs", "slots", "rep", "scenario"):
        require(before[field] == direct[field] == live[field], "different source: "+field)
    sources = {event.id: event for event in events}
    solo = {c["ids"][0]: c for c in direct["calls"]}
    projected, paid = {}, {}
    blocked = set()
    skip = 0
    for c in before["calls"]:
        first = sources[c["ids"][0]]
        if c["kind"] != "route" or c["retry"] or first.channel != "group":
            continue
        if len(c["ids"]) == 1 and not SYMPTOM.search(first.body):
            skip += cost(c)
            blocked.add(first.id)
        if len(c["kept"]) > 1:
            response = accepts_reply("route", c["text"], len(c["ids"]))
            require(response is not None, "projection undefined for malformed groups")
            for ident, label in zip(c["ids"], response):
                if label == "F":
                    require(ident not in projected, "duplicate estimate")
                    projected[ident] = cost(solo[ident])
                    if solo[ident]["text"] != "F":
                        blocked.add(ident)
    for c in live["calls"]:
        if c.get("confirm"):
            ident, = c["ids"]
            require(ident not in paid and c["request"] == solo[ident]["request"], "changed confirmation")
            paid[ident] = cost(c)
    simulated = dict(before, alerts=[a for a in before["alerts"] if a["incident"] not in blocked])
    a, bad_a = outcomes(simulated, truth)
    b, bad_b = outcomes(live, truth)
    estimated_base = sum(map(cost, before["calls"])) - skip
    measured_total = sum(map(cost, live["calls"]))
    delta = measured_total - estimated_base - sum(projected.values())
    tally = Counter(baseline=sum(map(cost, direct["calls"])), base=estimated_base,
                    actual_base=measured_total-sum(paid.values()), extra=sum(projected.values()),
                    charge=sum(paid.values()), checks=len(projected), actual=len(paid),
                    shared=len(projected.keys() & paid.keys()), delta=delta, absolute=abs(delta),
                    equal_cost=int(delta == 0), equal_outcome=int(a.keys() == b.keys() and bad_a == bad_b))

    def describe(items):
        return "、".join(sources[k].job for k in items) or "无"

    return tally, (before["scenario"], describe(projected), describe(paid),
                   sum(projected.values()), sum(paid.values()), f"{delta:+}")


def render(root):
    logs, caps, changes = [], [], []
    first = static_estimate(root/"transfer-v1")
    for n in (1, 2):
        total = Counter()
        for rep in (1, 2):
            before, direct = (load(root/"transfer-v1", n, rep, arm) for arm in ("recue", "direct"))
            live = load(root/"confirm-v1", n, rep, "guarded")
            d = load(root/"confirm-v1", n, rep, "direct")
            group = Counter()
            for i in range(12):
                for branch in "ABC":
                    key = transfer.case_id(i, branch)
                    counts, row = compare(before[key], direct[key], live[key], *transfer.build(i, branch))
                    require(counts["baseline"] == sum(map(cost, d[key]["calls"])), "different denominator")
                    if (n, rep) == (1, 1) and (counts["delta"] or row[1] != row[2]):
                        changes.append(row)
                    group.update(counts)
            if (n, rep) == (1, 1):
                require(group["base"] == first["before"]-first["saved"] and
                        all(group[k] == first[k] for k in ("baseline", "checks", "extra")), "different projection")
            logs.append((n, rep, group["base"], group["actual_base"], group["checks"], group["actual"],
                         group["shared"], group["extra"], group["charge"], f'{group["delta"]:+}',
                         group["absolute"], group["equal_cost"], group["equal_outcome"]))
            total.update(group)
            for name, item in ([("首轮", group)] if rep == 1 else [("换序", group), ("合计", total)]):
                b, c = item["baseline"], item["actual_base"]+item["charge"]
                caps.append((n, name, b, c, f"{c/b:.4%}", f"{b*1954//10000-c:+}", f"{b//5-c:+}"))
    lines = [
        "# 19.54% 的静态推算，放进真实队列后差在哪里？", "",
        "[主结果](comparison.md) · [总报告](local.md) · [原合批](../results/transfer-v1) · "
        "[新采集](../results/confirm-v1) · [复算代码](../recue/live/forecast.py)", "",
        "第一轮单槽是当时提出方法的依据。其他三段是事后把同一套估算公式套回旧记录的诊断。"
        "四段各有 36 条相同输入的配对。原文案参与过设计，不作独立验证。", "",
        "## 两道成本线", "",
        "初始估算 34,697 / 177,525 约为 19.54485%，显示到两位小数是 19.54%。"
        "原定目标看同流逐条的 20%。下面也单独检验严格的 19.54%。"
        "两列余量均为允许的整数 Token 减去实付，负数为超额。这里只核成本，质量另看主结果。", ""]
    matrix(lines, "并发 轮次 逐条实付 候选实付 用量比 19.54%余量 20%余量", caps)
    lines.extend(["## 逐流对齐", "",
        "估算先从 L2 实付里减去没有命中故障词的普通单条，再为多行中选出的正候选借用旧逐条账单。"
        "实测为 L4 重新推理。下方基础用量包括复核以外的全部费用。"
        "相同候选要求同一场景、同一版输入、相同事件与相同单行请求。"
        "总差是实付减估算。绝对差之和逐流取绝对值后再加，显示有多少差异被抵消。"
        "最后两列为 36 条中账单相等、提醒结果相同的条数。提醒按事项、版本和时限核对，不比较具体时刻。", ""])
    matrix(lines, "并发 轮次 估计基础 实付基础 估计复核数 实际复核数 相同候选 估计复核费 实付复核费 总差 绝对差之和 同费 同提醒", logs)
    lines.extend(["## 单槽首轮哪些流发生了变化？", "",
        "列出总价或复核列表有变化的流。复核费为本流全部复核请求的输入和输出 Token。"
        "任务号仅在该流内比较。", ""])
    matrix(lines, "场景 预估复核列表 实测复核列表 估计复核费 实付复核费 总差", changes)
    lines.extend(["估算沿用旧批次、旧回复和旧通知时间，不能检验真实排队、响应延时或过期。"
                  "只有实测发起了新的单条请求。其他时段或其他消息的提醒结果未必相同。", ""])
    return "\n".join(lines).encode("utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    data = render(Path("results"))
    if cli.parse_args().check:
        require(REPORT.read_bytes() == data, "stale forecast comparison")
    else:
        REPORT.write_bytes(data)
    print("PASS: 144 paired L2 projections and L4 runs, including the first 36 used in design.")


if __name__ == "__main__":
    main()
