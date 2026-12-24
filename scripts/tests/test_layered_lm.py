"""分层计数的口径：本格和前后 30 字不算进本章，同一作品不算进通用层，位置只数汉字。"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "layered_lm"
np = pytest.importorskip("numpy")
pytestmark = pytest.mark.skipif(not shutil.which("g++"), reason="没有 g++")


def test_layers(tmp_path):
    sys.path.insert(0, str(SRC))
    try:
        import model
    finally:
        sys.path.remove(str(SRC))
    fill = "天地玄黃宇宙洪荒辰宿列張寒來暑往秋收冬藏閏餘成歲律呂調陽雲騰致雨露結為霜"
    texts = {
        "own/甲": {"1.md": "嘉靖戊，戌進士" + fill + "嘉靖戊戌進士", "2.md": "嘉靖戊戍進士"},
        "a/default": {"1.md": "# 嘉靖戊戌進士\n嘉靖戊戌進士"},  # 標題不數
        "b/default": {"1.md": "嘉靖戊戌進士"},  # 甲的別本
    }
    for d, fs in texts.items():
        (tmp_path / d).mkdir(parents=True)
        for n, t in fs.items():
            (tmp_path / d / n).write_text(t)
    title = {"own/甲": ("甲書名", "1"), "a/default": ("乙書名", "0"), "b/default": ("甲書名", "0")}
    (tmp_path / "docs.tsv").write_text("".join(f"{tmp_path}/{d}\t{title[d][0]}\tKR2a\t{title[d][1]}\tx\t0\n" for d in texts))
    (tmp_path / "fold.tsv").write_text("")
    (tmp_path / "q.tsv").write_text(f"7\t{tmp_path}/own/甲\t1.md\t3\n8\t{tmp_path}/own/甲\t1.md\t2\t2\n")
    exe = tmp_path / "count"
    subprocess.run(["g++", "-O1", "-std=c++20", "-pthread", str(SRC / "count.cpp"), "-o", str(exe)], check=True)
    subprocess.run([exe, tmp_path / "docs.tsv", tmp_path / "fold.tsv", SRC / "groups.txt", tmp_path / "o.bin", tmp_path / "e.tsv", tmp_path / "q.tsv", "0", "0"], check=True)
    s, mask = model.load(tmp_path / "o.bin")
    s, given = s[s["h"][:, 5] == 7], s[s["h"][:, 5] == 8]
    assert given["h"][0][2:4].tolist() == [2, 0]  # 給了字組就按它判
    assert len(s) == 1 and s["h"][0][3] == "戊戌戍".index("戌")
    both = s["c"][0][:, 3]  # 左右各一字：戊＿進
    got = {n: both[i][:3].tolist() for i, n in enumerate(model.LAYERS)}
    assert got == {"通用": [0, 1, 0], "同类": [0, 1, 0], "他本": [0, 1, 0], "同书": [0, 0, 1], "本章": [0, 1, 0]}
    assert model.features(s, mask[:1]).shape[2] == len(model.weights())


def test_pending_tier():
    sys.path.insert(0, str(SRC))
    try:
        import model
        import pending
    finally:
        sys.path.remove(str(SRC))
    of = {c: g for g in model.groups() for c in g}
    doc = {"lib_top": [{"c": "傅"}, {"c": "𫝊"}, {"c": "博"}], "refc": "𫝊"}
    assert pending.choose(doc, of) == ("傅傳", "傅", "字形库首位", "𫝊")
    assert pending.choose({"lib_top": [{"c": "回"}, {"c": "日"}], "refc": "田"}, of)[0] is None
    assert pending.choose({"cands": {"list": [{"c": "曰", "src": {"ref": 1}}, {"c": "日", "src": {"c": 0.9}}]}}, of) == ("日曰", "日", "候选里字形最像", "曰")
    r = {"上下文选": "傳", "建议": "反对", "字组": "傅", "机器首选": "傅", "首选来源": "字形库首位", "整理本字": "𫝊"}
    assert [pending.tier({**r, **x}, of) for x in ({}, {"首选来源": "候选里字形最像"}, {"整理本字": "傅"}, {"整理本字": ""}, {"建议": "不定"}, {"建议": "支持"}, {"上下文选": ""})] == [1, 2, 3, 4, 5, 7, 8]
    # 整理本字或字形库首位在字组外：不管上下文多有把握，都只能看图
    assert {pending.tier({**r, "建议": k, **x}, of) for k in ("反对", "不定", "支持") for x in ({"机器首选": "博"}, {"整理本字": "博"})} == {6}
    assert pending.norm("\uef6e") == "揚"
