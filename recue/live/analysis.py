"""Offline accounting: rebuild prompts, replay receipts and score against scenario keys."""

import csv
import gzip
import io
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import asdict

from . import confirmation, isolation, runner, transfer
from .confirm_runtime import SCREEN, VERIFY, needs_check
from .eligibility import verify_qualified
from .intake import validate
from .adapter import SYMPTOM, verify_call
from .cases import METHODS, PROFILES, build, digest
from .client import SEED, prompts, request_hash
from .runtime import BATCH_MS, BATCH_SIZE, State, accepts_reply, local_action
from .server import WEIGHT_HASH, digest_file, flags


def require(ok, message):
    if not ok:
        raise ValueError(message)


def distribution(samples):
    """Nearest rank. Do not silently turn missing measurements into a zero."""
    values = sorted(samples)
    return dict(n=len(values), **{
        name: round(values[math.ceil(p*len(values))-1], 3) if values else None
        for name, p in [("p50", .50), ("p95", .95), ("p99", .99), ("max", 1)]
    })


def answer_ok(text, target):
    if "job" in target:
        state = re.search(r"oom|内存溢出|内存不足|内存耗尽", text, re.I)
        contradicted = re.search(r"已恢复|已正常|没有发生|未发生|无异常|并未|不是|未出现", text)
        return bool(target["job"] in text and state and not contradicted)
    if "time" in target:
        return re.findall(r"\d{1,2}:\d{2}", text.replace("：", ":")) == [target["time"]]
    numbers = re.findall(r"(\d+)\s*次", text)
    if not numbers:
        numbers = re.findall(r"\d+", text)
    return bool(numbers and int(numbers[-1]) == target["number"])


