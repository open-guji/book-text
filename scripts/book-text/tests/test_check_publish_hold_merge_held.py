"""publish-hold 里的册若在 merge_hold 暂缓，不要求文件存在；不在 merge_hold 又没文件照旧报错（12-28 8ad5465c 合并失败）。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import check_publish_hold as P  # noqa: E402

WS = "wsabc0xyz"


def _root(tmp_path, held_vols, rows):
    r = str(tmp_path)
    os.makedirs(f"{r}/Book/x/y/z/{WS}/default", exist_ok=True)       # 书目录在、册文件不在
    os.makedirs(f"{r}/scripts", exist_ok=True)
    json.dump({"holds": [{"ws": WS, "vols": held_vols}]}, open(f"{r}/scripts/merge_hold.json", "w"))
    json.dump(rows, open(f"{r}/publish-hold.json", "w"))
    return r


def _row(vol):
    return {"book": WS, "vol": vol, "reason": "t", "since": "2026-12-28"}


def test_held_vol_without_file_passes(tmp_path, capsys):
    r = _root(tmp_path, ["26"], [_row("26")])
    assert P.check(r) == [] or all("没有" not in x for x in P.check(r))
    assert "跳过文件存在检查" in capsys.readouterr().out


def test_not_held_vol_without_file_still_fails(tmp_path):
    r = _root(tmp_path, ["26"], [_row("27")])
    assert any("没有" in x and "27.char.json" in x for x in P.check(r))


def test_zero_padded_vol_matches(tmp_path):
    r = _root(tmp_path, ["006"], [_row("6")])
    assert not any("char.json" in x for x in P.check(r))
