import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import check_jiazhu_order as C  # noqa: E402


def _char(suffixes):
    return {"pages": [{"page": 88, "columns": [{"col": 2, "cells": [{"a": f"88:2:{i + 1}{s if s != 'm' else ''}"} for i, s in enumerate(suffixes)]}]}]}


def test_flags_b_then_a_without_main():
    assert C.suspicious_columns(_char("aaabbbaaabbb"))[0][2] == "aaabbbaaabbb"      # 88:2 的样子


def test_separate_notes_with_main_between_ok():
    assert C.suspicious_columns(_char("aaabbbmaaabbb")) == []                       # 两条独立夹注，正常
    assert C.suspicious_columns(_char("mmaaabbbmm")) == []
