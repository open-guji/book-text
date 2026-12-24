#!/usr/bin/env python3
"""标点、专名有没有整段漏标（2026-12-24 起：三部书 26 册曾因出段脚本只切前 204 页，尾段整段没有标点）。

用法（仓根下）：
    python3 scripts/check_punct_coverage.py --base origin/dev   # 只查相对基准改过 char／punct／entity 的册
    python3 scripts/check_punct_coverage.py --all               # 全仓有标点的册

只查已有 punct.json 的册（还没做标点的册不算漏）：
  失败  连续 120 字以上（□ ■ 不计）没有任何标点、标题符或断行
  告警  连续 45～119 字没有标点（多是官衔、目录、缺字页，看一眼即可）
  告警  连续 900 字以上没有一个专名，而照该册其余部分的密度本该有 30 个以上
退出码 1 = 有失败项。
"""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAIL, WARN = 120, 45
ENT_RUN, ENT_EXPECT = 900, 30
LAYERS = (".char.json", ".punct.json", ".entity.json")


def runs(n, marked):
    """[0, n) 里没有被 marked 盖住的各段 (起, 止)。"""
    prev = 0
    for i in sorted(marked) + [n]:
        if i > prev:
            yield prev, i
        prev = max(prev, i + 1)


def check_volume(stem):
    """stem：不带后缀的册路径。返回 (失败, 告警) 两列说明文字。"""
    char, punct, entity = (Path(f"{stem}{s}") for s in LAYERS)
    fails, warns = [], []
    if not (char.exists() and punct.exists()):
        return fails, warns
    cells = [(p["page"], c) for p in json.loads(char.read_text(encoding="utf8"))["pages"]
             for col in p["columns"] for c in col["cells"]]
    at = {}
    for i, (_, c) in enumerate(cells):
        at[c["a"]] = i
        if "u" in c:
            at[c["u"]] = i
    name = "/".join(Path(stem).parts[-3:])

    def pos(u, anchor):
        return at.get(u, at.get(anchor)) if u is not None else at.get(anchor)

    marks = {pos(m.get("u"), m.get("anchor")) for m in json.loads(punct.read_text(encoding="utf8"))["punctuations"]} - {None}
    for s, e in runs(len(cells), marks):
        n = sum(c["c"] not in "□■" for _, c in cells[s:e])
        if n >= WARN:
            head = "".join(c["c"] for _, c in cells[s:s + 12])
            (fails if n >= FAIL else warns).append(f"{name} 第 {cells[s][0]}–{cells[e - 1][0]} 页连续 {n} 字没有标点，从「{head}」起")

    if entity.exists():
        ents = json.loads(entity.read_text(encoding="utf8"))["entities"]
        cover = set()
        for x in ents:
            a = x.get("anchor") or {}
            s, e = pos(x.get("u_start"), a.get("start")), pos(x.get("u_end"), a.get("end"))
            if s is not None and e is not None:
                cover.update(range(s, e + 1))
        for s, e in runs(len(cells), cover):
            rest = len(cells) - (e - s)
            if e - s >= ENT_RUN and rest >= ENT_RUN and len(ents) / rest * (e - s) >= ENT_EXPECT:
                warns.append(f"{name} 第 {cells[s][0]}–{cells[e - 1][0]} 页连续 {e - s} 字没有专名")
    return fails, warns


def strip(path):
    return next((path[:-len(s)] for s in LAYERS if path.endswith(s)), None)


def changed(base):
    def git(*a):
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    mb = git("merge-base", "HEAD", base)
    if mb.returncode:
        sys.exit(f"找不到基准 {base}：{mb.stderr.strip()}")
    files = git("-c", "core.quotepath=off", "diff", "--name-only", mb.stdout.strip()).stdout.splitlines()
    files += git("-c", "core.quotepath=off", "ls-files", "-o", "--exclude-standard").stdout.splitlines()
    return sorted({strip(f) for f in files if f.startswith(("Book/", "Work/"))} - {None})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.all:
        stems = sorted(strip(str(p.relative_to(ROOT))) for d in ("Book", "Work") for p in (ROOT / d).rglob("*.punct.json"))
    else:
        stems = changed(a.base)
    fails, warns = [], []
    with ProcessPoolExecutor(4) as ex:
        for f, w in ex.map(check_volume, [str(ROOT / s) for s in stems], chunksize=4):
            fails += f
            warns += w
    print(f"整段漏标检查：查 {len(stems)} 册，漏标 {len(fails)} 处，提示 {len(warns)} 处")
    for x in fails:
        print("  漏标", x)
    for x in warns[:20]:
        print("  提示", x)
    if len(warns) > 20:
        print(f"  …另有 {len(warns) - 20} 处提示")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
