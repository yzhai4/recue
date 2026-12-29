"""Choose two evidence segments blind, then audit all 16 possible worlds."""

import argparse
import json
from fractions import Fraction
from itertools import combinations, product
from typing import NamedTuple


class Header(NamedTuple):
    name: str
    fields: str


# Newest first. Headers describe fields, never their values.
INDEX = (Header("retry", "A"), Header("save", "B"), Header("handoff", "CD"))
METHODS = ("coverage", "decisive")


def decide(known):
    """The rule is monotone, so its two extreme completions suffice."""
    def complete(default):
        a, b, c, d = (known.get(k, default) for k in "ABCD")
        return (a and b) or (a and c) or (b and d)

    low, high = complete(False), complete(True)
    return low if low == high else None


def subsets(items, limit):
    for size in range(limit + 1):
        yield from combinations(items, size)


def sufficient_sets(known):
    """Find minimal field sets that *could* prove True or False for this rule."""
    missing = sorted(set("ABCD") - known.keys())
    for value in (True, False):
        minimal = []
        for group in subsets(missing, len(missing)):
            fields = frozenset(group)
            if any(smaller <= fields for smaller in minimal):
                continue
            trial = {**known, **dict.fromkeys(fields, value)}
            if decide(trial) is value:
                minimal.append(fields)
                yield fields


def choose(method, known, budget=2, index=INDEX):
    """Choose once, without access to bodies. Each segment costs one unit."""
    if method not in METHODS or type(budget) is not int or budget not in (0, 1, 2):
        raise ValueError("unknown method or budget outside 0..2")
    if decide(known) is not None:
        return ()
    if method == "coverage":
        needs = [set("ABCD") - known.keys()]
    else:
        needs = list(sufficient_sets(known))

    def rank(bundle):
        covered = set("".join(item.fields for item in bundle))
        best = max(Fraction(len(group & covered), len(group)) for group in needs)
        return best, -len(bundle)

    # combinations preserves index order. The first equal maximum is the newest.
    return max(subsets(index, budget), key=rank)


def read_plan(known, plan, bodies):
    """Only open selected segments. Unknown stays unknown."""
    seen = dict(known)
    for header in plan:
        body = bodies[header.name]
        if set(body) != set(header.fields):
            raise ValueError("header and body disagree")
        for key, value in body.items():
            if type(value) is not bool or (key in seen and seen[key] != value):
                raise ValueError("invalid or conflicting observation")
            seen[key] = value
    return decide(seen)


def report(budget=2, index=INDEX):
    # Freeze both plans before constructing any bodies or labels.
    plans = {method: choose(method, {}, budget, index) for method in METHODS}
    rows = []
    paired = dict(both=0, coverage_only=0, decisive_only=0, neither=0)
    for bits in product((False, True), repeat=4):
        values = dict(zip("ABCD", bits))
        bodies = {h.name: {k: values[k] for k in h.fields} for h in index}
        row = {"ABCD": "".join(str(int(b)) for b in bits), "truth": decide(values)}
        for method, plan in plans.items():
            row[method] = read_plan({}, plan, bodies)
        resolved = [m for m in METHODS if row[m] is not None]
        if len(resolved) == 1:
            paired[resolved[0] + "_only"] += 1
        else:
            paired["both" if resolved else "neither"] += 1
        rows.append(row)
    return {
        "budget": budget,
        "newest_first": [h._asdict() for h in index],
        "plans": {method: [h.name for h in plan] for method, plan in plans.items()},
        "paired": paired,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget", type=int, choices=(0, 1, 2), default=2)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    data = report(args.budget)
    if args.json:
        print(json.dumps(data, indent=2))
        return
    print(f"规则 AB 或 AC 或 BD  ·  最多读 {args.budget} 段  ·  全部 16 种取值")
    for name, plan in data["plans"].items():
        fields = [h.fields for h in INDEX if h.name in plan]
        print(f"{name:>8}  {' + '.join(fields) or '—'}")
    print("\n1 提醒   0 静默   ? 待定\n")
    keys = ("truth",) + METHODS
    symbol = {True: "1", False: "0", None: "?"}
    print("ABCD" + "".join(f"{k:>10}" for k in keys))
    for row in data["rows"]:
        print(row["ABCD"] + "".join(f"{symbol[row[k]]:>10}" for k in keys))
    counts = [sum(r[k] is not None for r in data["rows"]) for k in keys]
    print("定案" + "".join(f"{n:>10}" for n in counts))
    print("\n双方定案 {both} · 仅覆盖 {coverage_only} · 仅关键条件 {decisive_only}"
          " · 双方待定 {neither}".format(**data["paired"]))
    print("合成真值表，计数不代表真实任务成功率。")


if __name__ == "__main__":
    main()
