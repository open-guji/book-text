#!/usr/bin/env python3
"""查一部书里的疑似错字，不限形近字组，不需要整理本。只读，只出清单，不改书文。

  python3 corpus.py <工作目录>          # 整理全库文本，半分钟；书文更新后重跑
  python3 typos.py <书> [册…] --out 清单.tsv --work <工作目录> --siku <模型目录> --cv <open-guji-cv 仓> --img <页图目录> [--quick]

一格要过三关：
  候选  前后共 7–8 字相同的别处文字在这里写别的字（parallel.cpp）；书影更像本册另一个字（forms.py）；
        形近字表里的字、或模型自己最想填的字，比现字通顺得多（siku.py 整册扫）
  通顺  SikuRoBERTa 看左右各 34 字，候选比现字通顺多少（分差，自然对数）
  书影  这一格和同书「现字」「疑字」的别格比，更像哪个
异体、折简后相同的不算不同字。清单按档排（见 tier），各档查准、查全见 README。

清单只是线索：是书文认错，还是刻本本来如此、别本异文，要看书影才知道。
--cv 只用其中的形近字表 config/ids/confusable_pairs_v1.tsv 和异体表 config/variants/variants.json。
"""
import argparse, collections, csv, json, subprocess, sys, time
from pathlib import Path

from corpus import HERE, book_dir, cells, is_han
from forms import compare, suggest
from siku import W, Siku, read_fold

COLS = "档 书 书名 册 u 格 现字 疑作 分差 别书作疑字 别书同现字 别本作疑字 别本同现字 像现字 像疑字 形近 同对 出处 上下文".split()


def build(work):
    exe = Path(work) / "parallel"
    if not exe.exists() or exe.stat().st_mtime < (HERE / "parallel.cpp").stat().st_mtime:
        subprocess.run(["g++", "-O3", "-march=native", "-std=c++20", "-pthread", str(HERE / "parallel.cpp"), "-o", str(exe)], check=True)
    return exe


class Forms:
    """形近、异体两张表，都按归一字比。"""

    def __init__(self, cv, fold):
        self.f = lambda c: fold.get(c, c)
        self.near_, self.var = collections.defaultdict(set), set()
        ids = Path(cv) / "config/ids/confusable_pairs_v1.tsv"
        rows = [c for c in (x.split("\t") for x in ids.read_text().splitlines()) if len(c) > 3 and len(c[0]) == len(c[1]) == 1]
        # 单凭字体余弦（visual）配上一大堆字的（之、其、书，和字体缺字的扩展区字），那些对子不可信
        hub = collections.Counter(x for c in rows if c[2] == "visual" for x in c[:2])
        for a, b, kind, *_ in rows:
            if kind != "visual" or max(hub[a], hub[b]) <= 20:
                self.add(a, b)
        for line in (HERE / "groups.txt").read_text().split():
            for a in line:
                for b in line:
                    self.add(a, b)
        for a, m in json.loads((Path(cv) / "config/variants/variants.json").read_text())["pairs"].items():
            for b, src in m.items():
                if any("Spoofing" not in s for s in src):
                    self.var.add(frozenset((self.f(a), self.f(b))))
        self.keep = {frozenset(map(self.f, (a, b))) for line in (HERE / "groups.txt").read_text().split() for a in line for b in line}

    def add(self, a, b):
        """按原字记：折简后才像的（義折作义，像之）不算形近。"""
        if self.f(a) != self.f(b):
            self.near_[a].add(b)
            self.near_[b].add(a)

    def variant(self, a, b):
        """字典说是异体的；形近字组里的（己已巳、大太……）字典也收作异体，这里仍当两个字。"""
        p = frozenset((self.f(a), self.f(b)))
        return len(p) == 1 or p in self.var and p not in self.keep

    def near(self, c):
        return [x for x in self.near_.get(c, ()) if not self.variant(c, x)]

    def is_near(self, a, b):
        """a 照原字；b 是候选，只求归一后相同（别处文字的写法不一）。"""
        return a in self.near_ and self.f(b) in {self.f(x) for x in self.near_[a]}


LOOSE = "己已巳"  # 各书、各本混用，别处同文作哪个字说明不了什么


def tier(r):
    """甲：别处同文多作疑字，填进去通顺，书影也至少同样像疑字。
    乙：同上而书影略偏现字（多半是刻本本来如此，或两字刻形太近）；同文两可；或没有同文、但上下文和书影都明显偏向疑字；己已巳。
    别处同文以书名计家数，同一作品的别本抵两家。"""
    d, a, b = r["分差"], r["像现字"], r["像疑字"]
    if a == "" or b == "":
        return ""
    ref, own = r["别书作疑字"] + 2 * bool(r["别本作疑字"]), r["别书同现字"] + 2 * bool(r["别本同现字"])
    if ref > own and d >= 1.5 and b - a >= -0.05:
        return "甲" if b >= a and r["现字"] not in LOOSE else "乙"
    if ref and d >= 3 and b - a >= -0.03 or not own and d >= 5 and b - a >= 0.03:
        return "乙"
    return ""


