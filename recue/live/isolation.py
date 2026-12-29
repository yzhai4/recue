"""Measure group and single decisions on identically screened candidates."""

import gzip
import json
import random
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from functools import lru_cache

from ..scenario import DATA
from . import runner, transfer
from .eligibility import QualifiedClient, channels
from .adapter import OfficeClient
from .cases import PROFILES, build as original_stream, cases, digest
from .client import SEED
from .runtime import BATCH_MS, BATCH_SIZE, replay_live
from .server import Sampler, digest_file, environment, flags, launch

ARMS = ("direct", "recue", "pooled", "isolated")
METHOD = dict(direct="direct", recue="recue", pooled="recue", isolated="filtered")
DATASET = "1d190b3203b83e55e6f7e65b90f31643b045c9bb2beb9f90613a5e73112cc64f"


def code_hashes():
    result = transfer.code_hashes()
    for name in ("isolation.py", "eligibility.py", "../data/isolation.json"):
        result[name] = digest_file(runner.SOURCE / name)
    return result


@lru_cache(None)
def messages():
    path = DATA/"isolation.json"
    if digest_file(path) != DATASET:
        raise ValueError("unexpected office text")
    new = json.loads(path.read_text(encoding="utf-8"))
    table = {}
    for a, b in zip(cases(), new):
        for key in ("urgent", "benign", "other"):
            table[a[key]] = b[key]
        table.update(zip(a["noise"], b["noise"]))
    if not (len(new) == len(cases()) == len({x["id"] for x in new}) == 12
            and len(table) == len(set(table.values())) == 132
            and not (set(table) | set(transfer.messages()[1].values())).intersection(table.values())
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
                items.extend((i, b, arm) for arm in arms)
            yield rep, slots, items


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    env = environment(binary, weights)
    spec = dict(study="isolation", environment=env, source=code_hashes(), seed=SEED,
                times="monotonic milliseconds", start_utc=datetime.now(timezone.utc).isoformat(),
                rounds=args.rounds, smoke=args.smoke, scenarios=manifest(),
                batch_ms=BATCH_MS, batch_size=BATCH_SIZE,
                args={str(n): flags(n) for n in (1, 2)})
    runner.save(out/"manifest.json", spec)
    print("Pinned model and isolation data verified.", env["version"], flush=True)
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
                    events = transfer.pilot() if args.smoke else build(i, b)[0]
                    adapter = (OfficeClient(client, arm) if arm in ("direct","recue")
                               else QualifiedClient(client, channels(events)))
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
