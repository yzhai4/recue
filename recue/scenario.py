"""Public synthetic inputs. The online policy is never given a branch label."""

import json
from pathlib import Path

DATA = Path(__file__).with_name("data")
BRANCHES = "ABCD"


def edits():
    return json.loads((DATA / "edits.json").read_text(encoding="utf-8"))


def stream(branch, *, recover=False, repeat=0):
    """Build an arrival-ordered run. D leaves the original rule unchanged."""
    if branch not in tuple(BRANCHES):
        raise ValueError("branch must be A, B, C or D")
    if type(repeat) is not int or not 0 <= repeat <= 100_000:
        raise ValueError("repeat must be between 0 and 100000")
    with (DATA / "common.jsonl").open(encoding="utf-8") as source:
        for line in source:
            item = json.loads(line)
            if item["id"] == "q1" and recover:
                yield dict(t=11, id="r1", source="host", data={"job": "M17", "state": "ok"})
            yield item
            if item["id"] == "s1":
                for i in range(repeat):
                    yield dict(item, id=f"echo{i}", data=item["data"].copy())
            if item["id"] == "w1" and branch != "D":
                yield dict(t=10, id="u2", source="chat", data=edits()[branch])
