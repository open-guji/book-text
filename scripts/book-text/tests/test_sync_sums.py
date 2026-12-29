# -*- coding: utf-8 -*-
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import sync_sums  # noqa: E402


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _char(text, version):
    return {"version": version, "pages": [{"page": 1, "columns": [{"col": 1, "cells": [
        {"a": f"1:1:{i + 1}", "c": c} for i, c in enumerate(text)]}]}]}


def _repo(tmp_path):
    root = str(tmp_path)
    od = os.path.join(root, "Book", "a", "b", "c", "X", "original")
    _write(os.path.join(od, "index.json"), {"chapters": [
        {"n": 1, "file": "001", "text_version": "0.1.0", "punct_version": "0.1.0", "entity_version": "0.1.0"}]})
    _write(os.path.join(od, "001.char.json"), _char("陰陽說卦", "0.1.0"))
    _write(os.path.join(od, "001.punct.json"), {"version": "0.1.0", "text_version": "0.1.0", "punctuations": [
        {"anchor": "1:1:1", "pre_char": "陰", "mark": "，"}]})
    _write(os.path.join(od, "001.entity.json"), {"version": "0.1.0", "text_version": "0.1.0", "entities": [
        {"id": "e1", "type": "work", "text": "說卦", "anchor": {"start": "1:1:3", "end": "1:1:4"}}]})
    for cmd in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *cmd], cwd=root, check=True)
    return root, od


def _load(od, name):
    with open(os.path.join(od, name), encoding="utf-8") as f:
        return json.load(f)


def test_sync_after_char_change(tmp_path, capsys):
    root, od = _repo(tmp_path)
    _write(os.path.join(od, "001.char.json"), _char("隂陽説卦", "0.1.1"))
    assert sync_sums.main(["--root", root, "--base", "HEAD", "--check"]) == 1
    assert _load(od, "001.punct.json")["punctuations"][0]["pre_char"] == "陰"
    assert sync_sums.main(["--root", root, "--base", "HEAD"]) == 0
    p, e, ix = _load(od, "001.punct.json"), _load(od, "001.entity.json"), _load(od, "index.json")["chapters"][0]
    assert p["punctuations"][0]["pre_char"] == "隂" and (p["version"], p["text_version"]) == ("0.1.1", "0.1.1")
    assert e["entities"][0]["text"] == "説卦" and e["version"] == "0.1.1"
    assert (ix["text_version"], ix["punct_version"], ix["entity_version"]) == ("0.1.1", "0.1.1", "0.1.1")
    assert "版本记录: X/001 | 标点 | 0.1.0→0.1.1" in capsys.readouterr().out
    assert sync_sums.main(["--root", root, "--base", "HEAD", "--check"]) == 0


def test_inserted_cell_is_left_to_a_person(tmp_path):
    root, od = _repo(tmp_path)
    _write(os.path.join(od, "001.char.json"), _char("天陰陽說卦", "0.1.1"))
    assert sync_sums.main(["--root", root, "--base", "HEAD"]) == 1
    assert _load(od, "001.punct.json")["punctuations"][0]["pre_char"] == "陰"


def test_shifted_row_is_not_written(tmp_path, capsys):
    """汉书 09 第 26 页那种：一行整体挪一格、u 不动。校验字重算会变绿但标点挂错，整册不许写。"""
    root, od = _repo(tmp_path)
    _write(os.path.join(od, "001.char.json"), _char("陽說卦也", "0.1.1"))
    before = {n: _load(od, n) for n in ("001.punct.json", "001.entity.json", "index.json")}
    assert sync_sums.main(["--root", root, "--base", "HEAD"]) == 1
    assert {n: _load(od, n) for n in before} == before
    assert "疑似挪格" in capsys.readouterr().out


def test_line_needing_a_person_is_left_whole(tmp_path):
    """标点线有一处对不上的存量：这一线原样不动（不许改了内容不升版），专名线照跟。"""
    root, od = _repo(tmp_path)
    p = _load(od, "001.punct.json")
    p["punctuations"].append({"anchor": "1:1:2", "pre_char": "昜", "mark": "。"})
    _write(os.path.join(od, "001.punct.json"), p)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "y"], cwd=root, check=True)
    _write(os.path.join(od, "001.char.json"), _char("隂陽説卦", "0.1.1"))
    assert sync_sums.main(["--root", root, "--base", "HEAD"]) == 1
    assert _load(od, "001.punct.json") == p
    assert _load(od, "001.entity.json")["entities"][0]["text"] == "説卦"


def test_filling_repeated_blanks_is_not_a_shift():
    """康熙 05 162:5：□□ 认出是叠字 騑騑，不算整段挪格。"""
    cells = sync_sums.Cells(_char("同騑□□馬", "0.1.0"), _char("同騑騑騑馬", "0.1.1"))
    assert cells.misaligned() == []


def test_char_moved_into_blank_is_a_shift():
    """甲乙□丁→□甲乙丁：字挪进空格，一格就算（CV0 来信 #212）。"""
    cells = sync_sums.Cells(_char("甲乙□丁", "0.1.0"), _char("□甲乙丁", "0.1.1"))
    assert cells.misaligned()
