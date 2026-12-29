"""Run a real local model or recompute metrics from published traces."""

import argparse
from pathlib import Path

from .server import DEFAULT_SERVER, DEFAULT_MODEL


def validate_dataset(args):
    """Only validate the input contract. No scoring or estimates before acquisition."""
    from . import cases, confirmation, isolation, transfer, runner
    from .intake import validate
    if args.smoke:
        validate(transfer.pilot() if any((args.transfer,args.confirm,args.fresh,args.isolation))
                 else runner.pilot())
        return
    build = (confirmation.fresh_build if args.fresh else isolation.build if args.isolation
             else transfer.build if args.confirm or args.transfer else cases.build)
    for i in range(12):
        for b in "ABC":
            validate(build(i,b)[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    example = sub.add_parser("example", help="one live comparison using a fresh local server")
    example.add_argument("--server", type=Path, default=DEFAULT_SERVER)
    example.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    example.add_argument("--slots", type=int, choices=(1,2), help="default: try both")
    example.add_argument("--study", choices=("confirm","fresh","isolation"), default="confirm")
    example.add_argument("--case", help="one script from that study, defaults to the first burst")
    example.add_argument("--branch", default="A", choices=("A","B","C"))
    acquire = sub.add_parser("run")
    acquire.add_argument("--server", type=Path, default=DEFAULT_SERVER)
    acquire.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    acquire.add_argument("--out", type=Path, required=True, help="new directory, never overwritten")
    choice = acquire.add_mutually_exclusive_group()
    choice.add_argument("--confirm", action="store_true", help="L4: real single-candidate verification")
    choice.add_argument("--fresh", action="store_true", help="L4: verification on fresh wording")
    choice.add_argument("--isolation", action="store_true", help="L3: grouped versus separate judgments")
    choice.add_argument("--transfer", action="store_true", help="L2: new office text and sparse adapter")
    acquire.add_argument("--smoke", action="store_true", help="separate development stream")
    acquire.add_argument("--rounds", type=int, choices=(1, 2), default=2)
    audit = sub.add_parser("report")
    audit.add_argument("path", type=Path, nargs="?", default=Path("results/local-v1"))
    audit.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.command == "example":
        from .example import run
        run(args)
    elif args.command == "run":
        validate_dataset(args)
        if args.confirm or args.fresh:
            from .confirmation import run
        elif args.isolation:
            from .isolation import run
        elif args.transfer:
            from .transfer import run
        else:
            from .runner import run
        run(args)
    else:
        from .analysis import report
        report(args.path, args.write)


if __name__ == "__main__":
    main()
