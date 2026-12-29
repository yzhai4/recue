"""Read-only accounting bridge from full direct charges to each observed guarded bill."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from . import cases, confirmation, isolation, transfer
from .adapter import SYMPTOM
from .eligibility import TOPIC, relevant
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


def cross_screen(source):
    """Distinct in-scope ordinary messages from the same family, not predictions."""
    items = {}
    for i in range(12):
        events, truth = source.build(i, "A")
        goals = {g["refs"][-1] for g in truth["goals"]}
        for e in events:
            if e.channel == "group" and e.project == "松林" and e.id == e.ref:
                expected = e.ref in goals
                require(items.setdefault(e.body,expected) == expected, "conflicting scope labels")
    def selected(include):
        texts = [text for text in items if include(text)]
        return len(texts), sum(items[text] for text in texts)
    return (len(items), sum(items.values())), tuple(selected(f) for f in (SYMPTOM.search, relevant, TOPIC.search))


def describe_gates(lines):
    lines.extend(["## 同一筛选条件换到另一批文字", "",
        "下面是事后对原文做的静态检查。每批固定取 A 分支首次投递、订阅范围内的普通群消息，按原文去重。"
        "三种改口共用相同的群消息。每格前者为进入候选的不同文字数，后者为其中的真故障数。"
        "进入候选并不保证按时送达。未调用模型、未计算实际费用和延迟。", ""])
    table = []
    for title, source in (("初测", cases), ("原行号与复核", transfer), ("单问", isolation),
                          ("复核换文案", confirmation.FRESH)):
        total, tests = cross_screen(source)
        table.append((title, *(f"{v} / {k}" for v,k in (total, *tests))))
    matrix(lines, "文案 全部/真故障 L4故障词 L3话题且有风险 只看话题", table)
    lines.extend(["L4 用[原故障词](../recue/live/adapter.py)。L3 同时要求[工程话题与风险线索](../recue/live/eligibility.py)，"
                  "其风险词比 L4 更宽。即便 L3 在自己的文案上保留了所有真故障，"
                  "遇到换文案组的“退了”和“就断了”仍会漏掉两种。"
                  "只看话题沿用 L3 已有的 TOPIC，放弃风险词条件。该列只检验可见性，不能据此宣称它能满足成本或提醒目标。"
                  "四批文字都是在明确的主构建任务下准备的，表达省略对象或依赖上下文时仍可能漏筛。", ""])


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
    describe_gates(lines)
    return "\n".join(lines).encode("utf-8")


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
