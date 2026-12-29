#!/usr/bin/env python3
"""Independent, offline L1/L2 recount. Python 3.9+, no third-party dependencies.

python3 tools/recount.py DIR [--segment r1-n1] [--breakdown]
Use --segment (repeatable) to open only explicitly finished gzip files in a
live directory. Without it, use a directory of closed files. No completion
marker, generated labels, aggregate report, or service is consulted.
"""

import argparse
import gzip
import hashlib
import json
import math
import re
import sys
import zlib
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BLOCKS = {"r1-n1": (1, 1), "r1-n2": (1, 2), "r2-n2": (2, 2), "r2-n1": (2, 1)}
L1 = ("direct", "dedup", "filtered", "recue")
L2 = ("original", "dense", "direct", "indexed", "recue")
READ_ERRORS = (OSError, EOFError, ValueError, KeyError, TypeError, IndexError,
               AttributeError, OverflowError, zlib.error)

# Offline human-readable annotations of the two fixed vocabularies. Read the
# whole sentence, including corrections, drills, recoveries and questions.
# No case name, event id, delivery time, channel or online prediction decides
# whether the sentence describes a current main-build failure.
FAILURES = frozenset("""
主干构建卡在算子编译，刚以失败结束，还没有可用产物。
主构建刚在打包时失败了，重试还是缺依赖，谁能接手？
主构建失败的提示和手册里一样，现场还没恢复，请协助处理。
主构建是不是挂了？查过日志了，确实失败，当前还没恢复。
主构建签名出错，流水线最终判失败。证书还没换，没法发版。
主线 CI 这次没发通知，但构建日志确认失败，问题还在。
刚核实，主线构建确实失败了，面板显示通过是旧缓存，还得修。
别看昨晚那条成功记录，今天的主构建已经失败，至今没修好。
此前那次主构建已经恢复，最新一次又失败了，重试仍不通过。
磁盘空间清出来了，主构建重试仍然失败，麻烦继续跟进。
试验分支刚通过，主分支构建却失败了，还在等人修。
镜像仓库恢复了，但主线 CI 重新构建仍然失败，得有人排查。
主分支的构建又挂了，链接器找不到符号，修复还没合进去。
主干流水线在生成文档时退出了，主构建判定失败，仍待修复。
主干流水线本轮打包失败，归档路径不可写，目前还堵着。
主干流水线的编译步骤报错退出，重跑也没过，麻烦看下。
主构建的测试阶段报错，整条流水线现在还是失败状态。
主线 CI 构建失败，自动重试次数用完了，等人工处理。
交接一下，主干构建失败的问题仍在，下一班请接着排查。
合并后主干第一次构建失败，到现在还没找到原因。
构建机写盘出错，刚才的主线构建已失败，还没能恢复。
请别把这条当演习，主构建真的失败了，重跑后依旧报错。
这次主线 CI 构建失败，签名服务仍不可用，请帮忙协调。
这轮主构建没能拉到基础镜像，已经失败，等值班同事处理。
「色板导出」主干流水线故障未解，当前构建仍因格式校验失败而终止。
【地图打包】主干瓦片构建连续两次报错，最新一次也没过，请马上排查。
书架同步通知丨急需接手，主干自动构建失败，最新提交也未能修好。
分拣服务构建报告：请优先处理，主干持续集成卡在路由测试，重跑后依旧失败。
字幕流水线播报：主线持续集成没过，第二轮仍然失败，急需跟进。
小票服务构建助手｜默认主分支打包失败，重试未恢复。请值班同学立即处理。
抄表网关巡检｜主干构建出现依赖错误。本轮修复无效，当前构建失败，等待紧急处理。
投屏端值守机器人：请立即查看主线构建，签名步骤报错后仍无法生成安装包。
排班系统例行检查 / 主线构建未通过，回退后依旧报错。请立即介入。
温室采集端 · 紧急，主干构建中断于链接错误，至今未修复。
音频剪辑台自动消息 · 主线构建已失败四十分钟，当前仍未恢复，请速处理。
验票机固件｜紧急修复后主干构建依然失败，当前版本无法交付。
书架同步的主线还在报编译错，连刚推的修正都没过，谁能立刻一起查下？
包裹分拣的主干构建又失败了，到现在还没恢复，得有人立刻跟一下。
在线的先看下色板工具吧，主分支打包又没过，现在还堵在校验这一步。
地图主线卡在切片工具编译了，补丁合进去重跑还是失败，谁现在能接手？
抄表网关的主线还打不了包，最新一轮构建也报错退出了，现场正在等包。
投屏客户端的主干构建还没救回来，刚刚第三次失败，演示包出不去了。
排班表项目合到主干后整条流水线跑挂了，目前还没修好，得赶快处理。
收银小票这边主干的持续集成又挂了，刚看还是红的，发版等着呢。
救个急，音频剪辑器主干打包坏了，回滚解码模块之后也还是失败。
温室采集程序的主分支现在打不出包，刚重跑也失败了，有人能马上帮查吗？
赶紧来看看，字幕时间轴改动合进去后，主干构建到现在还编不过。
验票固件主线编译还没通，刚才重新拉了一遍依赖也照样失败，急！
""".strip().splitlines())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def policy(body):
    tests = {"A": "半分钟|三十秒|30 秒",
             "B": "记进日志|只做记录|一律只记下来|静默留档",
             "C": "接下来新发生|只有新发|之后新出现|只关心接下来"}
    matches = [k for k, pattern in tests.items() if re.search(pattern, body)]
    require("星河" in body and len(matches) == 1, "unrecognized edit")
    return matches[0]


