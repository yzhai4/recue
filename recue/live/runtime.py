"""One monotonic clock for arrival, admission, real model calls and visible receipts."""

import queue
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from ..engine import Engine
from ..policy import Rule, eligible
from .client import now_ms, prompts

BATCH_MS = 60
BATCH_SIZE = 6


def decode(text, n, edit=False):
    letters = re.sub(r"[\s,，、]+", "", text.strip().upper())
    alphabet = "ABC" if edit else "MOFN"
    return letters if len(letters) == n and all(c in alphabet for c in letters) else None


def local_action(item, method, duplicate):
    """Only publicly visible fields are available at admission."""
    if item.source in ("edit", "chat"):
        return "model"
    if duplicate and method != "direct":
        return "duplicate"
    if method in ("filtered", "recue"):
        if item.source == "host":
            return "O" if item.body == "oom" else "N"
        if item.source == "mic_asr" and re.fullmatch(
                r"[\u4e00-\u9fff]{1,16}负责任务 [A-Z]\d+(?:、[A-Z]\d+)*。", item.body):
            return "M"
        if item.source == "office" and item.project != "松林":
            return "out_of_scope"
    return "model"


class State:
    """The initial project scopes are configuration. The edit is inferred at runtime."""
    def __init__(self):
        self.core = Engine()
        self.core.rules = {"星河": Rule("u0", -1, "log"), "松林": Rule("p1", -1, "build", 4000)}
        self.edit_pending = False
        self.latest_edit = None
        self.approved = set()
        self.original = {}
        self.alerts, self.expired = [], []
        self.mode = None

    def observe(self, item):
        # Shared source updates can invalidate stale work even with a model backlog.
        self.original.setdefault(item.ref, item)
        if item.source == "host":
            self.core.now = item.t
            self.core.observe(dict(id=item.ref, source="host",
                                   data=dict(job=item.job, state=item.body)))
        elif item.source == "edit":
            self.edit_pending = True
            self.latest_edit = item.ref

    def snapshot(self, item):
        if item.source == "chat" and item.job:
            fault = self.core.faults.get(item.job)
            value = fault.state if fault else "unknown"
            return f"现场记录：{item.job} 状态={value}。"
        return ""

    def apply(self, item, label):
        """Model labels never go directly to a notification destination."""
        # A repeated delivery may complete first in a second slot. It must not
        # move the source onset or buy another deadline window.
        item = self.original[item.ref]
        core = self.core
        core.now = item.t
        if item.source == "edit":
            modes = {"A": "review", "B": "log", "C": "future"}
            if item.ref == self.latest_edit and label in modes:
                core.rules["星河"] = Rule(item.ref, item.t, modes[label], 6000, 30000)
                self.edit_pending = False
                self.mode = label
        elif item.source == "mic_asr" and label == "M":
            core.observe(dict(id=item.ref, source="mic_asr", data=item.body))
        elif item.source == "host" and label == "O" and item.body == "oom":
            self.approved.add(item.ref)
        elif item.source == "office" and label == "F":
            # Each distinct office revision has its own job in this fixture.
            core.observe(dict(id=item.ref, source="office",
                              data=f"{item.project}项目的主构建 {item.job} 已失败。"))
            self.approved.add(item.ref)

    def commit(self, at):
        core = self.core
        for job, fault in core.faults.items():
            if fault.incident not in self.approved or fault.incident in core.sent:
                continue
            owner = core.owners.get(job)
            if not owner or owner[0] not in core.rules:
                continue
            if owner[0] == "星河" and self.edit_pending:
                continue
            candidate = eligible(job, fault, owner, core.rules[owner[0]])
            if not candidate:
                continue
            core.sent.add(fault.incident)
            target = self.alerts if at <= candidate.deadline else self.expired
            target.append(candidate.receipt(at))


@dataclass(frozen=True)
class Waiting:
    item: object
    priority: int
    snapshot: str = ""
    retry: bool = False


