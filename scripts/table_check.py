# -*- coding: utf-8 -*-
"""表格（guji-format 12，char v0.9／cord v0.5／punct v0.5）的公用库：F-OV-22 校验，和「印本位置 → 整表 → 现代行列」的换算。

`Bad` 到 `check_cord` 原样抄自 guji-format `scripts/check-tables.py`（那边是参考实现，改规则先改那边、再同步过来）；
后面几个函数是本仓加的。只放纯函数，不读写文件。
"""
from __future__ import annotations

CHAR_V09 = "https://open-guji.org/schema/char/v0.9.json"
CORD_V05 = "https://open-guji.org/schema/cord/v0.5.json"
PUNCT_V05 = "https://open-guji.org/schema/punct/v0.5.json"


class Bad(ValueError):
    pass


def col_id(tab, pos):
    """表格短行的列号：第一位是页内第几块，后面每两位依次是表格行、表格列、行。"""
    return tab * 1000000 + pos[0] * 10000 + pos[1] * 100 + pos[2]


def printed(pg):
    """一页 → {tab: {"size", "todo", "cells": {(表格行, 表格列): {"span": (行, 列), "lines": [短行…]}}}}，合并格只留右上角。"""
    out, p = {}, pg["page"]
    for t in pg.get("tables", []):
        if t["tab"] in out:
            raise Bad(f"p{p}: 第 {t['tab']} 块表重复")
        ns, nt = t["size"]
        cells, taken = {}, {}
        for m in t.get("merge", []):
            (s, k), (a, b) = m["at"], m["span"]
            if s + a - 1 > ns or k + b - 1 > nt:
                raise Bad(f"p{p}: 合并格 {m['at']} 超出 {ns}×{nt}")
            for x in range(s, s + a):
                for y in range(k, k + b):
                    if (x, y) in taken:
                        raise Bad(f"p{p}: 单元格 {(x, y)} 被两个合并格占用")
                    taken[x, y] = (s, k)
            cells[s, k] = {"span": (a, b), "lines": []}
        for x in range(1, ns + 1):
            for y in range(1, nt + 1):
                if (x, y) not in taken:
                    cells[x, y] = {"span": (1, 1), "lines": []}
        out[t["tab"]] = {"size": (ns, nt), "todo": t.get("todo", False), "cells": cells}
    for c in pg["columns"]:
        if c.get("kind") != "table":
            continue
        where = f"p{p} 列 {c['col']}"
        if c["tab"] not in out:
            raise Bad(f"{where}: 本页没有第 {c['tab']} 块表")
        if c["col"] != col_id(c["tab"], c["pos"]):
            raise Bad(f"{where}: 列号与 pos {c['pos']} 对不上，应为 {col_id(c['tab'], c['pos'])}")
        at = tuple(c["pos"][:2])
        if at not in out[c["tab"]]["cells"]:
            raise Bad(f"{where}: {at} 超出表格，或落在合并格里面（应写右上角）")
        out[c["tab"]]["cells"][at]["lines"].append(c)
        for x in c["cells"]:
            if x["a"].split(":")[:2] != [str(p), str(c["col"])]:
                raise Bad(f"{where}: 格位 {x['a']} 不属于这一短行")
    for tab, t in out.items():
        for at, c in t["cells"].items():
            n = [x["pos"][2] for x in c["lines"]]
            if sorted(n) != list(range(1, len(n) + 1)):
                raise Bad(f"p{p} 第 {tab} 块 {at}: 格内行号应从 1 起连续（空行写 cells: []），现为 {n}")
            if n and not max(c["lines"], key=lambda x: x["pos"][2])["cells"]:
                raise Bad(f"p{p} 第 {tab} 块 {at}: 最左一行是空行，不用记")
    return out


