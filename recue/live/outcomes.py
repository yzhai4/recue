"""Post-hoc paired alert audit. Never consulted by the running agent."""

from collections import Counter, defaultdict

from . import isolation, transfer
from .analysis import distribution, read_json, require, verified_rows
from .cases import build


def pair_scores(candidate, reference):
    """Pair by the same obligation. Compare delays only when both answered it."""
    require(candidate.keys() == reference.keys(), "unpaired notification targets")
    counts = Counter()
    differences = []
    for key, new in candidate.items():
        old = reference[key]
        if new is None:
            counts["neither" if old is None else "lost"] += 1
        elif old is None:
            counts["gained"] += 1
        else:
            counts["both"] += 1
            counts["earlier"] += new < old
            differences.append(new-old)
    return {**{k:counts[k] for k in ("both", "gained", "lost", "neither", "earlier")},
            "ms":{"change":distribution(differences)}}


def initial_screen(run, by_id, important):
    """Measure actual first-pass positions, without guessing which rows the model saw."""
    counts = Counter()
    for call in run["calls"]:
        if call["kind"] != "route" or call["retry"] or len(call["ids"]) < 2:
            continue
        require(len(set(call["kept"])) == len(call["kept"]), "duplicate kept position")
        for pos, key in enumerate(call["ids"]):
            signal = by_id[key]
            require(signal.channel == "group", "screen outside ordinary messages")
            hidden = pos not in call["kept"]
            counts["batch_rows"] += 1
            counts["skipped"] += hidden
            if signal.ref in important:
                counts["important"] += 1
                counts["hidden"] += hidden
    return counts


def compare(path, summary):
    """Use the checked issue ledger, then reconcile all marginal counts with the report."""
    errors = defaultdict(list)
    for x in read_json(path/"issues.json"):
        errors[x["slots"], x["rep"], x["scenario"], x["method"]].append(x)
    timings = defaultdict(dict)
    screens = defaultdict(Counter)
    distinct_errors = defaultdict(set)
    second = summary["study"] == "transfer"
    third = summary["study"] == "isolation"
    candidate = "isolated" if third else "recue"
    stream = isolation.build if third else transfer.build if second else build
    for run, i, b in verified_rows(path, read_json(path/"manifest.json"), read_json(path/"complete.json")):
        arm = run.get("arm", run["method"])
        if arm not in ("direct", "recue", "indexed", "filtered", "isolated", "pooled"):
            continue
        n, rep, scene = run["slots"], run["rep"], run["scenario"]
        events, truth = stream(i, b)
        by_id = {e.id:e for e in events}
        bad = errors[n, rep, scene, arm]
        missed = {x["job"] for x in bad if x["type"] == "miss"}
        for x in bad:
            if x["type"] == "false":
                distinct_errors[n, arm].add(by_id[x["refs"][-1]].body)
        if second and arm == "recue":
            important = {g["refs"][-1] for g in truth["goals"]}
            screens[n].update(initial_screen(run, by_id, important))
        for goal in truth["goals"]:
            job = goal["job"]
            ident = (rep, scene, job, tuple(goal["refs"]), goal["start"], goal["deadline"])
            bucket = timings[n, arm]
            require(ident not in bucket, "repeated obligation in one run")
            valid = [x["t"] for x in run["alerts"]
                     if x["job"] == job and x["incident"] == goal["refs"][-1]
                     and all(x[k] == goal[k] for k in ("refs", "rule", "claim", "project"))
                     and goal["start"] <= x["t"] <= goal["deadline"]]
            require(bool(valid) == (job not in missed), "receipt differs from issue ledger")
            bucket[ident] = None if not valid else valid[0]-goal["start"]
    pairs = {}
    for n in (1, 2):
        groups = summary["slots"][str(n)]["all"]
        actual = timings[n, candidate]
        refs = ("direct","pooled","recue") if third else ("direct", "indexed" if second else "filtered")
        for ref in refs:
            stats = pair_scores(actual, timings[n, ref])
            require(len(actual) == groups[candidate]["required"] == groups[ref]["required"]
                    and stats["both"] + stats["gained"] == groups[candidate]["hit"]
                    and stats["both"] + stats["lost"] == groups[ref]["hit"],
                    "paired and pooled hit counts differ")
            pairs[n, ref] = stats
        if second:
            require(screens[n]["skipped"] == groups[candidate].get("screened", 0),
                    "different count of first-pass screened rows")
        screens[n]["false_texts"] = len(distinct_errors[n, candidate])
        screens[n]["direct_false_texts"] = len(distinct_errors[n, "direct"])
    return pairs, screens
