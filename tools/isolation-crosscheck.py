#!/usr/bin/env python3
"""Offline L3 cross-check. Python 3.9+, no model or server.

python3 tools/isolation-crosscheck.py results/isolation-v1 [--json]
Place third-annotations.json (24 independently marked sentences) beside this
script. The published summary is opened only after all four segments are scored.
"""

import argparse
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

sys.dont_write_bytecode = True
from recount import BLOCKS, READ_ERRORS, match, rebuild, require, score

METHODS = {"direct": "direct", "recue": "recue", "pooled": "recue", "isolated": "filtered"}
ANNOTATIONS = Path(__file__).with_name("third-annotations.json")


def catalog(positive):
    from recue.live.isolation import build, case_id

    require(isinstance(positive, list) and len(positive) == 24
            and all(isinstance(t, str) and t.strip() and len(t.splitlines()) == 1 for t in positive)
            and len(set(positive)) == 24, "expected 24 distinct positive sentences")
    marked = set(positive)
    observed, cases = set(), {}
    for i in range(12):
        for branch in "ABC":
            events = build(i, branch)[0]
            # Only assignment, telemetry and edits go to the older tool.
            # No L3 sentence is ever classified using L1/L2 annotations.
            mode, goals = rebuild(e for e in events if e.source != "office")
            require(mode == branch, "unexpected edit wording")
            for e in events:
                if e.source == "office" and e.project == "松林" and e.body in marked:
                    observed.add(e.body)
                    key = (e.project, e.job, "build_failed", "p1", (e.ref,))
                    # Redelivery cannot reset a failure's time window.
                    goals.setdefault(key, (e.t, e.t + 4000))
            raw = json.dumps([asdict(e) for e in events], sort_keys=True,
                             ensure_ascii=False, separators=(",", ":")).encode()
            cases[case_id(i, branch)] = (events, mode, goals, hashlib.sha256(raw).hexdigest())
    require(len(cases) == 36, "expected 36 distinct L3 streams")
    require(marked == observed, f"{len(marked - observed)} annotations absent from subscribed L3 inputs")
    return cases


def candidates(row, case):
    """Use recorded positions, without running either online candidate filter."""
    arm = row["arm"]
    events = {e.id: e for e in case[0]}
    first, ever, batched, retries = set(), set(), set(), []
    for c in row["calls"]:
        if c["kind"] != "route":
            continue
        items = [events[k] for k in c["ids"]]
        n = len(items)
        local = c["finish"] == "local"
        if any(e.source != "office" for e in items):
            require(arm == "direct" and n == 1 and not local and not c["retry"],
                    "unexpected non-office route")
            continue
        require(n == 1 or (arm in ("recue", "pooled") and 2 <= n <= 6 and
                           all(e.channel == "group" for e in items)), "invalid office batch")
        kept = c["kept"]
        require(isinstance(kept, list) and all(type(k) is int and 0 <= k < n for k in kept)
                and kept == sorted(set(kept)) and local == (not kept), "invalid retained positions")
        if arm == "direct" or (arm == "recue" and n == 1) or items[0].channel == "bot":
            require(kept == [0], "bypassed a mandatory office request")
        if local:
            require(all(c.get(k) is None for k in ("request", "server_ms", "first", "raw")),
                    "local task has model evidence")
        selected = {items[k].ref for k in kept}
        ever.update(selected)
        if c["retry"]:
            require(n == 1, "expected single-message retry")
            retries.append(items[0].id)
        else:
            first.update(selected)
            if n > 1:
                batched.update(c["ids"])
    require(len(retries) == len(set(retries)) and set(retries) <= batched,
            "duplicate retry or no original batch")
    return first, ever


def replay(row, case, pair):
    arm = row["arm"]
    require(arm in METHODS and row["method"] == METHODS[arm], "wrong scheduler for arm")
    require((row["rep"], row["slots"]) == pair, "wrong repetition or capacity")
    first, ever = candidates(row, case)
    # score's method argument selects the accounting path. All three optimized
    # arms deduplicate the same inputs and may finish work without an HTTP call.
    counts, times = score(row, case, "direct" if arm == "direct" else "recue", pair[1])
    goals = case[2]
    hits = {(a["project"], a["job"], a["claim"], a["rule"], tuple(sorted(a["refs"])))
            for a in row["alerts"] if match([a], goals)[0]}
    require(len(hits) == len(times["alert"]), "notification accounting mismatch")
    return counts, times, first, ever, hits


def paired_diagnostics(results, goals):
    require(results["pooled"][2] == results["isolated"][2],
            "pooled and isolated retained different first-pass candidates")
    direct_hits = results["direct"][4]
    builds = {k for k in goals if k[2] == "build_failed"}
    for counts, _, first, ever, hits in results.values():
        unreviewed = {k for k in builds if k[-1][0] not in ever}
        counts.update(screened_first=sum(k[-1][0] not in first for k in builds),
                      never_submitted=len(unreviewed),
                      direct_hit_never_submitted=len(unreviewed & direct_hits),
                      lost_vs_direct=len(direct_hits - hits), gained_vs_direct=len(hits - direct_hits))


