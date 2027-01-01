#!/usr/bin/env python3
"""每日把 dev 合进 main（2026-10-24 用户定：流程化小改直接提交 dev，每天合一次 main）。

定时任务在洛杉矶 03:30 跑（每夜全量 check.yml 是 04:00）。仓根下：
    python3 scripts/daily_merge.py              # 全套：合入 main → 重建索引 → 全仓检查 → 开／更新 PR → 换 PR 号 → 合并
    python3 scripts/daily_merge.py --no-merge   # 只开／更新 PR，不合
    python3 scripts/daily_merge.py --dry-run    # 只报 dev 比 main 多了什么

全套合并还要求 dev 上有本放行号的人裁核对结果（见 ``ruling_check_problem``）。
步骤（2026-12-23 起「钉提交」：整班只用一个放行过的提交，中途 dev 再有新提交不受影响，留给下一班）：
  0. 钉哪个提交：`--pin <sha>`／环境变量 GUJI_MERGE_PIN／标签 `merge-approved`（复查方放行时
     `git push -f origin <sha>:refs/tags/merge-approved`）；全套合并没有放行记录就不合、退出码 1 报警。
     `--dry-run`、`--no-merge` 没有放行记录时退回用当时的 origin/dev。
  1. 工作区必须干净；fetch origin main dev 和标签，切到钉住的提交（工作分支 merge-work）
  2. main 上有 dev 没有的提交（单独 PR 合进 main 的）→ 先 merge 进 dev；冲突就停，报冲突文件
  3. dev 与 main 内容一样 → 什么都不做
  4. 重建 index/texts，有变化就提交到 dev
  5. `local_check.py --all` 必须全过，否则推 dev、开 PR，但不合，退出码 1
  6. 推临时分支 merge/<日期>（不推 dev）；找已开的 merge/<日期>→main PR，没有就开
  7. 用 merge commit 合并（不 squash），再把 main 合回 dev（推被拒就重取 dev 再合再推，最多 4 次；
     仍不行只报警，不算这班失败）、删临时分支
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_publish_hold  # noqa: E402  发布暂缓表 publish-hold.json 的检查／合并时删无文件行
import merge_hold  # noqa: E402  暂缓册（scripts/merge_hold.json），见该模块说明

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

RULING_CHECK = "scripts/ruling_check.json"
HOLD_SINCE = "scripts/ruling_hold_since.json"     # 因人裁违例扣着的册从哪天起扣（本脚本维护）


def ruling_check_problem(text: str | None, pin: str) -> str:
    """本放行号有没有过“改字盖掉人裁”的核对（GM 12-29）；"" ＝核过了，否则是原因（整班不合）。
    违例本身不停整班，由 ``ruling_holds`` 把那几册留在 main 现状。

    核对工具在 guji-manager：``python -m guji_manager.ops.ruling_guard --repo <本仓> --head <放行号> --out scripts/ruling_check.json``
    （要中心库只读令牌，本工作流没有，所以只认它写好、推到 dev 的结果）。要改得和用户裁定不一样，
    在 ``scripts/ruling_override_sources.tsv`` 登记更晚的用户原话出处后重跑。
    """
    if not text:
        return f"dev 上没有 {RULING_CHECK}"
    try:
        res = json.loads(text)
        head, bad = res["head"], res["violations"]
        # 扣册按条目 id 找目录；不能拿 ws 顶替（beixing-guben、youxue-aotou 的 ws 不是条目 id，会一个文件没扣、违例照进 main）
        if any(not x.get("book") or not x.get("vol") for x in bad):
            return f"{RULING_CHECK} 有违例没写明哪本（book）哪册；用新版 guji-manager ops/ruling_guard 重出"
    except (ValueError, KeyError, TypeError, AttributeError):
        return f"{RULING_CHECK} 读不懂"
    if head != pin:
        return f"{RULING_CHECK} 核的是 {str(head)[:9]}，不是本放行号 {pin[:9]}"
    return ""


def ruling_holds(text: str | None, holds: list) -> list[dict]:
    """暂缓名单 ∪ 违例所在册（按书合并）。``text`` 要先过 ``ruling_check_problem``；None＝原样返回。"""
    out = [{**h, "vols": list(h["vols"])} for h in holds]
    if not text:
        return out
    by_ws = {h["ws"]: h for h in out}
    for x in json.loads(text)["violations"]:
        book, vol = x["book"], x["vol"]
        h = by_ws.get(book)
        if h is None:
            h = by_ws[book] = {"ws": book, "vols": [], "why": "改字与用户裁定不同", "by": "ruling_guard",
                               "until": "改回裁定字或登记用户原话出处后重跑 ruling_guard"}
            out.append(h)
        if vol not in h["vols"]:
            h["vols"].append(vol)
            if "改字与用户裁定不同" not in h["why"]:
                h["why"] += "；另因改字与用户裁定不同扣册（见下）"
    return out


def ruling_keys(text: str | None) -> list[str]:
    """违例所在的册，``条目id/册``。"""
    return sorted({f"{x['book']}/{x['vol']}" for x in json.loads(text)["violations"]}) if text else []


def ruling_leaks(keys: list[str], pin: str) -> list[str]:
    """扣册之后复核：违例册在钉点里要找得到正文文件，且本班树里和 main 一样。对不上＝没扣住，整班不能合。"""
    out = []
    for k in keys:
        book, vol = k.split("/", 1)
        path = f"{merge_hold._book_dir(book)}/{vol}.char.json"
        if sh("git", "cat-file", "-e", f"{pin}:{path}").returncode or sh("git", "diff", "--quiet", "origin/main", "HEAD", "--", path).returncode:
            out.append(k)
    return out


def hold_since(old_text: str | None, keys: list[str], today: str) -> dict[str, str]:
    """本班扣着的册 → 起扣日（沿用 main 上记的，新扣的记今天；不再扣的去掉）。"""
    try:
        old = json.loads(old_text or "{}")
    except ValueError:
        old = {}
    return {k: old.get(k) or today for k in keys}


def hold_days_note(since: dict[str, str], today: str) -> str:
    if not since:
        return ""
    lines = []
    for k, d in sorted(since.items()):
        n = (dt.date.fromisoformat(today) - dt.date.fromisoformat(d)).days
        line = f"{k}：已扣 {n} 天（{d} 起）"
        lines.append(f"- **{line}，超过 2 天，请那条书线处理**" if n > 2 else f"- {line}")
    return "**因改字与用户裁定不同扣着的册（发给那条书线：改回裁定字，或登记用户原话出处）：**\n" + "\n".join(lines) + "\n"


def _held(x: dict, holds) -> bool:
    return any(h.get("ws") == (x.get("book") or x.get("ws")) and x.get("vol") in (h.get("vols") or ()) for h in holds)


def ruling_check_notes(text: str | None, holds: list | tuple = ()) -> str:
    """闸放过或只列出的格，写进日志和 PR 正文（CV0 12-29 条件）：带出处放过、暂缓册略过、已登记、认不定、删掉的裁定格。"""
    try:
        res = json.loads(text or "")
    except ValueError:
        return ""
    groups = [
        ("带用户原话出处放过", res.get("overridden"), "source"),
        ("改字与用户裁定不同（所在册本班保持 main 版，不进 main）", [x for x in res.get("violations") or [] if _held(x, holds)], None),
        ("已登记（已核／暂缓）只列不挡", res.get("listed"), "why"),
        ("认不定是本人裁的，只列不挡", res.get("unverified"), "why"),
        ("用户裁过、本批删掉的格", res.get("deleted_ruled_cells"), None),
    ]
    out = []
    for title, rows, extra in groups:
        if not rows:
            continue
        lines = [f"- {x.get('ws')} 册{x.get('vol')} u{x.get('u')}：裁定「{x.get('want')}」"
                 + (f"改成「{x.get('got')}」" if x.get("got") is not None else "")
                 + (f"（{x[extra]}）" if extra and x.get(extra) else "") for x in rows[:60]]
        if len(rows) > 60:
            lines.append(f"- …另 {len(rows) - 60} 格见 {RULING_CHECK}")
        out.append(f"**{title}（{len(rows)} 格）：**\n" + "\n".join(lines))
    return "\n\n".join(out) + ("\n" if out else "")


def _age_days(path: str) -> float | None:
    """这份清单进 git 到现在几天（按最近一次新增它的提交时间；同步后删掉、又新登记算新的一份）。查不到返回 None。"""
    r = sh("git", "log", "--diff-filter=A", "--format=%ct", "--", path)
    times = r.stdout.split()
    if r.returncode or not times:
        return None
    return (time.time() - int(times[0])) / 86400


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


def resolve_pin(ref: str, explicit: bool):
    """钉住的提交完整 sha；找不到（标签不存在）返回 None；给了但不是 dev 的祖先返回 "BAD"。"""
    r = sh("git", "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
    if r.returncode or not r.stdout.strip():
        if explicit:
            print(f"✗ 钉住的提交 {ref} 取不到")
            return "BAD"
        return None
    sha = r.stdout.strip()
    if sh("git", "merge-base", "--is-ancestor", sha, "origin/dev").returncode:
        print(f"✗ 钉住的提交 {sha[:9]} 不在 origin/dev 上（被改写过？），不合")
        return "BAD"
    return sha


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-merge", action="store_true", help="只开／更新 PR，不合")
    ap.add_argument("--dry-run", action="store_true", help="只报 dev 比 main 多了什么，不改任何东西")
    ap.add_argument("--pin", "--head", dest="pin", help="本班合哪个提交（缺省：环境变量 GUJI_MERGE_PIN，再缺省：标签 merge-approved）")
    a = ap.parse_args()

    if sh("git", "status", "--porcelain", "--untracked-files=no").stdout.strip():
        print("✗ 工作区有未提交的改动，先处理")
        return 2
    # 显式 refspec：单分支克隆（remote.origin.fetch 只有 main）里 `git fetch origin dev` 不更新 origin/dev
    sh("git", "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main",
       "+refs/heads/dev:refs/remotes/origin/dev", "+refs/tags/merge-approved:refs/tags/merge-approved")
    sh("git", "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main",
       "+refs/heads/dev:refs/remotes/origin/dev", check=True)
    pin = resolve_pin(a.pin or os.environ.get("GUJI_MERGE_PIN") or "merge-approved", explicit=bool(a.pin or os.environ.get("GUJI_MERGE_PIN")))
    if pin is None:
        if a.dry_run or a.no_merge:
            pin = sh("git", "rev-parse", "origin/dev").stdout.strip()
            print(f"ⓘ 没有放行记录（标签 merge-approved），本次只看／只开 PR，用当时的 origin/dev {pin[:9]}")
        elif os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            # 12-24 20:4xZ 改（总管令）：定时触发到班、dev 比 main 多、却没有放行记录＝这班没人要放行号，不能悄悄退出
            #（19:30Z 班就这样漏了一小时没人知道）。工作流 check 作业保证到这里时 dev 确有 main 缺的提交；本作业变红并开／更新「每日合并失败」issue，提醒 GM2 与 GM4。
            print("⚠ 定时触发、dev 比 main 多，但没有放行记录（没给 --pin／GUJI_MERGE_PIN，也没有标签 merge-approved）：这班还没人要放行号。"
                  "请 GM4 向 GM2 要放行号后手动触发（带 pin）。本作业变红并开 issue 提醒。")
            return 1
        else:
            print("✗ 今天没合：没有放行记录（没给 --pin／--head／GUJI_MERGE_PIN，也没有标签 merge-approved）。"
                  "复查方放行后 `git push -f origin <sha>:refs/tags/merge-approved`，再触发。（本作业会变红并开／更新「每日合并失败」issue 报警）")
            return 1
    elif pin == "BAD":
        return 2
    dev_head = sh("git", "rev-parse", "origin/dev").stdout.strip()
    if dev_head != pin:
        ahead = sh("git", "rev-list", "--count", f"{pin}..origin/dev").stdout.strip()
        print(f"ⓘ 本班只合钉住的提交 {pin[:9]}；dev 现在是 {dev_head[:9]}，比它多 {ahead} 个提交，留给下一班")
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
    commits = sh("git", "log", "--oneline", f"origin/main..{pin}").stdout.strip().splitlines()
    files = sh("git", "diff", "--name-only", "origin/main", pin).stdout.split()
    print(f"钉住的提交 {pin[:9]} 比 main 多 {len(commits)} 个提交、{len(files)} 个文件")
    for c in commits[:30]:
        print("  ", c)
    if a.dry_run:
        return 0
    if not files:
        print("dev 与 main 内容一样，今天不用合")
        return 0
    r = sh("git", "show", f"origin/dev:{RULING_CHECK}")
    checked = r.stdout if not r.returncode else None
    why = ruling_check_problem(checked, pin)
    if why:
        print(f"{'ⓘ' if a.no_merge else '✗'} 人裁核对没过：{why}")
        if not a.no_merge:
            return 1

    sh("git", "checkout", "-q", "-B", "merge-work", pin, check=True)
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=-7))).strftime("%Y-%m-%d")
    branch = f"merge/{today}"
    if sh("git", "merge-base", "--is-ancestor", "origin/main", "HEAD").returncode:
        r = sh("git", "merge", "--no-ff", "-q", "origin/main", "-m", "每日合并：先合入 main 的新提交")
        if r.returncode:
            conflicted = sh("git", "diff", "--name-only", "--diff-filter=U").stdout.split()
            # 暂缓册的冲突先解开（下面 apply_hold 反正改回 main 版）
            freed = merge_hold.resolve_held_conflicts(conflicted, ruling_holds(None if why else checked, merge_hold.load_holds_union(pin)))
            if freed:
                print(f"ⓘ 暂缓册的冲突按暂缓规则解开 {len(freed)} 个文件：" + "、".join(freed[:20]))
                conflicted = [x for x in conflicted if x not in freed]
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

    holds = ruling_holds(None if why else checked, merge_hold.load_holds_union(pin))       # 钉住的提交里的名单 ∪ dev 现头的名单：撤销要进 pin 才生效，新加立刻生效（12-28 GM2）；缺 why／by／until 的条目直接报错、不合
    if holds:
        held_files = merge_hold.apply_hold(holds, "origin/main")
        print(f"ⓘ 暂缓册 {len(holds)} 条：{len(held_files)} 个文件保持 main 版，本班不合：" + "；".join(
            f"{h['ws']} 册{','.join(h['vols'])}（{h['why']}｜{h['by']}｜撤：{h['until']}）" for h in holds))

    # publish-hold.json：被 merge_hold 挡在 main 外的册没有文件，发布时 apply-hold 会因「main 和钉住提交里都没有这一册」退出，全站停发
    # （12-28 data.yml 全量因汉书 26 等失败）。套完暂缓后删掉这类行；已在 main／本班放行的册行不动。
    _pruned = check_publish_hold.prune_for_merge(".")
    if _pruned:
        sh("git", "add", "publish-hold.json", check=True)
        sh("git", "commit", "-q", "-m", "每日合并：publish-hold 删去 main 没有的册行：" + "，".join(f"{b}/{v}" for b, v in _pruned), check=True)
        print(f"ⓘ publish-hold 删去 {len(_pruned)} 行（册不在这棵树里）：" + "，".join(f"{b}/{v}" for b, v in _pruned))

    keys = ruling_keys(None if why else checked)
    ruling_notes = ""
    if not why:
        leaks = ruling_leaks(keys, pin)
        if leaks:
            print("✗ 违例册没扣住（正文文件找不到或仍和 main 不同），本班不合：" + "、".join(leaks))
            return 1
        r = sh("git", "show", f"origin/main:{HOLD_SINCE}")
        old = r.stdout if not r.returncode else None
        since = hold_since(old, keys, today)
        if since or old:
            with open(os.path.join(ROOT, HOLD_SINCE), "w", encoding="utf-8") as f:
                json.dump(since, f, ensure_ascii=False, indent=1)
                f.write("\n")
            sh("git", "add", HOLD_SINCE, check=True)
            if sh("git", "diff", "--cached", "--quiet", "--", HOLD_SINCE).returncode:
                sh("git", "commit", "-q", "-m", "每日合并：记因人裁违例扣册的起始日", check=True)
        ruling_notes = "\n".join(x for x in (hold_days_note(since, today), ruling_check_notes(checked, holds)) if x)
    if ruling_notes:
        print(ruling_notes)

    sh(PY, "scripts/book-text/build_texts_index.py", "--root", ".", check=True)
    if sh("git", "status", "--porcelain", "--", "index/texts").stdout.strip():
        sh("git", "add", "-A", "index/texts", check=True)
        sh("git", "commit", "-q", "-m", "每日合并：重建 index/texts", check=True)
        print("已重建 index/texts 并提交")

    chk = sh(PY, "scripts/local_check.py", "--all")
    ok = chk.returncode == 0
    print(chk.stdout.strip())
    fl = sh(PY, "scripts/check_first_launch.py", "--base", "origin/main")      # 首次进 main 的册要有用户原话出处（GM2 12-28 总管令）；套完暂缓之后查
    print(fl.stdout.strip())
    if fl.returncode != 0:
        ok = False
        chk.stdout = (chk.stdout or "") + "\n" + fl.stdout
    sh("git", "push", "-q", "-f", "origin", f"HEAD:refs/heads/{branch}", check=True)

    log = sh("git", "log", "--oneline", "--no-merges", "origin/main..HEAD").stdout.strip()
    body = (f"每日 dev→main 合并（{today}，`scripts/daily_merge.py`）。\n\n提交：\n```\n{log[:6000]}\n```\n\n"
            f"`python3 scripts/local_check.py --all`：\n```\n{chk.stdout.strip()[-3000:]}\n```\n\n{char_edits_report()}"
            + (f"\n{ruling_notes[:12000]}" if ruling_notes else "")
            + ("\n**暂缓册（本班保持 main 版，不合；撤销＝删 scripts/merge_hold.json 里的条目）：**\n" + "\n".join(
                f"- {h['ws']} 册 {','.join(h['vols'])}：{h['why']}；{h['by']} 加；撤销条件：{h['until']}" for h in holds) + "\n" if holds else ""))
    prs = gh(f"repos/{REPO}/pulls?state=open&base=main&head=open-guji:{branch}")
    if prs:
        n = prs[0]["number"]
        gh("-X", "PATCH", f"repos/{REPO}/pulls/{n}", "-f", f"title=每日合并 dev→main（{today}）", "-f", f"body={body}")
        print(f"已更新 PR #{n}")
    else:
        try:
            n = gh(f"repos/{REPO}/pulls", "-X", "POST", "-f", "base=main", "-f", f"head={branch}",
                   "-f", f"title=每日合并 dev→main（{today}）", "-f", f"body={body}")["number"]
            print(f"已开 PR #{n}")
        except RuntimeError as e:
            # 12-22：开 PR 时 502，PR 其实已建成，重试得 422（已存在同 head/base 的 PR）就退出了；先查有没有开着的，有就复用
            prs = gh(f"repos/{REPO}/pulls?state=open&base=main&head=open-guji:{branch}")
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
    # 把 main 合回 dev（dev 可能已在本班运行期间前进：重取 dev 再合再推，最多 4 次；仍不行只报警，不算本班失败）
    for i in range(4):
        sh("git", "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main", "+refs/heads/dev:refs/remotes/origin/dev")
        # 重建索引会改 <书>/default/index.json 的 headings 却不提交（本班已推完、已合进 main），
        # 工作区留着这些未提交改动会让下面的 checkout 失败（12-30、01-01 两次）；这里丢掉，dev 上的版本以 origin/dev 为准
        sh("git", "reset", "-q", "--hard", "HEAD")
        sh("git", "checkout", "-q", "-f", "-B", "dev", "origin/dev", check=True)
        if sh("git", "merge-base", "--is-ancestor", "origin/main", "HEAD").returncode:
            # 暂缓册：dev 上的新内容原样保留（merge_hold.merge_back）；没有暂缓册就是原来的普通合并
            if not merge_hold.merge_back(holds, "origin/main"):             # holds＝上面同一班开头读的那份，不重读
                print("⚠ 把 main 合回 dev 冲突，没合；下一班开头会再合，冲突文件请书项目看")
                break
        if sh("git", "push", "-q", "origin", "dev").returncode == 0:
            print("已把 main 合回 dev")
            break
        print(f"ⓘ 推 dev 被拒（期间有人推了 dev），重取再合（{i + 1}/4）")
        time.sleep(5)
    else:
        print("⚠ 4 次都没能把 main 合回 dev，下一班开头会再合")
    sh("git", "push", "-q", "origin", "--delete", f"refs/heads/{branch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
