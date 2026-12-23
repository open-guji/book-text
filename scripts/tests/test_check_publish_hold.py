import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import check_publish_hold as C  # noqa: E402


def _repo(tmp_path):
    d = tmp_path / "Book" / "s" / "z" / "v" / "988g89tszv" / "default"
    d.mkdir(parents=True)
    (d / "09.char.json").write_text("{}", encoding="utf-8")
    return tmp_path


def _put(tmp_path, rows):
    (tmp_path / "publish-hold.json").write_text(json.dumps(rows), encoding="utf-8")


def test_missing_or_empty_ok(tmp_path):
    assert C.check(str(_repo(tmp_path))) == []
    _put(tmp_path, [])
    assert C.check(str(tmp_path)) == []


def test_good_row(tmp_path):
    _repo(tmp_path)
    _put(tmp_path, [{"book": "988g89tszv", "vol": "09", "reason": "等读回", "since": "2026-12-23", "until": "2026-12-30"}])
    assert C.check(str(tmp_path)) == []


def test_bad_rows(tmp_path):
    _repo(tmp_path)
    ok = {"book": "988g89tszv", "vol": "09", "reason": "r", "since": "2026-12-23"}
    for bad, key in [({**ok, "x": 1}, "不许有字段"), ({**ok, "since": "2026-13-01"}, "since"), ({**ok, "vol": "12"}, "char.json"),
                     ({**ok, "book": "zzzzzzzzzz"}, "没有目录"), ({**ok, "until": "2026-01-01"}, "until 早于")]:
        _put(tmp_path, [bad])
        assert any(key in p for p in C.check(str(tmp_path))), (bad, key)
    _put(tmp_path, [ok, ok])
    assert any("重复" in p for p in C.check(str(tmp_path)))
    (tmp_path / "publish-hold.json").write_text("{", encoding="utf-8")
    assert any("JSON" in p for p in C.check(str(tmp_path)))