def trace_check(run, events):
    """Check full admission, charges, overlap, causality and visible trace reconstruction."""
    validate(events)
    method, slots = run["method"], run["slots"]
    require(run["inputs"] == digest([asdict(s) for s in events]), "stream changed")
    arrivals = run["arrivals"]
    require(len(arrivals) == len(events) and arrivals == sorted(arrivals), "arrival log")
    expected, actions = [], Counter()
    state, seen, actions_at, snapshots = State(), set(), {}, {}
    for stamp, event in zip(arrivals, events):
        require(event.t <= stamp <= run["end"], "early or late release")
        duplicate = event.ref in seen
        if not duplicate:
            state.observe(event)
        seen.add(event.ref)
        action = local_action(event, method, duplicate)
        if method == "alone" and event.source != "chat":
            action = "context"
        if action == "model":
            expected.append(event.id)
        actions_at[event.id] = action
        snapshots[event.id] = state.snapshot(event)
        actions[action] += 1
    require(dict(actions) == run["actions"], "admission log")
    by_id = {s.id: s for s in events}
    actual = dict(zip(by_id, arrivals))
    originals, retries, need_retry, spans = [], [], [], []
    calls = run["calls"]
    require(sorted(c["seq"] for c in calls) == list(range(len(calls))), "request id gap")
    require(0 < run["admitted_peak"] <= slots, "admission cap")
    require(len(run["activity"]) == slots+1 and sum(run["activity"])
            and all(type(x) is int and x >= 0 for x in run["activity"]), "no server samples")
    invalid = 0
    workers = []
    retry_after = {}
    confirmation_due = {}
    arm = run.get("arm")
    staged = arm in SCREEN or arm in VERIFY
    for call in calls:
        ids, kind = call["ids"], call["kind"]
        group = [by_id[i] for i in ids]
        require(0 < len(ids) <= BATCH_SIZE, "bad batch")
        require(kind == (group[0].source if group[0].source in ("chat", "edit") else "route"),
                "wrong operation")
        checking = call.get("confirm",False)
        if checking:
            require(arm in VERIFY and not call["retry"] and len(ids)==1
                    and ids[0] in confirmation_due, "unexpected or recursive confirmation")
            serial, released = confirmation_due.pop(ids[0])
            require(call.get("parent") == serial and call["start"] >= released
                    and call["seq"] > serial and call["finish"] != "local", "invalid confirmation")
        else:
            require(call.get("parent") is None, "orphaned confirmation parent")
        if call["retry"]:
            require(len(ids) == 1 and ids[0] in retry_after
                    and retry_after[ids[0]] <= call["start"], "retry before failed batch")
        if len(ids) > 1:
            require(method == "recue" and all(e.channel == "group" for e in group), "illegal batch")
        if (method == "recue" and group[0].channel == "group"
                and not call["retry"] and not checking and len(ids) < BATCH_SIZE):
            require(call["start"] >= group[0].t + BATCH_MS, "partial batch released early")
        if len(ids) > 1:
            require([e.t for e in group] == sorted(e.t for e in group), "group order")
        prompt = prompts(kind, group, snapshots[ids[0]])
        if (arm in SCREEN and len(ids)==1 and group[0].channel=="group"
                and not checking and not call["retry"] and not SYMPTOM.search(group[0].body)):
            require(call["text"]=="N" and call["kept"]==[] and call["finish"]=="local"
                    and call["prompt"]==call["output"]==0 and all(call[k] is None for k in
                    ("raw","first","server_ms","cached","request")), "invalid single screening")
            sent = False
        elif staged:
            sent = verify_call("direct" if checking else "recue",prompt,call)
        elif run.get("arm") in ("isolated","pooled"):
            sent = verify_qualified(prompt, group, call)
        elif "arm" in run:
            sent = verify_call(run["arm"], prompt, call)
        else:
            sent = True
            require(call["request"] == request_hash(prompt), "unmatched model prompt")
            require(call["finish"] != "local", "L1 requires a model receipt")
        require(type(call["prompt"]) is int and type(call["output"]) is int
                and call["prompt"] >= int(sent) and call["output"] >= 0
                and call["cached"] in (None, 0), "usage")
        require(max(actual[i] for i in ids) <= call["start"] <= call["end"]
                <= call["applied"] <= run["end"], "impossible request clock")
        first = call["first"]
        raw = call["raw"] if "arm" in run else call["text"]
        require((first is None and not (raw or "").strip())
                or (first is not None and call["start"] <= first <= call["end"]), "first chunk")
        workers.extend([(call["start"], 1), (call["applied"], -1)])
        if sent:
            spans.extend([(call["start"], 1), (call["end"], -1)])
        if not checking:
            (retries if call["retry"] else originals).extend(ids)
        if arm in VERIFY and len(call["kept"]) > 1:
            check_labels = accepts_reply(kind, call["text"], len(group))
            for item,label in zip(group, check_labels or ""):
                if label=="F":
                    require(item.channel=="group" and item.id not in confirmation_due, "bad check source")
                    confirmation_due[item.id] = call["seq"], call["applied"]
        if kind != "chat" and accepts_reply(kind, call["text"], len(group)) is None:
            invalid += 1
            if len(group) > 1:
                need_retry.extend(ids)
                retry_after.update({key:call["applied"] for key in ids})
    require(not confirmation_due, "missing confirmation")
    require(sorted(originals) == sorted(expected), "missing or duplicate original request")
    require(sorted(retries) == sorted(need_retry) and run["invalid"] == invalid, "retry ledger")
    require(all(c["applied"] <= d["applied"] for c, d in zip(calls, calls[1:])), "apply order")
    current, peak = 0, 0
    for _, change in sorted(spans):
        current += change
        peak = max(peak, current)
    require(current == 0 and peak <= slots, "HTTP concurrency")
    # This lower bound also includes local decisions, from worker start to application.
    # Submission itself has no recorded timestamp. Do not infer its exact time.
    active = 0
    for _, change in sorted(workers):
        active += change
        require(active <= run["admitted_peak"], "observed work exceeds admission cap")
    # Rebuild all decisions using only delivered signals and actual recorded outputs.
    timeline = [(t, 0, i) for i, t in enumerate(arrivals)]
    timeline.extend((c["applied"], 1, i) for i, c in enumerate(calls))
    state = State()
    for t, kind, i in sorted(timeline):
        if not kind:
            item = events[i]
            if item.ref not in state.original:
                state.observe(item)
            if actions_at[item.id] in ("M", "N", "O"):
                state.apply(item, actions_at[item.id])
        else:
            c = calls[i]
            labels = accepts_reply(c["kind"], c["text"], len(c["ids"]))
            for key, label in zip(c["ids"], labels or ""):
                if arm not in VERIFY or not needs_check(arm, by_id[key], label, c):
                    state.apply(by_id[key], label)
        state.commit(t)
    require(state.alerts == run["alerts"] and state.expired == run["expired"]
            and state.mode == run["mode"], "cannot reconstruct receipts")
    return peak


