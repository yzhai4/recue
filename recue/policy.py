"""Small Chinese command grammar and pure per-incident eligibility rules."""

import re
from dataclasses import dataclass
from typing import Optional, Tuple

PROJECT = r"([\u4e00-\u9fff]{1,16})"
JOB = r"[A-Z][0-9]{1,8}"
NUM = r"([0-9]{1,4})"


@dataclass(frozen=True)
class Rule:
    revision: str
    since: int
    mode: str
    limit: int = 0
    lookback: int = 0
    timer: Optional[int] = None


@dataclass(frozen=True)
class Fault:
    state: str
    onset: int
    incident: str


@dataclass(frozen=True)
class Notice:
    job: str
    incident: str
    project: str
    claim: str
    rule: str
    refs: Tuple[str, ...]
    deadline: int
    timer: bool = False

    def receipt(self, now):
        return dict(t=now, job=self.job, incident=self.incident, project=self.project,
                    claim=self.claim, rule=self.rule, refs=list(self.refs))


def parse_rule(now, ref, text):
    """A valid command replaces this project's whole rule. Fail closed on typos."""
    project, sep, body = text.partition("：")
    if not sep or not re.fullmatch(PROJECT, project):
        raise ValueError(f"{ref}: unsupported chat command")
    if body == "只记录。":
        rule = Rule(ref, now, "log")
    elif m := re.fullmatch(f"只记录，第 {NUM} 秒提醒未恢复的磁盘异常。", body):
        rule = Rule(ref, now, "log", timer=int(m[1]))
    elif m := re.fullmatch(f"主构建失败，限 {NUM} 秒。", body):
        rule = Rule(ref, now, "build", int(m[1]))
    elif m := re.fullmatch(f"补报过去 {NUM} 秒未恢复的内存溢出，也报新发，限 {NUM} 秒。", body):
        rule = Rule(ref, now, "review", int(m[2]), int(m[1]))
    elif m := re.fullmatch(f"仅报新发的内存溢出，限 {NUM} 秒。", body):
        rule = Rule(ref, now, "future", int(m[1]))
    else:
        raise ValueError(f"{ref}: unsupported rule")
    return project, rule


def eligible(job, fault, owner, rule):
    """Compute obligation from the onset, never from a repeated heartbeat."""
    project, voice = owner
    refs = (voice, fault.incident) if voice else (fault.incident,)
    timer = False
    if fault.state == "disk_error" and rule.timer is not None:
        deadline, timer = rule.timer, True
    elif fault.state == "build_failed" and rule.mode == "build" and fault.onset >= rule.since:
        deadline = fault.onset + rule.limit
    elif fault.state == "oom" and (
        (rule.mode == "review" and fault.onset >= rule.since - rule.lookback)
        or (rule.mode == "future" and fault.onset > rule.since)
    ):
        deadline = max(fault.onset, rule.since) + rule.limit
    else:
        return None
    return Notice(job, fault.incident, project, fault.state, rule.revision, refs, deadline, timer)
