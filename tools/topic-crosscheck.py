"""Score the topic experiment from raw requests and independent sentence annotations."""

import argparse
import gzip
import importlib.util
import json
from collections import defaultdict
from pathlib import Path

from recount import BLOCKS, require
from recue.live.adapter import SYMPTOM
from recue.live.eligibility import TOPIC

module = importlib.util.spec_from_file_location("checks", Path(__file__).with_name("confirm-crosscheck.py"))
checks = importlib.util.module_from_spec(module)
module.loader.exec_module(checks)
ARMS = ("direct", "guarded", "topic")


def recount(directory):
    scenarios = checks.fresh_catalog(json.loads(checks.ANNOTATIONS.read_bytes()))
    pooled = defaultdict(dict)
    for block, key in BLOCKS.items():
        seen = defaultdict(dict)
        with gzip.open(directory/(block+".jsonl.gz"), "rt", encoding="utf8") as stream:
            for line in stream:
                row = json.loads(line)
                name, arm = row["scenario"], row["arm"]
                require(name in scenarios and arm in ARMS and arm not in seen[name], "duplicate stream")
                model_arm = "guarded" if arm=="topic" else arm
                item = checks.replay(dict(row,arm=model_arm),scenarios[name],key,
                                     predicate=TOPIC if arm=="topic" else SYMPTOM)
                seen[name][arm] = item
        for name in scenarios:
            sample = seen[name]
            require(set(sample)==set(ARMS), "missing method")
            direct = sample["direct"]["direct"]
            for arm, result in sample.items():
                for c in result["checks"]:
                    require((c["request"],c["prompt"]) == direct[c["ids"][0]], "not a new single prompt")
                pooled[key[1],arm][block,name] = result
    result = dict(study="topic-probe", slots={}, diagnostics={})
    for n in (1,2):
        metrics = {a:checks.combine(pooled[n,a].values()) for a in ARMS}
        baseline = metrics["direct"]["tokens"]
        for g in metrics.values():
            g["saved_pct"] = 100*(1-g["tokens"]/baseline)
        topic = metrics["topic"]
        result["slots"][str(n)] = {"all":metrics}
        result["diagnostics"][str(n)] = dict(topic=dict(
            at_least_80_pct=topic["tokens"]*5<=baseline,
            vs={ref:checks.pair(pooled[n,"topic"],pooled[n,ref]) for ref in ("direct","guarded")}))
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    p = parser.parse_args().directory
    data = recount(p)
    summary = json.loads((p/"summary.json").read_bytes())
    require(summary["runs"]==432 and summary["study"]==data["study"] and
            all(set(v["all"])==set(ARMS) for v in summary["slots"].values()), "wrong report")
    checks.compare(data["slots"],summary["slots"],"slots")
    checks.compare_pairs(data,json.loads((p/"paired.json").read_bytes()),candidate="topic")
    print("PASS: topic and symptom charges, receipts, every changed identity and timing distributions.")
