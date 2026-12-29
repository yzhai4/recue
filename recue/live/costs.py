"""Read-only accounting bridge from full direct charges to each observed guarded bill."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from .adapter import SYMPTOM
from .analysis import read_json, require
from .comparison import HEADINGS, PATHS, blocks, matrix
from .runtime import local_action

DEST = Path("notes/costs.md")
EXCLUDED = ("repeat", "scope", "host", "mic_asr", "symptom")
KEPT = ("bot", "group", "chat", "edit")


def classify(events):
    """Mutually exclusive, using the same arrival order as admission, before any decisions."""
    seen = set()
    categories = {}
    for e in events:
        require(e.id not in categories, "duplicate event id")
        act = local_action(e, "recue", e.ref in seen)
        seen.add(e.ref)
        if act == "duplicate":
            k = "repeat"
        elif act == "out_of_scope":
            k = "scope"
        elif e.source == "office" and e.channel == "group" and not SYMPTOM.search(e.body):
            k = "symptom"
        elif e.source == "office":
            k = e.channel
        else:
            k = e.source
        require(k in EXCLUDED + KEPT, "unexpected event class")
        require((act=="model") == (k in KEPT or k=="symptom"), "unexpected local routing")
        categories[e.id] = k
    return categories


def charge(call):
    return call["prompt"] + call["output"]


def slice_bill(rows, events, truth):
    """No inference, fabricated timing or reuse of answers. All tokens come from observed calls."""
    categories = classify(events)
    goals = {g["refs"][-1] for g in truth["goals"]}
    direct = rows["direct"]["calls"]
    totals = Counter()
    require(all(len(c["ids"]) == 1 and not c["retry"] and c["finish"] != "local"
                for c in direct), "direct must ask once per delivery")
    require(Counter(c["ids"][0] for c in direct)==Counter(categories.keys()), "missing direct event")
    for c in direct:
        ident = c["ids"][0]
        k = categories[ident]
        totals[k] += charge(c)
        totals[k+"_calls"] += 1
        if k == "symptom" and ident in goals:
            totals["dropped_goals"] += 1
    totals["direct"] = sum(map(charge, direct))
    totals["retained"] = sum(totals[k] for k in KEPT)
    expected = Counter(x for x,k in categories.items() if k in KEPT)
    for arm in ("guarded", "single"):
        if arm not in rows:
            continue
        first = Counter()
        for c in rows[arm]["calls"]:
            amt = charge(c)
            totals[arm] += amt
            if c.get("confirm"):
                role = "confirm"
            elif c["retry"]:
                role = "retry"
            else:
                role = "first"
                ids = c["ids"]
                if c["kind"] == "route":
                    ids = [ids[pos] for pos in c["kept"]]
                first.update(ids)
            totals[arm+"_"+role] += amt
        require(first == expected, "different first-pass candidates")
    totals["batch_diff"] = totals["retained"] - totals["guarded_first"]
    require(totals["direct"] - sum(totals[k] for k in EXCLUDED) - totals["batch_diff"]
            + totals["guarded_retry"] + totals["guarded_confirm"] == totals["guarded"], "unbalanced bill")
    return totals


def collect(path, study):
    counts = defaultdict(Counter)
    for rows, events, truth, _ in blocks(path, study):
        counts[rows["direct"]["slots"]].update(slice_bill(rows, events, truth))
    s = read_json(path/"summary.json")
    for n, vals in counts.items():
        arms = s["slots"][str(n)]["all"]
        for arm in ("direct","guarded","single"):
            if arm in arms:
                require(arms[arm]["tokens"] == vals[arm], "different total")
        require(vals["guarded_confirm"] == arms["guarded"]["confirmation_tokens"] and
                vals["guarded_retry"] == arms["guarded"]["retry_tokens"], "different extra work")
    return counts


def render(root):
    lines = [
        "# 从逐条原账单到初筛加复核，Token 省在哪一步？", "",
        "[实验设计](confirmation.md) · [按事项核对](comparison.md) · [回到报告](local.md)", "",
        "下表使用真实请求的输入加输出 Token。对逐条原账单**事后分类**，按顺序把每次请求只记一次。"
        "遇到重投就先计入重投，即使它同时不在订阅范围。其余依次检查范围、本机状态与交接句式、普通群故障词。"
        "各栏给出「请求数 / Token」。末列为初筛造成的应报事项损失，未包括模型漏选和未确认。", ""]
    records = []
    for name in PATHS:
        study = name.split("-")[0]
        records.extend((HEADINGS[study], n, t) for n,t in sorted(collect(root/name, study).items()))

    def cell(t,k):
        return f"{t[k+'_calls']:,} / {t[k]:,}"

    matrix(lines, "流量 并发 重投 订阅外 本机状态 交接转写 未命中故障词 初筛丢失应报",
           [(title,n,*(cell(t,k) for k in EXCLUDED),t["dropped_goals"]) for title,n,t in records])
    lines.extend([
        "下面从逐条总额减去上表五栏的 Token，得到保留项在逐条账单上的小计。"
        "逐次核对主候选首遍交给模型的事件集合与这些保留项完全相同。首遍差额是逐条保留项小计减去候选所有首遍真实请求成本，"
        "包含组批、输出和服务波动的共同影响。再加回实付重试和复核，就得到候选总额。", "",
        "只有原文案另跑了「同筛单问」这个真实对照，用相同初筛后逐条推理。其余两组没有运行此法。"
        "**账单拆分不能代替新增实验**，无法推知单独删除某类调用后的分批、等待、答案或质量。", ""])
    matrix(lines,"流量 并发 逐条总额 减去五类 保留项小计 同筛单问实测 首遍差额 重试 复核 候选总额",
           [(title,n,t["direct"],sum(t[k] for k in EXCLUDED),t["retained"],t["single"] or "—",
             t["batch_diff"],t["guarded_retry"],t["guarded_confirm"],t["guarded"]) for title,n,t in records])
    lines.extend(["## 换个角度看重投", "",
        "若只从分母拿掉逐条账单中全部重投的费用，候选仍保留自己的整张实测账单，"
        "节省率会是多少？下表没有去掉任何一条回放，属于静态敏感度分析。"
        "和[去掉整类重投回放再统计](comparison.md)有不同含义。"
        "这里保留了这个负载中的聊天、改口和所有首次投递，调整后分母也没有重新计时。", ""])
    matrix(lines, "流量 并发 原始逐条 去掉重投费用后的分母 候选 原始节省 仅调整分母后节省",
           [(title,n,t["direct"],t["direct"]-t["repeat"],t["guarded"],
             f"{1-t['guarded']/t['direct']:.2%}",f"{1-t['guarded']/(t['direct']-t['repeat']):.2%}")
            for title,n,t in records])
    return ("\n".join(lines)+"\n").encode("utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    data = render(Path("results"))
    if args.check:
        require(DEST.read_bytes() == data, "stale cost report")
    else:
        DEST.write_bytes(data)
    print("PASS: every direct charge classified once. Retained first-pass sets match.")


if __name__ == "__main__":
    main()
