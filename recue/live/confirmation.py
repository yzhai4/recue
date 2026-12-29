"""Repeat the L2 inputs and, separately, use fresh wording for real confirmation."""

import gzip
import json
import random
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from functools import lru_cache

from ..scenario import DATA
from . import runner, transfer
from .cases import PROFILES, digest
from .client import SEED
from .confirm_runtime import METHOD, replay
from .runtime import BATCH_MS, BATCH_SIZE
from .server import Sampler, digest_file, environment, flags, launch

FRESH_HASH = "325f9ec5c4a6a4db08f526e97d6b970a1342ec126d30ed3cee4a2e3ba7f1a322"


@lru_cache(None)
def fresh_messages():
    path = DATA/"fresh.json"
    if digest_file(path) != FRESH_HASH:
        raise ValueError("unexpected wording")
    source = transfer.messages()[0]
    fresh = json.loads(path.read_text(encoding="utf-8"))
    replacements = {}
    for original, new in zip(source, fresh):
        for k in ("urgent","other","benign"):
            replacements[original[k]] = new[k]
        if len(new["noise"]) != 8:
            raise ValueError("missing messages")
        replacements.update(zip(original["noise"], new["noise"]))
    if not (len(fresh) == len({x["id"] for x in fresh}) == 12
            and len(replacements) == len(set(replacements.values())) == 132
            and not set(replacements).intersection(replacements.values())
            and all(s and len(s.splitlines()) == 1 for s in replacements.values())):
        raise ValueError("new messages must be complete and disjoint")
    return fresh, replacements


def fresh_id(i, b):
    return fresh_messages()[0][i]["id"]+"-"+b


def fresh_build(i, b):
    events, truth = transfer.build(i,b)
    texts = fresh_messages()[1]
    return tuple(replace(x,body=texts[x.body]) if x.source == "office" else x
                 for x in events), truth


class Study:
    METHOD = METHOD

    def __init__(self, name, arms, build, case_id):
        self.name, self.arms, self.build, self.case_id = name, arms, build, case_id

    def code_hashes(self):
        extra = ["confirm_runtime.py", "confirmation.py"]
        if self.name == "fresh":
            extra.append("../data/fresh.json")
        return {**transfer.code_hashes(), **{k:digest_file(runner.SOURCE/k) for k in extra}}

    def manifest(self):
        index = {}
        for i in range(12):
            for b in "ABC":
                events, truth = self.build(i,b)
                index[self.case_id(i,b)] = dict(
                    profile=PROFILES[i%4], count=len(events),
                    inputs=digest([asdict(e) for e in events]), truth=digest(truth))
        return index

    def schedule(self, rounds):
        for rep in range(rounds):
            order = [(i,b) for i in range(12) for b in "ABC"]
            random.Random(SEED + rep).shuffle(order)
            for n in ((1,2) if rep%2 == 0 else (2,1)):
                items = []
                for i,b in order:
                    k = (i*3+"ABC".index(b)+n-1) % len(self.arms)
                    arms = self.arms[k:]+self.arms[:k]
                    items.extend((i,b,arm) for arm in (arms[::-1] if rep%2 else arms))
                yield rep, n, items


CONFIRM = Study("confirm", tuple(METHOD), transfer.build, transfer.case_id)
FRESH = Study("fresh", ("direct","recue","screen","guarded"), fresh_build, fresh_id)


def run(args):
    study = FRESH if args.fresh else CONFIRM
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    spec = dict(study=study.name, environment=environment(binary, weights), source=study.code_hashes(),
                seed=SEED, start_utc=datetime.now(timezone.utc).isoformat(), rounds=args.rounds,
                smoke=args.smoke, times="monotonic milliseconds", scenarios=study.manifest(),
                batch_ms=BATCH_MS, batch_size=BATCH_SIZE, args={str(n):flags(n) for n in (1,2)})
    runner.save(out/"manifest.json",spec)
    blocks, total = [], 0
    for rep, slots, items in study.schedule(1 if args.smoke else args.rounds):
        key = f"r{rep+1}-n{slots}"
        if args.smoke:
            items = [(0,"A",arm) for arm in study.arms]
        print(study.name, key, "launching", len(items), "runs", flush=True)
        file = out/(key+".jsonl.gz")
        with launch(binary, weights, slots, out/(key+".log")) as client:
            warm = [client.infer(("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10),
                                 time.perf_counter_ns()) for _ in range(2)]
            if not all("56" in c["text"] and c["cached"] == 0 for c in warm):
                raise RuntimeError("seeded startup probe failed")
            print(key, "seeded response", warm[0]["text"], flush=True)
            saturated = 0
            with gzip.open(file, "xt", encoding="utf-8", compresslevel=5) as f:
                for count,(i,b,arm) in enumerate(items,1):
                    events = transfer.pilot() if args.smoke else study.build(i,b)[0]
                    with Sampler(client,slots) as monitor:
                        result = replay(events,arm,slots,client)
                    saturated += monitor.counts[slots]
                    row = dict(scenario="dev" if args.smoke else study.case_id(i,b), arm=arm,
                               inputs=digest([asdict(e) for e in events]), rep=rep+1,
                               activity=monitor.counts, poll_errors=monitor.errors, **result)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",",":"))+"\n")
                    f.flush()
                    total += 1
                    if args.smoke or count%8 == 0:
                        print(study.name, key, f"{count}/{len(items)}", row["scenario"], arm,
                              sum(c["finish"] != "local" for c in row["calls"]), "calls",
                              sum(bool(c.get("confirm")) for c in row["calls"]), "checks",
                              row["activity"], "polls", f"{row['end']:.0f}ms", flush=True)
            if not saturated:
                raise RuntimeError("no evidence of saturation")
            blocks.append(dict(key=key, warm=warm, runs=len(items), saturated=saturated,
                               sha256=digest_file(file)))
    if study.code_hashes() != spec["source"]:
        raise ValueError("source drift")
    runner.save(out/"complete.json", dict(runs=total, blocks=blocks,
                                         end_utc=datetime.now(timezone.utc).isoformat()))
    print("Finished",total,"runs",flush=True)
