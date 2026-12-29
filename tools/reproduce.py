"""One entry point for the public offline replay or an opt-in full local remeasurement."""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDIES = ("local-v1", "transfer-v1", "chat-probe", "pressure-v1", "isolation-v1",
           "confirm-v1", "fresh-v1", "context-v1", "topic-probe")
EXTRA = {"chat-probe": "recue.live.probe", "pressure-v1": "recue.live.pressure",
         "context-v1":"recue.live.context", "topic-probe":"recue.live.topic_probe"}


def python(*args):
    print("+ python", *args, flush=True)
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def audit(base, studies):
    for study in studies:
        python("tools/ledger.py", base/study)
        if study in EXTRA:
            python("-m", EXTRA[study], "report", base/study)
            if study == "pressure-v1":
                python("tools/pressure-crosscheck.py", base/study)
            if study == "topic-probe":
                python("tools/topic-crosscheck.py", base/study)
            continue
        python("-m", "recue.live", "report", base/study)
        if study in ("confirm-v1","fresh-v1"):
            python("tools/confirm-crosscheck.py", base/study, "--paired")
        elif study == "isolation-v1":
            python("tools/isolation-crosscheck.py", base/study)
        else:
            python("tools/recount.py", base/study, "--check")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="run all model trials in a NEW directory (offline by default)")
    cli.add_argument("--model", type=Path)
    cli.add_argument("--server", type=Path)
    cli.add_argument("--studies", nargs="+", choices=STUDIES, help="optional subset of --out studies")
    args = cli.parse_args()
    if not args.out and (args.model or args.server or args.studies):
        cli.error("--model, --server and --studies require --out")
    if not args.out:
        python("-m", "unittest", "discover", "-q")
        python("-m", "recue")
        python("-m", "recue.export", "--check")
        audit(ROOT/"results", STUDIES)
        python("-m", "recue.live.comparison", "--check")
        python("-m", "recue.live.forecast", "--check")
        python("-m", "recue.live.overview", "--check")
        python("-m", "recue.live.positions", "--check")
        python("-m", "recue.live.branches", "--check")
        python("-m", "recue.live.costs", "--check")
        python("-m", "recue.live.withdrawal")
        python("-m", "recue.live.withdrawal", "results/fresh-v1")
        python("-m", "recue.live.tables", "--check")
        python("-m", "recue.live.replies", "--check")
        python("-m", "recue.live.neighbors", "--check")
        python("-m", "recue.live.dashboard", "--check")
        return
    selected = [s for s in STUDIES if not args.studies or s in args.studies]
    base = args.out.resolve()
    base.mkdir(parents=True, exist_ok=False)
    local = []
    for key in ("server", "model"):
        value = getattr(args, key)
        if value:
            local.extend(["--"+key, value.resolve()])
    for folder, flags in [("local-v1", []), ("transfer-v1", ["--transfer"]),
                          ("confirm-v1", ["--confirm"]), ("fresh-v1", ["--fresh"]),
                          ("isolation-v1", ["--isolation"])]:
        if folder not in selected:
            continue
        python("-m", "recue.live", "run", *local, *flags, "--smoke", "--out", base/(folder+"-smoke"))
        python("-m", "recue.live", "run", *local, *flags, "--out", base/folder)
        python("-m", "recue.live", "report", base/folder, "--write")
    for folder, module in EXTRA.items():
        if folder in selected:
            if folder == "topic-probe":
                python("-m", module, "run", *local, "--smoke", "--out", base/(folder+"-smoke"))
            python("-m", module, "run", *local, "--out", base/folder)
            python("-m", module, "report", base/folder, "--write")
    for study in selected:
        python("tools/ledger.py", base/study, "--write")
    for study in selected:
        if study in ("confirm-v1", "fresh-v1", "pressure-v1"):
            python("-m","recue.live.comparison","--study",base/study)
    audit(base, selected)


if __name__ == "__main__":
    main()
