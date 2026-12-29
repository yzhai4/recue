#!/usr/bin/env python3
"""Recount L4's confirm/fresh streams. Offline, Python 3.9+.

python3 tools/confirm-crosscheck.py RESULTS [--json]
Only metadata, input generators, raw traces and the fresh sentence annotations
are used to reconstruct the results. summary.json is compared last.
"""

import argparse
import gzip
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

sys.dont_write_bytecode = True
from recount import BLOCKS, READ_ERRORS, catalog, rebuild, require, score
from recue.live.adapter import INDEX_PROMPT, SYMPTOM
from recue.live.client import request_hash

ARMS = {"confirm": ("direct", "recue", "screen", "verify", "guarded", "single"),
        "fresh": ("direct", "recue", "screen", "guarded")}
SCREEN_SINGLE = {"screen", "guarded", "single"}
VERIFY = {"verify", "guarded"}
ANNOTATIONS = Path(__file__).with_name("fresh-annotations.json")


def fresh_catalog(positive):
    from recue.live.confirmation import fresh_build, fresh_id

    require(isinstance(positive, list) and len(positive) == 24
            and all(isinstance(t, str) and t.strip() and len(t.splitlines()) == 1 for t in positive)
            and len(set(positive)) == 24, "expected 24 independently annotated sentences")
    marked = set(positive)
    observed, cases = set(), {}
    for i in range(12):
        for branch in "ABC":
            events = fresh_build(i, branch)[0]
            mode, goals = rebuild(e for e in events if e.source != "office")
            require(mode == branch, "wrong edit policy")
            for e in events:
                if e.source == "office" and e.project == "松林" and e.body in marked:
                    observed.add(e.body)
                    key = (e.project, e.job, "build_failed", "p1", (e.ref,))
                    goals.setdefault(key, (e.t, e.t + 4000))
            raw = json.dumps([asdict(e) for e in events], sort_keys=True,
                             ensure_ascii=False, separators=(",", ":")).encode()
            cases[fresh_id(i, branch)] = (events, mode, goals, hashlib.sha256(raw).hexdigest())
    require(len(cases) == 36 and observed == marked, "fresh input or annotation mismatch")
    return cases


def decode(raw, kept, n):
    """Map the model's one-based answer back to the original batch positions."""
    labels = ["N"] * n
    if kept:
        normalized = raw.strip().replace("，", ",").replace("、", ",")
        if normalized != "0":
            if not re.fullmatch(r"[1-9](?:\s*,\s*[1-9])*", normalized):
                return "?"
            selected = [int(s) for s in normalized.split(",")]
            if max(selected) > len(kept) or len(set(selected)) != len(selected):
                return "?"
            for pos in selected:
                labels[kept[pos - 1]] = "F"
    return "".join(labels)


def office(c, arm, items, first, predicate=SYMPTOM):
    n = len(items)
    require(n == 1 or (first and arm not in ("direct", "single") and 2 <= n <= 6
                       and all(e.channel == "group" for e in items)), "invalid batch")
    filter_group = first and arm != "direct" and (n > 1 or arm in SCREEN_SINGLE)
    kept = [j for j, e in enumerate(items)
            if not filter_group or e.channel == "bot" or predicate.search(e.body)]
    require(c["kept"] == kept and all(type(j) is int for j in c["kept"]), "wrong filter positions")
    if not kept:
        require(c["finish"] == "local" and c["prompt"] == c["output"] == 0 and
                all(c[k] is None for k in ("request", "raw", "first", "server_ms", "cached")),
                "invalid zero-cost decision")
    else:
        lines = "\n".join(f"{j}. {items[k].body}" for j, k in enumerate(kept, 1))
        digest = request_hash((INDEX_PROMPT, lines, 4 + 2 * len(kept)))
        require(c["finish"] in ("stop", "length") and c["request"] == digest,
                "model request differs from reconstructed prompt")
    require(c["text"] == decode(c["raw"], kept, n), "reply does not match retained positions")
    return kept


