"""publish-hold 与发布时 apply-hold 同一判法：行的册文件不在就拦；合并时 prune_for_merge 删掉这类行，已在的册行不动（12-28 data.yml 全量失败）。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import check_publish_hold as P  # noqa: E402

WS = "wsabc0xyz"


def _root(tmp_path, have, rows):
    r = str(tmp_path)
    os.makedirs(f"{r}/Book/x/y/z/{WS}/default", exist_ok=True)
    for v in have:
        open(f"{r}/Book/x/y/z/{WS}/default/{v}.char.json", "w").write("{}")
    json.dump(rows, open(f"{r}/publish-hold.json", "w"))
    return r


def _row(vol):
    return {"book": WS, "vol": vol, "reason": "t", "since": "2026-12-28"}


def test_row_without_file_fails_check(tmp_path):
    r = _root(tmp_path, ["01"], [_row("26")])
    assert any("26.char.json" in x for x in P.check(r))


def test_prune_removes_only_rows_without_file(tmp_path):
    r = _root(tmp_path, ["01", "02"], [_row("01"), _row("26"), _row("02"), _row("42")])
    assert P.prune_for_merge(r, dry_run=True) == [(WS, "26"), (WS, "42")]
    assert len(json.load(open(f"{r}/publish-hold.json"))) == 4        # dry_run 不写
    assert P.prune_for_merge(r) == [(WS, "26"), (WS, "42")]
    assert [x["vol"] for x in json.load(open(f"{r}/publish-hold.json"))] == ["01", "02"]
    assert P.check(r) == []                                           # 删完与发布判法一致：通过


def test_prune_book_dir_missing_and_no_file(tmp_path):
    r = str(tmp_path)
    assert P.prune_for_merge(r) == []                                 # 没有 publish-hold.json
    json.dump([_row("01")], open(f"{r}/publish-hold.json", "w"))
    assert P.prune_for_merge(r) == [(WS, "01")]                       # 书目录都没有
