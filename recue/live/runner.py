"""Freeze a matched experiment, acquire complete usage receipts and keep failure logs."""

import gzip
import json
import random
import time
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from .cases import METHODS, build, case_id, cases, digest, manifest
from .client import SEED
from .runtime import BATCH_MS, BATCH_SIZE, replay_live
from .server import digest_file, environment, flags, launch, Sampler

SOURCE = Path(__file__).resolve().parent


def code_hashes():
    sources = ["cases.py", "client.py", "runtime.py", "server.py", "runner.py",
               "../engine.py", "../policy.py", "../data/office_cases.json"]
    return {name: digest_file(SOURCE / name) for name in sources}


def schedule(rounds):
    """Alternate capacities across repetitions, reverse the four arms on the second."""
    for rep in range(rounds):
        order = [(i, b) for i in range(len(cases())) for b in "ABC"]
        random.Random(SEED + rep).shuffle(order)
        for slots in ((1, 2) if rep % 2 == 0 else (2, 1)):
            runs = []
            for i, b in order:
                k = (i*3 + "ABC".index(b) + slots-1) % len(METHODS)
                methods = list(METHODS[k:]+METHODS[:k])
                if rep % 2:
                    methods.reverse()
                if b == "A":
                    methods.insert((i + rep + slots) % 5, "alone")
                runs.extend((i, b, method) for method in methods)
            yield rep, slots, runs


def pilot():
    """A separate development stream. The two office texts do not enter scoring."""
    events, _ = build(0, "A")
    pilot_events = []
    for s in events:
        at = round(s.t / 4)
        if s.source == "office":
            body = ("主分支打包报错，现仍失败。" if s.channel == "bot" else "今天大家核对一下值班表。")
        elif s.source == "edit":
            body = "星河最近三十秒还没恢复的内存溢出和新发的一样，都要通知。"
        elif s.source == "chat" and not s.job:
            body = "7 台机器每台分两组，总共多少组？"
        else:
            body = s.body
        pilot_events.append(replace(s, t=at, body=body))
    return tuple(pilot_events)


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+"\n",
                    encoding="utf-8")


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    env = environment(binary, weights)
    spec = dict(environment=env, source=code_hashes(), seed=SEED,
                times="monotonic milliseconds", start_utc=datetime.now(timezone.utc).isoformat(),
                rounds=args.rounds, smoke=args.smoke, scenarios=manifest(),
                batch_ms=BATCH_MS, batch_size=BATCH_SIZE,
                args={str(n): flags(n) for n in (1, 2)})
    save(out/"manifest.json", spec)
    print("Pinned model verified.", env["version"], flush=True)
    total = 0
    blocks = []
    for rep, slots, items in schedule(1 if args.smoke else args.rounds):
        key = f"r{rep+1}-n{slots}"
        if args.smoke:
            items = [(0, "A", m) for m in METHODS]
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
                for k, (i, b, method) in enumerate(items):
                    events = pilot() if args.smoke else build(i, b)[0]
                    with Sampler(client, slots) as monitor:
                        result = replay_live(events, method, slots, client)
                    saturated += monitor.counts[slots]
                    row = dict(scenario="dev" if args.smoke else case_id(i, b),
                               inputs=digest([asdict(e) for e in events]),
                               rep=rep+1, activity=monitor.counts, poll_errors=monitor.errors,
                               **result)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
                    f.flush()
                    total += 1
                    if args.smoke or k % 5 == 4 or k+1 == len(items):
                        print(key, f"{k+1}/{len(items)}", row["scenario"], method,
                              len(row["calls"]), "calls", row["activity"], "polls",
                              f"{row['end']:.0f}ms", flush=True)
            if not saturated:
                raise RuntimeError(f"no evidence of {slots} busy slot(s) in {key}")
            blocks.append(dict(key=key, warm=warm, runs=len(items), saturated=saturated,
                               sha256=digest_file(out/(key+".jsonl.gz"))))
    if code_hashes() != spec["source"]:
        raise ValueError("execution sources changed during the experiment")
    save(out/"complete.json", dict(runs=total, blocks=blocks,
                                    end_utc=datetime.now(timezone.utc).isoformat()))
    print("Finished", total, "runs", flush=True)
