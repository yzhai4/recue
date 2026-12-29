"""Reconcile the SSE usage stream with numeric-only llama.cpp task logs.

--write reads local .log files. The archive contains only the numeric columns
defined below. Ignore unrelated lines (paths, environment or user text).
"""

import argparse
import csv
import gzip
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

COLUMNS = ("block", "task", "slot", "start_us", "end_us", "prompt", "output", "total")
LINE = re.compile(
    r"^(\d+)\.(\d+)\.(\d+)\.(\d+) I slot\s+(launch_slot_|print_timing|release): "
    r"id\s+(\d+) \| task (\d+) \|\s*(.*)$")
TIMES = re.compile(r"(prompt eval|eval|total) time =\s+\S+ ms /\s+(\d+) tokens")
NAMES = {"prompt eval":"prompt", "eval":"output", "total":"total"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def extract(path, block):
    rows = {}
    with path.open(encoding="utf-8",errors="replace") as f:
        for line in f:
            match = LINE.match(line)
            if not match:
                continue
            m,s,ms,us = map(int, match.groups()[:4])
            stamp = ((m*60+s)*1000+ms)*1000+us
            kind, slot, task, content = match.groups()[4:]
            task, slot = int(task), int(slot)
            if kind == "launch_slot_" and content.startswith("processing task,"):
                require(task not in rows, "duplicate server task")
                rows[task] = dict(block=block, task=task, slot=slot, start_us=stamp)
            elif kind == "release" and content.startswith("stop processing:"):
                require(slot == rows[task]["slot"] and "end_us" not in rows[task], "slot drift")
                rows[task]["end_us"] = stamp
            elif kind == "print_timing":
                timing = TIMES.match(content)
                if timing:
                    col = NAMES[timing[1]]
                    require(col not in rows[task] and slot == rows[task]["slot"], "bad timing row")
                    rows[task][col] = int(timing[2])
    require(rows and all(set(v)==set(COLUMNS) for v in rows.values()), "incomplete server log")
    return list(rows.values())


def check(rows, slots, calls):
    server = Counter((r["prompt"], r["output"]) for r in rows)
    http = Counter((c["prompt"],c["output"]) for c in calls)
    require(http == server, "different server and streaming usage multisets")
    require(len({r["task"] for r in rows}) == len(rows), "duplicate server tasks")
    spans, last = [], defaultdict(int)
    for r in sorted(rows, key=lambda row:row["start_us"]):
        require(r["prompt"]+r["output"]==r["total"], "token total")
        require(0 <= r["slot"] < slots, "unexpected server slot")
        require(last[r["slot"]] <= r["start_us"] < r["end_us"], "overlap within one slot")
        last[r["slot"]] = r["end_us"]
        spans.extend([(r["start_us"], 1), (r["end_us"], -1)])
    active, peak, previous, both = 0, 0, 0, 0
    for stamp, change in sorted(spans):
        if active == 2:
            both += stamp-previous
        active += change
        peak = max(peak, active)
        previous = stamp
    require(peak == slots and active == 0, "server occupancy mismatch")
    return dict(requests=len(rows), tokens=sum(r["total"] for r in rows),
                peak=peak, simultaneous_us=both)


def ledger(path, write=False):
    done = json.loads((path/"complete.json").read_text(encoding="utf-8"))
    archive = path/"server.csv.gz"
    records = defaultdict(list)
    if write:
        for n, block in enumerate(done["blocks"], 1):
            records[n] = extract(path/(block["key"]+".log"), n)
    else:
        with gzip.open(archive, "rt", encoding="ascii") as f:
            reader = csv.DictReader(f)
            require(tuple(reader.fieldnames) == COLUMNS, "server columns")
            for row in reader:
                records[int(row["block"])].append({k:int(v) for k,v in row.items()})
    require(len(records)==len(done["blocks"]), "number of server launches")
    for n, block in enumerate(done["blocks"], 1):
        calls = list(block["warm"])
        slots = None
        with gzip.open(path/(block["key"]+".jsonl.gz"), "rt",encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                slots = slots or row["slots"]
                require(row["slots"]==slots, "mixed capacities")
                calls.extend(c for c in row["calls"] if c["finish"]!="local")
        print(block["key"], check(records[n], slots, calls))
    if write:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=COLUMNS,lineterminator="\n")
        writer.writeheader()
        for group in records.values():
            writer.writerows(group)
        archive.write_bytes(gzip.compress(out.getvalue().encode("ascii"),mtime=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path",type=Path)
    cli.add_argument("--write",action="store_true")
    options = cli.parse_args()
    ledger(options.path, options.write)
