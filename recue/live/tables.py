"""Build the human-readable metric tables from the checked offline summaries."""

import argparse
from pathlib import Path

from .analysis import read_json, require
from .cases import METHODS
from .outcomes import compare
from .transfer import ARMS
from .isolation import ARMS as ISOLATION

DEST = Path("notes/tables.md")
NAMES = {"alone":"仅聊天", "direct":"逐条", "dedup":"仅去重", "filtered":"去重＋过滤",
         "recue":"ReCue", "original":"原逐条", "dense":"原合批", "indexed":"改行号", "guarded":"初筛＋复核"}
CUTS = dict(quiet="稀疏", burst="突发", repeat="重投", rush="急件插队",
            r1="第一轮", r2="换序复测", A="补报", B="只记录", C="只报新增")


def rate(x):
    return "—" if x is None else f"{x:.2f}%"


def latency(g, key, p="p95"):
    n = g["ms"][key][p]
    if n is None:
        return "—"
    return "＜1" if 0 < n < 1 else f"{n:.1f}"


def fraction(g, num, den):
    return "—" if not g[den] else str(g[num])+"/"+str(g[den])


def render(summary, title, lines, source):
    add = lines.append
    second = summary["study"] == "transfer"
    third = summary["study"] == "isolation"
    arms = ISOLATION if third else ARMS if second else METHODS
    main = "isolated" if third else "recue"
    labels = dict(NAMES, recue="前版合批", pooled="同筛合问", isolated="ReCue 单问") if third else NAMES
    groups = summary["slots"]
    require(summary["rounds"] == 2 and summary["runs"] == (576 if third else 768 if second else 624), "two rounds")
    add("## "+title)
    add("")
    if third:
        add("四个方法共用行号提示。前版合批在新文案上重跑 L2。同筛合问与 ReCue 单问对普通群消息"
            "都筛话题和故障线索，只有送交模型的组织方式和等待时间不同。本节的预算及分组以单问为准。")
    elif second:
        add("原合批与原逐条都使用四分类。改行号、ReCue 与逐条都用行号提示，ReCue 另加批内初筛。"
            "以下两套节省率各用匹配的逐条总量计算。")
    else:
        add("所有方法使用四分类。ReCue 在去重与过滤的基础上合批处理普通群消息。")
    add("")
    add(f"共 {summary['runs']} 次回放。每段另有两次相同预热，合计 {summary['warm_calls']} 次、"
        f"{summary['warm_tokens']} Token，未归入任一方法。")
    add("")
    both = [(n, labels[arm], groups[n]["all"][arm]) for n in ("1","2") for arm in arms]
    chat = both if third else [(n, labels[arm], groups[n]["all"][arm]) for n in ("1","2") for arm in (*arms,"alone")]

    def table(label, header, rows):
        add("### "+label)
        add("")
        add("| "+" | ".join(header.split())+" |")
        add("|---|---|"+"---:|"*(len(header.split())-2))
        for row in rows:
            assert len(row) == len(header.split())
            add("| "+" | ".join(str(col) for col in row)+" |")
        add("")

    table("总量与账单", "并发 方法 请求 输入 输出 总Token 较逐条省 事件Token 问答Token 改口Token 逐条重问",
          [(n, arm, g["calls"], g["prompt"], g["output"], g["tokens"], rate(g["saved_pct"]),
            g["route_tokens"], g["chat_tokens"], g["edit_tokens"], g["retries"])
           for n, arm, g in both])
    budget = [(n, key, groups[n][key][main]) for n in ("1", "2")
              for key in ("all", "quiet", "burst", "repeat", "rush")]
    table("距离总量减少八成还有多少", "并发 负载 八成目标下可用 实际总量 超出预算 普通群聊 其余调用",
          [(n, CUTS.get(key, "全部"), g["target_tokens"], g["tokens"], g["over_target"],
            g.get("route_group_tokens", 0), g["other_than_group"]) for n,key,g in budget])
    add("预算为匹配逐条总量的五分之一向下取整。超出预算为负表示有余量。其余调用包括机器人、"
        "问答和改口。成本拆分来自本轮账单，不预测删除普通群聊后实际能达到的性能。")
    add("")
    table("提醒质量与时限", "并发 方法 误扰/实发 误打扰率 按时/应报 及时召回 漏报 提醒P50 提醒P95 全部提醒正确的流",
          [(n, arm, fraction(g, "false", "visible"), rate(g["false_pct"]),
            fraction(g, "hit", "required"), rate(g["recall_pct"]), g["miss"],
            latency(g, "alert", "p50"), latency(g, "alert"), fraction(g, "exact", "runs"))
           for n, arm, g in both])
    targets, screens = compare(source, summary)
    table("同一件事是否被及时提醒", "并发 参照 共同命中 仅ReCue 仅参照 共同漏报 ReCue更早 延迟差P50 延迟差P95",
          [(n, labels[ref], g["both"], g["gained"], g["lost"], g["neither"], g["earlier"],
            latency(g, "change", "p50"), latency(g, "change"))
           for (n, ref), g in targets.items()])
    add("事后按轮次、场景、规则分支、任务、证据和时限配对。每行前四个结果之和为 216。"
        "更早次数与延迟差只取双方共同命中的目标，先逐条用 ReCue 减去参照再取分位数。")
    add("")
    if third:
        table("同一批候选的第一遍筛查", "并发 方法 普通行数 初筛跳过 应报中跳过 实际多行请求 其中应报数",
              [(n, name, g["eligible_rows"], g["screened"], g["screened_goals"],
                g.get("many_requests",0), g.get("many_goals",0))
               for n, name, g in both if name in (labels["pooled"],labels["isolated"])])
        add("复算器逐流核对合问与单问首遍交给模型的消息集合。该检查不包含格式错误后的重试。"
            "本地任务统计可包含被初筛挡住的单条消息。")
        add("")
    elif second:
        table("普通多行批次的第一遍初筛", "并发 方法 批内消息 初筛跳过 批内应报消息 应报中跳过",
              [(n, "ReCue", g["batch_rows"], g["skipped"], g["important"], g["hidden"])
               for n, g in sorted(screens.items())])
        add("按实际提交的行号核对初筛对哪些消息生效。单条、机器人消息和重问不计入第一遍。"
            "一条消息即使进入了提示，模型仍可能判错。改变初筛也会改变同批上下文和排队时间。")
        add("")
    add("按正文去重后，单、双并发的误扰分别涉及 "
        f"{screens[1]['false_texts']}、{screens[2]['false_texts']} 条不同文本（ReCue），"
        f"{screens[1]['direct_false_texts']}、{screens[2]['direct_false_texts']} 条不同文本（逐条）。"
        "同一条文字可能在多次回放中反复误报。")
    add("")
    table("普通问答与改口", "并发 方法 排队P95 首段P50 首段P95 答完P50 答完P95 最慢答完 短答核对 改口P95 改口核对",
          [(n, arm, latency(g, "chat_wait"), latency(g, "chat_ttft", "p50"),
            latency(g, "chat_ttft"), latency(g, "chat_complete", "p50"),
            latency(g, "chat_complete"), latency(g, "chat_complete", "max"),
            fraction(g,"chat_ok","chat_calls"), latency(g,"edit_complete"),
            fraction(g,"edit_ok","edit_calls")) for n, arm, g in chat])
    table("对话时段分解", "并发 方法 与后台重叠 排队P50 首段后P50 首段后P95 服务处理输入P95 服务生成P95",
          [(n, arm, fraction(g,"chat_background_overlap","chat_calls"),
            latency(g,"chat_wait","p50"), latency(g,"chat_after_first","p50"),
            latency(g,"chat_after_first"), latency(g,"chat_prompt_server"),
            latency(g,"chat_decode_server")) for n, arm, g in both])
    add("重叠按两条 HTTP 请求的起止区间相交判断。服务端输入及生成耗时读取 llama.cpp 的 timings。"
        "各列是独立分位数，不能相加，也不能单凭重叠推断因果。")
    add("")
    table("关键信号分通道观察", "并发 方法 机器人命中 机器人P95 普通群命中 普通群P95 本机命中 本机P95",
          [(n, arm, fraction(g, "hit_bot","required_bot"), latency(g,"alert_bot"),
            fraction(g, "hit_group","required_group"), latency(g,"alert_group"),
            fraction(g, "hit_telemetry","required_telemetry"), latency(g,"alert_telemetry"))
           for n, arm, g in both])
    table("格式、重问与并发证据", "并发 方法 合批 本地任务 错格式 重问Token HTTP峰值 槽峰值 满槽样本 采样错误 缓存未知 到达滞后P95",
          [(n, arm, g["batches"], g["local_batches"], g["invalid"], g["retry_tokens"],
            g["peak_http"], g["peak_server"], g["saturated"], g["poll_errors"],
            g["cache_unknown"], latency(g,"arrival_lag")) for n, arm, g in both])
    add("重问已计入总量。错格式是无法解析的分类或改口请求数，内容判断错误另计。"
        "合批统计工作线程收到的多条任务。本地任务表示没有向服务器发出请求。"
        "满槽样本是轮询看到全部槽位忙碌的次数，不能当作请求数或持续时间。")
    add("")
    comparison = {"recue_minus_direct":"ReCue 减逐条", "recue_minus_alone":"ReCue 减仅聊天",
                  "direct_minus_alone":"逐条减仅聊天"}
    if third:
        comparison.update(recue_minus_direct="前版减逐条", isolated_minus_direct="单问减逐条",
                          isolated_minus_pooled="单问减合问")
    table("同题配对差值", "并发 前者减后者 同题数 完全相同回答 首段更早 首段差P50 首段差P95 答完更早 答完差P50 答完差P95",
          [(n, comparison[k], g["n"], g["same_answer"], g["earlier_first"],
            latency(g, "first", "p50"), latency(g, "first"), g["earlier_complete"],
            latency(g,"complete","p50"), latency(g,"complete"))
           for n,b in sorted(summary["paired_chat"].items()) for k,g in sorted(b.items())])
    add("逐问题相减后再取分位数，负值表示前者较快。如有仅聊天参照，只与同轮 A 分支配对。"
        "所有配对先核对请求散列。差值包含系统波动。")
    add("")
    pairs = [(n, v, groups[n][k]["direct"], groups[n][k][main])
             for n in ("1","2") for k,v in CUTS.items()]
    table("分负载、分轮次和分规则", "并发 切片 每方回放 逐条Token ReCueToken 省 逐条首段 ReCue首段 逐条召回 ReCue召回 逐条误扰 ReCue误扰",
          [(n, cut, r["runs"], d["tokens"], r["tokens"], rate(r["saved_pct"]),
            latency(d,"chat_ttft"), latency(r,"chat_ttft"),
            fraction(d,"hit","required"), fraction(r,"hit","required"),
            fraction(d,"false","visible"), fraction(r,"false","visible")) for n,cut,d,r in pairs])
    add("表中首段为 P95。三种切分方式分别描述同一批回放，不可跨切分相加。")
    add("")


