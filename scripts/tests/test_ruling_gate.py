import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import daily_merge as D  # noqa: E402

PIN = "a" * 40


def test_only_a_clean_check_of_this_pin_passes():
    ok = json.dumps({"head": PIN, "violations": []})
    assert D.ruling_check_problem(ok, PIN) == ""
    assert "没有" in D.ruling_check_problem(None, PIN)
    assert "读不懂" in D.ruling_check_problem("{", PIN)
    assert "不是本放行号" in D.ruling_check_problem(ok, "b" * 40)
    bad = json.dumps({"head": PIN, "violations": [{"ws": "w", "vol": "001", "u": 7, "want": "祗", "got": "祇"}]})
    assert "u7" in D.ruling_check_problem(bad, PIN)
    assert D.ruling_check_problem(bad, PIN, [{"ws": "w", "vols": ["001"]}]) == ""        # 暂缓册不进 main，不挡


def test_passed_and_listed_cells_show_up_in_notes():
    def cell(u, **kw):
        return {"ws": "w", "vol": "001", "u": u, "want": "祗", "got": "祇", **kw}
    text = json.dumps({"head": PIN, "violations": [cell(1)], "overridden": [cell(2, source="cmsg_abc")],
                       "listed": [cell(3, why="裁定未落已核.tsv")], "unverified": [cell(4, why="认不定")],
                       "deleted_ruled_cells": [{"ws": "w", "vol": "001", "u": 5, "want": "乙"}]})
    notes = D.ruling_check_notes(text, [{"ws": "w", "vols": ["001"]}])
    for u in (1, 2, 3, 4, 5):
        assert f"u{u}：" in notes
    assert "cmsg_abc" in notes and "u1：" not in D.ruling_check_notes(text)   # 不在暂缓册的违例不归“略过”
    assert D.ruling_check_notes(None) == ""
