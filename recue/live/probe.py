"""Preserve the four background requests, change only when they are allowed to start."""

import argparse
import gzip
import json
import random
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path

from . import transfer
from .adapter import OfficeClient
from .analysis import assess, distribution, read_json, require
from .cases import Signal, digest
from .client import CHAT, SEED
from .runner import save
from .runtime import State, replay_live
from .server import (DEFAULT_MODEL, DEFAULT_SERVER, WEIGHT_HASH, Sampler, digest_file,
                     environment, flags, launch)

ARRIVAL = 60
ARMS = ("open", "hold")


class StartGate:
    """Admit an ordinary background HTTP call now or after the only chat response."""
    def __init__(self, client, hold):
        self.client = OfficeClient(client, "direct")
        self.hold = hold
        self.finished = threading.Event()

    def infer(self, prompt, origin):
        if prompt[0] == CHAT:
            try:
                return self.client.infer(prompt, origin)
            finally:
                self.finished.set()
        if self.hold and not self.finished.wait(timeout=60):
            raise TimeoutError("chat request has not completed")
        return self.client.infer(prompt, origin)


def stimulus(i, turn):
    source, key = transfer.build(i, "A")
    state = State()
    questions = []
    for e in source:
        if e.ref not in state.original:
            state.observe(e)
        if e.source == "chat":
            questions.append(replace(e, body=state.snapshot(e)+e.body, t=0, job=""))
    q = questions[turn]
    family = transfer.messages()[0][i]
    data = [family["noise"][0], family["other"], *family["noise"][1:3]]
    background = [Signal(ARRIVAL, f"r{j}", f"r{j}", "office", body, "松林", f"B{j}", "group")
                  for j, body in enumerate(data)]
    target = dict(job="B1", refs=["r1"], claim="build_failed", project="松林", rule="p1",
                  start=ARRIVAL, deadline=ARRIVAL+4000)
    return (q, *background), dict(questions={q.id:key["questions"][q.id]}, goals=[target])


def order(rep):
    indices = [(i, j) for i in range(12) for j in range(3)]
    random.Random(SEED+rep).shuffle(indices)
    for i,j in indices:
        for condition in ARMS if (i+j+rep) % 2 == 0 else ARMS[::-1]:
            yield i, j, condition


