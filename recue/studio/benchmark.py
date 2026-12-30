"""Replay a frozen public input through Studio, then score only visible receipts."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import tempfile
import time
import unicodedata

DEADLINE_MS = 5000
DIGEST_AT = 7.5
ORDER = ((1, "direct"), (1, "recue"), (2, "recue"), (2, "direct"))
ROUTES = ("alert", "digest", "record", "ignore")


def _save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _subset(row, names):
    return {name: row[name] for name in names.split() if name in row}


def _clock():
    return time.monotonic()


def replay(studio, cases, turns, timeout, clock=_clock, sleep=time.sleep):
    # One monotonic origin. Never wait for a model reply to submit later input.
    schedule = [(r["at"], "signal", i) for i, r in enumerate(cases)]
    schedule.extend((r["at"], "turn", i) for i, r in enumerate(turns))
    schedule.append((DIGEST_AT, "digest", -1))
    schedule.sort()
    event_ids, user_ids = {}, {}
    start = clock()
    lag = []
    for due, kind, i in schedule:
        sleep(max(0, start + due - clock()))
        lag.append(round((clock() - start - due) * 1000, 3))
        if kind == "digest":
            studio.digest()
        elif kind == "signal":
            data = _subset(cases[i], "text source key urgent evidence")
            event_ids[i] = studio.signal(**data)
        else:
            user_ids[i] = studio.chat(turns[i]["text"])
    drained = studio.wait_idle(timeout=timeout)
    if drained:
        studio.digest()
        drained = studio.wait_idle(timeout=timeout)
    wall = round((clock() - start) * 1000, 3)
    s = studio.state(full=True)
    model = _subset(s.get("model", {}), "model slots backend")
    model["model"] = Path(str(model.get("model", ""))).name
    data = _subset(s, "tokens input output missing version rule peak queue queue_peak")
    data.update(model=model, drained=bool(drained), wall_ms=wall, max_submit_lag_ms=max(lag, default=0),
                event_ids=[event_ids[i] for i in range(len(cases))],
                user_ids=[user_ids[i] for i in range(len(turns))],
                events=[_subset(e, "id source text at route reason version ms tokens urgent key evidence duplicate summarized") for e in s["events"]],
                messages=[_subset(m, "id reply_to role text at first_ms ms tokens event_id event_ids source evidence kind version engine previous_rule tokens")
                          for m in s["messages"]],
                calls=[_subset(c, "kind input output ms first_ms missing at event_id canceled") for c in s["calls"]])
    return data


def _p95(values):
    v = sorted(x for x in values if x is not None)
    return round(v[math.ceil(.95 * len(v)) - 1], 2) if v else None


def _fraction(a, b):
    return a / b if b else None


def _answer(answer, text):
    # A short numeric target must not match part of a longer number.
    norm = unicodedata.normalize("NFKC", text)
    return bool(re.search(r"(?<![0-9])" + re.escape(answer) + r"(?![0-9])", norm)) if answer else False


def _summarize(rows):
    wanted = [e for e in rows if e["expect"] == "alert"]
    missed = [e["case_id"] for e in wanted if not e["on_time"]]
    visible = sum(len(e["alert_ms"]) for e in rows)
    extra = [e["case_id"] for e in rows for _ in range(len(e["alert_ms"]) - int(e["on_time"]))]
    return dict(signals=len(rows), targets=len(wanted), on_time=len(wanted) - len(missed), missed=missed,
                missed_rate=_fraction(len(missed), len(wanted)), late=[e["case_id"] for e in wanted
                                                                   if e["alert_ms"] and not e["on_time"]],
                never_sent=[e["case_id"] for e in wanted if not e["alert_ms"]],
                visible=visible, unwanted=extra, unwanted_rate=_fraction(len(extra), visible),
                routes=dict(Counter(e["route"] for e in rows)),
                route_errors=[e["case_id"] for e in rows if e["expect"] != e["route"]],
                alert_p95_ms=_p95([e["alert_ms"][0] for e in wanted if e["alert_ms"]]),
                signal_tokens=sum(e["tokens"] for e in rows))


def assess(raw, cases, turns, slots, mode):
    """Match against actual user-visible messages, never against an internal route alone."""
    events = {e["id"]: e for e in raw["events"]}
    ids = raw["event_ids"]
    if len(ids) != len(cases) or set(ids) != set(events) or len(set(ids)) != len(ids):
        raise ValueError("Missing or reused signal receipt")
    if len(set(c["case_id"] for c in cases)) != len(cases):
        raise ValueError("Case IDs must be distinct, even for repeated input")
    if len(turns) != len(raw["user_ids"]) or len(set(raw["user_ids"])) != len(turns):
        raise ValueError("Missing or reused chat receipt")
    calls = raw["calls"]
    bill = Counter()
    costs = Counter()
    by_kind = Counter()
    for c in calls:
        cost = (c.get("input") or 0) + (c.get("output") or 0)
        ident = c.get("event_id")
        if ident in events:
            bill[ident] += 1
            costs[ident] += cost
        by_kind[c["kind"]] += cost
    if (sum(by_kind.values()) != raw["tokens"] or raw["input"] + raw["output"] != raw["tokens"]
            or any(sum(c.get(field) or 0 for c in calls) != raw[field] for field in ("input", "output"))):
        raise ValueError("Token ledger mismatch")
    if raw["model"].get("slots", slots) != slots:
        raise ValueError("Configured slot count changed")
    if raw["peak"] > slots:
        raise ValueError("Capacity exceeded")
    alerts, replies, digests = {}, {}, []
    for m in raw["messages"]:
        if m["role"] == "alert":
            if m.get("event_id") not in events:
                raise ValueError("Unattributed alert")
            alerts.setdefault(m["event_id"], []).append(m)
        elif m["role"] == "assistant":
            replies[m.get("reply_to")] = m
        elif m["role"] == "digest":
            digests.append(dict(text=m["text"], event_ids=m.get("event_ids", [])))
    rows = []
    for c, ident in zip(cases, ids):
        e = events[ident]
        if e["text"] != c["text"] or e["source"] != c["source"]:
            raise ValueError("Signal content changed")
        times = sorted(round(1000 * (m["at"] - e["at"]), 3) for m in alerts.get(ident, []))
        if times and times[0] < 0:
            raise ValueError("Alert before signal")
        rows.append(dict(case_id=c["case_id"], scene=c["scene"], event_id=ident, expect=c["expect"],
                         route=e["route"], reason=e.get("reason"), version=e.get("version"),
                         alert_ms=times, calls=bill[ident], tokens=costs[ident],
                         on_time=bool(c["expect"] == "alert" and times and times[0] <= DEADLINE_MS)))
    answers = []
    local_edits = set()
    for t, ident in zip(turns, raw["user_ids"]):
        m = replies.get(ident, {})
        response = m.get("text", "")
        if t["kind"] == "edit":
            if m.get("engine") == "local":
                from .rules import is_edit, literal_edit
                command = t["text"]
                compiled = literal_edit(m["previous_rule"], command)
                if (not is_edit(command) or not compiled or compiled != raw["rule"]
                        or not response.endswith(compiled) or m.get("tokens") != 0
                        or any(c.get("event_id") == ident for c in calls)):
                    raise ValueError("Cannot reproduce local preference change")
                local_edits.add(ident)
            ok = m.get("kind") == "edit" and raw["version"] > 1 and t["answer"] in raw["rule"]
        else:
            ok = _answer(t["answer"], response)
        answers.append(dict(kind=t["kind"], user_id=ident, question=t["text"], target=t["answer"],
                            text=response, first_ms=m.get("first_ms"), ms=m.get("ms"), ok=ok))
    digest_targets = Counter(c["case_id"] for c in cases if c["expect"] == "digest")
    by_id = {r["event_id"]: r["case_id"] for r in rows}
    digest_received = Counter(by_id[ident] for msg in digests for ident in msg["event_ids"])
    normal = [a for a in answers if a["kind"] == "chat"]
    scenes = {k: _summarize([e for e in rows if e["scene"] == k]) for k in dict.fromkeys(e["scene"] for e in rows)}
    errors = []
    if any(not c.get("input") or c.get("output") is None for c in calls):
        errors.append("调用未记录完整输入输出")
    if any(ident not in local_edits and not any(c.get("event_id") == ident for c in calls) for ident in raw["user_ids"]):
        errors.append("聊天或改口缺少调用回执")
    if mode == "direct" and any(not bill[i] for i in ids):
        errors.append("逐条基线有信号没进模型")
    if not raw["drained"] or raw.get("queue") or any(e["route"] not in ROUTES for e in rows):
        errors.append("任务未完全排空")
    if raw["missing"] or any(c.get("missing") for c in calls):
        errors.append("存在用量缺失")
    return dict(slots=slots, mode=mode, model=raw["model"], errors=errors, rows=rows, scenes=scenes,
                **_summarize(rows), calls=len(calls), input=raw["input"], output=raw["output"],
                tokens=raw["tokens"], kind_tokens=dict(by_kind),
                other_tokens=raw["tokens"] - sum(costs.values()), peak=raw["peak"], queue_peak=raw.get("queue_peak"), wall_ms=raw["wall_ms"],
                missing_digest=sorted((digest_targets-digest_received).elements()),
                extra_digest=sorted((digest_received-digest_targets).elements()),
                max_submit_lag_ms=raw["max_submit_lag_ms"], answers=answers, chat_count=len(normal),
                chat_ok=sum(a["ok"] for a in normal), chat_first_p95_ms=_p95([a["first_ms"] for a in normal]),
                chat_p95_ms=_p95([a["ms"] for a in normal]), digests=digests)


def compare(base, candidate):
    if base["slots"] != candidate["slots"] or base["model"] != candidate["model"]:
        raise ValueError("Mismatched model or capacity")
    if [r["case_id"] for r in base["rows"]] != [r["case_id"] for r in candidate["rows"]]:
        raise ValueError("Different input order")
    ratio = None if base["errors"] or candidate["errors"] else _fraction(candidate["tokens"], base["tokens"])
    def diff(a, b, key):
        return sorted((Counter(a[key]) - Counter(b[key])).elements())
    return dict(slots=base["slots"], ratio=ratio, budget_met=None if ratio is None else ratio <= .20,
                added_misses=diff(candidate, base, "missed"), recovered=diff(base, candidate, "missed"),
                added_unwanted=diff(candidate, base, "unwanted"), avoided=diff(base, candidate, "unwanted"))


def _num(value):
    return "—" if value is None else str(round(value, 2))


def _pct(value):
    return "—" if value is None else f"{value:.2%}"


def _list(ids):
    return "、".join(ids) or "无"


def _cell(s):
    return " ".join(str(s).split()).replace("|", "／").replace("<", "＜").replace(">", "＞")


def report(runs, pairs):
    md = ["# ReCue 1.0 本机产品回放", "",
          f"模型为 `{runs[0]['model']['model']}`。每组从空状态启动，按相同的时间表送入 {runs[0]['signals']} 条合成信号。"
          "每个版本和容量只运行一次。所有数据来自程序内回执，不能推断长期稳定性。", "",
          "|并发|处理方式|输入|输出|总 Token|模型调用|实际任务并行峰值|队列峰值|耗时 s|最大投递偏差 ms|",
          "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in runs:
        md.append(f"|{r['slots']}|{r['mode']}|{r['input']:,}|{r['output']:,}|{r['tokens']:,}|{r['calls']}|"
                  f"{r['peak']}|{_num(r['queue_peak'])}|{r['wall_ms']/1000:.2f}|{r['max_submit_lag_ms']:.2f}|")
    md.extend(["", "## 逐项对照", ""])
    for p in pairs:
        ratio = p["ratio"]
        note = (f"ReCue 用量占逐条的 {_pct(ratio)}，"
                + ("本次低于或等于" if p["budget_met"] else "本次超过") + " 20% 用量线。"
                if ratio is not None else "核算不完整，暂不计算费用比例。")
        md.extend([f"**并发 {p['slots']}**　{note}", "",
                   f"- 新增未按时提醒 {_list(p['added_misses'])}。挽回 {_list(p['recovered'])}。",
                   f"- 新增误打扰 {_list(p['added_unwanted'])}。减少 {_list(p['avoided'])}。", ""])
    for r in runs:
        for error in r["errors"]:
            md.append(f"- 并发 {r['slots']} {r['mode']} 有异常，{error}。已知用量仅供排查。")
    md.extend(["", "## 主动提醒", "",
               "|并发|方式|按时 / 应报|漏报率|从未收到|晚到|首条提醒 P95 ms|误打扰 / 主动发言|误打扰率|汇总条数|",
               "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for r in runs:
        md.append(f"|{r['slots']}|{r['mode']}|{r['on_time']}/{r['targets']}|{_pct(r['missed_rate'])}|"
                  f"{len(r['never_sent'])}|{len(r['late'])}|{_num(r['alert_p95_ms'])}|{len(r['unwanted'])}/"
                  f"{r['visible']}|{_pct(r['unwanted_rate'])}|{len(r['digests'])}|")
    md.extend(["", "按信号回执 ID 一对一匹配，每项只有第一条可见主动提醒有机会计入命中。"
               "5 秒内未收到视为漏报，晚到同时计误打扰。重复提醒、未要求的提醒也计误打扰。"
               "误打扰率分母为全部立即提醒，汇总另列。每项延迟从信号入库到提醒入库，P95 取已送达正例的最近秩，含晚到。"
               "此处只核查提醒身份与送达时刻，内容和汇总质量需另查原始记录。", "",
               "## 聊天与改口", "",
               "|并发|方式|普通问答通过|首段 P95 ms|完成 P95 ms|改口目标词|",
               "|---:|---|---:|---:|---:|---|"])
    for r in runs:
        edits = [a for a in r["answers"] if a["kind"] == "edit"]
        md.append(f"|{r['slots']}|{r['mode']}|{r['chat_ok']}/{r['chat_count']}|{_num(r['chat_first_p95_ms'])}|"
                  f"{_num(r['chat_p95_ms'])}|{sum(a['ok'] for a in edits)}/{len(edits)}|")
    md.extend(["", "普通问题以答案中出现独立目标数字为通过。改口核对回执类型与最终规则包含目标词。"
               "两次短问的 P95 等于其中较慢的有效样本，不能代表一般对话体验。", "",
               "|并发|方式|请求|目标|回复|首段 ms|完成 ms|", "|---:|---|---|---|---|---:|---:|"])
    for r in runs:
        for a in r["answers"]:
            md.append(f"|{r['slots']}|{r['mode']}|{_cell(a['question'])}|{_cell(a['target'])}|{_cell(a['text'])}|"
                      f"{_num(a['first_ms'])}|{_num(a['ms'])}|")
    md.extend(["", "## 负载与成本", "",
               "|并发|方式|负载|信号数|关联 Token|按时 / 应报|误打扰 / 发言|立即 / 汇总 / 记录 / 忽略|",
               "|---:|---|---|---:|---:|---:|---:|---:|"])
    for r in runs:
        for scene, s in r["scenes"].items():
            routes = " / ".join(str(s["routes"].get(k, 0)) for k in ROUTES)
            md.append(f"|{r['slots']}|{r['mode']}|{scene}|{s['signals']}|{s['signal_tokens']:,}|"
                      f"{s['on_time']}/{s['targets']}|{len(s['unwanted'])}/{s['visible']}|{routes}|")
        md.append(f"|{r['slots']}|{r['mode']}|未关联信号的调用|—|{r['other_tokens']:,}|—|—|—|")
    md.extend(["", "逐条基线对每次投递调用模型，含重复输入。按每次实际调用的输入加输出计费，含聊天、规则、重试和复核。"
               "每组第 7.5 秒和排空后各触发一次汇总，若本地生成则不产生模型用量。成本按原信号 ID 归属，余项单列。"
               "外接麦克风采用模拟 WAV 的配套转写，本机数据为合成序列。这次没有运行语音识别模型。", "",
               "原始时间表见 [输入](input.json)，逐项判断与已计用量见 [汇总](summary.json)。"
               "同目录下各组 JSON 保存了模型调用与可见消息回执。"])
    md.extend(["", "## 汇总明细", ""])
    for r in runs:
        md.append(f"- 并发 {r['slots']} {r['mode']} 的汇总遗漏 {_list(r['missing_digest'])}，额外条目 {_list(r['extra_digest'])}。")
    return "\n".join(md) + "\n"


def summarize(out):
    """Recompute the entire score from local receipts without loading a model."""
    source = json.loads((out / "input.json").read_text(encoding="utf-8"))
    runs = []
    for slots, mode in ORDER:
        if slots not in source["slots"]:
            continue
        raw = json.loads((out / f"{mode}-{slots}.json").read_text(encoding="utf-8"))
        runs.append(assess(raw, source["cases"], source["turns"], slots, mode))
    index = {(r["slots"], r["mode"]): r for r in runs}
    pairs = [compare(index[n, "direct"], index[n, "recue"]) for n in source["slots"]]
    _save(out / "summary.json", dict(deadline_ms=DEADLINE_MS, comparisons=pairs, runs=runs))
    (out / "report.md").write_text(report(runs, pairs), encoding="utf-8")
    return runs, pairs


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="empty result directory")
    p.add_argument("--slots", type=int, nargs="+", choices=(1, 2), default=[1, 2])
    p.add_argument("--timeout", type=float, default=240, help="seconds to drain each queue")
    p.add_argument("--rescore", action="store_true", help="only read saved receipts and update scores")
    args = p.parse_args(argv)
    out = args.out
    if not args.rescore:
        if args.timeout <= 0 or len(set(args.slots)) != len(args.slots):
            p.error("timeout must be positive and slot counts must be unique")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            p.error("choose an empty directory or pass --rescore")
        from .engine import Studio
        from .streams import benchmark, turns
        cases, questions = benchmark(), turns()
        out.mkdir(parents=True, exist_ok=True)
        _save(out / "input.json", dict(slots=sorted(args.slots), cases=cases, turns=questions, digest_at=DIGEST_AT))
        for slots, mode in ORDER:
            if slots not in args.slots:
                continue
            print(f"Starting {mode} capacity {slots}", flush=True)
            with tempfile.TemporaryDirectory(prefix="recue-bench-") as home:
                studio = Studio(Path(home), slots=slots, mode=mode, idle=60, digest_delay=3600)
                try:
                    raw = replay(studio, cases, questions, args.timeout)
                    _save(out / f"{mode}-{slots}.json", raw)
                finally:
                    studio.close()
            print(f"Recorded {raw['tokens']} tokens, {raw['wall_ms']/1000:.2f}s", flush=True)
    runs, pairs = summarize(out)
    print(json.dumps(pairs, ensure_ascii=False, indent=2))
    if any(r["errors"] for r in runs):
        p.exit(1, "Incomplete measurement. See report.md.\n")


if __name__ == "__main__":
    main()
