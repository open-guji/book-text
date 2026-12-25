"""F-OV-20 叠格、F-OV-21 标注层（scripts/annotation_check.py）。"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import annotation_check as AC  # noqa: E402


def cell(a, c, u):
    return {"a": a, "c": c, "u": u}


def char(cells, schema=AC.CHAR_V08):
    return {"$schema": schema, "book_id": "988mhdsvsz", "volume": 3, "u_max": 99,
            "pages": [{"page": 27, "columns": [{"col": 7, "cells": cells}]}]}


# 27:7:4 增，27:7:5 圈十五（叠格），27:7:6 字
CELLS = [cell("27:7:4", "增", 4), cell("27:7:5.1", "十", 5), cell("27:7:5.2", "五", 6), cell("27:7:6", "字", 7)]


def ann(*entries):
    return {"$schema": AC.ANN_V01, "book_id": "988mhdsvsz", "volume": 3, "annotations": list(entries)}


def circle(**kw):
    e = {"id": "n00001", "type": "frame", "kind": "circle", "role": "stroke_count", "text": "十五",
         "anchor": {"start": "27:7:5.1", "end": "27:7:5.2"}, "u_start": 5, "u_end": 6}
    e.update(kw)
    return e


def subs(problems):
    return [s for _, s in problems]


# ── 叠格 ────────────────────────────────────────────────────────────────

def test_stack_ok():
    assert AC.stack_problems(char(CELLS)) == []


def test_no_stack_no_fuss():
    assert AC.stack_problems(char([cell("27:7:1", "甲", 1), cell("27:7:2a", "乙", 2)], "https://open-guji.org/schema/char/v0.6.json")) == []


def test_stack_needs_two():
    p = AC.stack_problems(char([cell("27:7:5.1", "十", 5), cell("27:7:6", "字", 7)]))
    assert any(s.startswith("single:") for s in subs(p))


def test_stack_must_start_at_1_and_be_contiguous():
    p = AC.stack_problems(char([cell("27:7:5.2", "五", 6), cell("27:7:5.3", "x", 7)]))
    assert any(s.startswith("seq:") for s in subs(p))
    p = AC.stack_problems(char([cell("27:7:5.1", "十", 5), cell("27:7:5.3", "五", 6)]))
    assert any(s.startswith("seq:") for s in subs(p))


def test_stack_mixed_with_bare():
    p = AC.stack_problems(char([cell("27:7:5", "十", 5), cell("27:7:5.1", "十", 6), cell("27:7:5.2", "五", 7)]))
    assert any(s.startswith("mixed:") for s in subs(p))


def test_stack_not_adjacent():
    p = AC.stack_problems(char([cell("27:7:5.1", "十", 5), cell("27:7:6", "字", 6), cell("27:7:5.2", "五", 7)]))
    assert any(s.startswith("gap:") for s in subs(p))


def test_stack_dup():
    p = AC.stack_problems(char([cell("27:7:5.1", "十", 5), cell("27:7:5.1", "五", 6)]))
    assert any(s.startswith("dup:") for s in subs(p))


def test_bad_suffix_keys():
    for a in ("27:7:5.0", "27:7:5.10", "27:7:5.", "27:7:5.1a", "27:7:5..1"):
        assert any(s.startswith("badkey:") for s in subs(AC.stack_problems(char([cell(a, "十", 5)])))), a


def test_stack_with_subcolumn():
    c = [cell("27:7:5a.1", "十", 5), cell("27:7:5a.2", "五", 6)]
    assert AC.stack_problems(char(c)) == []
    c = [cell("27:7:5ba.1", "十", 5), cell("27:7:5ba.2", "五", 6)]
    assert AC.stack_problems(char(c)) == []


def test_stack_schema_must_be_v08():
    p = AC.stack_problems(char(CELLS, "https://open-guji.org/schema/char/v0.7.json"))
    assert "schema" in subs(p)


def cord_of(boxes, schema=AC.CORD_V04):
    return {"$schema": schema, "pages": [{"page": 27, "cells": [{"a": a, "box": b} for a, b in boxes]}]}


def test_cord_ok_and_order_overlap():
    ok = cord_of([("27:7:5.1", [10, 100, 50, 40]), ("27:7:5.2", [10, 140, 50, 40])])
    assert AC.stack_cord_problems(char(CELLS), ok) == []
    up = cord_of([("27:7:5.1", [10, 140, 50, 40]), ("27:7:5.2", [10, 100, 50, 40])])
    assert any(s.startswith("order:") for s in subs(AC.stack_cord_problems(char(CELLS), up)))
    ov = cord_of([("27:7:5.1", [10, 100, 50, 60]), ("27:7:5.2", [10, 140, 50, 40])])
    assert any(s.startswith("overlap:") for s in subs(AC.stack_cord_problems(char(CELLS), ov)))
    nobox = cord_of([("27:7:5.1", [10, 100, 50, 40])])
    assert any(s.startswith("nobox:") for s in subs(AC.stack_cord_problems(char(CELLS), nobox)))
    old = cord_of([("27:7:5.1", [10, 100, 50, 40]), ("27:7:5.2", [10, 140, 50, 40])], "https://open-guji.org/schema/cord/v0.3.json")
    assert "cord_schema" in subs(AC.stack_cord_problems(char(CELLS), old))


# ── 笔画数 ──────────────────────────────────────────────────────────────

def test_stroke_value():
    good = {"二": 2, "九": 9, "十": 10, "十五": 15, "十九": 19, "二十": 20, "二十一": 21, "廿": 20, "廿一": 21, "卅": 30, "卅二": 32, "三十": 30}
    for t, v in good.items():
        assert AC.stroke_value(t) == v, t
    for t in ("", "一五", "十十", "二十二十", "增", "十五五", "〇", "五十五五", None, 15):
        assert AC.stroke_value(t) is None, t


# ── 标注层 ──────────────────────────────────────────────────────────────

def test_ann_ok():
    assert AC.annotation_problems(char(CELLS), ann(circle())) == []
    assert AC.annotation_warnings(char(CELLS), ann(circle())) == []


def test_ann_zeng_ok():
    e = circle(id="n00002", role="zeng", text="增", anchor={"start": "27:7:4", "end": "27:7:4"}, u_start=4, u_end=4)
    assert AC.annotation_problems(char(CELLS), ann(e)) == []


def test_ann_text_drift():
    p = AC.annotation_problems(char(CELLS), ann(circle(text="十六")))
    assert any(":text:drift" in s for s in subs(p))


def test_ann_u_missing_and_retired():
    p = AC.annotation_problems(char(CELLS), ann(circle(u_end=42)))
    assert any(s.endswith("u_end:missing") for s in subs(p))
    c = char(CELLS)
    c["u_retired"] = [{"u": 42, "gone": True}]
    p = AC.annotation_problems(c, ann(circle(u_end=42)))
    assert any("作废" in m for m, _ in p)


def test_ann_anchor_mismatch_u_wins():
    p = AC.annotation_problems(char(CELLS), ann(circle(anchor={"start": "27:7:5.1", "end": "27:7:6"})))
    assert any(s.endswith("u_end:anchor") for s in subs(p))


def test_ann_order():
    p = AC.annotation_problems(char(CELLS), ann(circle(u_start=6, u_end=5, anchor={"start": "27:7:5.2", "end": "27:7:5.1"})))
    assert any(s.endswith(":order") for s in subs(p))


def test_ann_overlap_same_kind_only():
    a = circle(id="n00001")
    b = circle(id="n00002", role="zeng", text="五字", anchor={"start": "27:7:5.2", "end": "27:7:6"}, u_start=6, u_end=7)
    p = AC.annotation_problems(char(CELLS), ann(a, b))
    assert any(s.startswith("overlap:") for s in subs(p))
    # 不同 kind 可以重叠
    sm = {"id": "n00002", "type": "frame", "kind": "shuming", "text": "五字", "anchor": {"start": "27:7:5.2", "end": "27:7:6"}, "u_start": 6, "u_end": 7}
    assert AC.annotation_problems(char(CELLS), ann(a, sm)) == []


def test_ann_registry():
    p = AC.annotation_problems(char(CELLS), ann(circle(type="seal")))
    assert any(s.endswith(":type") for s in subs(p))
    p = AC.annotation_problems(char(CELLS), ann(circle(kind="round")))
    assert any(s.endswith(":kind") for s in subs(p))
    sm = {"id": "n00001", "type": "frame", "kind": "shuming", "role": "stroke_count", "text": "十五", "anchor": {"start": "27:7:5.1", "end": "27:7:5.2"}, "u_start": 5, "u_end": 6}
    assert any(s.endswith(":role") for s in subs(AC.annotation_problems(char(CELLS), ann(sm))))
    assert any(s.endswith(":role") for s in subs(AC.annotation_problems(char(CELLS), ann(circle(role="other")))))
    other = {"id": "n00001", "type": "frame", "kind": "other", "text": "十五", "anchor": {"start": "27:7:5.1", "end": "27:7:5.2"}, "u_start": 5, "u_end": 6}
    assert any(s.endswith(":note") for s in subs(AC.annotation_problems(char(CELLS), ann(other))))
    assert AC.annotation_problems(char(CELLS), ann(dict(other, note="特殊框"))) == []


def test_ann_stroke_and_zeng_text():
    c = char([cell("27:7:5.1", "一", 5), cell("27:7:5.2", "五", 6)])
    p = AC.annotation_problems(c, ann(circle(text="一五")))
    assert any(s.endswith(":stroke") for s in subs(p))
    p = AC.annotation_problems(char(CELLS), ann(circle(role="zeng")))
    assert any(s.endswith(":zeng") for s in subs(p))
    big = char([cell("27:7:5.1", "九", 5), cell("27:7:5.2", "十", 6), cell("27:7:5.3", "九", 7)])
    e = circle(text="九十九", anchor={"start": "27:7:5.1", "end": "27:7:5.3"}, u_end=7)
    assert any(s.endswith(":stroke") for s in subs(AC.annotation_problems(big, ann(e))))   # 九十九解不成笔画数


# ── parts：跨列框（11 §3.2，2026-12-21 方案 A）──────────────────────────

def test_parts_ok_and_text_is_concat():
    cells = [cell("27:7:1a", "左", 1), cell("27:7:2a", "傳", 2), cell("27:8:1a", "成", 3), cell("27:8:2a", "字", 4)]
    e = {"id": "n00001", "type": "frame", "kind": "shuming", "text": "左傳成",
         "anchor": {"start": "27:7:1a", "end": "27:7:2a"}, "u_start": 1, "u_end": 2,
         "parts": [{"anchor": {"start": "27:8:1a", "end": "27:8:1a"}, "u_start": 3, "u_end": 3}]}
    assert AC.annotation_problems(char(cells), ann(e)) == []
    bad = dict(e, text="左傳")
    assert any("text" in s for s in subs(AC.annotation_problems(char(cells), ann(bad))))


def test_parts_overlap_or_backwards_is_error():
    cells = [cell("27:7:1a", "左", 1), cell("27:7:2a", "傳", 2), cell("27:8:1a", "成", 3)]
    e = {"id": "n00001", "type": "frame", "kind": "shuming", "text": "左傳傳",
         "anchor": {"start": "27:7:1a", "end": "27:7:2a"}, "u_start": 1, "u_end": 2,
         "parts": [{"anchor": {"start": "27:7:2a", "end": "27:7:2a"}, "u_start": 2, "u_end": 2}]}
    assert any("order" in s for s in subs(AC.annotation_problems(char(cells), ann(e))))


def test_frame_punct_warnings_inner_marks_in_split_frame():
    cs = [cell("27:7:4", "前", 1), cell("27:7:5", "漢", 2), cell("27:7:6", "賈", 3), cell("27:7:7", "誼", 4)]
    frame = {"id": "n00009", "type": "frame", "kind": "shuming", "text": "前漢賈誼", "anchor": {"start": "27:7:4", "end": "27:7:5"},
             "u_start": 1, "u_end": 2, "parts": [{"anchor": {"start": "27:7:6", "end": "27:7:7"}, "u_start": 3, "u_end": 4}]}
    pm = lambda mark, pos, u: {"mark": mark, "kind": "point", "pos": pos, "u": u}
    ok = {"punctuations": [pm("《", "before", 1), pm("》", "after", 4)]}
    bad = {"punctuations": [pm("《", "before", 1), pm("》", "after", 2), pm("》", "after", 4)]}
    a = ann(frame)
    assert AC.frame_punct_warnings(char(cs), a, ok) == []
    w = AC.frame_punct_warnings(char(cs), a, bad)
    assert len(w) == 1 and "27:7:5后》" in w[0][0]


# ── glyph（异体字形／磨损污渍，2026-12-25） ───────────────────────────────

def glyph(kind="variant", **kw):
    e = {"id": "n00002", "type": "glyph", "kind": kind, "text": "增",
         "anchor": {"start": "27:7:4", "end": "27:7:4"}, "u_start": 4, "u_end": 4, "source": "human:web"}
    e.update(kw)
    return e


def test_glyph_ok_both_kinds_on_one_cell():
    a = ann(glyph("variant"), glyph("worn", id="n00003"))
    assert AC.annotation_problems(char(CELLS), a) == []


def test_glyph_must_be_one_cell_no_role():
    bad = glyph(text="增十", anchor={"start": "27:7:4", "end": "27:7:5.1"}, u_end=5)
    assert "0:glyph_one" in subs(AC.annotation_problems(char(CELLS), ann(bad)))
    assert any(s.endswith(":role") for s in subs(AC.annotation_problems(char(CELLS), ann(glyph(role="zeng")))))
    assert any(s.endswith(":kind") for s in subs(AC.annotation_problems(char(CELLS), ann(glyph("square")))))
