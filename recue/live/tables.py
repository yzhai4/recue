"""Build the human-readable metric tables from the checked offline summaries."""

import argparse
from pathlib import Path

from .analysis import read_json, require
from .cases import METHODS
from .outcomes import compare
from .transfer import ARMS

DEST = Path("notes/tables.md")
NAMES = {"alone":"仅聊天", "direct":"逐条", "dedup":"仅去重", "filtered":"去重＋过滤",
         "recue":"ReCue", "original":"原逐条", "dense":"原合批", "indexed":"改行号"}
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
    arms = ARMS if second else METHODS
    groups = summary["slots"]
    require(summary["rounds"] == 2 and summary["runs"] == (768 if second else 624), "two rounds")
    add("## "+title)
    add("")
    if second:
        add("原合批与原逐条都使用四分类。改行号、ReCue 与逐条都用行号提示，ReCue 另加批内初筛。"
            "以下两套节省率各用匹配的逐条总量计算。")
    else:
        add("所有方法使用四分类。ReCue 在去重与过滤的基础上合批处理普通群消息。")
    add("")
    add(f"共 {summary['runs']} 次回放。每段另有两次相同预热，合计 {summary['warm_calls']} 次、"
        f"{summary['warm_tokens']} Token，未归入任一方法。")
    add("")
    both = [(n, NAMES[arm], groups[n]["all"][arm]) for n in ("1","2") for arm in arms]
    chat = [(n, NAMES[arm], groups[n]["all"][arm]) for n in ("1","2") for arm in (*arms,"alone")]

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
    budget = [(n, key, groups[n][key]["recue"]) for n in ("1", "2")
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
          [(n, NAMES[ref], g["both"], g["gained"], g["lost"], g["neither"], g["earlier"],
            latency(g, "change", "p50"), latency(g, "change"))
           for (n, ref), g in targets.items()])
    add("事后按轮次、场景、规则分支、任务、证据和时限配对。每行前四个结果之和为 216。"
        "更早次数与延迟差只取双方共同命中的目标，先逐条用 ReCue 减去参照再取分位数。")
    add("")
    if second:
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
    table("格式、重问与并发证据", "并发 方法 合批 本地整批 错格式 重问Token HTTP峰值 槽峰值 满槽样本 采样错误 缓存未知 到达滞后P95",
          [(n, arm, g["batches"], g["local_batches"], g["invalid"], g["retry_tokens"],
            g["peak_http"], g["peak_server"], g["saturated"], g["poll_errors"],
            g["cache_unknown"], latency(g,"arrival_lag")) for n, arm, g in both])
    add("重问已计入总量。错格式是无法解析的分类或改口请求数，内容判断错误另计。"
        "合批统计工作线程收到的多条任务。本地整批表示没有向服务器发出请求。"
        "满槽样本是轮询看到全部槽位忙碌的次数，不能当作请求数或持续时间。")
    add("")
    comparison = {"recue_minus_direct":"ReCue 减逐条", "recue_minus_alone":"ReCue 减仅聊天",
                  "direct_minus_alone":"逐条减仅聊天"}
    table("同题配对差值", "并发 前者减后者 同题数 完全相同回答 首段更早 首段差P50 首段差P95 答完更早 答完差P50 答完差P95",
          [(n, comparison[k], g["n"], g["same_answer"], g["earlier_first"],
            latency(g, "first", "p50"), latency(g, "first"), g["earlier_complete"],
            latency(g,"complete","p50"), latency(g,"complete"))
           for n,b in sorted(summary["paired_chat"].items()) for k,g in sorted(b.items())])
    add("逐问题相减后再取分位数，负值表示前者较快。仅聊天参照只与同轮 A 分支配对。"
        "所有配对先核对请求散列。差值包含系统波动。")
    add("")
    pairs = [(n, v, groups[n][k]["direct"], groups[n][k]["recue"])
             for n in ("1","2") for k,v in CUTS.items()]
    table("分负载、分轮次和分规则", "并发 切片 每方回放 逐条Token ReCueToken 省 逐条首段 ReCue首段 逐条召回 ReCue召回 逐条误扰 ReCue误扰",
          [(n, cut, r["runs"], d["tokens"], r["tokens"], rate(r["saved_pct"]),
            latency(d,"chat_ttft"), latency(r,"chat_ttft"),
            fraction(d,"hit","required"), fraction(r,"hit","required"),
            fraction(d,"false","visible"), fraction(r,"false","visible")) for n,cut,d,r in pairs])
    add("表中首段为 P95。三种切分方式分别描述同一批回放，不可跨切分相加。")
    add("")


def export():
    lines = ["# 本地模型对照 · 全部量化结果", "",
             "[回到报告](local.md) · [交互对照](https://yzhai4.github.io/recue/bench.html) · "
             "[离线记录](../results)", "",
             "时间单位为毫秒。总量为提示与输出之和。提醒延迟只包括按时命中的事项。"
             "首段是收到首段非空正文，答完是完整答复回到事件循环。P95 使用最近秩。"
             "误打扰率按错误提醒数除以实发数计算。未发生分母的项目留空。", "",
             "两项实验各有 12 个脚本、3 种用户规则、2 次时序重测。每个主方法每个容量有 72 次回放、"
             "3456 条外部信号、216 次短问答、72 次改口及 216 条应报事项。仅聊天参照每个容量有 72 问。", ""]
    for path, title in [("transfer-v1","L2 · 换文案复验"), ("local-v1","L1 · 初版")]:
        source = Path("results")/path
        render(read_json(source/"summary.json"), title, lines, source)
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
