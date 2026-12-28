# -*- coding: utf-8 -*-
"""叠格与标注层的校验（guji-format 02 §二 叠格 v0.8、11 guji-annotation v0.1；2026-12-18）。

本模块只放纯函数，不读写文件，返回 [(说明, 子类)]，由 validate_text_format.py 调：

  F-OV-20  stack_problems(char)             叠格后缀 .n：从 .1 起连续、至少两项、相邻、不与无后缀并存；有叠格的章 $schema 写 char v0.8
           stack_cord_problems(char, cord)  叠格各自有框、框自上而下排、互不重叠；有叠格的 cord $schema 写 v0.4
  F-OV-21  annotation_problems(char, ann)   标注层（NNN.annotation.json）：形状与登记表、u 在 char 里、anchor 与 u 同格、
                                            text 等于 char 拼接、同 type＋kind 不重叠、stroke_count 的 text 能解成 1–60
           annotation_warnings(char, ann)   只警告：circle 框了超过一个格号（多半是误检）

叠格与标注都是新格式，没有存量：任何问题都按 HARD 报。
"""
from __future__ import annotations

import re

import cell_uid as CU

CHAR_V08 = "https://open-guji.org/schema/char/v0.8.json"
CHAR_V09 = "https://open-guji.org/schema/char/v0.9.json"   # 有表格的章，叠格照样可用
CORD_V04 = "https://open-guji.org/schema/cord/v0.4.json"
CORD_V05 = "https://open-guji.org/schema/cord/v0.5.json"
ANN_V01 = "https://open-guji.org/schema/annotation/v0.1.json"

# 格位 key：页:列:格[子列][.叠格]（02 §二）
KEY_RE = re.compile(r"^(\d+):(\d+):(-?[1-9]\d*)((?:[ab]{1,2})?)(?:\.([1-9]))?$")
ID_RE = re.compile(r"^n\d{5}$")

# 11 §3.3 登记表：type → kind → role（只有 frame＋circle 有 role）
TYPES = {"frame": {"circle": ("stroke_count", "zeng"), "shuming": (), "square": (), "other": ()},
         "glyph": {"variant": (), "worn": ()}}      # glyph：异体字形／磨损污渍，只框一个格（2026-12-25）
STROKE_MAX = 60

_DIGIT = {c: i for i, c in enumerate("一二三四五六七八九", 1)}
_TENS_SHORT = {"廿": "二十", "卅": "三十", "卌": "四十"}


def split_key(a):
    """格位 key → (基础 key, 叠格序号 或 None)；不合法返回 None。基础 key 即去掉 .n 的部分。"""
    m = KEY_RE.match(a) if isinstance(a, str) else None
    if not m:
        return None
    base = f"{m[1]}:{m[2]}:{m[3]}{m[4]}"
    return base, (int(m[5]) if m[5] else None)


def stroke_value(text):
    """圈里的笔画数文字 → 整数；解不出返回 None。一…九、十、十一…十九、二十…、廿、卅、卌。"""
    if not isinstance(text, str) or not text:
        return None
    for k, v in _TENS_SHORT.items():
        text = text.replace(k, v)
    if "十" in text:
        head, _, tail = text.partition("十")
        if "十" in tail or len(head) > 1 or len(tail) > 1:
            return None
        tens = 1 if not head else _DIGIT.get(head)
        ones = 0 if not tail else _DIGIT.get(tail)
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    return _DIGIT.get(text) if len(text) == 1 else None


# ── F-OV-20 叠格 ─────────────────────────────────────────────────────────

def stack_problems(char):
    """char 里叠格后缀的检查。返回 [(说明, 子类)]。"""
    out = []
    cells = CU.cells(char)
    groups = {}          # 基础 key → [(读序下标, 序号 或 None, 完整 key)]
    for i, c in enumerate(cells):
        a = c.get("a")
        if not isinstance(a, str) or "." not in a:
            groups.setdefault(a, []).append((i, None, a))
            continue
        sp = split_key(a)
        if sp is None:
            out.append((f"格位 key {a!r} 的叠格后缀不合法（只许 .1–.9，写在子列字母之后）", f"badkey:{a}"))
            continue
        groups.setdefault(sp[0], []).append((i, sp[1], a))
    has_stack = False
    for base, items in groups.items():
        stacked = [(i, n, a) for i, n, a in items if n is not None]
        if not stacked:
            continue
        has_stack = True
        if len(stacked) != len(items):
            out.append((f"格 {base} 既有无后缀的格又有叠格 {'、'.join(a for _, _, a in stacked)}（一个格号要么是单字、要么全是叠格）", f"mixed:{base}"))
            continue
        ns = [n for _, n, _ in stacked]
        if len(set(ns)) != len(ns):
            out.append((f"格 {base} 的叠格序号有重复：{ns}", f"dup:{base}"))
            continue
        if ns != list(range(1, len(ns) + 1)):
            out.append((f"格 {base} 的叠格序号须在读序里从 .1 起连续、不跳号，现为 {ns}", f"seq:{base}"))
        elif len(ns) < 2:
            out.append((f"格 {base} 只有 .1 一项：叠格至少两个字", f"single:{base}"))
        idx = [i for i, _, _ in stacked]
        if idx != list(range(idx[0], idx[0] + len(idx))):
            out.append((f"格 {base} 的叠格在读序里不相邻（中间夹了别的格）", f"gap:{base}"))
    if has_stack and char.get("$schema") not in (CHAR_V08, CHAR_V09):
        out.append((f"用了叠格后缀，$schema 应为 {CHAR_V08}，现为 {char.get('$schema')!r}", "schema"))
    return out