def render_diagnostics(lines, probe, extra):
    """Show repeated measurements separately from the principal two studies."""
    add = lines.append

    def header(fields, left=2):
        labels = fields.split()
        add("|"+"|".join(labels)+"|")
        add("|"+"---|"*left+"---:|"*(len(labels)-left))
    require(extra["study"] == "pressure" and extra["runs"] == 12, "complete pressure study")
    add("## 一分钟连续压力流")
    add("")
    add("[压力协议](pressure.md)固定每 50 毫秒一条订阅内办公消息，另有一条转写与 4 次本机更新。"
        "每种容量每种方法 2 次，共 2,400 条办公消息、24 个短问、2 次改口、52 项应报。"
        "重复使用复验文案，全部任务和修订不同。节省率只以压力流逐条为参照。")
    add("")
    add("此处 ReCue 指原行号合批。带复核的主候选见[逐项对照](comparison.md)。")
    add("")
    header("并发 方法 请求 输入 输出 总Token 省 重问 误扰/实发 按时/应报 因过期漏报")
    rows = [(n,arm,extra["slots"][n]["all"][arm]) for n in ("1","2") for arm in ("direct","recue","guarded")]
    for n, arm, g in rows:
        add(f"|{n}|{NAMES[arm]}|{g['calls']}|{g['prompt']}|{g['output']}|{g['tokens']}|"
            f"{rate(g['saved_pct'])}|{g['retries']}|{g['false']}/{g['visible']} ({rate(g['false_pct'])})|"
            f"{g['hit']}/{g['required']}|{g['expired_required']}|")
    add("")
    header("并发 方法 队列峰值 排空最长 排队P95 首段P95 答完P95 答完最慢 改口P95 短问核对 改口核对")
    for n, arm, g in rows:
        add(f"|{n}|{NAMES[arm]}|{g['queue_peak']['max']}|{latency(g,'drain','max')}|"
            f"{latency(g,'chat_wait')}|{latency(g,'chat_ttft')}|{latency(g,'chat_complete')}|"
            f"{latency(g,'chat_complete','max')}|{latency(g,'edit_complete')}|"
            f"{g['chat_ok']}/{g['chat_calls']}|{g['edit_ok']}/{g['edit_calls']}|")
    add("")
    add("以下每行一次完整的 60 秒压力回放。峰值按等待队列里的条目计算，排空时长从最后一条输入的"
        "预定到达时刻起算。提醒 P95 只含按时命中。过期拦截也可能拦下本来就不应发的消息。")
    add("")
    header("并发 轮次 方法 Token 队列峰值 排空 机器人 普通群 本机 误扰/实发 提醒P95 过期拦截", 3)
    for n in ("1","2"):
        for rep in ("r1","r2"):
            for arm in ("direct","recue","guarded"):
                g = extra["slots"][n][rep][arm]
                hits = "|".join(f"{g['hit_'+k]}/{g['required_'+k]}" for k in ("bot","group","telemetry"))
                add(f"|{n}|{rep[-1]}|{NAMES[arm]}|{g['tokens']}|{g['queue_peak']['max']}|"
                    f"{latency(g,'drain')}|{hits}|{g['false']}/{g['visible']}|{latency(g,'alert')}|{g['expired']}|")
    add("")
    add("## 双槽前后台重叠诊断")
    add("")
    add("[配对诊断协议](chat-probe.md)把四条普通消息安排在提问后 60 毫秒。每组测 72 遍，"
        "共 36 个短问各两次。聊天从提问起算，后台从消息到达起算。")
    add("")
    header("策略 调用 Token 答完P50 答完P95 后台开始P50 后台全完P95 正确短答 误扰/实发 命中/应报", 1)
    for arm, name in (("open","随时启动"), ("hold","等待聊天结束")):
        g = probe[arm]
        add(f"|{name}|{g['calls']}|{g['tokens']}|{latency(g,'chat_complete','p50')}|"
            f"{latency(g,'chat_complete')}|{latency(g,'background_start','p50')}|"
            f"{latency(g,'background_done')}|{g['chat_ok']}/72|{g['false']}/{g['visible']}|"
            f"{g['hit']}/{g['required']}|")
    add("")
    change = probe["hold_minus_open"]
    add(f"{change['pairs']} 对中，等待聊天结束的一组有 {change['faster_chat']} 次更早答完，"
        f"{change['same_outputs']} 对所有原答完全相同。以下为逐对相减的毫秒数，负值表示等待组较快。")
    add("")
    header("等待组减随时启动组 可配对数 差值P50 差值P95", 1)
    for key, name in (("chat_ttft","首段"), ("chat_complete","答完"),
                      ("background_start","首次后台开始"), ("background_done","全部后台完成"),
                      ("alert","成功送达的提醒")):
        add(f"|{name}|{change['ms'][key]['n']}|{latency(change,key,'p50')}|{latency(change,key)}|")
    add("")


