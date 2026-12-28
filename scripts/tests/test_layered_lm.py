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


def test_parallel(tmp_path):
    """别处同文：只列与现字不同的，本书自己不算，同一作品的别本单列；邻字错了靠单边上下文仍对得上。"""
    texts = {"own/甲": "天地玄黃宇宙洪荒日月盈昊辰宿列張寒來暑往",
             "a/default": "# 題\n天地玄黃宇宙洪荒日月盈昃辰宿列張寒來暑往", "b/default": "天地玄黃宇宙洪荒日月盈昃辰宿列張",
             "c/default": "日月盈昊辰宿列張寒來"}
    title = {"own/甲": ("甲書名", "original"), "a/default": ("乙書名", "wikisource"), "b/default": ("甲書名", "kanripo"), "c/default": ("丙書名", "wikisource")}
    for d, t in texts.items():
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "1.md").write_text(t)
    (tmp_path / "docs.tsv").write_text("".join(f"{tmp_path}/{d}\t{n}\tKR2a\t0\t{s}\t0\n" for d, (n, s) in title.items()))
    (tmp_path / "fold.tsv").write_text("")
    exe = tmp_path / "parallel"
    subprocess.run(["g++", "-O1", "-std=c++20", "-pthread", str(SRC / "parallel.cpp"), "-o", str(exe)], check=True)
    subprocess.run([exe, tmp_path / "docs.tsv", tmp_path / "fold.tsv", tmp_path / "own/甲", tmp_path / "o.tsv"], check=True)
    rows = {(r[1], r[2]): r[3:] for r in (x.split("\t") for x in (tmp_path / "o.tsv").read_text().splitlines())}
    assert rows == {("11", "昃"): ["1", "kanripo", "乙書名"], ("11", "昊"): ["1", "", "丙書名"]}


def test_typo_tier():
    pytest.importorskip("cv2")
    sys.path.insert(0, str(SRC))
    try:
        from typos import tier
    finally:
        sys.path.remove(str(SRC))
    row = {"现字": "昊", "分差": 5.0, "别书作疑字": 2, "别书同现字": 1, "别本作疑字": "", "别本同现字": "", "像现字": .8, "像疑字": .85}
    assert tier(row) == "甲"
    assert tier({**row, "像疑字": .77}) == "乙"  # 书影略偏现字
    assert tier({**row, "现字": "已"}) == "乙"
    assert tier({**row, "像疑字": .5}) == "" == tier({**row, "像疑字": ""}) == tier({**row, "分差": 1.0})
    assert tier({**row, "别书作疑字": 0, "别书同现字": 0}) == "乙"  # 没有同文，靠上下文和书影