def stack_cord_problems(char, cord):
    """cord 里叠格各格的框：每个叠格各有一框、自上而下、互不重叠；cord 的 $schema 写 v0.4。返回 [(说明, 子类)]。"""
    out = []
    stacked = {}
    for c in CU.cells(char):
        sp = split_key(c.get("a")) if isinstance(c.get("a"), str) and "." in c["a"] else None
        if sp and sp[1] is not None:
            stacked.setdefault(sp[0], {})[sp[1]] = c["a"]
    boxes, cord_has = {}, False
    for pg in (cord or {}).get("pages") or []:
        for c in pg.get("cells") or []:
            if isinstance(c, dict) and isinstance(c.get("a"), str):
                boxes[c["a"]] = c.get("box")
                if "." in c["a"]:
                    cord_has = True
    if (stacked or cord_has) and (cord or {}).get("$schema") not in (CORD_V04, CORD_V05):
        out.append((f"cord 里有叠格，$schema 应为 {CORD_V04}，现为 {(cord or {}).get('$schema')!r}", "cord_schema"))
    for base, members in stacked.items():
        prev = None
        for n in sorted(members):
            a = members[n]
            b = boxes.get(a)
            if not (isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in b)):
                out.append((f"叠格 {a} 在 cord 里没有框（每个叠格各一框）", f"nobox:{a}"))
                prev = None
                continue
            if prev is not None:
                pa, pb = prev
                if b[1] < pb[1]:
                    out.append((f"叠格 {a} 的框在 {pa} 之上（框要自上而下排：.1 在最上）", f"order:{a}"))
                elif b[1] < pb[1] + pb[3]:
                    out.append((f"叠格 {pa} 与 {a} 的框重叠（须互不重叠）", f"overlap:{a}"))
            prev = (a, b)
    return out


# ── F-OV-21 标注层 ───────────────────────────────────────────────────────

def _range_cells(cells, i, j):
    return cells[i:j + 1]


