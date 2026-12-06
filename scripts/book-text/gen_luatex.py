#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""book-text `original` 的真源 → luatex-cn 能编译的 .tex（GM5 排版研究原型，2026-12-04）。

两种输出：

- **digital（分行版）**：`ltc-guji-digital` 类。一张扫描图 = 一个半叶，一列源码 = 原书一列，格位照 char 的
  `a`（页:列:格）摆：首格格号定缩进（`\\缩进[N]`，抬头负格 → 负缩进），列中格号跳空补 `\\空格`，
  双行夹注 `\\双列{\\右小列{…}\\左小列{…}}`，单行小注 `\\单行夹注{…}`。没有字的列出空行占位，
  每页补满 n 列，再 `\\换半页`。标点只出句读（。，、；：？！ → 句读模式画在字右下，不占格），
  专名号、书名号按 entity 逐列（逐小列）包 `\\专名号{…}`／`\\书名号{…}`，跨列的专名切成几段。
- **full（分段版）**：`ltc-guji` 类，语义排版。按 punct 的分段符分段、标题符出标题；每段的缩进、首行缩进
  从 char 量出（段首列首格、续列首格的众数）；段内某列比本段缩进高（提行抬头）出 `\\抬头[N]`；
  列中留白出 `\\空抬`；同段里相邻的双行夹注合成一条 `\\夹注{…}`（排版引擎自己再分左右）；
  单行小注 `\\单行夹注{…}`；标点全出（缺省「正常标点」模式，`--judou` 改句读模式）；
  专名号、书名号同 digital；卷级标题另出 `\\章节标记{…}` 供版心换卷名。

锚点：punct 按 `u`（无 `u` 退回 `anchor`），entity 按 `u_start`／`u_end`（退回 `anchor.start/end`），
与 guji-format 00 §4.7「以 u 为准」一致。阙文、无法识别字出 `\\缺字`（□），残字出推测字，
组字出近似字，图片格出 □（`--figures` 时接 fig.json 出 `\\行内图`，要 luatex-cn #257）。
版心：一级标题（卷题）处出 `\\章节标记{卷名}`，版心换卷名、叶码从一起算（要 luatex-cn #260）。

书名取自 book-index（`--book-index`）；半叶列数、每列字数从 char 量；一张扫描图是整个对开叶时拆两个半叶。
`--script norm|simp` 出通行繁体／简体；`--place-marks double` 地名双线（luatex-cn #262）；
`--chapter all` 全书拼成一份，full 加 `--toc` 出目录。

用法：
    gen_luatex.py <original 目录> --chapter 02 --mode digital [--pages 1-36] [--no-punct] [--no-entity] -o out.tex
    gen_luatex.py <original 目录> --chapter 02 --mode full    [--pages 1-36] [--judou] -o out.tex
    gen_luatex.py <original 目录> --chapter all --mode full --toc --script simp --place-marks double -o book.tex
整本书生成、编译、核对一键：check_luatex.py。
编译（luatex-cn ≥0.4.6；字体经 OSFONTDIR 指到 luatex-cn 的 test/fonts）：
    OSFONTDIR=<luatex-cn>/test/fonts lualatex out.tex
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import original_char as C  # noqa: E402

_KEY = re.compile(r"^(\d+):(\d+):(-?[1-9]\d*)([ab]?)$")
JUDOU_MARKS = set("。，、；：？！")          # digital 只出这些：句读模式下不占格
BOX = "□"
_TEX_SPECIAL = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "%": r"\%", "#": r"\#",
                "$": r"\$", "&": r"\&", "_": r"\_", "^": r"\^{}", "~": r"\~{}"}


def grid_of(a):
    return int(_KEY.match(a).group(3))


def grid_dist(g0, g1):
    """格 g0 到格 g1 之间隔几格（没有第 0 格：-1 的下一格是 1）。"""
    d = g1 - g0
    if g0 < 0 < g1:
        d -= 1
    return d


def indent_of(g):
    """首格格号 → luatex-cn 缩进格数（格 1 → 0；格 3 → 2；抬头格 -1 → -1）。"""
    return g - 1 if g >= 1 else g


def esc(ch):
    return _TEX_SPECIAL.get(ch, ch)


# ── 版式：列数、字数、对开页 ──────────────────────────────────────────────

def detect_layout(char):
    """从 char 量版式：每半叶列数取各页最大列号的众数，每列字数取各列末格格号的众数。
    一张扫描图是整个对开叶（列数为奇数且 ≥ 15，如 19 = 9 + 版心 + 9）时 spread=True，半叶列数 = (列数-1)/2。
    → (半叶列数, 每列字数, spread)"""
    ncols, grids = collections.Counter(), collections.Counter()
    for page in char.get("pages") or []:
        cs = [c["col"] for c in page.get("columns") or [] if c.get("cells")]
        if cs:
            ncols[max(cs)] += 1
        for c in page.get("columns") or []:
            g = [grid_of(x["a"]) for x in c.get("cells") or []]
            if g:
                grids[max(g)] += 1
    ncol = ncols.most_common(1)[0][0] if ncols else 9
    nchar = grids.most_common(1)[0][0] if grids else 21
    if ncol >= 15 and ncol % 2 == 1:
        return (ncol - 1) // 2, nchar, True
    return ncol, nchar, False


