"""首发出处检查：新册不在表里就拦；在表里放行；已在 main 的册不算首次。"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import check_first_launch as F  # noqa: E402


def _git(r, *a):
    subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)


def _w(r, rel):
    p = Path(r) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")


def _repo(tmp_path):
    r = str(tmp_path)
    _git(r, "init", "-q", "-b", "main"); _git(r, "config", "user.email", "t@t"); _git(r, "config", "user.name", "t")
    _w(r, "Book/a/b/c/wsabc/default/01.char.json")
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "base")
    _git(r, "checkout", "-q", "-b", "dev")
    _w(r, "Book/a/b/c/wsabc/default/01.cord.json")           # 已有册的别的文件
    _w(r, "Book/a/b/c/wsabc/default/02.char.json")           # 新册
    _w(r, "Book/a/b/c/wsnew/default/12.char.json")           # 新书新册
    _git(r, "add", "-A"); _git(r, "commit", "-qm", "dev")
    return Path(r)


def test_new_vols_found_and_blocked_without_source(tmp_path):
    r = _repo(tmp_path)
    tsv = r / "t.tsv"; tsv.write_text("# c\n")
    assert F.new_vols("main", r) == {("wsabc", "2"), ("wsnew", "12")}
    assert F.check("main", r, tsv) == [("wsabc", "2"), ("wsnew", "12")]


def test_registered_vols_pass_and_padding_normalized(tmp_path):
    r = _repo(tmp_path)
    tsv = r / "t.tsv"
    tsv.write_text("# c\nwsabc\t02\tcmsg_x\t2026-12-28\tn\nwsnew\t12\tcmsg_y\t2026-12-28\tn\n")
    assert F.check("main", r, tsv) == []


def test_row_without_message_id_not_counted(tmp_path):
    r = _repo(tmp_path)
    tsv = r / "t.tsv"
    tsv.write_text("wsabc\t02\t\t2026-12-28\tn\nwsnew\t12\tcmsg_y\t2026-12-28\tn\n")
    assert F.check("main", r, tsv) == [("wsabc", "2")]
