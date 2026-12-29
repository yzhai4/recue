"""Paired target changes, measured confirmation costs and a separate static estimate."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import confirmation, pressure, transfer
from .adapter import SYMPTOM
from .tables import CUTS as LABELS, fraction, latency, rate
from .analysis import distribution, read_json, require, verified_rows
from .cases import PROFILES
from .runtime import accepts_reply

PATHS = ("confirm-v1","fresh-v1","pressure-v1")
CUTS = ("all", *PROFILES, "r1", "r2")


def identity(a):
    """Every field participates in matching, including the incident and rule version."""
    return (a["project"],a["job"],a["claim"],a["rule"],tuple(a["refs"]),
            a.get("incident",a["refs"][-1]))


def outcomes(row, truth):
    goals = {identity(g):g for g in truth["goals"]}
    require(len(goals) == len(truth["goals"]), "duplicate required notice")
    hits, extra = {}, Counter()
    for a in row["alerts"]:
        key = identity(a)
        g = goals.get(key)
        if g and g["start"] <= a["t"] <= g["deadline"] and key not in hits:
            hits[key] = a["t"]-g["start"]
        else:
            extra[key] += 1
    return hits, extra


def explain(row, goal, by_id):
    ref = goal["refs"][-1]
    if any(identity(x)==identity(goal) and x["t"]>goal["deadline"] for x in row["expired"]):
        return "expired"
    if by_id[ref].source != "office":
        return "state_or_rule"
    history = []
    for c in row["calls"]:
        for pos,i in enumerate(c["ids"]):
            if by_id[i].ref == ref:
                history.append((c,pos))
    if not history:
        return "not_routed"
    c, pos = history[-1]
    if c.get("confirm"):
        return {"?":"confirmation_invalid", "F":"state_or_rule"}.get(c["text"],"confirmation_rejected")
    if pos not in c["kept"]:
        return "screen_single" if len(c["ids"])==1 else "screen_batch"
    if c["text"]=="?":
        return "invalid"
    if c["text"][pos] == "F":
        return "state_or_rule"
    return "multi_negative" if len(c["kept"]) > 1 else "single_negative"


def pair(rows, events, truth, reference, candidate="guarded"):
    """The input, repeat, capacity and branch must match before any outcomes are compared."""
    old, new = rows[reference],rows[candidate]
    require(all(old[k]==new[k] for k in ("slots","rep","scenario","inputs")), "not a pair")
    source = {s.id:s for s in events}
    goals = {identity(g):g for g in truth["goals"]}
    a, bad_a = outcomes(old,truth)
    b, bad_b = outcomes(new,truth)
    common = a.keys() & b.keys()
    lost, gained = a.keys()-b.keys(), b.keys()-a.keys()
    count = Counter(both=len(common), lost=len(lost), gained=len(gained),
                    neither=len(goals)-len(common)-len(lost)-len(gained),
                    new_false=sum((bad_b-bad_a).values()), fixed_false=sum((bad_a-bad_b).values()),
                    same_set=int(not lost and not gained and bad_a==bad_b), pairs=1)
    details = []
    for kind, diff in (("lost",sorted(lost)),("gained",sorted(gained)),
                       ("new_false",sorted((bad_b-bad_a).elements())),
                       ("fixed_false",sorted((bad_a-bad_b).elements()))):
        for key in diff:
            item = source[key[-1]]
            reason = (explain(new if kind=="lost" else old,goals[key],source)
                      if kind in ("lost","gained") else None)
            details.append(dict(change=kind, reason=reason, project=key[0], task=key[1], claim=key[2], message=item.body,
                                source=item.channel, incident=key[-1], refs=list(key[-2]), rule=key[3],
                                rep=old["rep"], scene=old["scenario"]))
    return count,[b[key]-a[key] for key in common],details


def static_estimate(path):
    """Only L2 r1-n1. Counterfactual accounting, NEVER a measured result."""
    result = Counter()
    by_scene = defaultdict(dict)
    with gzip.open(path/"r1-n1.jsonl.gz","rt",encoding="utf8") as f:
        for line in f:
            r = json.loads(line)
            by_scene[r["scenario"]][r["arm"]] = r
    for i in range(12):
        for branch in "ABC":
            arms = by_scene[transfer.case_id(i,branch)]
            events, truth = transfer.build(i,branch)
            by_id = {s.id:s for s in events}
            reference = {c["ids"][0]:c for c in arms["direct"]["calls"]}
            cost = lambda c:c["prompt"]+c["output"]
            result["baseline"] += sum(map(cost,arms["direct"]["calls"]))
            result["before"] += sum(map(cost,arms["recue"]["calls"]))
            blocked = set()
            for c in arms["recue"]["calls"]:
                if c["kind"]!="route" or c["retry"] or by_id[c["ids"][0]].channel!="group":
                    continue
                if len(c["ids"])==1 and not SYMPTOM.search(by_id[c["ids"][0]].body):
                    result.update(saved=cost(c), skipped=1)
                    blocked.add(c["ids"][0])
                if len(c["kept"])>1:
                    for key,label in zip(c["ids"],accepts_reply("route",c["text"],len(c["ids"])) or ""):
                        if label == "F":
                            result.update(extra=cost(reference[key]), checks=1)
                            if reference[key]["text"] != "F":
                                blocked.add(key)
            remaining = [a for a in arms["recue"]["alerts"] if a["incident"] not in blocked]
            simulated = dict(arms["recue"],alerts=remaining)
            hits, bad = outcomes(simulated,truth)
            prior, false = outcomes(arms["direct"],truth)
            result.update(hit=len(hits), false=sum(bad.values()),
                          equal=int(hits.keys()==prior.keys() and bad==false), pairs=1)
    result["estimated"] = result["before"]-result["saved"]+result["extra"]
    result["budget"] = result["baseline"]//5
    return dict(result)


def blocks(path,study):
    if study=="pressure":
        events,truth = pressure.stimulus()
        for rep,slots,arms in pressure.schedule():
            data = {}
            with gzip.open(path/f"r{rep}-n{slots}.jsonl.gz","rt",encoding="utf8") as f:
                for line in f:
                    r=json.loads(line)
                    data[r["arm"]]=r
            require(set(data)==set(arms),"missing pressure arm")
            yield data, events, truth, None
        return
    spec = read_json(path/"manifest.json")
    obj = confirmation.CONFIRM if study=="confirm" else confirmation.FRESH
    bucket = {}
    for run,i,b in verified_rows(path,spec,read_json(path/"complete.json")):
        require(run["arm"] not in bucket, "duplicate method")
        bucket[run["arm"]] = run
        if len(bucket)==len(obj.arms):
            require(set(bucket)==set(obj.arms), "unmatched arms")
            yield bucket,*obj.build(i,b),PROFILES[i%4]
            bucket = {}
    require(not bucket, "missing pair")


def sensitivity(families):
    """Remove one full script at a time, including all branches and timing repeats."""
    overall = sum(families.values(),Counter())
    def without(key):
        group = families[key]
        a,b = overall["baseline"]-group["baseline"], overall["measured"]-group["measured"]
        require(a>0 and b>0,"empty sensitivity subset")
        return dict(direct=a,guarded=b,remaining_pct=round(100*b/a,5),
                    lost=overall["lost"]-group["lost"],new_false=overall["new_false"]-group["new_false"],
                    budget_ok=(5*b<=a))
    return {key:without(key) for key in sorted(families)}


def compare(path):
    summary = read_json(path/"summary.json")
    study = summary["study"]
    require(study in ("confirm","fresh","pressure"), "wrong comparison study")
    refs = ("direct","recue") if study=="pressure" else ("direct","recue","screen")
    records = defaultdict(Counter)
    cost, waiting = defaultdict(Counter), defaultdict(list)
    families = defaultdict(lambda:defaultdict(Counter))
    deltas, details = defaultdict(list), defaultdict(list)
    for data, events, truth, profile in blocks(path,study):
        new = data["guarded"]
        slots = str(new["slots"])
        cuts = ["all",f"r{new['rep']}"] + ([profile] if profile else [])
        chain = {c["seq"]:c for c in new["calls"]}
        calls = [c for c in chain.values() if c.get("confirm")]
        for cut in cuts:
            k = slots,cut
            for c in calls:
                parent = chain[c["parent"]]
                waiting[k].append(c["start"]-parent["applied"])
                cost[k].update(checks=1, charge=c["prompt"]+c["output"],
                               positive=int(c["text"]=="F"),
                               negative=int(c["text"]=="N"), invalid=int(c["text"] not in ("F","N")))
        for ref in refs:
            tally, delta, changes = pair(data,events,truth,ref)
            if ref=="direct" and profile:
                script = new["scenario"].rsplit("-",1)[0]
                def charge(r):
                    return sum(c["prompt"]+c["output"] for c in r["calls"])
                families[slots][script].update(baseline=charge(data["direct"]),measured=charge(new),
                                               lost=tally["lost"],new_false=tally["new_false"],runs=1)
            for cut in cuts:
                records[slots,cut,ref].update(tally)
                deltas[slots,cut,ref].extend(delta)
            details[slots,ref].extend(changes)
    output = dict(study=study, slots={})
    for n in ("1","2"):
        output["slots"][n] = {}
        for cut in (("all","r1","r2") if study=="pressure" else CUTS):
            groups = summary["slots"][n][cut]
            b = groups["guarded"]
            direct = groups["direct"]
            result = dict(token_pass=5*b["tokens"] <= direct["tokens"],
                          headroom=direct["tokens"]//5-b["tokens"], vs={})
            proof = cost[n,cut]
            require(proof["checks"] == b["confirmations"] and proof["charge"] == b["confirmation_tokens"]
                    and proof["positive"] == b["confirmed_positive"], "check ledger")
            result["verification"] = {key:proof[key] for key in ("checks","positive","negative","invalid","charge")}
            result["verification"]["queue_ms"] = distribution(waiting[n,cut])
            for ref in refs:
                a = groups[ref]
                g = records[n,cut,ref]
                require(a["runs"]==g["pairs"]==b["runs"]
                        and g["both"]+g["lost"]==a["hit"] and g["both"]+g["gained"]==b["hit"]
                        and g["neither"]+g["lost"]+g["gained"]+g["both"]==a["required"]==b["required"]
                        and a["false"]+g["new_false"]-g["fixed_false"]==b["false"],"paired totals")
                ratio_ok = (b["false"]*a["visible"]<=a["false"]*b["visible"]
                            if a["visible"] and b["visible"] else None)
                matches = dict(g, alert_delta=distribution(deltas[n,cut,ref]),
                               no_new_error=(not g["lost"] and not g["new_false"] and ratio_ok is True))
                if cut=="all":
                    matches["changes"] = details[n,ref]
                result["vs"][ref] = matches
            result["passes"] = result["token_pass"] and result["vs"]["direct"]["no_new_error"]
            output["slots"][n][cut] = result
        if study!="pressure":
            require(len(families[n])==12 and all(f["runs"]==6 for f in families[n].values()), "script groups")
            output.setdefault("omit_script",{})[n] = sensitivity(families[n])
    return output


NAMES = {"direct":"逐条", "recue":"原合批", "screen":"加单条初筛", "verify":"加复核",
         "guarded":"初筛＋复核", "single":"初筛后单问"}
WHY = {"expired":"判定后已过期", "state_or_rule":"状态或规则",
       "not_routed":"没有进入模型队列", "confirmation_invalid":"复核格式错误",
       "confirmation_rejected":"复核未确认", "screen_single":"单条初筛",
       "screen_batch":"批内初筛", "invalid":"原判格式错误",
       "multi_negative":"多行未选中", "single_negative":"单行未选中"}
HEADINGS = {"confirm":"原文案复现", "fresh":"更换文案", "pressure":"一分钟压力流"}
RESULT = Path("notes/comparison.md")


def pct_left(g,d):
    return f"{100*g['tokens']/d['tokens']:.3f}%"


def display(x):
    return "—" if x is None else f"{x:.1f}"


def matrix(lines, columns, values):
    headers = columns.split()
    lines.append("|"+"|".join(headers)+"|")
    lines.append("|---|---|"+"---:|"*(len(headers)-2))
    for row in values:
        require(len(headers)==len(row),"mismatched table")
        lines.append("|"+"|".join(map(str,row))+"|")
    lines.append("")


def headline(lines, estimate, studies):
    e = estimate
    lines.extend(["# 单条初筛与正候选复核，能否同时保住提醒并省八成？", "",
        "[实验设计](confirmation.md) · [交互查看](https://yzhai4.github.io/recue/bench.html) · "
        "[其余实验](tables.md) · [完整短答](replies.md) · [回到报告](local.md)", "",
        "每个容量各用两轮相同信号比较。主候选为 **初筛＋复核**。每次普通群消息都先查故障词。"
        "实际入模至少两行且模型选中某条时，再用相同模型和逐条提示对该条单问一次。"
        "所有新请求都排队、计时、计费。原合批为此前的 L2，只对原来多条的普通批次初筛。", "",
        "## 逐条基线与主候选", "",
        "合格需要同时满足三个条件。总量不超过同流逐条的五分之一，逐目标无新增漏报，"
        "且无新增误扰、误扰率不升。每个设置单独判定。挽回其他目标不抵扣新增错误。"
        "下表的余量是逐条总量整除 5 后减去候选用量，负数表示超支。", ""])
    headline_rows = []
    for summary, paired in studies:
        for n in ("1","2"):
            g = summary["slots"][n]["all"]
            check = paired["slots"][n]["all"]
            delta = check["vs"]["direct"]
            headline_rows.append((HEADINGS[summary["study"]],n,g["direct"]["tokens"],g["guarded"]["tokens"],
                                  pct_left(g["guarded"],g["direct"]),rate(g["guarded"]["saved_pct"]),
                                  check["headroom"],delta["lost"],delta["gained"],delta["new_false"],
                                  "通过" if check["passes"] else "未通过"))
    matrix(lines,"输入 并发 逐条Token 候选Token 剩余 节省 余量 新漏 挽回 新误扰 同时通过",headline_rows)
    lines.extend(["### 这个比例多依赖脚本选择？", "",
        "只改统计范围，不再推理。每次移除一个完整脚本，包括其三种改口和两次测量，"
        "以其余 11 个脚本的总量重新计算。再单独排除整类重投压力。"
        "这是描述性敏感度检查，不能当作置信区间。单个脚本的结果保存在 paired.json 的 omit_script。", ""])
    ranges = []
    for summary,paired in studies:
        if "omit_script" not in paired:
            continue
        for n,leave in paired["omit_script"].items():
            amounts = [g["remaining_pct"] for g in leave.values()]
            passed = sum(g["budget_ok"] for g in leave.values())
            total = summary["slots"][n]["all"]
            repeat = summary["slots"][n]["repeat"]
            d,r = [total[k]["tokens"]-repeat[k]["tokens"] for k in ("direct","guarded")]
            ranges.append((HEADINGS[summary["study"]], n, f"{min(amounts):.3f}%",f"{max(amounts):.3f}%",
                           f"{passed}/{len(leave)}",d,r,f"{100*r/d:.3f}%"))
    matrix(lines,"输入 并发 最少剩余 最多剩余 成本过线 去重投组逐条Token 去重投组候选Token 去重投组剩余",ranges)
    lines.extend(["## 19.54% 从哪里来", "",
        "下面第一行是 **事后静态估算**，取此前 L2 第一轮单槽的 36 个配对。"
        f"从 {e['before']:,} 中扣去 {e['skipped']} 次单条调用的 {e['saved']:,} Token，"
        f"借用逐条回执为 {e['checks']} 个待确认项加回 {e['extra']:,} Token。"
        f"当时提醒集合有 {e['equal']}/{e['pairs']} 对与逐条相同，未重新排队或生成。", "",
        "第二行是重新启动引擎后，同一段输入、相同容量、第一轮的独立运行。"
        "这段已参与构思方法，只检验算式能否落地。上表以两轮合计为准。[核对每轮及每项复核的估算误差](forecast.md)。", ""])
    first = studies[0][0]["slots"]["1"]["r1"]
    r = first["guarded"]
    matrix(lines,"单槽首轮 逐条Token 原合批Token 筛掉单条 复核数 复核Token 候选Token 剩余 余量 按时 误扰 逐条同结果",
           [("估算",e["baseline"],e["before"],e["skipped"],e["checks"],e["extra"],e["estimated"],
             f"{e['estimated']/e['baseline']:.5%}",e["budget"]-e["estimated"],e["hit"],e["false"],e["equal"]),
            ("实测",first["direct"]["tokens"],first["recue"]["tokens"],r["screened_singles"],
             r["confirmations"],r["confirmation_tokens"],r["tokens"],pct_left(r,first["direct"]),
             -r["over_target"],r["hit"],r["false"],
             studies[0][1]["slots"]["1"]["r1"]["vs"]["direct"]["same_set"])])
    lines.extend(["## 怎样阅读", "",
        "- 时间单位为毫秒，按最近秩读 P95。聊天从计划到达起算。首段指工作线程收到第一段非空正文，"
        "答完指完整答复回到事件循环。命中提醒从事件或触发补报的改口到写入本地队列，漏报不计入其分位数。",
        "- 总量为提示与生成之和。聊天、改口、重试、复核和过期工作均计入，相同预热另列。"
        "误扰率按错误提醒数除以实发数，分母为空时显示横线。这里评的是规则合规性。",
        "- 同一容量、轮次、脚本、输入、任务、规则版本、项目、证据和时限逐项配对。"
        "两边都命中的才计算提醒延迟差，负数表示主候选更快。误扰按身份和次数匹配，另列新增和消除。",
        "- 两个短流实验每组每个容量有 72 条流、3,456 条外部信号、216 个短问、72 次改口和 216 个应报目标。"
        "长流每组每个容量有两次独立启动、每次 60 秒输入（20 条办公消息/秒），共 52 个应报目标。"
        "同批文字和模板多次使用，不能把这些条目当成独立用户。", ""])


def render(lines, summary, paired):
    nlist = ("1","2")
    study = summary["study"]
    slots = summary["slots"]
    prefix = study+"-v1"
    ref = paired["slots"]
    arms = [k for k in NAMES if k in slots["1"]["all"]]
    rows = [(n, NAMES[k], slots[n]["all"][k]) for n in nlist for k in arms]
    lines.extend(["## "+HEADINGS[study],"",
        f"[全部账单](../results/{prefix}/summary.json) · [逐项变化](../results/{prefix}/paired.json) · "
        f"[错误清单](../results/{prefix}/issues.json)", "",
        f"共 {summary['runs']} 次回放，另有 {summary['warm_calls']} 次预热，{summary['warm_tokens']} Token。", ""])
    matrix(lines,"并发 方法 请求 提示 输出 总Token 节省 问答Token 改口Token 重试Token 复核Token",
           [(n,k,g["calls"],g["prompt"],g["output"],g["tokens"],rate(g["saved_pct"]),g["chat_tokens"],
             g["edit_tokens"],g["retry_tokens"],g.get("confirmation_tokens",0)) for n,k,g in rows])
    matrix(lines,"并发 方法 按时/应报 漏报 误扰/实发 误扰率 提醒P95 群聊命中 机器人命中 本机命中",
           [(n,k,fraction(g,"hit","required"),g["miss"],fraction(g,"false","visible"),rate(g["false_pct"]),
             latency(g,"alert"),*(fraction(g,"hit_"+c,"required_"+c) for c in ("group","bot","telemetry")))
            for n,k,g in rows])
    matrix(lines,"并发 方法 聊天排队P95 首段P95 答完P95 短问核对 改口P95 改口核对 积压峰值 排空最长 过期拦截",
           [(n,k,latency(g,"chat_wait"),latency(g,"chat_ttft"),latency(g,"chat_complete"),
             fraction(g,"chat_ok","chat_calls"),latency(g,"edit_complete"),fraction(g,"edit_ok","edit_calls"),
             g["queue_peak"]["max"],latency(g,"drain","max"),g["expired"]) for n,k,g in rows])
    lines.extend(["### 主候选逐项核对","",
                  "新漏表示参照按时发出、主候选未按时发出。积压是待调度任务峰值，排空从末次计划到达起算。"
                  "过期拦截包含原本就不该发的项目。短问核对沿用预设计分，另保留完整短答检查。",""])
    pairs = [(n,NAMES[k],v) for n in nlist for k,v in ref[n]["all"]["vs"].items()]
    matrix(lines,"并发 参照 同中 新漏 挽回 同漏 新误扰 消除误扰 结果相同的流 提醒差P50 提醒差P95",
           [(n,k,v["both"],v["lost"],v["gained"],v["neither"],v["new_false"],v["fixed_false"],
             fraction(v,"same_set","pairs"),display(v["alert_delta"]["p50"]),display(v["alert_delta"]["p95"]))
            for n,k,v in pairs])
    rows = [(n,ref[n]["all"]["verification"],slots[n]["all"]["guarded"]) for n in nlist]
    matrix(lines,"并发 筛掉单条 复核 确认 否决 格式错误 复核Token 复核排队P95",
           [(n,g["screened_singles"],v["checks"],v["positive"],v["negative"],v["invalid"],
             v["charge"],display(v["queue_ms"]["p95"])) for n,v,g in rows])
    lines.extend(["复核排队从原批回答交给调度器到单行复核开始计时。否决中可能有真提醒。"
                  "下列是与各参照相比新增漏报的最后可见处理环节，无法仅凭回执确定模型内部原因。", ""])
    for n,k,v in pairs:
        reasons = Counter(x["reason"] for x in v["changes"] if x["change"]=="lost")
        if reasons:
            lines.append(f"- 并发 {n} 相对{k}新增 {v['lost']} 条。" +
                         "，".join(f"{WHY[code]} {count} 条" for code,count in sorted(reasons.items()))+"。")
    if not any(g["lost"] for _,_,g in pairs):
        lines.append("与这些参照逐条配对，均未出现新增漏报。")
    lines.extend(["","### 逐条与主候选分组","",
                  "轮次和负载分别切分相同数据。以下每行的误扰、按时和延迟依次为逐条与主候选。"
                  "全量结果只看每个容量两轮合计。", ""])
    cuts = [(n,LABELS[cut],slots[n][cut]["direct"],slots[n][cut]["guarded"],v["vs"]["direct"])
            for n in nlist for cut,v in ref[n].items() if cut!="all"]
    matrix(lines,"并发 切片 逐条Token 候选Token 剩余 节省 按时 误扰/实发 新漏 挽回 新误扰 首段P95 答完P95 提醒P95",
           [(n,k,a["tokens"],b["tokens"],pct_left(b,a),rate(100*(a["tokens"]-b["tokens"])/a["tokens"]),
             f"{a['hit']}→{b['hit']}/{b['required']}",
             fraction(a,"false","visible")+"→"+fraction(b,"false","visible"),
             v["lost"],v["gained"],v["new_false"],
             *(latency(a,p)+"→"+latency(b,p) for p in ("chat_ttft","chat_complete","alert")))
            for n,k,a,b,v in cuts])
    matrix(lines,"并发 同题数 完全同答 首段更早 首段差P95 答完更早 答完差P95",
           [(n,g["n"],g["same_answer"],g["earlier_first"],latency(g,"first"),
             g["earlier_complete"],latency(g,"complete"))
            for n,g in [(n,summary["paired_chat"][n]["guarded_minus_direct"]) for n in nlist]])
    lines.extend(["上表先按问题把主候选的时间减去逐条，再在差值上取分位数。", ""])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check",action="store_true")
    cli.add_argument("--study", type=Path, help="compute only the paired results for a completed local study")
    args = cli.parse_args()
    if args.study:
        path = args.study
        summary = read_json(path/"summary.json")
        require(summary["rounds"]==2 and summary["study"] in HEADINGS, "expected a two-round comparison")
        paired = compare(path)
        raw = (json.dumps(paired,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
        if args.check:
            require((path/"paired.json").read_bytes()==raw,"paired changes differ from the archive")
        else:
            (path/"paired.json").write_bytes(raw)
        for n,v in paired["slots"].items():
            item = v["all"]
            delta = item["vs"]["direct"]
            print(f"slots={n}, vs direct: {item['headroom']} tokens left in budget, "
                  f"{delta['lost']} new misses, {delta['gained']} recovered, {delta['new_false']} new false alerts")
        return
    root = Path("results")
    estimate = static_estimate(root/"transfer-v1")
    studies, outputs, lines = [], {}, []
    for name in PATHS:
        path = root/name
        paired = compare(path)
        studies.append((read_json(path/"summary.json"),paired))
        outputs[path/"paired.json"] = (json.dumps(paired,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
    headline(lines, estimate, studies)
    for summary, paired in studies:
        render(lines,summary,paired)
    lines.append("从归档重建本文及逐项变化文件可用 `python3 -m recue.live.comparison`。")
    outputs[RESULT] = ("\n".join(lines)+"\n").encode()
    for path, raw in outputs.items():
        if args.check:
            require(path.read_bytes()==raw, f"stale comparison {path}")
        else:
            path.write_bytes(raw)
    print("PASS: reconstructed paired changes and the separate L2 static estimate.")


if __name__ == "__main__":
    main()
