"""Export both rounds of the contextual diagnostic for the standalone viewer."""

import argparse
import gzip
import json
from pathlib import Path

from . import context
from .analysis import read_json, require

SOURCE = Path("results/context-v1")
TARGET = Path("docs/context-data.js")


def build(directory):
    report = context.report(directory)
    samples = {}
    for pool, label in context.TITLES.items():
        for key, item in report["details"][pool].items():
            samples[pool+"-"+key] = dict(pool=pool, title=label, text=item["text"],
                                         required=item["required"], calls={})
    for block in read_json(directory/"complete.json")["blocks"]:
        with gzip.open(directory/(block["key"]+".jsonl.gz"), "rt", encoding="utf-8") as stream:
            for record in map(json.loads, stream):
                pool, key, order = (record[k] for k in ("pool","key","order"))
                item = samples[pool+"-"+key]
                call, = record["calls"]
                selected = context.grade(item["text"], order, call)
                require(selected in ("F","N"), "the viewer needs an explicit selection")
                round_number = block["key"]
                require(selected == report["details"][pool][key]["answers"][round_number][order],
                        "unmatched target decision")
                rounds = item["calls"].setdefault(order, [])
                require(len(rounds) == int(round_number[1:])-1, "wrong call order")
                rounds.append(dict(raw=call["text"], selected=selected=="F", prompt=call["prompt"],
                                   output=call["output"]))
    require(len(samples) == 72 and all(set(item["calls"]) == set(context.ORDER) and
            all(len(pair)==2 for pair in item["calls"].values()) for item in samples.values()), "incomplete view")
    return dict(examples=samples, pairs=context.PAIRS, fixed=context.FIXED,
                orders=context.ORDER, same=report["identical_replies"], totals=report["charges"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    rows = json.dumps(build(SOURCE), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    raw = ("// Generated with python3 -m recue.live.positions\nconst POSITIONS = "+rows+";\n").encode()
    if args.check:
        require(TARGET.read_bytes()==raw, "stale position viewer")
    else:
        TARGET.write_bytes(raw)
    print("PASS: viewer includes the original answer and bill for each contextual request.")


if __name__=="__main__":
    main()