def followup(c, parent, confirm, row_end):
    require(parent["seq"] < c["seq"] and parent["start"] <= parent["end"] <= parent["applied"]
            <= c["start"] <= c["end"] <= c["applied"] <= row_end, "invalid parent/child clocks")
    if confirm:
        require(type(c["parent"]) is int and c["parent"] == parent["seq"], "wrong confirmation parent")
        require(type(c["prompt"]) is int and c["prompt"] > 0 and type(c["output"]) is int
                and c["output"] >= 0 and c["cached"] in (0, None)
                and isinstance(c["server_ms"], list) and len(c["server_ms"]) == 2,
                "missing independent confirmation usage")
        if c["raw"].strip():
            require(c["start"] <= c["first"] <= c["end"], "invalid confirmation first content")


def audit_calls(row, events, predicate=SYMPTOM):
    arm = row["arm"]
    by_id = {e.id: e for e in events}
    release = {e.id: at for e, at in zip(events, row["arrivals"])}
    require(all(e.t <= release[e.id] <= row["end"] for e in events), "invalid input clock")
    calls = sorted(row["calls"], key=lambda c: c["seq"])
    require([c["seq"] for c in calls] == list(range(len(calls))), "gap or duplicate call sequence")
    expected, direct, extra, base = {}, {}, [], []
    gated, evidence = {}, {}
    for c in calls:
        confirm, retry = c.get("confirm", False), c["retry"]
        require(type(confirm) is bool and type(retry) is bool and not (confirm and retry)
                and (confirm or c.get("parent") is None),
                "invalid confirmation/retry flags")
        first = not (confirm or retry)
        items = [by_id[k] for k in c["ids"]]
        require(items, "empty call")
        require(max(release[e.id] for e in items) <= c["start"] <= c["end"] <= c["applied"]
                <= row["end"], "call before input release or inconsistent completion clocks")
        if not confirm:
            # The L2 scorer understands only first passes and malformed retries.
            # Give it a contiguous private view, then bill confirmations separately.
            base.append(dict(c, seq=len(base)))
        if c["kind"] != "route" or any(e.source != "office" for e in items):
            require(first and len(items) == 1 and items[0].source != "office"
                    and c["finish"] != "local", "invalid non-office call")
            continue

        kept = office(c, arm, items, first, predicate)
        if not first:
            parent = expected.pop((confirm, items[0].id), None)
            require(parent is not None, "extra, recursive or untriggered follow-up")
            followup(c, parent, confirm, row["end"])
            if confirm:
                extra.append(c)
        if arm == "direct":
            direct[items[0].id] = (c["request"], c["prompt"])
        if c["text"] == "?":
            if first and len(items) > 1:
                for e in items:
                    expected[False, e.id] = c
            for e in items:
                evidence[e.ref] = "invalid_confirmation" if confirm else "invalid_reply"
            continue

        for j, e in enumerate(items):
            if c["text"][j] != "F":
                evidence[e.ref] = ("confirmation_rejected" if confirm else
                                   "filtered" if j not in kept else "classified_negative")
            elif first and arm in VERIFY and len(kept) > 1:
                require(e.channel == "group", "non-group confirmation")
                expected[True, e.id] = c
                gated[e.ref] = (e.job, None)
            else:
                if confirm:
                    gated[e.ref] = (e.job, c["applied"])
                evidence[e.ref] = "positive"
    require(not expected, f"{len(expected)} missing confirmations or retries")
    for a in row["alerts"] + row["expired"]:
        require(0 <= a["t"] <= row["end"], "receipt outside replay")
        for ref, (job, approved) in gated.items():
            if ref in a["refs"] or ref == a["incident"] or job == a["job"]:
                require(approved is not None and approved <= a["t"], "unconfirmed or premature receipt")
    return base, extra, direct, evidence


