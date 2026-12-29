"""Export the reviewed local run, not model files or server logs, for the static report."""

import argparse
import json
from pathlib import Path

from . import confirmation, isolation, topic_probe, transfer
from .analysis import read_json, require, verified_rows
from .cases import PROFILES, build, cases
from .minute import paired_windows

PUBLIC = Path("results")
OUTPUT = Path("docs/metrics.js")


def lanes(run, by_id):
    """Pack actual client intervals for display. Lane numbers are not server IDs."""
    until = [0.0]*run["slots"]
    result = []
    for c in sorted(run["calls"], key=lambda x:x["start"]):
        if c["finish"]=="local":
            continue
        lane = min(range(len(until)), key=until.__getitem__)
        require(until[lane]<=c["start"]<=c["end"],"overlapping client requests")
        until[lane] = c["end"]
        event = by_id[c["ids"][0]]
        role = ("check" if c.get("confirm") else "retry" if c["retry"] else
                c["kind"] if c["kind"]!="route" else "bot" if event.channel=="bot" else "event")
        ids = c["ids"]
        if "kept" in c and event.source=="office":
            ids = [ids[k] for k in c["kept"]]
        jobs = "、".join(by_id[i].job or i for i in ids)
        result.append([round(c["start"],3),round(c["end"],3),lane,role,
                       c["prompt"],c["output"],jobs])
    return result


def detail(run, events, truth, mistakes):
    """A per-flow view of the exact goals, mistakes and chat responses."""
    by_id = {s.id:s for s in events}
    calls = run["calls"]
    missed = {x["job"] for x in mistakes if x["type"] == "miss"}
    false = {x["job"] for x in mistakes if x["type"] == "false"}

    def item(job, key, start, delivered):
        signal = by_id[key]
        decisions = []
        for call in calls:
            if call["kind"] != "route":
                continue
            for pos, ident in enumerate(call["ids"]):
                if by_id[ident].ref == key:
                    if "arm" in run and signal.source == "office":
                        kept = call["kept"]
                        if pos in kept:
                            stage = "confirm" if call.get("confirm") else "retry" if call["retry"] else "first"
                            decisions.append([call["raw"], kept.index(pos)+1, len(kept),stage])
                        else:
                            decisions.append([None, pos+1, len(call["ids"])])
                    else:
                        decisions.append([call["text"], pos+1, len(call["ids"])])
        # Identical retransmissions need only one explanation in the viewer.
        labels = list(dict.fromkeys(tuple(d) for d in decisions))
        expired = any(a["job"] == job for a in run["expired"])
        return dict(job=job, source=signal.channel, message=signal.body, labels=labels,
                    delay=None if delivered is None else round(delivered-start, 3),
                    status="false" if job in false else "late" if expired else
                    "miss" if job in missed else "hit")

    alerts = {a["job"]:a["t"] for a in run["alerts"]}
    items = [item(g["job"], g["refs"][-1], g["start"], alerts.get(g["job"]))
             for g in truth["goals"]]
    for x in mistakes:
        if x["type"] == "false":
            ref = x["refs"][-1]
            items.append(item(x["job"], ref, by_id[ref].t, x["t"]))
    answers = []
    for c in calls:
        if c["kind"] == "chat":
            q = by_id[c["ids"][0]]
            answers.append([q.body, c["text"], None if c["first"] is None else
                            round(c["first"]-q.t, 3), round(c["applied"]-q.t, 3)])
    checks = []
    for c in calls:
        if c.get("confirm"):
            x = by_id[c["ids"][0]]
            checks.append(dict(job=x.job, text=x.body, confirmed=c["text"]=="F", raw=c["raw"],
                               tokens=c["prompt"]+c["output"], elapsed=round(c["applied"]-x.t,3)))
    return dict(checks=checks,trace=lanes(run,by_id),calls=sum(c["finish"] != "local" for c in calls),
                tokens=sum(c["prompt"]+c["output"] for c in calls),
                mode=run["mode"], edit=by_id[truth["edit"]].body, alerts=items, chat=answers,
                problems=len(mistakes))


