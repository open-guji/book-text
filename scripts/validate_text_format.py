#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
book-text 文本格式校验器（T5 道，服务
项目进展/古籍文本/整体设计/2026-09-book-text格式规范.md；T6 道加基线机制）

按规范里的规则编号（F-CE-*／F-MD-*／F-FT-*／F-FR-*／F-SRC-*／F-ALL-*）逐条计数
不合规处。规则分两档：

  HARD（结构性缺陷，与「新入库/存量」无关，任何时候都不该有）
      —— --strict 时只看这一档，非 0 就退出码 1。
  SOFT（记法/风格类，存量按 09-14 裁决「不全面返工、逐本随整理自然转」，
        大量旧形态本来就该继续存在）
      —— 只报数，**不进 --strict 的失败条件**，否则 --strict 在这仓上
         永远不可能通过（比如夹注记法新旧四种并存是已知且允许的现状）。

这条 HARD/SOFT 划分本身写在规范 §七，不是本脚本自创。

结构（2026-09-30 起，#307；本脚本 10-02 按 #346 改认新结构）：
    <Work|Book>/<c1>/<c2>/<c3>/<id>/manifest.json   版本清单（versions[].key／kind）
    <id>/<key>/index.json ＋ NNN.md（整理本另有 NNN.json）   一个版本
    <id>/fragments/*.json                          辑佚
本脚本不再按目录名猜，而是读各条目的 manifest.json 找版本目录：kind=collated 的版本按「整理本」
规则（旧 collated_edition/）验，其余 kind 的版本按「全文」规则（旧 full_text/<key>/）验。
旧结构（collated_edition/、full_text/）不再识别；基线 key 也随之换成新路径，旧基线作废重建。

扫 0 档判失败（validate-collated.py 记过的坑：路径写死或写错时 glob 匹配
不到任何文件，脚本会安静地印出"全部合规"，跟真的全绿长得一模一样）：
本脚本按四类资产分别打印扫描档数，四类总和为 0 时退出码 2，不静默过关。

T6 道新增（存量基线，见 项目进展/总调度/古籍索引三块/任务书/T6-格式存量基线与清账.md）：
每条 HARD 违规按「文件路径＋序号（sections[] 则是 section 下标，其余规则是文件内
第几次命中）＋规则号」编一把 key。`--baseline` 指向的 json 冻结的就是这一整套 key。
    --baseline <json>                    读取该基线，配合 --strict 时只对不在基线里
                                          （新违规）的项计入失败；文件不存在时改为
                                          「冻结当前全部违规」写出该文件（初建基线）。
    --baseline <json> --update-baseline  收缩式刷新：现基线里「这次仍违规」的项保留，
                                          「这次已不违规」的项剔除；**不把新违规加进基线**
                                          （基线只减不增）。--path 限定时只动该范围内的
                                          basel key，范围外的原样保留。
    --path <某部书或某子树的目录>          只扫这棵子树（相对 root，或 root 下的绝对路径），
                                          key 仍按 root 算相对路径，基线可跨范围合用。

用法：
    python3 validate_text_format.py <book-text 根>
    python3 validate_text_format.py <book-text 根> --json out.json
    python3 validate_text_format.py <book-text 根> --strict   # CI 用：HARD 非 0 退出 1
    python3 validate_text_format.py <book-text 根> --path Work/x/x/x/<id> --strict
    python3 validate_text_format.py <book-text 根> --baseline format_baseline.json --strict
    python3 validate_text_format.py <book-text 根> --baseline format_baseline.json --update-baseline
    python3 validate_text_format.py --selftest                # 造坏样本自测，不需要仓
"""
import argparse
import collections
import datetime
import glob as _glob
import hashlib
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zi_convert import classify as _zi_classify  # noqa: E402 — 复用 T26 组字分类，见 F-MD-11
import original_version as OV  # noqa: E402 — original 三线版本号（T67 #400），见 F-OV-*
import cell_uid as CU  # noqa: E402 — 字格永久编号 u（F-OV-18）
import annotation_check as AC  # noqa: E402 — 叠格 .n（F-OV-20）、标注层（F-OV-21）
import table_check as TC  # noqa: E402 — 表格（F-OV-22）

sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None

# ---------------------------------------------------------------------------
# 不生效区遮罩（与画像脚本、guji-markdown spec §0.1 同一口径）
# ---------------------------------------------------------------------------
_FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.S | re.M)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_INLINE_CODE_RE = re.compile(r"`[^`]*`")


def mask_inert(text: str) -> str:
    def blank(m):
        return " " * len(m.group(0))

    text = _FENCE_RE.sub(blank, text)
    text = _COMMENT_RE.sub(blank, text)
    text = _INLINE_CODE_RE.sub(blank, text)
    return text


LONG_HEADING_MAX = 60   # F-OV-12L：目录标题超过此字数告警（见规则注释）
_ANGLE_JZ_RE = re.compile(r"⟨([^⟨⟩]*)⟩")
_HEX_RE = re.compile(r"〔([^〔〕]*)〕")
_WIDE_PAREN_RE = re.compile(r"（（(.*?)））", re.S)
_PAGE_COMMENT_RE = re.compile(r"<!--\s*p\d+\s*-->")

_T26_QW_RE = re.compile(r"\[\[[^\[\]]*\]\]")
_T26_QZ_RE = re.compile(r"□\{guess=[^\s{}]+\}")


def t26_new_syntax_counts(masked_text: str):
    """T26（guji-markdown 0.2.0）三条新语法的出现次数，仅统计、不判违规：
    阙文 `[[…]]`、缺字猜测 `□{guess=…}`、夹注内分行 `<a|b>`。
    分行计数认的是「`<…>` 夹注内容含字面 `|`」，转义 `\\|`（只在 `:::table`
    格内才需要转义，见 guji-markdown spec §1／§15）同样计入——渲染时它仍是
    分行点，统计口径与渲染行为一致。"""
    qw = len(_T26_QW_RE.findall(masked_text))
    qz = len(_T26_QZ_RE.findall(masked_text))
    jz_split = 0
    for line in masked_text.splitlines():
        i, L = 0, len(line)
        while True:
            i = line.find("<", i)   # 绝大多数行没有 <：直接跳到下一个 <（CI 提速，行为不变）
            if i == -1:
                break
            j = i + 1
            if j < L:
                c = line[j]
                if not (c.isascii() and (c.isalpha() or c in "/!?> \t")):
                    close = line.find(">", j)
                    if close != -1:
                        content = line[j:close]
                        if content.strip() and "|" in content:
                            jz_split += 1
                        i = close + 1
                        continue
            i += 1
    return {"阙文 [[…]]": qw, "缺字猜测 □{guess=…}": qz, "夹注分行 <a|b>": jz_split}


def spec_angle_jiazhu_count(masked_text: str):
    """guji-markdown spec §1 生效条件下真正的 <…> 夹注计数（按行）。"""
    n = 0
    for line in masked_text.splitlines():
        i, L = 0, len(line)
        while True:
            i = line.find("<", i)
            if i == -1:
                break
            j = i + 1
            if j < L:
                c = line[j]
                if not (c.isascii() and (c.isalpha() or c in "/!?> \t")):
                    close = line.find(">", j)
                    if close != -1 and line[j:close].strip():
                        n += 1
                        i = close + 1
                        continue
            i += 1
    return n


def iter_jz_spans(masked_text: str):
    """按 spec §1 生效条件逐一取出 <…> 夹注的内容，供 F-MD-11 复用（不只计数）。"""
    for line in masked_text.splitlines():
        i, L = 0, len(line)
        while True:
            i = line.find("<", i)
            if i == -1:
                break
            j = i + 1
            if j < L:
                c = line[j]
                if not (c.isascii() and (c.isalpha() or c in "/!?> \t")):
                    close = line.find(">", j)
                    if close != -1 and line[j:close].strip():
                        yield line[j:close]
                        i = close + 1
                        continue
            i += 1


def unclosed_hex_count(masked_text: str):
    """〔…〕同行未闭合处数（F-MD-03）：逐行数 〔 与 〕 是否配平。"""
    total = 0
    docs_hit = False
    for line in masked_text.splitlines():
        d = line.count("〔") - line.count("〕")
        if d != 0:
            total += abs(d)
            docs_hit = True
    return total, docs_hit


_DIRECTIVE_OPEN_RE = re.compile(r"^:::([\w-]+)")
_DIRECTIVE_CLOSE_RE = re.compile(r"^:::\s*$")
# render_notation() 单元格结尾后缀：可选 `{colspan}` 再可选 `^rowspan`；裸续格标记
# "^"（无数字）落进 body 分支，colspan 按默认值 1 处理——与 table_convert.py 的
# _token_colspan 同一条正则、同一个语义（T22，见 2026-09-表格记法方案.md §二）。
_TABLE_TOKEN_SUFFIX_RE = re.compile(r"^(?P<body>.*?)(?:\{(?P<colspan>\d+)\})?(?:\^(?P<rowspan>\d+))?$")


def _table_token_colspan(token):
    m = _TABLE_TOKEN_SUFFIX_RE.match(token)
    if m and m.group("colspan"):
        return int(m.group("colspan"))
    return 1


def _table_row_cols(line):
    s = line[1:] if line.startswith("!") else line
    sentinel = "\x01"
    tokens = s.replace("\\|", sentinel).split(" | ")
    return sum(_table_token_colspan(t.replace(sentinel, "\\|")) for t in tokens)


def scan_table_blocks(masked_text):
    """在已遮罩（code fence／HTML 注释／行内 code 已挖空）的文本里找 `:::table` 容器块
    （F-MD-09）。guji-markdown 容器块不嵌套（`:::tt`／`:::table` 现状用法一致）：
    一个 open 后，下一行裸 `:::` 就是它的 close；如果在关闭前又遇到另一个 open，
    判前一个未闭合。返回 (blocks, unclosed_count)；blocks 是 [(name='table' 的)
    (start_line_idx, end_line_idx, body_lines)]。"""
    if ":::" not in masked_text:   # 没有容器指令的文本（绝大多数）直接过，不逐行跑正则
        return [], 0
    lines = masked_text.splitlines()
    blocks = []
    unclosed = 0
    pending = None  # (name, start_idx)
    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        om = _DIRECTIVE_OPEN_RE.match(line)
        cm = _DIRECTIVE_CLOSE_RE.match(line)
        if om:
            if pending is not None and pending[0] == "table":
                unclosed += 1
            pending = (om.group(1), i)
        elif cm and pending is not None:
            if pending[0] == "table":
                blocks.append((pending[1], i, lines[pending[1] + 1 : i]))
            pending = None
    if pending is not None and pending[0] == "table":
        unclosed += 1
    return blocks, unclosed


def check_table_block_cols(body_lines):
    """`:::table` 块内容行（不含 `:::table`/`:::` 本身）列数是否处处等于表头列数
    （展开 `{n}` colspan／`^` 续格之后）。返回 (header_cols, [(行下标, 实际列数), ...])。"""
    rows = [l for l in body_lines if l.strip() != ""]
    if not rows:
        return 0, []
    header_cols = _table_row_cols(rows[0])
    problems = [(ri, n) for ri, r in enumerate(rows) if (n := _table_row_cols(r)) != header_cols]
    return header_cols, problems


def jload(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except Exception as e:  # noqa: BLE001 — 校验器需要把任何解析失败都当一条违规上报
        return None, str(e)


# ---------------------------------------------------------------------------
# 各规则校验
# ---------------------------------------------------------------------------

# 新结构整理本版本 index.json 用 chapters[] 取代旧的 juan_files（章文件 NNN.json／NNN.md）
CE_REQUIRED_FIELDS = ["work_id", "total_entries", "chapters", "text_quality", "revision", "revised_at"]
# F-CE-03 裁决（文本总管 2026-09-26 09:1x）：新入库只许 5 正式值；placeholder 仅存量占位。
CE_TYPE_OFFICIAL = {"catalog", "anthology", "collated_edition", "kaozhen", "fragment_collection"}
CE_TYPE_KNOWN = CE_TYPE_OFFICIAL | {"placeholder"}
TQ_GRADE_KNOWN = {"rough", "fine", "ocr", "source", "placeholder", "none"}
# 全文 index.json 必填（09-26 文本总管按 E-11 修订）：公共键＋按层的归属键＋抓取时间二选一。
# 原表按旧 Book 全文写死 book_id／scraped_at／scraped_from，Work 层（full_text/<key>/）按 E-11 用 work_id、fetched_at。
FT_REQUIRED_FIELDS = ["chapters", "revision", "source", "total_chapters", "version_label"]
FT_OWNER_KEY = {"Book": "book_id", "Work": "work_id"}
FT_TIME_KEYS = ("fetched_at",)  # scraped_at 2026-11 并入 fetched_at（guji-format 07）
FT_CHAPTER_NAME_RE = re.compile(r"^\d+\.(md|json)$")  # 章文件 NNN.md，可另有同名 NNN.json
# T30（Kanripo 方案 B，line_is_column）新增旁档：叶码精确到列，另存 pages.tsv，
# 不是章节 md，不该被「章节文件名不符 N.md」误判。任务书原话「不要改数据迁就规则」，
# 但此处不是改数据、是给规则本身补一个此前没设计到的合法文件名，故直接放行。
FT_SIDECAR_FILES = {"index.json", "pages.tsv", "subst.tsv"}  # subst.tsv：光盤本私用碼/以圖代字換字清單（96mid1ogzk/wyg-cd）
# original（本项目从书影自做的文本）一册一组（book-text docs/ORIGINAL.md，10-06 用户定）：
# 真源 NNN.char／cord／punct／entity／norm.json，生成分支上另有 lines.md、rich.md；
# 以及版本日志 CHANGES.md。
# decision.json（候选字层）2026-11-09 sheldon 定废弃：候选、待审信息只在中心库待审单／网站 KV，见 F-OV-05。


# ---- F-OV-13 图片格与插图块（guji-format 09 guji-fig v0.1、02 §4.7、01 §3.6；GUJI-737／739）----
FIG_SCHEMA_URL = "https://open-guji.org/schema/fig/v0.1.json"
CHAR_SCHEMA_URL_V03 = "https://open-guji.org/schema/char/v0.3.json"
CHAR_SCHEMA_URL_V04 = "https://open-guji.org/schema/char/v0.4.json"
CHAR_SCHEMA_URL_V05 = "https://open-guji.org/schema/char/v0.5.json"   # 有无法识别字 unk（guji-format 02 §4.9）
CHAR_SCHEMA_URL_V06 = "https://open-guji.org/schema/char/v0.6.json"   # 有字格永久编号 u（guji-format 02 §4.10）
CORD_SCHEMA_URL_V02 = "https://open-guji.org/schema/cord/v0.2.json"
CHAR_SCHEMA_URL_V08 = "https://open-guji.org/schema/char/v0.8.json"   # 有叠格后缀 .1/.2（圈十五）的章
CHAR_SCHEMA_URL_V07 = "https://open-guji.org/schema/char/v0.7.json"   # 有两字母子列（夹注里再夹双行小注，guji-format 02 §二）
CORD_SCHEMA_URL_V03 = "https://open-guji.org/schema/cord/v0.3.json"
CORD_SCHEMA_URL_V04 = "https://open-guji.org/schema/cord/v0.4.json"
FIG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FIG_MIME_EXT = {"image/png": ".png", "image/webp": ".webp", "image/svg+xml": ".svg"}
FIG_MAX_BYTES = 1024 * 1024
FIG_REQUIRED = ("id", "kind", "page", "box", "alt", "file", "sha256", "mime", "width", "height", "source")
FIG_CELL_FORBIDDEN = ("lacuna", "guess", "guess_c", "zi")
# SVG 只许图形元素：不许脚本、foreignObject、内嵌位图、外链（href 只许页内 #id）
SVG_BAD_RE = re.compile(r"<\s*(script|foreignObject|image|iframe|object|embed)\b|\bon[a-z]+\s*=|(?:xlink:)?href\s*=\s*[\"'](?!#)", re.I)


def char_fig_refs(char):
    """char → ({图 id: [(页, 格位), …]} 图片格, {图 id: [列对象及页]} 图列, [(说明, 子类)] char 自身的问题)。"""
    cells, cols, out = collections.defaultdict(list), collections.defaultdict(list), []
    for pg in char.get("pages") or []:
        page = pg.get("page")
        for col in pg.get("columns") or []:
            if not isinstance(col, dict):
                continue
            if col.get("kind") == "figure":
                fid = col.get("fig")
                if not isinstance(fid, str) or not FIG_ID_RE.match(fid):
                    out.append((f"页 {page} 列 {col.get('col')} 是图列，fig={fid!r} 缺或不合 [a-z0-9][a-z0-9-]*", f"col:{page}:{col.get('col')}:fig"))
                else:
                    cols[fid].append((page, col))
                if col.get("cells"):
                    out.append((f"页 {page} 列 {col.get('col')} 是图列，cells 应为空", f"col:{page}:{col.get('col')}:cells"))
            elif "fig" in col or "span" in col:
                out.append((f"页 {page} 列 {col.get('col')} 不是图列（kind={col.get('kind', 'body')!r}），不许有 fig／span", f"col:{page}:{col.get('col')}:notfig"))
            for c in col.get("cells") or []:
                if not isinstance(c, dict) or "fig" not in c:
                    continue
                a, fid = c.get("a"), c.get("fig")
                if not isinstance(fid, str) or not FIG_ID_RE.match(fid):
                    out.append((f"格 {a} fig={fid!r} 不合 [a-z0-9][a-z0-9-]*", f"cell:{a}:id"))
                    continue
                if "unk" in c:
                    out.append((f"格 {a} 是图片格，不许同时带 unk", f"cell:{a}:mixed"))
                if c.get("c") != "□":
                    out.append((f"格 {a} 是图片格，c 应为 □，现为 {c.get('c')!r}", f"cell:{a}:c"))
                bad = [k for k in FIG_CELL_FORBIDDEN if k in c]
                if bad:
                    out.append((f"格 {a} 是图片格，不许带 {'、'.join(bad)}", f"cell:{a}:mixed"))
                cells[fid].append((page, a))
    return cells, cols, out


def _box_eq(b1, b2, tol=0.5):
    return (isinstance(b1, list) and isinstance(b2, list) and len(b1) == len(b2) == 4
            and all(_is_num(x) and _is_num(y) and abs(x - y) <= tol for x, y in zip(b1, b2)))


def _outer_box(boxes):
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes); y1 = max(b[1] + b[3] for b in boxes)
    return [x0, y0, x1 - x0, y1 - y0]


# ---- F-OV-16 char 只录首选字（sheldon 2026-11-09 定，取代 11-03 的 char v0.4 pending_reason）----
# 待审格与其他格看起来一样：c 就是首选字；待审原因、候选、人裁只在中心库待审单／网站 KV。□ 只给真阙文。
PENDING_REASONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pending_reasons.json")


def pending_reasons():
    """码表副本里的原因英文名（真源 guji-manager review/pending_reasons.yaml）；book-text 自己不再用，留给别的脚本。"""
    with open(PENDING_REASONS_FILE, encoding="utf-8") as fh:
        return set(json.load(fh)["reasons"])


def pending_reason_problems(char, known=None):
    """F-OV-16：char 里不许有 pending_reason，`$schema` 不许是 v0.4，返回 [(说明, 子类)]。"""
    out, n = [], 0
    for pg in char.get("pages") or []:
        for col in pg.get("columns") or []:
            for c in (col.get("cells") or []) if isinstance(col, dict) else []:
                if isinstance(c, dict) and "pending_reason" in c:
                    n += 1
                    if n <= 5:
                        out.append((f"格 {c.get('a')} 带 pending_reason：book-text 只录首选字，待审信息放中心库待审单"
                                    f"（sheldon 11-09；导出用 guji-manager ≥ apply_pending 新版）", f"cell:{c.get('a')}"))
    if n > 5:
        out.append((f"另有 {n - 5} 格带 pending_reason", "more"))
    if char.get("$schema") == CHAR_SCHEMA_URL_V04:
        out.append((f"$schema 不再用 v0.4（{CHAR_SCHEMA_URL_V04}），按实际写法取 v0.1／v0.2／v0.3", "char_schema"))
    return out


# ---- F-OV-19 char 里不许出现「非本书码位」（sheldon 2026-11-10 定；ai-team domain/CV/质检/字的等价与归一-全流程审视）----
# 同一个字有两种码位时，本书只留一种（归一表 `{另一码位: 本书码位}`），char 里出现键＝漏归一（如 别→別）。
# 值是「本书写的刻形」，不是「正字」：与关系库的正字／异体方向可以相反（如殿本 歷→厯），不要拿它当正字归一表用。
# 表在 scripts/codepoints.json：`default` 对所有书生效（真归一，用户已定），`books.<book_id>` 是本册另加的（暂归一，
# 真源是 open-guji-cv 工作区的 config/codepoints.yaml 与册 yaml，这里是副本，由 cv／manager 同步）。
CODEPOINTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codepoints.json")


def load_codepoints(path=None):
    with open(path or CODEPOINTS_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def codepoint_map_for(cp, book_id, stem=None):
    """本册归一表：default < books[book_id]。books 条目里 `_vols`（册号文件名前缀列表）若有，只对这些册生效（逐册铺开用，
    铺完去掉 `_vols`）；值为 null 表示本册去掉 default 里的这一条（如文渊阁统一「别」，去掉 default 的 别→別）。"""
    m = dict(cp.get("default") or {})
    ov = (cp.get("books") or {}).get(book_id) or {}
    vols = ov.get("_vols")
    if vols is not None and stem not in vols:
        return m
    for k, v in ov.items():
        if k == "_vols":
            continue
        if v is None:
            m.pop(k, None)
        else:
            m[k] = v
    return m


def noncanon_problems(char, norm):
    """F-OV-19：char 单字格 c 是归一表的键（非本书码位）就报，每个字合并计数并列前几格号，返回 [(说明, 子类)]。"""
    seen = {}
    for pg in char.get("pages") or []:
        for col in pg.get("columns") or []:
            for c in (col.get("cells") or []) if isinstance(col, dict) else []:
                if isinstance(c, dict) and c.get("c") in norm:
                    seen.setdefault(c["c"], []).append(c.get("a"))
    out = []
    for ch, cells in sorted(seen.items()):
        head = "、".join(str(a) for a in cells[:5]) + (f" 等 {len(cells)} 格" if len(cells) > 5 else "")
        out.append((f"「{ch}」不是本书的刻形，应写本书的刻形「{norm[ch]}」（归一表管的是本书写哪个刻形，不是正字）：{head}", f"{ch}→{norm[ch]}"))
    return out


def entity_multi_problems(ed):
    """F-OV-14：entity.json 里 target.status=matched_multi 的形状，返回 [(说明, 子类)]。
    targets ≥2；每项有非空 entity_id／canonical_name、不写站内 href（guji-format 05 §十一）；part 若有须是 span 文本里的非空片段；
    顶层不得同时带 entity_id／href；每项都写 part 时按序拼起来须等于 span 文本。"""
    out = []
    for i, e in enumerate(ed.get("entities") or []):
        t = e.get("target") or {}
        if t.get("status") != "matched_multi":
            continue
        tag = f"实体 {e.get('id', '#%d' % i)}（{e.get('text')}）"
        ts = t.get("targets")
        if not isinstance(ts, list) or len(ts) < 2:
            out.append((f"{tag} matched_multi 的 targets 须是 ≥2 项的列表", f"{i}:count"))
            ts = ts if isinstance(ts, list) else []
        for k in ("entity_id", "href"):
            if k in t:
                out.append((f"{tag} matched_multi 的顶层不得带 {k}（链接只放 targets[]）", f"{i}:top"))
        for j, x in enumerate(ts):
            if not isinstance(x, dict):
                out.append((f"{tag} targets[{j}] 须是对象", f"{i}:{j}:shape"))
                continue
            miss = [k for k in ("entity_id", "canonical_name") if not (isinstance(x.get(k), str) and x[k])]
            if miss:
                out.append((f"{tag} targets[{j}] 缺 {'／'.join(miss)}", f"{i}:{j}:field"))
            if "href" in x:
                out.append((f"{tag} targets[{j}] 带了 href：站内链接由 entity_id 推，不写 href（guji-format 05 §十一）", f"{i}:{j}:href"))
            if "part" in x and not (isinstance(x["part"], str) and x["part"] and x["part"] in (e.get("text") or "")):
                out.append((f"{tag} targets[{j}].part={x['part']!r} 须是 span 文本里的非空片段", f"{i}:{j}:part"))
        if ts and all(isinstance(x, dict) and isinstance(x.get("part"), str) for x in ts) and "".join(x["part"] for x in ts) != (e.get("text") or ""):
            out.append((f"{tag} 各项 part 按序拼起来 {''.join(x['part'] for x in ts)!r} 不等于 span 文本 {e.get('text')!r}", f"{i}:parts"))
    return out


def legacy_layer_problems(cd, line):
    """F-OV-17（guji-format 04／05 §十一，2026-11）：punct／entity 不写顶层 stats；entity 的站内链接不写 href
    （matched 由 entity_id 推出，href 只给 external 外链）；字下标缓存 punct char_offset、entity span 不落盘
    （guji-format 00 §4.2，2026-11-25 全库已删，按 u／格位现算）。返回 [(说明, 子类)]。"""
    out = []
    if "stats" in cd:
        out.append(("顶层带 stats：统计不写进文件（已停用）", "stats"))
    if line == "punct":
        n = sum(1 for p in cd.get("punctuations") or [] if isinstance(p, dict) and "char_offset" in p)
        if n:
            out.append((f"{n} 条标点带字下标缓存 char_offset：不落盘（按 u／格位现算；脚本写盘前用 cell_uid.seal）", "char_offset"))
    if line == "entity":
        n = sum(1 for e in cd.get("entities") or [] if isinstance(e, dict) and "span" in e)
        if n:
            out.append((f"{n} 条专名带字下标缓存 span：不落盘（按 u／格位现算；脚本写盘前用 cell_uid.seal）", "span"))
        for i, e in enumerate(cd.get("entities") or []):
            t = e.get("target") or {}
            h = t.get("href")
            if h is not None and t.get("status") != "external":
                out.append((f"实体 {e.get('id', '#%d' % i)}（{e.get('text')}）带站内 href {h!r}：由 entity_id 推，不写 href", f"{i}:href"))
    return out


def fig_problems(fd, char, cord=None, norm=None, vdir=None, stem=None):
    """F-OV-13：fig.json 对照同章 char（及 cord、norm、图片文件），返回 [(说明, 子类)]。
    fd 为 None 表示章条目没声明 fig_file：char 里有图就报 nofig。vdir 为版本目录（核文件存在、sha256、大小、SVG 内容）；
    cord、norm 为 None 时跳过对应核对。"""
    cells, cols, out = char_fig_refs(char)
    used = set(cells) | set(cols)
    if used and char.get("$schema") not in (CHAR_SCHEMA_URL_V03, CHAR_SCHEMA_URL_V04, CHAR_SCHEMA_URL_V05,
                                                CHAR_SCHEMA_URL_V06, CHAR_SCHEMA_URL_V07, CHAR_SCHEMA_URL_V08, TC.CHAR_V09):
        out.append((f"char 用了图片格／图列，$schema 应为 {CHAR_SCHEMA_URL_V03!r} 或更高，现为 {char.get('$schema')!r}", "char_schema"))
    if fd is None:
        if used:
            out.append((f"char 里有图（{len(used)} 张：{'、'.join(sorted(used)[:5])}），章条目须声明 fig_file", "nofig"))
        return out
    if fd.get("$schema") != FIG_SCHEMA_URL:
        out.append((f"$schema={fd.get('$schema')!r}，应为 {FIG_SCHEMA_URL!r}", "schema"))
    if fd.get("book_id") != char.get("book_id"):
        out.append((f"book_id={fd.get('book_id')!r} 与 char 的 {char.get('book_id')!r} 不一致", "book_id"))
    if fd.get("volume") != char.get("volume") or isinstance(fd.get("volume"), bool):
        out.append((f"volume={fd.get('volume')!r} 与 char 的 {char.get('volume')!r} 不一致", "volume"))
    figs = fd.get("figures")
    if not isinstance(figs, list):
        return out + [("figures 不是数组", "figures")]
    cord_cells, cord_marks = {}, collections.defaultdict(list)
    if isinstance(cord, dict):
        for pg in cord.get("pages") or []:
            for c in pg.get("cells") or []:
                if isinstance(c, dict) and "a" in c:
                    cord_cells[c["a"]] = c.get("box")
            for m in pg.get("marks") or []:
                if isinstance(m, dict) and m.get("kind") == "figure":
                    cord_marks[m.get("fig")].append((pg.get("page"), m))
        if cord_marks and cord.get("$schema") not in (CORD_SCHEMA_URL_V02, CORD_SCHEMA_URL_V03, CORD_SCHEMA_URL_V04, TC.CORD_V05):
            out.append((f"cord 用了 marks.figure，$schema 应为 {CORD_SCHEMA_URL_V02!r}", "cord_schema"))
    seen = set()
    for i, f in enumerate(figs):
        if not isinstance(f, dict):
            out.append((f"figures[{i}] 不是对象", f"{i}:type"))
            continue
        fid = f.get("id")
        tag = f"figures[{i}]({fid})"
        miss = [k for k in FIG_REQUIRED if k not in f]
        if miss:
            out.append((f"{tag} 缺 {miss}", f"{i}:missing"))
        if not isinstance(fid, str) or not FIG_ID_RE.match(fid):
            out.append((f"{tag} id 不合 [a-z0-9][a-z0-9-]*", f"{i}:id"))
            continue
        if fid in seen:
            out.append((f"{tag} id 重复", f"{i}:dup"))
        seen.add(fid)
        if not isinstance(f.get("alt"), str) or not f.get("alt").strip():
            out.append((f"{tag} alt 须为非空字符串（悬停、读屏、复制都靠它）", f"{i}:alt"))
        kind = f.get("kind")
        if fid not in used:
            out.append((f"{tag} 没有被 char 引用（孤图）", f"{i}:orphan"))
        elif fid in cells and kind != "inline":
            out.append((f"{tag} 被图片格引用，kind 应为 inline，现为 {kind!r}", f"{i}:kind"))
        elif fid in cols and kind != "block":
            out.append((f"{tag} 被图列引用，kind 应为 block，现为 {kind!r}", f"{i}:kind"))
        if fid in cells and fid in cols:
            out.append((f"{tag} 同时被图片格和图列引用", f"{i}:both"))
        # 页与框对 cord
        page, box = f.get("page"), f.get("box")
        if fid in cells:
            pages = {pg for pg, _a in cells[fid]}
            if pages != {page}:
                out.append((f"{tag} page={page!r} 与引用它的格所在页 {sorted(pages)} 不一致", f"{i}:page"))
            if cord is not None:
                boxes = [cord_cells.get(a) for _pg, a in cells[fid]]
                if any(not _is_box_list(b) for b in boxes):
                    out.append((f"{tag} 引用它的格在 cord 里没有框", f"{i}:nobox"))
                elif not _box_eq(box, _outer_box(boxes)):
                    out.append((f"{tag} box={box!r} 与 cord 里这{'几' if len(boxes) > 1 else ''}格的框 {_outer_box(boxes)} 不一致", f"{i}:box"))
        if fid in cols:
            if len(cols[fid]) > 1:
                out.append((f"{tag} 被 {len(cols[fid])} 个图列引用（一张插图块只能有一个图列）", f"{i}:multicol"))
            cpage, ccol = cols[fid][0]
            if cpage != page:
                out.append((f"{tag} page={page!r} 与图列所在页 {cpage} 不一致", f"{i}:page"))
            if cord is not None:
                ms = cord_marks.get(fid) or []
                if len(ms) != 1:
                    out.append((f"{tag} cord 里 kind: figure、fig={fid} 的 marks 应恰有 1 个，现有 {len(ms)} 个", f"{i}:mark"))
                else:
                    mpage, m = ms[0]
                    if mpage != page or not _box_eq(box, m.get("box")):
                        out.append((f"{tag} page／box 与 cord marks.figure（页 {mpage}，框 {m.get('box')}）不一致", f"{i}:box"))
                    if m.get("col") != ccol.get("col") or m.get("span", 1) != ccol.get("span", 1):
                        out.append((f"{tag} cord marks.figure 的 col／span（{m.get('col')}／{m.get('span', 1)}）与 char 图列"
                                    f"（{ccol.get('col')}／{ccol.get('span', 1)}）不一致", f"{i}:col"))
        # 文件
        mime, path, src = f.get("mime"), f.get("file"), f.get("source")
        ext = FIG_MIME_EXT.get(mime)
        if ext is None:
            out.append((f"{tag} mime={mime!r} 不合法（image/png／image/webp／image/svg+xml）", f"{i}:mime"))
        if src not in ("crop", "redraw"):
            out.append((f"{tag} source={src!r} 不合法（crop／redraw）", f"{i}:source"))
        elif src == "crop" and mime == "image/svg+xml":
            out.append((f"{tag} 书影裁图（crop）只许 png／webp", f"{i}:source"))
        want_dir = f"fig/{stem}/" if stem else "fig/"
        if not isinstance(path, str) or not path.startswith(want_dir) or os.path.basename(path) != f"{fid}{ext or os.path.splitext(path)[1]}" \
                or "/" in path[len(want_dir):]:
            out.append((f"{tag} file={path!r}，应为 {want_dir}{fid}{ext or '.<扩展名>'}", f"{i}:path"))
            continue
        if ext and not path.endswith(ext):
            out.append((f"{tag} file 扩展名与 mime={mime} 不一致", f"{i}:ext"))
        if vdir is None:
            continue
        fp = os.path.join(vdir, path)
        if not os.path.isfile(fp):
            out.append((f"{tag} 文件 {path} 不存在", f"{i}:nofile"))
            continue
        data = open(fp, "rb").read()
        if len(data) > FIG_MAX_BYTES:
            out.append((f"{tag} 文件 {len(data)} 字节，超过 1 MB", f"{i}:size"))
        if hashlib.sha256(data).hexdigest() != f.get("sha256"):
            out.append((f"{tag} sha256 与文件不符", f"{i}:sha"))
        if mime == "image/svg+xml":
            hit = SVG_BAD_RE.search(data.decode("utf-8", "replace"))
            if hit:
                out.append((f"{tag} SVG 含不许的内容 {hit.group(0)!r}（不许脚本、事件属性、内嵌位图、外链）", f"{i}:svg"))
    for fid in sorted(used - seen):
        out.append((f"char 引用的图 {fid} 在 fig.json 里没有", f"ref:{fid}"))
    if isinstance(norm, dict):
        figcells = {a for v in cells.values() for _pg, a in v}
        for j, it in enumerate(norm.get("items") or []):
            if isinstance(it, dict) and it.get("a") in figcells:
                out.append((f"norm items[{j}]（{it.get('a')}）是图片格，图没有通行字，不许进 norm", f"norm:{it.get('a')}"))
    return out


def _is_box_list(b):
    return isinstance(b, list) and len(b) == 4 and all(_is_num(x) for x in b)


def pending_problems(pd, stem, sprite_names=None):
    """F-OV-07：NNN.pending.json 顶层与 cells 的形状，返回 [(说明, 子类)]。
    cells 里 guji-proof/0.2 新键的类型检查走 proof02_cell_problems（F-OV-08 口径，同在本函数里报，子类前缀 p02:）。"""
    out = []
    rev = pd.get("rev")
    if not isinstance(rev, str) or not re.fullmatch(re.escape(str(stem)) + r"-r\d+", rev):
        out.append((f"rev={rev!r} 应形如 {stem}-r<n>", "rev"))
    cc = pd.get("cv_commit")
    if not isinstance(cc, str) or not cc.strip():
        out.append((f"cv_commit={cc!r} 必填且为非空字符串", "cv_commit"))
    cv = pd.get("cv_version")
    if cv is not None and not isinstance(cv, str):
        out.append((f"cv_version={cv!r} 应为字符串或 null", "cv_version"))
    cells = pd.get("cells")
    if not isinstance(cells, list):
        out.append(("cells 不是列表", "cells"))
    else:
        for i, c in enumerate(cells):
            if not isinstance(c, dict) or c.get("cell") in (None, "") or not isinstance(c.get("review"), str) or not c.get("review"):
                out.append((f"cells[{i}] 须有 cell（格号）与 review（状态字符串）", "cell"))
                break
        for i, c in enumerate(cells):
            if isinstance(c, dict):
                for m in proof02_cell_problems(c, sprite_names):
                    out.append((f"cells[{i}]({c.get('cell')}) {m}", f"p02:{i}"))
    return out


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_box(b, keys=("s", "x", "y", "w", "h")):
    return (isinstance(b, dict) and isinstance(b.get("s"), str) and bool(b["s"])
            and all(isinstance(b.get(k), int) and not isinstance(b.get(k), bool) for k in keys[1:]))


def proof02_cell_problems(c, sprite_names=None):
    """F-OV-08：guji-proof/0.2 新增键的类型检查（字段表见 ai-team team/CV/guji-proof-0.2-字段表-GUJI-557.md）。
    0.1 的键与未知键一律放过；有 sprite_names（桶清单里的文件名集合）时再核 img.s／ex.*.s 存在。返回 [说明]。"""
    out = []

    def need(key, ok, what):
        if key in c and not ok(c[key]):
            out.append(f"{key} 应为{what}")

    need("why", lambda v: isinstance(v, list) and all(isinstance(x, str) and x for x in v), "字符串数组")
    need("cls", lambda v: isinstance(v, str) and v, "非空字符串")
    need("cls_sub", lambda v: isinstance(v, str), "字符串")
    need("conf", lambda v: v is None or _is_num(v), "数字或 null")
    need("margin", lambda v: v is None or _is_num(v), "数字或 null")
    need("lib_top", lambda v: isinstance(v, list) and len(v) <= 5 and all(
        isinstance(x, dict) and isinstance(x.get("c"), str) and _is_num(x.get("s")) for x in v), "至多 5 项的 [{c:字符串, s:数字}]")
    need("lib", lambda v: isinstance(v, dict) and isinstance(v.get("verdict"), str)
         and _is_num(v.get("cov")) and _is_num(v.get("wmax")), "{verdict:字符串, cov:数字, wmax:数字}")
    need("ctx", lambda v: isinstance(v, dict) and isinstance(v.get("c"), str)
         and _is_num(v.get("margin")) and isinstance(v.get("src"), str), "{c:字符串, margin:数字, src:字符串}")
    need("ref", lambda v: isinstance(v, dict) and isinstance(v.get("c"), str) and isinstance(v.get("op"), str), "{c:字符串, op:字符串}")
    need("ocr", lambda v: isinstance(v, list) and all(
        isinstance(x, dict) and isinstance(x.get("c"), str) and isinstance(x.get("src"), str) for x in v), "[{c:字符串, src:字符串}]")
    need("stale", lambda v: isinstance(v, dict) and isinstance(v.get("c"), str) and isinstance(v.get("ts"), str)
         and v.get("state") in ("valid", "rebound", "stale", "withdrawn"), "{c, ts:字符串, state:valid／rebound／stale／withdrawn}")
    need("occ", lambda v: isinstance(v, dict) and isinstance(v.get("c"), str) and isinstance(v.get("ref_blank"), bool), "{c:字符串, ref_blank:布尔}")
    need("img", _is_box, "{s:字符串, x,y,w,h:整数}")
    need("ctximg", _is_box, "{s:字符串, x,y,w,h:整数}")
    ex = c.get("ex")
    if "ex" in c:
        if not isinstance(ex, dict) or not all(isinstance(k, str) and isinstance(v, list) and len(v) <= 5
                                               and all(_is_box(b) for b in v) for k, v in ex.items()):
            out.append("ex 应为 {候选字: 至多 5 个 {s,x,y,w,h}}")
            ex = None
    if sprite_names is not None:
        names = []
        for k in ("img", "ctximg"):
            if _is_box(c.get(k)):
                names.append((k, c[k]["s"]))
        if isinstance(ex, dict):
            names += [(f"ex.{k}", b["s"]) for k, v in ex.items() for b in v]
        for k, n in names:
            if n not in sprite_names:
                out.append(f"{k}.s={n!r} 不在桶清单里")
    return out


def cell_boxes(c):
    """一格里引用雪碧图的 (键, {s,x,y,w,h})：img／ctximg／ex.<候选字>[i]；形状不对的跳过（那是 F-OV-08 的事）。"""
    out = []
    for k in ("img", "ctximg"):
        if _is_box(c.get(k)):
            out.append((k, c[k]))
    ex = c.get("ex")
    if isinstance(ex, dict):
        for ch, v in ex.items():
            if isinstance(v, list):
                out += [(f"ex.{ch}[{j}]", b) for j, b in enumerate(v) if _is_box(b)]
    return out


def assets_problems(pd, ad):
    """F-OV-09／10／11：桶清单 assets.json（guji-proof-assets/0.1）对 pending.json 的静态核对，返回 [(说明, 规则号, 子类)]。
    ad 为 None＝同目录没有 assets.json：cells 里没有任何 s 才合法。"""
    cells = pd.get("cells") if isinstance(pd.get("cells"), list) else []
    refs = [(c.get("cell"), k, b) for c in cells if isinstance(c, dict) for k, b in cell_boxes(c)]
    out = []
    if ad is None:
        if refs:
            out.append((f"cells 引用了 {len(refs)} 处雪碧图（如 {refs[0][1]}.s={refs[0][2]['s']!r}），但同目录没有 assets.json", "F-OV-09", "noassets"))
        return out
    files = {}
    if not isinstance(ad, dict) or ad.get("schema") != "guji-proof-assets/0.1" or not isinstance(ad.get("files"), list):
        return [("assets.json 须为 {schema:'guji-proof-assets/0.1', files:[…]}", "F-OV-09", "shape")]
    for i, f in enumerate(ad["files"]):
        if isinstance(f, dict) and isinstance(f.get("name"), str) and f["name"]:
            files[f["name"]] = f
        else:
            out.append((f"assets.json files[{i}] 须有非空字符串 name", "F-OV-09", "shape"))
    if ad.get("rev") != pd.get("rev"):
        out.append((f"assets.json rev={ad.get('rev')!r} 与 pending.json rev={pd.get('rev')!r} 不一致", "F-OV-11", "rev"))
    for cell, k, b in refs:
        f = files.get(b["s"])
        if f is None:
            out.append((f"格 {cell} 的 {k}.s={b['s']!r} 不在 assets.json files[].name 里", "F-OV-09", "missing"))
            continue
        fw, fh = f.get("w"), f.get("h")
        if not (isinstance(fw, int) and isinstance(fh, int)) or isinstance(fw, bool) or isinstance(fh, bool):
            out.append((f"assets.json 里 {b['s']} 缺整数 w／h，无法核 {k} 是否越界", "F-OV-10", "nowh"))
        elif b["x"] < 0 or b["y"] < 0 or b["w"] <= 0 or b["h"] <= 0 or b["x"] + b["w"] > fw or b["y"] + b["h"] > fh:
            out.append((f"格 {cell} 的 {k}=({b['x']},{b['y']},{b['w']},{b['h']}) 越出 {b['s']} 的 {fw}×{fh}", "F-OV-10", "bounds"))
    return out


ASSETS_URL = "https://github.com/open-guji/open-guji-dataset/releases/download/{tag}/assets.json"
SHA256_RE = re.compile(r"[0-9a-f]{64}")
TAG_RE = re.compile(r"[A-Za-z0-9._-]+")


def fetch_bytes(url, tries=3, timeout=30):
    """下载一个 URL 的字节；失败重试 tries 次，仍失败抛最后一个异常。单独成函数，测试里可替换。"""
    import time
    import urllib.request
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 — 网络类错误都按「取不到」处理
            last = e
            time.sleep(2 * (i + 1))
    raise last


def pointer_assets(ptr, pd, fetch, book=None, stem=None):
    """F-OV-09／11：按 proof/<书>/<册>/sprites.pointer.json 取桶清单（GUJI-557）。返回 (assets 或 None, [(说明, 规则号, 子类)])。
    指针只放 tag／manifest_sha256／rev 三项。rev 须等于 pending.json 的 rev（离线即可核）；
    fetch 为真时再从数据桶 Release 下载 assets.json，sha256 须等于 manifest_sha256，返回的清单交给 assets_problems 核 09／10／11；下载失败只记 F-OV-09w（SOFT 警告，不阻塞）。
    fetch 为假（本地跑）时只核指针本身，返回 (None, …)，调用方不再按「没有 assets.json」报。"""
    out = []
    if not isinstance(ptr, dict) or not all(isinstance(ptr.get(k), str) and ptr[k] for k in ("tag", "manifest_sha256", "rev")):
        return None, [("sprites.pointer.json 须为 {tag, manifest_sha256, rev} 三个非空字符串", "F-OV-09", "pointer")]
    if not SHA256_RE.fullmatch(ptr["manifest_sha256"]):
        out.append((f"sprites.pointer.json manifest_sha256={ptr['manifest_sha256']!r} 须为 64 位小写十六进制", "F-OV-09", "pointer"))
    if not TAG_RE.fullmatch(ptr["tag"]) or set(ptr["tag"]) <= {"."}:
        out.append((f"sprites.pointer.json tag={ptr['tag']!r} 只许字母数字和 . _ -，且不能全是点号", "F-OV-09", "pointer"))
    if ptr["rev"] != pd.get("rev"):
        out.append((f"sprites.pointer.json rev={ptr['rev']!r} 与 pending.json rev={pd.get('rev')!r} 不一致", "F-OV-11", "rev"))
    if out or not fetch:
        return None, out
    url = ASSETS_URL.format(tag=ptr["tag"])
    try:
        raw = fetch_bytes(url)
    except Exception as e:  # noqa: BLE001
        return None, [(f"取不到 {url}（只警告，不阻塞）：{e}", "F-OV-09w", "fetch")]
    got = hashlib.sha256(raw).hexdigest()
    if got != ptr["manifest_sha256"]:
        return None, [(f"{url} 的 sha256={got} 与指针 manifest_sha256={ptr['manifest_sha256']} 不一致", "F-OV-09", "sha")]
    try:
        ad = json.loads(raw.decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return None, [(f"{url} 不是合法 JSON：{e}", "F-OV-09", "parse")]
    if isinstance(ad, dict):  # 清单自称的书／册须与指针所在目录一致（防指针指到别册的清单）
        want_vol = int(stem) if isinstance(stem, str) and stem.isdigit() else None
        if (book is not None and ad.get("book") != book) or (want_vol is not None and ad.get("volume") != want_vol):
            return None, [(f"{url} 的 book={ad.get('book')!r} volume={ad.get('volume')!r} 与指针所在目录 {book}/{stem} 不一致", "F-OV-09", "ident")]
    return ad, []


ORIGINAL_SIDECAR_FILES = {"index.json", "CHANGES.md", "assets.json", "fig", "lineage"}  # fig/：图片目录（F-OV-13）；lineage/：格号对照表 revisions/*.tsv（swap book-text 落，A31 11-10）
ORIGINAL_FILE_RE = re.compile(r"^\d+\.(char|cord|punct|entity|norm|fig|annotation|pending|char-edits|gaps)\.json$|^\d+\.(lines|rich)\.md$")
# NNN.char-edits.json（改字清单）是旁路文件：不在 index.json 声明，见 F-OV-15
# index.json 章条目用 *_file 声明一册有哪些文件：有字段＝有文件，char_file 必填（ORIGINAL.md §二）
ORIGINAL_FILE_FIELDS = ("char_file", "cord_file", "punct_file", "entity_file", "norm_file", "decision_file", "fig_file", "annotation_file",
                        "pending_file", "lines_file", "rich_file", "gaps_file")  # gaps_file：缺叶旁挂 NNN.gaps.json（guji-gaps/0.1，manager launch 按册 yaml gaps 写）
CE_CHAPTER_TOP_KEYS = ("title", "sections", "meta")
FR_REQUIRED_FIELDS = [
    "ai_note", "based_on", "collectors", "coverage", "fragments",
    "provenance", "provenance_note", "schema_ref", "schema_version", "statement",
    "title", "type", "work_id",
]
# F-MD-07 结构豁免（2026-10-11 T6，Maren 裁，overview#535）：武職選簿 d59f2nfhf8cg 的 20 处标题跳级是该书真实结构，不是笔误——
#   (a) 50–53、73 册缺类目层：册标题 H1 下直接是全部 H3 条目（json level=3 即条目，无 level=2 类目）；
#   (b) 56–60、65、74 册等类目 H2 下直接接 H4 次级注释标题（「原簿目錄」「指揮使七員」等）。
# 「压缩层级」会改成百上千个 section 的 level、还要编类目名，且该书 json 带下游补的 type／work_id，不能按 sync-wuzhi-xuanbu 流程重派，故按结构豁免，不改数据。
HEADING_JUMP_EXEMPT_WORKS = {"d59f2nfhf8cg"}
# F-MD-11 排除：<…> 内容含字书／音韵用语（通俗正同聲平去入）的不是组字描述，见调用处注释。
_ZI_LEXICON_RE = re.compile("[通俗正同聲平去入]")
# F-CE-06：曾登记补南齊書經籍志（d59f2ofu9i4i）用 paragraphs 代替 content 的存量例外；
# 2026-10-11 T2b（overview#535，book-text#45）已把 267 个 paragraphs 转为 content，例外取消，名单置空（保留机制）。
SEC_CONTENT_EXCEPTION_WORKS = set()


def _under(a, b):
    """a 是否等于 b 或在 b 之下（绝对路径比较）。"""
    a, b = os.path.abspath(a), os.path.abspath(b)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def discover_versions(root, scan_root):
    """按 manifest.json 找出全部版本目录。返回 (versions, problems)：
    versions = [(版本目录, kind, 层 Work|Book)]；problems = [(manifest 路径, 说明, sub)]（F-MF-01）。
    --path 可指到条目、版本目录或更上层：与 scan_root 有包含关系的版本才保留。"""
    manifests = [m for m in _glob.glob(os.path.join(scan_root, "**", "manifest.json"), recursive=True)]
    if not manifests:  # --path 指到条目内部（如某版本目录）：向上找最近的 manifest
        cur = os.path.abspath(scan_root)
        while _under(cur, root) and cur != os.path.abspath(root):
            if os.path.isfile(os.path.join(cur, "manifest.json")):
                manifests = [os.path.join(cur, "manifest.json")]
                break
            cur = os.path.dirname(cur)
    versions, problems = [], []
    for m in sorted(manifests):
        relm = os.path.relpath(m, root).replace(os.sep, "/")
        layer = relm.split("/", 1)[0]
        if layer not in ("Work", "Book"):
            continue
        owner = os.path.dirname(m)
        try:
            with open(m, encoding="utf-8") as f:
                mf = json.load(f)
        except Exception as e:  # noqa: BLE001
            problems.append((m, f"{relm}: manifest 解析失败：{e}", "parse"))
            continue
        listed = set()
        for i, v in enumerate(mf.get("versions") or []):
            key = v.get("key") if isinstance(v, dict) else None
            if not key:
                problems.append((m, f"{relm}: versions[{i}] 缺 key", f"nokey:{i}"))
                continue
            listed.add(key)
            vdir = os.path.join(owner, key)
            if not os.path.isfile(os.path.join(vdir, "index.json")):
                problems.append((m, f"{relm}: 版本 {key} 缺目录或 index.json", f"missing:{key}"))
                continue
            if _under(vdir, scan_root) or _under(scan_root, vdir):
                versions.append((vdir, v.get("kind") or "transcription", layer))
        if not mf.get("versions"):
            problems.append((m, f"{relm}: versions 为空", "empty"))
        # 反向：条目下有 index.json 的子目录没登记进 manifest
        for name in sorted(os.listdir(owner)):
            if name in listed or name in ("fragments", "sources") or not os.path.isdir(os.path.join(owner, name)):
                continue
            if os.path.isfile(os.path.join(owner, name, "index.json")):
                problems.append((m, f"{relm}: 目录 {name}/ 有 index.json 但未登记进 manifest", f"unlisted:{name}"))
    return versions, problems


def check(root: str, scan_root: str = None, fetch_assets: bool = False):
    """跑全部规则，返回 (report, scanned_counts, total_scanned)。

    root：基线 key 里"文件路径"锚定的根（一律用它算相对路径，跨 --path 范围也能合用同一份基线）。
    scan_root：实际去 glob 扫描的目录，默认等于 root；--path 时是 root 下的某棵子树。
    fetch_assets：真则按 proof/<书>/<册>/sprites.pointer.json 从数据桶下载 assets.json 核 sha256 与 F-OV-09／10（CI 用）；默认离线。
    report[rule_id] = {"level", "n_scanned", "violations": [{"key","note","weight"}, ...]}
    """
    if scan_root is None:
        scan_root = root
    report = {}
    scanned = {}

    def rel(f):
        return os.path.relpath(f, root).replace(os.sep, "/")

    def only_data(files):
        """递归 glob 会把 index/（派生索引，总管收道后重建，不是某部书的数据）也扫进来；
        真数据只在 Work/ 与 Book/ 两棵树下，按相对 root 的第一段过滤掉 index/ 等杂项目录。"""
        out = []
        for f in files:
            top = rel(f).split("/", 1)[0]
            if top in ("Work", "Book"):
                out.append(f)
        return out

    def rule(rule_id, level):
        report[rule_id] = {"level": level, "rule_id": rule_id, "n_scanned": 0, "violations": []}
        return report[rule_id]

    def add(r, f, note, sub=None, weight=1):
        relf = rel(f)
        key = f"{relf}::{r['rule_id']}" if sub is None else f"{relf}::{r['rule_id']}::{sub}"
        r["violations"].append({"key": key, "note": note, "weight": weight})

    # ---- 按 manifest 找版本目录（新结构 #307）----
    versions, mf_problems = discover_versions(root, scan_root)
    ce_vdirs = sorted(v for v, kind, _l in versions if kind == "collated")
    ft_vdirs = sorted((v, layer) for v, kind, layer in versions if kind != "collated")
    r_mf01 = rule("F-MF-01", "HARD")   # manifest 与版本目录对不上（缺目录、未登记、解析失败）
    for m, note, sub in mf_problems:
        add(r_mf01, m, note, sub=sub)
    r_mf01["n_scanned"] = len({os.path.dirname(v) for v, _k, _l in versions})
    scanned["manifest.json（条目）"] = r_mf01["n_scanned"]

    # ---- 整理本 index.json（kind=collated 的版本）----
    ce_files = [os.path.join(v, "index.json") for v in ce_vdirs]
    r_ce01 = rule("F-CE-01", "HARD")
    r_ce02 = rule("F-CE-02", "HARD")
    r_ce03 = rule("F-CE-03", "HARD")   # 裁决 B：新入库只许 5 正式值 + placeholder 存量占位
    r_ce04 = rule("F-CE-04", "HARD")
    r_ce04b = rule("F-CE-04b", "HARD")  # 裁决 B：type=placeholder 必须配 grade=placeholder
    r_ce04c = rule("F-CE-04c", "SOFT")  # grade 取值是否在已知枚举内（记法层面，报告用）
    for f in ce_files:
        for r in (r_ce01, r_ce02, r_ce03, r_ce04, r_ce04b, r_ce04c):
            r["n_scanned"] += 1
        d, err = jload(f)
        if err:
            add(r_ce01, f, f"{f}: JSON 解析失败：{err}")
            continue
        missing = [k for k in CE_REQUIRED_FIELDS if k not in d]
        if missing:
            add(r_ce01, f, f"{f}: 缺字段 {missing}")
        t = d.get("type")
        if t is None:
            add(r_ce02, f, f"{f}: type 为 null")
        elif t not in CE_TYPE_KNOWN:
            add(r_ce03, f, f"{f}: type={t!r} 不在现状枚举内（5 正式值 + placeholder）")
        tq = d.get("text_quality")
        grade = tq.get("grade") if isinstance(tq, dict) else None
        if not isinstance(tq, dict) or "grade" not in tq or not grade:
            add(r_ce04, f, f"{f}: text_quality 不是含 grade 的 dict：{tq!r}")
        else:
            if grade not in TQ_GRADE_KNOWN:
                add(r_ce04c, f, f"{f}: text_quality.grade={grade!r} 不在现状枚举内")
            if t == "placeholder" and grade != "placeholder":
                add(r_ce04b, f, f"{f}: type=placeholder 但 grade={grade!r}（应同为 placeholder）")
    scanned["整理本 index.json"] = len(ce_files)

    # ---- 整理本章 NNN.json：sections[] 字段完整性（F-CE-06；index.json 除外）----
    juan_files = sorted(f for v in ce_vdirs for f in _glob.glob(os.path.join(v, "*.json"))
                        if os.path.basename(f) != "index.json")
    r_ce06 = rule("F-CE-06", "HARD")
    for f in juan_files:
        r_ce06["n_scanned"] += 1
        wid = _work_id_from_path(f)
        d, err = jload(f)
        if err:
            add(r_ce06, f, f"{f}: JSON 解析失败：{err}", sub="parse")
            continue
        for m, sub in collated_chapter_problems(d):
            add(r_ce06, f, f"{f}{m}", sub=sub)
        for idx, s in enumerate(d.get("sections", []) if isinstance(d, dict) else []):
            if not isinstance(s, dict):
                add(r_ce06, f, f"{f}#sections[{idx}]: 不是 dict", sub=idx)
                continue
            if "title" not in s:
                add(r_ce06, f, f"{f}#sections[{idx}]: 缺 title", sub=idx)
            if "type" not in s:
                add(r_ce06, f, f"{f}#sections[{idx}]: 缺 type", sub=idx)
            if "level" not in s:
                add(r_ce06, f, f"{f}#sections[{idx}]: 缺 level", sub=idx)
            if wid not in SEC_CONTENT_EXCEPTION_WORKS and "content" not in s:
                add(r_ce06, f, f"{f}#sections[{idx}]: 缺 content（非登记的存量例外 Work）", sub=idx)
            # 下划线证据字段 2026-11 收进 section 的 evidence（guji-format 07 §4.2），顶层不再写
            us = sorted(k for k in s if k.startswith("_"))
            if us:
                add(r_ce06, f, f"{f}#sections[{idx}]: 下划线证据字段 {us} 应收进 evidence", sub=f"{idx}:underscore")
            if "evidence" in s and not isinstance(s["evidence"], dict):
                add(r_ce06, f, f"{f}#sections[{idx}]: evidence 须是对象", sub=f"{idx}:evidence")
    scanned["整理本章 NNN.json"] = len(juan_files)

    # ---- 整理本章 NNN.md：括注同行闭合（F-MD-03）＋ 记法分布（F-MD-01，报告用）
    #      ＋ 标题不跳级（F-MD-07）＋ 标题层级分布（F-MD-08，报告用）----
    md_files = sorted(f for v in ce_vdirs for f in _glob.glob(os.path.join(v, "*.md")))
    r_md03 = rule("F-MD-03", "HARD")
    r_md01 = rule("F-MD-01", "SOFT")  # 记法分布，仅统计不判违规
    r_md07 = rule("F-MD-07", "HARD")
    r_md08 = rule("F-MD-08", "SOFT")  # 每部用了哪几级标题，仅报告
    mark_totals = collections.Counter()
    mark_docs = collections.defaultdict(set)
    work_heading_levels = collections.defaultdict(set)
    for f in md_files:
        for r in (r_md03, r_md01, r_md07, r_md08):
            r["n_scanned"] += 1
        try:
            text = open(f, encoding="utf-8").read()
        except Exception as e:  # noqa: BLE001
            add(r_md03, f, f"{f}: 读取失败：{e}", sub="readerr")
            continue
        masked = mask_inert(text)

        n, hit = unclosed_hex_count(masked)
        if hit:
            add(r_md03, f, f"{f}: 〔〕 同行未闭合 {n} 处", weight=n)

        jz = len(_ANGLE_JZ_RE.findall(masked))
        hx = len(_HEX_RE.findall(masked))
        wp = len(_WIDE_PAREN_RE.findall(masked))
        ang = spec_angle_jiazhu_count(masked)
        if jz:
            mark_totals["⟨…⟩"] += jz
            mark_docs["⟨…⟩"].add(f)
        if hx:
            mark_totals["〔…〕"] += hx
            mark_docs["〔…〕"].add(f)
        if wp:
            mark_totals["（（…））"] += wp
            mark_docs["（（…））"].add(f)
        if ang:
            mark_totals["<…>（spec 生效）"] += ang
            mark_docs["<…>（spec 生效）"].add(f)

        # F-MD-07／F-MD-08：标题层级（ATX # 个数），逐行扫 masked 文本
        prev_level = None
        jump_seq = 0
        wid = _work_id_from_path(f)
        for line in masked.splitlines():
            m = re.match(r"(#{1,6})\s", line.strip())
            if not m:
                continue
            lvl = len(m.group(1))
            work_heading_levels[wid].add(lvl)
            if prev_level is not None and lvl > prev_level + 1 and wid not in HEADING_JUMP_EXEMPT_WORKS:
                add(r_md07, f, f"{f}: 标题从 {'#'*prev_level} 跳到 {'#'*lvl}", sub=jump_seq)
                jump_seq += 1
            prev_level = lvl
    r_md01["mark_detail"] = [
        f"{name}: {mark_totals[name]} 处 / {len(mark_docs[name])} 档" for name in mark_totals
    ]
    r_md08["mark_detail"] = [
        f"{wid}: 用了 {sorted('#'*l for l in levels)}"
        for wid, levels in sorted(work_heading_levels.items())
    ]
    scanned["整理本章 NNN.md"] = len(md_files)

    # ---- 全文版本（kind≠collated 的版本：wikisource／kanripo／shidian…，含 default）----
    # 旧结构只认 Book 层 full_text/index.json 与 Work 层 full_text/<key>/index.json；
    # 新结构一律经 manifest 取版本目录，Work／Book 两层同一条规则（owner 键按层区分）。
    ft_files = [os.path.join(v, "index.json") for v, _l in ft_vdirs]
    r_ft01 = rule("F-FT-01", "HARD")
    for f in ft_files:
        r_ft01["n_scanned"] += 1
        d, err = jload(f)
        if err:
            add(r_ft01, f, f"{f}: JSON 解析失败：{err}", sub="parse")
            continue
        missing = [k for k in FT_REQUIRED_FIELDS if k not in d]
        rel_parts = os.path.relpath(f, root).split(os.sep)
        layer = rel_parts[0] if rel_parts and rel_parts[0] in FT_OWNER_KEY else None
        if layer and FT_OWNER_KEY[layer] not in d:
            missing.append(FT_OWNER_KEY[layer])
        if not any(k in d for k in FT_TIME_KEYS):
            missing.append("fetched_at")
        if "scraped_at" in d:
            add(r_ft01, f, f"{f}: 带 scraped_at：已并入 fetched_at", sub="scraped_at")
        # 09-27 网站总管建议：全文页按 source.name/license 显示署名（CC BY-SA 要求），缺了就是许可缺口
        src = d.get("source")
        if isinstance(src, dict):
            missing += [f"source.{k}" for k in ("name", "license") if not src.get(k)]
        if missing:
            add(r_ft01, f, f"{f}: 缺字段 {missing}", sub="missing")
        chap_dir = os.path.dirname(f)
        is_orig = OV.is_original_dir(chap_dir)
        for name in sorted(os.listdir(chap_dir)):
            if name in FT_SIDECAR_FILES:
                continue
            if is_orig and (name in ORIGINAL_SIDECAR_FILES or ORIGINAL_FILE_RE.match(name)):
                continue
            if not FT_CHAPTER_NAME_RE.match(name):
                add(r_ft01, f, f"{chap_dir}/{name}: 章节文件名不符 N.md", sub=f"name:{name}")
    scanned["全文版本 index.json（Book＋Work）"] = len(ft_files)

    # ---- original 三线版本号（T67 #400，规范 2026-10-文本版本号与仓库流程.md；T68 #417 起文本线读 char）----
    # 只管 key=original 的版本；维基、Kanripo、识典的转录不跟踪版本，不在此列。
    # 文本线的版本是 NNN.char.json 顶层 version，index.json 的 text_version 是镜像。
    # F-OV-01 版本号格式：每册文本／标点／实体三线都要有 MAJOR.MINOR.PATCH，且三线都 0.1.0 ≤ 版本、major ≤3
    #         （文本线可停在 0.x，最低 0.1.0，此时 proofing 必须为 true，见 F-OV-06；10-18 用户定（GUJI-240）：
    #         文本 0.x 时也可以加标点、实体，伴生层从 0.1.0 起；major 不得高于文本线，所以文本 0.x 时伴生层也是 0.x）；index.json 里的
    #         text_version／punct_version／entity_version 要与 char、punct、entity 的 version 一致；伴生层的
    #         text_version 不能超前于当前文本版本；标点、实体的 major 不得高于文本线的 major
    #         （文本还没到出版级，伴生层也不能先升，10-05 用户定）。
    # F-OV-02 伴生层锚点校验字（text_version 落后或与文本同版本时都核，GUJI-543）（按 char 的格位和字），对不上就报。
    # F-OV-03 任一线 major ≥2，必须带验收记录（date／signed_by／sample）：
    #         文本线在 char.json 顶层的 review，标点、实体在各自 json 顶层的 review。
    # F-OV-04 章条目的文件声明（ORIGINAL.md §二）：char_file 必填；写了的 *_file 必须存在，
    #         且文件名是 NNN.<代号>.json／.md；文本线 0.x（校对中）的册还必须声明 cord_file（GUJI-551）。
    ov_dirs = sorted(v for v, _l in ft_vdirs if OV.is_original_dir(v))
    r_ov01 = rule("F-OV-01", "HARD")
    r_ov02 = rule("F-OV-02", "HARD")
    r_ov03 = rule("F-OV-03", "HARD")
    r_ov04 = rule("F-OV-04", "HARD")
    # F-OV-05 decision.json 已废弃（sheldon 2026-11-09）：章条目不许再声明 decision_file，文件也不许出现（F-OV-04 报未知文件）。
    r_ov05 = rule("F-OV-05", "HARD")
    # F-OV-06 校对状态开关（GUJI-543）：章条目的 proofing 只能是布尔；文本线 major＝0（粗校完、
    #         精校未完）时必须 proofing: true；major≥1 时可写 true（补走精校）或不写／false。
    #         网站据此挂「欢迎帮助校对」banner，不从版本号推。
    r_ov06 = rule("F-OV-06", "HARD")
    # F-OV-07 册级待审清单（GUJI-543 §6.2）：章条目的 pending_file（NNN.pending.json）只在 proofing: true 时存在；
    #         文件顶层 rev 形如 <册>-r<n>、cv_commit 必填非空字符串、cv_version 为字符串或 null（首个正式 tag 前），
    #         cells 是列表，每项有 cell（格号）与 review（状态字符串）。
    # F-OV-08 guji-proof/0.2 单格新键（why／cls／lib_top／lib／ctx／ref／ocr／stale／occ／img／ctximg／ex／conf／margin）
    #         只做类型检查，0.1 的键与未知键放过；img.s／ex.*.s 须在桶清单里（桶清单路径定案前由调用方传 sprite_names，CLI 暂不核）。
    r_ov07 = rule("F-OV-07", "HARD")
    r_ov08 = rule("F-OV-08", "HARD")
    # F-OV-09～11 桶清单 assets.json（GUJI-557，guji-proof-assets/0.1）：不进本仓，按 proof/<书>/<册>/sprites.pointer.json
    #         （tag／manifest_sha256／rev）从数据桶 Release 下载、核 sha256（--fetch-assets，CI 用；本地默认不联网，只核指针）；
    #         同目录有 assets.json 时仍直接用它（导出自检）。
    #         09 每个 img／ctximg／ex 的 s 须在 files[].name（有 s 而无清单亦报；指针 sha 对不上也在此报；下载失败只记 F-OV-09w 警告）；
    #         10 x+w≤w、y+h≤h；11 assets.rev＝pending.rev（指针 rev 同）。
    r_ov09 = rule("F-OV-09", "HARD")
    r_ov10 = rule("F-OV-10", "HARD")
    r_ov11 = rule("F-OV-11", "HARD")
    # F-OV-12 标题符（guji-format spec/04 v0.2 §4.2，GUJI-240）：kind 只许 point／break／heading、pos 只许 before／after；
    #         分段符 pos 只许 after（锚段末字之后）；标题符 pos=before、mark 为 1～6 个 #、不写 pre_char，label 非空、
    #         toc 布尔，同格至多一个；标题前一字、标题末字都带分段符，级别不跳级；用了标题符的文件 $schema 须为 punct v0.2。
    #         章条目的 headings（目录缓存，spec/07 §3.3）须与 punct 现算的一致（build_texts_index.py 生成，不手改）；
    #         heading_levels 若有须是字符串列表。
    r_ov12 = rule("F-OV-12", "HARD")
    # F-OV-12L（2026-12-25）标题过长：标题符到下一个分段符之间的原文（目录里的标题）超过 LONG_HEADING_MAX 字，多半是标题后漏了分段符，
    #         整段正文被当成标题（后汉书 11 王常传标题 1887 字）。阈值 60：全书目录 28,161 条标题里 99.9% ≤68、中位 7、
    #         ≥60 的只有 45 条。先 SOFT 只告警；书线补完存量后改 HARD（存量进基线、新增拦）。
    #         真有长标题（如全唐文长题目）的放行办法：标题符上写 label（显式标题名），或 toc:false；这两种不报。
    r_ov12l = rule("F-OV-12L", "SOFT")
    # F-OV-13 图片格与插图块（guji-format 09、02 §4.7，GUJI-737）：char 有图就须声明 fig_file；fig.json 与 char／cord／norm／
    #         图片文件对得上（引用、kind、页与框、文件存在、sha256、≤1 MB、SVG 无脚本外链）；norm 不许有图片格。
    r_ov13 = rule("F-OV-13", "HARD")
    # F-OV-14 专名多链接（target.status=matched_multi）形状：targets ≥2，每项带 entity_id／canonical_name、不写 href，
    #         顶层不带 entity_id／href，part 若有须是 span 文本里的片段。
    r_ov14 = rule("F-OV-14", "HARD")
    # F-OV-17 停用字段（guji-format 04／05 §十一，2026-11）：punct／entity 不写顶层 stats；entity 站内链接不写 href；
    #         字下标缓存（punct char_offset、entity span）不落盘（00 §4.2，2026-11-25 起）。
    r_ov17 = rule("F-OV-17", "HARD")
    # F-OV-15 改字清单 NNN.char-edits.json（docs/design/2026-10-改字清单.md）：只许文本线 0.x；schema／book_id／volume；
    #         每条 anchor／old／new／base_commit，锚点在文本里、文本现为 new；伴生层 text_version 不得落后于 base_text_version。
    #         F-OV-02s：已登记的改字格放行为软提示；F-OV-15s：清单里各伴生层都已对上的格（可清）。
    r_ov15 = rule("F-OV-15", "HARD")
    # F-OV-16 待审格（guji-format 02 §4.8，char v0.4）：pending_reason 在码表里、不与 lacuna／guess_c／fig 同在，char $schema 为 v0.4。
    r_ov16 = rule("F-OV-16", "HARD")
    # F-OV-18 字格永久编号 u（guji-format 02 §4.10、04／05／06，char v0.6，2026-11-24）：char 里 u 不重、≤u_max、不在 u_retired，
    #         写了 u_max 每格必带 u（新格无 u 拦），u_retired 形状与 into 指向；伴生层条目的 u 在 char 里有、与格位 key 指同一格，
    #         char 上了 u 后伴生层条目必写 u。前后两版「旧 u 不丢」由 check_u_continuity.py（local_check 调）核。
    #         2026-11-24 起以 u 为准（guji-format #36，全库已迁）：original 的 char 必须有 u_max（没上 u 即报），
    #         伴生层条目因此都必写 u；格位 key 与 u 冲突时按 u 修 key（remap_anchors.py --by-u）；cord 的 cells 不许有 id。
    r_ov18 = rule("F-OV-18", "HARD")
    # F-OV-19 非本书码位（见 noncanon_problems）
    r_ov19 = rule("F-OV-19", "HARD")
    # F-OV-20 叠格后缀 .n（guji-format 02 §二，char v0.8／cord v0.4，2026-12-18）：从 .1 起连续、至少两项、读序相邻、不与无后缀的格并存，
    #         有叠格的 char／cord $schema 写 v0.8／v0.4；cord 里叠格各有一框，自上而下、互不重叠。
    r_ov20 = rule("F-OV-20", "HARD")
    # F-OV-21 标注层 NNN.annotation.json（guji-format 11，2026-12-18）：形状与登记表、u 在 char 里且 anchor 同格、text 等于 char 拼接、
    #         同 type＋kind 不重叠、role 与 text 对得上（stroke_count 解成 1–60 的整数、zeng 的 text 是「增」）。
    #         F-OV-21s（SOFT）：circle 框了超过一个格号，多半是误检，只报告。
    r_ov21 = rule("F-OV-21", "HARD")
    r_ov21s = rule("F-OV-21s", "SOFT")
    # F-OV-22 表格（guji-format 12，char v0.9／cord v0.5／punct v0.5，2026-12-28）：短行与块对得上、整表接得起来、单元格框一格一个、
    #         制表符与格内空行一致；表 id 在本版本各册里不重。
    r_ov22 = rule("F-OV-22", "HARD")
    _codepoints = load_codepoints()
    _known_reasons = pending_reasons()
    r_ov02s = rule("F-OV-02s", "SOFT")
    r_ov15s = rule("F-OV-15s", "SOFT")
    r_ov09w = rule("F-OV-09w", "SOFT")  # 下载 assets.json 失败：只警告不阻塞（Maren 定，GUJI-557）
    ov_assets_rules = {"F-OV-09w": r_ov09w, "F-OV-09": r_ov09, "F-OV-10": r_ov10, "F-OV-11": r_ov11}
    n_ov_chapters = 0
    # F-OV-02 报数（GUJI-591）：实际核了锚点的伴生层文件数与条目数，供 ov02_summary 写进 PR
    ov02_checked = {"punct": [0, 0], "entity": [0, 0]}
    r_ov02["checked"] = ov02_checked
    for od in ov_dirs:
        f = os.path.join(od, "index.json")
        d, err = jload(f)
        if err or not isinstance(d, dict):
            continue  # 解析失败 F-FT-01 已报
        table_ids = {}
        for ci, ch in enumerate(d.get("chapters") or []):
            if not isinstance(ch, dict):
                continue
            stem = OV.chapter_file(ch)
            r_ov04["n_scanned"] += 1
            for k in ORIGINAL_FILE_FIELDS:
                if k not in ch:
                    continue
                code = k[:-len("_file")]
                want = f"{stem}.{code}." + ("md" if code in ("lines", "rich") else "json")
                if ch[k] != want:
                    add(r_ov04, f, f"{f}: 册 {stem} {k}={ch[k]!r}，应为 {want!r}", sub=f"{stem}:{k}:name")
                elif not os.path.isfile(os.path.join(od, want)):
                    add(r_ov04, f, f"{f}: 册 {stem} 声明了 {k}={want!r}，文件不存在", sub=f"{stem}:{k}:missing")
            if "char_file" not in ch:
                add(r_ov04, f, f"{f}: chapters[{ci}] 缺 char_file（必填）", sub=f"{ci}:nochar")
            char_path = OV.companion_path(od, stem, "text") if stem else None
            if not char_path or not os.path.isfile(char_path):
                add(r_ov01, f, f"{f}: chapters[{ci}] 找不到对应的 NNN.char.json", sub=f"{ci}:nochar")
                continue
            char, cerr = jload(char_path)
            if cerr or not isinstance(char, dict):
                add(r_ov01, char_path, f"{char_path}: JSON 解析失败：{cerr}", sub="parse")
                continue
            n_ov_chapters += 1
            for r in (r_ov01, r_ov02, r_ov03):
                r["n_scanned"] += 1
            tv = char.get("version")
            tvt = OV.parse_version(tv)
            if tvt is None:
                add(r_ov01, char_path, f"{char_path}: version={tv!r} 不是 MAJOR.MINOR.PATCH", sub="version")
            elif tvt < OV.MIN_TEXT_0X:
                add(r_ov01, char_path, f"{char_path}: version={tv} 低于 0.1.0（粗校完的第一版是 0.1.0）", sub="version")
            elif tvt[0] > OV.MAX_MAJOR:
                add(r_ov01, char_path, f"{char_path}: version={tv} 的 major 超过 {OV.MAX_MAJOR}（质量等级只有 1–3）", sub="version")
            elif tvt[0] >= 2 and OV.review_missing(char.get("review")):
                add(r_ov03, char_path, f"{char_path}: 文本线 {tv} ≥2 级，review 缺 {OV.review_missing(char.get('review'))}",
                    sub="review")
            r_ov06["n_scanned"] += 1
            if OV.proofing_expected(tv) and "cord_file" not in ch:
                add(r_ov04, f, f"{f}: 册 {stem} 文本线 {tv} 是 0.x（校对中），须同时声明 cord_file（精校页按格位查像素框）",
                    sub=f"{stem}:nocord")
            pf = ch.get("proofing")
            if "proofing" in ch and not isinstance(pf, bool):
                add(r_ov06, f, f"{f}: 册 {stem} proofing={pf!r} 不是布尔", sub=f"{stem}:type")
            elif OV.proofing_expected(tv) and pf is not True:
                add(r_ov06, f, f"{f}: 册 {stem} 文本线 {tv} 是 0.x（精校未完），proofing 必须为 true", sub=f"{stem}:required")
            pn = ch.get("pending_file")
            if pn:
                r_ov07["n_scanned"] += 1
                if ch.get("proofing") is not True:
                    add(r_ov07, f, f"{f}: 册 {stem} 有 pending_file 但 proofing 不是 true（待审清单只在校对中存在）", sub=f"{stem}:proofing")
                ppath = os.path.join(od, pn)
                if os.path.isfile(ppath):
                    pd, perr = jload(ppath)
                    if perr or not isinstance(pd, dict):
                        add(r_ov07, ppath, f"{ppath}: JSON 解析失败：{perr}", sub="parse")
                    else:
                        r_ov08["n_scanned"] += 1
                        for msg, sub in pending_problems(pd, stem):
                            add(r_ov08 if sub.startswith("p02:") else r_ov07, ppath, f"{ppath}: {msg}", sub=sub)
                        apath = os.path.join(os.path.dirname(ppath), "assets.json")
                        ad, aerr = jload(apath) if os.path.isfile(apath) else (None, None)
                        r_ov09["n_scanned"] += 1
                        if aerr:
                            add(r_ov09, apath, f"{apath}: JSON 解析失败：{aerr}", sub="parse")
                        else:
                            skip_assets = False
                            if ad is None:  # 同目录没有 assets.json：看有没有指针（桶清单不进本仓，按指针去数据桶取）
                                kpath = os.path.join(root, "proof", os.path.basename(os.path.dirname(od)), str(stem), "sprites.pointer.json")
                                if os.path.isfile(kpath):
                                    ptr, kerr = jload(kpath)
                                    if kerr:
                                        add(r_ov09, kpath, f"{kpath}: JSON 解析失败：{kerr}", sub="pointer")
                                        skip_assets = True
                                    else:
                                        ad, pprob = pointer_assets(ptr, pd, fetch_assets, os.path.basename(os.path.dirname(od)), str(stem))
                                        for msg, rid, sub in pprob:
                                            add(ov_assets_rules[rid], kpath, f"{kpath}: {msg}", sub=sub)
                                        skip_assets = ad is None  # 取不到／未联网：不再按「没有 assets.json」报
                            if not skip_assets:
                                for msg, rid, sub in assets_problems(pd, ad):
                                    add(ov_assets_rules[rid], apath if ad is not None else ppath, f"{ppath}: {msg}", sub=sub)
            if ch.get("text_version") != tv:
                add(r_ov01, f, f"{f}: 册 {stem} text_version={ch.get('text_version')!r} 与 {os.path.basename(char_path)} 的 version={tv!r} 不一致",
                    sub=f"{stem}:text:mirror")
            dec_name = ch.get("decision_file")
            r_ov05["n_scanned"] += 1
            if dec_name:
                add(r_ov05, f, f"{f}: 册 {stem} 声明了 decision_file={dec_name!r}：decision.json 已废弃（sheldon 11-09），删掉文件和这一项",
                    sub=f"{stem}:decision")
            r_ov13["n_scanned"] += 1
            fig_name = ch.get("fig_file")
            fpath = os.path.join(od, fig_name) if fig_name else None
            if fpath and not os.path.isfile(fpath):
                pass  # 声明了但文件不在：F-OV-04 已报
            else:
                fd, ferr = jload(fpath) if fpath else (None, None)
                if ferr or (fpath and not isinstance(fd, dict)):
                    add(r_ov13, fpath, f"{fpath}: JSON 解析失败：{ferr}", sub="parse")
                else:
                    def _side(key):
                        n = ch.get(key)
                        if not n or not os.path.isfile(os.path.join(od, n)):
                            return None
                        sd, serr = jload(os.path.join(od, n))
                        return sd if not serr and isinstance(sd, dict) else None
                    # 没声明 fig_file 时只核 char 自身（便宜）；声明了才读 cord／norm 逐张核
                    probs = (fig_problems(None, char) if fd is None
                             else fig_problems(fd, char, _side("cord_file"), _side("norm_file"), od, stem))
                    for msg, sub in probs:
                        add(r_ov13, fpath or f, f"{fpath or f}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            r_ov16["n_scanned"] += 1
            for msg, sub in pending_reason_problems(char, _known_reasons):
                add(r_ov16, char_path, f"{char_path}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            r_ov18["n_scanned"] += 1
            if not CU.has_u(char):
                add(r_ov18, char_path, f"{char_path}: 册 {stem} 没上 u（缺 u_max）：char 必须带 u（v0.6），用 guji-manager（≥0.6.23）按身份账重新导出", sub=f"{stem}:nou")
            for msg, sub in CU.u_problems(char):
                add(r_ov18, char_path, f"{char_path}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            if ch.get("cord_file") and os.path.isfile(os.path.join(od, ch["cord_file"])):
                kd, kerr = jload(os.path.join(od, ch["cord_file"]))
                if not kerr and isinstance(kd, dict):
                    nid = sum(1 for pg in kd.get("pages") or [] for c in pg.get("cells") or [] if "id" in c)
                    if nid:
                        add(r_ov18, os.path.join(od, ch["cord_file"]),
                            f"{os.path.join(od, ch['cord_file'])}: cord 有 {nid} 格还带 id：格身份以 char 的 u 为准，cells[].id 删掉（marks 的 id 保留）",
                            sub=f"{stem}:cord_id")
            if ch.get("norm_file") and os.path.isfile(os.path.join(od, ch["norm_file"])):
                nd, nerr = jload(os.path.join(od, ch["norm_file"]))
                if not nerr and isinstance(nd, dict):
                    for msg, sub in CU.layer_u_problems(char, "norm", nd):
                        add(r_ov18, os.path.join(od, ch["norm_file"]), f"{os.path.join(od, ch['norm_file'])}: {msg}", sub=sub)
            r_ov20["n_scanned"] += 1
            for msg, sub in AC.stack_problems(char):
                add(r_ov20, char_path, f"{char_path}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            if ch.get("cord_file") and os.path.isfile(os.path.join(od, ch["cord_file"])):
                kd2, kerr2 = jload(os.path.join(od, ch["cord_file"]))
                if not kerr2 and isinstance(kd2, dict):
                    for msg, sub in AC.stack_cord_problems(char, kd2):
                        add(r_ov20, os.path.join(od, ch["cord_file"]), f"{os.path.join(od, ch['cord_file'])}: 册 {stem} {msg}", sub=f"{stem}:cord:{sub}")
            r_ov22["n_scanned"] += 1
            side = {}
            for k in ("cord", "punct") if TC.has_table(char) else ():     # 没有表格的册不多读一遍文件；多余的制表符在下面标点线里查
                p = os.path.join(od, ch.get(f"{k}_file") or "")
                side[k] = jload(p)[0] if ch.get(f"{k}_file") and os.path.isfile(p) else None
            for msg, sub in TC.table_problems(char, side.get("cord"), side.get("punct")):
                add(r_ov22, char_path, f"{char_path}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            for tb in char.get("tables") or []:
                if tb.get("id") in table_ids:
                    add(r_ov22, char_path, f"{char_path}: 册 {stem} 表 id {tb.get('id')!r} 与册 {table_ids[tb['id']]} 重（全书唯一）", sub=f"{stem}:id:{tb.get('id')}")
                table_ids.setdefault(tb.get("id"), stem)
            ann_name = ch.get("annotation_file")
            if ann_name and os.path.isfile(os.path.join(od, ann_name)):
                apath = os.path.join(od, ann_name)
                r_ov21["n_scanned"] += 1
                ad2, aerr = jload(apath)
                if aerr or not isinstance(ad2, dict):
                    add(r_ov21, apath, f"{apath}: JSON 解析失败：{aerr}", sub=f"{stem}:parse")
                else:
                    for msg, sub in AC.annotation_problems(char, ad2):
                        add(r_ov21, apath, f"{apath}: {msg}", sub=f"{stem}:{sub}")
                    for msg, sub in AC.annotation_warnings(char, ad2):
                        add(r_ov21s, apath, f"{apath}: {msg}", sub=f"{stem}:{sub}")
                    if ch.get("punct_file") and os.path.isfile(os.path.join(od, ch["punct_file"])):
                        pd2, perr2 = jload(os.path.join(od, ch["punct_file"]))
                        if not perr2 and isinstance(pd2, dict):
                            for msg, sub in AC.frame_punct_warnings(char, ad2, pd2):
                                add(r_ov21s, apath, f"{apath}: {msg}", sub=f"{stem}:{sub}")
            r_ov19["n_scanned"] += 1
            for msg, sub in noncanon_problems(char, codepoint_map_for(_codepoints, char.get("book_id") or "", stem)):
                add(r_ov19, char_path, f"{char_path}: 册 {stem} {msg}", sub=f"{stem}:{sub}")
            r_ov12["n_scanned"] += 1
            want_heads = []
            ce_path = OV.char_edits_path(od, stem)
            edits, ce_layers = None, {}
            if os.path.isfile(ce_path):
                r_ov15["n_scanned"] += 1
                edits, eerr = jload(ce_path)
                if eerr or not isinstance(edits, dict):
                    add(r_ov15, ce_path, f"{ce_path}: JSON 解析失败：{eerr}", sub="parse")
                    edits = None
            for line in ("punct", "entity"):
                cf = OV.companion_path(od, stem, line)
                if not os.path.isfile(cf):
                    if ch.get(f"{line}_version") is not None:
                        add(r_ov01, f, f"{f}: 册 {stem} 登记了 {line}_version 但没有 {os.path.basename(cf)}", sub=f"{stem}:{line}:nofile")
                    continue
                cd, cerr = jload(cf)
                if cerr or not isinstance(cd, dict):
                    add(r_ov01, cf, f"{cf}: JSON 解析失败：{cerr}", sub="parse")
                    continue
                if line == "entity":
                    r_ov14["n_scanned"] += 1
                    for msg, sub in entity_multi_problems(cd):
                        add(r_ov14, cf, f"{cf}: {msg}", sub=sub)
                for msg, sub in CU.layer_u_problems(char, line, cd):
                    add(r_ov18, cf, f"{cf}: {msg}", sub=sub)
                r_ov17["n_scanned"] += 1
                for msg, sub in legacy_layer_problems(cd, line):
                    add(r_ov17, cf, f"{cf}: {msg}", sub=sub)
                if line == "punct":
                    if not TC.has_table(char):
                        for msg, sub in TC.table_problems(char, None, cd):
                            add(r_ov22, cf, f"{cf}: {msg}", sub=sub)
                    for msg, sub in OV.heading_problems(char, cd):
                        add(r_ov12, cf, f"{cf}: {msg}", sub=sub)
                    # 每册 punct 至少一个标题符（2026-12-17 用户定；史记 42 册曾整本没有标题符与分段符，校验没拦住）
                    if not any(isinstance(m, dict) and m.get("kind") == "heading" for m in (cd.get("punctuations") or [])):
                        add(r_ov12, cf, f"{cf}: 册 {stem} punct 没有任何标题符（至少要有卷首／篇题标题符）", sub=f"{stem}:noheading")
                    want_heads = OV.extract_headings(char, cd)
                    r_ov12l["n_scanned"] += 1
                    _fixed = {m.get("anchor") for m in (cd.get("punctuations") or [])
                              if isinstance(m, dict) and m.get("kind") == "heading" and isinstance(m.get("label"), str) and m["label"].strip()}
                    for h in want_heads:
                        if len(h.get("label") or "") > LONG_HEADING_MAX and h.get("anchor") not in _fixed:
                            add(r_ov12l, cf, f"{cf}: 册 {stem} 标题 {h['anchor']} 长 {len(h['label'])} 字（>{LONG_HEADING_MAX}），多半标题后漏了分段符："
                                f"{h['label'][:20]}…；补分段符，或在标题符上写 label／toc:false 放行", sub=f"{stem}:{h['anchor']}")
                v, ctv = cd.get("version"), cd.get("text_version")
                vt, ctvt = OV.parse_version(v), OV.parse_version(ctv)
                ce_layers[line] = (cd, ctv)
                if vt is None or vt < OV.MIN_TEXT_0X:
                    add(r_ov01, cf, f"{cf}: version={v!r} 不合格式或低于 0.1.0", sub="version")
                elif vt[0] > OV.MAX_MAJOR:
                    add(r_ov01, cf, f"{cf}: version={v} 的 major 超过 {OV.MAX_MAJOR}（质量等级只有 1–3）", sub="version")
                elif vt[0] >= 2 and OV.review_missing(cd.get("review")):
                    add(r_ov03, cf, f"{cf}: {line} 线 {v} ≥2 级，review 缺 {OV.review_missing(cd.get('review'))}", sub="review")
                if vt is not None and tvt is not None and tvt[0] < vt[0] <= OV.MAX_MAJOR:
                    add(r_ov01, cf, f"{cf}: {line} 线 {v} 的等级高于文本线 {tv}（伴生层 major 不得高于文本）", sub="above_text")
                if ch.get(f"{line}_version") != v:
                    add(r_ov01, f, f"{f}: 册 {stem} {line}_version={ch.get(f'{line}_version')!r} 与 {os.path.basename(cf)} 的 version={v!r} 不一致",
                        sub=f"{stem}:{line}:mirror")
                if ctvt is None or ctvt < OV.MIN_TEXT_0X:
                    add(r_ov01, cf, f"{cf}: text_version={ctv!r} 不合格式或低于 0.1.0", sub="text_version")
                    continue
                if tvt is None:
                    continue
                if ctvt > tvt:
                    add(r_ov01, cf, f"{cf}: text_version={ctv} 超前于当前文本 {tv}", sub="ahead")
                else:
                    # GUJI-543/541：不论是否落后都核锚点（改字类修订合入时，同版本也要发现伴生层失效）
                    soft02 = []
                    bad = OV.anchor_mismatches(char, line, cd, edits, soft=soft02)
                    for i, note in soft02[:20]:
                        add(r_ov02s, cf, f"{cf}: {note}", sub=f"anchor:{i}")
                    if len(soft02) > 20:
                        add(r_ov02s, cf, f"{cf}: 另有 {len(soft02) - 20} 处已登记改字待同步", sub="anchor:more", weight=len(soft02) - 20)
                    ov02_checked[line][0] += 1
                    ov02_checked[line][1] += len(cd.get("punctuations" if line == "punct" else "entities") or [])
                    why = f"落后于文本（{ctv} < {tv}）且" if ctvt < tvt else f"text_version 与文本同为 {tv}，但"
                    for i, note in bad[:20]:
                        add(r_ov02, cf, f"{cf}: {why}{note}", sub=f"anchor:{i}")
                        r_ov02["violations"][-1].update(line=line, detail=f"{why}{note}")
                    if len(bad) > 20:
                        add(r_ov02, cf, f"{cf}: 另有 {len(bad) - 20} 处锚点对不上未逐条列出", sub="anchor:more",
                            weight=len(bad) - 20)
                        r_ov02["violations"][-1].update(line=line, detail=f"另有 {len(bad) - 20} 处未逐条列出")
            if edits is not None:
                ce_hard, ce_soft = OV.char_edits_problems(char, edits, stem=stem,
                                                          book_id=os.path.basename(os.path.dirname(od)), layers=ce_layers)
                for msg, sub in ce_hard:
                    add(r_ov15, ce_path, f"{ce_path}: {msg}", sub=sub)
                for msg, sub in ce_soft:
                    add(r_ov15s, ce_path, f"{ce_path}: {msg}", sub=sub)
            if want_heads and ch.get("headings") != want_heads:
                add(r_ov12, f, f"{f}: 册 {stem} headings 与 punct 标题符现算的不一致（跑 build_texts_index.py 重建，不手改）",
                    sub=f"{stem}:headings")
            elif not want_heads and "headings" in ch:
                add(r_ov12, f, f"{f}: 册 {stem} punct 没有进目录的标题符，不应有 headings", sub=f"{stem}:headings:extra")
        hl = d.get("heading_levels")
        if hl is not None and not (isinstance(hl, list) and all(isinstance(x, str) and x for x in hl) and len(hl) <= 6):
            add(r_ov12, f, f"{f}: heading_levels 须是 1～6 个非空字符串的列表", sub="heading_levels")
    scanned["original 册（三线版本号）"] = n_ov_chapters

    # ---- :::table 容器块语法（F-MD-09，T22 新增，服务 2026-09-表格记法方案.md）----
    # 记法目前只出现在全文版本的章节 md（kind≠collated 的版本下 NNN.md），
    # 顺带也扫整理本章 md（`md_files`，上面 F-MD-03/07 已读过的那批）——
    # 万一未来整理本正文也用得上同一套语法，不必再加一条规则。
    ft_chapter_md = sorted(f for v, _l in ft_vdirs for f in _glob.glob(os.path.join(v, "*.md")))
    r_md09 = rule("F-MD-09", "HARD")
    # F-MD-10（T26，guji-markdown 0.2.0 三条新语法出现次数，SOFT，仅统计不判违规）：
    # 认了不误报——三条写法都不落在既有 HARD 规则的判定范围内（F-MD-03 只管
    # 〔…〕、F-MD-09 只管 :::table 本身的块结构，不管格内内容），本条只加统计，
    # 不改任何判违规逻辑。
    r_md10 = rule("F-MD-10", "SOFT")
    # F-MD-11（T26，组字候选报警，SOFT）：<…> 夹注内容如果整段只是「上X下Y／
    # 左X右Y」这类部件+方位描述（复用 zi_convert.classify() 判 kind），
    # 大概率是本该写成 guji-markdown `:zi[…]` 组字、还没转的旧写法，报出来
    # 供人核对。只报「ids」「nested-ids」两档——`text`／`ambiguous` 两档在
    # 全仓层面噪声极大（实测两字部件、无方位词一档全仓命中 60 万＋条，
    # 几乎全是普通夹注），不适合做成规则，见
    # `古籍文本/进度/E-文本整理本/34-组字候选清单.md` §3.2。
    r_md11 = rule("F-MD-11", "SOFT")
    t26_totals = collections.Counter()
    t26_docs = collections.defaultdict(set)
    for f in ft_chapter_md + md_files:
        r_md09["n_scanned"] += 1
        r_md10["n_scanned"] += 1
        r_md11["n_scanned"] += 1
        try:
            text = open(f, encoding="utf-8").read()
        except Exception as e:  # noqa: BLE001
            add(r_md09, f, f"{f}: 读取失败：{e}", sub="readerr")
            continue
        masked = mask_inert(text)
        blocks, unclosed = scan_table_blocks(masked)
        if unclosed:
            add(r_md09, f, f"{f}: :::table 块未闭合 {unclosed} 处", sub="unclosed", weight=unclosed)
        for bi, (_s, _e, body) in enumerate(blocks):
            header_cols, problems = check_table_block_cols(body)
            if problems:
                detail = "、".join(f"第{ri}行{n}列" for ri, n in problems[:5])
                add(r_md09, f, f"{f}: 第 {bi} 个 :::table 块列数不齐（表头 {header_cols} 列），{len(problems)} 行不对：{detail}",
                    sub=f"cols:{bi}", weight=len(problems))
        for name, n in t26_new_syntax_counts(masked).items():
            if n:
                t26_totals[name] += n
                t26_docs[name].add(f)
        for zi_seq, content in enumerate(iter_jz_spans(masked)):
            # ids／nested-ids 的每一种写法都含「上」或「左」；没有的不可能分到这两类，省掉 classify 的一串正则（CI 提速，结果不变）
            if "上" not in content and "左" not in content:
                continue
            zc = _zi_classify(content)
            if zc.kind in ("ids", "nested-ids"):
                # 2026-10-11 T6（overview#535，Maren 裁）：字样书／音注用语「上通下正」「並上俗下正」「上聲下同」
                # 「上平下去」读作「上字X、下字Y」，不是组字描述（实测 934 处里 801 处，集中在《干祿字書》《說郛》）。
                # 按内容含字书／音韵用语排除，不按 Work 白名单，免得换书又漏。
                if _ZI_LEXICON_RE.search(content):
                    continue
                add(r_md11, f, f"{f}: <{content}> 疑似组字未转（{zc.reason}），候选写法 {zc.notation}",
                    sub=f"zi:{zi_seq}")
    scanned["全文/整理本 md 中的 :::table 块"] = len(ft_chapter_md) + len(md_files)
    r_md10["mark_detail"] = [
        f"{name}: {t26_totals[name]} 处 / {len(t26_docs[name])} 档" for name in t26_totals
    ]

    # ---- 辑佚 fragments ----
    fr_files = sorted(only_data(_glob.glob(os.path.join(scan_root, "**", "fragments", "*.json"), recursive=True)))
    r_fr01 = rule("F-FR-01", "HARD")
    for f in fr_files:
        r_fr01["n_scanned"] += 1
        d, err = jload(f)
        if err:
            add(r_fr01, f, f"{f}: JSON 解析失败：{err}", sub="parse")
            continue
        if not isinstance(d, dict):
            add(r_fr01, f, f"{f}: 顶层不是 dict", sub="nondict")
            continue
        missing = [k for k in FR_REQUIRED_FIELDS if k not in d]
        if missing:
            add(r_fr01, f, f"{f}: 缺字段 {missing}", sub="missing")
    scanned["辑佚 fragments/*.json"] = len(fr_files)

    total_scanned = sum(scanned.values())
    return report, scanned, total_scanned


def n_violations(r):
    return sum(v["weight"] for v in r["violations"])


def all_hard_keys(report):
    """report 里全部 HARD 规则的违规 key 集合（去重）。"""
    keys = set()
    for r in report.values():
        if r["level"] == "HARD":
            for v in r["violations"]:
                keys.add(v["key"])
    return keys


# ---------------------------------------------------------------------------
# 基线：冻结 / 收缩式刷新 / --strict 时的 key 过滤
# ---------------------------------------------------------------------------

def load_baseline(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_baseline(path, keys, note=""):
    data = {
        "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ"),
        "count": len(keys),
        "note": note,
        "keys": sorted(keys),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return data


def scope_prefix_of(root, scan_root):
    """--path 对应的相对前缀；无 --path 时返回 None（代表整仓，不设限）。"""
    if os.path.abspath(scan_root) == os.path.abspath(root):
        return None
    p = os.path.relpath(scan_root, root).replace(os.sep, "/")
    return p


def key_in_scope(key, prefix):
    if prefix is None:
        return True
    return key.startswith(prefix.rstrip("/") + "/")


def update_baseline(baseline_path, current_keys, root, scan_root):
    """收缩式刷新：只减不增。范围外（--path 未覆盖）的 key 原样保留。"""
    prefix = scope_prefix_of(root, scan_root)
    if os.path.exists(baseline_path):
        old = load_baseline(baseline_path)
        old_keys = set(old.get("keys", []))
    else:
        old_keys = set()
    kept = set()
    dropped = set()
    for k in old_keys:
        if key_in_scope(k, prefix):
            if k in current_keys:
                kept.add(k)
            else:
                dropped.add(k)
        else:
            kept.add(k)  # 范围外，不动
    data = write_baseline(baseline_path, kept, note="update-baseline：收缩式刷新，未新增")
    return data, dropped


def init_baseline(baseline_path, current_keys):
    return write_baseline(baseline_path, current_keys, note="init：冻结当次全部违规")


# ---------------------------------------------------------------------------
# glob 帮助（<c1>/<c2>/<c3>/<id> 四层分片，见 book-text README；改用递归 glob
# 让 --path 指到任意子树都能直接复用同一套规则）
# ---------------------------------------------------------------------------


def collated_chapter_problems(d):
    """整理本章 json 的 2026-11 新写法（guji-format 07；schema 审查第 11 组）。返回 [(说明, sub)]，说明以 ': ' 或 '#sections[i]: ' 开头。
    - 章顶层只留 title、sections、meta，其余一次性键收进 meta；
    - section 链到的 Work 只写 work_ids 列表（[]＝明确未链），不再写 work_id；type=book 必须有 work_ids 键。"""
    out = []
    if not isinstance(d, dict) or not isinstance(d.get("sections"), list):
        return out
    extra = sorted(k for k in d if k not in CE_CHAPTER_TOP_KEYS)
    if extra:
        out.append((f": 章顶层只留 title／sections／meta，{extra} 应收进 meta", "top"))
    if "meta" in d and not isinstance(d["meta"], dict):
        out.append((": meta 须是对象", "meta"))
    for idx, s in enumerate(d["sections"]):
        if not isinstance(s, dict):
            continue
        if "work_id" in s:
            out.append((f"#sections[{idx}]: work_id 应改写为 work_ids 列表", f"{idx}:work_id"))
        if "work_ids" in s:
            w = s["work_ids"]
            if not isinstance(w, list) or not all(isinstance(x, str) and x for x in w):
                out.append((f"#sections[{idx}]: work_ids 须是 id 字符串列表", f"{idx}:work_ids"))
        elif s.get("type") == "book" and "work_id" not in s:
            out.append((f"#sections[{idx}]: type=book 但缺 work_ids 键", idx))
    return out

def _work_id_from_path(path):
    """从 .../Work/<c1>/<c2>/<c3>/<work_id>/<key>/... 里取 work_id。"""
    parts = os.path.normpath(path).split(os.sep)
    try:
        i = parts.index("Work")
        return parts[i + 4]
    except (ValueError, IndexError):
        return "?"


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------

OV02_MARK = "<!-- ov02-report -->"


def ov02_summary(report):
    """F-OV-02 报数（GUJI-591，设计「文本整理三阶段流程」§6.3）：改字 PR 合入时，CI 在 PR 上报
    「标点 pre_char 对不上 N 条、实体失效待看 N 条」，N>0 才要标点／专名负责人介入。
    返回 (n_punct, n_entity, markdown)；markdown 首行是 OV02_MARK 与机读计数，供工作流解析、找置顶评论。"""
    r = report.get("F-OV-02") or {"violations": [], "checked": {}}
    checked = r.get("checked") or {}
    n = {"punct": 0, "entity": 0}
    per_file = collections.OrderedDict()
    for v in r["violations"]:
        line = v.get("line")
        if line not in n:  # 只有锚点核对产生的条目带 line（F-OV-02 现在也只有这一种）
            continue
        n[line] += v["weight"]
        relf = v["key"].split("::", 1)[0]
        e = per_file.setdefault(relf, {"line": line, "n": 0, "details": []})
        e["n"] += v["weight"]
        e["details"].append(v.get("detail") or v["note"])
    cp, ce = checked.get("punct", [0, 0]), checked.get("entity", [0, 0])
    scope = f"核了标点 {cp[0]} 册 {cp[1]} 条、实体 {ce[0]} 册 {ce[1]} 条"
    head = f"{OV02_MARK}\n<!-- ov02: punct={n['punct']} entity={n['entity']} -->"
    title = f"标点 pre_char 对不上 {n['punct']} 条、实体失效待看 {n['entity']} 条"
    if not per_file:
        return n["punct"], n["entity"], f"{head}\n✅ **F-OV-02 伴生层锚点**：{title}（{scope}）。\n"
    out = [head, f"⚠️ **F-OV-02 伴生层锚点**：{title}（{scope}）。", "",
           "文本改了字，下面这些标点／专名的锚点校验字和现文本对不上，需要标点（pre_char）、专名（text）负责人看："
           "确属改字引起的，按新字改校验字并升该线 patch（`scripts/book-text/bump_original.py --line punct|entity`）；"
           "不该改的字请文本侧撤回。", "",
           "| 文件 | 线 | 条数 |", "|---|---|---|"]
    for relf, e in per_file.items():
        out.append(f"| `{relf}` | {'标点' if e['line'] == 'punct' else '实体'} | {e['n']} |")
    out += ["", "<details><summary>明细（每个文件最多列 20 条）</summary>", ""]
    for relf, e in per_file.items():
        out.append(f"**`{relf}`**")
        out += [f"- {d}" for d in e["details"]]
        out.append("")
    out.append("</details>")
    return n["punct"], n["entity"], "\n".join(out) + "\n"


def render_markdown(report, scanned, total_scanned):
    lines = ["# book-text 文本格式校验报告", ""]
    lines.append("## 扫描档数（分母）")
    for name, n in scanned.items():
        lines.append(f"- {name}：{n}")
    lines.append(f"- **合计**：{total_scanned}")
    lines.append("")
    lines.append("## 规则计数")
    lines.append("")
    lines.append("| 规则 | 档次 | 扫描数 | 不合规数 |")
    lines.append("|---|---|---:|---:|")
    for rid, r in report.items():
        lines.append(f"| {rid} | {r['level']} | {r['n_scanned']} | {n_violations(r)} |")
    lines.append("")
    for rid, r in report.items():
        notes = [v["note"] for v in r["violations"]] or r.get("mark_detail", [])
        if notes:
            lines.append(f"### {rid} 明细（前 20 条）")
            for d in notes[:20]:
                lines.append(f"- {d}")
            if len(notes) > 20:
                lines.append(f"- …（共 {len(notes)} 条，仅列前 20）")
            lines.append("")
    return "\n".join(lines)


def render_json(report, scanned, total_scanned):
    out_report = {}
    for rid, r in report.items():
        out_report[rid] = {
            "level": r["level"],
            "n_scanned": r["n_scanned"],
            "n_violations": n_violations(r),
            "detail": [v["note"] for v in r["violations"]][:200] or r.get("mark_detail", []),
        }
    return {"scanned": scanned, "total_scanned": total_scanned, "report": out_report}


# ---------------------------------------------------------------------------
# 自测：造一个故意造坏的小样本，验证每条 HARD 规则都能被捉到 ＋ 基线机制
# ---------------------------------------------------------------------------

def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _vd(root, layer, shard, oid, key, kind):
    """造样本：在条目 manifest.json 里登记一个版本并返回其目录（新结构 #307）。"""
    owner = os.path.join(root, layer, shard[0], shard[1], shard[2], oid)
    mp = os.path.join(owner, "manifest.json")
    mf = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {"id": oid, "versions": []}
    mf["versions"].append({"key": key, "kind": kind, "source": "x", "license": "CC BY-SA 4.0"})
    _write_json(mp, mf)
    return os.path.join(owner, key)


def _ok_ft_index(layer_key="work_id", oid="x"):
    """合规的全文版本 index.json（样本用）。"""
    return {"chapters": [], "revision": 1, "source": {"name": "n", "license": "CC BY-SA 4.0"},
            "total_chapters": 0, "version_label": "v", layer_key: oid, "fetched_at": "2026-10-02"}


def _build_bad_sample(root):
    good_dir = _vd(root, "Work", "god", "goodwork", "default", "collated")
    _write_json(os.path.join(good_dir, "index.json"), {
        "work_id": "goodwork", "total_entries": 1, "chapters": [{"n": 1, "file": "001"}],
        "text_quality": {"grade": "rough", "source_note": "x"},
        "revision": 1, "revised_at": "2026-09-26", "type": "catalog",
    })
    _write_text(os.path.join(good_dir, "001.md"), "正文<夹注>正文\n〔校勘记〕\n字样<上通下正>与<並上俗下正>及音注<上聲下同>不算组字\n")  # F-MD-11 排除样本（T6）

    bad_dir = _vd(root, "Work", "bad", "badwork", "default", "collated")
    _write_json(os.path.join(bad_dir, "index.json"), {
        "work_id": "badwork",
        "text_quality": "rough",  # 不是 dict，触发 F-CE-04
        "type": None,  # 触发 F-CE-02
    })
    _write_text(os.path.join(bad_dir, "001.md"),
                "正文〔未闭合校勘记\n下一行〕\n# 一级标题\n### 三级标题（跳过二级）\n"
                "缺字<上雍下玉>正文\n")  # 疑似组字未转，触发 F-MD-11（SOFT，不进 --strict）
    _write_json(os.path.join(bad_dir, "001.json"), {
        "title": "卷一",
        "sections": [
            {"level": 2, "type": "book"},                     # 缺 title/content/work_ids
            {"title": "x", "level": 2, "type": "category", "content": "y", "_tmp": 1},  # 下划线字段
        ],
    })

    badtype_dir = _vd(root, "Work", "typ", "badtype", "default", "collated")
    _write_json(os.path.join(badtype_dir, "index.json"), {
        "work_id": "badtype", "total_entries": 1, "chapters": [],
        "text_quality": {"grade": "rough"}, "revision": 1, "revised_at": "2026-09-26",
        "type": "不明类型",  # 触发 F-CE-03
    })
    badph_dir = _vd(root, "Work", "ph1", "badplaceholder", "default", "collated")
    _write_json(os.path.join(badph_dir, "index.json"), {
        "work_id": "badplaceholder", "total_entries": 1, "chapters": [],
        "text_quality": {"grade": "rough"}, "revision": 1, "revised_at": "2026-09-26",
        "type": "placeholder",  # 与 grade 不同步，触发 F-CE-04b
    })

    ft_dir = _vd(root, "Book", "bad", "badbook", "default", "transcription")
    _write_json(os.path.join(ft_dir, "index.json"), {"book_id": "badbook"})  # 缺其余 7 字段
    _write_text(os.path.join(ft_dir, "chapter-one.md"), "内容")

    # F-MF-01：manifest 登记了 ghost 版本但无目录；另有未登记的版本目录
    _vd(root, "Work", "mfx", "badmanifest", "ghost", "transcription")
    _write_json(os.path.join(root, "Work", "m", "f", "x", "badmanifest", "stray", "index.json"), {})

    fr_dir = os.path.join(root, "Work", "b", "a", "d", "badfrag", "fragments")
    _write_json(os.path.join(fr_dir, "badfrag.json"), {"title": "x", "work_id": "badfrag"})

    # F-MD-09（T22，:::table 容器块）：好样本覆盖 colspan／rowspan／续格／空格／夹注
    # 五种记号同框出现，不能互相误报；坏样本各踩「块没闭合」与「列数不齐」一条。
    goodtable_dir = _vd(root, "Work", "got", "goodtable", "default", "transcription")
    _write_json(os.path.join(goodtable_dir, "index.json"), _ok_ft_index())
    _write_text(os.path.join(goodtable_dir, "001.md"),
                "正文正文。\n\n"
                ":::table\n"
                "!公元 | 宰相 | 執政\n"
                "960 | 范質<字仲甫>{2}\n"
                "961 | 趙普^2 | 王溥\n"
                "962 | ^ | _\n"
                ":::\n\n"
                "正文結尾。\n")

    badtable_dir = _vd(root, "Work", "bat", "badtable", "default", "transcription")
    _write_json(os.path.join(badtable_dir, "index.json"), _ok_ft_index())
    _write_text(os.path.join(badtable_dir, "001.md"),
                "正文。\n\n"
                ":::table\n"
                "!年 | 宰相\n"
                "960 | 范質\n")  # 故意不写收尾的 ":::"，触发「块未闭合」
    _write_text(os.path.join(badtable_dir, "002.md"),
                ":::table\n"
                "!年 | 宰相 | 執政\n"
                "960 | 范質\n"  # 只有 2 列，表头 3 列，触发「列数不齐」
                ":::\n")

    # F-MD-10（T26，guji-markdown 0.2.0 三条新语法）：好样本覆盖阙文／缺字猜测／
    # 夹注分行，且格内分行按 T26 规矩转义 `\|`，三者不能互相误报、也不能误触发
    # 既有 HARD 规则（F-MD-03／F-MD-09 等）。
    goodT26_dir = _vd(root, "Work", "got", "goodT26", "default", "collated")
    _write_json(os.path.join(goodT26_dir, "index.json"), {
        "work_id": "goodT26", "total_entries": 1, "chapters": [{"n": 1, "file": "001"}],
        "text_quality": {"grade": "rough"}, "revision": 1, "revised_at": "2026-10-02", "type": "catalog",
    })
    _write_text(os.path.join(goodT26_dir, "001.md"),
                "帝崩，[[凡三字漫漶]]即位。\n"
                "太子□{guess=即}位。\n"
                "詔曰<甲|乙>。\n")
    goodT26_ft_dir = _vd(root, "Work", "got", "goodT26", "wikisource", "transcription")
    _write_json(os.path.join(goodT26_ft_dir, "index.json"), _ok_ft_index())
    _write_text(os.path.join(goodT26_ft_dir, "001.md"),
                ":::table\n"
                "!甲 | 乙\n"
                "[[缺]] | <丙\\|丁>\n"
                ":::\n")


def selftest():
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        root = tmp
        _build_bad_sample(root)
        report, scanned, total = check(root)

        expectations = {
            "F-CE-01": 1,  # badwork 缺字段
            "F-CE-02": 1,  # badwork type=null
            "F-CE-03": 1,  # badtype type 不在枚举内
            "F-CE-04": 1,  # badwork text_quality 非 dict
            "F-CE-04b": 1,  # badplaceholder type=placeholder 但 grade!=placeholder
            "F-CE-06": 3,  # badwork juan：section0 缺 title/content/work_ids 三项（section1 的下划线字段不计，09-27 定）
            "F-MD-03": 1,  # badwork 〔 未闭合（跨行，按行计每行各算一次，此处两行各差 1）
            "F-MD-07": 1,  # badwork 标题从 # 跳到 ###
            "F-FT-01": 2,  # 缺字段 1 处 + 章节命名不合规 1 处
            "F-FR-01": 1,  # badfrag 缺核心字段
            "F-MF-01": 2,  # badmanifest：登记了 ghost 版本无目录 + stray/ 未登记
            "F-MD-09": 2,  # badtable/001.md 未闭合 1 处 + badtable/002.md 列数不齐 1 处
            "F-MD-11": 1,  # badwork 里 <上雍下玉> 疑似组字未转
        }
        for rid, expect_min in expectations.items():
            got = n_violations(report[rid])
            status = "PASS" if got >= expect_min else "FAIL"
            if status == "FAIL":
                ok = False
            print(f"[{status}] {rid}: 期望至少 {expect_min} 处不合规，实得 {got}")
        for rid, r in report.items():
            if r["level"] == "HARD":
                for v in r["violations"]:
                    if "goodwork" in v["note"] or "goodtable" in v["note"] or "goodT26" in v["note"]:
                        print(f"[FAIL] {rid}: 合规样本被误报：{v['note']}")
                        ok = False

        md10_status = "PASS" if n_violations(report.get("F-MD-10", {"violations": []})) == 0 else "FAIL"
        # F-MD-10 是 SOFT／仅统计，n_violations 恒为 0（没有 add() 写违规），
        # 真正要看的是 mark_detail 里三条新语法都数到了：
        md10_detail = report.get("F-MD-10", {}).get("mark_detail", [])
        md10_names = {d.split(":")[0] for d in md10_detail}
        expect_names = {"阙文 [[…]]", "缺字猜测 □{guess=…}", "夹注分行 <a|b>"}
        if not expect_names.issubset(md10_names):
            md10_status = "FAIL"
            ok = False
        print(f"[{md10_status}] F-MD-10（T26 新语法统计）：{md10_detail}")

        print("规则自测：" + ("全部通过 ✅" if ok else "存在未捉到的坏样本 ❌"))

        # ---- 基线机制自测：造一个新违规 → --strict 失败；只有基线内违规 → 通过 ----
        baseline_path = os.path.join(tmp, "format_baseline.json")
        cur_keys = all_hard_keys(report)
        init_baseline(baseline_path, cur_keys)

        # 场景一：仅基线内违规 → strict 应通过（不合规数为 0）
        report2, _, _ = check(root)
        baseline = load_baseline(baseline_path)
        bset = set(baseline["keys"])
        unbaselined = [v for r in report2.values() if r["level"] == "HARD" for v in r["violations"] if v["key"] not in bset]
        status = "PASS" if len(unbaselined) == 0 else "FAIL"
        if status == "FAIL":
            ok = False
        print(f"[{status}] 基线场景一（只有基线内违规应通过 strict）：未在基线内的违规数 {len(unbaselined)}（期望 0）")

        # 场景二：引入一个新违规（新建一部书）→ strict 应失败
        newbad_dir = _vd(root, "Work", "new", "newbadwork", "default", "collated")
        _write_json(os.path.join(newbad_dir, "index.json"), {
            "work_id": "newbadwork",
            "text_quality": "rough",
            "type": None,
        })
        report3, _, _ = check(root)
        unbaselined3 = [v for r in report3.values() if r["level"] == "HARD" for v in r["violations"] if v["key"] not in bset]
        status = "PASS" if len(unbaselined3) > 0 else "FAIL"
        if status == "FAIL":
            ok = False
        print(f"[{status}] 基线场景二（新违规应使 strict 失败）：未在基线内的违规数 {len(unbaselined3)}（期望 >0）")

        # 场景三：修掉 badwork 的 juan 缺字段问题 → update-baseline 后基线项应减少、不新增
        _write_json(os.path.join(root, "Work", "b", "a", "d", "badwork", "default", "001.json"), {
            "title": "卷一",
            "sections": [
                {"title": "y", "level": 2, "type": "book", "content": "z", "work_ids": []},
                {"title": "x", "level": 2, "type": "category", "content": "y"},
            ],
        })
        report4, _, _ = check(root)
        cur_keys4 = all_hard_keys(report4)
        data_before = load_baseline(baseline_path)
        data_after, dropped = update_baseline(baseline_path, cur_keys4, root, root)
        shrank = len(data_after["keys"]) < len(data_before["keys"])
        no_growth = set(data_after["keys"]) <= set(data_before["keys"])
        status = "PASS" if (shrank and no_growth) else "FAIL"
        if status == "FAIL":
            ok = False
        print(f"[{status}] 基线场景三（update-baseline 只减不增）：{len(data_before['keys'])} → {len(data_after['keys'])}，"
              f"剔除 {len(dropped)} 项，new⊆old={no_growth}")

    print("自测总结：" + ("全部通过 ✅" if ok else "存在失败项 ❌"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", help="book-text 仓根目录")
    ap.add_argument("--json", metavar="OUT", help="额外把结果写成 JSON 到指定路径")
    ap.add_argument("--strict", action="store_true", help="HARD 档（扣除基线内已知项后）非 0 时退出码 1")
    ap.add_argument("--path", metavar="SUBDIR", help="只扫 root 下的这棵子树（相对路径，或 root 下的绝对路径），供单部入库自检用")
    ap.add_argument("--baseline", metavar="JSON", help="基线文件路径；配合 --strict 只对不在基线里的违规失败；文件不存在时改为冻结当次全部违规写出")
    ap.add_argument("--update-baseline", action="store_true", help="收缩式刷新基线：这次已不违规的项剔除，不新增；需要 --baseline")
    ap.add_argument("--fetch-assets", action="store_true",
                    help="按 proof/<书>/<册>/sprites.pointer.json 从数据桶 Release 下载 assets.json，核 sha256 与 F-OV-09／10（CI 用，需联网）；默认只核指针本身")
    ap.add_argument("--ov02-summary", metavar="OUT",
                    help="把 F-OV-02 报数（标点 pre_char 对不上 N 条、实体失效待看 N 条＋明细）写成 Markdown，供 CI 贴到 PR（GUJI-591）")
    ap.add_argument("--selftest", action="store_true", help="造坏样本自测（含基线机制），不需要真仓")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    if not args.root:
        ap.error("需要传 book-text 仓根目录，或用 --selftest 自测")

    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        print(f"路径不存在：{root}", file=sys.stderr)
        sys.exit(2)

    scan_root = root
    if args.path:
        scan_root = args.path if os.path.isabs(args.path) else os.path.join(root, args.path)
        scan_root = os.path.abspath(scan_root)
        if not os.path.isdir(scan_root):
            print(f"--path 路径不存在：{scan_root}", file=sys.stderr)
            sys.exit(2)
        if args.update_baseline and not args.baseline:
            ap.error("--update-baseline 需要 --baseline")
        if args.baseline and not os.path.exists(args.baseline) and not args.update_baseline:
            print("首次冻结基线时不许带 --path（会只冻住这一部书，其余全仓欠账永远进不了基线）。"
                  "先在整仓上跑一次 --baseline 建基线，再用 --path 配 --update-baseline 做单部收缩式刷新。",
                  file=sys.stderr)
            sys.exit(2)

    report, scanned, total_scanned = check(root, scan_root, fetch_assets=args.fetch_assets)

    print(f"扫描档数：{scanned}（合计 {total_scanned}）", file=sys.stderr)
    if total_scanned == 0:
        print("扫到 0 档——多半是仓根路径不对，判为失败，不当作『全部合规』。", file=sys.stderr)
        sys.exit(2)

    current_keys = all_hard_keys(report)

    if args.baseline:
        if args.update_baseline:
            data_after, dropped = update_baseline(args.baseline, current_keys, root, scan_root)
            print(f"基线刷新：{args.baseline} 现有 {data_after['count']} 项，本次剔除 {len(dropped)} 项（已修掉）；"
                  f"只减不增，未新增任何项。", file=sys.stderr)
        elif not os.path.exists(args.baseline):
            data = init_baseline(args.baseline, current_keys)
            print(f"基线不存在，已初建：{args.baseline}，冻结 {data['count']} 项。", file=sys.stderr)

    md = render_markdown(report, scanned, total_scanned)
    print(md)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(render_json(report, scanned, total_scanned), f, ensure_ascii=False, indent=2)

    if args.ov02_summary:
        with open(args.ov02_summary, "w", encoding="utf-8") as f:
            f.write(ov02_summary(report)[2])

    if args.strict:
        baseline_keys = set()
        if args.baseline and os.path.exists(args.baseline):
            baseline_keys = set(load_baseline(args.baseline).get("keys", []))
        hard_violations = 0
        for r in report.values():
            if r["level"] != "HARD":
                continue
            for v in r["violations"]:
                if v["key"] not in baseline_keys:
                    hard_violations += v["weight"]
        if hard_violations > 0:
            print(f"\n--strict：HARD 档共 {hard_violations} 处不合规（已扣除基线内 {len(baseline_keys)} 项已知欠账），退出码 1。",
                  file=sys.stderr)
            sys.exit(1)

    sys.exit(0)


if __name__ == "__main__":
    main()
