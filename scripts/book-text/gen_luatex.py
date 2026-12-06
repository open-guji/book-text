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

用法：
    gen_luatex.py <original 目录> --chapter 02 --mode digital [--pages 1-36] [--no-punct] [--no-entity] -o out.tex
    gen_luatex.py <original 目录> --chapter 02 --mode full    [--pages 1-36] [--judou] -o out.tex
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


def glyph_tex(cell):
    """一格的字（不含标点）。图片格有图文件时出 \\行内图（luatex-cn #257 起），否则同阙文出 □。"""
    if cell.get("fig") is not None and cell["fig"] in FIG_PATHS:
        return r"\行内图{" + FIG_PATHS[cell["fig"]] + "}"
    if cell.get("lacuna") or cell.get("unk") is not None or cell.get("fig") is not None:
        return r"\缺字{}"
    return esc(cell["c"])


# 地名照 guji-format 05 应画双线，luatex-cn 0.4.6 的线标只有直线／波浪线，暂与人名同画直线（见设计文档「待补」）
LINE_CMD = {"work": r"\书名号"}


def line_cmd(e):
    return LINE_CMD.get(e.get("type"), r"\专名号")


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


def render_digital(char, L, *, ncol, pages=None, punct=True, entity=True):
    out = []
    for page in char.get("pages") or []:
        if pages and page["page"] not in pages:
            continue
        cols = {c["col"]: c for c in page.get("columns") or []}
        last = max([ncol] + list(cols))
        out.append(f"% p{page['page']}" + (f"（叶 {page['label']}）" if page.get("label") else ""))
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

def paragraphs(char, L, pages=None):
    """按读序把格切成段：[(标题条目或 None, [(列, [格…])…])]。段末 = punct 的分段符。"""
    paras, cur = [], None
    for page in char.get("pages") or []:
        if pages and page["page"] not in pages:
            continue
        for column in page.get("columns") or []:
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


def render_full(char, L, *, pages=None, punct_all=True, judou=False, entity=True, heading_style="section"):
    out = []
    for para in paragraphs(char, L, pages):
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

def verify_digital(char, layout, *, ncol, pages=None, skip_fig=False):
    """layout：luatex-cn `ENABLE_EXPORT=1` 导出的 `*-layout.json`。按半叶顺序把版面上的字（页、列、格、
    夹注左右）与 char 逐格比对，返回 (总格数, 对上的格数, 前 20 处差异)。版心列、U+3000 占位不算。"""
    want = {}
    seq = [p for p in char.get("pages") or [] if not pages or p["page"] in pages]
    for k, page in enumerate(seq):
        for col in page.get("columns") or []:
            for c in col.get("cells") or []:
                if skip_fig and c.get("fig") is not None:
                    continue                               # 行内图在 layout 里没有字
                m = _KEY.match(c["a"])
                sub = {"a": 1, "b": 2}.get(m.group(4))
                if c.get("lane") == "solo":
                    sub = 1                                # 单行夹注在 luatex-cn 版面里记作右小列
                ch = BOX if (c.get("lacuna") or c.get("unk") is not None or c.get("fig") is not None) else c["c"]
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
    diffs = [(seq[key[0]]["page"],) + key[1:] + (v, got.get(key)) for key, v in want.items() if got.get(key) != v]
    extra = [key for key in got if key not in want]
    return len(want), ok, diffs[:20], len(extra)


# ── 文件头 ─────────────────────────────────────────────────────────────

