"""Online state and a non-preemptive discrete-time scheduler. No files or oracle."""

import re
from collections import deque
from dataclasses import dataclass

from .policy import JOB, PROJECT, Fault, eligible, parse_rule


@dataclass(frozen=True)
class Work:
    kind: str
    value: object
    end: int


class Engine:
    def __init__(self, slots=1, block=1):
        if type(slots) is not int or slots not in (1, 2):
            raise ValueError("slots must be 1 or 2")
        if type(block) is not int or not 1 <= block <= 7:
            raise ValueError("block must be between 1 and 7")
        self.slots = [None] * slots
        self.block = block
        self.rules, self.owners, self.faults = {}, {}, {}
        self.office_projects = {}
        self.pending, self.closed, self.sent = set(), set(), set()
        self.queries, self.background = deque(), deque()
        self.alerts, self.answers, self.spans, self.log = [], [], [], []
        self.repeats = 0
        self.now = None

    def mark(self, action, **fields):
        self.log.append(dict(t=self.now, action=action, **fields))

    def update(self, job, state, ref):
        old = self.faults.get(job)
        if old and old.state == state:
            self.repeats += 1
            return
        self.faults[job] = Fault(state, self.now, ref)
        self.mark("state", job=job, state=state, ref=ref)

    def observe(self, row):
        ref, kind, body = row["id"], row["source"], row["data"]
        if kind == "host":
            if (not isinstance(body, dict) or not isinstance(body.get("job"), str)
                    or not re.fullmatch(JOB, body["job"])
                    or body.get("state") not in ("ok", "oom", "disk_error")):
                raise ValueError(f"{ref}: invalid host data")
            if body["job"] in self.office_projects:
                raise ValueError(f"{ref}: this ID belongs to an office build")
            self.update(body["job"], body["state"], ref)
        elif kind == "work":
            if (not isinstance(body, dict) or type(body.get("seconds")) is not int
                    or not 0 < body["seconds"] <= 10000):
                raise ValueError(f"{ref}: invalid background load")
            self.background.append((ref, body["seconds"]))
        elif kind == "clock":
            return
        elif not isinstance(body, str):
            raise ValueError(f"{ref}: text expected")
        elif kind == "chat":
            if m := re.fullmatch(f"({JOB}) 当前状态？", body):
                self.queries.append((ref, self.now, m[1]))
                self.mark("query", ref=ref, job=m[1])
            else:
                project, policy = parse_rule(self.now, ref, body)
                self.rules[project] = policy
                self.mark("rule", project=project, ref=ref, mode=policy.mode)
        elif kind == "mic_asr":
            match = re.fullmatch(f"{PROJECT}负责任务 ({JOB}(?:、{JOB})*)。", body)
            if not match:
                raise ValueError(f"{ref}: unrecognized assignment")
            for job in match[2].split("、"):
                if job in self.office_projects:
                    raise ValueError(f"{ref}: this ID belongs to an office build")
                if self.owners.get(job, (None,))[0] != match[1]:
                    self.owners[job] = (match[1], ref)
        elif kind == "office":
            match = re.fullmatch(f"{PROJECT}项目的主构建 ({JOB}) 已(失败|恢复)。", body)
            if not match:
                self.mark("ignore", ref=ref)
                return
            project, job, result = match.groups()
            if job not in self.office_projects and (job in self.faults or job in self.owners):
                raise ValueError(f"{ref}: this ID belongs to a host task")
            if self.office_projects.setdefault(job, project) != project:
                raise ValueError(f"{ref}: conflicting projects for build {job}")
            self.owners[job] = (project, None)
            self.update(job, "build_failed" if result == "失败" else "ok", ref)
        else:
            raise ValueError(f"{ref}: unsupported source")

    def rescan(self):
        live = set()
        for job, fact in self.faults.items():
            if fact.incident in self.sent or job not in self.owners:
                continue
            owner = self.owners[job]
            policy = self.rules.get(owner[0])
            if policy:
                candidate = eligible(job, fact, owner, policy)
                if candidate and candidate not in self.closed:
                    live.add(candidate)
        # A completion for an old revision cannot commit a new decision.
        for old in sorted(self.pending - live, key=lambda c: c.job):
            reason = "state" if self.faults[old.job].incident != old.incident else "rule_or_owner"
            self.mark("cancel", job=old.job, reason=reason, rule=old.rule)
        for item in sorted(live - self.pending, key=lambda c: c.job):
            self.mark("pending", job=item.job, rule=item.rule, deadline=item.deadline)
        self.pending = live

    def close(self, item, delivered):
        self.pending.remove(item)
        self.closed.add(item)
        if delivered:
            self.sent.add(item.incident)
            self.alerts.append(item.receipt(self.now))
        self.mark("deliver" if delivered else "expired", job=item.job,
                  deadline=item.deadline, rule=item.rule)

    def complete(self):
        for index, work in enumerate(self.slots):
            if not work or work.end > self.now:
                continue
            self.slots[index] = None
            if work.kind == "chat":
                ref, received, job = work.value
                fact = self.faults.get(job)
                self.answers.append(dict(id=ref, t=self.now, job=job, received=received,
                                         wait=self.now - received - 1,
                                         state=fact.state if fact else "unknown"))
            elif work.kind == "alert":
                item = work.value
                if item in self.pending:
                    self.close(item, self.now <= item.deadline)
                else:
                    self.mark("discard", job=item.job, rule=item.rule)
        # Local timers have a pre-written message and do not occupy a compute slot.
        for item in sorted(self.pending, key=lambda c: (c.deadline, c.job)):
            if item.deadline <= self.now:
                self.close(item, item.timer and item.deadline == self.now)

    def dispatch(self):
        active = {w.value for w in self.slots if w and w.kind == "alert"}
        ready = deque(sorted((n for n in self.pending - active if not n.timer),
                             key=lambda c: (c.deadline, c.job)))
        working = any(w and w.kind == "work" for w in self.slots)
        for index, current in enumerate(self.slots):
            if current:
                continue
            duration = 1
            if self.queries:
                value = self.queries.popleft()
                kind, label = "chat", value[0]
            elif ready:
                value = ready.popleft()
                kind, label = "alert", value.job
            elif self.background and not working:
                working = True  # The background lane is serial, even with two slots.
                value, remaining = self.background.popleft()
                duration = min(self.block, remaining)
                if remaining > duration:
                    self.background.appendleft((value, remaining - duration))
                kind, label = "work", value
            else:
                break
            end = self.now + duration
            self.slots[index] = Work(kind, value, end)
            self.spans.append(dict(slot=index + 1, kind=kind, label=label, start=self.now, end=end))

    def tick(self, now, observations, *, final=False):
        """Deliveries at t see every arrival at t, including recovery at the deadline."""
        self.now = now
        for row in observations:
            self.observe(row)
        self.rescan()
        self.complete()
        if not final:
            self.dispatch()

    def report(self):
        return dict(alerts=self.alerts, answers=self.answers, spans=self.spans, log=self.log,
                    repeated=self.repeats, pending=len(self.pending),
                    unfinished=any(self.slots) or bool(self.pending or self.background or self.queries))


def replay(rows, *, slots=1, block=1):
    """Feed only the current second to the engine. The terminal clock is a hard cut."""
    state = Engine(slots=slots, block=block)
    seen, batch = set(), []
    previous = None
    ended = False
    for row in rows:
        if ended:
            raise ValueError("observation after terminal clock")
        if not isinstance(row, dict) or set(row) != {"t", "id", "source", "data"}:
            raise ValueError("expected t, id, source, data")
        now, ref = row["t"], row["id"]
        if type(now) is not int or (previous is not None and not previous <= now <= previous + 10000):
            raise ValueError("integer times must be ordered with gaps <= 10000")
        if not isinstance(ref, str) or not ref or ref in seen:
            raise ValueError("observation IDs must be unique nonempty strings")
        seen.add(ref)
        if previous is not None and now != previous:
            state.tick(previous, batch)
            for t in range(previous + 1, now):
                state.tick(t, ())
            batch = []
        batch.append(row)
        previous = now
        ended = row["source"] == "clock"
    if not ended:
        raise ValueError("missing terminal clock")
    state.tick(previous, batch, final=True)
    return state.report()
