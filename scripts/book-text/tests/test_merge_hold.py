"""暂缓册合并（scripts/merge_hold.py）：临时仓里走一遍「套名单→合进 main→合回 dev→撤名单再合」。"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import merge_hold as M  # noqa: E402

WS = "ws00abc"
BD = f"Book/a/b/c/{WS}/default"


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def _index(v3, v4, v5):
    return json.dumps({"total_chapters": 3, "chapters": [{"n": 3, "file": "03", "text_version": v3}, {"n": 4, "file": "04", "text_version": v4}, {"n": 5, "file": "05", "text_version": v5}]}, indent=2) + "\n"


def test_hold_cycle(tmp_path, monkeypatch):
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _w(r, f"{BD}/03.char.json", "old3")
    _w(r, f"{BD}/04.char.json", "old4")
    _w(r, f"{BD}/05.char.json", "old5")
    _w(r, f"{BD}/index.json", _index("1", "1", "1"))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    _git(r, "checkout", "-q", "-b", "dev")
    _w(r, f"{BD}/03.char.json", "NEW3")
    _w(r, f"{BD}/05.char.json", "NEW5")
    _w(r, f"{BD}/index.json", _index("2", "1", "2"))
    _git(r, "commit", "-qam", "dev work")
    holds = [{"ws": WS, "vols": ["03"], "why": "t", "by": "t", "until": "t"}]
    # 1 套名单：03 回 main 版、05 照 dev、index 只有 03 条目回 main
    _git(r, "checkout", "-q", "-b", "mw", "dev")
    M.apply_hold(holds, "main")
    assert open(f"{r}/{BD}/03.char.json").read() == "old3" and open(f"{r}/{BD}/05.char.json").read() == "NEW5"
    idx = {c["file"]: c["text_version"] for c in json.load(open(f"{r}/{BD}/index.json"))["chapters"]}
    assert idx == {"03": "1", "04": "1", "05": "2"}
    # 2 合进 main
    _git(r, "checkout", "-q", "main"); _git(r, "merge", "-q", "--no-ff", "-m", "pr", "mw")
    assert open(f"{r}/{BD}/03.char.json").read() == "old3" and open(f"{r}/{BD}/05.char.json").read() == "NEW5"
    # 3 合回 dev：03 的新内容不丢
    _git(r, "checkout", "-q", "dev")
    assert M.merge_back(holds, "main")
    assert open(f"{r}/{BD}/03.char.json").read() == "NEW3"
    assert {c["file"]: c["text_version"] for c in json.load(open(f"{r}/{BD}/index.json"))["chapters"]}["03"] == "2"
    # 4 撤名单后下一班：dev 合进 main 干净，main 与 dev 一致
    _git(r, "checkout", "-q", "main"); _git(r, "merge", "-q", "--no-ff", "-m", "next", "dev")
    assert _git(r, "diff", "--stat", "main", "dev").strip() == ""


def test_hold_entry_requires_why(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(M, "ROOT", str(tmp_path))
    _w(str(tmp_path), M.HOLD_FILE, json.dumps({"holds": [{"ws": WS, "vols": ["03"], "by": "x"}]}))
    with pytest.raises(ValueError):
        M.load_holds()
