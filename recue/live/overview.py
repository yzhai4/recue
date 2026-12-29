"""Export the six primary matched comparisons for spreadsheet readers."""

import argparse
import csv
import io
from pathlib import Path

from .analysis import read_json, require

DEST = Path("docs/measurements.csv")
STUDIES = (("confirm-v1", "原文案（开发组）"), ("fresh-v1", "更换文案"),
           ("pressure-v1", "每秒20条，持续一分钟"))
HEAD = ("输入", "并发", "每法回放数", "每法应报数", "逐条总Token", "初筛＋复核总Token",
        "节省率(%)", "相对五分之一预算余量(Token)", "逐条按时", "初筛＋复核按时",
        "新增漏报", "挽回", "共同漏报", "新增误扰", "消除误扰",
        "逐条误扰", "逐条实发", "逐条误扰率(%)", "初筛＋复核误扰", "初筛＋复核实发", "初筛＋复核误扰率(%)",
        "逐条首段P95(ms)", "初筛＋复核首段P95(ms)", "逐条答完P95(ms)", "初筛＋复核答完P95(ms)",
        "逐条命中提醒P95(ms)", "初筛＋复核命中提醒P95(ms)", "逐条峰值积压", "初筛＋复核峰值积压",
        "逐条最长排空(ms)", "初筛＋复核最长排空(ms)", "每法短问数", "逐条短答正确", "初筛＋复核短答正确",
        "复核次数", "复核Token（已计入总量）", "三项同时通过", "数据目录")


def row(folder, title, slots, groups, paired):
    a, b = groups["direct"], groups["guarded"]
    d = paired["vs"]["direct"]
    for key in ("runs", "required", "chat_calls"):
        require(a[key] == b[key], "different workloads")
    require(a["hit"] == d["both"]+d["lost"] and b["hit"] == d["both"]+d["gained"]
            and a["required"] == a["hit"]+d["gained"]+d["neither"], "inconsistent targets")
    require(a["false"]+d["new_false"]-d["fixed_false"] == b["false"], "inconsistent errors")
    room = a["tokens"]//5 - b["tokens"]
    good = bool(room >= 0 and d["lost"] == d["new_false"] == 0 and a["visible"] and b["visible"]
                and b["false"]*a["visible"] <= a["false"]*b["visible"])
    require(room == paired["headroom"] and good == paired["passes"], "different joint result")
    # Report ordinary percentage points. Never round to decide whether a row passed.
    saved = 100*(a["tokens"]-b["tokens"])/a["tokens"]
    out = [title, slots, a["runs"], a["required"], a["tokens"], b["tokens"], f"{saved:.4f}", room,
           a["hit"], b["hit"], d["lost"], d["gained"], d["neither"], d["new_false"], d["fixed_false"]]
    for g in (a,b):
        out += [g["false"], g["visible"], f"{100*g['false']/g['visible']:.4f}" if g["visible"] else ""]
    for name in ("chat_ttft", "chat_complete", "alert"):
        out += [g["ms"][name]["p95"] for g in (a,b)]
    out += [g["queue_peak"]["max"] for g in (a,b)]
    out += [g["ms"]["drain"]["max"] for g in (a,b)]
    out += [a["chat_calls"], a["chat_ok"], b["chat_ok"], b["confirmations"], b["confirmation_tokens"],
            "是" if good else "否", "results/"+folder]
    require(len(HEAD) == len(out), "wrong column count")
    return out


def export(root=Path("results")):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(HEAD)
    for folder, title in STUDIES:
        data = read_json(root/folder/"summary.json")
        choices = read_json(root/folder/"paired.json")
        require(data["rounds"] == 2 and data["study"] == choices["study"] == folder.split("-")[0],
                "not a full matched comparison")
        for n in ("1", "2"):
            writer.writerow(row(folder, title, n, data["slots"][n]["all"], choices["slots"][n]["all"]))
    return out.getvalue().encode("utf-8-sig")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    content = export()
    if args.check:
        require(DEST.read_bytes() == content, "stale measurement export")
    else:
        DEST.write_bytes(content)
    print("PASS: six matched comparisons, including cost, delay and quality.")


if __name__ == "__main__":
    main()