def layout_overflow(char, ncol, pages=None, spread_ncol=None):
    """版式溢出：某半叶的列数多于 ncol（多是 char 列号标错，少数是原书本就挤了一列）。
    digital 版面每半叶只有 ncol 列，多出的列会挤到下一半叶，核对对不上。
    （某列格号大于每列字数不算：职名表之类两截排的页格号另计，版面照样放得下。）
    → ["p100 第10列（版式 9 列）", …]"""
    out = []
    for page, half, cols, _mid in halves(char, pages, spread_ncol):
        over = sorted({c["col"] for c in cols if c.get("cells") and c["col"] > ncol})
        if over:
            out.append(f"p{page['page']}{half} 第{'、'.join(map(str, over))}列（版式 {ncol} 列）")
    return out


def halves(char, pages=None, spread_ncol=None):
    """按读序逐半叶：[(扫描页, 半叶标记, 该半叶的列表（列号从 1 起）, 版心列)]。
    spread_ncol：一张扫描图是整个对开叶时的半叶列数——右半叶第 1～n 列，第 n+1 列是版心，左半叶第 n+2～2n+1 列。"""
    for page in char.get("pages") or []:
        if pages and page["page"] not in pages:
            continue
        cols = page.get("columns") or []
        if not spread_ncol:
            yield page, "", cols, []
            continue
        n = spread_ncol
        yield page, "a", [c for c in cols if c["col"] <= n], [c for c in cols if c["col"] == n + 1]
        yield page, "b", [dict(c, col=c["col"] - n - 1) for c in cols if c["col"] > n + 1], []


# ── 字、标点、专名的索引 ──────────────────────────────────────────────────

class Layers:
    """把 punct、entity 挂到 char 的格上（按 u；没有 u 退回格位 key）。"""

    def __init__(self, char, punct=None, entity=None):
        self.cells = [cell for _p, _col, cell in C.iter_cells(char)]
        by_u = {c["u"]: i for i, c in enumerate(self.cells) if "u" in c}
        by_a = {c["a"]: i for i, c in enumerate(self.cells)}

        def idx(u, a):
            if u is not None and u in by_u:
                return by_u[u]
            return by_a.get(a)

        self.before = collections.defaultdict(list)   # 格下标 → [标点]
        self.after = collections.defaultdict(list)
        self.breaks = set()                            # 段末格下标
        self.headings = {}                             # 标题首格下标 → 标点条目
        self.warn = []
        for p in (punct or {}).get("punctuations") or []:
            i = idx(p.get("u"), p.get("anchor"))
            if i is None:
                self.warn.append(f"标点 {p.get('anchor')} 找不到格")
                continue
            kind = p.get("kind", "point")
            if kind == "break":
                self.breaks.add(i)
            elif kind == "heading":
                self.headings[i] = p
            elif p.get("pos", "after") == "before":
                self.before[i].append(p["mark"])
            else:
                self.after[i].append(p["mark"])
        # 同一字上的先后同 rich（spec 03 §四·4）：before 里「在《前；after 里》最先
        for i in self.before:
            self.before[i].sort(key=lambda m: m == "《")
        for i in self.after:
            self.after[i].sort(key=lambda m: m != "》")
        self.ent_of = {}                               # 格下标 → (实体序号, 实体)
        ents = (entity or {}).get("entities") or []
        for k, e in enumerate(ents):
            s = idx(e.get("u_start"), (e.get("anchor") or {}).get("start"))
            t = idx(e.get("u_end"), (e.get("anchor") or {}).get("end"))
            if s is None or t is None or t < s:
                self.warn.append(f"实体 {e.get('id')} 起止找不到格")
                continue
            for i in range(s, t + 1):
                self.ent_of.setdefault(i, (k, e))     # 不嵌套；重叠时先到先得
        self.work_spans = {(min(i for i, (kk, _) in self.ent_of.items() if kk == k),
                            max(i for i, (kk, _) in self.ent_of.items() if kk == k))
                           for k, e in enumerate(ents) if e.get("type") == "work"
                           and any(kk == k for kk, _ in self.ent_of.values())}
        self.pos = {id(c): i for i, c in enumerate(self.cells)}

    def index(self, cell):
        return self.pos[id(cell)]


FIG_PATHS = {}      # fig id → 图文件绝对路径（--figures 时由 main 从 fig.json 填）
GLYPH = {}          # id(格) → 改出的字（--script norm／simp 时由 apply_script 填）


def cell_char(cell):
    """一格要排的字：字形转换后的字，没转换就是原字。"""
    return GLYPH.get(id(cell), cell["c"])