def tabs(char):
    """从格内空行推出制表符（12 §五）：→ (标点条目, [拿不准的格])。
    同一竖栏里，至少两格在空行之后从同一行号起头，那个行号就是一个制表位；到第 k 个制表位要 k 个制表符。"""
    out, odd = [], []
    for pg in char["pages"]:
        for tab, t in printed(pg).items():
            runs = {}                              # 竖栏 → [(空行后起头的行号, 格, 短行序号, 按行号排的短行)]
            for (s, k), c in t["cells"].items():
                ls = sorted(c["lines"], key=lambda x: x["pos"][2])
                for i, x in enumerate(ls):
                    if i and x["cells"] and not ls[i - 1]["cells"]:
                        runs.setdefault(s, []).append((x["pos"][2], (s, k), i, ls))
            for s, rs in runs.items():
                n = [r[0] for r in rs]
                stops = sorted({x for x in n if n.count(x) > 1})
                done = {}
                for start, at, i, ls in sorted(rs, key=lambda r: (r[1], r[0])):
                    if start not in stops:
                        odd.append((pg["page"], tab, at))
                        continue
                    need = stops.index(start) + 1 - done.get(at, 0)
                    done[at] = stops.index(start) + 1
                    prev = [y for y in ls[:i] if y["cells"]]
                    x = prev[-1]["cells"][-1] if prev else ls[i]["cells"][0]
                    out.append({"mark": "\t" * need, "kind": "tab", "pos": "after" if prev else "before", "anchor": x["a"], "u": x["u"], "pre_char": x["c"]})
    return out, odd


def resolve(char):
    """→ {id: {"grid": {(S, T): 单元格}, "size": (S 数, T 数)}}。S、T 是整表的表格行、表格列。
    单元格：span、segs（{段: [字格…]}，字格带 page）、from（[(页, 块, 表格行, 表格列)…]）、todo。"""
    pages = {pg["page"]: printed(pg) for pg in char["pages"]}
    out, used = {}, {}
    for tb in char.get("tables", []):
        tid = tb["id"]
        if tid in out:
            raise Bad(f"表 {tid} 重复")
        grid, last = {}, 0
        whole = {}
        for m in tb.get("merge", []):
            (s, k), (a, b) = m["at"], m["span"]
            for x in range(s, s + a):
                for y in range(k, k + b):
                    if (x, y) in whole:
                        raise Bad(f"{tid}: 整表位置 {(x, y)} 被两个 merge 占用")
                    whole[x, y] = (s, k)

        def put(key, extent, src, chars, todo):
            for e in list(extent):
                if e in whole:
                    key = whole[e]
            g = grid.setdefault(key, {"extent": set(), "from": [], "segs": {}, "todo": False})
            g["extent"] |= extent
            g["from"].append(src)
            g["todo"] |= todo
            for seg, x in chars:
                g["segs"].setdefault(seg, []).append(x)

        for i, part in enumerate(tb["parts"]):
            p, tab = part["page"], part.get("tab", 1)
            where = f"{tid} 第 {i + 1} 块（p{p}:{tab}）"
            if p not in pages or tab not in pages[p]:
                raise Bad(f"{where}: char 里没有这块表")
            if (p, tab) in used:
                raise Bad(f"{where}: 已经属于 {used[p, tab]}")
            used[p, tab] = tid
            frag = pages[p][tab]
            ns, nt = frag["size"]
            hs = part.get("head_seg")
            if part.get("join") and i == 0 and "prev" not in tb:
                raise Bad(f"{where}: 第一块不能 join（跨册的要写 prev）")
            first = max(last, 1) if part.get("join") else last + 1
            if hs:
                first += 1                       # 抽出来的表头占前一个表格行
            strips = part.get("strips") or list(range(first, first + ns))
            tiers = part.get("tiers") or list(range(1, nt + 1))
            for name, arr, n in (("strips", strips, ns), ("tiers", tiers, nt)):
                if len(arr) != n:
                    raise Bad(f"{where}: {name} 有 {len(arr)} 项，这块表印了 {n}")
                nz = [x for x in arr if x]
                if nz != sorted(nz):
                    raise Bad(f"{where}: {name} 须不减")
            if hs and strips[0] < 2:
                raise Bad(f"{where}: head_seg 前面没有位置放表头")
            last = max([last] + strips)
            for (s, k), c in frag["cells"].items():
                ext = {(S, T) for S in strips[s - 1:s - 1 + c["span"][0]] for T in tiers[k - 1:k - 1 + c["span"][1]] if S and T}
                if not ext:
                    continue
                key = min(ext)
                chars = [(x.get("seg", 1), {**x, "page": p}) for ln in c["lines"] for x in ln["cells"]]
                src = (p, tab, s, k)
                if hs and s == 1:
                    put((key[0] - 1, key[1]), {(S - 1, T) for S, T in ext if S == key[0]}, src, [x for x in chars if x[0] == hs], frag["todo"])
                    chars = [x for x in chars if x[0] != hs]
                put(key, ext, src, chars, frag["todo"])
        seen = {}
        for key, g in grid.items():              # 拼起来须是以 key 为角的实心矩形，互不重叠
            ss, ts = zip(*g["extent"])
            g["span"] = (max(ss) - min(ss) + 1, max(ts) - min(ts) + 1)
            if key != (min(ss), min(ts)) or len(g["extent"]) != g["span"][0] * g["span"][1]:
                raise Bad(f"{tid} {key}: 拼起来不是矩形 {sorted(g.pop('extent'))}")
            for e in g.pop("extent"):
                if e in seen:
                    raise Bad(f"{tid}: 整表位置 {e} 同时属于 {seen[e]} 和 {key}")
                seen[e] = key
        for m in tb.get("merge", []):
            if tuple(m["at"]) not in grid or grid[tuple(m["at"])]["span"] != tuple(m["span"]):
                raise Bad(f"{tid}: merge {m} 有一部分没有印")
        out[tid] = {"grid": grid, "size": (max(s for s, _ in seen), max(t for _, t in seen))}
    return out


