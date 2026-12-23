#!/usr/bin/env python3
"""给一份待审格清单打分：上下文支持哪个字、把握多大、别的书怎么写。

用法: python3 score.py <清单.tsv> <结果.tsv> --work <corpus.py 的工作目录> [--root <book-text 根>]
清单要有表头，列: 书(条目 id) 册 u；可选 机器首选、字组。只判 groups.txt 里的形近字组，其余格标“不在字组”。
字组写组内任一字（如 日）；书文还是 □ 的待审格必须给，不给就按现字找组。
全库数一遍约 5 分钟（4 核），与清单长短关系不大，宜攒成一批再跑。

结果的“建议”只是第二证据，不能单独放行:
  支持   把握 ≥0.9，且与机器首选（没给就是书文现字）相同
  反对   把握 ≥0.9，但与它不同（给了字组时，含机器首选在组外）——排在待审最前面，把握高的先
  不定   把握 <0.9
"""
import argparse, collections, csv, subprocess, sys
from pathlib import Path

from corpus import HERE, book_dir, cells, is_han
from model import features, groups, load, prob, weights

TH = 0.9


def build(work):
    exe = work / "count"
    if not exe.exists() or exe.stat().st_mtime < (HERE / "count.cpp").stat().st_mtime:
        subprocess.run(["g++", "-O3", "-march=native", "-std=c++20", "-pthread", str(HERE / "count.cpp"), "-o", str(exe)], check=True)
    return exe


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("list", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--root", type=Path, default=HERE.parents[1])
    a = ap.parse_args()
    work, gn = a.work.resolve(), groups()
    of = {c: g for g in gn for c in g}

    rows = list(csv.DictReader(a.list.open(encoding="utf-8-sig"), delimiter="\t"))
    vols, asked = {}, {}
    with (work / "questions.tsv").open("w") as f:
        for q, r in enumerate(rows):
            key = r["书"], int(r["册"])
            if key not in vols:
                hit = [p for p in book_dir(a.root, key[0]).glob("*.char.json") if int(p.name.split(".")[0]) == key[1]]
                seq = [c for c in cells(hit[0]) if is_han(c["c"])] if hit else []
                vols[key] = (hit[0].name.split(".")[0] if hit else "", seq, {c["u"]: j for j, c in enumerate(seq)})
            stem, seq, at = vols[key]
            j = at.get(int(r["u"]))
            r["现字"] = seq[j]["c"] if j is not None else ""
            r["上下文"] = "".join(c["c"] for c in seq[max(0, j - 10):j]) + "？" + "".join(c["c"] for c in seq[j + 1:j + 11]) if j is not None else ""
            pick = r.get("机器首选") or r["现字"]
            g = of.get(r.get("字组") or r["现字"])
            if j is None:
                r["建议"] = "找不到格"
            elif not g or not r.get("字组") and pick not in g:
                r["建议"] = "不在字组"
            elif (key, j) in asked and asked[key, j][0] != g:
                r["建议"] = "同格另组"  # 一格一次只能判一组
            elif (key, j) in asked:
                asked[key, j][1].append(q)
            else:
                asked[key, j] = g, [q]
                f.write(f"{q}\t{work}/orig/{key[0]}\t{stem}.md\t{j}\t{gn.index(g)}\n")
    lost = sorted({b for (b, _), _ in asked} - {p.name for p in (work / "orig").iterdir()})
    if lost:
        sys.exit(f"没登记的书: {'、'.join(lost)}。先写进 books.tsv 再重跑 corpus.py")
    if asked:
        subprocess.run([build(work), work / "docs.tsv", work / "fold.tsv", HERE / "groups.txt", work / "sites.bin", work / "evidence.tsv", work / "questions.tsv", "0", "0"], check=True)
        s, mask = load(work / "sites.bin")
        p = prob(features(s, mask), mask, weights())
        books = collections.defaultdict(list)
        for line in (work / "evidence.tsv").open():
            q, _, lab, title = line.rstrip("\n").split("\t")
            if title not in books[int(q), int(lab)]:
                books[int(q), int(lab)].append(title)
        same = {qs[0]: qs for _, qs in asked.values()}
        for h, x in zip(s["h"], p):
            g, best = gn[h[2]], int(x.argmax())
            for q in same.pop(int(h[5])):
                r = rows[q]
                pick = r.get("机器首选") or r["现字"]
                r["上下文选"], r["把握"] = g[best], f"{x[best]:.4f}"
                r["机器首选的把握"] = f"{x[g.index(pick)]:.4f}" if pick in g else ""
                r["建议"] = "不定" if x[best] < TH else "支持" if g[best] == pick else "反对"
                r["别书用例"] = "；".join(f"{c}:{'、'.join(books[int(h[5]), l][:3])}" for l, c in enumerate(g) if books.get((int(h[5]), l)))
        if same:
            sys.exit(f"有 {len(same)} 格没有算出来：工作目录里的文本与仓里不一致，先重跑 corpus.py")
    rank = {"反对": 0, "不定": 1, "支持": 2}
    rows.sort(key=lambda r: (rank.get(r["建议"], 3), -float(r["把握"]) if r["建议"] == "反对" else float(r.get("机器首选的把握") or 0)))
    cols = list(dict.fromkeys([*(csv.DictReader(a.list.open(encoding="utf-8-sig"), delimiter="\t").fieldnames), "建议", "现字", "上下文选", "把握", "机器首选的把握", "上下文", "别书用例"]))
    with a.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, delimiter="\t", restval="", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(dict(collections.Counter(r["建议"] for r in rows)))


if __name__ == "__main__":
    main()
