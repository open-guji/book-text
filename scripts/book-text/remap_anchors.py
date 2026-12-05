# -*- coding: utf-8 -*-
"""换图源重编页号后，按格级对照表把标点、实体的锚点改到新格号（GUJI-748，open-guji-cv#632）。

  python3 remap_anchors.py <版本目录> --chapter NNN --cells old_new_cells_volNN.tsv[.gz] [--dry-run] [--report out.tsv]

对照表（cv 出，每册一张）列：旧格 新格 旧字 新字 类别 IoU 说明；格号带册前缀（vol04:3:1:1），类别取
同格／改号／删／新增。<版本目录> 里的 NNN.char.json 须已是新文本。

做法：
1. 同格、改号 → 旧格→新格。
2. 「删」与「新增」配对补救：旧页按多数格定出新页，同行同格、同字的「新增」格当作对上（IoU 低造成的漏配）。
3. 标点：改 anchor，核 pre_char；字下标缓存（char_offset／span）一律删掉，不落盘。
4. 实体：改 start／end，要求新格在读序里连续、长度不变、文字与 text 一致；带 span 的重算，不带的不补。
5. 对不上的（落在删除格、校验字变了、实体被拆开）不改、不删，原样留着并列进报告，交 A33 重标。
   改完用 validate_text_format.py 查 F-OV-02，应只剩报告里那些。

只改锚点和位置，不动 mark、target、source；不改版本号（之后用 bump_original.py 升，换源属整册动作，
标点、实体两线升 minor）。

按 u 挂（2026-11-24，char v0.6 字格永久编号，guji-format 02 §4.10）：
  python3 remap_anchors.py <版本目录> --chapter NNN --by-u [--old-char <旧 char | git:REF>] [--dry-run] [--report out.tsv]
  char 上了 u 的册不再用格级对照表：标点、专名、异体按各自的 u 找到新 char 里的格，格位 key 跟过去；
  u 并掉的顺着 u_retired 的 into 走；u 删掉的给了 --old-char 就挪邻格，否则不动。都进报告，校验字只报不改。
  重切以后新 char 的 u 由 guji-manager 的字格身份账继承（对框 IoU），本脚本只负责把伴生层挂回去。
  char 上了 u 还传 --cells 会被拒（对照表按格号，会和 u 打架）。
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import original_version as OV  # noqa: E402
import cell_uid as CU  # noqa: E402

KEEP = ("同格", "改号")
IOU_MIN = 0.5  # 同格改字放行的 IoU 下限（低于它的同格仍按旧规矩校验）


def _strip(a):
    """vol04:3:1:1 → 3:1:1（book-text 锚点不带册名）。"""
    return a.split(":", 1)[1] if a and a.startswith("vol") else a


def load_cells(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    return rows


def build_map(rows):
    """旧格→新格。返回 (映射, 统计)。"""
    m, dele, add = {}, {}, {}
    for r in rows:
        o, n, kind = _strip(r.get("旧格", "")), _strip(r.get("新格", "")), r.get("类别", "")
        if kind in KEEP and o and n:
            m[o] = n
        elif kind == "删" and o:
            dele[o] = r.get("旧字", "")
        elif kind == "新增" and n:
            add[n] = r.get("新字", "")
    votes = collections.Counter((o.split(":")[0], n.split(":")[0]) for o, n in m.items())
    page = {}
    for (op, np_), _c in votes.most_common():
        page.setdefault(op, np_)
    used = set(m.values())
    rec = 0
    for o, ch in dele.items():
        op, rest = o.split(":", 1)
        cand = f"{page.get(op)}:{rest}"
        if cand in add and add[cand] == ch and cand not in used:
            m[o] = cand
            used.add(cand)
            rec += 1
    return m, {"mapped": len(m), "recovered": rec, "deleted": len(dele) - rec, "added": len(add)}


def same_cells(rows, thr=IOU_MIN):
    """同格（格号不变）且框 IoU≥thr 的旧格集合。只有这些格上的字变才允许放行。"""
    ok = set()
    for r in rows:
        if r.get("类别") != "同格":
            continue
        try:
            iou = float(r.get("IoU") or 0)
        except ValueError:
            iou = 0.0
        if iou >= thr:
            ok.add(_strip(r.get("旧格", "")))
    return ok


def _cellno(a):
    """'页:列:格' → 格序号（去掉 a/b 子格后缀）；解析不了返回 None。"""
    try:
        return int(a.split(":")[-1].rstrip("ab"))
    except (ValueError, AttributeError):
        return None


def _bad_cell(old, new):
    """映射结果格号 ≤0，而旧格号是正的：列首标记被表挪到了非法格（…:-1），不能当成对上。"""
    o, n = _cellno(old), _cellno(new)
    return n is not None and n <= 0 and (o is None or o > 0)


def _reword_kind(slots, i, want, oldch):
    """同格字变后判断是什么变化（i＝该条目末格在新文本里的下标，want＝旧 pre_char 或专名旧文字）。
    'single'：单字替换——条目之外的前后邻字与旧版一致，锚点原位放行；
    int：列内文字整体平移——旧字串在 ±3 格内重现、且前后邻字与旧版一致，返回平移后末格下标，按文字对齐挪；
    None：判断不了（旧版邻字缺、或两种都不像）→ 分流。"""
    L = len(want)
    n = len(slots)

    def nb(st, k):  # 新文本里 st 之前、k 之后的邻字
        return (slots[st - 1][1] if st > 0 else ""), (slots[k + 1][1] if k + 1 < n else "")

    st = i - L + 1
    po = oldch.get(slots[st - 1][0]) if st > 0 else ""
    no = oldch.get(slots[i + 1][0]) if i + 1 < n else ""
    if po is None or no is None:
        return None
    if nb(st, i) == (po, no):
        return "single"
    for d in (1, -1, 2, -2, 3, -3):
        k = i + d
        s2 = k - L + 1
        if s2 < 0 or k >= n:
            continue
        if "".join(c for _a, c in slots[s2:k + 1]) == want and nb(s2, k) == (po, no):
            return k
    return None


def remap_data(chapter, char, punct, entity, rows, refresh=True, iou_min=IOU_MIN):
    """库函数：不读写文件。入参 char／punct／entity 是已读入的 json 对象（会被就地修改，调用方要保原件请先 deepcopy），
    rows 是 load_cells() 的结果。返回 (res, report, moves)：
    res＝计数；report＝分流条目 (层, 条目, 旧锚, 新锚, 内容, "原因码｜说明")，另含 层＝entity-复核 的放行待复核条；
    moves＝实际改动清单 (层, 条目, 旧锚, 新锚, 动作)，动作 ∈ 挪格／同格刷新校验字／平移挪／专名刷新文字。
    punct／entity 传 None 表示该线不处理。分流条目原样不动。"""
    moves = []
    res, report = _remap(chapter, char, punct, entity, rows, refresh, iou_min, moves)
    return res, report, moves


def remap(vdir, chapter, rows, dry_run=False, out=None, refresh=True, iou_min=IOU_MIN):
    """文件版：读 vdir 里的 NNN.char/punct/entity.json，改完写回（dry_run 不写）。返回 (res, report)。"""
    char = OV.load_json(os.path.join(vdir, f"{chapter}.char.json"))
    pf, ef = OV.companion_path(vdir, chapter, "punct"), OV.companion_path(vdir, chapter, "entity")
    punct = OV.load_json(pf) if os.path.isfile(pf) else None
    entity = OV.load_json(ef) if os.path.isfile(ef) else None
    res, report, _moves = remap_data(chapter, char, punct, entity, rows, refresh, iou_min)
    if not dry_run:
        if punct is not None:
            OV.dump_json(pf, punct)
        if entity is not None:
            OV.dump_json(ef, entity)
    print(_summary(chapter, res, report, rows), file=out or sys.stdout)
    return res, report


def remap_by_u(vdir, chapter, dry_run=False, old_char=None, out=None):
    """按 u 把 punct／entity／norm 挂回新 char（文件版）。返回报告 [(层, 序号, 旧锚, 新锚, 说明)]。"""
    char = OV.load_json(os.path.join(vdir, f"{chapter}.char.json"))
    if not CU.has_u(char):
        raise SystemExit(f"{chapter}.char.json 还没上 u，按 u 挂不了（用 --cells 或先迁移）")
    report, writes, moved_total = [], [], 0
    for line in ("punct", "entity", "norm"):
        cf = os.path.join(vdir, f"{chapter}.{line}.json")
        if not os.path.isfile(cf):
            continue
        data = OV.load_json(cf)
        moved, rv = CU.relink(char, line, data, old_char=old_char)
        moved_total += moved
        report += [(line, str(i), str(o or ""), str(n or ""), why) for i, o, n, why in rv]
        report += [(line, "", "", "", f"F-OV-18 {m}") for m, _s in CU.layer_u_problems(char, line, data)]
        if moved or rv:
            writes.append((cf, data))
    if not dry_run:
        for cf, data in writes:
            OV.dump_like(cf, data)
    print(f"{chapter}：按 u 改格位 {moved_total} 条，待看／对不上 {len(report)} 条", file=out or sys.stdout)
    return report


def _remap(chapter, char, punct, entity, rows, refresh, iou_min, moves):
    """refresh=True：同格（IoU≥iou_min）改字时放行——标点刷新 pre_char，专名刷新 text 并记入复核；
    改号、IoU 低的格仍严格校验。原因码：ADD_DEL 删除格／ANCHOR_MISS 其余。"""
    m, st = build_map(rows)
    # 按 u 出的表（说明以「按u」开头或含「并入 u」）：新 char 里的 -1 格是合法格（cv rename-negfix，殿本抬头格），
    # 不当「非法格号」分流；旧格号表（框配对）仍保留 _bad_cell 守卫
    u_olds = {_strip(r.get("旧格", "")) for r in rows
              if r.get("旧格") and ((r.get("说明") or "").startswith("按u") or "并入 u" in (r.get("说明") or ""))}
    same_ok = same_cells(rows, iou_min) if refresh else set()
    # 新格 → 旧字（供平移检验：判断是单字替换还是列内文字整体平移）
    oldch = {_strip(r.get("新格", "")): r.get("旧字", "") for r in rows
             if r.get("新格") and r.get("旧字") and r.get("类别") in KEEP + ("删",)}
    slots = OV.char_slots(char)
    pos = {a: i for i, (a, _c) in enumerate(slots)}
    report = []
    res = {"punct": [0, 0], "entity": [0, 0]}
    if punct is not None:
        data = punct
        for i, p in enumerate(data.get("punctuations") or []):
            p.pop("char_offset", None)      # 字下标缓存不落盘（guji-format 00 §4.2；2026-11-25 全库已删）
            a = p.get("anchor")
            if not a:
                continue
            n = m.get(a)
            why = None
            _refreshed = _shifted = False
            if n is None:
                why = "旧格无对应（删除格）"
            elif n not in pos:
                why = f"新格 {n} 不在新文本里"
            elif _bad_cell(a, n) and a not in u_olds:
                why = f"映射到非法格号 {n}（旧 {a}）"
            elif "pre_char" in p and slots[pos[n]][1] != p["pre_char"]:
                if a in same_ok and n == a:
                    kind = _reword_kind(slots, pos[n], p["pre_char"], oldch)
                    if kind == "single":
                        p["pre_char"] = slots[pos[n]][1]  # 单字替换：锚点不动，只刷新校验字
                        res["refreshed"] = res.get("refreshed", 0) + 1
                        _refreshed = True
                    elif isinstance(kind, int):  # 列内文字整体平移：按文字对齐挪到相邻格
                        n = slots[kind][0]
                        res["shifted"] = res.get("shifted", 0) + 1
                        _shifted = True
                    else:
                        why = f"校验字变了（非单字替换，也找不到平移位置）：{p['pre_char']}→{slots[pos[n]][1]}"
                else:
                    why = f"校验字变了：{p['pre_char']}→{slots[pos[n]][1]}"
            if why:
                res["punct"][1] += 1
                code = "ADD_DEL" if "删除格" in why else "ANCHOR_MISS"
                report.append(("punct", f"#{i}", a, n or "", repr(p.get("mark", ""))[1:-1], f"{code}｜{why}"))
                continue
            if n != a or _refreshed:
                moves.append(("punct", f"#{i}", a, n, "平移挪" if _shifted else ("挪格" if n != a else "同格刷新校验字")))
            p["anchor"] = n
            res["punct"][0] += 1
    if entity is not None:
        data = entity
        for x in data.get("entities") or []:
            x.pop("span", None)             # 字下标缓存不落盘
            anc = x.get("anchor") or {}
            s, t = anc.get("start"), anc.get("end")
            if not s or not t:
                continue
            ns, nt = m.get(s), m.get(t)
            why = None
            if ns is None or nt is None:
                why = "首尾格无对应（删除格）"
            elif ns not in pos or nt not in pos:
                why = "新格不在新文本里"
            elif (_bad_cell(s, ns) and s not in u_olds) or (_bad_cell(t, nt) and t not in u_olds):
                why = f"映射到非法格号 {ns}～{nt}（旧 {s}～{t}）"
            else:
                i, j = pos[ns], pos[nt]
                seg = "".join(c for _a, c in slots[i:j + 1])
                if j < i or j - i + 1 != len(x.get("text", "")):
                    why = f"新格不连续或长度变了（{seg[:20]}）"
                elif seg != x.get("text"):
                    kind = (_reword_kind(slots, j, x.get("text"), oldch)
                            if refresh and ns == s and nt == t and s in same_ok and t in same_ok else None)
                    if kind == "single":
                        # 同格单字改字落在专名 span 内：放行，刷新 text，但必须进复核单
                        report.append(("entity-复核", x.get("id", ""), f"{s}～{t}", f"{ns}～{nt}", x.get("text", ""),
                                       f"SPAN_REWORD｜同格改字已放行，文字 {x.get('text')}→{seg}，请复核专名是否仍成立"))
                        x["text"] = seg
                        moves.append(("entity", x.get("id", ""), f"{s}～{t}", f"{ns}～{nt}", "专名刷新文字"))
                    else:
                        why = f"文字变了：{x.get('text')}→{seg}"
            if why:
                res["entity"][1] += 1
                code = "ADD_DEL" if "删除格" in why else "ANCHOR_MISS"
                report.append(("entity", x.get("id", ""), f"{s}～{t}", f"{ns or ''}～{nt or ''}", x.get("text", ""), f"{code}｜{why}"))
                continue
            if (ns, nt) != (s, t):
                moves.append(("entity", x.get("id", ""), f"{s}～{t}", f"{ns}～{nt}", "挪格"))
            x["anchor"] = {"start": ns, "end": nt}
            res["entity"][0] += 1
    return res, report


def _summary(chapter, res, report, rows):
    st = build_map(rows)[1]
    return (f"{chapter}：对照表 对上 {st['mapped']} 格（其中删／新增配对补回 {st['recovered']}），删 {st['deleted']}、新增 {st['added']}；"
          f"标点 改 {res['punct'][0]}（其中同格改字刷新校验字 {res.get('refreshed', 0)}）、留待重标 {res['punct'][1]}；"
          f"实体 改 {res['entity'][0]}、留待重标 {res['entity'][1]}、同格改字放行待复核 {sum(1 for r in report if r[0] == 'entity-复核')}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("vdir")
    ap.add_argument("--chapter", required=True)
    ap.add_argument("--cells", "--cell-map", dest="cells", help="格级对照表 tsv（可 .gz）；没上 u 的册用")
    ap.add_argument("--by-u", action="store_true", help="char 上了 u：按 u 挂，不用对照表")
    ap.add_argument("--old-char", help="--by-u 时：改前的 char（路径或 git:REF），用来把删掉的 u 上的标记挪邻格")
    ap.add_argument("--strict", action="store_true", help="不放行同格改字（校验字／文字变一律留待重标，旧行为）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", help="留待重标的条目写到这个 tsv")
    a = ap.parse_args(argv)
    if a.by_u:
        old = None
        if a.old_char:
            from punct_redo import load_old_char
            old = load_old_char(a.old_char, a.vdir, a.chapter)
        report = remap_by_u(a.vdir, a.chapter, a.dry_run, old)
        head = "层\t条目\t旧锚点\t新锚点\t说明\n"
    else:
        if not a.cells:
            ap.error("没上 u 的册要给 --cells；上了 u 的用 --by-u")
        if CU.has_u(OV.load_json(os.path.join(a.vdir, f"{a.chapter}.char.json"))):
            ap.error(f"{a.chapter}.char.json 已上 u：用 --by-u（对照表按格号，会和 u 打架）")
        _res, report = remap(a.vdir, a.chapter, load_cells(a.cells), a.dry_run, refresh=not a.strict)
        head = "层\t条目\t旧锚点\t新锚点\t内容\t原因\n"
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(head)
            for r in report:
                f.write("\t".join(r) + "\n")
    else:
        for r in report[:30]:
            print("  " + "\t".join(r))
        if len(report) > 30:
            print(f"  ……共 {len(report)} 条，用 --report 导出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
