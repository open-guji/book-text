#!/usr/bin/env python3
"""每日合并的「暂缓册」：名单里的册这一班保持 main 上的版本，其余照合；合回 dev 时 dev 上的新内容原样保留（GM2 12-26，协调者令，待 GM4 评审）。

名单 `scripts/merge_hold.json`：{"holds": [{"ws": "988mhdsvsz", "vols": ["03", "04"], "why": "…", "by": "GM2", "since": "2026-12-26", "until": "撤销条件"}]}
每条必须写明 why／by／until，缺了就报错、不合（免得忘了撤）。名单在 dev 上，撤销＝删掉这一条。

做法（scripts/daily_merge.py 调用）：
  1. 钉住提交、合入 main 的新提交之后：``apply_hold``——暂缓册的所有文件（``<册>.*``、lineage／fig 下同册的文件）改回 main 版（main 没有的删掉）；
     ``default/index.json`` 里暂缓册的章节条目也换成 main 的（别的册照 dev），然后提交「每日合并：暂缓册保持 main 版」。
  （12-27 起书根 manifest.json 各版本的 chapters_total 也改回 main 的；index.json 顶层其他字段仍不在暂缓范围内。）
  2. 合并进 main 后把 main 合回 dev：``merge_back``——先照常合，暂缓册的文件和 index.json 一律取 dev 现有的，不让「改回」提交盖掉 dev 上的新内容；
     撤了名单之后，下一班 dev 与 main 就只差这些册的新内容，干净合入。
"""
from __future__ import annotations

import json
import shutil
import os
import re
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HOLD_FILE = "scripts/merge_hold.json"


def sh(*cmd, check=False):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(cmd)}\n{r.stdout[-800:]}{r.stderr[-800:]}")
    return r


def load_holds(ref: str | None = None) -> list[dict]:
    """名单；``ref`` 给了就读那个提交里的（钉住的提交），否则读工作区。没有文件＝没有暂缓。条目缺 why／by／until 报错。"""
    if ref:
        r = sh("git", "show", f"{ref}:{HOLD_FILE}")
        if r.returncode:
            return []
        text = r.stdout
    else:
        p = os.path.join(ROOT, HOLD_FILE)
        if not os.path.exists(p):
            return []
        text = open(p, encoding="utf-8").read()
    holds = (json.loads(text) or {}).get("holds") or []
    for h in holds:
        for k in ("ws", "vols", "why", "by", "until"):
            if not h.get(k):
                raise ValueError(f"{HOLD_FILE} 条目缺 {k}：{h}（暂缓必须写清原因、谁加的、什么条件撤）")
    return holds

def load_holds_union(pin: str, head: str = "origin/dev") -> list[dict]:
    """本班要用的暂缓名单＝钉住的提交里的名单 ∪ dev 现头的名单（按 ws 合并 vols）。

    只读 dev 现头时，钉住之后才推上去的「撤暂缓」会让这一班提前放行（12-28 04:34Z 汉书 06、43：pin 930bece73b 之后
    WYG 删了两行，合并却读现头）；只读 pin 时，钉住之后才加的暂缓又拦不住。取并集：撤销要进 pin 才生效，新加暂缓立刻生效。
    """
    merged: dict[str, dict] = {}
    for ref in dict.fromkeys([pin, head]):          # 同一提交只读一次
        for h in load_holds(ref):
            cur = merged.get(h["ws"])
            if cur is None:
                merged[h["ws"]] = {**h, "vols": list(h["vols"])}
            else:
                cur["vols"] = sorted(set(cur["vols"]) | set(h["vols"]))
    return list(merged.values())



def _book_dir(ws: str) -> str:
    return f"Book/{ws[-3]}/{ws[-2]}/{ws[-1]}/{ws}/default"


def held_paths(refs: list[str], holds: list[dict]) -> list[str]:
    """暂缓册在这些提交里出现过的所有文件（并集；不含 index.json，它按章节拆开处理）。"""
    out: set[str] = set()
    for h in holds:
        base = _book_dir(h["ws"])
        for ref in refs:
            names = sh("git", "ls-tree", "-r", "--name-only", ref, base + "/").stdout.split("\n")
            for n in names:
                rel = n[len(base) + 1:]
                if not rel or rel == "index.json":
                    continue
                for v in h["vols"]:
                    # 册文件 03.char.json；lineage/packs/03.jsonl、lineage/revisions/03-xxx.tsv；fig/03/…
                    if re.match(rf"^{re.escape(v)}[.\-]", os.path.basename(rel)) or f"/{v}/" in "/" + rel:
                        out.add(n)
                        break
    return sorted(out)


