"""Generate a separate account of the intervention on already-seen inputs."""

from collections import Counter
from .comparison import matrix, WHY
from .tables import fraction, latency, rate

METHODS = dict(direct="逐条", guarded="原初筛＋复核", topic="话题初筛＋复核")


def render(summary, paired):
    items = [(n,title,group["all"][key]) for n,group in sorted(summary["slots"].items())
             for key,title in METHODS.items()]
    lines = ["# 放宽话题筛选的实测账单", "",
             "[预设对照](../../notes/topic-probe.md) · [原实验](../../notes/comparison.md) · "
             "[逐项变化](paired.json) · [全部指标](summary.json) · [回到报告](../../notes/local.md)", "",
             "**事后诊断。** 看过换文案的失败后，在同一组输入上重跑逐条、原候选和只筛工程话题的候选。"
             "只换普通群消息的本地筛选条件，保留其余调度、行号提示和真实逐条复核。"
             "本组不能作为未见数据。每行 36 条流各跑两轮，每轮重新推理，耗时按 P95 毫秒列示。", ""]
    matrix(lines, "并发 方法 请求 总Token 节省 首段 答完 误扰/实发 误打扰率 按时/应报 提醒",
           [(n,title,g["calls"],g["tokens"],rate(g["saved_pct"]),latency(g,"chat_ttft"),
             latency(g,"chat_complete"),fraction(g,"false","visible"),rate(g["false_pct"]),
             fraction(g,"hit","required"),latency(g,"alert")) for n,title,g in items])
    lines.extend(["普通群首遍保留比例按实际进入队列的消息逐次计。逐条包括重投和未订阅项目。"
                  "优化的两种方法有相同的本地去重和范围过滤。初筛漏报不含后续模型判断失败。", ""])
    matrix(lines,"并发 方法 保留/普通群 初筛漏报 复核次数 复核Token 重试Token 短答核对 改口核对 过期 积压峰值 排空最长",
           [(n,t,fraction(g,"kept_rows","group_rows"),g["blocked_goals"],g["confirmations"],g["confirmation_tokens"],
             g["retry_tokens"],fraction(g,"chat_ok","chat_calls"),fraction(g,"edit_ok","edit_calls"),
             g["expired"],g["queue_peak"]["max"],latency(g,"drain","max")) for n,t,g in items])
    lines.extend(["## 只筛话题改变了哪些决定？", "",
                  "用同容量、同轮次的同一事项配对。根据证据、规则版本和时限判断。"
                  "用量差为话题初筛加复核减去参照。挽回的项目不能抵扣新增漏报。", ""])
    pairs = [(n,k,parts["all"]["vs"][k]) for n,parts in sorted(paired["slots"].items())
             for k in ("direct","guarded")]
    cost = lambda n,k: summary["slots"][n]["all"][k]["tokens"]
    matrix(lines,"并发 参照 用量差 同中 新漏 挽回 同漏 新误扰 消除误扰 相同的流",
           [(n,METHODS[k],f"{cost(n,'topic')-cost(n,k):+,}",g["both"],g["lost"],g["gained"],
             g["neither"],g["new_false"],g["fixed_false"],fraction(g,"same_set","pairs")) for n,k,g in pairs])
    for n,k,g in pairs:
        reasons = Counter(x["reason"] for x in g["changes"] if x["change"]=="lost")
        message = "，".join(f"{WHY[r]} {c} 项" for r,c in sorted(reasons.items())) or "无新增漏报"
        lines.append(f"- 并发 {n}，相对{METHODS[k]}，{message}。")
    lines.extend(["","### 逐轮核对", ""])
    matrix(lines,"并发 轮次 方法 实付Token 节省 按时/应报 误扰/实发 首段 答完",
           [(n,r[-1],METHODS[key],g["tokens"],rate(g["saved_pct"]),fraction(g,"hit","required"),
             fraction(g,"false","visible"),latency(g,"chat_ttft"),latency(g,"chat_complete"))
            for n,parts in sorted(summary["slots"].items()) for r in ("r1","r2")
            for key in METHODS for g in (parts[r][key],)])
    lines.extend(["总量含全部提示、输出、改口、聊天、重试、复核和过期工作。"
                  f"另有 {summary['warm_calls']} 次预热，{summary['warm_tokens']} 个 Token，未归入上述任何方法。", ""])
    return "\n".join(lines).encode("utf8")
