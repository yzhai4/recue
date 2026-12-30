"""Offline audit of both public runs, including charges discarded by the fix."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from recue.studio import benchmark as runner
from recue.studio import streams


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(root):
    source = load(root / "input.json")
    assert source["cases"] == streams.benchmark()
    assert source["turns"] == streams.turns()
    assert source["digest_at"] == runner.DIGEST_AT
    refs = load(root / "summary.json")
    results = {}
    for slots, mode in runner.ORDER:
        item = load(root / f"{mode}-{slots}.json")
        s = runner.assess(item, source["cases"], source["turns"], slots, mode)
        assert not s["errors"]
        assert s == next(i for i in refs["runs"] if (i["slots"], i["mode"]) == (slots, mode))
        results[slots, mode] = s
        events = {e["id"]: e for e in item["events"]}
        assert all(all(events[eid][k] == sig[k] for k in ("source","key","text","urgent","evidence"))
                   for eid, sig in zip(item["event_ids"], source["cases"]))
        for eid, t in zip(item["user_ids"],source["turns"]):
            assert any(m["id"] == eid and m["role"] == "user" and m["text"] == t["text"]
                       for m in item["messages"])
        for m in item["messages"]:
            if m["role"] == "alert":
                e = events[m["event_id"]]
                assert all(m[k] == e[k] for k in ("text", "source", "evidence", "version"))
            if m["role"] == "digest":
                assert all(events[k]["text"] in m["text"] for k in m["event_ids"])
        assert all(c["event_id"] in events or c["event_id"] in item["user_ids"] for c in item["calls"])
        assert all(e["tokens"] == sum(c["input"] + c["output"] for c in item["calls"]
                                      if c["event_id"] == eid) for eid, e in events.items())
        print(root.name, slots, mode, s["tokens"], "tokens,", s["on_time"], "on time,",
              len(s["unwanted"]), "extra,", len(s["route_errors"]), "wrong routes")
    pairs = [runner.compare(results[n, "direct"],results[n, "recue"]) for n in source["slots"]]
    assert pairs == refs["comparisons"]
    assert runner.report(list(results.values()),pairs)==(root/"report.md").read_text(encoding="utf-8")
    return results


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    earlier, fixed = (check(ROOT/"results"/d) for d in ("studio-v1","studio-v1-fixed"))
    for key, old in earlier.items():
        new=fixed[key]
        assert old["kind_tokens"]["edit"] == old["tokens"] - new["tokens"]
        assert new["kind_tokens"].get("edit",0) == 0
        assert old["kind_tokens"]["route"] == new["kind_tokens"]["route"]
        assert old["kind_tokens"]["chat"] == new["kind_tokens"]["chat"]
    print("Both ledgers and their public reports verified")
