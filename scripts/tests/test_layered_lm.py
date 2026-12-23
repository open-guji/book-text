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
    (tmp_path / "q.tsv").write_text(f"7\t{tmp_path}/own/甲\t1.md\t3\n")
    exe = tmp_path / "count"
    subprocess.run(["g++", "-O1", "-std=c++20", "-pthread", str(SRC / "count.cpp"), "-o", str(exe)], check=True)
    subprocess.run([exe, tmp_path / "docs.tsv", tmp_path / "fold.tsv", SRC / "groups.txt", tmp_path / "o.bin", tmp_path / "e.tsv", tmp_path / "q.tsv", "0", "0"], check=True)
    s, mask = model.load(tmp_path / "o.bin")
    assert len(s) == 1 and s["h"][0][5] == 7 and s["h"][0][3] == "戊戌戍".index("戌")
    both = s["c"][0][:, 3]  # 左右各一字：戊＿進
    got = {n: both[i][:3].tolist() for i, n in enumerate(model.LAYERS)}
    assert got == {"通用": [0, 1, 0], "同类": [0, 1, 0], "他本": [0, 1, 0], "同书": [0, 0, 1], "本章": [0, 1, 0]}
    assert model.features(s, mask).shape[2] == len(model.weights())
