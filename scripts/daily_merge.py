#!/usr/bin/env python3
"""每日把 dev 合进 main（2026-10-24 用户定：流程化小改直接提交 dev，每天合一次 main）。

定时任务在洛杉矶 03:30 跑（每夜全量 check.yml 是 04:00）。仓根下：
    python3 scripts/daily_merge.py              # 全套：合入 main → 重建索引 → 全仓检查 → 开／更新 PR → 换 PR 号 → 合并
    python3 scripts/daily_merge.py --no-merge   # 只开／更新 PR，不合
    python3 scripts/daily_merge.py --dry-run    # 只报 dev 比 main 多了什么

步骤：
  1. 工作区必须干净；fetch origin main dev，切到 dev（= origin/dev）
  2. main 上有 dev 没有的提交（单独 PR 合进 main 的）→ 先 merge 进 dev；冲突就停，报冲突文件
  3. dev 与 main 内容一样 → 什么都不做
  4. 重建 index/texts，有变化就提交到 dev
  5. `local_check.py --all` 必须全过，否则推 dev、开 PR，但不合，退出码 1
  6. 推 dev；找已开的 dev→main PR，没有就开
  7. 用 merge commit 合并（不 squash：squash 会让 dev 与 main 分叉，明天的 PR 又带上今天合过的改动），再把 dev 快进到 main
退出码：0＝合了或无事可做；1＝检查没过或冲突（PR 留着）；2＝用法／环境问题。
"""
from __future__ import annotations

import argparse
import glob
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
REPO = "open-guji/book-text"
PY = sys.executable


def sh(*cmd, check=False):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"✗ {' '.join(cmd)}\n{r.stdout[-1500:]}{r.stderr[-1500:]}")
    return r


def gh(*args, retries=4, wait=20):
    """gh api；服务端 5xx（502/503/504）退避重试，别的错误立即抛。"""
    for i in range(retries + 1):
        r = subprocess.run(["gh", "api", *args], cwd=ROOT, capture_output=True, text=True)
        if not r.returncode:
            return json.loads(r.stdout) if r.stdout.strip() else None
        err = r.stderr.strip()[-800:] or r.stdout.strip()[-800:]
        if i < retries and re.search(r"HTTP 5\d\d", err):
            print(f"ⓘ gh api 服务端 5xx，{wait * (i + 1)} 秒后重试（{i + 1}/{retries}）：{err[-120:]}")
            time.sleep(wait * (i + 1))
            continue
        raise RuntimeError(err)



STALE_DAYS = 3


def _age_days(path):
    """清单存在了几天：取 git 里最早加入这个文件的提交时间；没进 git 就返回 None。"""
    r = subprocess.run(["git", "log", "--diff-filter=A", "--format=%ct", "--", path],
                       capture_output=True, text=True)
    ts = [int(x) for x in r.stdout.split() if x.isdigit()]
    return (time.time() - min(ts)) / 86400 if ts else None


