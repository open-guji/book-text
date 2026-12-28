#!/usr/bin/env python3
"""首次进 main 的册要有用户原话出处（GM2 12-28，总管令）。

用法（合并分支上，套完暂缓之后）：python3 scripts/check_first_launch.py [--base origin/main]
相对基准多出的 `Book/…/<ws>/<版本目录>/<册>.char.json`（main 上没有）＝首次进 main 的册；每册必须在 `scripts/first_launch_sources.tsv`
（ws、册、出处消息 id、日期、说明）里登记，否则退出码 1 并列出。表里登记了但这班没进的册不报。
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TSV = ROOT / "scripts" / "first_launch_sources.tsv"
RE = re.compile(r"^(?:Book|Work)/[^/]+/[^/]+/[^/]+/([^/]+)/[^/]+/([^/]+)\.char\.json$")


def _vol(v: str) -> str:
    v = str(v).strip()
    return (v.lstrip("0") or "0") if v.isdigit() else v


def registered(path: Path = TSV) -> set:
    out = set()
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        c = line.split("\t")
        if len(c) >= 3 and c[2].strip():
            out.add((c[0].strip(), _vol(c[1])))
    return out


def new_vols(base: str = "origin/main", root: Path = ROOT) -> set:
    r = subprocess.run(["git", "-C", str(root), "diff", "--name-status", "--diff-filter=A", base, "HEAD"], capture_output=True, text=True)
    out = set()
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            m = RE.match(parts[1])
            if m:
                out.add((m.group(1), _vol(m.group(2))))
    return out


def check(base: str = "origin/main", root: Path = ROOT, tsv: Path = TSV) -> list:
    return sorted(new_vols(base, root) - registered(tsv))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/main")
    a = ap.parse_args()
    nv, miss = new_vols(a.base), check(a.base)
    print(f"首次进 main 的册 {len(nv)} 个：" + ("、".join(f"{w}/{v}" for w, v in sorted(nv)) or "无"))
    for w, v in miss:
        print(f"  ✗ {w} 册 {v}：没有首发出处（scripts/first_launch_sources.tsv 登记用户原话消息 id，或把这册加进 merge_hold 暂缓）")
    print("首发出处检查：" + ("通过" if not miss else f"{len(miss)} 册没有出处"))
    sys.exit(1 if miss else 0)