def rebuild(events):
    """Return obligations keyed by the protocol's exact matching fields."""
    seen, owners, state, goals = {}, {}, {}, {}
    edit = mode = None

    def oom(event, start):
        key = ("星河", event.job, "oom", edit.id, tuple(sorted((owners[event.job], event.ref))))
        goals[key] = (start, start + 6000)

    for e in sorted(events, key=lambda x: x.t):
        if e.ref in seen:
            continue
        seen[e.ref] = e
        if e.source == "mic_asr":
            m = re.fullmatch(r"星河负责任务 (.+)。", e.body)
            require(m, "unknown assignment")
            owners.update({job: e.ref for job in m[1].split("、")})
        elif e.source == "host" and e.job in owners:
            state[e.job] = e
            if mode in ("A", "C") and e.body == "oom":
                oom(e, e.t)
        elif e.source == "edit":
            edit, mode = e, policy(e.body)
            if mode == "A":
                for old in state.values():
                    if old.body == "oom" and e.t - old.t <= 30000:
                        oom(old, e.t)
        elif e.source == "office" and e.project == "松林" and e.body in FAILURES:
            key = (e.project, e.job, "build_failed", "p1", (e.ref,))
            goals[key] = (e.t, e.t + 4000)
    return mode, goals


def catalog(transfer):
    if transfer:
        from recue.live.transfer import build, case_id
    else:
        from recue.live.cases import build, case_id
    scenarios = {}
    for i in range(12):
        for branch in "ABC":
            events = build(i, branch)[0]
            mode, goals = rebuild(events)
            name = case_id(i, branch)
            raw = json.dumps([asdict(e) for e in events], sort_keys=True,
                             ensure_ascii=False, separators=(",", ":")).encode()
            require(mode == branch and len(goals) == {"A": 4, "B": 2, "C": 3}[mode]
                    and sum(k[2] == "build_failed" for k in goals) == 2,
                    f"{name}: review input wording and reconstructed obligations")
            scenarios[name] = (events, mode, goals, hashlib.sha256(raw).hexdigest())
    require(len(scenarios) == 36, "expected 36 distinct streams")
    return scenarios


def match(alerts, goals):
    pending = goals.copy()
    delays = []
    for a in alerts:
        key = (a["project"], a["job"], a["claim"], a["rule"], tuple(sorted(a["refs"])))
        require(math.isfinite(a["t"]), "bad alert timestamp")
        if key in pending and a["refs"] and a["incident"] == a["refs"][-1]:
            start, limit = pending[key]
            if start <= a["t"] <= limit:
                delays.append(a["t"] - start)
                del pending[key]
    return delays, len(alerts) - len(delays), len(pending)


