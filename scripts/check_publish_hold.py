#!/usr/bin/env python3
"""publish-hold.json 格式校验（GUJI-856；格式真源 kaiyuanguji-web docs/publish-hold.md）。

仓根 `publish-hold.json`：JSON 数组，每行 {book, vol, reason, since[, until]}。没有文件或空数组＝通过。
写坏了会让整趟网站发布停下，所以推 dev／开 PR 前（scripts/local_check.py）就查：
  - 是数组；每行是对象，字段只许 book、vol、reason、since、until（until 可省）；
  - book、vol、reason 是非空字符串；since／until 是真实日期 YYYY-MM-DD，until 不早于 since；
  - 不许重复行（book＋vol）；
  - 书目录存在（Book/<id 末三字符>/<id>/，或 Work/…），且该册在某个版本目录下有 `<vol>.char.json`；
    **这是发布时 apply-hold 的同一判法**：暂缓表里有 main 和本次合并都没有的册，发布会直接退出（12-28 data.yml 全量因汉书 26 等失败）。
    合并时 daily_merge 在套完 merge_hold 之后调 `prune_for_merge` 删掉这类行（册被 merge_hold 挡在 main 外，行不再需要）。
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


def prune_for_merge(root=ROOT, dry_run=False) -> list:
    """合并分支上（已套完 merge_hold）：删掉 publish-hold.json 里「册文件在这棵树里没有」的行（被 merge_hold 挡在 main 外的册，行没用，
    留着会让发布的 apply-hold 退出）。只删文件不存在的行；册文件在的（已在 main 或本班放行）一行不动。返回被删的 (book, vol)。"""
    p = os.path.join(root, FILE)
    if not os.path.exists(p):
        return []
    rows = json.load(open(p, encoding="utf-8"))
    keep, gone = [], []
    for r in rows:
        ed = entry_dir(root, r.get("book", "")) if isinstance(r, dict) else None
        if isinstance(r, dict) and r.get("book") and r.get("vol") and (ed is None or not has_vol(ed, r["vol"])):
            gone.append((r["book"], r["vol"]))
        else:
            keep.append(r)
    if gone and not dry_run:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return gone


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