def apply_script(char, norm, script):
    """字形转换，结果记在 GLYPH：
    - norm（通行繁体）：照 norm.json 的异体 → 通行字（按 u，没有 u 退回格位 a；原字 c 要对得上）；
    - simp（简体）：先异体归一，再 OpenCC t2s。按列整串转换（词组更准），转换前后字数相同才逐格对回，
      否则逐字转换——一格一字不变，格位、标点、专名的挂点都不动。
    返回 (异体归一格数, 简化格数)。"""
    cells = [c for _p, _col, c in C.iter_cells(char)]
    by_u = {c["u"]: c for c in cells if "u" in c}
    by_a = {c["a"]: c for c in cells}
    n_norm = n_simp = 0
    for it in (norm or {}).get("items") or []:
        c = by_u.get(it.get("u")) or by_a.get(it.get("a"))
        if c is not None and c.get("c") == it.get("c") and it.get("t") and c.get("fig") is None:
            GLYPH[id(c)] = it["t"]
            n_norm += 1
    if script != "simp":
        return n_norm, 0
    from opencc import OpenCC                       # pip install opencc
    cc = OpenCC("t2s")
    for page in char.get("pages") or []:
        for column in page.get("columns") or []:
            cs = [c for c in column.get("cells") or []
                  if not (c.get("lacuna") or c.get("unk") is not None or c.get("fig") is not None)]
            src = [cell_char(c) for c in cs]
            whole = cc.convert("".join(src))
            per = list(whole) if len(whole) == len("".join(src)) and all(len(x) == 1 for x in src) else None
            for k, c in enumerate(cs):
                t = per[k] if per else cc.convert(src[k])
                if t != src[k]:
                    GLYPH[id(c)] = t
                    n_simp += 1
    return n_norm, n_simp


def convert_text(s, script):
    """标题、书名等元数据跟着转简体（通行繁体不动：norm 只挂在格上）。"""
    if script != "simp" or not s:
        return s
    from opencc import OpenCC
    return OpenCC("t2s").convert(s)


def glyph_tex(cell):
    """一格的字（不含标点）。图片格有图文件时出 \\行内图（luatex-cn #257 起），否则同阙文出 □。"""
    if cell.get("fig") is not None and cell["fig"] in FIG_PATHS:
        return r"\行内图{" + FIG_PATHS[cell["fig"]] + "}"
    if cell.get("lacuna") or cell.get("unk") is not None or cell.get("fig") is not None:
        return r"\缺字{}"
    return esc(cell_char(cell))


# 地名照 guji-format 05 应画双线，luatex-cn 0.4.6 的线标只有直线／波浪线，暂与人名同画直线（见设计文档「待补」）
LINE_CMD = {"work": r"\书名号"}


def line_cmd(e):
    return LINE_CMD.get(e.get("type"), r"\专名号")


def set_place_marks(style):
    """地名：single 同人名单直线；double 双直线 \\地名号（要 luatex-cn #262）。"""
    if style == "double":
        LINE_CMD["place"] = r"\地名号"
    else:
        LINE_CMD.pop("place", None)


def wrap_entities(items, L):
    """items：[(格, 前标点, 字, 后标点)]，同一个容器（一列正文的一段／一个小列）里的格，读序。
    相邻且属同一专名的格包进一个专名号／书名号命令；专名首字前的标点、末字后的标点留在命令外。"""
    out, k = [], 0
    while k < len(items):
        cell, pre, core, post = items[k]
        ent = L.ent_of.get(L.index(cell)) if cell is not None else None
        if ent is None:
            out.append(pre + core + post)
            k += 1
            continue
        j = k
        while j < len(items) and items[j][0] is not None and \
                (L.ent_of.get(L.index(items[j][0])) or (None,))[0] == ent[0]:
            j += 1
        seg = items[k:j]
        inner = "".join((p if n else "") + c + (q if n < len(seg) - 1 else "")
                        for n, (_c, p, c, q) in enumerate(seg))
        out.append(seg[0][1] + line_cmd(ent[1]) + "{" + inner + "}" + seg[-1][3])
        k = j
    return "".join(out)


def join_items(items, L, entity):
    return wrap_entities(items, L) if entity else "".join(p + c + q for _c, p, c, q in items)


# ── digital（分行版）────────────────────────────────────────────────────

def digital_cell(cell, L, punct, pad=""):
    i = L.index(cell)
    post = "".join(m for m in L.after.get(i, ()) if m in JUDOU_MARKS) if punct else ""
    return (cell, pad, glyph_tex(cell), post)


def chapter_marker(L, cells):
    """列里有一级标题（带 label）的首字 → `\\章节标记{卷名}`：版心换卷名，叶码从 1 重新起算。"""
    for c in cells:
        h = L.headings.get(L.index(c))
        if h and len(h.get("mark", "")) == 1 and h.get("label"):
            return r"\章节标记{" + esc(h["label"]) + "}"
    return ""


