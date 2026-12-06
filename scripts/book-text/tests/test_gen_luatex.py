# -*- coding: utf-8 -*-
"""單測：gen_luatex.py（book-text original → luatex-cn .tex，GM5 排版研究原型）。

自造一頁：卷題一列、低兩格的正文列帶雙行夾注與人名、續列、提一格抬頭列；
標點有句號、逗號與分段。查 digital（逐列）與 full（分段）兩種輸出的關鍵命令。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import gen_luatex as G  # noqa: E402
import original_char as C  # noqa: E402

LINES_MD = "<!-- p3 -->\n子夏易傳十一卷\n..內府藏本<舊本題|卜子夏撰>王弼\n..續文\n.國初諸家\n"
PUNCT = {"punctuations": [
    {"anchor": "3:1:7", "mark": "", "kind": "break"},
    {"anchor": "3:2:6", "mark": "，", "kind": "point", "pos": "after"},
    {"anchor": "3:3:4", "mark": "；", "kind": "point", "pos": "after"},
    {"anchor": "3:4:5", "mark": "。", "kind": "point", "pos": "after"},
]}
ENTITY = {"entities": [
    {"id": "e1", "type": "people", "anchor": {"start": "3:2:11", "end": "3:3:4"}},
]}


def _layers():
    char = C.make_char(C.parse_lines_md(LINES_MD), "x", "01", "1.0.0")
    L = G.Layers(char, PUNCT, ENTITY)
    L.drop_book_brackets = True
    return char, L


class DigitalTest(unittest.TestCase):
    def test_columns(self):
        char, L = _layers()
        self.assertEqual(L.warn, [])
        tex = G.render_digital(char, L, ncol=9)
        lines = tex.splitlines()
        self.assertEqual(lines[0], "% p3")
        self.assertEqual(lines[1], "子夏易傳十一卷")
        # 低兩格 → \缩进[2]；夾注右列先讀；只出句讀；跨列人名每列各包一段
        self.assertTrue(lines[2].startswith(r"\缩进[2]內府藏本，\双列{\右小列{舊本題"), lines[2])
        self.assertIn(r"\左小列{卜子夏撰}", lines[2])
        self.assertTrue(lines[2].endswith(r"\专名号{王弼}"), lines[2])
        self.assertEqual(lines[3], r"\缩进[2]\专名号{續文}；")
        self.assertEqual(lines[4], r"\缩进[1]國初諸家。")
        self.assertEqual(len(lines), 1 + 9)           # 一頁補滿 9 列，末頁不出 \换半页
        self.assertNotIn(r"\换半页", tex)


    def test_chapter_marker_and_figure(self):
        char = C.make_char(C.parse_lines_md(LINES_MD), "x", "01", "1.0.0")
        punct = {"punctuations": PUNCT["punctuations"] + [
            {"anchor": "3:1:1", "mark": "#", "kind": "heading", "pos": "before", "label": "卷一　經部一"}]}
        L = G.Layers(char, punct, ENTITY)
        L.drop_book_brackets = True
        char["pages"][0]["columns"][3]["cells"][0]["fig"] = "f3-4-1"
        G.FIG_PATHS["f3-4-1"] = "/x/fig/01/f3-4-1.png"
        try:
            lines = G.render_digital(char, L, ncol=9).splitlines()
        finally:
            G.FIG_PATHS.clear()
        # 一級標題所在列開頭出 \章节标记：版心換卷名、葉碼重起
        self.assertEqual(lines[1], r"\章节标记{卷一　經部一}子夏易傳十一卷")
        self.assertTrue(lines[4].startswith(r"\缩进[1]\行内图{/x/fig/01/f3-4-1.png}"), lines[4])


class FullTest(unittest.TestCase):
    def test_paragraphs(self):
        char, L = _layers()
        tex = G.render_full(char, L)
        self.assertIn("子夏易傳十一卷%", tex)
        self.assertIn(r"\begin{段落}[indent=2]", tex)
        # 夾注合成一條；跨列的專名不斷開；提一格的列出 \抬头
        self.assertIn(r"內府藏本，\夹注{舊本題卜子夏撰}", tex)
        self.assertIn(r"\专名号{王弼續文}；", tex)
        self.assertIn(r"\抬头[-1]國初諸家。", tex)

    def test_judou(self):
        char, L = _layers()
        tex = G.render_full(char, L, judou=True, entity=False)
        self.assertIn("王弼續文；", tex)

    def test_heading_style(self):
        char = C.make_char(C.parse_lines_md(LINES_MD), "x", "01", "1.0.0")
        punct = {"punctuations": PUNCT["punctuations"] + [
            {"anchor": "3:1:1", "mark": "##", "kind": "heading", "pos": "before"},
            {"anchor": "3:1:7", "mark": "", "kind": "break"}]}
        L = G.Layers(char, punct, ENTITY)
        L.drop_book_brackets = True
        tex = G.render_full(char, L)
        self.assertIn(r"\section{子夏易傳十一卷}", tex)       # 二級標題走 luatex-cn 標題樣式
        tex = G.render_full(char, L, heading_style="paragraph")
        self.assertNotIn(r"\section", tex)


class MoreTest(unittest.TestCase):
    def test_detect_layout_and_spread(self):
        char, _L = _layers()
        self.assertEqual(G.detect_layout(char)[2], False)
        # 一张扫描图是整个对开叶：19 列 = 9 + 版心 + 9
        page = {"page": 1, "columns": [{"col": n, "cells": [{"a": f"1:{n}:1", "c": "字", "u": n}]}
                                       for n in range(1, 20)]}
        ncol, nchar, spread = G.detect_layout({"pages": [page]})
        self.assertEqual((ncol, nchar, spread), (9, 1, True))
        hs = list(G.halves({"pages": [page]}, None, 9))
        self.assertEqual([h[1] for h in hs], ["a", "b"])
        self.assertEqual([c["col"] for c in hs[1][2]], list(range(1, 10)))   # 左半叶列号从 1 起
        self.assertEqual([c["col"] for c in hs[0][3]], [10])                  # 版心列
        # 版式溢出：半叶 9 列，char 标了第 10 列
        self.assertEqual(G.layout_overflow({"pages": [page]}, 9, None, 9), [])
        self.assertEqual(G.layout_overflow({"pages": [page]}, 9), ["p1 第10、11、12、13、14、15、16、17、18、19列（版式 9 列）"])

    def test_script_norm_and_simp(self):
        char, _L = _layers()
        first = char["pages"][0]["columns"][0]["cells"][0]
        norm = {"items": [{"a": first["a"], "u": first.get("u"), "c": first["c"], "t": "孑"}]}
        try:
            n_norm, _ = G.apply_script(char, norm, "norm")
            self.assertEqual(n_norm, 1)
            self.assertEqual(G.cell_char(first), "孑")
        finally:
            G.GLYPH.clear()
        try:
            import opencc  # noqa: F401
        except ImportError:
            return
        try:
            G.apply_script(char, None, "simp")
            self.assertIn("续", "".join(G.cell_char(c) for _p, _c, c in C.iter_cells(char)))
        finally:
            G.GLYPH.clear()

    def test_select_chapters(self):
        index = {"chapters": [{"file": f, "char_file": f + ".char.json"} for f in ("01", "02", "03")]
                 + [{"file": "04"}]}
        self.assertEqual([c["file"] for c in G.select_chapters(index, "all")], ["01", "02", "03"])
        self.assertEqual([c["file"] for c in G.select_chapters(index, "01-02,03")], ["01", "02", "03"])
        with self.assertRaises(SystemExit):
            G.select_chapters(index, "04")

    def test_place_marks(self):
        try:
            G.set_place_marks("double")
            self.assertEqual(G.line_cmd({"type": "place"}), r"\地名号")
        finally:
            G.set_place_marks("single")
        self.assertEqual(G.line_cmd({"type": "place"}), r"\专名号")


if __name__ == "__main__":
    unittest.main()
