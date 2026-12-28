# -*- coding: utf-8 -*-
"""表格（F-OV-22，guji-format 12）：结构、单元格框、制表符核对，和各处对 7 位列号、空短行的容忍。"""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "book-text"))
import annotation_check as AC  # noqa: E402
import cell_uid as CU  # noqa: E402
import check_punct_coverage as PC  # noqa: E402
import original_char as OC  # noqa: E402
import original_version as OV  # noqa: E402
import table_check as TC  # noqa: E402


def build(grid, size, extra=()):
    """grid：{(表格行, 表格列): [每短行的字串…]}；extra：放在表前的正文列字串。"""
    cols, u = [], 0
    for n, text in enumerate(extra, 1):
        cells = []
        for i, c in enumerate(text, 1):
            u += 1
            cells.append({"a": f"5:{n}:{i}", "u": u, "c": c})
        cols.append({"col": n, "cells": cells})
    for (s, k), lines in sorted(grid.items()):
        for ln, text in enumerate(lines, 1):
            col, cells = TC.col_id(1, (s, k, ln)), []
            for i, c in enumerate(text, 1):
                u += 1
                cells.append({"a": f"5:{col}:{i}", "u": u, "c": c})
            cols.append({"col": col, "kind": "table", "tab": 1, "pos": [s, k, ln], "cells": cells})
    char = {"$schema": TC.CHAR_V09, "version": "0.1.0", "u_max": u, "tables": [{"id": "t05-1", "parts": [{"page": 5}]}],
            "pages": [{"page": 5, "columns": cols, "tables": [{"tab": 1, "size": list(size)}]}]}
    cord = {"$schema": TC.CORD_V05, "pages": [{"page": 5, "cells": [{"a": x["a"], "box": [0, 0, 1, 1]} for c in cols for x in c["cells"]],
            "tables": [{"tab": 1, "box": [0, 0, 9, 9], "cells": [{"at": [s, k], "box": [0, 0, 1, 1]}
                                                               for s in range(1, size[0] + 1) for k in range(1, size[1] + 1)]}]}]}
    punct = {"$schema": TC.PUNCT_V05, "punctuations": TC.tabs(char)[0]}
    return char, cord, punct


GRID = {(1, 1): ["周公旦", "", "初封"], (1, 2): ["太公尚", "", "初封"], (1, 3): ["惡來"], (2, 1): ["伯禽"]}


def subs(ps):
    return [s for _m, s in ps]


def test_good_table_passes_everywhere():
    char, cord, punct = build(GRID, (2, 3), extra=["三代"])
    assert [p["mark"] for p in punct["punctuations"]] == ["\t", "\t"]
    assert TC.table_problems(char, cord, punct) == []
    assert CU.u_problems(char) == [] and CU.layer_u_problems(char, "punct", punct) == []
    assert OV.heading_problems(char, punct) == [] and AC.stack_problems(char) == []
    assert OV.anchor_mismatches(char, "punct", punct) == []


def test_missing_and_extra_tabs():
    char, cord, punct = build(GRID, (2, 3))
    p = copy.deepcopy(punct)
    gone = p["punctuations"].pop()
    assert subs(TC.table_problems(char, cord, p)) == [f"tab:{gone['anchor']}"]
    lone = char["pages"][0]["columns"][-1]["cells"][0]                 # 伯禽那格没有空行，不该有制表符
    p = copy.deepcopy(punct)
    p["punctuations"].append({"mark": "\t", "kind": "tab", "pos": "after", "anchor": lone["a"], "u": lone["u"], "pre_char": lone["c"]})
    assert subs(TC.table_problems(char, cord, p)) == [f"tab:{lone['a']}:extra"]


def test_manual_tab_allowed_only_in_ambiguous_cell():
    char, cord, punct = build({(1, 1): ["周公", "", "初封"], (1, 2): ["惡來"]}, (1, 2))
    assert punct["punctuations"] == []                                  # 整栏只有一格这样：算法不插
    x = char["pages"][0]["columns"][0]["cells"][-1]
    punct["punctuations"] = [{"mark": "\t", "kind": "tab", "pos": "after", "anchor": x["a"], "u": x["u"], "pre_char": x["c"]}]
    assert TC.table_problems(char, cord, punct) == []


def test_structure_problems():
    char, cord, punct = build(GRID, (2, 3))
    c = copy.deepcopy(char)
    c["pages"][0]["columns"][0]["col"] += 1
    assert subs(TC.table_problems(c, cord, punct)) == ["structure"]
    k = copy.deepcopy(cord)
    k["pages"][0]["tables"][0]["cells"].pop()
    assert subs(TC.table_problems(char, k, punct)) == ["structure"]
    del k["pages"][0]["tables"]
    assert subs(TC.table_problems(char, k, punct)) == ["cord_cells"]
    c = copy.deepcopy(char)
    c["$schema"] = CU.CHAR_V08
    assert subs(TC.table_problems(c, cord, punct)) == ["char_schema"]


def test_no_table_char_rejects_tab():
    char = {"$schema": CU.CHAR_V06, "u_max": 1, "pages": [{"page": 1, "columns": [{"col": 1, "cells": [{"a": "1:1:1", "u": 1, "c": "天"}]}]}]}
    assert TC.table_problems(char, None, {"punctuations": []}) == []
    p = {"$schema": TC.PUNCT_V05, "punctuations": [{"mark": "\t", "kind": "tab", "anchor": "1:1:1", "u": 1}]}
    assert subs(TC.table_problems(char, None, p)) == ["tab:1:1:1:where"]
    assert subs(OV.heading_problems(char, {"punctuations": [{"mark": "\t", "kind": "point", "anchor": "1:1:1"}]})) == ["tab:0"]


def test_schema_not_downgraded():
    char, _cord, punct = build(GRID, (2, 3))
    CU.set_top(char, char["u_max"])
    assert char["$schema"] == TC.CHAR_V09
    del punct["punctuations"][0]["u"]
    CU.number_layer(char, "punct", punct)
    assert punct["$schema"] == TC.PUNCT_V05


def test_coverage_counts_each_cell(tmp_path):
    import json
    grid = {(1, k): ["字" * 20] for k in range(1, 10)}                  # 合起来 180 字没有标点，一格只有 20
    char, _cord, punct = build(grid, (1, 9))
    (tmp_path / "05.char.json").write_text(json.dumps(char), encoding="utf8")
    (tmp_path / "05.punct.json").write_text(json.dumps(punct), encoding="utf8")
    assert PC.check_volume(str(tmp_path / "05")) == ([], [])
    char, _cord, punct = build({(1, 1): ["字" * 20] * 7}, (1, 1))       # 一格 140 字：只告警
    (tmp_path / "05.char.json").write_text(json.dumps(char), encoding="utf8")
    fails, warns = PC.check_volume(str(tmp_path / "05"))
    assert not fails and len(warns) == 1


def test_rich_one_paragraph_per_cell():
    char, _cord, punct = build(GRID, (2, 3), extra=["三代"])
    assert OC.render_rich(char, punct) == "<!-- p5 -->三代\n\n周公旦　初封\n\n太公尚　初封\n\n惡來\n\n伯禽\n"
    assert OC.render_lines(char) == "<!-- p5 -->\n三代\n周公旦\n初封\n太公尚\n初封\n惡來\n伯禽\n"


def test_punct_v05_keeps_one_entry_per_line(tmp_path):
    _char, _cord, punct = build(GRID, (2, 3))
    OV.dump_json(str(tmp_path / "p.json"), punct)
    assert len((tmp_path / "p.json").read_text(encoding="utf8").splitlines()) == 5 + len(punct["punctuations"])
