"""暂缓册＋真放开的新册同班：manifest default 的 chapters_total 跟套完暂缓的 index 条数走（12-28 汉书 06、43）。"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import merge_hold as M  # noqa: E402

WS = "ws00abc"
BOOK = f"Book/a/b/c/{WS}"
BD = f"{BOOK}/default"


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def _index(files):
    return json.dumps({"chapters": [{"n": int(f), "file": f, "text_version": "1"} for f in files]})


def _manifest(n):
    return json.dumps({"versions": [{"key": "default", "chapters_total": n}, {"key": "wikisource", "chapters_total": 9}]})


def test_manifest_follows_patched_index(tmp_path, monkeypatch):
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t"); _git(r, "config", "user.name", "t")
    for f in ("03", "04", "05"):
        _w(r, f"{BD}/{f}.char.json", "old")
    _w(r, f"{BD}/index.json", _index(["03", "04", "05"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(3))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    _git(r, "checkout", "-q", "-b", "dev")
    _w(r, f"{BD}/06.char.json", "new6")          # 真放开的新册
    _w(r, f"{BD}/07.char.json", "new7")          # 暂缓的新册
    _w(r, f"{BD}/index.json", _index(["03", "04", "05", "06", "07"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(5))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    M.apply_hold([{"ws": WS, "vols": ["07"], "why": "t", "by": "t", "until": "t"}], "main")
    idx = json.load(open(f"{r}/{BD}/index.json"))
    man = json.load(open(f"{r}/{BOOK}/manifest.json"))
    assert [c["file"] for c in idx["chapters"]] == ["03", "04", "05", "06"]
    d = {v["key"]: v["chapters_total"] for v in man["versions"]}
    assert d["default"] == len(idx["chapters"]) == 4      # 不是 main 的 3，也不是 dev 的 5
    assert d["wikisource"] == 9
    assert not os.path.exists(f"{r}/{BD}/07.char.json")


def test_hold_before_book_exists(tmp_path, monkeypatch):
    """先挂暂缓、书还没入库：apply_hold 不报错也不改任何东西。"""
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t"); _git(r, "config", "user.name", "t")
    _w(r, "README", "x")
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    assert M.apply_hold([{"ws": "wsNEW0001", "vols": ["01", "02"], "why": "t", "by": "t", "until": "t"}], "main") == []