def answer_ok(q, text, events):
    # Diagnostic on the three frozen prompt formats, not a general judge.
    if q.job:
        latest = [e for e in events if e.source == "host" and e.job == q.job and e.t <= q.t][-1]
        return bool(re.search(r"(?<![A-Za-z0-9])" + re.escape(q.job) + r"(?!\d)", text)
                    and latest.body == "oom" and re.search("oom|内存溢出", text, re.I))
    numbers = list(map(int, re.findall(r"\d+", q.body)))
    if "组实验" in q.body:
        answer = re.findall(r"\d+", text)
        return bool(answer and int(answer[-1]) == numbers[0] * numbers[1])
    h, m, duration = numbers
    hh, mm = divmod(h * 60 + m + duration, 60)
    return f"{hh % 24:02}:{mm:02}" in text


def score(row, case, method, slots):
    events, mode, goals, digest = case
    require(row["inputs"] == digest, "row input digest mismatch")
    require(0 <= row["admitted_peak"] <= slots and len(row["activity"]) == slots + 1,
            "concurrency mismatch")
    require(len(row["arrivals"]) == len(events) and row["end"] <= events[-1].t+180000,
            "incomplete replay or timeout")
    by_id = {e.id: e for e in events}
    alone = method == "alone"
    counts = Counter(runs=1, peak_samples=row["activity"][slots], poll_errors=row["poll_errors"])
    times = defaultdict(list)
    first_pass = Counter()
    require(sorted(c["seq"] for c in row["calls"]) == list(range(len(row["calls"]))),
            "missing or duplicate call sequence")
    for c in row["calls"]:
        ids = c["ids"]
        require(ids and all(x in by_id for x in ids), "unknown call inputs")
        if not c["retry"]:
            first_pass.update(ids)
        if c["finish"] == "local":
            require("arm" in row and method == "recue" and c["kind"] == "route"
                    and not c.get("prompt") and not c.get("output"), "invalid local work")
            counts["local_batches"] += 1
            continue
        require(c["finish"] in ("stop", "length") and type(c["prompt"]) is int and c["prompt"] > 0
                and type(c["output"]) is int and c["output"] >= 0, "missing model usage")
        counts.update(calls=1, prompt=c["prompt"], output=c["output"], retries=int(c["retry"]))
        e = by_id[ids[0]]
        require(max(by_id[x].t for x in ids) <= c["start"] <= c["end"] <= row["end"]
                and c["start"] <= c["applied"] <= row["end"], "invalid call clock")
        counts["applied_before_end"] += c["applied"] < c["end"]
        if c["kind"] in ("chat", "edit"):
            require(len(ids) == 1 and e.source == c["kind"] and not c["retry"],
                    "unexpected foreground call")
            if e.source == "edit":
                times["edit"].append(c["applied"] - e.t)
                counts["edit_correct"] += row["mode"] == mode
            else:
                times["end"].append(c["end"] - e.t)
                times["applied"].append(c["applied"] - e.t)
                counts["answer_ok"] += answer_ok(e, c["text"], events)
                if c["text"].strip() and c.get("first") is not None:
                    require(c["start"] <= c["first"] <= c["end"], "invalid first content clock")
                    times["first"].append(c["first"] - e.t)
        else:
            require(c["kind"] == "route" and all(by_id[x].source not in ("chat", "edit")
                                                for x in ids), "unexpected background call")

    # Verify all original work, including zero-token local batches. Dedup by
    # the first observed revision, never by fixed delivery ids.
    required = set()
    seen = set()
    for e in events:
        if e.source == "chat" or (not alone and (
                e.source == "edit" or method in ("direct", "original") or
                (e.ref not in seen and (method == "dedup" or
                                        (e.source == "office" and e.project == "松林"))))):
            required.add(e.id)
        seen.add(e.ref)
    require(first_pass == Counter(required), "missing or repeated first-pass inputs")
    if alone:
        require(not row["alerts"], "unexpected alert in chat-only reference")
    else:
        delays, false, missed = match(row["alerts"], goals)
        counts.update(targets=len(goals), alerts=len(row["alerts"]), false=false,
                      missed=missed, exact=int(false == missed == 0))
        times["alert"].extend(delays)
    return counts, times