def _patch_index(ws: str, vols: list[str], main_ref: str) -> bool:
    """default/index.json：暂缓册的章节条目换成 main 的；main 没有的章节条目删掉；别的册不动。返回有没有改。"""
    path = f"{_book_dir(ws)}/index.json"
    if not os.path.exists(os.path.join(ROOT, path)):       # 先挂暂缓、书还没入库（12-28 宋书 988g14m9dw）：没有 index 可套，不算错
        return False
    cur = json.load(open(os.path.join(ROOT, path), encoding="utf-8"))
    r = sh("git", "show", f"{main_ref}:{path}")
    main = json.loads(r.stdout) if r.returncode == 0 else {"chapters": []}
    key = lambda c: str(c.get("file") or c.get("n"))          # noqa: E731
    mv = {key(c): c for c in main.get("chapters", [])}
    new, changed = [], False
    for c in cur.get("chapters", []):
        if key(c) in vols:
            if key(c) in mv:
                changed |= c != mv[key(c)]
                new.append(mv[key(c)])
            else:
                changed = True
            continue
        new.append(c)
    if changed:
        dropped = len(new) != len(cur.get("chapters", []))
        cur["chapters"] = new
        if dropped:
            cur["total_chapters"] = len(new)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return changed


def _patch_manifest(ws: str, main_ref: str) -> bool:
    """书根 manifest.json：default 版本的 chapters_total 改成（套完暂缓之后的）default/index.json 的章数；其余版本改回 main 的。
    只拿 main 的值会在「这本书既有暂缓册、又有这班真放开的新册」时把章数压回 main 的，与 index 条数对不上（12-28 汉书 06、43 放开
    那一班校验报 manifest 33／index 35）；所以 default 以现 index 为准（它刚被 _patch_index 套过暂缓册）。
    main 没有这本书／这个版本就不动。"""
    path = f"{_book_dir(ws).rsplit('/', 1)[0]}/manifest.json"
    if not os.path.exists(os.path.join(ROOT, path)):
        return False
    r = sh("git", "show", f"{main_ref}:{path}")
    main = json.loads(r.stdout) if r.returncode == 0 else {"versions": []}    # main 没有这本书（部分册放开的新书）：default 也要跟 index 条数走
    cur = json.load(open(os.path.join(ROOT, path), encoding="utf-8"))
    mv = {v.get("key"): v for v in main.get("versions", [])}
    try:
        n_idx = len((json.load(open(os.path.join(ROOT, _book_dir(ws), "index.json"), encoding="utf-8")) or {}).get("chapters") or [])
    except (OSError, ValueError):
        n_idx = None
    changed = False
    for v in cur.get("versions", []):
        m = mv.get(v.get("key"))
        if v.get("key") == "default" and n_idx is not None:
            want = n_idx
        elif m is None or "chapters_total" not in m:
            continue
        else:
            want = m["chapters_total"]
        if v.get("chapters_total") != want:
            v["chapters_total"] = want
            changed = True
    if changed:
        with open(os.path.join(ROOT, path), "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return changed


def _book_root(ws: str) -> str:
    return _book_dir(ws).rsplit("/", 1)[0]


def whole_book_held(h: dict, main_ref: str = "origin/main") -> bool:
    """main 上这本书一个文件都没有（没出过），且 dev 上 default 的全部册都在暂缓里：整本书这班不该出现（12-28 宋书 PR743：
    25 册全暂缓，条目文件却带进 main，章节数组空，整理本校验报「chapters 缺失或为空」）。"""
    root = _book_root(h["ws"])
    if sh("git", "ls-tree", "-r", "--name-only", main_ref, root + "/").stdout.strip():
        return False
    ip = os.path.join(ROOT, _book_dir(h["ws"]), "index.json")
    if not os.path.exists(ip):
        return False
    try:
        cur = json.load(open(ip, encoding="utf-8"))
    except (OSError, ValueError):
        return False
    keys = {str(c.get("file") or c.get("n")) for c in cur.get("chapters", [])}
    return bool(keys) and keys <= set(h["vols"])


def _index_theirs_only_held(path: str, vols: list[str]) -> bool:
    """冲突中的 index.json：main 这边相对共同祖先的改动是否只在暂缓册的章节条目里（是的话取本班的版本不丢 main 的东西）。"""
    st = [sh("git", "show", f":{i}:{path}") for i in (1, 2, 3)]        # 1=共同祖先 2=本班 3=main
    if any(r.returncode for r in st):
        return False
    base, ours, theirs = (json.loads(r.stdout) for r in st)
    key = lambda c: str(c.get("file") or c.get("n"))                     # noqa: E731
    bm, om, tm = ({key(c): c for c in d.get("chapters", [])} for d in (base, ours, theirs))
    for k in set(bm) | set(tm):
        if k not in vols and tm.get(k) != bm.get(k) and tm.get(k) != om.get(k):
            return False
    return all(theirs.get(k) in (base.get(k), ours.get(k))
               for k in (set(base) | set(theirs)) - {"chapters", "total_chapters"})


def resolve_held_conflicts(conflicted: list[str], holds: list[dict], main_ref: str = "origin/main") -> list[str]:
    """合 main 进本班时暂缓册的冲突：结果反正由 ``apply_hold`` 盖掉，这里先按同一规则解开。返回解开的路径。
    册文件取 main 版（main 没有就删）；index.json 只有在 main 的改动全落在暂缓册条目里时取本班版本，别的冲突照旧留给人看。
    （12-29 康熙 05 暂缓、钉点改过 05，上一班的合并提交又把 05 改回 main 版，下一班合 main 冲突、整班没合。）"""
    done = []
    held = set(held_paths(["HEAD", main_ref], holds))
    for p in conflicted:
        if p not in held:
            continue
        if sh("git", "cat-file", "-e", f"{main_ref}:{p}").returncode == 0:
            sh("git", "checkout", main_ref, "--", p, check=True)
        else:
            sh("git", "rm", "-q", "-f", "--", p, check=True)
        done.append(p)
    for h in holds:
        p = f"{_book_dir(h['ws'])}/index.json"
        if p in conflicted and _index_theirs_only_held(p, h["vols"]):
            sh("git", "checkout", "--ours", "--", p, check=True)
            sh("git", "add", "--", p, check=True)
            done.append(p)
    return done


def apply_hold(holds: list[dict], main_ref: str = "origin/main") -> list[str]:
    """在工作区（已切到钉住的提交并合入 main）把暂缓册改回 main 版并提交。返回改动的路径。"""
    if not holds:
        return []
    # 整本暂缓且 main 没有：整本书目录一律不带（含 manifest／index／其他版本），总索引由之后重建，不会留空书
    whole = [h for h in holds if whole_book_held(h, main_ref)]
    done = []
    for h in whole:
        root = _book_root(h["ws"])
        gone = sh("git", "ls-files", root + "/").stdout.split("\n")
        if sh("git", "rm", "-r", "-q", "-f", "--ignore-unmatch", root).returncode == 0:
            done.append(root + "/")
        shutil.rmtree(os.path.join(ROOT, root), ignore_errors=True)
    holds_rest = [h for h in holds if h not in whole]
    paths = held_paths(["HEAD", main_ref], holds_rest)
    for p in paths:
        in_main = sh("git", "cat-file", "-e", f"{main_ref}:{p}").returncode == 0
        in_head = os.path.exists(os.path.join(ROOT, p))
        if in_main:
            sh("git", "checkout", main_ref, "--", p, check=True)
        elif in_head:
            sh("git", "rm", "-q", "-f", p, check=True)
        else:
            continue
        done.append(p)
    for h in holds_rest:
        if _patch_index(h["ws"], h["vols"], main_ref):
            done.append(f"{_book_dir(h['ws'])}/index.json")
            sh("git", "add", f"{_book_dir(h['ws'])}/index.json", check=True)
        if _patch_manifest(h["ws"], main_ref):
            _mf = f"{_book_dir(h['ws']).rsplit('/', 1)[0]}/manifest.json"
            done.append(_mf)
            sh("git", "add", _mf, check=True)
    if sh("git", "status", "--porcelain", "--untracked-files=no").stdout.strip():
        why = "；".join(f"{h['ws']} 册{','.join(h['vols'])}（{h['why']}；{h['by']}；撤：{h['until']}）" for h in holds)
        sh("git", "commit", "-q", "-a", "-m", f"每日合并：暂缓册保持 main 版：{why}", check=True)
    # 断言：暂缓册的文件对 main 必须没有差异（有就是没改回干净，不能带着往下合）
    diff = sh("git", "diff", "--name-only", main_ref, "HEAD", "--", *paths).stdout.split() if paths else []
    if diff:
        raise RuntimeError(f"暂缓册文件改回 main 版后仍与 main 有差异，停：{diff[:5]}")
    for h in holds_rest:
        _ip = os.path.join(ROOT, f"{_book_dir(h['ws'])}/index.json")
        if not os.path.exists(_ip):                       # 书还没入库：没有章节条目可核
            continue
        cur = json.load(open(_ip, encoding="utf-8"))
        r = sh("git", "show", f"{main_ref}:{_book_dir(h['ws'])}/index.json")
        main = json.loads(r.stdout) if r.returncode == 0 else {"chapters": []}
        mv = {str(c.get("file") or c.get("n")): c for c in main.get("chapters", [])}
        for c in cur.get("chapters", []):
            k = str(c.get("file") or c.get("n"))
            if k in h["vols"] and c != mv.get(k):
                raise RuntimeError(f"index.json 里暂缓册 {k} 的章节条目与 main 不同，停")
    return done


def merge_back(holds: list[dict], main_ref: str = "origin/main") -> bool:
    """在 dev 上合入 main；暂缓册的文件和 index.json 取 dev 现有的。``holds`` 必须是 main() 开头读到的那一份（同一班前后同一份，
    合并期间名单被撤也不改变做法）。成功 True；有暂缓册之外的冲突或还原失败 False（已 abort）。"""
    if not holds:
        r = sh("git", "merge", "-q", "--no-edit", main_ref, "-m", "每日合并：把 main 合回 dev")
        if r.returncode:
            sh("git", "merge", "--abort")
        return r.returncode == 0
    paths = held_paths(["HEAD", main_ref], holds) + [f"{_book_dir(h['ws'])}/index.json" for h in holds] + [f"{_book_dir(h['ws']).rsplit('/', 1)[0]}/manifest.json" for h in holds]
    # 整本不带的新书：合并那边（pin 上套暂缓后的提交）把整个书根删了，合回 dev 时书根下所有文件都要从 dev 还原（entity、lineage、其他版本…）
    for h in holds:
        if whole_book_held(h, main_ref):
            root = _book_root(h["ws"])
            paths += [n for n in sh("git", "ls-tree", "-r", "--name-only", "HEAD", root + "/").stdout.split("\n") if n]
    paths = sorted(set(paths))
    sh("git", "merge", "-q", "--no-commit", "--no-ff", main_ref)
    for p in paths:
        if sh("git", "cat-file", "-e", f"HEAD:{p}").returncode == 0:
            r = sh("git", "checkout", "HEAD", "--", p)
        else:
            r = sh("git", "rm", "-q", "-f", "--ignore-unmatch", p)
        if r.returncode:                                   # 还原失败就停、不推（调用方见 False 只报警）
            sh("git", "merge", "--abort")
            return False
    left = sh("git", "diff", "--name-only", "--diff-filter=U").stdout.split()
    if left:
        sh("git", "merge", "--abort")
        return False
    # 不再 git add 这些路径：上面的 checkout／rm 已同时改了暂存区和工作区；对「工作区和暂存区都没有」的路径（main 有、dev 没有
    # 的暂缓册文件被 rm 掉、book 根没有 manifest.json）git add 会报 pathspec 不匹配，把整个合回判成失败（12-28 查出，测试里就是红的）。
    r = sh("git", "commit", "-q", "-m", "每日合并：把 main 合回 dev（暂缓册保留 dev 现有内容）")
    return r.returncode == 0
