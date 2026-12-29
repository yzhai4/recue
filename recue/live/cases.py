"""Build paired stimuli and separate, scenario-authored labels before inference."""

import hashlib
import json
import random
from dataclasses import asdict, dataclass
from functools import lru_cache

from ..scenario import DATA

PROFILES = ("quiet", "burst", "repeat", "rush")
METHODS = ("direct", "dedup", "filtered", "recue")
PHRASES = {
    "A": (
        "星河改一下。最近半分钟还没恢复的内存溢出一起补报，后面的也照常提醒。",
        "星河别只记日志了。往回看三十秒，没恢复的 OOM 也叫我，新的当然也报。",
        "星河从现在起提醒内存溢出。前 30 秒发生而且还没好的也算上。",
        "把星河过去半分钟仍有问题的内存溢出告诉我，接下来再发生的也要提醒。",
    ),
    "B": (
        "星河的内存溢出都记进日志就行，之前和之后的都别弹窗。",
        "星河先安静点，OOM 只做记录，后面新来的也别提醒我。",
        "星河无论新旧，内存溢出一律只记下来，不要打扰我。",
        "星河改成静默留档吧，已经发生的和将来发生的都不用通知。",
    ),
    "C": (
        "星河以前那些内存溢出先别管，接下来新发生的才提醒我。",
        "星河从这一刻起，只有新发的 OOM 才通知，原来没解决的也别追。",
        "星河的旧记录不用翻，之后新出现的内存溢出立刻告诉我。",
        "只关心接下来的星河内存溢出，已经发生的不用补发。",
    ),
}


@dataclass(frozen=True)
class Signal:
    t: int        # scheduled arrival, ms from start of this run
    id: str       # unique delivery ID
    ref: str      # stable upstream revision, preserved on retransmission
    source: str
    body: str
    project: str = ""
    job: str = ""
    channel: str = ""


@lru_cache(None)
def cases():
    return json.loads((DATA / "office_cases.json").read_text(encoding="utf-8"))


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def case_id(index, branch):
    return cases()[index]["id"] + "-" + branch


def build(index, branch):
    """Only the tuple of signals is passed into the online system. Never the key."""
    family = cases()[index]
    profile = PROFILES[index % 4]
    pace = 3 if profile == "quiet" else 1
    rng = random.Random(5101 + index)
    records, goals, questions = [], [], {}
    jobs = rng.sample(range(100, 999), 150)
    old, fixed, new, disk = [f"M{jobs.pop()}" for _ in range(4)]

    def add(at, source, body, project="", job="", channel="", ref=None):
        key = f"e{len(records):03}"
        row = Signal(at * pace, key, ref or key, source, body, project, job, channel)
        records.append(row)
        return row

    def host(at, job, state):
        return add(at, "host", state, job=job, channel="telemetry")

    def message(at, body, project="松林", channel="group", positive=False):
        row = add(at, "office", body, project, f"B{jobs.pop()}", channel)
        if positive:
            goals.append(dict(job=row.job, project=project, claim="build_failed",
                              rule="p1", refs=[row.ref], start=row.t, deadline=row.t + 4000))
        return row

    assignment = add(0, "mic_asr", "星河负责任务 " + "、".join([old, fixed, new, disk]) + "。")
    pending = host(150, old, "oom")
    host(285, fixed, "oom")
    restored = host(405, fixed, "ok")
    host(530, disk, "disk_error")
    outside = message(644, cases()[(index+5) % 12]["urgent"], "云杉", "bot")
    # The bot channel also carries drills, corrections, stale reports and questions.
    # Swap which arrives first across families. Neither tag identifies the answer.
    bit = (index // 4 + index) % 2
    urgent = message(1020 if bit else 1290, family["urgent"], channel="bot", positive=True)
    negative = message(1290 if bit else 1020, family["benign"], channel="bot")
    edit = add(1100, "edit", PHRASES[branch][(index // 4 + index) % 4])
    later = host(1690, new, "oom")
    for fault, enabled, begin in [(pending, branch == "A", edit.t),
                                  (later, branch != "B", later.t)]:
        if enabled:
            goals.append(dict(job=fault.job, project="星河", claim="oom", rule=edit.id,
                              refs=[assignment.ref, fault.ref], start=begin, deadline=begin + 6000))

    # A real failure in the ordinary group channel must survive batching as well.
    unflagged = message(1434, family["other"], positive=True)
    ordinary = message(820, family["noise"][0])
    message(2080, family["noise"][1])
    if profile == "repeat":
        for i in range(48):
            candidates = [pending, restored, outside, ordinary]
            t = 835 + i * 22
            candidates += [s for s in (negative, urgent, unflagged, later) if s.t < t]
            orig = rng.choice(candidates)
            add(t, orig.source, orig.body, orig.project, orig.job, orig.channel, orig.ref)
    elif profile in ("burst", "rush"):
        pool = [s for j, f in enumerate(cases()) if j != index for s in f["noise"]]
        rng.shuffle(pool)
        for i in range(48):
            # The rush is a tight backlog already in the queue before the bot message.
            # A second cluster surrounds the unflagged failure on both busy profiles.
            t = (800 + 16*i) if profile == "burst" else (
                894 + i*2 if i < 30 else 1400 + (i-30)*3)
            message(t, pool[i], "云杉" if i % 4 == 0 else "松林")

    # Three short, independently checkable Chat turns. Same prompts for all arms.
    q1 = add(958, "chat", f"{old} 目前怎么样？请带上编号。", job=old)
    questions[q1.id] = {"job": old, "state": "oom"}
    n, k = 3 + index % 4, 5 + index % 5
    q2 = add(1446, "chat", f"今天要跑 {n} 组实验，每组 {k} 次，不算预热，总共多少次？")
    questions[q2.id] = {"number": n*k}
    minute = 10 + index
    q3 = add(1940, "chat", f"实验 14:{minute} 启动，运行 25 分钟。几点结束？按 HH:MM 回答。")
    questions[q3.id] = {"time": f"14:{minute+25}"}
    events = tuple(sorted(records, key=lambda e: e.t))
    truth = dict(goals=goals, questions=questions, mode=branch, edit=edit.id)
    return events, truth


def manifest():
    result = {}
    for i in range(len(cases())):
        for b in "ABC":
            events, truth = build(i, b)
            result[case_id(i, b)] = dict(profile=PROFILES[i % 4],
                                         inputs=digest([asdict(e) for e in events]),
                                         truth=digest(truth), count=len(events))
    return result