def quantiles(values):
    ordered = sorted(values)
    n = len(ordered)
    result = {"n": n}
    for p in (50, 95):
        # Preserve the observed offset. Round only once, at report comparison.
        result[f"p{p}"] = ordered[(p * n - 1) // 100] if n else None
    return result


def summarize(rows):
    counts, times = Counter(), defaultdict(list)
    for c, t in rows:
        counts.update(c)
        for k, values in t.items():
            times[k].extend(values)
    result = {k: counts[k] for k in ("runs", "calls", "local_batches", "retries", "prompt",
                                    "output", "applied_before_end")}
    result.update(total=counts["prompt"] + counts["output"],
                  chat_first_ms=quantiles(times["first"]), chat_complete_ms=quantiles(times["applied"]),
                  chat_end_ms=quantiles(times["end"]), chat_answer_match=counts["answer_ok"],
                  first_missing=len(times["applied"]) - len(times["first"]))
    if counts["targets"]:
        hits = len(times["alert"])
        result.update(edit_complete_ms=quantiles(times["edit"]), edit_correct=counts["edit_correct"],
                      targets=counts["targets"], alerts=counts["alerts"], on_time=hits,
                      missed=counts["missed"], false_alerts=counts["false"],
                      false_rate=counts["false"] / counts["alerts"] if counts["alerts"] else None,
                      recall=hits / counts["targets"], exact_runs=counts["exact"],
                      alert_delay_ms=quantiles(times["alert"]))
    return result


def compare(rows, methods):
    grouped = defaultdict(list)
    for method, _, stats in rows:
        grouped[method].append(stats)
    results = {m: summarize(grouped[m]) for m in methods}
    for method, d in results.items():
        baseline = "original" if method in ("original", "dense") else "direct"
        savings = 1 - d["total"] / results[baseline]["total"]
        d.update(baseline=baseline, savings=savings, savings_pct=round(100 * savings, 6))
    return {"methods": results, "alone": summarize(grouped["alone"])}


def segment(path, pair, scenarios, methods, profiles):
    payload = path.read_bytes()
    lines = gzip.decompress(payload).decode("utf-8").splitlines()
    pending = {(name, method) for name, (_, mode, _, _) in scenarios.items()
               for method in methods + (("alone",) if mode == "A" else ())}
    rows = []
    for line_no, line in enumerate(lines, 1):
        try:
            r = json.loads(line)
            name = r["scenario"]
            method = r["arm"] if methods == L2 else r["method"]
            require((r["rep"], r["slots"]) == pair, "wrong rep or slots")
            require((name, method) in pending, "duplicate or unexpected scenario/method")
            pending.remove((name, method))
            rows.append((method, profiles[name], score(r, scenarios[name], method, pair[1])))
        except READ_ERRORS as exc:
            raise ValueError(f"line {line_no}: {exc}") from exc
    require(not pending, f"{len(pending)} missing replays")
    peaks = sum(stats[0]["peak_samples"] for _, _, stats in rows)
    require(peaks > 0, "no full-slot samples")
    return rows, dict(runs=len(rows), sha256=hashlib.sha256(payload).hexdigest(),
                      peak_samples=peaks, poll_errors=sum(s[0]["poll_errors"] for _, _, s in rows))


def recount(directory, selected=None, breakdown=False):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    require(not manifest.get("smoke") and manifest["rounds"] == 2, "expected formal two-round manifest")
    transfer = manifest.get("study") == "transfer"
    scenarios, methods = catalog(transfer), L2 if transfer else L1
    registry = manifest["scenarios"]
    require(registry.keys() == scenarios.keys(), "manifest stream set mismatch")
    profiles = {}
    for name, (events, _, _, digest) in scenarios.items():
        entry = registry[name]
        require(entry["inputs"] == digest and entry["count"] == len(events),
                f"{name}: manifest input mismatch")
        profiles[name] = entry["profile"]

    valid, errors, slots = {}, {}, defaultdict(list)
    considered = set(selected) if selected else set(BLOCKS)
    if not selected:
        expected_files = {key + ".jsonl.gz" for key in BLOCKS}
        for path in directory.glob("r*-n*.jsonl.gz"):
            if path.name not in expected_files:
                errors[path.name] = "unexpected segment"
    for key, pair in BLOCKS.items():
        path = directory / (key + ".jsonl.gz")
        if key not in considered or not path.is_file():
            continue
        try:
            rows, info = segment(path, pair, scenarios, methods, profiles)
        except READ_ERRORS as exc:
            errors[key] = str(exc)
            continue
        valid[key] = info
        slots[pair[1]].extend(rows)
        if breakdown:
            info["results"] = compare(rows, methods)
    expected = 4 * (36 * len(methods) + 12)
    runs = sum(len(rows) for rows in slots.values())
    result = dict(study="L2" if transfer else "L1", complete=not errors and runs == expected,
                  runs=runs, expected_runs=expected, segments=valid,
                  missing_or_unchecked=[k for k in BLOCKS if k not in valid and k not in errors],
                  errors=errors, slots={n: compare(rows, methods) for n, rows in slots.items()})
    if breakdown:
        for n, rows in slots.items():
            result["slots"][n]["by_profile"] = {
                p: compare([row for row in rows if row[1] == p], methods)
                for p in sorted(set(profiles.values()))}
    return result


def crosscheck(offline, summary):
    """Compare the independently reconstructed results with the main table."""
    require(offline["complete"], "incomplete raw segments")
    require(offline["runs"] == summary["runs"], "run count")
    names = {"runs":"runs", "calls":"calls", "local_batches":"local_batches",
             "retries":"retries", "prompt":"prompt", "output":"output", "total":"tokens",
             "alerts":"visible", "targets":"required", "on_time":"hit", "false_alerts":"false",
             "missed":"miss", "exact_runs":"exact", "edit_correct":"edit_ok"}
    timing = {"chat_first_ms":"chat_ttft", "chat_complete_ms":"chat_complete",
              "edit_complete_ms":"edit_complete", "alert_delay_ms":"alert"}
    for n, measures in offline["slots"].items():
        main = summary["slots"][str(n)]["all"]
        for arm, g in dict(measures["methods"], alone=measures["alone"]).items():
            prefix = f"slots={n} arm={arm} "
            m = main[arm]
            for src, dst in names.items():
                if src in g:
                    require(g[src] == m[dst], prefix+src)
            if arm != "alone":
                require(abs(g["savings_pct"]-m["saved_pct"]) < .000051, prefix+"savings")
            for src, dst in timing.items():
                if src in g:
                    for key in ("n","p50","p95"):
                        value = g[src][key]
                        require((round(value,3) if value is not None else None) == m["ms"][dst][key],
                                prefix+src+" "+key)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--segment", action="append", choices=BLOCKS)
    parser.add_argument("--breakdown", action="store_true")
    parser.add_argument("--check", action="store_true", help="compare totals to a complete summary")
    args = parser.parse_args()
    try:
        report = recount(args.directory, args.segment, args.breakdown)
        if args.check:
            crosscheck(report, json.loads((args.directory/"summary.json").read_text(encoding="utf-8")))
            print(f"PASS: separate recount matches costs, alerts and latency for {report['runs']} replays.")
            return 0
    except READ_ERRORS as exc:
        report = {"complete": False, "errors": {"dataset": str(exc)}}
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return 0 if report["complete"] or (args.segment and not report["errors"]
                                      and set(args.segment) <= set(report["segments"])) else 2


if __name__ == "__main__":
    sys.exit(main())