def modern(tb, res):
    """整表 → 现代排法：{"rows", "cols", "cells": {(行, 列): {rowspan, colspan, th, segs, from, todo}}, "missing"}。
    row=strip（缺省）：表格行→现代的行，表格列→现代的列；row=tier 对调。missing 是没有印的位置（不是空格）。"""
    flip = tb.get("row", "strip") == "tier"
    h = tb.get("head", {})
    S, T = res["size"]
    f = (lambda s, t: (t, s)) if flip else (lambda s, t: (s, t))
    cells, cover = {}, set()
    for (s, t), g in res["grid"].items():
        rs, cs = f(*g["span"])
        r, c = f(s, t)
        cells[r, c] = {"rowspan": rs, "colspan": cs, "th": s <= h.get("strips", 0) or t <= h.get("tiers", 0),
                       "segs": [g["segs"][k] for k in sorted(g["segs"])], "from": g["from"], "todo": g["todo"]}
        cover |= {(r + i, c + j) for i in range(rs) for j in range(cs)}
    rows, cols = f(S, T)
    miss = [(r, c) for r in range(1, rows + 1) for c in range(1, cols + 1) if (r, c) not in cover]
    return {"rows": rows, "cols": cols, "cells": cells, "missing": miss}


def check_cord(char, cord):
    q = {pg["page"]: pg for pg in cord["pages"]}
    for pg in char["pages"]:
        c = q.get(pg["page"])
        if not c:
            continue
        pr, have = printed(pg), {t["tab"]: t for t in c.get("tables", [])}
        if have and set(have) != set(pr):
            raise Bad(f"p{pg['page']}: cord 与 char 的表格块对不上")
        for tab, t in have.items():
            at = [tuple(x["at"]) for x in t["cells"]]
            if set(at) != set(pr[tab]["cells"]) or len(set(at)) != len(at):
                raise Bad(f"p{pg['page']} 第 {tab} 块: cord 的单元格与 char 对不上")
        extra = {x["a"] for x in c["cells"]} - {x["a"] for k in pg["columns"] for x in k["cells"]}
        if extra:
            raise Bad(f"p{pg['page']}: cord 有 char 没有的格 {sorted(extra)[:3]}")


