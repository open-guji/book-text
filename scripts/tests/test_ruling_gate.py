import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import daily_merge as D  # noqa: E402

PIN = "a" * 40


def test_only_a_readable_check_of_this_pin_passes():
    ok = json.dumps({"head": PIN, "violations": []})
    assert D.ruling_check_problem(ok, PIN) == ""
    assert "没有" in D.ruling_check_problem(None, PIN)
    assert "读不懂" in D.ruling_check_problem("{", PIN)
    assert "不是本放行号" in D.ruling_check_problem(ok, "b" * 40)
    assert "哪本哪册" in D.ruling_check_problem(json.dumps({"head": PIN, "violations": [{"u": 1}]}), PIN)


def test_violating_volume_is_held_and_others_go_through():
    text = json.dumps({"head": PIN, "violations": [{"ws": "w", "vol": "002", "u": 7}, {"ws": "short", "book": "bk", "vol": "01", "u": 1},
                                                   {"ws": "w", "vol": "001", "u": 8}]})
    old = [{"ws": "w", "vols": ["001"], "why": "停收", "by": "x", "until": "y"}]
    got = {h["ws"]: h["vols"] for h in D.ruling_holds(text, old)}
    assert got == {"w": ["001", "002"], "bk": ["01"]} and old[0]["vols"] == ["001"]      # 不改原名单
    assert D.ruling_check_problem(text, PIN) == "" and D.ruling_holds(None, old) == old
    assert all(h["why"] and h["by"] and h["until"] for h in D.ruling_holds(text, []))


def test_hold_really_reverts_only_that_volume(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(D.merge_hold, "ROOT", root)
    base = "Book/a/b/c/wsabc/default"

    def git(*a):
        subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)

    def write(rel, text):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
            f.write(text)

    git("init", "-q", "-b", "main"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    write(f"{base}/001.char.json", "old1"); write(f"{base}/002.char.json", "old2")
    git("add", "-A"); git("commit", "-qm", "base"); git("checkout", "-q", "-b", "dev")
    write(f"{base}/001.char.json", "new1"); write(f"{base}/002.char.json", "new2")
    git("commit", "-qam", "dev")
    D.merge_hold.apply_hold(D.ruling_holds(json.dumps({"violations": [{"ws": "wsabc", "vol": "002"}]}), []), "main")
    read = lambda n: open(os.path.join(root, base, n), encoding="utf-8").read()  # noqa: E731
    assert (read("001.char.json"), read("002.char.json")) == ("new1", "old2")


def test_passed_and_listed_cells_show_up_in_notes():
    def cell(u, **kw):
        return {"ws": "w", "vol": "001", "u": u, "want": "祗", "got": "祇", **kw}
    text = json.dumps({"head": PIN, "violations": [cell(1)], "overridden": [cell(2, source="cmsg_abc")],
                       "listed": [cell(3, why="裁定未落已核.tsv")], "unverified": [cell(4, why="认不定")],
                       "deleted_ruled_cells": [{"ws": "w", "vol": "001", "u": 5, "want": "乙"}]})
    notes = D.ruling_check_notes(text, [{"ws": "w", "vols": ["001"]}])
    for u in (1, 2, 3, 4, 5):
        assert f"u{u}：" in notes
    assert "cmsg_abc" in notes and "u1：" not in D.ruling_check_notes(text)   # 没扣册就不说扣了
    assert D.ruling_check_notes(None) == ""
