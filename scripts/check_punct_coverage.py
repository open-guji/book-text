#!/usr/bin/env python3
"""标点、专名有没有整段漏标（2026-12-24 起：三部书 26 册曾因出段脚本只切前 204 页，尾段整段没有标点）。

用法（仓根下）：
    python3 scripts/check_punct_coverage.py --base origin/dev   # 只查相对基准改过 char／punct／entity 的册
    python3 scripts/check_punct_coverage.py --all               # 全仓有标点的册

只查已有 punct.json 的册（还没做标点的册不算漏）：
  失败  连续 120 字以上（□ ■ 不计）没有任何标点、标题符或断行
  告警  连续 45～119 字没有标点（多是官衔、目录、缺字页，看一眼即可）
  表格  单元格就是断句的边界，一格算一块；一格里连续 120 字没有标点只告警（注文断句另做）
  告警  连续 900 字以上没有一个专名，而照该册其余部分的密度本该有 30 个以上
退出码 1 = 有失败项。

待补标点页（2026-12-25，GM2）：原本 0 格的页换进新字时，那页还没有标点，会让整册连续无标点超限、死结（先换字、后补标点）。
`scripts/punct_pending.tsv`（表头 册路径／页／记于／理由；换包 `guji swap book-text` 在这页原本 0 格、换后无标点时自己记一行）
列出的页：本页的格不算「没标点」、不触发失败，只提示「待补标点 N 页」；补完（本页出现任何标点）仍留在清单里就失败，要求删行，
免得清单长成永久豁免。只限清单里的页，不整册豁免。
"""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import table_check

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


def load_pending():
    """{册路径(不带后缀): {页}}；读不到＝空。"""
    f = ROOT / "scripts" / "punct_pending.tsv"
    out = {}
    if f.exists():
        for ln in f.read_text(encoding="utf8").splitlines()[1:]:
            c = ln.split("\t")
            if len(c) >= 2 and c[1].strip().isdigit():
                out.setdefault(c[0].strip(), set()).add(int(c[1]))
    return out


def check_volume(stem):
    """stem：不带后缀的册路径。返回 (失败, 告警) 两列说明文字。"""
    char, punct, entity = (Path(f"{stem}{s}") for s in LAYERS)
    fails, warns = [], []
    if not (char.exists() and punct.exists()):
        return fails, warns
    char = json.loads(char.read_text(encoding="utf8"))
    cells = [(p["page"], c) for p in char["pages"]
             for col in p["columns"] for c in col["cells"]]
    at = {}
    for i, (_, c) in enumerate(cells):
        at[c["a"]] = i
        if "u" in c:
            at[c["u"]] = i
    name = "/".join(Path(stem).parts[-3:])
    grid = table_check.cell_of(char)

    def pos(u, anchor):
        return at.get(u, at.get(anchor)) if u is not None else at.get(anchor)

    puncts = json.loads(punct.read_text(encoding="utf8"))["punctuations"]
    marks = {pos(m.get("u"), m.get("anchor")) for m in puncts} - {None}
    try:
        rel = Path(stem).relative_to(ROOT).as_posix()
    except ValueError:
        rel = name
    pend = load_pending().get(rel, set())
    if pend:
        pend_idx = {i for i, (pg, _) in enumerate(cells) if pg in pend}
        done = sorted({cells[i][0] for i in marks if i in pend_idx})
        if done:
            fails.append(f"{name} 待补标点清单里的页 {done} 已有标点，请从 scripts/punct_pending.tsv 删掉这些行")
        left = sorted(pend - set(done))
        if left:
            warns.append(f"{name} 待补标点 {len(left)} 页未补：{left}（scripts/punct_pending.tsv）")
        marks = marks | pend_idx          # 清单页的格当作已标，不触发连续无标点
    # 单元格的边界：换格处前一字当作已标，免得整张表连成一段「没标点」
    marks = marks | {i for i in range(len(cells) - 1) if grid.get(cells[i][1]["a"]) != grid.get(cells[i + 1][1]["a"])}
    for s, e in runs(len(cells), marks):
        n = sum(c["c"] not in "□■" for _, c in cells[s:e])
        if n >= WARN:
            head = "".join(c["c"] for _, c in cells[s:s + 12])
            (fails if n >= FAIL and cells[s][1]["a"] not in grid else warns).append(f"{name} 第 {cells[s][0]}–{cells[e - 1][0]} 页连续 {n} 字没有标点，从「{head}」起")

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