def is_table(column):
    return isinstance(column, dict) and column.get("kind") == "table"


def has_table(char):
    return bool((char or {}).get("tables")) or any(
        pg.get("tables") or any(is_table(c) for c in pg.get("columns") or []) for pg in (char or {}).get("pages") or [])


def cell_of(char):
    """{格位 key: (页, 块, 表格行, 表格列)}，只收表格里的字；一格就是一个句块（12 §十）。"""
    return {x["a"]: (pg["page"], c["tab"], *c["pos"][:2]) for pg in char.get("pages") or []
            for c in pg.get("columns") or [] if is_table(c) for x in c.get("cells") or []}


def table_problems(char, cord=None, punct=None):
    """F-OV-22：表格的结构、整表接法、单元格框、制表符，返回 [(说明, 子类)]。没有表格的章返回空（但不许有制表符）。
    制表符按格内空行现算（`tabs`）：该有的必须有；多出来的只许在「整栏只有一格这样」、算法拿不准的格里（人工加的）。"""
    out = []
    marks = [p for p in (punct or {}).get("punctuations") or [] if isinstance(p, dict) and p.get("kind") == "tab"]
    where = cell_of(char) if has_table(char) else {}
    for p in marks:
        if p.get("anchor") not in where:
            out.append((f"制表符锚在 {p.get('anchor')}，不是表格里的字", f"tab:{p.get('anchor')}:where"))
    if marks and punct.get("$schema") != PUNCT_V05:
        out.append((f"用了制表符，punct 的 $schema 应为 {PUNCT_V05}，现为 {punct.get('$schema')!r}", "punct_schema"))
    if not has_table(char):
        if any(pg.get("tables") for pg in (cord or {}).get("pages") or []):
            out.append(("cord 有表格框，char 里没有表格", "cord_only"))
        return out
    if char.get("$schema") != CHAR_V09:
        out.append((f"有表格，char 的 $schema 应为 {CHAR_V09}，现为 {char.get('$schema')!r}", "char_schema"))
    try:
        resolve(char)
        if cord is not None:
            check_cord(char, cord)
        want, odd = tabs(char)
    except (Bad, KeyError, TypeError, ValueError, IndexError) as e:
        out.append((str(e) if isinstance(e, Bad) else f"表格结构读不出来：{type(e).__name__} {e}", "structure"))
        return out
    if cord is not None:
        if any(pg.get("tables") for pg in cord.get("pages") or []) and cord.get("$schema") != CORD_V05:
            out.append((f"cord 有表格框，$schema 应为 {CORD_V05}，现为 {cord.get('$schema')!r}", "cord_schema"))
        have = {pg["page"] for pg in cord.get("pages") or [] if pg.get("tables")}
        miss = [pg["page"] for pg in char["pages"] if pg.get("tables") and pg["page"] not in have]
        if miss:
            out.append((f"第 {miss} 页有表格，cord 里没有单元格框（pages[].tables）", "cord_cells"))
    if punct is not None:
        key = lambda ps: {(x.get("u"), x.get("pos") or "after"): x.get("mark") for x in ps}      # noqa: E731
        got, need = key(marks), key(want)
        at = {x["u"]: (x["mark"], x["anchor"]) for x in want}
        free = set(odd)
        for k, m in need.items():
            if got.get(k) != m:
                out.append((f"{at[k[0]][1]} 应有 {len(m)} 个制表符（格内空行对齐），现为 {len(got.get(k) or '')} 个", f"tab:{at[k[0]][1]}"))
        for p in marks:
            w = where.get(p.get("anchor"))
            if (p.get("u"), p.get("pos") or "after") not in need and w and w[:2] + (w[2:],) not in free:
                out.append((f"{p['anchor']} 的制表符对不上格内空行（多出来的）", f"tab:{p['anchor']}:extra"))
    return out