def receipt_key(a):
    return (a["project"], a["job"], a["claim"], a["rule"], tuple(sorted(a["refs"])), a["incident"])


def notifications(row, events, goals, evidence):
    failure_refs = {e.ref for e in events if e.source in ("office", "host")}
    pending = {}
    for key, window in goals.items():
        incidents = failure_refs.intersection(key[-1])
        require(len(incidents) == 1, "ambiguous incident")
        pending[key + (incidents.pop(),)] = window
    false, delays = Counter(), []
    for a in row["alerts"]:
        key = receipt_key(a)
        require(math.isfinite(a["t"]), "bad receipt time")
        if key in pending and pending[key][0] <= a["t"] <= pending[key][1]:
            delays.append(a["t"] - pending.pop(key)[0])
        else:
            false[key] += 1
    expired = {receipt_key(a) for a in row["expired"]
               if receipt_key(a) in pending and a["t"] > pending[receipt_key(a)][1]}
    reasons = {}
    for key in pending:
        outcome = evidence.get(key[-1], "no_matching_receipt")
        reasons[key] = "expired" if key in expired else (
            "positive_without_timely_receipt" if outcome == "positive" else outcome)
    return reasons, false, delays


def replay(row, case, pair, predicate=SYMPTOM):
    arm = row["arm"]
    method = {"direct": "direct", "single": "filtered"}.get(arm, "recue")
    require(row["method"] == method and (row["rep"], row["slots"]) == pair,
            "wrong scheduler, repetition or capacity")
    base, extra, direct, evidence = audit_calls(row, case[0], predicate)
    # All optimized arms have the same billable input coverage as L2 ReCue.
    # Score receipts below with their explicit source incident and time window.
    counts, times = score(dict(row, calls=base, alerts=[]), case,
                          "direct" if arm == "direct" else "recue", pair[1])
    counts.update(confirmations=len(extra), confirmation_tokens=sum(c["prompt"] + c["output"] for c in extra),
                  calls=len(extra), prompt=sum(c["prompt"] for c in extra), output=sum(c["output"] for c in extra))
    missed, false, times["alert"] = notifications(row, case[0], case[2], evidence)
    counts["alerts"], counts["false"], counts["missed"] = len(row["alerts"]), sum(false.values()), len(missed)
    counts["exact"] = int(not missed and not false)
    require(counts["prompt"] + counts["output"] ==
            sum(c["prompt"] + c["output"] for c in row["calls"] if c["finish"] != "local"),
            "raw usage and separated charges disagree")
    return dict(counts=counts, times=times, missed=missed, false=false, direct=direct, checks=extra,
                rejected=sum(c["text"] != "F" for c in extra))