def fingerprint():
    return dict(transfer.code_hashes(), **{"probe.py":digest_file(Path(__file__))})


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    spec = dict(source=fingerprint(), args=flags(2), environment=environment(binary, weights),
                arrival=ARRIVAL, start_utc=datetime.now(timezone.utc).isoformat())
    save(out/"manifest.json", spec)
    blocks = []
    for rep in (1,2):
        key = f"r{rep}"
        file = out/(key+".jsonl.gz")
        with launch(binary, weights, 2, out/(key+".log")) as client:
            warm = [client.infer(("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10),
                                 time.perf_counter_ns()) for _ in range(2)]
            require(all("56" in c["text"] for c in warm), "startup")
            with gzip.open(file, "xt", encoding="utf-8") as f:
                for count,(i,j,condition) in enumerate(order(rep),1):
                    events = stimulus(i,j)[0]
                    gate = StartGate(client, condition == "hold")
                    with Sampler(client, 2) as monitor:
                        row = replay_live(events, "direct", 2, gate)
                    row.update(condition=condition, rep=rep, index=i, turn=j, arm="direct",
                               inputs=digest([asdict(e) for e in events]),
                               activity=monitor.counts, poll_errors=monitor.errors)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
                    if count % 12 == 0:
                        print(key, f"{count}/72", flush=True)
            blocks.append(dict(key=key, warm=warm, sha256=digest_file(file)))
    require(fingerprint() == spec["source"], "acquisition sources changed")
    save(out/"complete.json", dict(blocks=blocks, end_utc=datetime.now(timezone.utc).isoformat()))


def inspect(row, events, truth):
    counts, times, _ = assess(row, events, truth)
    require(row["method"] == row["arm"] == "direct" and row["slots"] == 2, "arm mismatch")
    require(counts["calls"] == 5 and counts["chat_calls"] == 1, "incomplete probe")
    chat, = (c for c in row["calls"] if c["kind"] == "chat")
    other = [c for c in row["calls"] if c["kind"] == "route"]
    start, end = min(c["start"] for c in other), max(c["applied"] for c in other)
    if row["condition"] == "hold":
        require(start >= chat["end"], "background bypassed gate")
    times["background_start"] = [start-ARRIVAL]
    times["background_done"] = [end-ARRIVAL]
    return counts, times, {c["ids"][0]:(c["request"],c["raw"]) for c in row["calls"]}


def report(directory, write=False):
    spec, done = read_json(directory/"manifest.json"), read_json(directory/"complete.json")
    require(spec["source"] == fingerprint() and spec["arrival"] == ARRIVAL, "source")
    require(spec["environment"]["weights_sha256"] == WEIGHT_HASH
            and "build 13797," in spec["environment"]["version"] and spec["args"] == flags(2),
            "model or capacity mismatch")
    require(len(done["blocks"]) == 2, "incomplete repeats")
    fields = ("runs","calls","tokens","prompt","output","poll_errors","chat_background_overlap",
              "saturated","cache_unknown","chat_ok","hit","false","miss","visible","required")
    metrics = ("chat_ttft","chat_complete","chat_after_first","background_start","background_done","alert")
    totals = defaultdict(Counter)
    samples = defaultdict(lambda:defaultdict(list))
    result = dict(warm_tokens=0)
    for rep, block in enumerate(done["blocks"],1):
        file = directory/f"r{rep}.jsonl.gz"
        require(block["key"] == f"r{rep}" and digest_file(file) == block["sha256"], "trace hash")
        require(len(block["warm"]) == 2 and all("56" in c["text"] for c in block["warm"]), "warm-up")
        result["warm_tokens"] += sum(c["prompt"]+c["output"] for c in block["warm"])
        pair = {}
        with gzip.open(file, "rt", encoding="utf-8") as f:
            for i,j,arm in order(rep):
                row = json.loads(f.readline())
                require((row["rep"],row["index"],row["turn"],row["condition"]) == (rep,i,j,arm),
                        "wrong probe order")
                counts, times, raw = inspect(row, *stimulus(i,j))
                for key in (arm,f"r{rep}_{arm}"):
                    totals[key].update({k:counts[k] for k in fields})
                    for k in metrics:
                        samples[key][k].extend(times[k])
                pair[arm] = (times,raw)
                if len(pair) == 2:
                    ref, left = pair["open"]
                    test, right = pair["hold"]
                    require(left.keys() == right.keys() and all(left[k][0]==right[k][0] for k in left),
                            "paired prompts differ")
                    key = "hold_minus_open"
                    totals[key]["pairs"] += 1
                    totals[key]["same_outputs"] += left == right
                    totals[key]["faster_chat"] += test["chat_complete"][0] < ref["chat_complete"][0]
                    for k in metrics:
                        if len(test[k]) == len(ref[k]) == 1:
                            samples[key][k].append(test[k][0]-ref[k][0])
                    pair.clear()
            require(not pair and not f.read(), "unpaired data")
        require(totals[f"r{rep}_open"]["saturated"] > 0, "no simultaneous inference")
    for arm, counts in totals.items():
        result[arm] = dict(counts, ms={k:distribution(values) for k,values in samples[arm].items()})
    summary = directory/"summary.json"
    encoded = (json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)+"\n").encode()
    if write:
        summary.write_bytes(encoded)
    else:
        require(summary.read_bytes() == encoded, "stale probe summary")
    for arm in ("open", "hold", "hold_minus_open"):
        ms = result[arm]["ms"]
        print(arm, "chat p95",ms["chat_complete"]["p95"],"ms, background p95",
              ms["background_done"]["p95"],"ms")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    collect = cmd.add_parser("run")
    collect.add_argument("--out", type=Path, required=True)
    collect.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    collect.add_argument("--server", type=Path, default=DEFAULT_SERVER)
    check = cmd.add_parser("report")
    check.add_argument("path", type=Path, nargs="?", default=Path("results/chat-probe"))
    check.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.command == "run":
        run(args)
    else:
        report(args.path, args.write)


if __name__ == "__main__":
    main()