def scan(a, book, title, vols, S, F):
    """一部书：先平行、再形近，合起来打分。"""
    every = {p.name.split(".")[0]: p for p in sorted(book_dir(a.root, book).glob("*.char.json"))}
    files = {v: p for v, p in every.items() if not vols or int(v) in vols}
    seqs = {v: [c for c in cells(p) if is_han(c["c"])] for v, p in files.items()}
    out = a.work / f"par_{book}.tsv"
    d = a.work.resolve() / "orig" / book
    subprocess.run([build(a.work), a.work / "docs.tsv", a.work / "fold.tsv", d, out, *([f"{v}.md" for v in files] if vols else [])], check=True)
    par = collections.defaultdict(lambda: collections.defaultdict(dict))
    for line in out.open():
        v, i, c, n, same, t = line.rstrip("\n").split("\t")
        par[v[:-3]][int(i)][c] = int(n), same, t
    rows = []
    for v, seq in seqs.items():
        text = "".join(c["c"] for c in seq)
        if (d / f"{v}.md").exists() and len(text) != sum(map(is_han, (d / f"{v}.md").read_text())):
            sys.exit(f"{book} {v}：工作目录里的文本与仓里不一致，先重跑 corpus.py")
        cand = {}
        for i, m in par[v].items():
            own = m.get(text[i], (0, "", ""))
            # 同一处别书写法五花八门的（年号、人名变换的套话）不是校勘证据
            if text[i] == "□" or len(m) > 6:
                continue
            for c, (n, same, t) in m.items():
                if not F.variant(c, text[i]) and (n or same):
                    cand[i, c] = [n, own[0], same, own[1], t]
        if a.quick:
            cand = {(i, c): e for (i, c), e in cand.items() if e[0] + 2 * bool(e[2]) > e[1] + 2 * bool(e[3])}
        ex = collections.defaultdict(list)
        for i, c in cand:
            ex[i].append(c)
        cord = files[v].with_name(f"{v}.cord.json")
        look = suggest(files[v], cord, a.img, F.f) if cord.exists() and not a.quick else {}
        for i, c in enumerate(seq):
            ex[i] += [x for x in look.get(c["u"], ()) if not F.variant(x, c["c"]) and F.f(x) not in map(F.f, ex[i])]
        hit = {}
        for i, c, _ in () if a.quick else S.sweep(text, F.near, ex):
            if text[i] != "□" and is_han(c) and not F.variant(c, text[i]):
                c = next((x for x in ex.get(i, ()) if F.f(x) == F.f(c)), c)
                hit[i, c] = cand.get((i, c))
        if not a.quick:
            cand = hit
        at = collections.defaultdict(list)
        for (i, c), e in cand.items():
            own = par[v].get(i, {}).get(text[i], (0, "", ""))
            at[i].append((c, e or [0, own[0], "", own[1], ""]))
        ks = list(at)
        sc = S.score([(text[max(0, i - W):i], text[i + 1:i + 1 + W], [text[i], *(c for c, _ in at[i])]) for i in ks])
        new = []
        for i, s in zip(ks, sc):
            for (c, e), x in zip(at[i], s[1:]):
                if x is not None and s[0] is not None and x - s[0] >= 1.5:
                    new.append({"书": book, "书名": title, "册": int(v), "u": seq[i]["u"], "格": seq[i].get("a", ""), "现字": text[i], "疑作": c, "分差": round(x - s[0], 2),
                                "别书作疑字": e[0], "别书同现字": e[1], "别本作疑字": e[2], "别本同现字": e[3], "形近": int(F.is_near(text[i], c)), "出处": e[4],
                                "上下文": text[max(0, i - 10):i] + "【" + text[i] + "】" + text[i + 1:i + 11]})
        vols_ = {int(x): (p, p.with_name(f"{x}.cord.json")) for x, p in every.items()}
        sim = compare([(r["册"], r["u"], r["现字"], r["疑作"]) for r in new], int(v), vols_, a.img, F.f)
        best = {}
        for r, (x, y) in zip(new, sim):
            r["像现字"], r["像疑字"] = ("" if z is None else round(z, 3) for z in (x, y))
            r["档"] = tier(r)
            key = "甲乙".find(r["档"] or "x") % 3, -r["分差"]
            if r["u"] not in best or key < best[r["u"]][0]:
                best[r["u"]] = key, r
        rows += new if a.all else [r for _, r in best.values() if r["档"]]
        print(book, v, len(text), "字", dict(sorted(collections.Counter(r["档"] for r in rows if r["册"] == int(v)).items())), flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("book")
    ap.add_argument("vols", nargs="*", type=int)
    for x in ("out", "work", "siku", "cv", "img"):
        ap.add_argument("--" + x, type=Path, required=True)
    ap.add_argument("--root", type=Path, default=HERE.parents[1])
    ap.add_argument("--quick", action="store_true", help="只看别处同文多作他字的格，不整册扫；一部书几分钟")
    ap.add_argument("--all", action="store_true", help="不够档的也写出来")
    a = ap.parse_args()
    t = time.time()
    fold = read_fold(a.work)
    title = dict(x.split("\t")[:2] for x in (HERE / "books.tsv").read_text().splitlines()).get(a.book)
    if not title:
        sys.exit(f"{a.book} 没登记：先写进 books.tsv 再重跑 corpus.py")
    rows = scan(a, a.book, title, set(a.vols), Siku(a.siku, fold), Forms(a.cv, fold))
    rows.sort(key=lambda r: ({"甲": 0, "乙": 1}.get(r["档"], 2), -r["分差"]))
    pairs = collections.Counter((r["现字"], r["疑作"]) for r in rows if r["档"])
    for r in rows:
        r["同对"] = pairs[r["现字"], r["疑作"]]
    with a.out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, COLS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(title, len(rows), "处", dict(sorted(collections.Counter(r["档"] for r in rows).items())), round(time.time() - t), "秒")


if __name__ == "__main__":
    main()