def digital_column(column, L, punct, entity):
    """一列 → 一行源码。"""
    cells = column.get("cells") or []
    if not cells:
        return ""
    runs = C._runs(cells)
    first = grid_of(cells[0]["a"])
    head = rf"\缩进[{indent_of(first)}]" if indent_of(first) else ""
    body, g = [], first                        # g：下一格应在的格号
    for kind, rc in runs:
        if kind == "jz":
            a = [c for c in rc if C.cell_lane(c) == "jz_r"]
            b = [c for c in rc if C.cell_lane(c) == "jz_l"]
            start = min(grid_of(c["a"]) for c in rc)
            gap = grid_dist(g, start)
            body.append(r"\空格{}" * max(gap, 0))

            def sub(cs):
                items, gg = [], start
                for c in cs:
                    gc = grid_of(c["a"])
                    pad = r"\空格{}" * max(grid_dist(gg, gc), 0)
                    items.append(digital_cell(c, L, punct, pad))
                    gg = 1 if gc == -1 else gc + 1
                return join_items(items, L, entity)

            body.append(r"\双列{\右小列{" + sub(a) + r"}\左小列{" + sub(b) + "}}")
            end = max(grid_of(c["a"]) for c in rc)
            g = 1 if end == -1 else end + 1
        else:
            items = []
            for c in rc:
                gc = grid_of(c["a"])
                pad = r"\空格{}" * max(grid_dist(g, gc), 0)
                items.append(digital_cell(c, L, punct, pad))
                g = 1 if gc == -1 else gc + 1
            txt = join_items(items, L, entity)
            body.append(r"\单行夹注{" + txt + "}" if kind == "solo" else txt)
    return chapter_marker(L, cells) + head + "".join(body)


def render_digital(char, L, *, ncol, pages=None, punct=True, entity=True, spread=False):
    out = []
    for page, half, page_cols, mid in halves(char, pages, ncol if spread else None):
        cols = {c["col"]: c for c in page_cols}
        last = max([ncol] + list(cols))
        out.append(f"% p{page['page']}{half}" + (f"（叶 {page['label']}）" if page.get("label") else "")
                   + ("（版心：" + "".join(x["c"] for c in mid for x in c.get("cells") or []) + "）" if mid else ""))
        for n in range(1, last + 1):
            col = cols.get(n)
            if col is None or col.get("kind") in ("blank", "figure"):
                out.append(r"\空格{}")               # 空列占一列（obeylines 下空行不出列）
            else:
                out.append(digital_column(col, L, punct, entity))
        out.append(r"\换半页")
    if out and out[-1] == r"\换半页":
        out.pop()                                  # 末页不再换半页，免得多出一张空页
    return "\n".join(out)


# ── full（分段版）───────────────────────────────────────────────────────

def paragraphs(char, L, pages=None, spread_ncol=None):
    """按读序把格切成段：[(标题条目或 None, [(列, [格…])…])]。段末 = punct 的分段符。对开扫描图跳过版心列。"""
    paras, cur = [], None
    for page, _half, page_cols, _mid in halves(char, pages, spread_ncol):
        for column in page_cols:
            cells = column.get("cells") or []
            if not cells:
                continue
            seg = None
            for c in cells:
                i = L.index(c)
                if cur is None:
                    cur = {"heading": L.headings.get(i), "cols": [], "page": page["page"]}
                    paras.append(cur)
                    seg = None
                if seg is None:
                    seg = (column, [])
                    cur["cols"].append(seg)
                seg[1].append(c)
                if i in L.breaks:
                    cur, seg = None, None
    return paras


def full_cell(cell, L, punct_all, judou):
    """→ (格, 前标点, 字, 后标点)"""
    i = L.index(cell)
    pre = "".join(m for m in L.before.get(i, ()) if not (m == "《" and _is_work_edge(L, i, 0)))
    post = "".join(m for m in L.after.get(i, ()) if not (m == "》" and _is_work_edge(L, i, 1)))
    if judou:
        pre = ""
        post = "".join(m for m in post if m in JUDOU_MARKS)
    if not punct_all:
        pre = post = ""
    return (cell, esc(pre), glyph_tex(cell), esc(post))


def _is_work_edge(L, i, side):
    """书名号《》与 work 实体同起止：书名改由波浪线表示时去掉《》（--book-marks wavy）。"""
    return L.drop_book_brackets and any(span[side] == i for span in L.work_spans)


