#!/usr/bin/env python3
"""把全仓文本整理成计数用的清单。

用法: python3 corpus.py <工作目录> [--root <book-text 根>]
产出（都在工作目录，不进仓）:
  docs.tsv  目录 书名(折简) 类目 自整理 来源 0
  fold.tsv  归一表：码位 → 归一后的码位（只用来比上下文，不改候选字）
  orig/<书>/<册>.md  自整理本由 char.json＋punct.json 拼成的纯文本
需要 opencc-python-reimplemented。新的自整理书先在 books.tsv 登记书名和类目。
"""
import argparse, collections, json, os, re, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent


def is_han(ch):
    """与 count.cpp 的 han() 必须一致：位置只数这些字。"""
    c = ord(ch)
    return 0x3400 <= c < 0xA000 or 0xF900 <= c < 0xFB00 or 0x20000 <= c < 0x30000 or c == 0x25A1


def cells(char_path):
    """一册的字格，按读序；跳过多字格。"""
    for page in json.loads(Path(char_path).read_text())["pages"]:
        for col in page.get("columns", []):
            for cell in col.get("cells", []):
                if len(cell.get("c", "")) == 1:
                    yield cell


def book_dir(root, book):
    return Path(root) / "Book" / book[-3] / book[-2] / book[-1] / book / "default"


def write_original(src, out):
    """返回这本书 norm.json 里的（原字, 归一字）计数。"""
    norm = collections.Counter()
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.glob("*.char.json")):
        stem = f.name[: -len(".char.json")]
        marks = {}
        p = src / f"{stem}.punct.json"
        if p.exists():
            for x in json.loads(p.read_text())["punctuations"]:
                if x.get("kind") != "heading" and x.get("pos") == "after" and x["mark"].strip():
                    marks[x.get("u")] = x["mark"]
        n = src / f"{stem}.norm.json"
        if n.exists():
            for x in json.loads(n.read_text()).get("items", []):
                a = x.get("c") or x.get("from") or x.get("char")
                z = x.get("norm") or x.get("to") or x.get("n")
                if a and z and len(a) == 1 and len(z) == 1:
                    norm[a, z] += 1
        (out / f"{stem}.md").write_text("".join(c["c"] + marks.get(c.get("u"), "") for c in cells(f)))
    return norm


def fold_table(norm):
    from opencc import OpenCC
    t2s = OpenCC("t2s")
    best = {}
    for (a, z), k in norm.items():
        if a != z and k > best.get(a, ("", 0))[1]:
            best[a] = (z, k)
    tab = {}
    for lo, hi in ((0x3400, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x2EBE0)):
        for cp in range(lo, hi):
            c = chr(cp)
            x = best[c][0] if c in best else c
            k = unicodedata.normalize("NFKC", x)
            x = k if len(k) == 1 else c
            y = t2s.convert(x)
            y = y if len(y) == 1 else x
            if y != c:
                tab[c] = y
    return tab


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work", type=Path)
    ap.add_argument("--root", type=Path, default=HERE.parents[1])
    a = ap.parse_args()
    root, work = a.root.resolve(), a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)

    own, norm = [], collections.Counter()
    for line in (HERE / "books.tsv").read_text().splitlines():
        book, title, cls = line.split("\t")
        src = book_dir(root, book)
        if not src.is_dir():
            print("仓里没有，跳过:", book, title)
            continue
        norm += write_original(src, work / "orig" / book)
        own.append((work / "orig" / book, title, cls))
    tab = fold_table(norm)
    (work / "fold.tsv").write_text("".join(f"{ord(k)}\t{ord(v)}\n" for k, v in tab.items()))

    def short(t):
        t = re.sub(r"[（(《〈【].*?[)）》〉】]", "", t or "")
        return "".join(tab.get(c, c) for c in re.sub(r"[\s·・、，]", "", t)) or "x"

    rows = [[str(d), short(t), c, "1", "original", "0"] for d, t, c in own]
    for top in ("Book", "Work"):
        for d, dirs, files in os.walk(root / top):
            if "manifest.json" not in files:
                continue
            dirs[:] = []
            for v in json.loads(Path(d, "manifest.json").read_text()).get("versions", []):
                vd = Path(d, v["key"])
                if v.get("kind") == "self_collated" or not vd.is_dir() or sum(f.stat().st_size for f in vd.glob("*.md")) < 500:
                    continue
                ix = json.loads((vd / "index.json").read_text())
                head = json.dumps({k: x for k, x in ix.items() if k != "chapters"}, ensure_ascii=False)
                m = re.search(r"KR\d[a-z]", head)
                s = ix["source"] if isinstance(ix.get("source"), dict) else {}
                rows.append([str(vd), short(ix.get("version_label") or s.get("page_title")), m[0] if m else "-", "0", v.get("source") or "-", "0"])
    known = {}
    for r in rows:
        if r[2] != "-":
            known.setdefault(r[1], r[2])
    for r in rows:
        if r[2] == "-":
            r[2] = known.get(r[1], "-")
    (work / "docs.tsv").write_text("".join("\t".join(r) + "\n" for r in rows))
    print(f"文本 {len(rows)} 份，其中自整理 {len(own)} 部；归一字 {len(tab)} 个")


if __name__ == "__main__":
    main()
