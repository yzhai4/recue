"""L4. Keep L2 acquisition intact. Extend its event loop only for the two interventions."""

import queue
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .adapter import OfficeClient, SYMPTOM
from .client import now_ms, prompts
from .runtime import Scheduler, State, accepts_reply, local_action, replay_live

METHOD = {"direct":"direct", "recue":"recue", "screen":"recue", "verify":"recue",
          "guarded":"recue", "single":"filtered"}
SCREEN = ("screen","guarded","single")
VERIFY = ("verify","guarded")


def needs_check(arm, item, label, reply):
    # A confirmation is always one line. A malformed reply has no valid labels.
    return (arm in VERIFY and item.channel == "group" and label == "F"
            and len(reply["kept"]) > 1)


def infer(adapter, prompt, origin, arm, group):
    """Run in a real slot. The channel comes from this group, never from future input."""
    start = now_ms(origin)
    first = group[0]
    if (arm in SCREEN and len(group) == 1 and not first.retry
            and first.item.channel == "group" and not SYMPTOM.search(first.item.body)):
        return dict(start=start, first=None, end=now_ms(origin), finish="local", cached=None,
                    prompt=0, output=0, request=None, server_ms=None, text="N", raw=None, kept=[])
    # For both a confirmation and a retry the single-line plan is identical to direct.
    return adapter.infer(prompt, origin)


def replay(events, arm, slots, client):
    """Only consume inputs at arrival. No access to scenario labels or branch names."""
    if arm not in METHOD or slots not in (1, 2):
        raise ValueError("invalid replay method or slot count")
    method = METHOD[arm]
    adapter = OfficeClient(client, "direct" if arm == "direct" else "recue")
    if arm in ("direct","recue"):
        return replay_live(events, method, slots, adapter)
    # The frozen scheduler's retry flag also means "never group this work".
    # Keep separate provenance for genuine retries versus new verification jobs.
    parents = {}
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
                future, group, kind, serial, parent = ready.pop()
                busy -= 1
                reply = future.result()
                labels = accepts_reply(kind, reply["text"], len(group))
                if labels is not None:
                    for work, label in zip(group, labels):
                        if needs_check(arm, work.item, label, reply):
                            parents[work.item.id] = serial
                            pending.put(work.item, retry=True)
                        else:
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
                                  retry=group[0].retry and parent is None,
                                  confirm=parent is not None, parent=parent, applied=committed, **reply))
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
                parent = parents.pop(first.item.id, None)
                future = pool.submit(infer, adapter, prompt, origin, arm, group)
                future.add_done_callback(
                    lambda f, g=group, k=kind, n=serial, p=parent: inbox.put((f, g, k, n, p)))
            if i == len(events) and not busy and not pending.waiting:
                break
            wait = max(0, min(wake, deadline) - now_ms(origin)) / 1000
            try:
                ready.append(inbox.get(timeout=wait))
            except queue.Empty:
                pass
    if parents:
        raise RuntimeError("unconfirmed positive candidates")
    return dict(method=method, slots=slots, arrivals=arrivals, actions=dict(counts),
                calls=calls, alerts=state.alerts, expired=state.expired, mode=state.mode,
                invalid=invalid, admitted_peak=peak, queue_peak=pending.peak, end=now_ms(origin))