def assess(run, events, truth):
    """Every visible notification counts once, including wrong-scope and late ones."""
    local = sum(c["finish"] == "local" for c in run["calls"])
    stats = Counter(runs=1, events=len(events), calls=len(run["calls"])-local,
                    local_batches=local, invalid=run["invalid"],
                    expired=len(run["expired"]), poll_errors=run["poll_errors"],
                    peak_http=trace_check(run, events))
    stats["peak_server"] = max(i for i, n in enumerate(run["activity"]) if n)
    stats["saturated"] = run["activity"][-1]
    stats["polls"] = sum(run["activity"])
    stats["external"] = sum(e.source not in ("edit", "chat") for e in events)
    stats["batches"] = sum(len(c["ids"]) > 1 for c in run["calls"])
    stats["route_items"] = sum(len(c["ids"]) for c in run["calls"]
                               if c["kind"] == "route" and not c["retry"])
    samples = defaultdict(list)
    failures = []
    by_id = {s.id:s for s in events}
    if run.get("arm") in ("pooled", "isolated"):
        # The same screen applies to every ordinary message, including single rows.
        important = {g["refs"][-1] for g in truth["goals"]}
        for c in run["calls"]:
            if c["kind"] != "route" or c["retry"]:
                continue
            for pos, ident in enumerate(c["ids"]):
                item = by_id[ident]
                if pos == 0 and len(c["kept"]) >= 2:
                    stats["many_requests"] += 1
                if item.channel == "bot":
                    require(pos in c["kept"], "bot was screened")
                elif item.channel == "group":
                    stats["eligible_rows"] += 1
                    stats["screened"] += pos not in c["kept"]
                    stats["screened_goals"] += item.ref in important and pos not in c["kept"]
                    stats["many_goals"] += (item.ref in important and pos in c["kept"]
                                            and len(c["kept"]) >= 2)
    if run.get("arm") in (*SCREEN,"verify"):
        checks = [c for c in run["calls"] if c.get("confirm")]
        stats["confirmations"] = len(checks)
        stats["confirmation_tokens"] = sum(c["prompt"]+c["output"] for c in checks)
        stats["confirmed_positive"] = sum(c["text"] == "F" for c in checks)
        stats["screened_singles"] = sum(len(c["ids"]) == 1 and c["finish"] == "local"
                                         for c in run["calls"])
        stats["actual_multi"] = sum(len(c["kept"])>1 for c in run["calls"])
        stats["screened"] = sum(len(c["ids"])-len(c["kept"]) for c in run["calls"]
                                if not c.get("confirm") and not c["retry"]
                                and by_id[c["ids"][0]].channel=="group")
    samples["arrival_lag"] = [t-e.t for e, t in zip(events, run["arrivals"])]
    samples["drain"] = [run["end"]-events[-1].t]
    samples["queue_peak"] = [run["queue_peak"]]
    for c in run["calls"]:
        kind = c["kind"]
        if run.get("arm") == "recue" and len(c["ids"]) > 1:
            stats["screened"] += len(c["ids"])-len(c["kept"])
        if c["finish"] == "local":
            continue
        stats["prompt"] += c["prompt"]
        stats["output"] += c["output"]
        stats["cache_unknown"] += c["cached"] is None
        stats["truncated"] += c["finish"] == "length"
        stats["retries"] += c["retry"]
        stats["retry_tokens"] += (c["prompt"]+c["output"]) * c["retry"]
        stats["batch_tokens"] += (c["prompt"]+c["output"]) * (len(c["ids"]) > 1)
        stats[kind+"_tokens"] += c["prompt"]+c["output"]
        stats[kind+"_calls"] += 1
        if kind == "route":
            channel = by_id[c["ids"][0]].channel or "voice"
            stats["route_"+channel+"_tokens"] += c["prompt"]+c["output"]
            stats["route_"+channel+"_calls"] += 1
        if kind not in ("chat", "edit"):
            continue
        key = c["ids"][0]
        arrival = by_id[key].t
        samples[kind+"_wait"].append(c["start"]-arrival)
        if c["first"] is not None:
            samples[kind+"_ttft"].append(c["first"]-arrival)
        samples[kind+"_complete"].append(c["applied"]-arrival)
        if kind == "chat":
            if c["first"] is not None:
                samples["chat_after_first"].append(c["applied"]-c["first"])
            if c.get("server_ms") and all(x is not None for x in c["server_ms"]):
                samples["chat_prompt_server"].append(c["server_ms"][0])
                samples["chat_decode_server"].append(c["server_ms"][1])
            stats["chat_background_overlap"] += any(
                x["kind"] == "route" and x["finish"] != "local" and x["start"] < c["end"]
                and x["end"] > c["start"] for x in run["calls"])
        correct = (answer_ok(c["text"], truth["questions"][key]) if kind == "chat"
                   else run["mode"] == truth["mode"])
        stats[kind+"_ok"] += correct
        if not correct:
            failures.append({"type": kind, "id": key, "text": c["text"]})
    stats["tokens"] = stats["prompt"]+stats["output"]
    if run["method"] == "alone":
        return stats, samples, failures
    goals = {g["job"]: g for g in truth["goals"]}
    stats["required"] = len(goals)
    stats["visible"] = len(run["alerts"])
    for g in goals.values():
        channel = by_id[g["refs"][-1]].channel
        stats["required_"+channel] += 1
    for receipt in run["alerts"]:
        job, at = receipt["job"], receipt["t"]
        g = goals.get(job)
        if (g and g["start"] <= at <= g["deadline"]
                and all(receipt[k] == g[k] for k in ("claim", "project", "rule", "refs"))
                and receipt["incident"] == g["refs"][-1]):
            stats["hit"] += 1
            del goals[job]
            latency = at-g["start"]
            samples["alert"].append(latency)
            channel = by_id[receipt["incident"]].channel
            samples["alert_"+channel].append(latency)
            stats["hit_"+channel] += 1
        else:
            failures.append(dict(type="false", job=job, refs=receipt["refs"], t=at))
    stats["false"] = stats["visible"]-stats["hit"]
    stats["miss"] = len(goals)
    stats["exact"] = int(not goals and not stats["false"])
    for name, g in goals.items():
        failures.append(dict(type="miss", job=name, refs=g["refs"]))
    return stats, samples, failures


