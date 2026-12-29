"""Second study. Keep the frozen L1 acquisition code intact and add an office adapter."""

import gzip
import json
import random
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from functools import lru_cache

from ..scenario import DATA
from . import runner
from .adapter import OfficeClient
from .cases import Signal, PROFILES, build as original_stream, cases, digest
from .client import SEED
from .runtime import BATCH_MS, BATCH_SIZE, replay_live
from .server import Sampler, digest_file, environment, flags, launch

ARMS = ("original", "dense", "direct", "indexed", "recue")
METHOD = {"direct":"direct", "original":"direct", "dense":"recue",
          "indexed":"recue", "recue":"recue", "alone":"alone"}
DATASET = "be856f0eec10b9f40ee7b525ac81b2b338efe0550ab82f84904c75f7e16dfba6"


def code_hashes():
    result = runner.code_hashes()
    for name in ("transfer.py", "adapter.py", "../data/transfer.json"):
        result[name] = digest_file(runner.SOURCE / name)
    return result


@lru_cache(None)
def messages():
    path = DATA/"transfer.json"
    if digest_file(path) != DATASET:
        raise ValueError("expected the preregistered transfer text")
    new = json.loads(path.read_text(encoding="utf-8"))
    table = {}
    for a, b in zip(cases(), new):
        for key in ("urgent", "benign", "other"):
            table[a[key]] = b[key]
        table.update(zip(a["noise"], b["noise"]))
    if not (len(new) == len(cases()) == len({x["id"] for x in new}) == 12
            and len(table) == len(set(table.values())) == 132
            and not set(table).intersection(table.values())
            and all(s and len(s.splitlines()) == 1 for s in table.values())):
        raise ValueError("transfer messages must be one-to-one and disjoint")
    return new, table


def case_id(i, b):
    return messages()[0][i]["id"]+"-"+b


def build(i, b):
    events, truth = original_stream(i, b)
    table = messages()[1]
    return tuple(replace(x, body=table[x.body]) if x.source == "office" else x
                 for x in events), truth


def manifest():
    result = {}
    for i in range(len(cases())):
        for b in "ABC":
            events, truth = build(i, b)
            result[case_id(i, b)] = dict(profile=PROFILES[i % 4],
                                         inputs=digest([asdict(e) for e in events]),
                                         truth=digest(truth), count=len(events))
    return result


def schedule(rounds):
    for rep in range(rounds):
        order = [(i, b) for i in range(len(cases())) for b in "ABC"]
        random.Random(SEED + rep).shuffle(order)
        for slots in ((1, 2) if not rep % 2 else (2, 1)):
            items = []
            for i, b in order:
                k = (i*3+"ABC".index(b)+slots-1) % len(ARMS)
                arms = list(ARMS[k:]+ARMS[:k])
                if rep % 2:
                    arms.reverse()
                if b == "A":
                    arms.insert((i + rep + slots) % (len(ARMS)+1), "alone")
                items.extend((i, b, arm) for arm in arms)
            yield rep, slots, items


def pilot():
    events = list(runner.pilot())
    for j, body in enumerate(("来会议室。", "主构建仍失败，请处理。", "谢谢。", "稍等一下。",
                              "之前的故障已经修复。", "时间定了吗？", "还没。", "明天吧。")):
        key = f"dev{j}"
        events.append(Signal(800+j, key, key, "office", body, "松林", f"B{j+1}", "group"))
    return tuple(sorted(events, key=lambda s:s.t))


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    env = environment(binary, weights)
    spec = dict(study="transfer", environment=env, source=code_hashes(), seed=SEED,
                times="monotonic milliseconds", start_utc=datetime.now(timezone.utc).isoformat(),
                rounds=args.rounds, smoke=args.smoke, scenarios=manifest(),
                batch_ms=BATCH_MS, batch_size=BATCH_SIZE,
                args={str(n): flags(n) for n in (1, 2)})
    runner.save(out/"manifest.json", spec)
    print("Pinned model and transfer data verified.", env["version"], flush=True)
    total, blocks = 0, []
    for rep, slots, items in schedule(1 if args.smoke else args.rounds):
        key = f"r{rep+1}-n{slots}"
        if args.smoke:
            items = [(0, "A", m) for m in ARMS]
        print(key, "launching", len(items), "runs", flush=True)
        with launch(binary, weights, slots, out/(key+".log")) as client:
            warm = []
            for _ in range(2):
                prompt = ("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10)
                reply = client.infer(prompt, time.perf_counter_ns())
                if "56" not in reply["text"]:
                    raise RuntimeError("failed seeded startup probe")
                warm.append(reply)
            print(key, "seeded response", warm[0], flush=True)
            saturated = 0
            with gzip.open(out/(key+".jsonl.gz"), "xt", encoding="utf-8", compresslevel=5) as f:
                for k, (i, b, arm) in enumerate(items):
                    events = pilot() if args.smoke else build(i, b)[0]
                    adapter = OfficeClient(client, arm)
                    with Sampler(client, slots) as monitor:
                        result = replay_live(events, METHOD[arm], slots, adapter)
                    saturated += monitor.counts[slots]
                    row = dict(scenario="dev" if args.smoke else case_id(i, b),
                               arm=arm, inputs=digest([asdict(e) for e in events]),
                               rep=rep+1, activity=monitor.counts, poll_errors=monitor.errors,
                               **result)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
                    f.flush()
                    total += 1
                    if args.smoke or k % 5 == 4 or k+1 == len(items):
                        print(key, f"{k+1}/{len(items)}", row["scenario"], arm,
                              sum(c["finish"] != "local" for c in row["calls"]), "calls",
                              row["activity"], "polls", f"{row['end']:.0f}ms", flush=True)
            if not saturated:
                raise RuntimeError(f"no evidence of {slots} busy slot(s) in {key}")
            blocks.append(dict(key=key, warm=warm, runs=len(items), saturated=saturated,
                               sha256=digest_file(out/(key+".jsonl.gz"))))
    if code_hashes() != spec["source"]:
        raise ValueError("execution sources changed during the experiment")
    runner.save(out/"complete.json", dict(runs=total, blocks=blocks,
                                         end_utc=datetime.now(timezone.utc).isoformat()))
    print("Finished", total, "runs", flush=True)
