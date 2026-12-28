"""整本暂缓：main 没有的新书整本不带；main 已有的旧书全部册暂缓则条目保持 main 版（12-28 宋书 PR743）。"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import merge_hold as M  # noqa: E402

WS = "wsnewabc"
BOOK = f"Book/a/b/c/{WS}"
BD = f"{BOOK}/default"


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(text)


def _index(files):
    return json.dumps({"chapters": [{"n": int(f), "file": f} for f in files], "total_chapters": len(files)})


def _manifest(n):
    return json.dumps({"versions": [{"key": "default", "chapters_total": n}]})


def _repo(tmp_path, monkeypatch):
    r = str(tmp_path)
    monkeypatch.setattr(M, "ROOT", r)
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t"); _git(r, "config", "user.name", "t")
    _w(r, "README", "x")
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    return r


def _hold(vols):
    return {"ws": WS, "vols": vols, "why": "t", "by": "t", "until": "t"}


def test_new_book_all_held_not_brought(tmp_path, monkeypatch):
    r = _repo(tmp_path, monkeypatch)
    _git(r, "checkout", "-q", "-b", "dev")
    for f in ("01", "02"):
        _w(r, f"{BD}/{f}.char.json", "x")
        _w(r, f"{BD}/lineage/packs/{f}.jsonl", "x")
    _w(r, f"{BD}/index.json", _index(["01", "02"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(2))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    M.apply_hold([_hold(["01", "02"])], "main")
    assert not os.path.exists(os.path.join(r, BOOK))
    assert _git(r, "ls-files", BOOK).strip() == ""
    assert _git(r, "diff", "--name-only", "main", "HEAD").strip() == ""      # 对 main 零差异


def test_new_book_partly_held_keeps_released(tmp_path, monkeypatch):
    r = _repo(tmp_path, monkeypatch)
    _git(r, "checkout", "-q", "-b", "dev")
    for f in ("01", "02"):
        _w(r, f"{BD}/{f}.char.json", "x")
    _w(r, f"{BD}/index.json", _index(["01", "02"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(2))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    M.apply_hold([_hold(["02"])], "main")
    idx = json.load(open(f"{r}/{BD}/index.json"))
    assert [c["file"] for c in idx["chapters"]] == ["01"]
    assert os.path.exists(f"{r}/{BD}/01.char.json") and not os.path.exists(f"{r}/{BD}/02.char.json")
    assert json.load(open(f"{r}/{BOOK}/manifest.json"))["versions"][0]["chapters_total"] == 1


def test_old_book_all_held_keeps_main(tmp_path, monkeypatch):
    r = _repo(tmp_path, monkeypatch)
    _w(r, f"{BD}/01.char.json", "old")
    _w(r, f"{BD}/index.json", _index(["01"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(1))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "main book")
    _git(r, "checkout", "-q", "-b", "dev")
    _w(r, f"{BD}/01.char.json", "new1")
    _w(r, f"{BD}/02.char.json", "new2")
    _w(r, f"{BD}/index.json", _index(["01", "02"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(2))
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    M.apply_hold([_hold(["01", "02"])], "main")
    diff = [p for p in _git(r, "diff", "--name-only", "main", "HEAD").split() if not p.endswith(("index.json", "manifest.json"))]
    assert diff == []
    for f in ("index.json", "manifest.json"):                 # 内容相同（格式化可以不同）
        a = json.load(open(f"{r}/{BD if f == 'index.json' else BOOK}/{f}"))
        b = json.loads(_git(r, "show", f"main:{BD if f == 'index.json' else BOOK}/{f}"))
        assert a == b


def test_merge_back_restores_whole_book_root(tmp_path, monkeypatch):
    """pin 上套暂缓删了整本书；main 取这个结果后合回 dev，dev 上这本书一个文件都不能少。"""
    r = _repo(tmp_path, monkeypatch)
    _git(r, "checkout", "-q", "-b", "dev")
    for f in ("01", "02"):
        _w(r, f"{BD}/{f}.char.json", "x")
    _w(r, f"{BD}/index.json", _index(["01", "02"]))
    _w(r, f"{BOOK}/manifest.json", _manifest(2))
    _w(r, f"{BOOK}/entity/e.json", "{}")
    _w(r, f"{BD}/lineage/x.tsv", "x")
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    before = _git(r, "ls-files", BOOK).split()
    pin = _git(r, "rev-parse", "HEAD").strip()
    holds = [_hold(["01", "02"])]
    _git(r, "checkout", "-q", "-b", "merge", "main")
    _git(r, "merge", "-q", "--no-edit", pin)
    M.apply_hold(holds, "main")
    _git(r, "checkout", "-q", "-B", "main", "merge")          # main 取到合并结果
    assert _git(r, "ls-files", BOOK).strip() == ""
    _git(r, "checkout", "-q", "dev")
    assert M.merge_back(holds, "main")
    assert _git(r, "ls-files", BOOK).split() == before
    for n in before:
        assert os.path.exists(os.path.join(r, n))