class Group:
    """Aggregate token totals and pool individual latencies, never average percentiles."""

    def __init__(self):
        self.counts = Counter()
        self.samples = defaultdict(list)

    def add(self, counts, samples):
        for key, value in counts.items():
            if key.startswith("peak_"):
                self.counts[key] = max(self.counts[key], value)
            else:
                self.counts[key] += value
        for key, values in samples.items():
            self.samples[key].extend(values)

    def metrics(self):
        counts = self.counts
        result = dict(counts)
        for key in ("hit", "visible", "required", "miss", "false", "exact", "chat_ok",
                    "edit_ok", "edit_calls", "chat_calls", "route_calls", "route_tokens",
                    "edit_tokens", "chat_tokens", "required_bot", "required_group",
                    "required_telemetry", "hit_bot", "hit_group", "hit_telemetry"):
            result[key] = counts[key]
        for name, a, b in (("false_pct", "false", "visible"), ("recall_pct", "hit", "required"),
                           ("chat_pct", "chat_ok", "chat_calls"), ("edit_pct", "edit_ok", "edit_calls")):
            result[name] = pct(counts[a], counts[b])
        for key in ("chat_ttft", "chat_complete", "chat_wait", "edit_complete", "alert",
                    "alert_group", "alert_bot", "alert_telemetry"):
            self.samples.setdefault(key, [])
        result["ms"] = {key:distribution(values) for key, values in self.samples.items()
                        if key != "queue_peak"}
        result["queue_peak"] = distribution(self.samples["queue_peak"])
        return result


def pct(a, b):
    return round(100*a/b, 4) if b else None