def char_edits_report() -> str:
    """各册未清的改字清单（NNN.char-edits.json，docs/design/2026-10-改字清单.md）：每日合并 PR 里报条数。"""
    rows = []
    for path in sorted(glob.glob("Book/**/*.char-edits.json", recursive=True) + glob.glob("Work/**/*.char-edits.json", recursive=True)):
        try:
            with open(path, encoding="utf-8") as f:
                n = len(json.load(f).get("edits") or [])
        except Exception:  # noqa: BLE001 坏文件由 local_check 报
            n = -1
        row = f"`{path}`：{n if n >= 0 else '解析失败'} 格待同步"
        days = _age_days(path)
        if days is not None and days > STALE_DAYS:
            row = f"**{row}，已挂 {days:.0f} 天未清（超过 {STALE_DAYS} 天），请 A33 尽快 sync**"
        rows.append("- " + row)
    if not rows:
        return "改字清单：无未清条目。\n"
    return f"改字清单：{len(rows)} 册有未清条目（标点／实体待 A33 用 `char_edits.py sync` 同步）\n" + "\n".join(rows) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-merge", action="store_true", help="只开／更新 PR，不合")
    ap.add_argument("--dry-run", action="store_true", help="只报 dev 比 main 多了什么，不改任何东西")
    ap.add_argument("--head", default="", help="只合这个 dev 提交（放行的头）；缺省取 fetch 时的 origin/dev。合并途中 dev 被别人推了也不影响，合的就是这个提交")
    a = ap.parse_args()

    if sh("git", "status", "--porcelain", "--untracked-files=no").stdout.strip():
        print("✗ 工作区有未提交的改动，先处理")
        return 2
    # 显式 refspec：单分支克隆（remote.origin.fetch 只有 main）里 `git fetch origin dev` 不更新 origin/dev
    sh("git", "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main",
       "+refs/heads/dev:refs/remotes/origin/dev", check=True)
    # 浅克隆里两边可能找不到共同祖先（merge 报 unrelated histories），逐步加深到找得到为止
    for depth in (100, 500, 2000):
        if sh("git", "merge-base", "origin/main", "origin/dev").returncode == 0:
            break
        sh("git", "fetch", "-q", f"--deepen={depth}", "origin", "+refs/heads/main:refs/remotes/origin/main",
           "+refs/heads/dev:refs/remotes/origin/dev")
    else:
        if sh("git", "merge-base", "origin/main", "origin/dev").returncode:
            print("✗ 浅克隆加深后 main 与 dev 仍找不到共同祖先，请 `git fetch --unshallow` 后重跑")
            return 2
    # 合并固定取这个提交（C4：合并要二十多分钟，land-web 每分钟推 dev，推 dev 必被拒；合并改走侧分支 merge/<日期>，不依赖 dev 不动）
    pin = sh("git", "rev-parse", a.head or "origin/dev").stdout.strip()
    if a.head and sh("git", "merge-base", "--is-ancestor", pin, "origin/dev").returncode:
        print(f"✗ --head {a.head} 不在 origin/dev 上"); return 2
    commits = sh("git", "log", "--oneline", f"origin/main..{pin}").stdout.strip().splitlines()
    files = sh("git", "diff", "--name-only", "origin/main", pin).stdout.split()
    print(f"dev 比 main 多 {len(commits)} 个提交、{len(files)} 个文件")
    for c in commits[:30]:
        print("  ", c)
    if a.dry_run:
        return 0
    if not files:
        print("dev 与 main 内容一样，今天不用合")
        return 0

    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=-7))).strftime("%Y-%m-%d")
    side = f"merge/{today}"   # 侧分支：合并、重建索引、检查、开 PR 都在它上面做，不推 dev
    sh("git", "checkout", "-q", "-B", side, pin, check=True)
    if sh("git", "merge-base", "--is-ancestor", "origin/main", "HEAD").returncode:
        r = sh("git", "merge", "--no-ff", "-q", "origin/main", "-m", "每日合并：先合入 main 的新提交")
        if r.returncode:
            conflicted = sh("git", "diff", "--name-only", "--diff-filter=U").stdout.split()
            # char.json 逐格重放（2026-11-10 ZM 提议：以 main 为底，不用 dev 覆盖 main；真冲突取 main 并列清单）
            sys.path.insert(0, os.path.join(ROOT, "scripts", "book-text"))
            from char_replay import replay
            cell_conf = []
            for f in [x for x in conflicted if x.endswith(".char.json")]:
                st = [sh("git", "show", f":{i}:{f}").stdout for i in (1, 3, 2)]  # 1=base 3=main(theirs) 2=dev(ours)
                out, conf = replay(*st)
                if out is None:
                    continue
                with open(os.path.join(ROOT, f), "w", encoding="utf-8") as fh:
                    fh.write(out)
                sh("git", "add", f, check=True)
                cell_conf += [(f, *c) for c in conf]
                conflicted.remove(f)
            if cell_conf:
                print(f"ⓘ char.json 逐格重放：{len(cell_conf)} 格两边都改了字且不同，已取 main，请书项目复核：")
                for c in cell_conf[:50]:
                    print("   ", "\t".join(str(x) for x in c))
            if conflicted:
                sh("git", "merge", "--abort")
                print(f"✗ 合入 main 冲突（{len(conflicted)} 个文件，char.json 已能自动合的不计）：" + "、".join(conflicted[:20]))
                return 1
            sh("git", "commit", "-q", "--no-edit", check=True)
        print("已合入 main 的新提交")

    sh(PY, "scripts/book-text/build_texts_index.py", "--root", ".", check=True)
    if sh("git", "status", "--porcelain", "--", "index/texts").stdout.strip():
        sh("git", "add", "-A", "index/texts", check=True)
        sh("git", "commit", "-q", "-m", "每日合并：重建 index/texts", check=True)
        print("已重建 index/texts 并提交")

    chk = sh(PY, "scripts/local_check.py", "--all")
    ok = chk.returncode == 0
    print(chk.stdout.strip())
    sh("git", "push", "-q", "--force", "origin", f"{side}:refs/heads/{side}", check=True)

    log = sh("git", "log", "--oneline", "--no-merges", "origin/main..HEAD").stdout.strip()
    body = (f"每日 dev→main 合并（{today}，`scripts/daily_merge.py`）。\n\n提交：\n```\n{log[:6000]}\n```\n\n"
            f"`python3 scripts/local_check.py --all`：\n```\n{chk.stdout.strip()[-3000:]}\n```\n\n{char_edits_report()}")
    prs = gh(f"repos/{REPO}/pulls?state=open&base=main&head=open-guji:{side}")
    if prs:
        n = prs[0]["number"]
        gh("-X", "PATCH", f"repos/{REPO}/pulls/{n}", "-f", f"title=每日合并 dev→main（{today}）", "-f", f"body={body}")
        print(f"已更新 PR #{n}")
    else:
        try:
            n = gh(f"repos/{REPO}/pulls", "-X", "POST", "-f", "base=main", "-f", f"head={side}",
                   "-f", f"title=每日合并 dev→main（{today}）", "-f", f"body={body}")["number"]
            print(f"已开 PR #{n}")
        except RuntimeError as e:
            # 12-22：开 PR 时 502，PR 其实已建成，重试得 422（已存在同 head/base 的 PR）就退出了；先查有没有开着的，有就复用
            prs = gh(f"repos/{REPO}/pulls?state=open&base=main&head=open-guji:{side}")
            if not prs:
                raise
            n = prs[0]["number"]
            print(f"ⓘ 开 PR 报错但已有开着的 PR #{n}，复用：{str(e)[-120:]}")
            gh("-X", "PATCH", f"repos/{REPO}/pulls/{n}", "-f", f"title=每日合并 dev→main（{today}）", "-f", f"body={body}")

    if not ok:
        print(f"✗ 全仓检查没过：PR #{n} 留着不合，修好后重跑本脚本")
        return 1
    if a.no_merge:
        print(f"PR #{n} 已就绪（--no-merge，不合）")
        return 0
    head = sh("git", "rev-parse", "HEAD").stdout.strip()
    # 刚推完 GitHub 还在算能不能合（mergeable 为 null），这时合并会报 405；等它算完
    for _ in range(12):
        if gh(f"repos/{REPO}/pulls/{n}").get("mergeable") is not None:
            break
        time.sleep(5)
    try:
        gh("-X", "PUT", f"repos/{REPO}/pulls/{n}/merge", "-f", "merge_method=merge", "-f", f"sha={head}",
           "-f", f"commit_title=每日合并 dev→main（{today}） (#{n})")
    except RuntimeError as e:
        # 5xx 时服务端可能其实已合上（12-02 就是 502 但 PR 已合）：重试后再查一次 PR 状态
        try:
            merged = bool((gh(f"repos/{REPO}/pulls/{n}") or {}).get("merged"))
        except RuntimeError:
            merged = False
        if not merged:
            print(f"✗ 合并失败：{e}")
            return 1
        print(f"ⓘ 合并请求报错但 PR #{n} 实际已合并：{str(e)[-120:]}")
    print(f"✓ PR #{n} 已合并进 main")
    # dev 快进到 main 的合并提交，明天从同一点起（不快进也行，明天第 2 步会把 main 合回来，只是多一个空合并）
    sh("git", "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    # dev 能快进到 main 就快进；合并期间 dev 多了新提交（常态）就不动，明天第 2 步把 main 合回 dev
    if sh("git", "push", "-q", "origin", "origin/main:refs/heads/dev").returncode:
        print("ⓘ dev 没能快进到 main（期间有人推了 dev），明天照常把 main 合回 dev")
    sh("git", "push", "-q", "origin", f":refs/heads/{side}")   # 删侧分支
    return 0


if __name__ == "__main__":
    sys.exit(main())