def quantify(samples):
    ordered = sorted(samples)
    n = len(ordered)
    result = {"n": n}
    for p in (50, 95):
        result[f"p{p}"] = round(ordered[(n * p - 1) // 100], 3) if n else None
    return result


def combine(rows):
    counts, times = Counter(), defaultdict(list)
    for row in rows:
        counts.update(row["counts"])
        for key, values in row["times"].items():
            times[key].extend(values)
    require(counts["runs"] == 72 and len(times["applied"]) == 216, "incomplete per-arm observations")
    data = {k: counts[k] for k in ("runs", "calls", "retries", "local_batches", "prompt", "output",
                                   "confirmations", "confirmation_tokens")}
    data.update(tokens=counts["prompt"] + counts["output"], required=counts["targets"],
                hit=len(times["alert"]), visible=counts["alerts"], false=counts["false"],
                miss=counts["missed"], exact=counts["exact"], edit_ok=counts["edit_correct"],
                ms={k: quantify(times[v]) for k, v in (("chat_ttft", "first"),
                    ("chat_complete", "applied"), ("edit_complete", "edit"), ("alert", "alert"))})
    require(data["hit"] + data["miss"] == data["required"] and data["hit"] + data["false"] == data["visible"],
            "unbalanced notification counts")
    return data


def pair(rows, reference):
    # Match the same segment and stream first. False deliveries are a multiset:
    # a second identical popup is still another interruption.
    delta = Counter()
    examples = []
    for (block, name), row in rows.items():
        other = reference[block, name]
        before, after = set(other["missed"]), set(row["missed"])
        added = row["false"] - other["false"]
        removed = other["false"] - row["false"]
        delta.update(both_hit=row["counts"]["targets"] - len(before | after),
                     recovered=len(before - after), new_miss=len(after - before),
                     both_miss=len(before & after), new_false=sum(added.values()),
                     removed_false=sum(removed.values()))
        for key in sorted(after - before):
            examples.append(dict(block=block, scenario=name, change="new_miss",
                                 identity=key, evidence=row["missed"][key]))
        for key in sorted(before - after):
            examples.append(dict(block=block, scenario=name, change="recovered", identity=key))
        for change, multiset in (("new_false",added), ("removed_false",removed)):
            for key, count in sorted(multiset.items()):
                examples.append(dict(block=block, scenario=name, change=change, identity=key, count=count))
    return dict(delta, examples=examples)


def recount(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    study = manifest["study"]
    require(study in ARMS and not manifest.get("smoke") and manifest.get("rounds", 2) == 2,
            "expected confirm/fresh formal two-round manifest")
    arms = ARMS[study]
    if study == "fresh":
        annotations = ANNOTATIONS.read_bytes()
        cases = fresh_catalog(json.loads(annotations))
    else:
        cases = catalog(True)
    if "scenarios" in manifest:
        registry = manifest["scenarios"]
        require(registry.keys() == cases.keys(), "manifest stream set")
        for name, (events, _, _, digest) in cases.items():
            require(registry[name]["inputs"] == digest and registry[name]["count"] == len(events),
                    f"{name} manifest input mismatch")
    require({p.name for p in directory.glob("r*-n*.jsonl.gz")} ==
            {key + ".jsonl.gz" for key in BLOCKS}, "expected four L4 segments")

    pooled = defaultdict(dict)
    for block, spec in BLOCKS.items():
        seen = defaultdict(dict)
        with gzip.open(directory / (block + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
            for line_no, line in enumerate(stream, 1):
                try:
                    row = json.loads(line)
                    arm, name = row["arm"], row["scenario"]
                    require(arm in arms and name in cases and arm not in seen[name],
                            "unknown or duplicate replay")
                    seen[name][arm] = replay(row, cases[name], spec)
                except READ_ERRORS as exc:
                    raise ValueError(f"{block} line {line_no}: {exc}") from exc
        for name in cases:
            group = seen[name]
            require(set(group) == set(arms), f"{block} {name} incomplete arm coverage")
            direct = group["direct"]["direct"]
            for arm, result in group.items():
                for call in result.pop("checks"):
                    require(direct[call["ids"][0]] == (call["request"], call["prompt"]),
                            f"{block} {name} {arm} confirmation differs from its direct request")
                result.pop("direct")
                pooled[spec[1], arm][block, name] = result

    slots, diagnostics = {}, {}
    for capacity in (1, 2):
        measures = {arm: combine(pooled[capacity, arm].values()) for arm in arms}
        baseline = measures["direct"]["tokens"]
        extra = {}
        for arm, m in measures.items():
            m["saved_pct"] = 100 * (1 - m["tokens"] / baseline)
            rows = pooled[capacity, arm]
            extra[arm] = dict(at_least_80_pct=5 * m["tokens"] <= baseline,
                              recall=m["hit"] / m["required"] if m["required"] else None,
                              false_rate=m["false"] / m["visible"] if m["visible"] else None,
                              rejected_confirmations=sum(r["rejected"] for r in rows.values()),
                              chat_answer_match=sum(r["counts"]["answer_ok"] for r in rows.values()),
                              missed_evidence=Counter(v for r in rows.values() for v in r["missed"].values()),
                              vs={base: pair(rows, pooled[capacity, base])
                                  for base in ("direct", "recue") if base != arm})
        slots[str(capacity)] = {"all": measures}
        diagnostics[str(capacity)] = extra
    result = dict(study=study, runs=sum(map(len, pooled.values())), slots=slots, diagnostics=diagnostics,
                  total=sum(m["tokens"] for slot in slots.values() for m in slot["all"].values()))
    if study == "fresh":
        result["annotations_sha256"] = hashlib.sha256(annotations).hexdigest()
    return result


def compare(raw, published, path):
    if isinstance(raw, dict):
        for k, v in raw.items():
            require(k in published, f"missing {path}.{k}")
            compare(v, published[k], path + "." + k)
        return
    equal = abs(raw - published) < 0.000051 if path.endswith(".saved_pct") else raw == published
    require(equal, f"{path}: recomputed {raw!r}, published {published!r}")


def check(result, summary):
    study = result["study"]
    require(result["runs"] == summary["runs"] == 144 * len(ARMS[study]), "run count mismatch")
    compare(result["slots"], summary["slots"], "slots")
    for n, slot in summary["slots"].items():
        require(n in result["slots"] and set(slot["all"]) == set(ARMS[study]), "extra slot or arm")
    total = sum(m["tokens"] for slot in summary["slots"].values() for m in slot["all"].values())
    require(result["total"] == total, "grand token total")
    if "total" in summary:
        require(summary["total"] == total, "published total differs from grouped charges")


def compare_pairs(result, recorded, candidate="guarded"):
    """Check every changed incident, not just a matching overall count."""
    require(recorded["study"] == result["study"], "paired report from different study")
    changes = {"new_miss":"lost","recovered":"gained","new_false":"new_false","removed_false":"fixed_false"}
    for n, arms in result["diagnostics"].items():
        group = recorded["slots"][n]["all"]
        require(group["token_pass"] == arms[candidate]["at_least_80_pct"], "budget status")
        for ref, counted in arms[candidate]["vs"].items():
            claimed = group["vs"][ref]
            for a,b in {**changes, "both_hit":"both", "both_miss":"neither"}.items():
                require(counted[a] == claimed[b],f"paired {b} count differs in {n}/{ref}")
            expected, saved = Counter(), Counter()
            for x in counted["examples"]:
                expected[(x["block"],x["scenario"],changes[x["change"]],*x["identity"])] += x.get("count",1)
            for x in claimed["changes"]:
                block = f"r{x['rep']}-n{n}"
                saved[block,x["scene"],x["change"],x["project"],x["task"],x["claim"],
                      x["rule"],tuple(sorted(x["refs"])),x["incident"]] += 1
            require(expected == saved,f"paired identities differ in {n}/{ref}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--paired",action="store_true",help="also verify the per-incident paired.json")
    parser.add_argument("--json", action="store_true", help="include measurements and paired counterexamples")
    args = parser.parse_args()
    try:
        result = recount(args.directory)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        check(result, json.loads((args.directory / "summary.json").read_text(encoding="utf-8")))
        if args.paired:
            compare_pairs(result,json.loads((args.directory/"paired.json").read_text(encoding="utf-8")))
    except READ_ERRORS + (ImportError,) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        print(f"PASS: {result['study']}, {result['runs']} replays. "
              "Confirmation chains, costs, notifications and latency agree.")
        if args.paired:
            print("PASS: every changed obligation and false delivery matches paired.json.")
        for n, slot in result["slots"].items():
            m = slot["all"]["guarded"]
            print(f"slots={n} guarded: {m['confirmations']} checks, "
                  f"{m['confirmation_tokens']} confirmation tokens, {m['saved_pct']:.4f}% saved")
            for arm, comparison in result["diagnostics"][n]["guarded"]["vs"].items():
                print(f"  vs {arm}: {comparison['new_miss']} new misses, "
                      f"{comparison['new_false']} new false alerts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
