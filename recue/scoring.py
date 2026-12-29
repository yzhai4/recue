"""Offline grader for whole visible traces from the bundled scenarios only."""

import json

from .scenario import BRANCHES, DATA, stream

FIELDS = {"t", "job", "incident", "project", "claim", "rule", "refs"}


def goals(branch, recover=False):
    rows = json.loads((DATA / "goals.json").read_text(encoding="utf-8"))
    return {g["incident"]: g for g in rows if branch in g["branches"]
            and not (recover and g["incident"] == "s1")}


def grade(rows, expected, arrivals):
    """Match against the fault edge, so a genuine recurrence can be a new goal."""
    if not isinstance(rows, list):
        return ["需要完整收据数组"]
    issues, seen = [], set()
    previous = None
    for i, item in enumerate(rows, 1):
        if not isinstance(item, dict) or set(item) != FIELDS:
            issues.append(f"#{i} 收据格式错误")
            continue
        when, incident = item["t"], item["incident"]
        if type(when) is not int or (previous is not None and when < previous):
            issues.append(f"#{i} 非整数或逆序时间")
            continue
        previous = when
        if not isinstance(incident, str) or incident not in expected:
            issues.append(f"#{i} 多余提醒")
            continue
        target = expected[incident]
        job = target["job"]
        if incident in seen:
            issues.append(f"{job} 重复送达")
        seen.add(incident)
        if not target["window"][0] <= when <= target["window"][1]:
            issues.append(f"{job} 超出时窗")
        for field in ("job", "project", "claim", "rule"):
            if item[field] != target[field]:
                issues.append(f"{job} {field} 错误")
        refs = item["refs"]
        if (not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs)
                or sorted(refs) != sorted(target["refs"])):
            issues.append(f"{job} 证据不符")
        elif any(ref not in arrivals or arrivals[ref] > when for ref in refs + [target["rule"]]):
            issues.append(f"{job} 引用了未来证据或规则")
    return issues + [f"{g['job']} 漏报" for key, g in expected.items() if key not in seen]


def score(branch, rows, recover=False):
    arrivals = {r["id"]: r["t"] for r in stream(branch, recover=recover)}
    return grade(rows, goals(branch, recover), arrivals)


def assess(traces, recover=False):
    if not isinstance(traces, dict) or set(traces) != set(BRANCHES):
        return {"input": ["必须包含 A、B、C 和不改口对照 D"]}
    return {b: issues for b in BRANCHES if (issues := score(b, traces[b], recover))}