def annotation_problems(char, ann):
    """NNN.annotation.json 对照同章 char 的检查。返回 [(说明, 子类)]。"""
    out = []
    if not isinstance(ann, dict):
        return [("不是 JSON 对象", "shape")]
    if ann.get("$schema") != ANN_V01:
        out.append((f"$schema={ann.get('$schema')!r}，应为 {ANN_V01!r}", "schema"))
    if ann.get("book_id") != (char or {}).get("book_id"):
        out.append((f"book_id={ann.get('book_id')!r} 与 char 的 {(char or {}).get('book_id')!r} 不一致", "book_id"))
    vol = ann.get("volume")
    if isinstance(vol, bool) or not isinstance(vol, int) or vol < 1 or vol != (char or {}).get("volume"):
        out.append((f"volume={vol!r} 与 char 的 {(char or {}).get('volume')!r} 不一致", "volume"))
    items = ann.get("annotations")
    if not isinstance(items, list):
        return out + [("annotations 不是数组", "annotations")]
    cells = CU.cells(char)
    idx = CU.u_index(char)
    retired = CU.retired_map(char)
    seen_ids = set()
    spans = {}       # (type, kind) → [(i, j, 条目 id)]
    for n, e in enumerate(items):
        if not isinstance(e, dict):
            out.append((f"annotations[{n}] 不是对象", f"{n}:type"))
            continue
        eid = e.get("id")
        tag = f"标注 {eid if isinstance(eid, str) else '#%d' % n}"
        if not isinstance(eid, str) or not ID_RE.match(eid):
            out.append((f"{tag} 的 id 须是 n＋五位数字", f"{n}:id"))
        elif eid in seen_ids:
            out.append((f"{tag} 的 id 重复（文件内唯一，发了不改、不复用）", f"{n}:id:dup"))
        else:
            seen_ids.add(eid)
        ty, kd, role = e.get("type"), e.get("kind"), e.get("role")
        if ty not in TYPES:
            out.append((f"{tag} 的 type={ty!r} 未登记（现只有 {'、'.join(TYPES)}；新类型先改规范 11 §3.3）", f"{n}:type"))
        elif kd not in TYPES[ty]:
            out.append((f"{tag} 的 kind={kd!r} 不在 {ty} 的登记里（{'、'.join(TYPES[ty])}）", f"{n}:kind"))
        else:
            if role is not None and role not in TYPES[ty][kd]:
                out.append((f"{tag} 的 role={role!r} 不合法：{ty}＋{kd} 的 role 只能是 {'、'.join(TYPES[ty][kd]) or '（不许写 role）'}", f"{n}:role"))
            if kd == "other" and not (isinstance(e.get("note"), str) and e["note"]):
                out.append((f"{tag} kind=other 必须写 note", f"{n}:note"))
        if ty == "glyph" and (e.get("parts") or e.get("u_start") != e.get("u_end")):
            out.append((f"{tag} 是 glyph，只能框一个格（u_start＝u_end，不许 parts）", f"{n}:glyph_one"))
        text = e.get("text")
        if not isinstance(text, str) or not text:
            out.append((f"{tag} 缺校验字 text", f"{n}:text"))
            text = None
        anc = e.get("anchor")
        us, ue = e.get("u_start"), e.get("u_end")
        ok_u = True
        for nm, u in (("u_start", us), ("u_end", ue)):
            if isinstance(u, bool) or not isinstance(u, int) or u < 1:
                out.append((f"{tag} 的 {nm}={u!r} 不是正整数", f"{n}:{nm}:type"))
                ok_u = False
            elif u not in idx:
                why = "已在 u_retired 里作废（标注失效，须改锚点或删除）" if u in retired else "在 char 里没有"
                out.append((f"{tag} 的 {nm}={u} {why}", f"{n}:{nm}:missing"))
                ok_u = False
        if not isinstance(anc, dict) or not isinstance(anc.get("start"), str) or not isinstance(anc.get("end"), str):
            out.append((f"{tag} 缺 anchor.start／anchor.end", f"{n}:anchor"))
        elif ok_u:
            for nm, u, a in (("u_start", us, anc["start"]), ("u_end", ue, anc["end"])):
                if idx[u][1] != a:
                    out.append((f"{tag} 的 {nm}={u} 是格 {idx[u][1]}，与 anchor 的 {a} 不是同一格（以 u 为准）", f"{n}:{nm}:anchor"))
        if not ok_u:
            continue
        i, j = idx[us][0], idx[ue][0]
        if j < i:
            out.append((f"{tag} 的 u_end={ue} 在 u_start={us} 之前（读序倒了）", f"{n}:order"))
            continue
        joined = "".join(c.get("c") if isinstance(c.get("c"), str) else "" for c in _range_cells(cells, i, j))
        segs = [(i, j)]
        parts_ok = True
        for m, q in enumerate(e.get("parts") or []):          # 跨列框其余各片（11 §3.2 parts，2026-12-21）：每片各自连续、读序递增、不重叠
            qa, qb = (q or {}).get("u_start"), (q or {}).get("u_end")
            qanc = (q or {}).get("anchor")
            if qa not in idx or qb not in idx or not isinstance(qanc, dict):
                out.append((f"{tag} 的 parts[{m}] u_start／u_end 在 char 里没有或缺 anchor", f"{n}:parts:{m}"))
                parts_ok = False
                break
            if idx[qa][1] != qanc.get("start") or idx[qb][1] != qanc.get("end"):
                out.append((f"{tag} 的 parts[{m}] anchor 与 u 不是同一格（以 u 为准）", f"{n}:parts:{m}:anchor"))
            qi, qj = idx[qa][0], idx[qb][0]
            if qj < qi or qi <= segs[-1][1]:
                out.append((f"{tag} 的 parts[{m}] 读序倒了或与前一片重叠", f"{n}:parts:{m}:order"))
                parts_ok = False
                break
            segs.append((qi, qj))
            joined += "".join(c.get("c") if isinstance(c.get("c"), str) else "" for c in _range_cells(cells, qi, qj))
        if text is not None and parts_ok and joined != text:
            out.append((f"{tag} 的 text={text!r} 与 char 里 {idx[us][1]}～{idx[ue][1]}{'（含 parts 各片）' if len(segs) > 1 else ''} 的字 {joined!r} 不符（锚点漂移）", f"{n}:text:drift"))
        if ty in TYPES and kd in TYPES.get(ty, {}):
            for si, sj in segs:
                spans.setdefault((ty, kd), []).append((si, sj, eid if isinstance(eid, str) else f"#{n}"))
            if role == "stroke_count":
                v = stroke_value(text)
                if v is None or not 1 <= v <= STROKE_MAX:
                    out.append((f"{tag} role=stroke_count 的 text={text!r} 解不成 1–{STROKE_MAX} 的笔画数", f"{n}:stroke"))
            elif role == "zeng" and text != "增":
                out.append((f"{tag} role=zeng 的 text 须是「增」，现为 {text!r}", f"{n}:zeng"))
    for (ty, kd), lst in spans.items():
        lst.sort()
        hi_j, hi_id = -1, None
        for i, j, eid in lst:
            if i <= hi_j:
                out.append((f"同为 {ty}＋{kd} 的标注 {hi_id} 与 {eid} 重叠（同一个字不能同时在两个{kd}里）", f"overlap:{hi_id}:{eid}"))
            if j > hi_j:
                hi_j, hi_id = j, eid
    return out


