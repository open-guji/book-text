"""改规则文件（codepoints.json 等）时 local_check 必须改查全仓（12-24 刋→刊 只加键、提交时全绿、每日合并才整班判红）。"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_check as L  # noqa: E402


def _fake_sh(diff_files):
    def sh(*cmd, **kw):
        out = ""
        if cmd[:2] == ("git", "diff"):
            out = "\n".join(diff_files)
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    return sh


def test_codepoints_change_is_rule_change(monkeypatch):
    monkeypatch.setattr(L, "sh", _fake_sh(["scripts/codepoints.json"]))
    assert L.rules_changed("origin/dev") == ["scripts/codepoints.json"]


def test_book_only_change_is_not_rule_change(monkeypatch):
    monkeypatch.setattr(L, "sh", _fake_sh(["Book/g/z/k/96mid1ogzk/default/01.char.json"]))
    assert L.rules_changed("origin/dev") == []