def paragraph_tex(para, L, *, punct_all, judou, entity):
    cols = para["cols"]
    firsts = [grid_of(cells[0]["a"]) for _col, cells in cols]
    first_indent = indent_of(firsts[0])
    if cols[0][1][0] is not (cols[0][0].get("cells") or [None])[0]:
        first_indent = None                            # 段从列中起（上一段在同列结束）：不另设首行缩进
    rest = [indent_of(g) for g in firsts[1:]] or [first_indent if first_indent is not None else 0]
    indent = collections.Counter(rest).most_common(1)[0][0]
    parts, pend_jz, pend_body = [], [], []    # 跨列的正文／夹注先攒着，整段接上再包专名，专名不在换列处断开

    def flush_jz():
        if pend_jz:
            parts.append(r"\夹注{" + join_items(pend_jz, L, entity) + "}")
            pend_jz.clear()

    def flush_body():
        if pend_body:
            parts.append(join_items(pend_body, L, entity))
            pend_body.clear()

    for ci, (column, cells) in enumerate(cols):
        g0 = grid_of(cells[0]["a"])
        if ci > 0 and indent_of(g0) < indent:          # 段内提行抬头（ci>0 的段落片都从列首开始）
            flush_jz()
            flush_body()
            parts.append(rf"\抬头[{-indent_of(g0)}]")
        g = g0
        for kind, rc in C._runs(cells):
            if kind == "jz":
                flush_body()
                ordered = [c for c in rc if C.cell_lane(c) == "jz_r"] + [c for c in rc if C.cell_lane(c) == "jz_l"]
                pend_jz.extend(full_cell(c, L, punct_all, judou) for c in ordered)
                end = max(grid_of(c["a"]) for c in rc)
                g = 1 if end == -1 else end + 1
                continue
            flush_jz()
            items = []
            for c in rc:
                gc = grid_of(c["a"])
                gap = grid_dist(g, gc)
                if gap > 0 and items:            # 列中留白（挪抬）；列首留白已由缩进表示
                    items.append((None, "", r"\空抬{}" * gap, ""))
                items.append(full_cell(c, L, punct_all, judou))
                g = 1 if gc == -1 else gc + 1
            if kind == "solo":
                flush_body()
                parts.append(r"\单行夹注{" + join_items(items, L, entity) + "}")
            else:
                pend_body.extend(items)
    flush_body()
    flush_jz()
    opt = f"indent={indent}" + (f", first-indent={first_indent}" if first_indent not in (None, indent) else "")
    return opt, "".join(parts)


def render_full(char, L, *, pages=None, punct_all=True, judou=False, entity=True, heading_style="section",
                spread_ncol=None):
    out = []
    for para in paragraphs(char, L, pages, spread_ncol):
        h = para["heading"]
        opt, body = paragraph_tex(para, L, punct_all=punct_all, judou=judou, entity=entity)
        out.append(f"% p{para['page']}" + (f" 标题{len(h['mark'])}级" if h else ""))
        if h and len(h["mark"]) == 1 and h.get("label"):
            out.append(r"\章节标记{" + esc(h["label"]) + "}")      # 版心换卷名（\chapter 在正文里会出一列字）
        cmd = {2: r"\section", 3: r"\subsection"}.get(len(h["mark"])) if h and heading_style == "section" else None
        if cmd:                                    # 二、三级标题走 luatex-cn 的标题样式（\sectionSetup 调字号缩进）
            out.append(cmd + "{" + body + "}")
        else:
            out.append(r"\begin{段落}[" + opt + "]")
            out.append(body + "%")
            out.append(r"\end{段落}")
        out.append("")
    return "\n".join(out)


# ── 核对：digital 编译出来的每个字是否落在 char 记的格上 ─────────────────────

def verify_digital(char, layout, *, ncol, pages=None, skip_fig=False, spread=False):
    """layout：luatex-cn `ENABLE_EXPORT=1` 导出的 `*-layout.json`。按半叶顺序把版面上的字（页、列、格、
    夹注左右）与 char 逐格比对，返回 (总格数, 对上的格数, 前 20 处差异)。版心列、U+3000 占位不算。"""
    want = {}
    seq = list(halves(char, pages, ncol if spread else None))
    for k, (page, _half, page_cols, _mid) in enumerate(seq):
        for col in page_cols:
            for c in col.get("cells") or []:
                if skip_fig and c.get("fig") is not None:
                    continue                               # 行内图在 layout 里没有字
                m = _KEY.match(c["a"])
                sub = {"a": 1, "b": 2}.get(m.group(4))
                if c.get("lane") == "solo":
                    sub = 1                                # 单行夹注在 luatex-cn 版面里记作右小列
                ch = BOX if (c.get("lacuna") or c.get("unk") is not None or c.get("fig") is not None) else cell_char(c)
                want[(k, col["col"], int(m.group(3)), sub)] = ch
    got = {}
    for sp in layout.get("pages") or []:
        for col in sp.get("columns") or []:
            ci = col["col_index"]
            if ci == ncol:
                continue                                   # 版心
            k = 2 * sp["page_index"] + (0 if ci < ncol else 1)
            cno = ci + 1 if ci < ncol else ci - ncol
            for ch in col.get("characters") or []:
                if ch["char"] == "\u3000":
                    continue
                r = ch["row_index"]
                g = r + 1 if r >= 0 else r
                sub = (ch.get("jiazhu") or {}).get("sub_col")
                got[(k, cno, g, sub)] = ch["char"]
    ok = sum(1 for key, v in want.items() if got.get(key) == v)
    diffs = [(f"{seq[key[0]][0]['page']}{seq[key[0]][1]}",) + key[1:] + (v, got.get(key))
             for key, v in want.items() if got.get(key) != v]
    extra = [key for key in got if key not in want]
    return len(want), ok, diffs[:20], len(extra)


