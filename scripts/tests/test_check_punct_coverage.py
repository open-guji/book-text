"""整段漏标检查（scripts/check_punct_coverage.py）。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import check_punct_coverage as PC  # noqa: E402


def volume(tmp_path, chars, marks, ents=None):
    cells = [{"a": f"{i // 100 + 1}:1:{i % 100 + 1}", "c": c, "u": i + 1} for i, c in enumerate(chars)]
    pages = {}
    for c in cells:
        pages.setdefault(int(c["a"].split(":")[0]), []).append(c)
    stem = tmp_path / "01"
    dump = lambda ext, d: (tmp_path / f"01{ext}").write_text(json.dumps(d, ensure_ascii=False), encoding="utf8")
    dump(".char.json", {"pages": [{"page": p, "columns": [{"col": 1, "cells": v}]} for p, v in pages.items()]})
    dump(".punct.json", {"punctuations": [{"mark": "。", "u": i + 1, "anchor": cells[i]["a"]} for i in marks]})
    if ents is not None:
        dump(".entity.json", {"entities": [{"u_start": s + 1, "u_end": e, "anchor": {}} for s, e in ents]})
    return PC.check_volume(str(stem))


def test_tail_without_punctuation_fails(tmp_path):
    fails, _ = volume(tmp_path, "甲" * 400, range(9, 200, 10))
    assert len(fails) == 1 and "第 3–4 页连续 200 字" in fails[0]


def test_middle_gap_fails_and_full_passes(tmp_path):
    fails, _ = volume(tmp_path, "甲" * 400, [i for i in range(9, 400, 10) if not 150 < i < 290])
    assert len(fails) == 1
    assert volume(tmp_path, "甲" * 400, range(9, 400, 10)) == ([], [])


def test_missing_characters_do_not_count(tmp_path):
    fails, warns = volume(tmp_path, "甲" * 50 + "□" * 200 + "乙" * 50, [299])
    assert fails == [] and len(warns) == 1


def test_long_run_without_names_is_only_a_warning(tmp_path):
    ents = [(i, i + 2) for i in range(0, 1000, 10)]
    fails, warns = volume(tmp_path, "甲" * 2000, range(9, 2000, 10), ents)
    assert fails == [] and len(warns) == 1 and "没有专名" in warns[0]
    assert volume(tmp_path, "甲" * 2000, range(9, 2000, 10), [(0, 2)]) == ([], [])


def test_volume_not_punctuated_yet_is_skipped(tmp_path):
    (tmp_path / "02.char.json").write_text('{"pages": []}', encoding="utf8")
    assert PC.check_volume(str(tmp_path / "02")) == ([], [])