def summarize(groups):
    values = {key:g.metrics() for key, g in groups.items()}
    for key, group in values.items():
        direct = values["original" if key in ("original", "dense") else "direct"]
        for out, col in (("saved_pct", "tokens"), ("route_saved_pct", "route_tokens"),
                         ("fewer_calls_pct", "calls")):
            group[out] = pct(direct[col]-group[col], direct[col]) if key != "alone" else None
    remaining = values["direct"]["tokens"] // 5
    for name in ("recue","isolated","pooled","guarded","screen","single","verify"):
        if name in values:
            r = values[name]
            r["target_tokens"] = remaining
            r["over_target"] = r["tokens"]-remaining
            r["other_than_group"] = r["tokens"]-r.get("route_group_tokens", 0)
    return values


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verified_rows(path, spec, done):
    """Reject partial experiments, drift, dev runs and missing concurrency evidence."""
    rounds = spec["rounds"]
    require(not spec["smoke"] and rounds in (1, 2), "expected a full protocol, not smoke")
    require(spec["environment"]["weights_sha256"] == WEIGHT_HASH, "model mismatch")
    require("build 13797," in spec["environment"]["version"], "different llama.cpp build")
    require(spec["args"] == {str(n):flags(n) for n in (1, 2)}, "capacity flags changed")
    study = {"initial":runner, "transfer":transfer, "isolation":isolation,
             "confirm":confirmation.CONFIRM, "fresh":confirmation.FRESH}.get(spec.get("study","initial"))
    require(study is not None, "unknown study")
    require(spec["source"] == study.code_hashes() and study.manifest() == spec["scenarios"],
            "source or input drift")
    require((spec["seed"], spec["batch_size"], spec["batch_ms"]) == (SEED, BATCH_SIZE, BATCH_MS),
            "different acquisition settings")
    require(len(done["blocks"]) == rounds*2, "incomplete block list")
    total = 0
    for block, (rep, n, items) in zip(done["blocks"], study.schedule(rounds)):
        key = f"r{rep+1}-n{n}"
        file = path/(key+".jsonl.gz")
        require(block["key"] == key and block["sha256"] == digest_file(file), "trace hash")
        require(len(block["warm"]) == 2 and all("56" in warm["text"] and not warm["cached"]
                and warm["request"] == request_hash(("简短回答。", "八乘七是多少？只写阿拉伯数字。", 10))
                for warm in block["warm"]), "startup probe mismatch")
        full = 0
        count = 0
        with gzip.open(file, "rt", encoding="utf-8") as f:
            for i, b, method in items:
                line = f.readline()
                require(bool(line), "missing run")
                row = json.loads(line)
                if study != runner:
                    require(row["arm"] == method, "arm mismatch")
                    method = study.METHOD[method]
                else:
                    require("arm" not in row, "unexpected transfer routing")
                require((row["scenario"], row["rep"], row["slots"], row["method"])
                        == (study.case_id(i, b), rep+1, n, method), "schedule mismatch")
                count += 1
                full += row["activity"][-1]
                yield row, i, b
            require(not f.read(), "extra run")
        require(full > 0 and full == block["saturated"], "no measured saturation")
        require(count == block["runs"], "wrong run count")
        total += count
    require(total == done["runs"], "incomplete run list")


def note_pair(pairs, run, events):
    """Join only within the same capacity, repeat, scenario and actual chat question."""
    times = {s.id:s.t for s in events}
    name = run.get("arm", run["method"])
    index = (str(run["slots"]), run["rep"], run["scenario"])
    for call in run["calls"]:
        if call["kind"] == "chat":
            item = call["ids"][0]
            bucket = pairs[index+(item,)]
            require(name not in bucket, "chat repeated")
            bucket[name] = dict(request=call["request"], text=call["text"],
                                first=None if call["first"] is None else call["first"]-times[item],
                                complete=call["applied"]-times[item], wait=call["start"]-times[item])


def compare_pairs(pairs):
    """Per-question signed differences. This is not a difference of two P95s."""
    groups = defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    for (capacity, _, _, _), row in pairs.items():
        require(len({c["request"] for c in row.values()}) == 1, "chat prompts differ across arms")
        keys = [("recue","direct")]
        if "guarded" in row:
            keys.extend([("guarded","direct"),("guarded","recue")])
            if "screen" in row:
                keys.append(("guarded","screen"))
        if "isolated" in row:
            keys.extend([("isolated", "direct"), ("isolated", "pooled")])
        if "alone" in row:
            keys.extend([("recue","alone"), ("direct","alone")])
        for method, ref in keys:
            group = groups[capacity][method+"_minus_"+ref]
            a, b = row[method], row[ref]
            group["same"].append(a["text"] == b["text"])
            for metric in ("first", "complete", "wait"):
                if a[metric] is not None and b[metric] is not None:
                    group[metric].append(a[metric]-b[metric])
    result = {}
    for n, values in groups.items():
        result[n] = {}
        for k, g in values.items():
            result[n][k] = dict(n=len(g["same"]), same_answer=sum(g["same"]),
                                earlier_first=sum(v < 0 for v in g["first"]),
                                earlier_complete=sum(v < 0 for v in g["complete"]),
                                ms={key:distribution(g[key]) for key in ("first","complete","wait")})
    return result


