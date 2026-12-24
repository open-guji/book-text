#!/usr/bin/env python3
"""夹注读序「可疑就报」（ZM 12-24；只报不拦、不自动改）。

殿本 01 册 88:2、182:9 的双行夹注读序乱了：格序成了 a…a b…b a…a b…b（第二段 a 带接在 b 带后面、中间没有正文格），
读出来 a 带被拆开。规则：同一列里，出现「b 格后紧跟 a 格、中间没有无后缀的正文格」就报。
正常的两条独立夹注中间隔着正文（a…b m a…b），不报。只看格号后缀，不碰字。

用法（仓根）：python3 scripts/check_jiazhu_order.py [--base origin/main] [char.json …]；不给文件就查相对基准有改动的条目。
退出码恒为 0（报告用）；local_check 把它当告警打出来。"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

SUFFIX = re.compile(r"\d+:-?\d+:-?\d+([ab]?)$")


def suspicious_columns(char: dict) -> list[tuple[int, int, str]]:
    """返回 [(页, 列, 后缀序列)]：序列里有「b 紧跟 a」（m＝无后缀的正文格）。"""
    out = []
    for pg in char.get("pages", []):
        for col in pg.get("columns", []):
            seq = []
            for x in col.get("cells", []):
                m = SUFFIX.search(str(x.get("a", "")))
                seq.append((m.group(1) or "m") if m else "?")
            s = "".join(seq)
            if re.search(r"b+a", s):
                out.append((pg.get("page"), col.get("col"), s))
    return out


def _changed_chars(base: str) -> list[Path]:
    root = Path(__file__).resolve().parents[1]
    files = set(subprocess.run(["git", "diff", "--name-only", base], cwd=root, capture_output=True, text=True).stdout.split())
    return [root / f for f in sorted(files) if f.endswith(".char.json") and (root / f).is_file()]


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    base = "origin/main"
    if "--base" in argv:
        i = argv.index("--base")
        base = argv[i + 1]
        del argv[i:i + 2]
    paths = [Path(a) for a in argv] or _changed_chars(base)
    n = 0
    for p in paths:
        try:
            char = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for pg, col, s in suspicious_columns(char):
            n += 1
            print(f"夹注读序可疑 {p.name} 页{pg} 列{col}：{s}（b 带后又出现 a 带，中间没有正文格；确认是不是 a／b 带被拆开）")
    print(f"夹注读序可疑列 {n} 个（只报不拦）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
