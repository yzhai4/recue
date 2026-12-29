"""One real paired replay for a demo. Never used as part of the archived totals."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from . import confirmation, isolation, transfer
from .confirm_runtime import replay
from .adapter import OfficeClient
from .analysis import assess, require
from .cases import PROFILES, digest
from .intake import validate
from .eligibility import QualifiedClient, channels
from .runtime import replay_live
from .server import Sampler, environment, launch


def select(name, branch, study="isolation"):
    producer, build = {"confirm":(transfer.messages, transfer.build),
                       "fresh":(confirmation.fresh_messages, confirmation.fresh_build),
                       "isolation":(isolation.messages, isolation.build)}[study]
    names = [f["id"] for f in producer()[0]]
    if name not in names:
        raise SystemExit("Choose --case from " + ", ".join(names))
    i = names.index(name)
    return PROFILES[i%4], build(i,branch)


def fraction(num,den):
    return f"{num}/{den} ({num/den:.2%})" if den else "—"


def show(row, events, truth):
    counts, _, mistakes = assess(row, events, truth)
    by_id = {e.id:e for e in events}
    names = {"direct":"逐条推理", "isolated":"ReCue 单问", "recue":"原行号合批", "guarded":"单条初筛＋正候选复核"}
    print(names[row["arm"]],
          f"· {counts['calls']} 次推理 · 输入 {counts['prompt']} + 输出 {counts['output']}"
          f" = {counts['tokens']} Token · 观测到 {counts['peak_server']} 个槽同时忙")
    print("  改口识别", row["mode"], "· 误扰/实发", fraction(counts["false"],counts["visible"]),
          "· 按时/应报", fraction(counts["hit"],counts["required"]))
    if row["arm"] == "guarded":
        print(f"  初筛跳过 {counts['screened_singles']} 条单条群消息，复核 {counts['confirmations']} 次，"
              f"共 {counts['confirmation_tokens']} Token，已计入总量")
    for c in row["calls"]:
        if c.get("confirm"):
            item = by_id[c["ids"][0]]
            print(f"  复核 {item.job} · {item.body} → {c['raw']} · {c['prompt']+c['output']} Token")
        if c["kind"] != "chat":
            continue
        q = by_id[c["ids"][0]]
        first = "—" if c["first"] is None else f"{c['first']-q.t:.0f}"
        print(f"  {q.body} → {' '.join(c['text'].split())}"
              f"  [首段 {first} ms，答完 {c['applied']-q.t:.0f} ms]")
    for x in row["alerts"]:
        print(f"  +{x['t']:.0f} ms  提醒 {x['project']} {x['job']} · {x['claim']}")
    for miss in mistakes:
        if miss["type"] in ("miss","false"):
            what = "漏报" if miss["type"] == "miss" else "误扰"
            print("  !",what,miss["job"],by_id[miss["refs"][-1]].body)
        else:
            print("  !",miss["type"],miss["id"],"未通过短答或改口核对")
    return counts["tokens"]


def run(args):
    name = args.case or {"confirm":"receipt", "fresh":"harbor", "isolation":"willow"}[args.study]
    profile, (events,truth) = select(name,args.branch,args.study)
    arms = ("direct","isolated") if args.study == "isolation" else ("direct","recue","guarded")
    validate(events)
    binary, model = args.server.resolve(), args.model.resolve()
    env = environment(binary,model)
    print("本机实时推理 · 合成输入 ·",env["model"])
    print(args.study,name,profile,"·",len(events)-4,"条外部信号 · 3 次短问 · 1 次改口")
    print("改口原话",next(e.body for e in events if e.source=="edit"),flush=True)
    with TemporaryDirectory(prefix="recue-example-") as d:
        for slots in ([args.slots] if args.slots else [1,2]):
            print(f"\n并发上限 {slots} · 正在预热",flush=True)
            with launch(binary,model,slots,Path(d)/f"n{slots}.log") as client:
                for _ in range(2):
                    answer = client.infer(("简短回答。","八乘七是多少？只写阿拉伯数字。",10),
                                          time.perf_counter_ns())
                    require("56" in answer["text"] and answer["cached"] == 0,"startup probe")
                costs = {}
                for arm in arms:
                    with Sampler(client,slots) as sampler:
                        if args.study == "isolation":
                            adapter = (OfficeClient(client,arm) if arm=="direct"
                                       else QualifiedClient(client,channels(events)))
                            result = replay_live(events,isolation.METHOD[arm],slots,adapter)
                        else:
                            result = replay(events,arm,slots,client)
                    row = dict(arm=arm, inputs=digest([asdict(e) for e in events]),
                               activity=sampler.counts, poll_errors=sampler.errors, **result)
                    require(sampler.errors == 0 and all(c["cached"]==0 for c in row["calls"]
                            if c["finish"]!="local"), "missing usage or server evidence")
                    costs[arm] = show(row,events,truth)
                    print(flush=True)
                diff = (costs["direct"]-costs[arms[-1]])/costs["direct"]
                print("末组相对逐条的 Token 变化", f"{-diff:+.2%} · 不含预热，不能替代全量对照。", flush=True)
