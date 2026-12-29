"""暂缓册合 main 的冲突（scripts/merge_hold.resolve_held_conflicts）：上一班把暂缓册改回 main 版后，下一班不该因此没合。"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import merge_hold as M  # noqa: E402

WS = "ws00abc"
BD = f"Book/a/b/c/{WS}/default"
HOLDS = [{"ws": WS, "vols": ["05"], "why": "t", "by": "t", "until": "t"}]


def _git(root, *a, check=True):
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=check)


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def _index(**ch):
    chapters = [{"n": int(k[1:]), "file": k[1:], "text_version": v} for k, v in sorted(ch.items())]
    return json.dumps({"total_chapters": len(chapters), "chapters": chapters}, indent=2) + "\n"


def _repo(r, main_index):
    """祖先有 04、05；本班把 05 改了；main 把 05 删了（上一班套暂缓的结果）。"""
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _w(r, f"{BD}/04.char.json", "old4")
    _w(r, f"{BD}/05.char.json", "old5")
    _w(r, f"{BD}/index.json", _index(c04="1", c05="1"))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    _git(r, "checkout", "-q", "-b", "pin")
    _w(r, f"{BD}/05.char.json", "NEW5")
    _w(r, f"{BD}/index.json", _index(c04="1", c05="2"))
    _git(r, "commit", "-qam", "pin work")
    _git(r, "checkout", "-q", "main")
    _git(r, "rm", "-q", f"{BD}/05.char.json")
    _w(r, f"{BD}/index.json", main_index)
    _git(r, "commit", "-qam", "held on main")
    _git(r, "checkout", "-q", "pin")
    assert _git(r, "merge", "--no-ff", "-q", "-m", "m", "main", check=False).returncode
    return _git(r, "diff", "--name-only", "--diff-filter=U").stdout.split()


def test_held_conflicts_resolved(tmp_path, monkeypatch):
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    conflicted = _repo(r, _index(c04="1"))
    assert sorted(M.resolve_held_conflicts(conflicted, HOLDS, "main")) == sorted(conflicted)
    _git(r, "commit", "-q", "--no-edit")
    M.apply_hold(HOLDS, "main")
    assert not os.path.exists(f"{r}/{BD}/05.char.json")
    assert [c["file"] for c in json.load(open(f"{r}/{BD}/index.json"))["chapters"]] == ["04"]


def test_index_with_other_main_change_stays_conflicted(tmp_path, monkeypatch):
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    conflicted = _repo(r, _index(c04="9"))          # main 另改了没暂缓的 04
    assert f"{BD}/index.json" not in M.resolve_held_conflicts(conflicted, HOLDS, "main")
