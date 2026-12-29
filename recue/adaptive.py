"""Exhaustive two-step evidence selection. Independent of the model measurements."""

from fractions import Fraction
from itertools import combinations, product
from typing import NamedTuple

from .evidence import INDEX, decide

BITS = (False, True)
MATERIAL = tuple(h.fields for h in INDEX)


class Policy(NamedTuple):
    first: str
    second: tuple

    def choose(self, observed):
        if set(observed) != set(self.first):
            raise ValueError("policy must inspect exactly the first segment")
        index = 0
        for k in self.first:
            index = index*2 + int(observed[k])
        return self.second[index]


STRATEGY = Policy("CD",("A","B","A","A"))


def possible():
    """Freeze every deterministic table that chooses a different second segment."""
    for first in MATERIAL:
        rest = [k for k in MATERIAL if k!=first]
        for table in product(rest,repeat=2**len(first)):
            yield Policy(first,table)


def evaluate(bodies,policy):
    """Bodies can be a reader that forbids accessing unseen records."""
    first=policy.first
    known=dict(bodies[first])
    if decide(known) is not None:
        raise ValueError("the three headers in this experiment cannot settle the rule alone")
    other=policy.choose(known)
    if other==first or other not in MATERIAL:
        raise ValueError("invalid second segment")
    known.update(bodies[other])
    answer=decide(known)
    if answer is not None:
        return answer,2
    remaining,=(k for k in MATERIAL if k not in (first,other))
    known.update(bodies[remaining])
    return decide(known),3


def score(policy):
    resolved=0
    for bits in product(BITS,repeat=4):
        values=dict(zip("ABCD",bits))
        bodies={fields:{k:values[k] for k in fields} for fields in MATERIAL}
        answer,reads=evaluate(bodies,policy)
        a,b,c,d=bits
        actual=(a and b) or (a and c) or (b and d)
        if actual is not answer:
            raise ValueError("unsound conclusion")
        resolved += reads==2
    return resolved


def report():
    fixed={f"{a} + {b}":score(Policy(a,(b,)*(2**len(a)))) for a,b in combinations(MATERIAL,2)}
    policies={p:score(p) for p in possible()}
    return fixed,policies


def main():
    fixed,policies=report()
    print("固定两段",fixed)
    for header in MATERIAL:
        trials=[n for p,n in policies.items() if p.first==header]
        print(f"先读 {header} · 共 {len(trials)} 种第二步选择规则，最好能在两段内确定 {max(trials)}/16")
    hit=policies[STRATEGY]
    first=Fraction(3)-Fraction(max(fixed.values()),16)
    second=Fraction(3)-Fraction(hit,16)
    print(f"先读 CD，只有 01 时选 B，否则读 A · 两段内确定 {hit}/16")
    print(f"其余补到三段。等概率、每段同价时，平均 {float(first)} → {float(second)} 段。")
    print("真值表推演，未计串行等待，也未运行模型。")


if __name__=="__main__":
    main()
