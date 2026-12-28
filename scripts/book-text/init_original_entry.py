#!/usr/bin/env python3
"""新书首次入库：建「开源古籍自校本」条目空壳（manifest.json + default/index.json，0 章）。

用法（仓根）：python3 scripts/book-text/init_original_entry.py <book_id> "<来源名，如 開源古籍CV整理（文淵閣本）>" [--root .]

空壳不能单独提交（default/index.json 章为空过不了 validate_text_format）：
本脚本之后马上跑 guji launch prepare（v01.bt_add_chapter 加第一章），两者同一提交。
章号位数：全书册数不到 10 册一位，10–99 册两位（宋书 25 册 → 01…25）。
已有条目就拒（不覆盖）。条目字段照汉书 988g89tszv、三国志 988g44mdch。
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("book_id")
    ap.add_argument("source_name")
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    b = a.book_id
    d = Path(a.root) / "Book" / b[-3] / b[-2] / b[-1] / b
    if (d / "manifest.json").exists():
        print(f"✗ {d} 已有条目，不覆盖", file=sys.stderr)
        return 1
    (d / "default").mkdir(parents=True)
    man = {"id": b, "versions": [{
        "key": "default", "kind": "self_collated", "label": "開源古籍自校本", "source": "original",
        "source_name": a.source_name, "source_url": None, "license": "CC BY-SA 4.0", "quality": "rough",
        "chapters_total": 0, "is_original": True,
        "note": "default 即 original：本项目从书影自做的文本（char／cord／norm 真源，见 docs/ORIGINAL.md），放在 default/ 方便网站读取。粗校 v0.1（proofing）。"}]}
    idx = {"version_label": "開源古籍自校本", "revision": "0.1.0", "book_id": b, "guji_markdown": "0.2.0",
           "note": "open-guji-cv 从书影整理而来；真源为 char／cord／norm.json（见 docs/ORIGINAL.md）。粗校 v0.1，待审格上网站精校。",
           "source": {"name": a.source_name, "license": "CC BY-SA 4.0"}, "total_chapters": 0,
           "fetched_at": date.today().isoformat(), "chapters": []}
    for p, o in ((d / "manifest.json", man), (d / "default" / "index.json", idx)):
        p.write_text(json.dumps(o, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已建 {d}（0 章；马上加第一章再一起提交）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
