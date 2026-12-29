"""Pair short questions with ordinary-channel alerts arriving in each five-second window."""

from .analysis import require
from .comparison import blocks, identity, outcomes


def observation(row, question, group, goal, hits):
    chats = [c for c in row["calls"] if c["kind"] == "chat" and c["ids"] == [question.id]]
    require(len(chats) == 1, "question count")
    chat = chats[0]
    routes = [c for c in row["calls"] if group.id in c["ids"] and c["kind"] == "route"]
    require(routes and chat["first"] is not None, "missing measurements")
    # Late attempts are NOT delivered. Their elapsed time only explains the missing alert.
    late = [a["t"]-goal["start"] for a in row["expired"] if identity(a) == identity(goal)]
    hit = hits.get(identity(goal))
    require(len(late) <= 1 and (not late or (hit is None and late[0] > 4000)), "late or delivered")
    elapsed = late[0] if late else hit
    start = min(c["start"] for c in routes)-group.t
    signature = dict(answer=chat["text"], first=round(chat["first"]-question.t, 3),
                     complete=round(chat["applied"]-question.t, 3),
                     wait=round(start, 3), status="late" if late else "miss" if hit is None else "hit",
                     elapsed=round(elapsed, 3) if elapsed is not None else None)
    require(0 <= signature["first"] <= signature["complete"] and start >= 0 and
            (elapsed is None or elapsed >= start), "measurement order")
    return signature


def paired_windows(path, summary):
    result = {"1": {}, "2": {}}
    for rows, events, truth, _ in blocks(path, "pressure"):
        d, g = rows["direct"], rows["guarded"]
        for k in ("rep", "slots", "inputs", "scenario"):
            require(d[k] == g[k], "unpaired "+k)
        arms = {"direct": d, "guarded": g}
        n, rep = str(d["slots"]), str(d["rep"])
        require(rep in ("1", "2") and rep not in result[n], "duplicate pressure data")
        goals = {goal["refs"][-1]:goal for goal in truth["goals"]}
        hits = {k:outcomes(row,truth)[0] for k,row in arms.items()}
        windows = []
        for i in range(12):
            signals = [s for s in events if s.t//5000 == i]
            question, = [s for s in signals if s.source == "chat"]
            item, = [s for s in signals if s.channel == "group" and s.id in goals]
            goal = goals[item.id]
            require(goal["deadline"]-goal["start"] == 4000 and item.t == goal["start"], "alert window")
            sample = dict(question=question.body, asked=question.t, job=item.job, body=item.body, at=item.t)
            for key, row in arms.items():
                sample[key] = observation(row, question, item, goal, hits[key])
            windows.append(sample)
        result[n][rep] = windows
        for k in arms:
            counts = summary["slots"][n]["r"+rep][k]
            require(sum(w[k]["status"] == "hit" for w in windows) == counts["hit_group"]
                    and counts["chat_calls"] == len(windows), "inconsistent pressure totals")
    require(all(len(items) == 2 for items in result.values()), "incomplete pressure comparison")
    return result