class Scheduler:
    def __init__(self, method):
        self.method = method
        self.waiting = []
        self.peak = 0

    def put(self, item, snapshot="", retry=False):
        if item.source in ("chat", "edit"):
            priority = 0
        elif item.channel == "bot" or item.source in ("mic_asr", "host"):
            priority = 1
        else:
            priority = 2
        self.waiting.append(Waiting(item, priority, snapshot, retry))
        self.peak = max(self.peak, len(self.waiting))

    def next(self, at):
        """Return a ready batch or a wake time in ms, never sleep inside a slot."""
        if not self.waiting:
            return [], float("inf")
        first = min(self.waiting, key=lambda w: (w.priority, w.item.t))
        selected = [first]
        if self.method == "recue" and first.priority == 2 and not first.retry:
            selected = [w for w in self.waiting if w.priority == 2 and not w.retry][:BATCH_SIZE]
            wake = first.item.t + BATCH_MS
            if len(selected) < BATCH_SIZE and at < wake:
                return [], wake
        for w in selected:
            self.waiting.remove(w)
        return selected, at


def accepts_reply(kind, text, size):
    if kind == "chat":
        return None
    return decode(text, size, edit=kind == "edit")


def replay_live(events, method, slots, client):
    """Only consume inputs at arrival. No access to scenario labels or branch names."""
    if method not in ("direct", "dedup", "filtered", "recue", "alone") or slots not in (1, 2):
        raise ValueError("invalid replay method or slot count")
    state, pending = State(), Scheduler(method)
    calls, arrivals, seen, counts = [], [], set(), Counter()
    inbox, ready = queue.Queue(), []
    i, busy, peak, invalid = 0, 0, 0, 0
    origin = time.perf_counter_ns()
    deadline = events[-1].t + 180000

    with ThreadPoolExecutor(max_workers=slots) as pool:
        while i < len(events) or busy or pending.waiting:
            now = now_ms(origin)
            if now > deadline:
                raise TimeoutError("180s drain limit exceeded, run invalid")
            # Arrivals win ties against responses, including a recovery at commit time.
            while i < len(events) and events[i].t <= now:
                item = events[i]
                i += 1
                duplicate = item.ref in seen
                seen.add(item.ref)
                if not duplicate:
                    state.observe(item)
                action = local_action(item, method, duplicate)
                if method == "alone" and item.source != "chat":
                    action = "context"
                counts[action] += 1
                if action == "model":
                    pending.put(item, state.snapshot(item))
                elif action in ("O", "M", "N"):
                    state.apply(item, action)
                observed = now_ms(origin)
                arrivals.append(observed)
                state.commit(observed)

            if not ready:
                try:
                    ready.append(inbox.get_nowait())
                except queue.Empty:
                    pass
            if ready:
                if i < len(events) and events[i].t <= now_ms(origin):
                    continue
                future, group, kind, serial = ready.pop()
                busy -= 1
                reply = future.result()
                labels = accepts_reply(kind, reply["text"], len(group))
                if labels is not None:
                    for work, label in zip(group, labels):
                        state.apply(work.item, label)
                elif kind != "chat":
                    invalid += 1
                    # A malformed batch may never silently drop multiple records.
                    if len(group) > 1:
                        for work in group:
                            pending.put(work.item, retry=True)
                committed = now_ms(origin)
                state.commit(committed)
                calls.append(dict(seq=serial, kind=kind, ids=[w.item.id for w in group],
                                  retry=group[0].retry, applied=committed, **reply))
                continue

            wake = events[i].t if i < len(events) else float("inf")
            while busy < slots:
                now = now_ms(origin)
                if wake <= now:
                    break
                group, due = pending.next(now)
                if not group:
                    wake = min(wake, due)
                    break
                first = group[0]
                kind = first.item.source if first.item.source in ("chat", "edit") else "route"
                prompt = prompts(kind, [w.item for w in group], first.snapshot)
                serial = len(calls) + busy
                busy += 1
                peak = max(peak, busy)
                future = pool.submit(client.infer, prompt, origin)
                future.add_done_callback(
                    lambda f, g=group, k=kind, n=serial: inbox.put((f, g, k, n)))
            if i == len(events) and not busy and not pending.waiting:
                break
            wait = max(0, min(wake, deadline) - now_ms(origin)) / 1000
            try:
                ready.append(inbox.get(timeout=wait))
            except queue.Empty:
                pass
    return dict(method=method, slots=slots, arrivals=arrivals, actions=dict(counts),
                calls=calls, alerts=state.alerts, expired=state.expired, mode=state.mode,
                invalid=invalid, admitted_peak=peak, queue_peak=pending.peak, end=now_ms(origin))