def read_study(path):
    spec = read_json(path/"manifest.json")
    done = read_json(path/"complete.json")
    summary = read_json(path/"summary.json")
    issues = read_json(path/"issues.json")
    require(summary["rounds"] == spec["rounds"] == 2, "publication requires both rounds")
    second = summary["study"] == "transfer"
    third = summary["study"] == "isolation"
    fourth = summary["study"] in ("confirm","fresh")
    fresh = summary["study"] == "fresh"
    expected = (576 if fresh else 864) if fourth else 576 if third else 768 if second else 624
    require(summary["runs"] == done["runs"] == expected, "incomplete")
    require(summary["environment"] == spec["environment"], "wrong model")
    inputs = isolation.messages()[0] if third else transfer.messages()[0] if second else cases()
    stream = isolation.build if third else transfer.build if second else build
    methods = isolation.ARMS if third else ("direct", "recue")
    if fourth:
        inputs = confirmation.fresh_messages()[0] if fresh else transfer.messages()[0]
        study = confirmation.FRESH if fresh else confirmation.CONFIRM
        stream, methods = study.build,study.arms
    data = dict(runs=summary["runs"], slots={}, cases=[c["id"] for c in inputs], examples={},
                candidate="guarded" if fourth else "isolated" if third else "recue")
    if fourth:
        changes = read_json(path/"paired.json")["slots"]
        data["changes"] = {n:{k:{col:group["vs"]["direct"][col]
                                 for col in ("lost","gained","new_false","fixed_false")}
                              for k,group in groups.items() if k in ("all", *PROFILES)}
                           for n, groups in changes.items()}
    for n, buckets in summary["slots"].items():
        data["slots"][n] = {k:v for k,v in buckets.items() if k in ("all", *PROFILES)}
    for run, i, b in verified_rows(path, spec, done):
        name = run.get("arm", run["method"])
        if name not in methods:
            continue
        key = f"{run['slots']}-{i}-{b}-{run['rep']}"
        errors = [x for x in issues if x["method"] == name
                  and all(x[k] == run[k] for k in ("slots", "rep", "scenario"))]
        require(name not in data["examples"].setdefault(key, {}), "duplicate matched sample")
        data["examples"][key][name] = detail(run, *stream(i, b), errors)
    for pair in data["examples"].values():
        require(set(pair) == set(methods), "incomplete pair")
        for d in pair.values():
            require(len(d["trace"])==d["calls"] and sum(c[4]+c[5] for c in d["trace"])==d["tokens"],
                    "displayed request count or charge changed")
            require(sum(c[3]=="check" for c in d["trace"])==len(d["checks"]), "missing check")
    return data


def read_probe(path, env):
    """Separate, post-hoc replays. Never put their samples into a fresh-v1 pair."""
    spec, summary = read_json(path/"manifest.json"), read_json(path/"summary.json")
    require(spec["environment"] == summary["environment"] == env and spec["post_hoc"]
            and summary["runs"] == 432 and summary["study"] == "topic-probe", "unexpected probe")
    result = dict(slots={n:values["all"] for n,values in summary["slots"].items()},
                  changes={n:data["all"]["vs"]["guarded"] for n,data in read_json(path/"paired.json")["slots"].items()},
                  examples={})
    mistakes = read_json(path/"issues.json")
    for n,_,rows,events,truth in topic_probe.matched(path,read_json(path/"complete.json")):
        sample = rows["direct"]
        case,b = sample["scenario"].rsplit("-",1)
        catalog = [x["id"] for x in confirmation.fresh_messages()[0]]
        key = f"{n}-{catalog.index(case)}-{b}-{sample['rep']}"
        require(key not in result["examples"], "duplicate probe pair")
        pair = {}
        for arm in ("guarded","topic"):
            row = rows[arm]
            require(row["inputs"] == sample["inputs"] and row["scenario"] == sample["scenario"], "wrong stimulus")
            errors = [x for x in mistakes if all(x[k] == row[k] for k in ("slots","rep","scenario","arm"))]
            value = detail(row,events,truth,errors)
            require(value["calls"] == len(value.pop("trace")), "probe calls")
            pair[arm] = value
        result["examples"][key] = pair
    return result


def export():
    data, env = {}, None
    for name, folder in (("initial","local-v1"),("transfer","transfer-v1"),("isolation","isolation-v1"),
                         ("confirm","confirm-v1"),("fresh","fresh-v1")):
        spec = read_json(PUBLIC/folder/"manifest.json")
        require(name == spec.get("study","initial"), "study order")
        env = env or spec["environment"]
        require(spec["environment"] == env, "must be the same binary and host")
        data[name] = read_study(PUBLIC/folder)
    stress = read_json(PUBLIC/"pressure-v1"/"summary.json")
    require(stress["environment"] == env and stress["study"] == "pressure"
            and stress["runs"] == 12, "different pressure study")
    data["pressure"] = {n:groups["all"] for n,groups in stress["slots"].items()}
    data["pressure"]["minute"] = paired_windows(PUBLIC/"pressure-v1", stress)
    data["fresh"]["probe"] = read_probe(PUBLIC/"topic-probe",env)
    require(data["fresh"]["probe"]["examples"].keys() == data["fresh"]["examples"].keys(),
            "different replay selection in probe")
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return ("// Generated by python3 -m recue.live.dashboard\nconst BENCH = "+raw+";\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    view = export()
    if args.check:
        require(view == OUTPUT.read_bytes(), "stale dashboard")
        print("PASS: measured dashboard matches the archived trials.")
    else:
        OUTPUT.write_bytes(view)


if __name__ == "__main__":
    main()
