# -*- coding: utf-8 -*-
"""改了 char 的字以后，一条命令把标点 pre_char、专名 text、标注 text 这些校验字跟过来，并升伴生层 patch。

  python3 scripts/book-text/sync_sums.py                  # 对比 origin/dev（提交前用）
  python3 scripts/book-text/sync_sums.py --base <提交>     # 改字已经提交：给改字前的提交
  python3 scripts/book-text/sync_sums.py --check          # 只查不写；有要同步的就退出码 1

只跟「同一格、只换了字」的改动：旧校验字＝改字前这格的字、u 没变。增删字、格号移位、本来就对不上的
不动，逐条列出并退出码 1（交标点、专名负责人，或先跑 char_edits.py uid）。只改校验字和版本号，不动正文。
打印的「版本记录:」行要放进提交信息。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import original_version as OV  # noqa: E402
import cell_uid as CU  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
NOTE = "改字后同步校验字"


def _git(root, *args):
    return subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=root, capture_output=True,
                          text=True, encoding="utf-8")


def changed_chars(root, base):
    r = _git(root, "diff", "--no-renames", "--name-only", "--diff-filter=M", base, "--", "Book", "Work")
    if r.returncode:
        raise SystemExit(f"对比 {base} 失败：{r.stderr.strip()[-300:]}")
    return sorted(f for f in r.stdout.split("\n") if f.endswith(".char.json"))


class Cells:
    """改字前后的格：同一格（u 相同；没有 u 时要求格序没动）才算「只换了字」。"""

    def __init__(self, old, new):
        self.old, self.new = dict(OV.char_slots(old)), dict(OV.char_slots(new))
        self.order = [a for a, _c in OV.char_slots(new)]
        self.pos = {a: i for i, a in enumerate(self.order)}
        self.uo, self.un = CU.a_to_u(old), CU.a_to_u(new)
        self.same_order = [a for a, _c in OV.char_slots(old)] == self.order

    def swapped(self, a, was):
        """格 a 原来是 was、现在换了字，且还是同一格。"""
        if a not in self.new or self.old.get(a) != was or self.new[a] == was or len(self.new[a]) != 1:
            return False
        if self.uo.get(a) is None and self.un.get(a) is None:
            return self.same_order
        return self.uo.get(a) == self.un.get(a)

    def segment(self, item):
        """带 anchor{start,end}＋text 的条目：返回 (该写的新 text 或 None, 对不上但不能机器改的说明或 None)。"""
        anc = item.get("anchor") or {}
        s, t, text = anc.get("start"), anc.get("end"), item.get("text")
        if text is None or s not in self.pos or t not in self.pos:
            return None, None
        seg = self.order[self.pos[s]:self.pos[t] + 1]
        now = "".join(self.new[a] for a in seg)
        if now == text:
            return None, None
        # 这次改动没碰这一段的：是存量问题，不归这里管
        if all(self.old.get(a) == self.new[a] for a in seg):
            return None, None
        ok = len(seg) == len(text) and all(c == self.new[a] or self.swapped(a, c) for a, c in zip(seg, text))
        ok = ok and ("u_start" not in item or (self.un.get(seg[0]), self.un.get(seg[-1])) == (item["u_start"], item.get("u_end")))
        if ok:
            return now, None
        return None, f"{item.get('id')} {s}～{t} 「{text}」现文「{now}」"


def fix_punct(cells, data):
    n, left = 0, []
    for i, p in enumerate(data.get("punctuations") or []):
        a, was = p.get("anchor"), p.get("pre_char")
        if not a or was is None or cells.new.get(a) == was:
            continue
        if cells.old.get(a) == cells.new.get(a):
            continue                                    # 这次没动这格
        if cells.swapped(a, was) and ("u" not in p or cells.un.get(a) == p["u"]):
            p["pre_char"] = cells.new[a]
            n += 1
        else:
            left.append(f"标点 #{i} {a} 校验字「{was}」现文「{cells.new.get(a, '（格没了）')}」")
    return n, left


def fix_entity(cells, data, key="entities"):
    n, left = 0, []
    for x in data.get(key) or []:
        new_text, bad = cells.segment(x)
        if new_text is not None:
            tg = x.get("target") or {}
            if tg.get("status") == "new_candidate" and tg.get("canonical_name") == x["text"]:
                tg["canonical_name"] = new_text          # 同 char_edits.sync：新候选的正名是抄 text 的
            x["text"] = new_text
            n += 1
        elif bad:
            left.append(f"{'专名' if key == 'entities' else '标注'} {bad}")
    return n, left


def dump_annotation(path, obj):
    """标注文件保持原缩进（多数是 1 格），不整份重排。"""
    with open(path, encoding="utf-8") as f:
        head = f.read(200).split("\n")
    indent = len(head[1]) - len(head[1].lstrip(" ")) if len(head) > 1 else 2
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent or 2)
        f.write("\n")


def fix_index(vdir, stem, version, write):
    """index.json 章条目的 text_version 是 char.json version 的镜像（F-OV-01）。返回要不要改。"""
    path = os.path.join(vdir, "index.json")
    if not version or not os.path.isfile(path):
        return False
    index = OV.load_json(path)
    for ch in index.get("chapters") or []:
        if OV.chapter_file(ch) == stem and "text_version" in ch and ch["text_version"] != version:
            ch["text_version"] = version
            if write:
                OV.dump_json(path, index)
            return True
    return False


def one(root, base, rel, write):
    """一册：返回 (要跟的处数字典, 机器改不了的说明)。write 时落盘并升版。"""
    vdir, name = os.path.split(os.path.join(root, rel))
    stem = name[:-len(".char.json")]
    if not OV.is_original_dir(vdir):
        return {}, []
    side = {line: os.path.join(vdir, f"{stem}.{line}.json") for line in ("punct", "entity", "annotation")}
    side = {k: v for k, v in side.items() if os.path.isfile(v)}
    old_text = _git(root, "show", f"{base}:{rel}")
    if old_text.returncode:
        raise SystemExit(f"读不到 {base}:{rel}：{old_text.stderr.strip()[-200:]}")
    char = OV.load_json(os.path.join(vdir, name))
    cells = Cells(json.loads(old_text.stdout), char)
    todo, left = {}, []
    if fix_index(vdir, stem, char.get("version"), write):
        todo["index"] = 1
    for line, path in side.items():
        data = OV.load_json(path)
        if line == "punct":
            n, bad = fix_punct(cells, data)
        else:
            n, bad = fix_entity(cells, data, "entities" if line == "entity" else "annotations")
        left += bad
        if n:
            todo[line] = n
            if write:
                (dump_annotation if line == "annotation" else OV.dump_json)(path, data)
    if write:
        for line in ("punct", "entity"):
            if line not in todo:
                continue
            r = subprocess.run([sys.executable, os.path.join(HERE, "bump_original.py"), vdir, "--line", line,
                                "--level", "patch", "--chapter", stem, "--note", NOTE],
                               capture_output=True, text=True, encoding="utf-8")
            if r.stdout.strip():
                print(r.stdout.strip())
            if r.returncode:
                left.append(f"{line} 线升版失败：{(r.stderr or r.stdout).strip()[-300:]}")
    return todo, left


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", default="origin/dev", help="改字前的提交或分支，缺省 origin/dev")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--check", action="store_true", help="只查不写")
    a = ap.parse_args(argv)
    total, manual = 0, []
    for rel in changed_chars(a.root, a.base):
        todo, left = one(a.root, a.base, rel, write=not a.check)
        if todo:
            total += sum(todo.values())
            names = {"punct": "标点", "entity": "专名", "annotation": "标注", "index": "目录版本号"}
            print(f"{'要同步' if a.check else '已同步'} {rel}：" + "、".join(f"{names[k]} {v} 处" for k, v in todo.items()))
        manual += [f"{rel}：{x}" for x in left]
    for m in manual:
        print("要人看  " + m)
    if a.check and total:
        print(f"修：python3 scripts/book-text/sync_sums.py --base {a.base}")
    print(f"校验字{'要同步' if a.check else '同步'} {total} 处，要人看 {len(manual)} 处")
    return 1 if manual or (a.check and total) else 0


if __name__ == "__main__":
    sys.exit(main())