def export():
    lines = ["# 初版、行号合批、单问与两项诊断", "",
             "[回到报告](local.md) · [L4 初筛与复核、换文案及压力结果](comparison.md) · [交互对照](https://yzhai4.github.io/recue/bench.html) · "
             "[离线记录](../results)", "",
             "时间单位为毫秒。总量为提示与输出之和。提醒延迟只包括按时命中的事项。"
             "首段是收到首段非空正文，答完是完整答复回到事件循环。P95 使用最近秩。"
             "误打扰率按错误提醒数除以实发数计算。未发生分母的项目留空。", "",
             "三项主实验各有 12 个脚本、3 种用户规则、2 次时序重测。每个主方法每个容量有 72 次回放、"
             "3456 条外部信号、216 次短问答、72 次改口及 216 条应报事项。L1、L2 的仅聊天参照每个容量有 72 问。", ""]
    for path, title in [("isolation-v1","L3 · 同筛合问或单问"), ("transfer-v1","L2 · 换文案复验"),
                        ("local-v1","L1 · 初版")]:
        source = Path("results")/path
        render(read_json(source/"summary.json"), title, lines, source)
    render_diagnostics(lines, read_json(Path("results/chat-probe/summary.json")),
                       read_json(Path("results/pressure-v1/summary.json")))
    lines.append("表格由 `python3 -m recue.live.tables` 生成。")
    return ("\n".join(lines)+"\n").encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    if p.parse_args().check:
        require(DEST.read_bytes() == export(), "outdated tables")
        print("PASS: all metric tables match the archived summaries.")
    else:
        DEST.write_bytes(export())


if __name__ == "__main__":
    main()