def calculate(path):
    spec, done = read_json(path/"manifest.json"), read_json(path/"complete.json")
    groups = {str(n):defaultdict(lambda:defaultdict(Group)) for n in (1, 2)}
    issues, per_run = [], []
    pairs = defaultdict(dict)
    stream = {"initial":build, "transfer":transfer.build, "isolation":isolation.build,
              "confirm":transfer.build,"fresh":confirmation.fresh_build}[spec.get("study","initial")]
    screening = {}
    for run, i, b in verified_rows(path, spec, done):
        events, truth = stream(i, b)
        if run.get("arm") in ("pooled", "isolated"):
            ids = sorted(c["ids"][j] for c in run["calls"] if not c["retry"] for j in c["kept"])
            key = (run["rep"],run["slots"],run["scenario"])
            require(screening.setdefault(key, ids) == ids, "different first-pass candidates")
        counts, times, errors = assess(run, events, truth)
        if spec.get("study") in ("confirm","fresh"):
            counts.setdefault("confirmations",0)
            counts.setdefault("confirmation_tokens",0)
            require(not counts["cache_unknown"] and not counts["poll_errors"], "incomplete billing or slot trace")
        note_pair(pairs, run, events)
        capacity, method = str(run["slots"]), run.get("arm", run["method"])
        profile = PROFILES[i % len(PROFILES)]
        for bucket in ("all", profile, f"r{run['rep']}", b):
            groups[capacity][bucket][method].add(counts, times)
        meta = {k:run[k] for k in ("scenario", "rep", "slots", "method")}
        meta["method"] = method
        meta["profile"] = profile
        issues.extend(dict(**meta, **err) for err in errors)
        data = {name:counts[name] for name in
                ("external", "calls", "prompt", "output", "tokens", "route_tokens", "retries",
                 "invalid", "required", "visible", "hit", "false", "miss", "expired",
                 "chat_ok", "edit_ok", "peak_http", "peak_server", "poll_errors")}
        if spec.get("study") in ("confirm","fresh"):
            data.update({k:counts[k] for k in ("confirmations","confirmation_tokens","confirmed_positive")})
        latency = {name+"_ms":distribution(times[name])["max"] for name in
                   ("chat_ttft", "chat_complete", "edit_complete", "alert_bot",
                    "alert_group", "alert_telemetry", "drain")}
        per_run.append({**meta, **data, **{"max_"+k:v for k, v in latency.items()}})
    base = {"study":spec.get("study","initial"), "rounds":spec["rounds"], "runs":len(per_run), "environment":spec["environment"],
            "start_utc":spec["start_utc"], "end_utc":done["end_utc"],
            "warm_calls":sum(len(b["warm"]) for b in done["blocks"]),
            "warm_tokens":sum(c["prompt"]+c["output"] for b in done["blocks"] for c in b["warm"])}
    base["slots"] = {n:{key:summarize(group) for key, group in buckets.items()}
                     for n, buckets in groups.items()}
    base["paired_chat"] = compare_pairs(pairs)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(per_run[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(per_run)
    return base, issues, buf.getvalue()


def report(path, write=False):
    result, issues, table = calculate(path)
    files = {"runs.csv":table}
    for name, obj in [("summary", result), ("issues", issues)]:
        files[name+".json"] = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+"\n"
    for name, value in files.items():
        file = path/name
        if write:
            file.write_bytes(value.encode("utf-8"))
        else:
            require(file.read_bytes() == value.encode("utf-8"), "stale: "+str(file))
    if result["rounds"] != 2:
        print("PARTIAL: one repetition only. This is not the two-round experiment.")
    print(f"{result['runs']} replays verified. Excluded {result['warm_calls']} warm-ups"
          f" ({result['warm_tokens']} tokens).")
    print("slots method    tokens  saved%   chatTTFT95 / end95 (ms)  false/visible  hit/required")
    for n, groups in result["slots"].items():
        arms = {"transfer":(*transfer.ARMS,"alone"), "initial":(*METHODS,"alone"),
                "isolation":isolation.ARMS, "confirm":confirmation.CONFIRM.arms,
                "fresh":confirmation.FRESH.arms}[result["study"]]
        for name in arms:
            g = groups["all"][name]
            ms = g["ms"]
            saved = "-" if g["saved_pct"] is None else f"{g['saved_pct']:.2f}"
            print(f"{n:>5} {name:8} {g['tokens']:7} {saved:>7}   "
                  f"{str(ms['chat_ttft']['p95']):>10} / {str(ms['chat_complete']['p95']):<10}"
                  f"  {g['false']:4}/{g['visible']:<4}       {g['hit']:4}/{g['required']}")
    return result
