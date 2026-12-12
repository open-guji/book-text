"""夹注里再夹双行小注（两字母子列 ba／bb，char v0.7，guji-format 02 §二）：分行稿、rich 的写法。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import original_char as C  # noqa: E402

KEYS = ["17:1:1", "17:1:2a", "17:1:3a", "17:1:4a", "17:1:5a", "17:1:6a", "17:1:2b",
        "17:1:3ba", "17:1:4ba", "17:1:5ba", "17:1:3bb", "17:1:4bb", "17:1:5bb", "17:1:6b", "17:1:7"]
CHAR = {"pages": [{"page": 17, "columns": [
    {"col": 1, "cells": [{"a": k, "c": c} for k, c in zip(KEYS, "正右右右右右沙一作涉又作妙達文")]},
    {"col": 2, "cells": [{"a": "17:2:1", "c": "甲"}, {"a": "17:2:2a", "c": "乙"}, {"a": "17:2:2b", "c": "丙"}]}]}]}


class NestedTest(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(C.render_lines(CHAR), "<!-- p17 -->\n正<右右右右右|沙<一作涉|又作妙>達>文\n甲<乙|丙>\n")

    def test_rich_reading_order(self):
        toks = C._render_tokens(CHAR, set())
        self.assertEqual("".join(t for t, _ in toks), "<!-- p17 -->正<右右右右右沙<一作涉又作妙>達>文甲<乙丙>")
        self.assertEqual("".join(ch for _, ch in toks), "正右右右右右沙一作涉又作妙達文甲乙丙")

    def test_lane_by_outer(self):
        self.assertEqual(C.cell_lane({"a": "17:1:3ba"}), "jz_l")
        self.assertEqual(C.cell_path({"a": "17:1:3ba"}), "ba")


if __name__ == "__main__":
    unittest.main()