def preamble(mode, meta, *, judou, fonts):
    cls = "ltc-guji-digital" if mode == "digital" else "ltc-guji"
    lines = [f"% 由 book-text scripts/book-text/gen_luatex.py 生成（{mode}），不手改。"]
    for k, v in meta.items():
        if v:
            lines.append(f"% {k}: {v}")
    lines += [
        rf"\documentclass[四库全书彩色]{{{cls}}}",
        r"\contentSetup{n-column=" + str(meta["n_column"]) + ", n-char-per-col=" + str(meta["n_char"]) + "}",
        r"\设置字体族{" + fonts + "}",
        r"\句读模式" if (mode == "digital" or judou) else r"\正常标点模式",
        r"\title{" + esc(meta["title"]) + "}",
        r"\chapter{" + esc(meta.get("chapter_title") or "") + "}",
        r"\begin{document}",
        r"\begin{正文}",
    ]
    return "\n".join(lines)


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
    ap.add_argument("--chapter", required=True, help="章文件名，如 02")
    ap.add_argument("--mode", choices=("digital", "full"), required=True)
    ap.add_argument("--pages", help="只出这些扫描页，如 1-36")
    ap.add_argument("--n-column", type=int, default=9, help="半叶列数（殿本總目 9）")
    ap.add_argument("--n-char", type=int, default=21, help="每列格数（殿本總目 21）")
    ap.add_argument("--no-punct", action="store_true")
    ap.add_argument("--no-entity", action="store_true")
    ap.add_argument("--judou", action="store_true", help="full：句读模式（标点画在字旁，不占格）")
    ap.add_argument("--book-marks", choices=("both", "wavy", "brackets"), default="wavy",
                    help="书名：wavy 波浪线（去《》）、brackets 只出《》、both 都出；full 才有《》")
    ap.add_argument("--figures", action="store_true",
                    help="图片格接同章 fig.json 的图，出 \\行内图（要 luatex-cn #257 起）；缺省出 □")
    ap.add_argument("--heading-style", choices=("section", "paragraph"), default="section",
                    help="full：二、三级标题用 \\section／\\subsection（默认），或仍出独立段")
    ap.add_argument("--fonts", default="TW-Kai, Jigmo, Jigmo2")
    ap.add_argument("--title", help="书名（book-text 不存书名，在 book-index；缺省只认四库总目）")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--verify", metavar="LAYOUT_JSON",
                    help="digital：不生成，改为拿编译导出的 layout.json（ENABLE_EXPORT=1）逐格核对格位")
    a = ap.parse_args(argv)

    od = a.original_dir
    index = json.load(open(os.path.join(od, "index.json"), encoding="utf-8"))
    ch = next(c for c in index["chapters"] if c.get("file") == a.chapter)

    def load(field):
        f = ch.get(field)
        return json.load(open(os.path.join(od, f), encoding="utf-8")) if f else None

    char, punct, entity = load("char_file"), load("punct_file"), load("entity_file")
    if a.no_punct:
        punct = None if a.mode == "digital" else punct
    L = Layers(char, punct, None if a.no_entity else entity)
    L.drop_book_brackets = a.book_marks == "wavy" and not a.no_entity
    pages = parse_pages(a.pages)
    if a.figures:
        fig_path = os.path.join(od, ch.get("fig_file") or f"{a.chapter}.fig.json")
        fig = json.load(open(fig_path, encoding="utf-8")) if os.path.exists(fig_path) else {}
        for f in fig.get("figures") or []:
            path = os.path.join(od, f.get("file") or "")
            if f.get("file") and os.path.exists(path):
                FIG_PATHS[f["id"]] = os.path.abspath(path).replace(os.sep, "/")
    if a.verify:
        n, ok, diffs, extra = verify_digital(char, json.load(open(a.verify, encoding="utf-8")),
                                             ncol=a.n_column, pages=pages, skip_fig=bool(FIG_PATHS))
        print(f"格位核对：char {n} 格，版面对上 {ok} 格（{ok / max(n, 1):.4%}），版面多出 {extra} 格")
        for d in diffs:
            print("  差异 页{} 列{} 格{} 子列{}：char「{}」版面「{}」".format(*d))
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"cells": n, "matched": ok, "extra": extra, "diffs": diffs}, f, ensure_ascii=False, indent=1)
        return 0 if ok == n and not extra else 1
    meta = {
        "title": a.title or ("欽定四庫全書總目" if index.get("book_id") == "96mid1ogzk" else ""),
        "chapter_title": ch.get("title", ""),
        "book_id": index.get("book_id"), "volume": a.chapter,
        "text_version": ch.get("text_version"), "punct_version": ch.get("punct_version"),
        "entity_version": ch.get("entity_version"), "pages": a.pages or ch.get("pages"),
        "license": (index.get("source") or {}).get("license"),
        "n_column": a.n_column, "n_char": a.n_char,
    }
    if a.mode == "digital":
        body = render_digital(char, L, ncol=a.n_column, pages=pages, punct=punct is not None,
                              entity=not a.no_entity)
    else:
        body = render_full(char, L, pages=pages, punct_all=not a.no_punct, judou=a.judou,
                           entity=not a.no_entity, heading_style=a.heading_style)
    tex = preamble(a.mode, meta, judou=a.judou, fonts=a.fonts) + "\n" + body + "\n" + \
        r"\end{正文}" + "\n" + r"\end{document}" + "\n"
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(tex)
    for w in L.warn[:20]:
        print("警告:", w, file=sys.stderr)
    print(f"写出 {a.out}（{a.mode}，{len(tex)} 字节；警告 {len(L.warn)} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
