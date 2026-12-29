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
