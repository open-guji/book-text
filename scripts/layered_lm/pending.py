#!/usr/bin/env python3
"""把中心库的待审清单接到 score.py：取清单、补识别稿、分档排序。只读，不写中心库、不放行。

  python3 pending.py list  清单.tsv                    # 从中心库取开着的待审格（要 GUJI_DATA_TOKEN_READ）
  python3 pending.py draft <产物包根> <书> <册>… --root <临时工作树>   # 还没进本仓的册，用识别稿顶上，可省
  python3 corpus.py /tmp/llm --root …;  python3 score.py 清单.tsv 打分.tsv --work /tmp/llm --root …
  python3 pending.py rank  打分.tsv 排序.tsv

draft 会往 --root 里写 char.json，只能指向临时工作树，不要提交。产物包用 `guji products pack fetch <册> --steps char_decide --to <包根>` 取。
只收“候选里至少有同一字组两个字”的格：上下文只会在组内选字，别的格判不了。
"""
import argparse, collections, csv, json, os, time, urllib.request
from pathlib import Path

from corpus import HERE, book_dir
from model import groups

API = "https://data.open-guji.com/v1/sql"
# 候选里的异写／简体按组内正写比；於、乾、幹不是干／于的异写，不收
ALIAS = {**dict(zip("宫畵𫝊问扬书画杨闻陈乌鸟间", "宮畫傳問揚書畫楊聞陳烏鳥間")), "\uef6e": "揚", "\ue3d0": "兔"}  # 后两个是整理本的私用码，已定的归字
# 书文按刻形记字，这几组上下文说了不算（刺史刻作剌史也录剌）
SHAPE = {"官宮", "刺剌", "大太", "侯候", "陳陣"}
# 混用字组只按文意、不看字形（2026-12-23 用户定；登记表在 open-guji-cv config/near_groups/wenyi.json）；全唐文的日曰仍先看字形
MEANING = {"己已巳", "日曰", "干千于", "天夭", "戊戌戍"}
TIERS = {
    1: "1 反对：上下文与整理本同字，都不同于机器首选",
    2: "2 反对：上下文与整理本同字，机器首选不可靠",
    3: "3 反对：上下文与整理本不同字（机器可能与整理本相同）",
    4: "4 反对：没有整理本可对，或机器首选不可靠",
    5: "5 不定：上下文把握不到 0.9",
    6: "6 只能看图：官宮刺剌大太侯候陳陣，或整理本字、机器首选在字组外",
    7: "7 支持：上下文与机器首选同字",
    8: "8 没算：书文里找不到这格",
}


def sql(query, *params):
    head = {"Authorization": "Bearer " + os.environ["GUJI_DATA_TOKEN_READ"], "Content-Type": "application/json",
            "x-guji-src": "layered-lm/pending.py", "User-Agent": "guji-layered-lm"}
    body = json.dumps({"query": {"sql": query, "params": params}}).encode()
    d = json.load(urllib.request.urlopen(urllib.request.Request(API, body, head), timeout=90))
    return [dict(zip(d["columns"], x)) for x in d["rows"]]


def live():
    """开着的待审条目，按工作区分页取。"""
    for ws in [r["ws"] for r in sql("select distinct ws from pending_live where state='open'")]:
        at = "", ""
        while True:
            rows = sql("select src_path,item_id,book,vol,cell,u,reason,raw from pending_live where ws=? and state='open' "
                       "and (src_path,item_id)>(?,?) order by src_path,item_id limit 1000", ws, *at)
            yield from rows
            time.sleep(0.6)
            if len(rows) < 1000:
                break
            at = rows[-1]["src_path"], rows[-1]["item_id"]


def norm(c):
    return ALIAS.get(c, c)


def choose(doc, of):
    """（字组, 机器首选, 首选来源, 整理本字）；候选里凑不出同组两个字的，字组为 None。"""
    top = [x["c"] for x in doc.get("lib_top") or []]
    cands = (doc.get("cands") or {}).get("list", [])
    src = lambda x: x["src"] if isinstance(x.get("src"), dict) else {}
    ref = doc.get("refc") or next((x["c"] for x in cands if src(x).get("ref")), "")
    seen = dict.fromkeys(norm(c) for c in [*top[:3], ref, *[x["c"] for x in cands[:4]]] if c)
    n = collections.Counter(of[c] for c in seen if c in of)
    two = [g for g in n if n[g] > 1]
    if top:
        pick, how = top[0], "字形库首位"
    else:  # 没有字形库结果时取字形分最高的候选，不可靠
        pick, how = max(((max(src(x).get("a") or 0, src(x).get("c") or 0), -i, x["c"]) for i, x in enumerate(cands)), default=(0, 0, ""))[2], "候选里字形最像"
    g = next((of[c] for c in (norm(pick), norm(ref)) if of.get(c) in two), None) or (max(two, key=n.get) if two else None)
    return g, pick, how, ref


