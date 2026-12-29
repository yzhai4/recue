#!/usr/bin/env python3
"""Check a finished pressure-v1 run with the independent text annotations.

python3 tools/pressure-crosscheck.py results/pressure-v1 [--json]
Reads four gzip segments before opening summary.json. Exits 0 only on agreement.
"""

import argparse
import gzip
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

sys.dont_write_bytecode = True
from recount import BLOCKS, READ_ERRORS, rebuild, require

ARMS = ("direct", "recue", "guarded")


def minute(events):
    """Recover labels from the input stream, without any case or delivery IDs."""
    by_id = {e.id: e for e in events}
    by_ref = {e.ref: e for e in events}
    require(len(by_id) == len(by_ref) == len(events), "duplicate delivery or revision")
    require(Counter(e.source for e in events) ==
            Counter(office=1200, mic_asr=1, host=4, edit=1, chat=12), "minute source counts")
    office = [e for e in events if e.source == "office"]
    require(all(e.project == "松林" and e.t == 25 + 50 * i for i, e in enumerate(office)),
            "unexpected project or office cadence")
    require(len({e.job for e in office}) == len(office) and len({e.body for e in office}) == 132,
            "unexpected task or message vocabulary")
    require([e.t for e in events if e.source == "chat"] == list(range(2500, 60000, 5000)),
            "unexpected chat schedule")
    mode, goals = rebuild(events)
    edit = next(e for e in events if e.source == "edit")
    require(mode == "A" and edit.t == 30000, "expected retrospective edit at 30 s")

    # The incident must point to the actual failure, never the assignment.
    windows, kinds = {}, Counter()
    for key, (start, deadline) in goals.items():
        failures = [by_ref[ref] for ref in key[-1] if by_ref[ref].source in ("host", "office")]
        require(len(failures) == 1, "ambiguous failure reference")
        event = failures[0]
        windows[key + (event.ref,)] = start, deadline
        if event.source == "host":
            kinds["retro" if event.t < edit.t else "new"] += 1
        else:
            kinds[event.channel] += 1
    require(kinds == Counter(bot=12, group=12, retro=1, new=1), f"unexpected targets {kinds}")
    target_refs = {key[-1] for key in windows}
    for offset in range(0, len(office), 100):
        block = office[offset:offset + 100]
        require(Counter(e.channel for e in block) == Counter(bot=2, group=98)
                and Counter(e.channel for e in block if e.ref in target_refs) == Counter(bot=1, group=1),
                f"unexpected office mix in five-second block {offset // 100 + 1}")
    raw = json.dumps([asdict(e) for e in events], sort_keys=True, ensure_ascii=False,
                     separators=(",", ":")).encode()
    return by_id, windows, hashlib.sha256(raw).hexdigest()


def receipt(a):
    require(math.isfinite(a["t"]), "invalid notification clock")
    return (a["project"], a["job"], a["claim"], a["rule"], tuple(sorted(a["refs"])), a["incident"])


