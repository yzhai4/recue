"""Post-hoc rule sensitivity and stability on three matched edits of the same inputs."""

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from .analysis import read_json, require
from .comparison import HEADINGS, NAMES, blocks, identity, matrix, outcomes

DEST = Path("notes/branches.md")


def score(row, events, truth):
    """Allow a change in the edit text only. Verify the full goal, including its clock."""
    branch = truth["mode"]
    edits = [x for x in events if x.source == "edit"]
    require(len(edits) == 1 and edits[0].id == truth["edit"], "one user edit expected")
    stimulus = tuple(replace(x, body="") if x.source == "edit" else x for x in events)
    by_source = {p: set() for p in ("星河", "松林")}
    for goal in truth["goals"]:
        by_source[goal["project"]].add(identity(goal))
    require(len(by_source["星河"]) == {"A": 2, "B": 0, "C": 1}[branch] and
            len(by_source["松林"]) == 2, "expected the original scope and cardinality")
    office = tuple(sorted((identity(g), g["start"], g["deadline"])
                          for g in truth["goals"] if g["project"] == "松林"))
    hits, bad = outcomes(row, truth)
    require(all(k[0] in by_source for k in (*hits, *bad)), "unknown project")
    correct = {p: {k for k in hits if k[0] == p} == required and
               not any(k[0] == p for k in bad) for p, required in by_source.items()}
    # A repeated wrong popup, a late popup and a miss must not be reported as the same outcome.
    signature = (frozenset(k for k in hits if k[0] == "松林"),
                 frozenset((k, n) for k, n in bad.items() if k[0] == "松林"))
    return dict(stimulus=stimulus, office=office, signature=signature, edit=edits[0].body,
                host=correct["星河"], fixed=correct["松林"], parsed=row["mode"] == branch)


def triplet(group):
    require(set(group) == {"A", "B", "C"}, "incomplete edit triplet")
    vals = list(group.values())
    require(len({v["edit"] for v in vals}) == 3, "identical user instructions")
    require(all((v["stimulus"], v["office"]) == (vals[0]["stimulus"], vals[0]["office"])
                for v in vals), "confounded triplet")
    parsed = all(v["parsed"] for v in vals)
    host = all(v["host"] for v in vals)
    stable = len({v["signature"] for v in vals}) == 1
    fixed = all(v["fixed"] for v in vals)
    return Counter(groups=1, parsed=int(parsed), host=int(host), stable=int(stable), office=int(fixed),
                   stable_wrong=int(stable and not fixed), joint=int(parsed and host and fixed),
                   **{b: int(v["parsed"] and v["host"] and v["fixed"]) for b, v in group.items()})


def collect(path, study):
    groups = defaultdict(dict)
    for rows, events, truth, _ in blocks(path, study):
        for arm, row in rows.items():
            script, b = row["scenario"].rsplit("-", 1)
            batch = groups[row["slots"], arm, row["rep"], script]
            require(b == truth["mode"] and b not in batch, "bad branch")
            batch[b] = score(row, events, truth)
    sums = defaultdict(Counter)
    failed = defaultdict(list)
    for (n, arm, rep, script), group in sorted(groups.items()):
        t = triplet(group)
        sums[n, arm].update(t)
        if not t["joint"]:
            failed[n, arm].append(f"{script}·{rep} " + "".join(b for b in "ABC" if not t[b]))
    stats = read_json(path / "summary.json")["slots"]
    for n, data in stats.items():
        for arm, row in data["all"].items():
            t = sums[int(n), arm]
            require(t["groups"] == 24 and (t["A"] + t["B"] + t["C"]) <= row["exact"],
                    "wrong triplet count")
            if row["edit_ok"] == row["edit_calls"]:
                require(sum(t[b] for b in "ABC") == row["exact"], "per-branch count disagreement")
    return sums, failed


def render(root):
    lines = [
        "# 改口以后，哪些提醒跟着变，哪些应该不变？", "",
        "[回到报告](local.md) · [单条初筛与复核](comparison.md) · [交互查看](https://yzhai4.github.io/recue/bench.html)", "",
        "从已完成的两组本地模型回放中追加统计。每个并发、每种方法有 12 个脚本，各测两轮。"
        "同轮同脚本三条流只改变一处用户指令，其他信号、投递时间和短问必须相同。"
        "每列的分母都是 24 组，含重复计时，只有 12 个不同脚本。", "",
        "- A 补报尚未恢复的旧故障并报新增，B 全部静默，C 只报新增。星河应依次有 2、0、1 条内存溢出提醒。"
        "另一个项目松林每次都应报同样的两项主线故障。按任务、事件、规则、证据、次数和时限逐一核对。",
        "- A、B、C 分别统计该分支改口解析和全部提醒都正确的组数。其余列同时要求三个分支满足相应条件。"
        "末列联合通过要求规则解析都正确、两个项目都按时发全且无多余通知。普通短答[另行核对](replies.md)。",
        "- 松林稳定只要求命中集合和额外通知的身份与次数不变，不要求时间戳相同。"
        "可能三次都漏掉同一件事，另计入稳定但错。变化还可能源于批次、排队和服务波动，"
        "本表无法把差异单独归因于指令文本。", ""]
    for study in ("confirm", "fresh"):
        sums, failed = collect(root / (study + "-v1"), study)
        lines.extend(["## " + HEADINGS[study], ""])
        matrix(lines, "并发 方法 A B C 解析全对 星河全对 松林稳定 稳定但错 松林全对 联合通过",
               [(n, NAMES[a], *(g[k] for k in ("A", "B", "C", "parsed", "host", "stable",
                                                "stable_wrong", "office", "joint")))
                for n in (1, 2) for a in NAMES if (n, a) in sums for g in (sums[n, a],)])
        lines.extend(["下列是逐条与初筛加复核未联合通过的脚本。名称后为轮次及出错的分支。", ""])
        for n in (1, 2):
            for a in ("direct", "guarded"):
                lines.append(f"- 并发 {n}，{NAMES[a]}。"+ ("、".join(failed[n, a]) or "全部通过") + "。")
        lines.append("")
    lines.extend(["这组任务只包含三种固定意图和一次改口。稳定并不等于正确，"
                  "试验也没有覆盖自由表达和任意次连续改口。", ""])
    return "\n".join(lines).encode("utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    data = render(Path("results"))
    if args.check:
        require(DEST.read_bytes() == data, "stale branch report")
    else:
        DEST.write_bytes(data)
    print("PASS: paired edit triplets, rule sensitivity and stable errors.")


if __name__ == "__main__":
    main()