def quantiles(samples):
    n = len(samples)
    ordered = sorted(samples)
    result = {"n": n}
    for p in (50, 95):
        result[f"p{p}"] = round(ordered[(n * p - 1) // 100], 3) if n else None
    return result


def summarize(rows):
    totals, delays = Counter(), defaultdict(list)
    for counts, times in rows:
        totals.update(counts)
        for kind, samples in times.items():
            delays[kind].extend(samples)
    require(totals["runs"] == 72 and len(delays["applied"]) == 216, "incomplete slot/arm")
    hits = len(delays["alert"])
    data = {k: totals[k] for k in ("runs", "calls", "local_batches", "retries", "prompt", "output")}
    data.update(tokens=totals["prompt"] + totals["output"], visible=totals["alerts"],
                required=totals["targets"], hit=hits, false=totals["false"], miss=totals["missed"],
                exact=totals["exact"], edit_ok=totals["edit_correct"],
                ms={k: quantiles(delays[v]) for k, v in (("chat_ttft", "first"),
                    ("chat_complete", "applied"), ("edit_complete", "edit"), ("alert", "alert"))})
    extra = {k: totals[k] for k in ("screened_first", "never_submitted", "direct_hit_never_submitted",
                                    "lost_vs_direct", "gained_vs_direct")}
    extra.update(recall=hits / data["required"] if data["required"] else None,
                 false_rate=data["false"] / data["visible"] if data["visible"] else None)
    return data, extra


def recount(directory):
    annotations = ANNOTATIONS.read_bytes()
    cases = catalog(json.loads(annotations))
    require({p.name for p in directory.glob("r*-n*.jsonl.gz")} ==
            {key + ".jsonl.gz" for key in BLOCKS}, "expected four L3 segments")
    pooled, total = defaultdict(list), 0
    for key, pair in BLOCKS.items():
        by_stream = defaultdict(dict)
        with gzip.open(directory / (key + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    row = json.loads(line)
                    name, arm = row["scenario"], row["arm"]
                    require(name in cases and arm not in by_stream[name], "unknown or repeated replay")
                    by_stream[name][arm] = replay(row, cases[name], pair)
                    total += sum(c["prompt"] + c["output"] for c in row["calls"]
                                 if c["finish"] != "local")
                except READ_ERRORS as exc:
                    raise ValueError(f"{key} line {line_no}: {exc}") from exc
        for name, case in cases.items():
            group = by_stream[name]
            require(group.keys() == METHODS.keys(), f"{key} {name} missing arm")
            paired_diagnostics(group, case[2])
            for arm, results in group.items():
                pooled[pair[1], arm].append(results[:2])

    slots, diagnostics = {}, {}
    for capacity in (1, 2):
        measures, extra = {}, {}
        for arm in METHODS:
            measures[arm], extra[arm] = summarize(pooled[capacity, arm])
        for result in measures.values():
            result["saved_pct"] = 100 * (1 - result["tokens"] / measures["direct"]["tokens"])
        slots[str(capacity)] = {"all": measures}
        diagnostics[str(capacity)] = extra
    require(total == sum(m["tokens"] for s in slots.values() for m in s["all"].values()),
            "raw charges differ from grouped totals")
    return dict(runs=sum(map(len, pooled.values())), slots=slots, total=total, diagnostics=diagnostics,
                annotations_sha256=hashlib.sha256(annotations).hexdigest())


def compare(actual, published, path):
    if isinstance(actual, dict):
        for k, v in actual.items():
            require(k in published, f"missing {path}.{k}")
            compare(v, published[k], path + "." + k)
        return
    equal = abs(actual - published) < 0.000051 if path.endswith(".saved_pct") else actual == published
    require(equal, f"{path}: independent {actual!r}, published {published!r}")


def check(report, summary):
    require(report["runs"] == summary["runs"] == 576, "expected 576 L3 replays")
    compare(report["slots"], summary["slots"], "slots")
    for n, slot in summary["slots"].items():
        require(n in report["slots"] and slot["all"].keys() == METHODS.keys(), "unexpected slot or arm")
    total = sum(m["tokens"] for slot in summary["slots"].values() for m in slot["all"].values())
    require(report["total"] == total, "grand token total")
    if "total" in summary:
        require(summary["total"] == total, "published total differs from method charges")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--json", action="store_true", help="print independent measurements and diagnostics")
    args = parser.parse_args()
    try:
        report = recount(args.directory)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        check(report, json.loads((args.directory / "summary.json").read_text(encoding="utf-8")))
    except READ_ERRORS + (ImportError,) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        print(f"PASS: {report['runs']} L3 replays, {report['total']} tokens. "
              "Costs, notifications, chat/edit latency and paired candidate checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