def replay(row, case, pair):
    events, windows, digest = case
    arm = row["arm"]
    require(arm in ARMS and row["method"] == ("recue" if arm == "guarded" else arm) and row["scenario"] == "minute", "wrong arm or stream")
    require((row["rep"], row["slots"]) == pair and row["inputs"] == digest, "wrong block or inputs")
    require(len(row["arrivals"]) == len(events) and 0 < row["admitted_peak"] <= pair[1]
            and row["end"] <= max(e.t for e in events.values()) + 180000, "incomplete replay")
    counts = Counter(runs=1, calls=0, retries=0, local_batches=0, prompt=0, output=0,
                     edit_ok=int(row["mode"] == "A"))
    samples = {"chat_ttft": [], "chat_complete": [], "edit_complete": [], "alert": []}
    first_pass = Counter()
    awaiting, confirmed = {}, set()
    if arm == "guarded":
        counts.update(confirmations=0,confirmation_tokens=0)
    require(sorted(c["seq"] for c in row["calls"]) == list(range(len(row["calls"]))),
            "missing or duplicate call sequence")
    for c in row["calls"]:
        ids = c["ids"]
        items = [events[i] for i in ids]
        require(items, "empty call")
        check = c.get("confirm", False)
        if check:
            require(len(ids)==1 and arm=="guarded" and ids[0] in awaiting and not c["retry"],
                    "orphaned confirmation")
            seq, applied = awaiting.pop(ids[0])
            require(seq==c["parent"] and c["start"]>=applied and c["finish"]!="local",
                    "invalid confirmation sequence")
            counts.update(confirmations=1, confirmation_tokens=c["prompt"]+c["output"])
            if c["text"]=="F":
                confirmed.add(ids[0])
        elif not c["retry"]:
            first_pass.update(ids)
            if arm=="guarded" and len(c["kept"])>1 and len(c["text"])==len(ids):
                for ident,label in zip(ids,c["text"]):
                    if label=="F":
                        awaiting[ident] = c["seq"],c["applied"]
        kind = c["kind"]
        if kind == "route":
            require(all(e.source not in ("chat", "edit") for e in items), "foreground in route")
            require(len(items) == 1 or (arm != "direct" and not c["retry"] and len(items) <= 6
                    and all(e.channel == "group" for e in items)), "invalid route batch")
        else:
            require(kind in ("chat", "edit") and len(items) == 1 and items[0].source == kind
                    and not c["retry"], "unexpected foreground call")
        if c["finish"] == "local":
            require(kind == "route" and (len(items) >= 2 or arm=="guarded") and not c.get("prompt")
                    and not c.get("output"), "invalid local batch")
            counts["local_batches"] += 1
            continue
        require(c["finish"] in ("stop", "length") and type(c["prompt"]) is int and c["prompt"] > 0
                and type(c["output"]) is int and c["output"] >= 0, "invalid model usage")
        counts.update(calls=1, retries=int(c["retry"]), prompt=c["prompt"], output=c["output"])
        require(max(e.t for e in items) <= c["start"] <= c["end"] <= row["end"]
                and c["start"] <= c["applied"] <= row["end"], "invalid clock")
        if kind in ("chat", "edit"):
            scheduled = items[0].t
            samples[kind + "_complete"].append(c["applied"] - scheduled)
            if kind == "chat" and c["text"].strip() and c.get("first") is not None:
                require(c["start"] <= c["first"] <= c["end"], "misordered first content")
                samples["chat_ttft"].append(c["first"] - scheduled)
    expected = Counter(e.id for e in events.values()
                       if arm == "direct" or e.source in ("office", "chat", "edit"))
    require(first_pass == expected, "lost or duplicate first-pass input")

    require(not awaiting, "missed confirmation")
    if arm=="guarded":
        pending_checks = {c["ids"][0] for c in row["calls"] if c.get("confirm")}
        require(not any(a["incident"] in pending_checks - confirmed for a in row["alerts"]),
                "rejected event was delivered")
    pending = windows.copy()
    for a in row["alerts"]:
        key = receipt(a)
        if key in pending and pending[key][0] <= a["t"] <= pending[key][1]:
            samples["alert"].append(a["t"] - pending.pop(key)[0])
    hits, visible = len(samples["alert"]), len(row["alerts"])
    # A suppressed late item is still missed. Never turn a false candidate
    # into a valid target or count the same missed item twice.
    late = set()
    for a in row["expired"]:
        key = receipt(a)
        if key in pending and a["t"] > pending[key][1]:
            late.add(key)
    counts.update(tokens=counts["prompt"] + counts["output"], visible=visible, required=len(windows),
                  hit=hits, false=visible - hits, miss=len(pending), exact=int(visible == hits == len(windows)),
                  expired_required=len(late))
    return counts, samples


def quantiles(values):
    ordered = sorted(values)
    n = len(ordered)
    # Nearest ranks on the pooled, unrounded delays across both repetitions.
    result = {"n": n}
    for p in (50, 95):
        result[f"p{p}"] = round(ordered[(n * p - 1) // 100], 3) if n else None
    return result


def recompute(directory, events):
    case = minute(events)
    require({p.name for p in directory.glob("r*-n*.jsonl.gz")} ==
            {key + ".jsonl.gz" for key in BLOCKS}, "expected exactly four pressure segments")
    pooled = defaultdict(list)
    for key, pair in BLOCKS.items():
        received = set()
        with gzip.open(directory / (key + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    row = json.loads(line)
                    arm = row["arm"]
                    require(arm not in received, "duplicate arm")
                    received.add(arm)
                    pooled[pair[1], arm].append(replay(row, case, pair))
                except READ_ERRORS as exc:
                    raise ValueError(f"{key} line {line_no}: {exc}") from exc
        require(received == set(ARMS), f"{key} needs exactly one replay per arm")

    slots = {}
    for n in (1, 2):
        results = {}
        for arm in ARMS:
            totals, times = Counter(), defaultdict(list)
            for counts, samples in pooled[n, arm]:
                totals.update(counts)
                for kind, values in samples.items():
                    times[kind].extend(values)
            require(totals["runs"] == 2 and totals["required"] == 52
                    and len(times["chat_complete"]) == 24, "incomplete pooled observations")
            results[arm] = dict(totals, ms={k: quantiles(v) for k, v in times.items()})
        for result in results.values():
            result["saved_pct"] = 100 * (1 - result["tokens"] / results["direct"]["tokens"])
        slots[str(n)] = {"all": results}
    return {"runs": 12, "slots": slots}


def compare(raw, published, path="summary"):
    """Check every reconstructed field. Extra report diagnostics are allowed."""
    if isinstance(raw, dict):
        for key, value in raw.items():
            require(key in published, f"missing {path}.{key}")
            compare(value, published[key], path + "." + key)
        return
    equal = (abs(raw - published) < 0.000051 if path.endswith(".saved_pct") else raw == published)
    require(equal, f"{path} independently counted {raw!r}, published {published!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--json", action="store_true", help="show recomputed measurements as JSON")
    args = parser.parse_args()
    try:
        from recue.live.pressure import stimulus
        raw = recompute(args.directory, stimulus()[0])
        compare(raw, json.loads((args.directory / "summary.json").read_text(encoding="utf-8")))
    except READ_ERRORS + (ImportError,) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(raw, ensure_ascii=False, indent=2, allow_nan=False) if args.json else
          "PASS: 12 pressure replays agree on costs, notifications, expired targets and chat/edit latency.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
