"""Separate delivery-layer counterexample. No inferred messages or benchmark rescaling."""

import argparse
from dataclasses import dataclass
from pathlib import Path

from .analysis import read_json, require, verified_rows


@dataclass(frozen=True)
class Withdrawal:
    """A structured change from an authorized source, referring to one exact revision."""
    t: float
    project: str
    job: str
    incident: str
    reason: str


class Dispatch:
    """Final local outbox consumer. An explicit retraction is permanent for that revision."""
    def __init__(self):
        self.now = 0
        self.cancelled = set()
        self.sent = set()

    def advance(self, at):
        if at < self.now:
            raise ValueError("out-of-order delivery clock")
        self.now = at

    def withdraw(self, change):
        if change.reason not in ("recovered","withdrawn"):
            raise ValueError("expected an explicit recovery or withdrawal")
        self.advance(change.t)
        self.cancelled.add((change.project,change.job,change.incident))

    def deliver(self, receipt):
        self.advance(receipt["t"])
        key = (receipt["project"],receipt["job"],receipt["incident"])
        if key in self.cancelled or key in self.sent:
            return False
        self.sent.add(key)
        return True


def deliver(receipts, changes):
    """Replay two ordered sequences. Changes at the delivery instant win ties."""
    consumer = Dispatch()
    i = 0
    delivered = []
    for receipt in receipts:
        while i<len(changes) and changes[i].t<=receipt["t"]:
            consumer.withdraw(changes[i])
            i+=1
        if consumer.deliver(receipt):
            delivered.append(receipt)
    return delivered


def check(row):
    """One extra fact at a time. No calls are executed or removed."""
    alerts = row["alerts"]
    require(deliver(alerts,[]) == alerts, "unaltered deliveries changed")
    count = 0
    for c in row["calls"]:
        if not c.get("confirm") or c["text"]!="F":
            continue
        for a in alerts:
            if a["incident"]!=c["ids"][0]:
                continue
            require(c["start"]<=c["end"]<=a["t"], "impossible check clock")
            others = [x for x in alerts if x!=a]
            midpoint = (c["start"]+c["end"])/2
            for t in (midpoint,a["t"],a["t"]+1):
                change = Withdrawal(t, a["project"],a["job"],a["incident"],"recovered")
                expected = alerts if t>a["t"] else others
                require(deliver(alerts,[change])==expected, "wrong cancellation boundary")
            count+=1
    return count


def counts(path):
    spec,done = read_json(path/"manifest.json"),read_json(path/"complete.json")
    require(spec["study"] in ("confirm","fresh") and spec["rounds"]==2, "expected full short streams")
    output={1:0,2:0}
    for run,_,_ in verified_rows(path,spec,done):
        if run["arm"]=="guarded":
            output[run["slots"]]+=check(run)
    return output


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",nargs="?",type=Path,default=Path("results/confirm-v1"))
    result = counts(cli.parse_args().directory)
    require(sum(result.values())>0, "no confirmed visible samples to check")
    for slots,n in result.items():
        print(f"{slots} slots: {n} confirmed deliveries × 3 hypothetical timings. "
              "Suppressed in flight and at commit, preserved after commit. Original trials unchanged.")


if __name__=="__main__":
    main()
