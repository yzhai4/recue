"""Post-hoc test of replacing the symptom gate. Run as an isolated CLI process."""

import argparse
import gzip
import json
import random
import tempfile
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import adapter, analysis, confirm_runtime, confirmation, eligibility, transfer
from .analysis import Group, assess, distribution, read_json, require, summarize
from .cases import PROFILES, digest
from .client import SEED
from .comparison import pair
from .intake import validate
from .runner import SOURCE, save
from .runtime import BATCH_MS, BATCH_SIZE
from .server import (DEFAULT_MODEL, DEFAULT_SERVER, WEIGHT_HASH, Sampler, digest_file,
                     environment, flags, launch)

ARMS = ("direct", "guarded", "topic")
DATA = confirmation.FRESH
ORIGINAL = adapter.SYMPTOM
TOPIC = eligibility.TOPIC
WARM = ("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10)


@contextmanager
def screening(arm):
    """CLI only. Bind the three gate lookups together, then restore even after an error.

    Old acquisition modules are pinned by the earlier studies. No other replay runs in
    this process. The whole per-stream worker pool joins before exiting this scope.
    """
    require(arm in ARMS and threading.current_thread() is threading.main_thread(),
            "isolated main thread required")
    owners = (adapter, confirm_runtime, analysis)
    require(all(module.SYMPTOM is ORIGINAL for module in owners), "selection already changed")
    try:
        if arm == "topic":
            for module in owners:
                module.SYMPTOM = TOPIC
        yield "direct" if arm == "direct" else "guarded"
    finally:
        for module in owners:
            module.SYMPTOM = ORIGINAL


def schedule(smoke=False):
    for rep in range(1 if smoke else 2):
        order = [(i, b) for i in range(12) for b in "ABC"]
        random.Random(SEED + rep).shuffle(order)
        for n in ((1, 2) if not rep else (2, 1)):
            items = []
            for i, b in order:
                k = (i+"ABC".index(b)+n-1) % len(ARMS)
                arms = ARMS[k:]+ARMS[:k]
                items.extend((i, b, arm) for arm in (arms[::-1] if rep else arms))
            yield rep+1, n, ([(0, "A", a) for a in ARMS] if smoke else items)


def specification(smoke):
    source = DATA.code_hashes()
    for file in ("eligibility.py", "topic_probe.py"):
        source[file] = digest_file(SOURCE/file)
    return dict(study="topic-probe", source=source, smoke=smoke, rounds=1 if smoke else 2,
                post_hoc=True, seed=SEED, arms=list(ARMS), scenarios=DATA.manifest(),
                batch_ms=BATCH_MS, batch_size=BATCH_SIZE, args={str(n):flags(n) for n in (1,2)},
                predicates=dict(guarded=ORIGINAL.pattern, topic=TOPIC.pattern))


def checkpoint(path, payload):
    """Commit the small journal only after the gzip and server log are closed."""
    temp = path.with_suffix(".partial")
    save(temp, payload)
    temp.replace(path)


def recover(out, key, count):
    """Reuse a complete launch only. Preserve the entire unfinished one locally."""
    done = out/(key+".block.json")
    if done.exists():
        record = read_json(done)
        block = record["block"]
        require(block["key"] == key and block["runs"] == count and block["saturated"] > 0
                and block["warm"] == read_json(out/(key+".warm.json"))
                and len(block["warm"]) == 2
                and all("56" in c["text"] and c["cached"] == 0 for c in block["warm"])
                and digest_file(out/(key+".jsonl.gz")) == block["sha256"]
                and digest_file(out/(key+".log")) == record["log_sha256"],
                "changed checkpoint")
        return block
    partial = [out/(key+suffix) for suffix in (".log", ".jsonl.gz", ".warm.json",
                                               ".warm.partial", ".block.partial")]
    if any(p.exists() for p in partial):
        backup = Path(tempfile.mkdtemp(prefix="interrupted-"+key+"-", dir=out))
        for p in partial:
            if p.exists():
                p.rename(backup/p.name)
        print(key, "restarting incomplete block, archived in", backup.name, flush=True)
    return None


def run(args):
    out = args.out
    spec = specification(args.smoke)
    binary, model = args.server.resolve(), args.model.resolve()
    manifest = dict(spec, environment=environment(binary, model))
    if args.resume:
        previous = read_json(out/"manifest.json")
        previous.pop("start_utc")
        require(previous == manifest and not (out/"complete.json").exists(), "cannot resume")
    else:
        out.mkdir(parents=True, exist_ok=False)
        save(out/"manifest.json", dict(manifest, start_utc=datetime.now(timezone.utc).isoformat()))
    blocks = []
    for rep, n, items in schedule(args.smoke):
        key = f"r{rep}-n{n}"
        if args.resume:
            ready = recover(out, key, len(items))
            if ready:
                blocks.append(ready)
                print(key, "verified saved block", flush=True)
                continue
        print(key, "starting", len(items), "replays", flush=True)
        path = out/(key+".jsonl.gz")
        with launch(binary, model, n, out/(key+".log")) as client:
            warm = [client.infer(WARM, time.perf_counter_ns()) for _ in range(2)]
            require(all("56" in c["text"] and c["cached"] == 0 for c in warm), "warm-up")
            checkpoint(out/(key+".warm.json"), warm)
            print(key, "warm answers", [c["text"] for c in warm], flush=True)
            full = 0
            with gzip.open(path, "xt", encoding="utf-8", compresslevel=5) as f:
                for j,(i,b,arm) in enumerate(items,1):
                    events = transfer.pilot() if args.smoke else DATA.build(i,b)[0]
                    validate(events)
                    with screening(arm) as route, Sampler(client, n) as poll:
                        row = confirm_runtime.replay(events, route, n, client)
                    full += poll.counts[n]
                    row.update(arm=arm, rep=rep, inputs=digest([asdict(e) for e in events]),
                               scenario="dev" if args.smoke else DATA.case_id(i,b),
                               activity=poll.counts, poll_errors=poll.errors)
                    f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"))+"\n")
                    f.flush()
                    if args.smoke or j % 9 == 0:
                        print(key, f"{j}/{len(items)}", row["scenario"], arm, round(row["end"]), "ms,",
                              sum(bool(c.get("confirm")) for c in row["calls"]), "checks", flush=True)
            require(full > 0, "no saturation")
        block = dict(key=key, warm=warm, runs=len(items), saturated=full, sha256=digest_file(path))
        checkpoint(out/(key+".block.json"), dict(block=block, log_sha256=digest_file(out/(key+".log"))))
        blocks.append(block)
    require(specification(args.smoke) == spec, "source drift")
    checkpoint(out/"complete.json", dict(runs=sum(b["runs"] for b in blocks), blocks=blocks,
                                          end_utc=datetime.now(timezone.utc).isoformat()))


def matched(path, done):
    require(len(done["blocks"]) == 4 and done["runs"] == 432, "incomplete diagnostic")
    for block,(rep,n,items) in zip(done["blocks"],schedule()):
        key = f"r{rep}-n{n}"
        file = path/(key+".jsonl.gz")
        require(block["key"] == key and block["runs"] == len(items)
                and digest_file(file) == block["sha256"], "segment changed")
        require(len(block["warm"]) == 2 and
                all("56" in c["text"] and c["cached"] == 0 for c in block["warm"]), "startup")
        full = 0
        bucket = {}
        with gzip.open(file,"rt",encoding="utf-8") as f:
            for i,b,arm in items:
                row = json.loads(f.readline())
                require((row["arm"],row["rep"],row["slots"],row["scenario"],row["method"]) ==
                        (arm,rep,n,DATA.case_id(i,b),"direct" if arm=="direct" else "recue"), "order")
                require(not row["poll_errors"] and all(c["cached"] == 0 for c in row["calls"]
                        if c["finish"]!="local"), "cache or sampling issue")
                full += row["activity"][-1]
                bucket[arm] = row
                if len(bucket) == 3:
                    yield n, PROFILES[i%4], bucket, *DATA.build(i,b)
                    bucket = {}
            require(not f.read() and not bucket and full == block["saturated"] > 0, "segment incomplete")


def observe(row, events, truth):
    """Rebuild the original scheduler and independently check the channel-specific selection."""
    arm = row["arm"]
    with screening(arm) as applied:
        stats, samples, errors = assess(dict(row, arm=applied), events, truth)
    stats.setdefault("confirmations", 0)
    stats.setdefault("confirmation_tokens", 0)
    index = {e.id:e for e in events}
    goals = {g["refs"][-1] for g in truth["goals"]}
    for call in row["calls"]:
        if call["retry"] or call.get("confirm"):
            continue
        for j, ident in enumerate(call["ids"]):
            e = index[ident]
            if e.channel == "group":
                selected = arm == "direct" or bool((TOPIC if arm=="topic" else ORIGINAL).search(e.body))
                require((j in call["kept"]) == selected, "ordinary message selection")
                stats["group_rows"] += 1
                stats["kept_rows"] += int(selected)
                stats["blocked_goals"] += int(e.id in goals and not selected)
            elif e.channel == "bot":
                require(j in call["kept"], "bot excluded")
    return stats, samples, errors


def calculate(path):
    spec,done = read_json(path/"manifest.json"),read_json(path/"complete.json")
    require(all(spec[k] == v for k,v in specification(False).items()), "wrong diagnostic spec")
    env = spec["environment"]
    require(env["weights_sha256"] == WEIGHT_HASH and "build 13797," in env["version"], "model or runtime")
    groups = defaultdict(lambda:defaultdict(lambda:defaultdict(Group)))
    values = defaultdict(Counter)
    details, timing, issues = defaultdict(list), defaultdict(list), []
    for n, profile, rows, events, truth in matched(path, done):
        reference = {c["ids"][0]:c for c in rows["direct"]["calls"]}
        for arm, row in rows.items():
            for c in row["calls"]:
                if c.get("confirm") or c["kind"] in ("chat","edit"):
                    original = reference[c["ids"][0]]
                    require((original["request"],original["prompt"]) == (c["request"],c["prompt"]),
                            "changed single prompt")
            counts,samples,failures = observe(row, events, truth)
            for cut in ("all",profile, "r"+str(row["rep"])):
                groups[str(n)][cut][arm].add(counts,samples)
            issues.extend(dict(slots=n,rep=row["rep"],scenario=row["scenario"],arm=arm,**e)
                          for e in failures)
        for ref in ("direct","guarded"):
            delta, times, changes = pair(rows,events,truth,ref,candidate="topic")
            values[str(n),ref].update(delta)
            details[str(n),ref].extend(changes)
            timing[str(n),ref].extend(times)
    result = dict(study="topic-probe", rounds=2, runs=432, environment=env,
                  warm_tokens=sum(c["prompt"]+c["output"] for b in done["blocks"] for c in b["warm"]),
                  warm_calls=8, slots={n:{cut:summarize(g) for cut,g in cuts.items()}
                                      for n,cuts in groups.items()})
    paired = dict(study=result["study"],slots={})
    for n, parts in result["slots"].items():
        groups = parts["all"]
        a,b = groups["direct"],groups["topic"]
        require(all(g["runs"] == 72 and g["required"] == 216 and g["chat_calls"] == 216 and
                    g["edit_calls"] == 72 for g in groups.values()), "different stimulus")
        comparisons = {}
        for ref in ("direct","guarded"):
            key = n,ref
            x = values[key]
            require(x["both"]+x["lost"] == groups[ref]["hit"] and x["both"]+x["gained"] == b["hit"] and
                    groups[ref]["false"]+x["new_false"]-x["fixed_false"] == b["false"], "paired counts")
            comparisons[ref] = dict(x, changes=details[key], alert_delta=distribution(timing[key]))
        paired["slots"][n] = {"all":dict(token_pass=b["tokens"]*5<=a["tokens"],
                                        headroom=a["tokens"]//5-b["tokens"],vs=comparisons)}
    return result,paired,issues


def report(path, write):
    from .topic_report import render
    summary,paired,issues = calculate(path)
    files = {k+".json":(json.dumps(v,indent=2,sort_keys=True,ensure_ascii=False)+"\n").encode()
             for k,v in (("summary",summary),("paired",paired),("issues",issues))}
    files["reading.md"] = render(summary,paired)
    for name, content in files.items():
        if write:
            (path/name).write_bytes(content)
        else:
            require((path/name).read_bytes()==content,"stale "+name)
    print("PASS: 432 post-hoc replays on the already observed wording.")
    for n,cuts in summary["slots"].items():
        for arm in ARMS:
            g=cuts["all"][arm]
            print(n,arm,g["tokens"],g["saved_pct"],g["hit"],g["false"],g["ms"]["chat_complete"]["p95"])


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="command",required=True)
    a=sub.add_parser("run")
    a.add_argument("--server",type=Path,default=DEFAULT_SERVER)
    a.add_argument("--model",type=Path,default=DEFAULT_MODEL)
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--smoke",action="store_true")
    a.add_argument("--resume",action="store_true",help="resume a stopped run from complete server launches only")
    b=sub.add_parser("report")
    b.add_argument("path",type=Path,nargs="?",default=Path("results/topic-probe"))
    b.add_argument("--write",action="store_true")
    args=cli.parse_args()
    if args.command=="run":
        run(args)
    else:
        report(args.path,args.write)


if __name__=="__main__":
    main()