def verify_full(char, layout, *, pages=None, skip_fig=False, spread_ncol=None):
    """full：版面上的字（去掉标点、占位）与 char 的字做多重集比对。→ (char 字数, 缺的字 Counter, 多出的非标点字 Counter)。
    full 是重排，格位不比；字一个不能少，多出的只能是标点（标点按 Unicode 类别 P* 判断）。"""
    import unicodedata
    want = collections.Counter()
    for _page, _half, page_cols, _mid in halves(char, pages, spread_ncol):
        for col in page_cols:
            for c in col.get("cells") or []:
                if skip_fig and c.get("fig") is not None:
                    continue
                ch = BOX if (c.get("lacuna") or c.get("unk") is not None or c.get("fig") is not None) else cell_char(c)
                want[unicodedata.normalize("NFC", ch)] += 1
    got = collections.Counter()
    for sp in layout.get("pages") or []:
        for col in sp.get("columns") or []:
            for ch in col.get("characters") or []:
                got[unicodedata.normalize("NFC", ch["char"])] += 1
    missing = want - got
    extra = collections.Counter({k: v for k, v in (got - want).items()
                                 if not unicodedata.category(k[0]).startswith("P") and k not in ("\u3000", " ")})
    return sum(want.values()), missing, extra


# ── 文件头 ─────────────────────────────────────────────────────────────

def preamble(mode, meta, *, judou, fonts):
    cls = "ltc-guji-digital" if mode == "digital" else "ltc-guji"
    lines = [f"% 由 book-text scripts/book-text/gen_luatex.py 生成（{mode}），不手改。"]
    for k, v in meta.items():
        if v:
            lines.append(f"% {k}: {v}")
    lines += [
        rf"\documentclass[{meta.get('template') or '四库全书彩色'}]{{{cls}}}",
        r"\contentSetup{n-column=" + str(meta["n_column"]) + ", n-char-per-col=" + str(meta["n_char"]) + "}",
        r"\设置字体族{" + fonts + "}",
        r"\句读模式" if (mode == "digital" or judou) else r"\正常标点模式",
        r"\title{" + esc(meta["title"]) + "}",
        r"\chapter{" + esc(meta.get("chapter_title") or "") + "}",
        r"\begin{document}",
        r"\begin{正文}",
    ]
    return "\n".join(lines)


def book_title(book_id, book_index=None, original_dir=None):
    """书名在 book-index：<book-index>/Book/<c1>/<c2>/<c3>/<id>-*.json 的 title。找不到返回空串。"""
    if not book_id:
        return ""
    roots = [book_index] if book_index else []
    if original_dir:                               # <book-text>/Book/x/y/z/<id>/<版本> → 本仓旁边的 book-index
        bt = os.path.abspath(os.path.join(original_dir, *[".."] * 6))
        roots.append(os.path.join(os.path.dirname(bt), "book-index"))
    shard = os.path.join("Book", book_id[-3], book_id[-2], book_id[-1])
    for root in roots:
        d = os.path.join(root, shard)
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.startswith(book_id + "-") and f.endswith(".json"):
                try:
                    return json.load(open(os.path.join(d, f), encoding="utf-8")).get("title") or ""
                except (OSError, ValueError):
                    pass
    return "欽定四庫全書總目" if book_id == "96mid1ogzk" else ""


