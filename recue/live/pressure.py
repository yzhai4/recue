"""Sustain one office message every 50 ms without resetting the agent for a minute."""

import argparse
import gzip
import json
import random
import time
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import transfer
from .confirm_runtime import replay, METHOD
from .analysis import (Group, assess, compare_pairs, note_pair, read_json, require, summarize)
from .cases import PHRASES, Signal, digest
from .client import SEED, request_hash
from .runner import save
from .server import (DEFAULT_MODEL, DEFAULT_SERVER, WEIGHT_HASH, Sampler, digest_file,
                     environment, flags, launch)

WARM = ("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10)
ARMS = ("direct", "recue", "guarded")


def stimulus():
    """Only the first return value is passed to the scheduler."""
    pool = transfer.messages()[0]
    rng = random.Random(SEED)
    events, goals, questions = [], [], {}
    noise = [text for family in pool for text in family["noise"]]

    def add(t, source, text, project="", job="", channel=""):
        key = f"s{len(events):04d}"
        signal = Signal(t, key, key, source, text, project, job, channel)
        events.append(signal)
        return signal

    assignment = add(0, "mic_asr", "星河负责任务 M117、M132、M941。")
    old = add(11950, "host", "oom", job="M117", channel="telemetry")
    add(15500, "host", "oom", job="M132", channel="telemetry")
    add(18800, "host", "ok", job="M132", channel="telemetry")
    edit = add(30000, "edit", PHRASES["A"][0])
    new = add(41400, "host", "oom", job="M941", channel="telemetry")
    for event, start in ((old, edit.t), (new, new.t)):
        goals.append(dict(job=event.job, project="星河", rule=edit.ref, claim="oom",
                          refs=[assignment.ref, event.ref], start=start, deadline=start + 6000))

    for i, family in enumerate(pool):
        # All 100 revisions in the interval are distinct and in scope, even if
        # their wording recurs. Both known positives and negatives use both channels.
        batch = [(text, "group", False) for text in noise]
        batch += [(family["urgent"], "bot", True), (family["benign"], "bot", False),
                  (family["other"], "group", True), (pool[(i+1) % 12]["benign"], "group", False)]
        rng.shuffle(batch)
        for j, (text, channel, urgent) in enumerate(batch):
            k = 100*i+j
            signal = add(25+50*k, "office", text, "松林", f"B{1000+k}", channel)
            if urgent:
                goals.append(dict(job=signal.job, refs=[signal.ref], project="松林", rule="p1",
                                  claim="build_failed", start=signal.t, deadline=signal.t+4000))
        when = 2500 + 5000*i
        if i % 3 == 0:
            n, k = 3 + i % 4, 5 + i % 5
            q = add(when, "chat", f"今天要跑 {n} 组实验，每组 {k} 次，不算预热，总共多少次？")
            questions[q.ref] = {"number": n*k}
        elif i % 3 == 1:
            minute = 10+i
            q = add(when, "chat", f"实验 14:{minute} 启动，运行 25 分钟。几点结束？按 HH:MM 回答。")
            questions[q.ref] = {"time": f"14:{minute+25}"}
        else:
            job = old.job if i < 9 else new.job
            q = add(when, "chat", f"{job} 目前怎么样？请带上编号。", job=job)
            questions[q.ref] = {"job": job, "state":"oom"}

    return tuple(sorted(events, key=lambda e:e.t)), dict(goals=goals, questions=questions,
                                                          mode="A", edit=edit.id)


def schedule():
    for rep, slots in ((1,1), (1,2), (2,2), (2,1)):
        order = ARMS if slots == 1 else ("recue","guarded","direct")
        yield rep, slots, order if rep == 1 else order[::-1]


def fingerprint():
    return {**transfer.code_hashes(), "pressure.py":digest_file(Path(__file__)),
            "confirm_runtime.py":digest_file(Path(__file__).with_name("confirm_runtime.py"))}


def settings(events, truth):
    return dict(study="pressure", seed=SEED, source=fingerprint(),
                inputs=digest([asdict(x) for x in events]), truth=digest(truth),
                args={str(n):flags(n) for n in (1, 2)}, rounds=2)


def run(args):
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    binary, weights = args.server.resolve(), args.model.resolve()
    events, truth = stimulus()
    spec = dict(**settings(events, truth), environment=environment(binary, weights),
                start_utc=datetime.now(timezone.utc).isoformat())
    save(out/"manifest.json", spec)
    blocks = []
    for rep, slots, arms in schedule():
        key = f"r{rep}-n{slots}"
        file = out/(key+".jsonl.gz")
        with launch(binary, weights, slots, out/(key+".log")) as client:
            warm = [client.infer(WARM, time.perf_counter_ns()) for _ in range(2)]
            require(all("56" in c["text"] for c in warm), "startup")
            with gzip.open(file, "xt", encoding="utf-8") as f:
                for arm in arms:
                    print(key, arm, "feeding 1200 messages over one minute", flush=True)
                    with Sampler(client, slots) as monitor:
                        result = replay(events, arm, slots, client)
                    row = dict(scenario="minute", inputs=spec["inputs"], rep=rep, arm=arm,
                               activity=monitor.counts, poll_errors=monitor.errors, **result)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
                    f.flush()
                    print(key, arm, "finished", round(row["end"]), "ms, queue peak",
                          row["queue_peak"], "polls", row["activity"], flush=True)
            blocks.append(dict(key=key, warm=warm, runs=3, sha256=digest_file(file)))
    require(fingerprint() == spec["source"], "acquisition sources changed")
    save(out/"complete.json", dict(blocks=blocks, runs=12, end_utc=datetime.now(timezone.utc).isoformat()))


def expired_goals(expired, truth):
    """Distinguish correctly recognized but late targets from late spurious attempts."""
    goals = {g["job"]:g for g in truth["goals"]}
    late = set()
    for x in expired:
        g = goals.get(x["job"])
        if g and x["incident"] == g["refs"][-1] and x["t"] > g["deadline"] and all(
                g[k] == x[k] for k in ("refs", "claim", "rule", "project")):
            late.add(x["job"])
    return late


def report(directory, write=False):
    spec, done = read_json(directory/"manifest.json"), read_json(directory/"complete.json")
    events, truth = stimulus()
    require(all(spec[k] == v for k, v in settings(events, truth).items()), "study drift")
    require(spec["environment"]["weights_sha256"] == WEIGHT_HASH
            and "build 13797," in spec["environment"]["version"], "model or build changed")
    require(len(done["blocks"]) == 4 and done["runs"] == 12, "missing measurement")
    pairs = defaultdict(dict)
    groups = {str(n):defaultdict(lambda:defaultdict(Group)) for n in (1, 2)}
    result = dict(study="pressure", runs=12, rounds=2, environment=spec["environment"],
                  start_utc=spec["start_utc"], end_utc=done["end_utc"], warm_tokens=0, warm_calls=8)
    issues = []
    for block, (rep, n, arms) in zip(done["blocks"], schedule()):
        key = f"r{rep}-n{n}"
        file = directory/(key+".jsonl.gz")
        require(block["key"] == key and block["runs"] == 3
                and digest_file(file) == block["sha256"], "check block")
        require(len(block["warm"]) == 2 and all(c["request"] == request_hash(WARM)
                and "56" in c["text"] and c["cached"] == 0 for c in block["warm"]), "warmup")
        result["warm_tokens"] += sum(c["prompt"]+c["output"] for c in block["warm"])
        with gzip.open(file, "rt", encoding="utf-8") as f:
            for arm in arms:
                row = json.loads(f.readline())
                require((row["arm"], row["method"], row["scenario"], row["rep"], row["slots"])
                        == (arm, METHOD[arm], "minute", rep, n), "invalid study order")
                counts, times, errors = assess(row, events, truth)
                require(counts["external"] == 1205 and counts["chat_calls"] == 12
                        and counts["edit_calls"] == 1 and counts["required"] == 26
                        and counts["poll_errors"] == counts["cache_unknown"] == 0
                        and row["end"] <= events[-1].t+180000, "unverifiable workload")
                require(arm != "direct" or counts["calls"] == 1218, "missing direct calls")
                late = expired_goals(row["expired"], truth)
                missing = {x["job"] for x in errors if x["type"] == "miss"}
                require(late <= missing, "expired and counted as timely")
                counts["expired_required"] = len(late)
                for error in errors:
                    if error["type"] == "miss":
                        error["recognized_late"] = error["job"] in late
                    issues.append(dict(slots=n, rep=rep, method=arm, **error))
                for name in ("all", f"r{rep}"):
                    groups[str(n)][name][arm].add(counts, times)
                note_pair(pairs, row, events)
            require(not f.read(), "unexpected extra row")
        require(groups[str(n)][f"r{rep}"]["direct"].counts["saturated"] > 0, "no slot evidence")
    result["slots"] = {n:{k:summarize(g) for k,g in groups[n].items()} for n in ("1","2")}
    result["paired_chat"] = compare_pairs(pairs)
    for name, obj in (("summary", result), ("issues", issues)):
        path = directory/(name+".json")
        if write:
            save(path, obj)
        else:
            raw = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+"\n"
            require(path.read_bytes() == raw.encode("utf-8"), "stale pressure "+name)
    for n, groups in result["slots"].items():
        for key, g in groups["all"].items():
            print("pressure", n, key, g["tokens"], "tokens,", g["hit"], "hits,",
                  g["false"], "false,", g["expired_required"], "late")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest="command", required=True)
    collect = cmd.add_parser("run")
    collect.add_argument("--out", type=Path, required=True)
    collect.add_argument("--server", type=Path, default=DEFAULT_SERVER)
    collect.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    check = cmd.add_parser("report")
    check.add_argument("path", type=Path, nargs="?", default=Path("results/pressure-v1"))
    check.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.command == "run":
        run(args)
    else:
        report(args.path, args.write)


if __name__ == "__main__":
    main()
