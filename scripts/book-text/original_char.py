# -*- coding: utf-8 -*-
"""book-text `original` 的 char（guji-format 02）读写与生成（T68 #417）。

- `parse_lines_md(text, cord)`：分行稿 `NNN.lines.md` ＋ 同章 cord → char 的 `pages`。**格位口径是 cv**
  （#419 定，= cv `formats/guji_char_cord.py` 缺省口径）：抬头负格、无第 0 格，行首排除格、列中留白格、
  空列都占号——这些分行稿里看不出来，所以格位 key 和列骨架（含空列）从 cord 按读序取，分行稿只给字、
  夹注／小注分道、抬头挪抬、阙文。不给 cord 时退回旧的 lines 口径（`original_version.lines_slots`，
  只作兼容、核旧数据用）。
- `render_lines`：char → 分行稿，记法与 cv `guji_char_cord.char_to_lines_md`（Step9 9.1）逐字相同：
  空列不出行；只有右行的夹注写 `<x>`、只有左行的写 `<|x>`（12-22 起；旧稿 `<x>` 仍读）；残字 `□{guess=X}`；组字 `:zi[…]`；单行小注里的阙文写「□」。
  给了同章 fig.json（`fig=`），图片格写 `:tu[说明]{id=…}`、图列单独一行 `::tu[说明]{id=…}`（GUJI-737，
  spec 03 §三·5）；不给就照旧：图片格写 □、图列不出（同 cv `char_to_lines_md` 不给 `fig`）。
  `parse_lines_md` 把 `:tu` 读回图片格、`::tu` 读回图列（列号、列数取 cord 的 `marks.figure`）。
- `render_rich`：char ＋ punct ＋ entity → `NNN.rich.md`，与 cv `siku_extract.assemble_volume`
  出 rich 的口径一致（照它重写，不 import cv）；
- `pages_to_cord`：旧形态 `NNN.pages.json`（cv 导出，带字）→ cord（不带字，格位照抄 pages.json 的 cv 锚点）。
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from original_version import dump_compact, dumps_compact  # noqa: E402,F401  写盘一格一行

CHAR_SCHEMA = "https://open-guji.org/schema/char/v0.1.json"
CORD_SCHEMA = "https://open-guji.org/schema/cord/v0.1.json"
SOLO_ATTR = "{type=单行}"
LACUNA = "[[]]"
BOX = "□"
FIG_DEFAULT_ALT = "图形符号"           # 人定是图时没写说明（spec 09 §3.2；同 cv guji_char_cord）
_FIG_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_TU_LINE = re.compile(r"^::tu\[(?P<alt>[^\]]*)\]\{id=(?P<id>[^}]*)\}$")

_PAGE = re.compile(r"^<!--\s*p(\d+)\s*-->$")
_PREFIX = re.compile(r"^(\^*)(\.*)")
_UNIT = re.compile(
    r"<(?P<jz>[^<>]*)>"
    r"|:jz\[(?P<dj>[^\]]*)\](?P<djattr>\{[^}]*\})?"
    r"|:zi\[(?P<zi>[^\]]*)\]"
    r"|:tu\[[^\]]*\]\{id=(?P<tu>[^}]*)\}"
    r"|(?P<gap>\[\[[^\]]*\]\])"
    r"|□\{guess=(?P<guess>[^}]*)\}"
    r"|(?P<ch>.)", re.S)
_INNER = re.compile(r":zi\[(?P<zi>[^\]]*)\]|:tu\[[^\]]*\]\{id=(?P<tu>[^}]*)\}|(?P<gap>\[\[[^\]]*\]\])"
                    r"|□\{guess=(?P<guess>[^}]*)\}|(?P<ch>.)", re.S)
_KEY = re.compile(r"^(\d+):(\d+):(-?[1-9]\d*)([ab]{0,2})(?:\.([1-9]))?$")   # 子列 0–2 个字母（两个＝夹注里再夹的双行小注，char v0.7）；末尾 .n＝叠格（char v0.8，第 5 组）


class FormatError(ValueError):
    """分行稿里有 char 记不下、或转回去不能逐字节还原的写法；或分行稿与 cord 对不上。"""


def _next_grid(g):
    return 1 if g == -1 else g + 1


def _adv(g, n):
    for _ in range(n):
        g = _next_grid(g)
    return g


def _unit_cell(m, where, *, in_solo=False):
    """一个记号单元 → 格的字段（不含 a）。"""
    if m.group("gap") is not None:
        if m.group("gap") != LACUNA:
            raise FormatError(f"{where}: 阙文里有字 {m.group('gap')!r}，char 记不下")
        return {"c": BOX, "lacuna": True}
    if m.group("tu") is not None:
        if not _FIG_ID.fullmatch(m.group("tu")):
            raise FormatError(f"{where}: 图片格的 id {m.group('tu')!r} 不合 [a-z0-9][a-z0-9-]*")
        return {"c": BOX, "fig": m.group("tu")}         # 说明不进 char（在 fig.json 的 alt）
    if m.group("zi") is not None:
        raise FormatError(f"{where}: 组字 :zi[{m.group('zi')}] 在分行稿里不带近似字，还原不出 char 的 c")
    if m.group("guess") is not None:
        return {"c": m.group("guess"), "guess": True}
    ch = m.group("ch")
    if ch.isspace() or ch in "<>|[]{}":
        raise FormatError(f"{where}: 有记号字符 {ch!r}")
    if ch == BOX and in_solo:
        return {"c": BOX, "lacuna": True}           # Step9 在 :jz[…] 里把阙文写成「□」（cv 已知例外）
    return {"c": ch}


def _inner(s, where, *, in_solo=False):
    return [_unit_cell(m, where, in_solo=in_solo) for m in _INNER.finditer(s)]


def _line_cells(body, where):
    """一行正文 → [(格字段, 分道)]，读序；分道 main／solo／a／b。"""
    out = []
    for u in _UNIT.finditer(body):
        if u.group("jz") is not None:
            first, sep, second = u.group("jz").partition("|")
            if sep and not second:
                raise FormatError(f"{where}: 夹注左行（| 后）是空的；只有右行的写 <字>，不写 |")
            if sep and not first:
                # 只有左行（b）的一段写 `<|字>`（2026-12-22，CV2 左行单行小注去假 a 格；spec 03 §三·4）
                out += [(c, "b") for c in _inner(second, where)]
            elif sep:
                out += [(c, "a") for c in _inner(first, where)] + [(c, "b") for c in _inner(second, where)]
            else:
                # 单边夹注 `<x>`：分不出左右（记 j），lines 口径记 a，cv 口径看 cord 的 key 后缀
                out += [(c, "j") for c in _inner(first, where)]
        elif u.group("dj") is not None:
            if (u.group("djattr") or "") != SOLO_ATTR:
                raise FormatError(f"{where}: 单行小注属性不是 {SOLO_ATTR}：{u.group(0)!r}")
            out += [(c, "solo") for c in _inner(u.group("dj"), where, in_solo=True)]
        else:
            out.append((_unit_cell(u, where), "main"))
    return out


def _lines_keys(page, col, raised, dots, cells):
    """旧 lines 口径的格位（= original_version.lines_slots）。"""
    g = (dots + 1) if dots else (-raised if raised else 1)
    keys = []
    k = 0
    while k < len(cells):
        lane = cells[k][1]
        if lane in ("a", "b", "j"):
            j = k
            while j < len(cells) and cells[j][1] in ("a", "b", "j"):
                j += 1
            na = sum(1 for _c, ln in cells[k:j] if ln != "b")
            nb = (j - k) - na
            keys += [f"{page}:{col}:{_adv(g, i)}a" for i in range(na)]
            keys += [f"{page}:{col}:{_adv(g, i)}b" for i in range(nb)]
            g = _adv(g, max(na, nb))
            k = j
        else:
            keys.append(f"{page}:{col}:{g}")
            g = _next_grid(g)
            k += 1
    return keys


def _cord_skeleton(cord):
    """cord → {页: (列号表, [格位 key…], {图 id: (列号, 列数)})}；列号表含没有字的列（cord.columns 与格位里
    出现过的列取并集）和图列（`marks.figure`），图块占住的其余列号不算。"""
    out = {}
    for p in cord.get("pages") or []:
        keys = [c["a"] for c in p.get("cells") or []]
        cols = {c["col"] for c in p.get("columns") or []}
        for a in keys:
            m = _KEY.match(a)
            if not m:
                raise FormatError(f"cord 格位 key 不对：{a!r}")
            cols.add(int(m.group(2)))
        figs = {m["fig"]: (int(m["col"]), m.get("span"))
                for m in p.get("marks") or [] if m.get("kind") == "figure"}
        for col, span in figs.values():
            cols.add(col)
            cols -= set(range(col + 1, col + (span or 1)))
        out[p["page"]] = (sorted(cols), keys, figs)
    return out


def parse_lines_md(text, cord=None):
    """分行稿全文（＋cord）→ char 的 `pages` 列表。给 cord 是 cv 口径（见模块头），不给是旧 lines 口径。"""
    pages, cur, lines_of = [], None, {}
    for ln, raw in enumerate(text.split("\n"), 1):
        if raw == "":
            continue
        if raw != raw.strip():
            raise FormatError(f"第 {ln} 行首尾有空白")
        pm = _PAGE.match(raw)
        if pm:
            if raw != f"<!-- p{pm.group(1)} -->":
                raise FormatError(f"第 {ln} 行页码写法不规范：{raw!r}")
            cur = {"page": int(pm.group(1)), "columns": []}
            pages.append(cur)
            lines_of[cur["page"]] = []
            continue
        if cur is None:
            raise FormatError(f"第 {ln} 行在第一个页码标记之前")
        tm = _TU_LINE.match(raw)
        if tm:                                           # 图列：单独一行 `::tu[说明]{id=…}`
            if not _FIG_ID.fullmatch(tm.group("id")):
                raise FormatError(f"第 {ln} 行：图列的 id {tm.group('id')!r} 不合 [a-z0-9][a-z0-9-]*")
            lines_of[cur["page"]].append((ln, None, None, tm.group("id")))
            continue
        if raw.startswith("::"):
            raise FormatError(f"第 {ln} 行：块级指令只认 `::tu[说明]{{id=…}}`：{raw!r}")
        mp = _PREFIX.match(raw)
        lines_of[cur["page"]].append((ln, len(mp.group(1)), len(mp.group(2)),
                                      _line_cells(raw[mp.end():], f"第 {ln} 行")))
    skel = _cord_skeleton(cord) if cord is not None else None
    if skel is not None and set(skel) != set(lines_of):
        raise FormatError(f"分行稿与 cord 的页不一致：只在分行稿 {sorted(set(lines_of) - set(skel))[:5]}，"
                          f"只在 cord {sorted(set(skel) - set(lines_of))[:5]}")
    for page in pages:
        pn = page["page"]
        items = lines_of[pn]
        fig_lines = [(i, x) for i, x in enumerate(items) if x[1] is None]
        lines_of[pn] = [x for x in items if x[1] is not None]
        if skel is None:
            # 旧 lines 口径：每行一列，图列也按一列数、不记 span
            all_cols, keys = list(range(1, len(items) + 1)), None
            fig_col = {i + 1: x[3] for i, x in fig_lines}
            cols_with_text = [c for c in all_cols if c not in fig_col]
            spans = {}
        else:
            all_cols, keys, cord_figs = skel[pn]
            fig_col, spans = {}, {}
            for i, (ln, _r, _d, fid) in fig_lines:
                if fid not in cord_figs:
                    raise FormatError(f"第 {ln} 行：图列 {fid} 在 cord p{pn} 的 marks.figure 里没有")
                col, span = cord_figs[fid]
                fig_col[col], spans[col] = fid, span
            if set(fig_col.values()) != set(cord_figs):
                raise FormatError(f"p{pn}: cord 有插图块 {sorted(set(cord_figs) - set(fig_col.values()))}，分行稿里没有 ::tu 行")
            seen = []
            for a in keys:
                c = int(_KEY.match(a).group(2))
                if not seen or seen[-1] != c:
                    if c in seen:
                        raise FormatError(f"p{pn}: cord 的格位不按列读序（列 {c} 断开）")
                    seen.append(c)
            cols_with_text = seen
            n_cells = sum(len(x[3]) for x in lines_of[pn])
            if len(cols_with_text) != len(lines_of[pn]) or n_cells != len(keys):
                raise FormatError(f"p{pn}: 分行稿 {len(lines_of[pn])} 行 {n_cells} 字，cord 有字的列 "
                                  f"{len(cols_with_text)} 列、{len(keys)} 格，对不上")
        text_col = dict(zip(cols_with_text, lines_of[pn]))
        if keys is not None:
            # 图列在分行稿里的位置要和列号读序对上：前面的字行数 = 列号更小的有字列数
            for i, (ln, _r, _d, fid) in fig_lines:
                col = next(c for c, f in fig_col.items() if f == fid)
                before = sum(1 for x in items[:i] if x[1] is not None)
                if before != sum(1 for c in cols_with_text if c < col):
                    raise FormatError(f"第 {ln} 行：图列 {fid}（第 {col} 列）在分行稿里的位置与 cord 列序对不上")
        ki = 0
        for col in all_cols:
            column = {"col": col}
            if col in fig_col:
                column["kind"] = "figure"
                if spans.get(col) is not None:
                    column["span"] = spans[col]
                column["fig"] = fig_col[col]
                column["cells"] = []
                page["columns"].append(column)
                continue
            if col not in text_col:
                column["kind"] = "blank"
                column["cells"] = []
                page["columns"].append(column)
                continue
            ln, raised, dots, cells = text_col[col]
            if raised:
                column["raised"] = raised
            if dots:
                column["lead_blank"] = dots
            if keys is None:
                ks = _lines_keys(pn, col, raised, dots, cells)
            else:
                ks = keys[ki:ki + len(cells)]
                ki += len(cells)
            out = []
            for (fields, lane), a in zip(cells, ks):
                m = _KEY.match(a)
                if keys is not None and (int(m.group(1)), int(m.group(2))) != (pn, col):
                    raise FormatError(f"第 {ln} 行：cord 格位 {a} 不在 p{pn} 第 {col} 列")
                sub = m.group(4)
                if lane == "solo":
                    if sub:
                        raise FormatError(f"第 {ln} 行：单行小注的格位 {a} 带了子列")
                elif lane == "main":
                    if sub:
                        raise FormatError(f"第 {ln} 行：正文的格位 {a} 带了子列，cord 和分行稿分道不一致")
                elif not sub or (lane != "j" and sub != lane):
                    raise FormatError(f"第 {ln} 行：夹注{'右' if lane == 'a' else '左' if lane == 'b' else ''}列的格位 {a} 子列不对")
                cell = {"a": a, "c": fields["c"]}
                if lane == "solo":
                    cell["lane"] = "solo"
                for k in ("lacuna", "guess"):
                    if fields.get(k):
                        cell[k] = True
                if fields.get("fig"):
                    cell["fig"] = fields["fig"]
                out.append(cell)
            column["cells"] = out
            page["columns"].append(column)
    return pages


# ── char 读取 ───────────────────────────────────────────────────────────

def cell_path(cell):
    """格的子列路径（格位末尾的 a／b，0–2 个字母；guji-format 02 §二，char v0.7 起可两层）。显式 lane 时按 lane 推一层。"""
    lane = cell.get("lane")
    if lane in ("main", "solo"):
        return ""
    m = _KEY.match(cell.get("a") or "")
    path = m.group(4) if m else ""
    if lane in ("jz_r", "jz_l") and not path:
        return "a" if lane == "jz_r" else "b"
    return path


def _has_nested(cells):
    return any(len(cell_path(c)) > 1 for c in cells)


def _nested_parts(cells, depth):
    """第 `depth` 层的一串格（读序）→ [("cell", 格) | ("seg", 右列格串, 左列格串)]：更深一层的连续段收成 seg；
    同一层里 b 之后又见 a 就是下一段（同 `_runs`）。"""
    out, i = [], 0
    while i < len(cells):
        p = cell_path(cells[i])
        if len(p) <= depth:
            out.append(("cell", cells[i]))
            i += 1
            continue
        j, seen_b = i, False
        while j < len(cells) and len(cell_path(cells[j])) > depth:
            ln = cell_path(cells[j])[depth]
            if ln == "a" and seen_b:
                break
            seen_b = seen_b or ln == "b"
            j += 1
        seg = cells[i:j]
        out.append(("seg", [c for c in seg if cell_path(c)[depth] == "a"], [c for c in seg if cell_path(c)[depth] == "b"]))
        i = j
    return out


def _nested_lines(cells, depth, alts):
    """分行稿：嵌套夹注写 `<右|左>`，逐层递归（同 cv／manager `guji_char_cord._nested_line`）。"""
    out = []
    for part in _nested_parts(cells, depth):
        if part[0] == "cell":
            out.append(_glyph(part[1], alts=alts))
        else:
            a, b = _nested_lines(part[1], depth + 1, alts), _nested_lines(part[2], depth + 1, alts)
            out.append(f"<{a}|{b}>" if a and b else f"<{a}{b}>")
    return "".join(out)


def _nested_tokens(cells, depth, alts):
    """rich：同上，但夹注不写 `|`，返回 [(片段, 字)]。"""
    toks = []
    for part in _nested_parts(cells, depth):
        if part[0] == "cell":
            toks.append((_glyph(part[1], alts=alts), part[1]["c"]))
        else:
            toks.append((_OPEN_JZ, ""))
            toks += _nested_tokens(part[1], depth + 1, alts) + _nested_tokens(part[2], depth + 1, alts)
            toks.append((_CLOSE_JZ, ""))
    return toks


def cell_lane(cell):
    """格的 lane：显式 `lane` 优先，否则按格位后缀 a／b 推出夹注，其余为 main。"""
    lane = cell.get("lane")
    if lane:
        return lane
    path = cell_path(cell)                # 两层子列按**外层**定这一格属于哪一行（6ba 在外层左行）
    if path.startswith("a"):
        return "jz_r"
    if path.startswith("b"):
        return "jz_l"
    return "main"


def iter_cells(char):
    """按读序逐格：(page, column, cell)。"""
    for page in char.get("pages") or []:
        for column in page.get("columns") or []:
            for cell in column.get("cells") or []:
                yield page, column, cell


from original_version import char_slots  # noqa: E402,F401  char → [(格位, 字)]，按读序

_ID_TYPE_SEG = {0: "Book", 2: "Collection", 3: "Work", 4: "Entity"}


def entity_href(e):
    """专名的站内链接 `book-index://<类>/<id>`（guji-format 05 §十一）：由 entity_id 拼，类段取 id 的类型位
    （base36 解出的 64 位整数第 59–61 位）；旧文件只有 target.href 时照用。与网站 guji-md.ts 的 entityHref 同规则。"""
    t = e.get("target") or {}
    eid = t.get("entity_id")
    if isinstance(eid, str) and eid:
        try:
            seg = _ID_TYPE_SEG.get((int(eid, 36) >> 59) & 7)
        except ValueError:
            seg = None
        if seg:
            return f"book-index://{seg}/{eid}"
    return t.get("href") or None


def _runs(cells):
    """一列的格 → [(kind, [cell…])]，kind 为 main／solo／jz；jz 一段 = 连续的 a 再连续的 b。"""
    runs = []
    for cell in cells:
        lane = cell_lane(cell)
        kind = "jz" if lane in ("jz_r", "jz_l") else lane
        if kind not in ("main", "solo", "jz"):
            raise FormatError(f"{cell['a']}: 不认识的 lane {lane!r}")
        if runs and runs[-1][0] == kind:
            if kind == "jz" and lane == "jz_r" and cell_lane(runs[-1][1][-1]) == "jz_l":
                runs.append((kind, [cell]))           # b 之后又来 a：新一段夹注
            else:
                runs[-1][1].append(cell)
        else:
            runs.append((kind, [cell]))
    return runs


def fig_alts(fig):
    """同章 fig.json → {图 id: 说明}；没有 fig.json 给 None（图片格写 □、图列不出）。"""
    if fig is None:
        return None
    return {f["id"]: f.get("alt") for f in fig.get("figures") or []}


def _tu(fid, alts, block=False):
    alt = alts.get(fid) or FIG_DEFAULT_ALT
    if any(ch in alt for ch in "[]{}\n"):
        raise FormatError(f"图 {fid} 的说明 {alt!r} 里有方括号、花括号或换行，写不进 :tu[…]")
    return f"{'::' if block else ':'}tu[{alt}]{{id={fid}}}"


def _glyph(cell, in_solo=False, alts=None):
    """一格在分行稿／rich 里的写法（同 cv `guji_char_cord._tok`）。"""
    if cell.get("fig") is not None:
        return cell["c"] if alts is None else _tu(cell["fig"], alts)
    # char v0.4：机器没给字的待审格（pending_reason 且 c 为 □）与阙文同写（guji-format 02 §4.8、03 §三）
    if cell.get("lacuna") or (cell.get("pending_reason") is not None and cell.get("c") == BOX):
        return BOX if in_solo else LACUNA
    if cell.get("zi") is not None:
        return f":zi[{cell['zi']}]"
    if cell.get("guess"):
        return f"□{{guess={cell['c']}}}"
    return cell["c"]


def _column_body(column, alts=None):
    out = []
    for kind, cells in _runs(column.get("cells") or []):
        if kind == "main":
            out.extend(_glyph(c, alts=alts) for c in cells)
        elif kind == "solo":
            out.append(":jz[" + "".join(_glyph(c, True, alts) for c in cells) + "]" + SOLO_ATTR)
        elif _has_nested(cells):
            out.append(_nested_lines(cells, 0, alts))
        else:
            a = "".join(_glyph(c, alts=alts) for c in cells if cell_lane(c) == "jz_r")
            b = "".join(_glyph(c, alts=alts) for c in cells if cell_lane(c) == "jz_l")
            # 两行都有 `<右|左>`；只有右行 `<右>`；只有左行 `<|左>`（2026-12-22 起，旧稿 `<左>` 仍可读，左右按 cord 键后缀定）
            out.append(f"<{a}|{b}>" if a and b else f"<{a}>" if a else f"<|{b}>")
    return "".join(out)


def _is_blank_column(column):
    return not column.get("cells")


def render_lines(char, fig=None):
    """char → 分行稿全文（末尾带换行）。没有字的列不出行（同 cv `char_to_lines_md`、现有 lines.md）。
    `fig` 是同章 fig.json：给了，图片格写 `:tu[…]`、图列出一行 `::tu[…]`；不给，图片格写 □、图列不出。"""
    alts = fig_alts(fig)
    out = []
    for page in char.get("pages") or []:
        out.append(f"<!-- p{page['page']} -->")
        for column in page.get("columns") or []:
            if column.get("kind") == "figure":
                if alts is not None:
                    out.append(_tu(column["fig"], alts, block=True))
                continue
            if _is_blank_column(column):
                continue
            out.append("^" * column.get("raised", 0) + "." * column.get("lead_blank", 0) + _column_body(column, alts))
    return "\n".join(out) + "\n"


# ── rich.md ─────────────────────────────────────────────────────────────

_OPEN_JZ, _CLOSE_JZ = "<", ">"


def _render_tokens(char, break_after, alts=None, info=None):
    """char → [(原文片段, 字)]，字为空串的是版面记号。口径同 cv reflow 后的段落拼接：
    夹注去掉 |；页码标记放在每页第一列前（没有字的页不出）；上一段夹注紧接下一段夹注、
    中间没有分段的，合成一条（cv reflow 的跨列夹注合并）。`break_after` 是分段处的字下标集合。
    `info` 给了就记下版面结构供标注判断「能不能嵌套」：`info["groups"]`＝[{s, t, parts: [(起, 止)…]}]，每条夹注／单行小注一组
    （parts＝能整段放进去的行：夹注右列、左列各一，单行小注一；再夹双行小注的夹注 parts 为空＝不可拆），
    `info["blocks"]`＝每个插图块前面已有的字数。"""
    toks = []
    groups = info.setdefault("groups", []) if info is not None else None
    blocks = info.setdefault("blocks", []) if info is not None else None
    idx = 0
    in_cell = None
    for page in char.get("pages") or []:
        first = True
        for column in page.get("columns") or []:
            if column.get("kind") == "figure":
                if alts is not None:                     # 插图块：单独成段，版面记号（不占字下标）
                    if first:
                        toks.append((f"<!-- p{page['page']} -->", ""))
                        first = False
                    toks.append((_tu(column["fig"], alts, block=True), ""))
                    if blocks is not None:
                        blocks.append(idx)
                continue
            if _is_blank_column(column):
                continue
            unit = (page["page"], column["tab"], *column["pos"][:2]) if column.get("kind") == "table" else None
            if unit != in_cell and idx:
                toks.append(("\n\n", ""))                # 表格：一个单元格一段（整表排成 :::table 另做）
            in_cell = unit
            if first:
                toks.append((f"<!-- p{page['page']} -->", ""))
                first = False
            for kind, cells in _runs(column["cells"]):
                if kind == "jz" and _has_nested(cells):
                    # 夹注里再夹双行小注（char v0.7）：外层段照旧可与上一条夹注合并，段内逐层写 < >
                    nt = _nested_tokens(cells, 0, alts)        # [<, …, >]
                    merged = bool(toks and toks[-1] == (_CLOSE_JZ, "") and (idx - 1) not in break_after)
                    if merged:
                        toks.pop()
                        nt = nt[1:]
                    n0 = idx
                    toks += nt
                    idx += sum(1 for _, ch in nt if ch)
                    if groups is not None:
                        if merged and groups:
                            groups[-1].update(t=idx - 1, parts=[])
                        else:
                            groups.append({"s": n0, "t": idx - 1, "parts": []})
                    continue
                merged = False
                if kind == "jz":
                    merged = bool(toks and toks[-1] == (_CLOSE_JZ, "") and (idx - 1) not in break_after)
                    if merged:
                        toks.pop()                       # 与上一条夹注合并
                    else:
                        toks.append((_OPEN_JZ, ""))
                    ordered = ([c for c in cells if cell_lane(c) == "jz_r"]
                               + [c for c in cells if cell_lane(c) == "jz_l"])
                elif kind == "solo":
                    toks.append((":jz[", ""))
                    ordered = cells
                else:
                    ordered = cells
                n0 = idx
                for c in ordered:
                    toks.append((_glyph(c, kind == "solo", alts), c["c"]))
                    idx += 1
                if groups is not None and kind in ("jz", "solo"):
                    na = sum(1 for c in ordered if cell_lane(c) == "jz_r") if kind == "jz" else len(ordered)
                    parts = [(n0, n0 + na - 1)] if na else []
                    if kind == "jz" and len(ordered) > na:
                        parts.append((n0 + na, idx - 1))
                    if merged and groups:
                        groups[-1]["t"] = idx - 1
                        groups[-1]["parts"] = groups[-1]["parts"] + parts
                    else:
                        groups.append({"s": n0, "t": idx - 1, "parts": parts})
                if kind == "jz":
                    toks.append((_CLOSE_JZ, ""))
                elif kind == "solo":
                    toks.append(("]" + SOLO_ATTR, ""))
    return toks


def _punct_order(p, off):
    """同一字上的先后（同 cv `punct_order`）：标题符最先，before 在 after 前、分段符最后；
    before 里《排在「后，after 里》排在最前。"""
    inner = (p["mark"] == "《") if p["pos"] == "before" else (p["mark"] != "》")
    return (off, p.get("kind") != "heading", p["pos"] != "before", p["kind"] == "break", inner)


def resolve_offsets(char, items, key):
    """伴生层条目的格位 → 字下标；`key(item)` 给出格位。对不上的抛 FormatError。"""
    pos = {a: i for i, (a, _c) in enumerate(char_slots(char))}
    out = []
    for i, it in enumerate(items):
        a = key(it)
        if a not in pos:
            raise FormatError(f"第 {i} 条的格位 {a!r} 不在 char 里")
        out.append(pos[a])
    return out


_ATTR_BAD = re.compile(r"[\s{}\[\]]")


def _ann_attrs(e):
    """标注条目 → `{type=… kind=… [role=…]}`；属性值带空白、花括号、方括号返回 None（写不进指令）。"""
    parts = []
    for k in ("type", "kind", "role"):
        v = e.get(k)
        if v is None and k == "role":
            continue
        if not isinstance(v, str) or not v or _ATTR_BAD.search(v):
            return None
        parts.append(f"{k}={v}")
    return "{" + " ".join(parts) + "}"


def _ann_spans(char, annotation, ents_span, break_after, info, stats):
    """标注层 → [{s, t, e, attrs}]：能照 spec/03 §四·8、syntax §18 写成 `:ann[…]{…}` 的（起止字下标含两端）。
    校验字对不上、起止倒了抛 FormatError（同专名：该册不出 rich）；与专名、夹注（含夹注的左右列）、插图块、分段或别的标注
    交叉、没法嵌套的不输出，记进 `stats["ann_dropped"]`＝[(标注 id, 原因)]；写出的数记 `stats["ann_written"]`。
    嵌套顺序：起点靠前的在外；起点相同终点靠后的在外；起止相同时 type、kind 字典序靠前的在外（专名在标注里面）。"""
    items = list((annotation or {}).get("annotations") or [])
    if not items:
        return []
    slots = char_slots(char)
    starts = resolve_offsets(char, items, lambda e: (e.get("anchor") or {}).get("start"))
    ends = resolve_offsets(char, items, lambda e: (e.get("anchor") or {}).get("end"))
    dropped = stats.setdefault("ann_dropped", []) if stats is not None else []
    cand = []
    for e, s0, t0 in zip(items, starts, ends):
        eid = e.get("id")
        if t0 < s0:
            raise FormatError(f"标注 {eid} 的终点 {e['anchor']['end']} 在起点 {e['anchor']['start']} 之前")
        got = "".join(c for _a, c in slots[s0:t0 + 1])
        if "text" in e and got != e["text"]:
            raise FormatError(f"标注 {eid} 校验字应为 {e['text']!r}，char 为 {got!r}")
        attrs = _ann_attrs(e)
        if attrs is None:
            dropped.append((eid, "type／kind／role 带空白或括号，写不进指令"))
            continue
        why = None
        if any(s0 <= b < t0 for b in break_after):
            why = "跨分段"
        elif any(s0 < b <= t0 for b in info.get("blocks", ())):
            why = "中间夹着插图块"
        else:
            for g in info.get("groups", ()):
                gs, gt = g["s"], g["t"]
                if t0 < gs or s0 > gt:
                    continue                                   # 不相交
                if s0 < gs and t0 > gt:
                    continue                                   # 整条夹注在标注里面
                if gs <= s0 and t0 <= gt and any(ps <= s0 and t0 <= pt for ps, pt in g["parts"]):
                    continue                                   # 在夹注的某一行里面
                why = "与夹注（或夹注的左右列）交叉"
                break
        if why is None:
            for es, et in ents_span:
                if et < s0 or t0 < es or (s0 <= es and et <= t0) or (es <= s0 and t0 <= et):
                    continue
                why = "与专名交叉"
                break
        if why:
            dropped.append((eid, why))
            continue
        cand.append({"s": s0, "t": t0, "e": e, "attrs": attrs})
    cand.sort(key=lambda a: (a["s"], -a["t"], str(a["e"].get("type")), str(a["e"].get("kind")), str(a["e"].get("id"))))
    kept = []
    for a in cand:
        bad = next((k for k in kept if not (k["t"] < a["s"] or a["t"] < k["s"] or (a["s"] >= k["s"] and a["t"] <= k["t"])
                                            or (k["s"] >= a["s"] and k["t"] <= a["t"]))), None)
        if bad is not None:
            dropped.append((a["e"].get("id"), f"与标注 {bad['e'].get('id')} 交叉"))
            continue
        kept.append(a)
    if stats is not None:
        stats["ann_written"] = len(kept)
    return kept


def render_rich(char, punct=None, entity=None, fig=None, annotation=None, stats=None):
    """char ＋ punct ＋ entity（＋ annotation）→ rich.md 全文（末尾带换行）。`fig` 同 `render_lines`；插图块单独成段。
    `annotation` 是同章标注层（NNN.annotation.json），每条写成 `:ann[被标的字]{type=… kind=… [role=…]}`（spec/03 §四·8）；
    `stats` 给个 dict，收标注的写出数与被丢的（原因）。没有标注层时输出与以前逐字节相同。"""
    slots = char_slots(char)
    puncts = list((punct or {}).get("punctuations") or [])
    p_off = resolve_offsets(char, puncts, lambda p: p.get("anchor"))
    for p, off in zip(puncts, p_off):
        if "pre_char" in p and slots[off][1] != p["pre_char"]:
            raise FormatError(f"标点 {p['anchor']} 校验字应为 {p['pre_char']!r}，char 为 {slots[off][1]!r}")
    order = sorted(range(len(puncts)), key=lambda k: _punct_order(puncts[k], p_off[k]))
    ents = list((entity or {}).get("entities") or [])
    e_s = resolve_offsets(char, ents, lambda e: (e.get("anchor") or {}).get("start"))
    e_e = resolve_offsets(char, ents, lambda e: (e.get("anchor") or {}).get("end"))
    for e, s, t in zip(ents, e_s, e_e):
        got = "".join(c for _a, c in slots[s:t + 1])
        if "text" in e and got != e["text"]:
            raise FormatError(f"实体 {e.get('id')} 校验字应为 {e['text']!r}，char 为 {got!r}")

    break_after = {p_off[k] for k in order if puncts[k]["kind"] == "break"}
    info = {}
    tokens = _render_tokens(char, break_after, fig_alts(fig), info)

    punct_map = {}
    for k in order:
        punct_map.setdefault(p_off[k], []).append(puncts[k])
    ent_starts, ent_ends = {}, {}
    for e, s, t in zip(ents, e_s, e_e):
        ent_starts[s] = e
        ent_ends[t] = e
    # 书名两层都记：与 work 实体同位的《》由实体包装出，这里跳过免得重出
    work_open = {s for e, s in zip(ents, e_s) if e["type"] == "work"}
    work_close = {t for e, t in zip(ents, e_e) if e["type"] == "work"}
    for k, ps in list(punct_map.items()):
        punct_map[k] = [p for p in ps
                        if not (p["mark"] == "《" and p["pos"] == "before" and k in work_open)
                        and not (p["mark"] == "》" and p["pos"] == "after" and k in work_close)]

    def linked(e):
        t = e.get("target") or {}
        return t.get("status") == "matched" and entity_href(e)

    # 相邻专名（spec/03 §四第 6 条）：两个以上非 work 专名紧挨、中间无字无标点，
    # 这一串里每个都写指令 `:zm[甲]`，带链接写 `[:zm[甲]](href)`；只看紧挨，不看 group
    def _punct_between(k):
        """第 k 格与第 k+1 格之间有无标点（含分段）"""
        return (any(p["pos"] == "after" for p in punct_map.get(k, ()))
                or any(p["pos"] == "before" for p in punct_map.get(k + 1, ())))

    adjacent = set()
    for t, e in ent_ends.items():
        n = ent_starts.get(t + 1)
        if (n is not None and e["type"] != "work" and n["type"] != "work"
                and not _punct_between(t)):
            adjacent.update((id(e), id(n)))

    def ent_open(e):
        if e["type"] == "work":
            return "《" + ("[" if linked(e) else "")
        if id(e) in adjacent:
            return "[:zm[" if linked(e) else ":zm["
        return "[/" if linked(e) else "/"

    def ent_close(e):
        if e["type"] == "work":
            return (f"]({entity_href(e)})" if linked(e) else "") + "》"
        if id(e) in adjacent:
            return f"]](" + entity_href(e) + ")" if linked(e) else "]"
        return f"/]({entity_href(e)})" if linked(e) else "/"

    ent_end_of = {id(e): t for e, t in zip(ents, e_e)}
    ent_start_of = {id(e): s0 for e, s0 in zip(ents, e_s)}
    anns = _ann_spans(char, annotation, list(zip(e_s, e_e)), break_after, info, stats)
    ann_starts = {}
    for a in anns:
        ann_starts.setdefault(a["s"], []).append(a)
    stack = []            # 眼下开着的 [结束字下标, 收尾串, 起点字下标]，内层在后

    out, pending_marks, pending_breaks = [], [], []

    def flush_marks(heading=None):
        # 版面记号的次序：先收小注（`>`、`]{…}`），再分段，再标题（`#`× 级别加空格，须在行首），再页码标记／开小注
        k = 0
        while k < len(pending_marks) and pending_marks[k][:1] in (">", "]"):
            k += 1
        out.extend(pending_marks[:k])
        out.extend(pending_breaks)
        if heading:
            if out and not out[-1].endswith("\n"):
                out.append("\n\n")   # 标题前没有分段符（校验器 F-OV-12 会报）：仍保证另起一行
            out.append(heading)
        for mk in pending_marks[k:]:
            if mk.startswith("::tu["):                   # 插图块（leaf 指令）须独占一行，前后空行
                if out and not out[-1].endswith("\n"):
                    out.append("\n\n")
                out.append(mk + "\n\n")
            else:
                out.append(mk)
        pending_marks.clear()
        pending_breaks.clear()

    pi = 0
    for orig, ch in tokens:
        if ch == "":
            pending_marks.append(orig)
            continue
        here = punct_map.get(pi, ())
        head = next((p for p in here if p.get("kind") == "heading"), None)
        flush_marks(head["mark"] + " " if head else None)
        for p in here:
            if p["pos"] == "before" and p.get("kind") != "heading":
                out.append("　" if p.get("kind") == "tab" else p["mark"])
        opens = []        # (-结束, 外层优先级, 开头串, 结束, 收尾串)：终点靠后的在外；同终点标注在专名外面，标注间 type、kind 字典序靠前的在外
        for a in ann_starts.get(pi, ()):
            opens.append((-a["t"], (0, str(a["e"].get("type")), str(a["e"].get("kind")), str(a["e"].get("id"))), ":ann[", a["t"], "]" + a["attrs"]))
        if pi in ent_starts:
            e = ent_starts[pi]
            opens.append((-ent_end_of[id(e)], (1,), ent_open(e), None, None))
        opens.sort(key=lambda o: (o[0], o[1]))
        for _n, _r, head, end, tail in opens:
            out.append(head)
            if end is not None:
                stack.append([end, tail, pi])
        out.append(orig)
        closing = [w for w in reversed(stack) if w[0] == pi]   # 内层先收
        e_close = ent_ends.get(pi)
        # 起点比专名晚的标注在专名里面，先收；起点相同或更早的在专名外面，专名先收
        for w in closing:
            if e_close is None or w[2] > ent_start_of[id(e_close)]:
                out.append(w[1])
                stack.remove(w)
        if e_close is not None:
            out.append(ent_close(e_close))
        for w in closing:
            if w in stack:
                out.append(w[1])
                stack.remove(w)
        for p in punct_map.get(pi, ()):
            if p["pos"] == "after":
                (pending_breaks if p["kind"] == "break" else out).append("　" if p["kind"] == "tab" else p["mark"])
        pi += 1
    flush_marks()
    return "".join(out) + "\n"


# ── pages.json（旧形态，cv 导出）→ cord ─────────────────────────────────

def _col_no(v):
    if isinstance(v, int):
        return v
    m = re.fullmatch(r"c(\d+)", str(v))
    if not m:
        raise FormatError(f"列号写法不认识：{v!r}")
    return int(m.group(1))


def pages_to_cord(pages_json, book_id, volume):
    """pages.json → cord：去掉字和 cv 内部字段，格位照抄 pages.json 的 cv 锚点（`a`），读序不变。
    pages.json 里格按字偏移 `o` 排序（同 cv `_cells_by_col`）。"""
    pages = []
    for p in pages_json["pages"]:
        page_no = p["page"]["index"] if isinstance(p.get("page"), dict) else p["page"]
        out = {"page": page_no}
        for key in ("image", "canvas", "producers"):
            if key in p:
                out[key] = p[key]
        # 没测出版框的区域（封面、扉页，box 为 null）不收：schema 要求有框
        regions = [{x: r[x] for x in ("id", "kind", "box", "rules") if x in r}
                   for r in p.get("regions") or [] if r.get("box") is not None]
        if regions:
            out["regions"] = regions
        if p.get("columns"):
            cols = []
            for c in p["columns"]:
                d = {"col": c["n"], "kind": c.get("kind", "body"), "box": c["box"]}
                if c.get("note"):
                    d["note"] = c["note"]
                cols.append(d)
            out["columns"] = cols
        cells = []
        for oc in sorted(p["cells"], key=lambda c: c["o"] if isinstance(c["o"], int) else c["o"][0]):
            if not oc.get("a"):
                raise FormatError(f"p{page_no} 字「{oc.get('c')}」没有锚点")
            # 格的身份以 char 的 u 为准（guji-format #36）：cord 不再写 cells[].id
            cells.append({"a": oc["a"], "box": oc["box"]})
        out["cells"] = cells
        if p.get("marks"):
            marks = []
            for m in p["marks"]:
                d = {x: v for x, v in m.items() if x != "by"}
                if "col" in d:
                    d["col"] = _col_no(d["col"])
                marks.append(d)
            out["marks"] = marks
        pages.append(out)
    return {"$schema": CORD_SCHEMA, "book_id": book_id, "volume": volume, "pages": pages}


CHAR_SCHEMA_FIG = "https://open-guji.org/schema/char/v0.3.json"


def make_char(pages, book_id, volume, version):
    """用了图片格或图列的写 char v0.3（spec 02 §4.7），否则照旧 v0.1。"""
    has_fig = any(col.get("kind") == "figure" or any("fig" in c for c in col.get("cells") or [])
                  for p in pages for col in p.get("columns") or [])
    return {"$schema": CHAR_SCHEMA_FIG if has_fig else CHAR_SCHEMA, "version": version, "book_id": book_id,
            "volume": volume, "pages": pages}

