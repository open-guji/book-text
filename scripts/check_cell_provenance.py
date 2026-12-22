#!/usr/bin/env python3
"""格变动必须有出处（GUJI-733；设计 docs/design/2026-10-修订流程自动化设计.md §三）。

对比基准版本，`<章>.char.json` 里有格变了（改字、加格、删格），基准之后的提交信息里，
必须有一行「版本记录: <书 id>/<章> | …」带至少一个出处标记：意见 id（`op_…`）、人裁事件（`evt_…`）、网站票人裁行（`cr:i:…`）、精校 r 号（`…-r<n>`）或 Jira 卡号（`GUJI-<n>`）。
没有就报告：这样每次改字都能从 git log 倒查到当时的理由。（2026-11-10 起不再有 CHANGES.md，版本记录行由 bump_original 打印、写进提交信息。）
只查已提交的改动；工作区里还没提交的不查。

缺省只告警（退出码 0），`--strict` 才让缺出处的退出码为 1。先告警、跑顺了再转红（设计要求）。

用法（仓根下）：
    python3 scripts/check_cell_provenance.py [--base origin/main] [--strict]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PROVENANCE = re.compile(r"\bop_[a-z0-9-]+_[0-9a-f]{10}\b|\bevt_[\w-]+\b|\bcr:i:[\w:~-]+|(?:vol\d+|\d{3})-r\d+|GUJI-\d+")
CHAR_RE = re.compile(r"^((?:Book|Work)/[^/]+/[^/]+/[^/]+/[^/]+)/([^/]+)/(\d+)\.char\.json$")


def cells(char: dict | None) -> dict[str, dict]:
    out = {}
    for p in (char or {}).get("pages") or []:
        for col in p.get("columns") or []:
            for c in col.get("cells") or []:
                # u（字格永久编号）只是身份，补 u、u 迁移不算格变动；u 的连续性由 check_u_continuity 管
                out[c["a"]] = {k: v for k, v in c.items() if k not in ("a", "u")}
    return out


def changed_cells(old: dict | None, new: dict | None) -> list[str]:
    """两版 char 之间变了的格号（改、增、删），顺序不重要。"""
    a, b = cells(old), cells(new)
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def has_provenance(lines: list[str], entry_id: str, vol: str) -> bool:
    """提交信息里有一行「版本记录: …<书 id>/<章>…」且带出处标记。"""
    # 章号不定长（001／01／2）：key 后不能紧跟数字，免得「/1」撞上「/10」
    key = re.compile(re.escape(f"{entry_id}/{vol}") + r"(?!\d)")
    return any(ln.startswith("版本记录:") and key.search(ln) and PROVENANCE.search(ln) for ln in lines)


def _git(*a: str) -> str:
    r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def check(base: str) -> list[dict]:
    mb = _git("merge-base", "HEAD", base).strip() or base
    files = set(_git("diff", "--name-only", f"{mb}..HEAD").split())
    msg_lines = _git("log", "--format=%B", f"{mb}..HEAD").splitlines()
    problems = []
    for f in sorted(files):
        m = CHAR_RE.match(f)
        if not m or not os.path.isfile(os.path.join(ROOT, f)):
            continue
        entry, vdir, vol = m.groups()
        old_text = _git("show", f"{mb}:{f}")
        old = json.loads(old_text) if old_text else None
        new = json.load(open(os.path.join(ROOT, f), encoding="utf-8"))
        diff = changed_cells(old, new)
        if not diff:
            continue
        entry_id = entry.rsplit("/", 1)[-1]
        if not has_provenance(msg_lines, entry_id, vol):
            problems.append({"file": f, "cells": diff[:8], "n": len(diff)})
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--strict", action="store_true", help="缺出处就退出码 1（缺省只告警）")
    a = ap.parse_args()
    probs = check(a.base)
    for p in probs:
        print(f"告警  {p['file']}：{p['n']} 格变了（{', '.join(p['cells'])}{'…' if p['n'] > 8 else ''}），"
              "提交信息的版本记录行里没有出处（意见 id／事件 id／r 号／GUJI 卡号）")
    print("格变动出处：" + ("全部有出处" if not probs else f"{len(probs)} 章缺出处"))
    return 1 if probs and a.strict else 0


if __name__ == "__main__":
    sys.exit(main())
