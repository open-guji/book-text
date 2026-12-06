#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 luatex-cn 编译核对 book-text `original` 的真源（GM5 排版，2026-12-06）。

对一本书（一个版本目录）的若干章：gen_luatex.py 生成 digital／full 两版 .tex → lualatex 编译
（ENABLE_EXPORT=1 导出 layout.json）→ gen_luatex.py --verify 核对：
- digital：逐格核对，char 的每一格要落在版面上同一半叶、同一列、同一格、同一小列；
- full：逐字核对，一个字不能少，多出的只能是标点。

digital 核对对 char 本身也是一道检查：格位跳号、列超出版框、夹注左右不齐，编译后都会对不上。
char 升版后跑一遍，差异就是要回头看的格。

用法：
    check_luatex.py <original 目录> [--chapters 01,02] [--modes digital,full] [--figures]
                    [--fonts-dir <luatex-cn>/test/fonts] [--work /tmp/x] [--json report.json]
需要 lualatex 与 luatex-cn（≥ #257/#260/#261/#262 合并后的 main），字体经 --fonts-dir（OSFONTDIR）给。
退出码：全部通过 0，有差异 1，编译失败 2。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.join(HERE, "gen_luatex.py")


def run(cmd, env=None, cwd=None, timeout=1800):
    p = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def check_one(od, chapter, mode, work, env, extra_args):
    stem = f"{chapter}-{mode}"
    tex = os.path.join(work, stem + ".tex")
    rc, out = run([sys.executable, GEN, od, "--chapter", chapter, "--mode", mode, "-o", tex] + extra_args)
    if rc != 0:
        return {"chapter": chapter, "mode": mode, "status": "生成失败", "detail": out.strip()[-500:]}
    t0 = time.time()
    rc, out = run(["lualatex", "-interaction=nonstopmode", "-halt-on-error", os.path.basename(tex)],
                  env=env, cwd=work)
    secs = time.time() - t0
    pages = re.search(r"Output written on .*?\((\d+) pages?", out)
    layout = os.path.join(work, stem + "-layout.json")
    if not pages or not os.path.exists(layout):
        err = "\n".join(l for l in out.splitlines() if l.startswith("!"))[:500]
        return {"chapter": chapter, "mode": mode, "status": "编译失败", "detail": err}
    rep = os.path.join(work, stem + "-verify.json")
    rc, out = run([sys.executable, GEN, od, "--chapter", chapter, "--mode", mode, "-o", rep,
                   "--verify", layout] + extra_args)
    r = json.load(open(rep, encoding="utf-8"))
    res = {"chapter": chapter, "mode": mode, "pages": int(pages.group(1)), "seconds": round(secs, 1)}
    if mode == "digital":
        res.update(cells=r["cells"], matched=r["matched"], extra=r["extra"], diffs=r["diffs"][:20],
                   overflow=r.get("overflow") or [])
        res["status"] = "通过" if r["matched"] == r["cells"] and not r["extra"] else "有差异"
    else:
        res.update(chars=r["chars"], missing=r["missing"], extra=r["extra"])
        res["status"] = "通过" if not r["missing"] and not r["extra"] else "有差异"
    return res


def summary_line(r):
    if r["status"] in ("生成失败", "编译失败"):
        return f"| {r['chapter']} | {r['mode']} | {r['status']} | | {r.get('detail', '')[:80]} |"
    if r["mode"] == "digital":
        pct = r["matched"] / max(r["cells"], 1)
        detail = f"{r['matched']} / {r['cells']} 格（{pct:.2%}），版面多出 {r['extra']} 格"
        if r.get("overflow"):
            detail += "；char 版式溢出：" + "；".join(r["overflow"][:3])
    else:
        detail = f"{r['chars']} 字，缺 {sum(r['missing'].values())}，多出非标点 {sum(r['extra'].values())}"
    return f"| {r['chapter']} | {r['mode']} | {r['status']} | {r['pages']} 页，{r['seconds']} 秒 | {detail} |"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("original_dir")
    ap.add_argument("--chapters", help="逗号分隔的章文件名；缺省所有有 char 的章")
    ap.add_argument("--modes", default="digital,full")
    ap.add_argument("--figures", action="store_true", help="传给 gen_luatex.py：图片格出 \\行内图")
    ap.add_argument("--fonts-dir", default=os.environ.get("OSFONTDIR"), help="字体目录（OSFONTDIR）")
    ap.add_argument("--work", default="/tmp/check_luatex", help="编译目录")
    ap.add_argument("--json", help="把结果写成 JSON")
    ap.add_argument("--gen-args", default="", help="其余传给 gen_luatex.py 的参数，如 \"--place-marks double\"")
    a = ap.parse_args(argv)

    od = os.path.abspath(a.original_dir)
    index = json.load(open(os.path.join(od, "index.json"), encoding="utf-8"))
    chapters = a.chapters.split(",") if a.chapters else \
        [c["file"] for c in index["chapters"] if c.get("char_file")]
    os.makedirs(a.work, exist_ok=True)
    env = dict(os.environ, ENABLE_EXPORT="1")
    if a.fonts_dir:
        env["OSFONTDIR"] = a.fonts_dir
    extra = (["--figures"] if a.figures else []) + a.gen_args.split()
    results = []
    print("| 章 | 版 | 结果 | 编译 | 核对 |")
    print("|---|---|---|---|---|")
    for chapter in chapters:
        for mode in a.modes.split(","):
            r = check_one(od, chapter, mode, a.work, env, extra)
            results.append(r)
            print(summary_line(r), flush=True)
    for r in results:
        if r.get("mode") == "digital" and r.get("diffs"):
            print(f"\n{r['chapter']} digital 前 {len(r['diffs'])} 处差异：")
            for d in r["diffs"]:
                print("  页{} 列{} 格{} 子列{}：char「{}」版面「{}」".format(*d))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"original_dir": od, "results": results}, f, ensure_ascii=False, indent=1)
    if any(r["status"] in ("生成失败", "编译失败") for r in results):
        return 2
    return 0 if all(r["status"] == "通过" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