def tier(r, of):
    if not r.get("上下文选"):
        return 8
    g = of[r["字组"]]
    ref, sure, inside = norm(r["整理本字"]), r["首选来源"] == "字形库首位", r["机器首选"] in g
    if ref and ref not in g or sure and not inside:  # 正确字可能不在比较范围内，上下文怎么选都不算数
        return 6
    if r["建议"] == "不定":
        return 5
    if r["建议"] == "支持":
        return 7
    if g in SHAPE:
        return 6
    if ref == r["上下文选"]:
        return 1 if sure else 2
    if not inside:
        return 6
    return 3 if sure and r["整理本字"] else 4


def rule(r, g):
    if g in SHAPE:
        return "按刻形"
    if g in MEANING and not (g == "日曰" and r["书"] == "995ejelvk0") and "于" not in (norm(r["机器首选"]), r["上下文选"]):
        return "只按文意"
    return "文意加字形"


def save(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols, delimiter="\t", restval="", extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def cmd_list(a, of):
    rows, n = [], 0
    for r in live():
        n += 1
        doc = json.loads(r["raw"]).get("doc") or {}
        g, pick, how, ref = choose(doc, of)
        if g:
            rows.append({"书": r["book"], "册": r["vol"], "u": -10**9 if r["u"] is None else r["u"], "机器首选": norm(pick), "字组": g[0], "格": r["cell"],
                         "条目": r["item_id"], "待审原因": r["reason"] or "", "首选原字": pick, "首选来源": how, "整理本字": ref, "备注": " ".join(str(doc.get("note") or "").split())[:120]})
    save(a.out, list(rows[0]), rows)
    print(f"开着 {n} 格，本工具能判的 {len(rows)} 格")


def cmd_draft(a, of):
    ids = {(int(r["vol"]), r["cell"]): r["u"] for r in live() if r["book"] == a.book and r["u"] is not None}
    for vol in a.vols:
        cells, run = [], []
        for f in sorted((a.packs / vol / "char_decide").glob("p*.json")):
            for col in json.loads(f.read_text())["char_decide"]["columns"]:
                for c in [*sorted(col["chars"], key=lambda c: (c["slot"], c["sub"] or "")), None]:
                    if c and c["sub"]:
                        run.append(c)
                        continue
                    cells += sorted(run, key=lambda c: (c["sub"], c["slot"]))  # 一段夹注先右行后左行
                    run = []
                    cells += [c] if c else []
        out = []
        for i, c in enumerate(cells):
            at = c["id"].split(":", 1)[1]
            ch = c.get("char") or "" if c["admit"] else ""  # 没放行的一律当 □
            out.append({"c": ch if len(ch) == 1 else "□", "u": ids.get((int(vol), at), -i - 1), "a": at})
        dst = book_dir(a.root, a.book) / f"{vol}.char.json"
        if dst.exists():
            raise SystemExit(f"{dst} 已有书文，不覆盖")
        dst.write_text(json.dumps({"pages": [{"columns": [{"cells": out}]}]}, ensure_ascii=False))
        print(vol, len(out), "格")


def cmd_rank(a, of):
    title = dict(x.split("\t")[:2] for x in (HERE / "books.tsv").read_text().splitlines())
    rows = list(csv.DictReader(a.scored.open(encoding="utf-8-sig"), delimiter="\t"))
    for r in rows:
        r["_"] = tier(r, of)
        r["档"], r["书名"] = TIERS[r["_"]], title.get(r["书"], r["书"])
        r["判法"] = rule(r, of[r["字组"]])
        r["_s"] = float(r["机器首选的把握"] or 0) if r["_"] in (5, 7) else -float(r["把握"] or 0)
        r["字组"], r["机器首选"] = of[r["字组"]], r["首选原字"]
        r["u"] = "" if int(r["u"]) == -10**9 else r["u"]
    rows.sort(key=lambda r: (r["_"], r["_s"]))
    for i, r in enumerate(rows, 1):
        r["序"] = i
    save(a.out, "序 档 判法 书名 册 格 上下文选 把握 机器首选 整理本字 上下文 别书用例 字组 首选来源 现字 待审原因 备注 书 u 条目".split(), rows)
    for k, n in sorted(collections.Counter(r["_"] for r in rows).items()):
        print(n, TIERS[k])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("list"); p.add_argument("out", type=Path); p.set_defaults(run=cmd_list)
    p = sub.add_parser("draft"); p.add_argument("packs", type=Path); p.add_argument("book"); p.add_argument("vols", nargs="+")
    p.add_argument("--root", type=Path, required=True); p.set_defaults(run=cmd_draft)
    p = sub.add_parser("rank"); p.add_argument("scored", type=Path); p.add_argument("out", type=Path); p.set_defaults(run=cmd_rank)
    a = ap.parse_args()
    a.run(a, {c: g for g in groups() for c in g})


if __name__ == "__main__":
    main()
