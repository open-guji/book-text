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
