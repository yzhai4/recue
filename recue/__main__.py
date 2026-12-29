"""Run from the checkout with python3 -m recue, or install the optional CLI."""

import argparse
import json
import sys

from .engine import replay
from .scenario import BRANCHES, stream
from .scoring import assess, score

LABELS = {"A": "回看旧事", "B": "只做记录", "C": "只报新增", "D": "保持原样"}


def emit(data, *, compact=False):
    print(json.dumps(data, ensure_ascii=False, indent=None if compact else 2))


def demo():
    print("ReCue   合成信号 · 虚拟秒 · 无模型调用")
    print("同一段观测，改变第 10 秒的指令。D 保留原规则。")
    failed = False
    for key in BRANCHES:
        result = replay(stream(key))
        issues = score(key, result["alerts"])
        delivered = "  ".join(f"{a['job']}@{a['t']}s" for a in result["alerts"])
        print(f"  {key}  {LABELS[key]}  {len(result['alerts'])} 条   {delivered:<30}"
              + ("  ".join(issues) if issues else "PASS"))
        failed |= bool(issues)
    print("\nA 分支 · 同一份 7 秒后台工作，改变并发数与单段上限")
    for slots, block in ((1, 1), (1, 7), (2, 1), (2, 7)):
        result = replay(stream("A"), slots=slots, block=block)
        missed = [m["job"] for m in result["log"] if m["action"] == "expired"]
        wait = result["answers"][0]["wait"]
        print(f"  {slots} 槽 × {block}s   对话排队 {wait}s   送达 {len(result['alerts'])}/3   "
              + ("超时 " + "、".join(missed) if missed else "全部按时"))
    print("\n运行 python3 -m recue trace A --recover 查看发送时恢复的反例。")
    return int(failed)


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command")
    commands.add_parser("demo", help="compare rules and contention (default)")
    for name, help_text in (
        ("stream", "print a branch as JSONL"),
        ("run", "replay JSONL from stdin, emit a full JSON trace"),
        ("trace", "show a bundled run, including queue and decisions"),
        ("receipts", "print all four receipt arrays as one JSON object"),
        ("score", "grade a four-branch JSON object from stdin"),
    ):
        p = commands.add_parser(name, help=help_text)
        if name in ("trace", "stream"):
            p.add_argument("branch", choices=tuple(BRANCHES))
        if name != "run":
            p.add_argument("--recover", action="store_true", help="add M17 recovery at t=11")
        if name in ("trace", "stream", "receipts"):
            p.add_argument("--repeat", type=int, default=0, help="extra heartbeats for M17")
        if name in ("trace", "run", "receipts"):
            p.add_argument("--slots", type=int, choices=[1, 2], default=1)
            p.add_argument("--block", type=int, choices=range(1, 8), default=1)
    return cli


def execute(args):
    if args.command in (None, "demo"):
        return demo()
    if args.command == "score":
        errors = assess(json.load(sys.stdin), args.recover)
        if errors:
            emit(errors)
            return 1
        print("PASS")
    elif args.command == "run":
        emit(replay((json.loads(line) for line in sys.stdin), slots=args.slots, block=args.block))
    elif args.command == "receipts":
        emit({b: replay(stream(b, recover=args.recover, repeat=args.repeat),
                        slots=args.slots, block=args.block)["alerts"] for b in BRANCHES})
    else:
        rows = stream(args.branch, recover=args.recover, repeat=args.repeat)
        if args.command == "stream":
            for row in rows:
                emit(row, compact=True)
        else:
            emit(replay(rows, slots=args.slots, block=args.block))
    return 0


def main():
    args = parser().parse_args()
    try:
        return execute(args)
    except (ValueError, OSError) as error:
        print(f"recue: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
