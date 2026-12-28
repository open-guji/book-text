#!/usr/bin/env python3
"""publish-hold.json 格式校验（GUJI-856；格式真源 kaiyuanguji-web docs/publish-hold.md）。

仓根 `publish-hold.json`：JSON 数组，每行 {book, vol, reason, since[, until]}。没有文件或空数组＝通过。
写坏了会让整趟网站发布停下，所以推 dev／开 PR 前（scripts/local_check.py）就查：
  - 是数组；每行是对象，字段只许 book、vol、reason、since、until（until 可省）；
  - book、vol、reason 是非空字符串；since／until 是真实日期 YYYY-MM-DD，until 不早于 since；
  - 不许重复行（book＋vol）；
  - 书目录存在（Book/<id 末三字符>/<id>/，或 Work/…），且该册在某个版本目录下有 `<vol>.char.json`；
    **但该册若同时在 scripts/merge_hold.json 暂缓（合并时保持 main 版，main 上本来没有它的文件）就跳过这一项并打印一行说明**
    （12-28 8ad5465c 合并因此失败：publish-hold 有汉书 26，26 暂缓、main 没有它的文件）。不在 merge_hold 又没有文件的照旧报错。
退出码 0 通过，1 有问题（逐行列出）。
"""
import datetime
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
FILE = "publish-hold.json"
ALLOWED = {"book", "vol", "reason", "since", "until"}


def _date(s):
    if not isinstance(s, str) or len(s) != 10:
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _sparse(root):
    """root 是稀疏检出（单书 worktree）吗：是则别的书的目录不在是正常的。"""
    import subprocess
    r = subprocess.run(["git", "-C", root, "sparse-checkout", "list"], capture_output=True, text=True)
    return r.returncode == 0 and bool(r.stdout.strip())


def _vol_key(v) -> str:
    v = str(v).strip()
    return v.lstrip("0") or "0" if v.isdigit() else v


def merge_held(root) -> set:
    """scripts/merge_hold.json 里暂缓的 (书, 归一册号)；没有文件或读不出＝空（不放宽任何检查）。"""
    try:
        d = json.load(open(os.path.join(root, "scripts", "merge_hold.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {(h.get("ws"), _vol_key(v)) for h in d.get("holds", []) if isinstance(h, dict) for v in h.get("vols", [])}


def entry_dir(root, book):
    for kind in ("Book", "Work"):
        d = os.path.join(root, kind, book[-3], book[-2], book[-1], book) if len(book) >= 3 else None
        if d and os.path.isdir(d):
            return d
    return None


def has_vol(edir, vol):
    for v in sorted(os.listdir(edir)):
        p = os.path.join(edir, v)
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, f"{vol}.char.json")):
            return True
    return False


def check(root=ROOT):
    """返回问题列表（空＝通过）。"""
    p = os.path.join(root, FILE)
    if not os.path.exists(p):
        return []
    try:
        rows = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"{FILE} 不是合法 JSON：{e}"]
    if not isinstance(rows, list):
        return [f"{FILE} 顶层必须是数组"]
    bad, seen = [], set()
    held = merge_held(root)
    for i, r in enumerate(rows, 1):
        tag = f"第 {i} 行"
        if not isinstance(r, dict):
            bad.append(f"{tag}：必须是对象")
            continue
        extra = sorted(set(r) - ALLOWED)
        if extra:
            bad.append(f"{tag}：不许有字段 {extra}")
        for k in ("book", "vol", "reason"):
            if not isinstance(r.get(k), str) or not r[k].strip():
                bad.append(f"{tag}：{k} 必填且是非空字符串")
        s, u = _date(r.get("since")), (_date(r["until"]) if "until" in r else None)
        if s is None:
            bad.append(f"{tag}：since 必填，格式 YYYY-MM-DD 的真实日期（现为 {r.get('since')!r}）")
        if "until" in r:
            if u is None:
                bad.append(f"{tag}：until 要是 YYYY-MM-DD 的真实日期（现为 {r.get('until')!r}）")
            elif s and u < s:
                bad.append(f"{tag}：until 早于 since")
        b, v = r.get("book"), r.get("vol")
        if isinstance(b, str) and isinstance(v, str) and b.strip() and v.strip():
            if (b, v) in seen:
                bad.append(f"{tag}：重复（{b} 册 {v}）")
            seen.add((b, v))
            if (b, _vol_key(v)) in held:
                print(f"   {tag}：书 {b} 册 {v} 在 merge_hold 暂缓（合并保持 main 版，文件可以不在），跳过文件存在检查")
                continue
            ed = entry_dir(root, b)
            if ed is None and _sparse(root):
                continue            # 稀疏检出（swap／land 的单书 worktree）里别的书目录本来不在：只查格式，目录和册文件在全量检出时查
            if ed is None:
                bad.append(f"{tag}：书 {b} 在仓里没有目录")
            elif not has_vol(ed, v):
                bad.append(f"{tag}：书 {b} 没有 {v}.char.json（册号要和文件名一致，如 09）")
    return bad


if __name__ == "__main__":
    probs = check(sys.argv[1] if len(sys.argv) > 1 else ROOT)
    for x in probs:
        print("  ", x)
    print("publish-hold 校验：" + ("通过" if not probs else f"{len(probs)} 个问题"))
    sys.exit(1 if probs else 0)
