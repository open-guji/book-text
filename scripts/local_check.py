#!/usr/bin/env python3
"""本地提交前检查：只查这次改动涉及的条目，几秒到十几秒（2026-10-20 起 PR 不再跑云端 CI，改用本脚本）。

用法（仓根下）：
    python3 scripts/local_check.py            # 对比 origin/main，查分支上全部改动＋工作区未提交改动
    python3 scripts/local_check.py --base HEAD~1
    python3 scripts/local_check.py --all      # 全仓（等同原来的云端 CI，约 1 分钟）
    python3 scripts/local_check.py --dev      # 往 dev 直接提交前：对比 origin/dev，不查索引（dev 上不提交 index/texts）

做的事（对应原 CI 的 V1／V2／V3 与索引一致）：
  V2  validate_text_format --strict --baseline，对每个改动条目 `--path <条目>`
  V1  validate-collated（全仓，2 秒；只允许存量 d59f1iqd854w/default/108.md）
  V3  check_license（全仓，1 秒）
  索引  重建 index/texts 后工作区不应多出未提交的改动（有就先 git add／提交）
  锚点  check_anchor_drift.py：char 改动后，rule:* 断点／标题仍留在旧格号上则失败
  u     check_u_continuity.py：char 改动后，旧版的字格永久编号 u 要么还在、要么进了 u_retired
  漏标  check_punct_coverage.py：改动的册里连续 120 字以上没有任何标点则失败；整段没专名只提示
  暂缓表 publish-hold.json 格式（check_publish_hold.py；没有文件或空表算通过；写坏会让整趟发布停下）
  出处  格变动出处（check_cell_provenance.py，只告警）：char 里有格变了，提交信息的「版本记录」行要有意见 id／事件 id／r 号／GUJI 卡号
没做：manifest／index 的 schema 校验（需要 guji-format 副本）、pin-drift、单元测试；这几项仍可手动跑，或随夜间全量 CI 兜底。
退出码 0 = 全过，1 = 有不通过项。
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PY = sys.executable
KNOWN_V1 = {("Work:d59f1iqd854w/default", "磁盘上有未登记的章文件")}


def sh(*cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)


def changed_entries(base):
    mb = sh("git", "merge-base", "HEAD", base)
    ref = mb.stdout.strip() if mb.returncode == 0 else base
    files = set(sh("git", "diff", "--name-only", ref).stdout.split())
    files |= set(sh("git", "ls-files", "-m", "-o", "--exclude-standard").stdout.split())
    entries = set()
    for f in files:
        p = f.split("/")
        if len(p) >= 5 and p[0] in ("Work", "Book"):
            entries.add("/".join(p[:5]))
    return sorted(entries)


#: 改了这些「规则文件」，所有书的格式校验结果都可能变（例：往 codepoints.json 加归一键而书文还没改，
#: 12-24 刋→刊 只加了键，提交时 local_check 只看改动条目＝全绿，每日合并 --all 才整班判红、挡住合并）。
RULE_FILES = ("scripts/codepoints.json", "scripts/validate_text_format.py", "scripts/annotation_check.py", "scripts/table_check.py")


def rules_changed(base):
    mb = sh("git", "merge-base", "HEAD", base)
    ref = mb.stdout.strip() if mb.returncode == 0 else base
    files = set(sh("git", "diff", "--name-only", ref).stdout.split())
    files |= set(sh("git", "ls-files", "-m", "-o", "--exclude-standard").stdout.split())
    return sorted(f for f in files if f in RULE_FILES)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main", help="对比基准，缺省 origin/main")
    ap.add_argument("--all", action="store_true", help="V2 查全仓而不只查改动条目")
    ap.add_argument("--dev", action="store_true",
                    help="往 dev 直接提交前用：基准缺省改 origin/dev，跳过索引检查（每日合并时统一重建）")
    args = ap.parse_args()
    if args.dev and args.base == "origin/main":
        args.base = "origin/dev"

    full_format = args.all
    if not args.all:
        _rc = rules_changed(args.base)
        if _rc:
            print(f"改了规则文件 {', '.join(_rc)}：影响所有书，V2 格式校验改查全仓（加归一键要和书文改字放同一个提交）")
            full_format = True

    results = []

    def report(name, ok, detail=""):
        results.append(ok)
        print(f"{'通过' if ok else '失败'}  {name}" + (f"  {detail}" if detail else ""))

    if full_format:
        targets = [None]
    else:
        targets = changed_entries(args.base)
        print(f"改动条目 {len(targets)} 个" + (": " + ", ".join(t.split('/')[-1] for t in targets[:8]) if targets else ""))

    bl = os.path.join(ROOT, "scripts", "format_baseline.json")
    for t in targets:
        cmd = [PY, "scripts/validate_text_format.py", ".", "--strict", "--baseline", bl]
        if t:
            cmd += ["--path", t]
        r = sh(*cmd)
        tail = [l for l in r.stderr.splitlines() if l.strip()][-1:] or [""]
        report(f"V2 格式校验 {t or '全仓'}", r.returncode == 0, "" if r.returncode == 0 else tail[0])
        if r.returncode != 0:
            print(r.stdout[-1500:])
            if "F-OV-02" in r.stdout:
                print(f"   改字后校验字没跟上，修：python3 scripts/book-text/sync_sums.py --base {args.base}")

    r = sh(PY, "scripts/validate-collated.py", "--root", ".", "--json")
    try:
        d = json.loads(r.stdout)
        extra = [p for p in d["problems"] if (p["wid"], p["kind"]) not in KNOWN_V1]
        report("V1 整理本校验", not extra, f"新问题 {len(extra)} 个" if extra else "")
        for p in extra[:10]:
            print("   ", p)
    except Exception as e:  # noqa: BLE001
        report("V1 整理本校验", False, f"输出读不出来：{e}")

    r = sh(PY, "scripts/check_publish_hold.py", ROOT)
    report("暂缓表 publish-hold.json 格式", r.returncode == 0, "" if r.returncode == 0 else r.stdout[-800:])

    r = sh(PY, "scripts/check_license.py", ".")
    report("V3 授权串", r.returncode == 0, "" if r.returncode == 0 else r.stdout[-500:])

    # 锚点漂移（2026-11-07，第31册补字后断点错位事件）：char 增删字后，旧锚点上的断点／标题没跟着挪就失败
    if not args.all:
        r = sh(PY, "scripts/check_anchor_drift.py", "--base", args.base)
        print(r.stdout.rstrip())
        if r.returncode and r.stderr.strip():
            print(r.stderr.rstrip()[-800:])      # 脚本崩了也要有明细
        report("锚点漂移（断点／标题随改字挪位）", r.returncode == 0,
               "" if r.returncode == 0 else "见上；确认是误报（如旧列尾重复字）时在提交说明里写明")

    # 字格永久编号 u（2026-11-24，char v0.6）：旧版有的 u 不许悄悄丢、u_max 不减、作废号不复活
    if not args.all:
        r = sh(PY, "scripts/check_u_continuity.py", "--base", args.base)
        print(r.stdout.rstrip())
        report("u 连续性（旧 u 还在或已登记作废）", r.returncode == 0,
               "" if r.returncode == 0 else "见上；补字删字用 scripts/book-text/char_edits.py uid 发号、记作废")

    # 整段漏标（2026-12-24，26 册尾段没标点事件）
    r = sh(PY, "scripts/check_punct_coverage.py", *(["--all"] if args.all else ["--base", args.base]))
    print(r.stdout.rstrip())
    if r.returncode and r.stderr.strip():
        print(r.stderr.rstrip()[-800:])
    report("标点没有整段漏标", r.returncode == 0, "" if r.returncode == 0 else "见上；补齐再推")

    if args.dev:
        print("跳过  索引 index/texts（dev 上不提交，每日合并时重建）")
        staged = sh("git", "diff", "--name-only", args.base, "--", "index/texts").stdout.split()
        report("dev 上没有改 index/texts", not staged, f"{len(staged)} 个文件，请撤回（git checkout {args.base} -- index/texts）" if staged else "")
    else:
        before = set(sh("git", "status", "--porcelain", "--", "index/texts").stdout.splitlines())
        r = sh(PY, "scripts/book-text/build_texts_index.py", "--root", ".")
        after = set(sh("git", "status", "--porcelain", "--", "index/texts").stdout.splitlines())
        new = after - before
        report("索引 index/texts 与数据一致", r.returncode == 0 and not new,
               "重建后多出未提交的改动，请 git add／提交 index/texts" if new else "")

    # 夹注读序可疑（ZM 12-24，殿本 01 册 88:2／182:9）：只告警，不影响退出码
    r = sh(PY, "scripts/check_jiazhu_order.py", "--base", args.base)
    print(r.stdout.strip() or "夹注读序：（无输出）")

    # 格变动出处（GUJI-733）：缺省只告警，不影响退出码；跑顺后改 --strict 转红
    r = sh(PY, "scripts/check_cell_provenance.py", "--base", args.base)
    print(r.stdout.strip() or "格变动出处：（无输出）")

    ok = all(results)
    print("\n全部通过" if ok else "\n有不通过项")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