def annotation_warnings(char, ann):
    """只警告不拦：circle 通常只框 1 个格号（含叠格），超过多半是误检。返回 [(说明, 子类)]。"""
    out = []
    if not isinstance(ann, dict) or not isinstance(ann.get("annotations"), list):
        return out
    cells = CU.cells(char)
    idx = CU.u_index(char)
    for n, e in enumerate(ann["annotations"]):
        if not (isinstance(e, dict) and e.get("type") == "frame" and e.get("kind") == "circle"):
            continue
        us, ue = e.get("u_start"), e.get("u_end")
        if us not in idx or ue not in idx or idx[ue][0] < idx[us][0]:
            continue
        bases = {(split_key(c.get("a")) or (c.get("a"), None))[0] for c in cells[idx[us][0]:idx[ue][0] + 1]}
        if len(bases) > 1:
            out.append((f"标注 {e.get('id', '#%d' % n)} 是 circle，却框了 {len(bases)} 个格号（{idx[us][1]}～{idx[ue][1]}），多半是误检", f"{n}:circle_wide"))
    return out


_BOOK_MARKS = "《》〈〉"


def frame_punct_warnings(char, ann, punct):
    """只警告不拦：断开的书名框（带 parts）里不该残留书名号。

    框被版面隔成几片时，标点常按 char 读序切碎，框里留下孤立的 》《。规则：框内（各片的格）除首片首格之前的
    《／〈、末片末格之后的》／〉外，不应再有书名号；确是「两书名同框」（禮／禮運、荀子／仲尼篇）的，人看过后可保留。
    返回 [(说明, 子类)]。
    """
    out = []
    if not (isinstance(ann, dict) and isinstance(ann.get("annotations"), list) and isinstance(punct, dict)):
        return out
    cells = CU.cells(char)
    idx = CU.u_index(char)
    marks = {}
    for m in punct.get("punctuations") or []:
        if isinstance(m, dict) and m.get("kind", "point") == "point" and m.get("mark") in _BOOK_MARKS:
            marks.setdefault(m.get("u"), []).append(m)
    for n, e in enumerate(ann["annotations"]):
        if not (isinstance(e, dict) and e.get("type") == "frame" and e.get("kind") == "shuming" and e.get("parts")):
            continue
        pieces = [(e.get("u_start"), e.get("u_end"))] + [(p.get("u_start"), p.get("u_end")) for p in e["parts"] if isinstance(p, dict)]
        if any(a not in idx or b not in idx or idx[b][0] < idx[a][0] for a, b in pieces):
            continue
        first_u, last_u = pieces[0][0], pieces[-1][1]
        inner = []
        for a, b in pieces:
            for c in cells[idx[a][0]:idx[b][0] + 1]:
                for m in marks.get(c.get("u"), []):
                    boundary = (m["mark"] in "《〈" and m.get("pos") == "before" and c.get("u") == first_u) or \
                               (m["mark"] in "》〉" and m.get("pos") != "before" and c.get("u") == last_u)
                    if not boundary:
                        inner.append(f"{c.get('a')}{'前' if m.get('pos') == 'before' else '后'}{m['mark']}")
        if inner:
            out.append((f"断开的书名框 {e.get('id', '#%d' % n)}（{e.get('text')}）里有书名号残留：{'、'.join(inner)}；"
                        f"整框应只有首尾一对，确是两书名同框的请人核后保留", f"{n}:frame_inner_marks"))
    return out
