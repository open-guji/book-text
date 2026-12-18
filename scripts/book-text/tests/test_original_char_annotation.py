# -*- coding: utf-8 -*-
"""rich.md 输出标注层 `:ann[…]{…}`（guji-format spec/03 §四·8、syntax §18）与叠格 `.n` 键的 lines↔char 往返。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import original_char as C  # noqa: E402

# 27 页 7 列：甲 乙 丙 十(.1) 五(.2) 丁 戊
CELLS = [("27:7:1", "甲"), ("27:7:2", "乙"), ("27:7:3", "丙"), ("27:7:4", "丁"),
         ("27:7:5.1", "十"), ("27:7:5.2", "五"), ("27:7:6", "戊")]
CHAR = {"pages": [{"page": 27, "columns": [{"col": 7, "cells": [{"a": a, "c": c} for a, c in CELLS]}]}]}
CIRCLE = {"id": "n00001", "type": "frame", "kind": "circle", "role": "stroke_count", "text": "十五",
          "anchor": {"start": "27:7:5.1", "end": "27:7:5.2"}}


def ann(*items):
    return {"version": "0.1.0", "annotations": list(items)}


def mk(i, kind, a, b, text, **kw):
    return dict({"id": f"n{i:05d}", "type": "frame", "kind": kind, "text": text, "anchor": {"start": a, "end": b}}, **kw)


class TestAnnRich(unittest.TestCase):
    def test_stacked_circle(self):
        stats = {}
        got = C.render_rich(CHAR, None, None, None, ann(CIRCLE), stats)
        self.assertEqual(got, "<!-- p27 -->甲乙丙丁:ann[十五]{type=frame kind=circle role=stroke_count}戊\n")
        self.assertEqual(stats["ann_written"], 1)

    def test_no_annotation_unchanged(self):
        self.assertEqual(C.render_rich(CHAR), C.render_rich(CHAR, None, None, None, None))
        self.assertEqual(C.render_rich(CHAR), "<!-- p27 -->甲乙丙丁十五戊\n")

    def test_punct_outside(self):
        p = {"version": "0.1.0", "punctuations": [
            {"mark": "「", "kind": "point", "pos": "before", "anchor": "27:7:5.1", "pre_char": "十"},
            {"mark": "」", "kind": "point", "pos": "after", "anchor": "27:7:5.2", "pre_char": "五"}]}
        got = C.render_rich(CHAR, p, None, None, ann(CIRCLE))
        self.assertIn("「:ann[十五]{type=frame kind=circle role=stroke_count}」", got)

    def test_text_mismatch_raises(self):
        bad = dict(CIRCLE, text="十六")
        with self.assertRaises(C.FormatError):
            C.render_rich(CHAR, None, None, None, ann(bad))

    def test_nested_with_work_entity(self):
        ent = {"version": "0.1.0", "entities": [
            {"id": "e1", "type": "work", "text": "乙丙", "anchor": {"start": "27:7:2", "end": "27:7:3"},
             "target": {"status": "new_candidate"}}]}
        a = mk(2, "shuming", "27:7:2", "27:7:3", "乙丙")
        got = C.render_rich(CHAR, None, ent, None, ann(a))
        self.assertIn(":ann[《乙丙》]{type=frame kind=shuming}", got)
        # 标注更宽：专名在里面
        b = mk(3, "square", "27:7:1", "27:7:3", "甲乙丙")
        got = C.render_rich(CHAR, None, ent, None, ann(b))
        self.assertIn(":ann[甲《乙丙》]{type=frame kind=square}", got)
        # 专名更宽：标注在里面
        c = mk(4, "square", "27:7:2", "27:7:2", "乙")
        got = C.render_rich(CHAR, None, ent, None, ann(c))
        self.assertIn("《:ann[乙]{type=frame kind=square}丙》", got)

    def test_nested_annotations(self):
        outer = mk(5, "square", "27:7:1", "27:7:3", "甲乙丙")
        inner = mk(6, "circle", "27:7:2", "27:7:2", "乙")
        same1 = mk(7, "circle", "27:7:4", "27:7:4", "丁")
        same2 = mk(8, "shuming", "27:7:4", "27:7:4", "丁")
        got = C.render_rich(CHAR, None, None, None, ann(inner, outer, same2, same1))
        self.assertEqual(got, "<!-- p27 -->:ann[甲:ann[乙]{type=frame kind=circle}丙]{type=frame kind=square}"
                              ":ann[:ann[丁]{type=frame kind=shuming}]{type=frame kind=circle}十五戊\n")

    def test_crossing_dropped_and_counted(self):
        ent = {"version": "0.1.0", "entities": [
            {"id": "e1", "type": "work", "text": "乙丙", "anchor": {"start": "27:7:2", "end": "27:7:3"},
             "target": {"status": "new_candidate"}}]}
        cross_ent = mk(1, "square", "27:7:1", "27:7:2", "甲乙")          # 与专名交叉
        a = mk(2, "square", "27:7:4", "27:7:5.1", "丁十")
        b = mk(3, "circle", "27:7:5.1", "27:7:5.2", "十五")              # 与 a 交叉（起点靠前的 a 留下）
        stats = {}
        got = C.render_rich(CHAR, None, ent, None, ann(cross_ent, a, b), stats)
        self.assertEqual(got, "<!-- p27 -->甲《乙丙》:ann[丁十]{type=frame kind=square}五戊\n")
        self.assertEqual(stats["ann_written"], 1)
        self.assertEqual(dict(stats["ann_dropped"]), {"n00001": "与专名交叉", "n00003": "与标注 n00002 交叉"})

    def test_cross_break_and_jz_dropped(self):
        p = {"version": "0.1.0", "punctuations": [
            {"mark": "\n\n", "kind": "break", "pos": "after", "anchor": "27:7:2", "pre_char": "乙"}]}
        a = mk(9, "square", "27:7:2", "27:7:3", "乙丙")
        stats = {}
        C.render_rich(CHAR, p, None, None, ann(a), stats)
        self.assertEqual(stats["ann_dropped"][0][0], "n00009")

    def test_jz_group(self):
        ch = C.make_char(C.parse_lines_md("<!-- p1 -->\n甲<乙丙|丁戊>己庚\n"), "bk", 1, "0.1.0")
        def a(i, s0, e0, text):
            return mk(i, "square", s0, e0, text)
        stats = {}
        got = C.render_rich(ch, None, None, None, ann(a(1, "1:1:2a", "1:1:2a", "乙")), stats)      # 夹注某一列里
        self.assertEqual(got, "<!-- p1 -->甲<:ann[乙]{type=frame kind=square}丙丁戊>己庚\n")
        got = C.render_rich(ch, None, None, None, ann(a(2, "1:1:1", "1:1:5", "甲乙丙丁戊己庚")), stats)   # 整条夹注在里面
        self.assertEqual(got, "<!-- p1 -->:ann[甲<乙丙丁戊>己庚]{type=frame kind=square}\n")
        stats = {}
        C.render_rich(ch, None, None, None, ann(a(3, "1:1:2a", "1:1:2b", "乙丙丁")), stats)         # 跨左右列
        self.assertEqual(stats["ann_dropped"][0][0], "n00003")

    def test_bad_attr_dropped(self):
        a = mk(10, "sq uare", "27:7:1", "27:7:1", "甲")
        stats = {}
        got = C.render_rich(CHAR, None, None, None, ann(a), stats)
        self.assertEqual(got, C.render_rich(CHAR))
        self.assertEqual(len(stats["ann_dropped"]), 1)


class TestStackedRoundTrip(unittest.TestCase):
    def test_lines_to_char_with_stacked_cord(self):
        cord = {"pages": [{"page": 27, "cells": [{"a": a} for a, _c in CELLS]}]}
        lines = C.render_lines(CHAR)
        self.assertEqual(lines, "<!-- p27 -->\n甲乙丙丁十五戊\n")
        rows = C.parse_lines_md(lines, cord)
        char = C.make_char(rows, "bk", 1, "0.1.0")
        cells = [(c["a"], c["c"]) for _p, _col, c in C.iter_cells(char)]
        self.assertEqual(cells, CELLS)


if __name__ == "__main__":
    unittest.main()
