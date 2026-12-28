"""暂缓名单取「钉住提交里的 ∪ dev 现头的」：钉住之后才撤的不提前放行，钉住之后才加的立刻生效（12-28 汉书 06、43）。"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import merge_hold as M  # noqa: E402


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def _commit(root, vols_by_ws, msg):
    holds = [{"ws": ws, "vols": v, "why": "w", "by": "t", "until": "u"} for ws, v in vols_by_ws.items() if v]
    p = os.path.join(root, "scripts", "merge_hold.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(json.dumps({"holds": holds}))
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)
    return _git(root, "rev-parse", "HEAD")


def test_union_pin_and_head(tmp_path, monkeypatch):
    r = str(tmp_path)
    _git(r, "init", "-q", "-b", "main")
    monkeypatch.setattr(M, "ROOT", r)
    pin = _commit(r, {"wsA": ["06", "43", "26"]}, "pin")
    head = _commit(r, {"wsA": ["26"], "wsB": ["01"]}, "head：A 撤了 06／43，B 新加 01")
    got = {h["ws"]: set(h["vols"]) for h in M.load_holds_union(pin, head)}
    assert got == {"wsA": {"06", "43", "26"}, "wsB": {"01"}}      # 撤销没进 pin 不生效；新加的立刻生效
    # pin 就是现头：只读一次，结果与单读一致
    assert {h["ws"]: set(h["vols"]) for h in M.load_holds_union(head, head)} == {"wsA": {"26"}, "wsB": {"01"}}