def parse_pages(spec):
    if not spec:
        return None
    out = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.update(range(int(a), int(b) + 1))
        elif part.strip():
            out.add(int(part))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original_dir")
    ap.add_argument("--chapter", required=True,
                    help="章文件名，如 02；多章拼成一册：01,02 或 01-05，全书：all（--verify 只认一章）")
    ap.add_argument("--toc", action="store_true",
                    help="full：正文前出目录（一、二级标题，按 punct 的标题符；toc:false 的不收）")
    ap.add_argument("--mode", choices=("digital", "full"), required=True)
    ap.add_argument("--pages", help="只出这些扫描页，如 1-36")
    ap.add_argument("--n-column", type=int, help="半叶列数；缺省从 char 量（各页最大列号的众数）")
    ap.add_argument("--n-char", type=int, help="每列格数；缺省从 char 量（各列末格格号的众数）")
    ap.add_argument("--spread", choices=("auto", "yes", "no"), default="auto",
                    help="一张扫描图是整个对开叶（右半叶＋版心＋左半叶）；auto：列数为奇数且 ≥15 时算")
    ap.add_argument("--template", default="四库全书彩色", help="luatex-cn 模板（文档类选项）")
    ap.add_argument("--place-marks", choices=("single", "double"), default="single",
                    help="地名：single 同人名单直线；double 双直线 \\地名号（要 luatex-cn #262）")
    ap.add_argument("--no-punct", action="store_true")
    ap.add_argument("--no-entity", action="store_true")
    ap.add_argument("--judou", action="store_true", help="full：句读模式（标点画在字旁，不占格）")
    ap.add_argument("--book-marks", choices=("both", "wavy", "brackets"), default="wavy",
                    help="书名：wavy 波浪线（去《》）、brackets 只出《》、both 都出；full 才有《》")
    ap.add_argument("--figures", action="store_true",
                    help="图片格接同章 fig.json 的图，出 \\行内图（要 luatex-cn #257 起）；缺省出 □")
    ap.add_argument("--script", choices=("orig", "norm", "simp"), default="orig",
                    help="字形：orig 原书；norm 通行繁体（照 norm.json 异体归一）；simp 简体（异体归一＋OpenCC t2s）")
    ap.add_argument("--heading-style", choices=("section", "paragraph"), default="section",
                    help="full：二、三级标题用 \\section／\\subsection（默认），或仍出独立段")
    ap.add_argument("--fonts", default="TW-Kai, Jigmo, Jigmo2")
    ap.add_argument("--title", help="书名；缺省从 book-index 取（--book-index）")
    ap.add_argument("--book-index", default=os.environ.get("BOOK_INDEX"),
                    help="book-index 仓目录，取书名用；缺省看环境变量 BOOK_INDEX，再看本仓旁边的 book-index")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--verify", metavar="LAYOUT_JSON",
                    help="不生成，改为拿编译导出的 layout.json（ENABLE_EXPORT=1）核对：digital 逐格核对格位，"
                         "full 逐字核对（一字不少，多出的只能是标点）")
    a = ap.parse_args(argv)

    od = a.original_dir
    index = json.load(open(os.path.join(od, "index.json"), encoding="utf-8"))
    chapters = select_chapters(index, a.chapter)
    if a.verify and len(chapters) != 1:
        ap.error("--verify 只认一章")
    set_place_marks(a.place_marks)
    pages = parse_pages(a.pages)
    vols = [load_volume(od, ch, a) for ch in chapters]
    # 版式按第一章量（全书版式一致）；对开扫描图拆半叶
    d_ncol, d_nchar, d_spread = detect_layout(vols[0]["char"])
    a.n_column = a.n_column or d_ncol
    a.n_char = a.n_char or d_nchar
    spread = d_spread if a.spread == "auto" else a.spread == "yes"
    if spread and not d_spread and a.n_column >= 15:
        a.n_column = (a.n_column - 1) // 2
    spread_ncol = a.n_column if spread else None

    overflow = [f"{v['ch']['file']} {o}" for v in vols
                for o in layout_overflow(v["char"], a.n_column, pages, spread_ncol)]
    for o in overflow[:20]:
        print("版式溢出:", o, file=sys.stderr)

    if a.verify:
        v = vols[0]
        layout = json.load(open(a.verify, encoding="utf-8"))
        if a.mode == "full":
            n, missing, extra = verify_full(v["char"], layout, pages=pages, skip_fig=bool(FIG_PATHS),
                                            spread_ncol=spread_ncol)
            print(f"逐字核对：char {n} 字，版面缺 {sum(missing.values())} 字，多出非标点 {sum(extra.values())} 字")
            if missing:
                print("  缺：" + "、".join(f"{k}×{v}" for k, v in missing.most_common(20)))
            if extra:
                print("  多：" + "、".join(f"{k}×{v}" for k, v in extra.most_common(20)))
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump({"chars": n, "missing": dict(missing), "extra": dict(extra)}, f,
                          ensure_ascii=False, indent=1)
            return 0 if not missing and not extra else 1
        n, ok, diffs, extra = verify_digital(v["char"], layout, ncol=a.n_column, pages=pages,
                                             skip_fig=bool(FIG_PATHS), spread=spread)
        print(f"格位核对：char {n} 格，版面对上 {ok} 格（{ok / max(n, 1):.4%}），版面多出 {extra} 格")
        for d in diffs:
            print("  差异 页{} 列{} 格{} 子列{}：char「{}」版面「{}」".format(*d))
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"cells": n, "matched": ok, "extra": extra, "diffs": diffs, "overflow": overflow},
                      f, ensure_ascii=False, indent=1)
        return 0 if ok == n and not extra else 1

    one = vols[0]["ch"] if len(vols) == 1 else None
    meta = {
        "title": convert_text(a.title or book_title(index.get("book_id"), a.book_index, od), a.script),
        "chapter_title": convert_text(one.get("title", "") if one else
                                      (vols[0]["ch"].get("title") or ""), a.script),
        "script": {"norm": "通行繁体（异体归一）", "simp": "简体（异体归一＋OpenCC t2s）"}.get(a.script, ""),
        "book_id": index.get("book_id"),
        "volume": one["file"] if one else f"{vols[0]['ch']['file']}～{vols[-1]['ch']['file']}（{len(vols)} 章）",
        "text_version": one.get("text_version") if one else "",
        "punct_version": one.get("punct_version") if one else "",
        "entity_version": one.get("entity_version") if one else "",
        "versions": "" if one else "；".join(
            f"{v['ch']['file']} 文{v['ch'].get('text_version') or '-'}/点{v['ch'].get('punct_version') or '-'}"
            f"/名{v['ch'].get('entity_version') or '-'}" for v in vols),
        "pages": a.pages or (one.get("pages") if one else ""),
        "license": (index.get("source") or {}).get("license"),
        "n_column": a.n_column, "n_char": a.n_char, "spread": "对开扫描图（拆成两个半叶）" if spread else "",
        "template": a.template,
    }
    bodies = []
    for v in vols:
        if a.mode == "digital":
            body = render_digital(v["char"], v["L"], ncol=a.n_column, pages=pages, punct=v["punct"] is not None,
                                  entity=not a.no_entity, spread=spread)
        else:
            body = render_full(v["char"], v["L"], pages=pages, punct_all=not a.no_punct, judou=a.judou,
                               entity=not a.no_entity, heading_style=a.heading_style, spread_ncol=spread_ncol)
        if len(vols) > 1:
            body = f"% ===== 章 {v['ch']['file']}：{v['ch'].get('title') or ''} =====\n" + body
        bodies.append(body)
    sep = "\n\\换半页\n" if a.mode == "digital" else "\n"     # 各章从新的半叶起
    body = sep.join(bodies)
    if a.toc and a.mode == "full":
        body = toc_tex(vols, a.script) + "\n" + body
    tex = preamble(a.mode, meta, judou=a.judou, fonts=a.fonts) + "\n" + body + "\n" + \
        r"\end{正文}" + "\n" + r"\end{document}" + "\n"
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(tex)
    warns = [w for v in vols for w in v["L"].warn]
    for w in warns[:20]:
        print("警告:", w, file=sys.stderr)
    print(f"写出 {a.out}（{a.mode}，{len(vols)} 章，{len(tex)} 字节；警告 {len(warns)} 条）")
    return 0


