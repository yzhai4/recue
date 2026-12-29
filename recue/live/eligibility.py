"""A fixed scope check on ordinary office text. No benchmark keys or outputs."""

import re
from types import MappingProxyType

from .adapter import OFFICE, SYMPTOM, Plan, plan
from .client import CLASSIFIER, now_ms, request_hash

TOPIC = re.compile(
    r"主线|主干|主分支|主构建|主仓|主版|默认分支|默认流水|发布|发版|出包|打包|"
    r"流水线|构建|集成|编译|打板|制品|产物|\b(?:main|master|trunk)\b|build|CI", re.I)
RISK = re.compile(
    r"警告|停|不[上了出对亮通成]|没[能出有好通]|中止|黄灯|预警|阻|堵|退回|"
    r"未[能完]|修复|修好|解决|拒|缺|错|修正|未绿|没产|不绿|亮灯|破坏|"
    r"stuck|break|unavailable|reject|red\b|🚨|⚠", re.I)


def relevant(text):
    return bool(TOPIC.search(text) and (SYMPTOM.search(text) or RISK.search(text)))


def channels(events):
    """Public transport metadata only. A job never changes channels in this study."""
    source = {}
    for item in events:
        if item.source != "office":
            continue
        key = (item.project, item.job)
        channel, _ = source.setdefault(key, (item.channel, item.t))
        if channel != item.channel or channel not in ("bot", "group"):
            raise ValueError("inconsistent transport metadata")
    return MappingProxyType(source)


def qualify(prompt, source, at):
    """Read only the current row's source tag, after the row's release."""
    system, user, _ = prompt
    if system != CLASSIFIER:
        return Plan(prompt)
    lines = user.splitlines()
    if not lines or not all(OFFICE.fullmatch(line) for line in lines):
        return Plan(prompt)
    kept = []
    for i, line in enumerate(lines):
        _, _, project, job, body = line.split(" ", 4)
        channel, arrival = source[(project, job)]
        if at < arrival:
            raise ValueError("source not released")
        if channel == "bot" or relevant(body):
            kept.append(i)
    if not kept:
        return Plan(None, len(lines), ())
    # Reuse the *same* line-number question as the direct baseline.
    chosen = "\n".join(lines[i] for i in kept)
    question = plan("direct", (system, chosen, 0)).prompt
    return Plan(question, len(lines), tuple(kept))


class QualifiedClient:
    def __init__(self, client, source):
        self.client, self.source = client, source

    def infer(self, prompt, origin):
        start = now_ms(origin)
        p = qualify(prompt, self.source, start)
        if p.prompt is None:
            reply = dict(start=start, first=None, end=now_ms(origin), finish="local",
                         cached=None, prompt=0, output=0, request=None, server_ms=None, text=None)
        else:
            reply = self.client.infer(p.prompt, origin)
        reply["raw"] = reply["text"]
        reply["text"] = p.labels(reply["raw"])
        reply["kept"] = list(p.kept)
        return reply


def verify_qualified(prompt, group, call):
    """Recreate from the submitted records alone, without the scenario registry."""
    p = qualify(prompt, channels(group), call["start"])
    if call["kept"] != list(p.kept) or p.labels(call["raw"]) != call["text"]:
        raise ValueError("unexpected candidate decision")
    if p.prompt is None:
        if (call["finish"] != "local" or call["prompt"] or call["output"]
                or any(call[k] is not None for k in ("request","raw","first","server_ms","cached"))):
            raise ValueError("cost or answer attached to local decision")
        return False
    if call["request"] != request_hash(p.prompt) or call["finish"] == "local":
        raise ValueError("different model question")
    return True