def select_chapters(index, spec):
    """--chapter：02／01,03／01-05／all → index.json 里有 char 的章条目（按 index 顺序）。"""
    chs = [c for c in index["chapters"] if c.get("char_file")]
    if spec == "all":
        return chs
    want = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            files = [c["file"] for c in chs]
            if lo not in files or hi not in files:
                raise SystemExit(f"找不到章 {part}")
            want += files[files.index(lo):files.index(hi) + 1]
        elif part:
            want.append(part)
    out = []
    for f in want:
        c = next((c for c in index["chapters"] if c.get("file") == f), None)
        if c is None or not c.get("char_file"):
            raise SystemExit(f"章 {f} 不存在或没有 char")
        out.append(c)
    return out


def load_volume(od, ch, a):
    """读一章的 char、punct、entity（、norm、fig），做字形转换，挂好 Layers。"""
    def load(field):
        f = ch.get(field)
        return json.load(open(os.path.join(od, f), encoding="utf-8")) if f else None

    char, punct, entity = load("char_file"), load("punct_file"), load("entity_file")
    if a.no_punct and a.mode == "digital":
        punct = None
    if a.script != "orig":
        n_norm, n_simp = apply_script(char, load("norm_file"), a.script)
        print(f"{ch['file']} 字形转换（{a.script}）：异体归一 {n_norm} 格，简化 {n_simp} 格", file=sys.stderr)
        for p in (punct or {}).get("punctuations") or []:
            if p.get("label"):
                p["label"] = convert_text(p["label"], a.script)
    L = Layers(char, punct, None if a.no_entity else entity)
    L.drop_book_brackets = a.book_marks == "wavy" and not a.no_entity
    if a.figures:
        fig_path = os.path.join(od, ch.get("fig_file") or f"{ch['file']}.fig.json")
        fig = json.load(open(fig_path, encoding="utf-8")) if os.path.exists(fig_path) else {}
        for f in fig.get("figures") or []:
            path = os.path.join(od, f.get("file") or "")
            if f.get("file") and os.path.exists(path):
                FIG_PATHS[f["id"]] = os.path.abspath(path).replace(os.sep, "/")
    return {"ch": ch, "char": char, "punct": punct, "L": L}


def toc_tex(vols, script="orig"):
    """full 的目录：一级标题（卷）一行，二级标题（类）低一格。只列名目，不出页码（luatex-cn 还没有目录命令）。"""
    lines = [r"\section{" + convert_text("目錄", script) + "}"]
    for v in vols:
        L = v["L"]
        for i in sorted(L.headings):
            h = L.headings[i]
            lvl = len(h.get("mark", ""))
            if lvl > 2 or h.get("toc") is False:
                continue
            text = h.get("label") or heading_text(v["char"], L, i)
            if text:
                lines.append(r"\begin{段落}[indent=" + str(lvl - 1) + "]" + esc_text(text) + "%")
                lines.append(r"\end{段落}")
    return "\n".join(lines) + "\n"


def heading_text(char, L, i):
    """没有 label 的标题：取标题首格起到分段符为止的正文字（不含夹注）。"""
    out = []
    for c in L.cells[i:]:
        if C.cell_lane(c) in ("jz_r", "jz_l"):
            break
        out.append(cell_char(c))
        if L.index(c) in L.breaks or len(out) > 30:
            break
    return "".join(out)


def esc_text(s):
    return "".join(esc(ch) for ch in s)

if __name__ == "__main__":
    sys.exit(main())
