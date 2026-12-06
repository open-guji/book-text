# 从 book-text 导出各种格式：现状（2026-12-04）

> GM5 排版研究 · 文档一。只写现在代码里真有的路子，按「真源 → 生成物」排。
> 读的代码：book-text `scripts/book-text/`、npm 包 book-text-util `npm/src/`、kaiyuanguji-web `nextjs/src/lib/export/`、guji-manager `guji_manager/{formats,output,render}/`、open-guji-cv `scripts/`。规范以 guji-format `spec/02～05` 为准。

## 一、真源：book-text 里一册存什么

本项目自己从书影做的文本（`original`，现在放在条目的 `default/` 或 `original/` 版本目录）一册一组 JSON，**全是真源，没有 md**：

| 文件 | 层 | 内容 | 规范 |
|---|---|---|---|
| `NN.char.json` | 字 | 页 → 列 → 格。每格 `a`（格位 `页:列:格[ab]`，人读）、`u`（字格永久编号，机器认）、`c`（字）；夹注左右靠格位后缀 `a`/`b`，单行小注、阙文 `lacuna`、残字 `guess`/`guess_c`、组字 `zi`、图片格 `fig`、无法识别 `unk`；列上有 `raised`（抬头）、`lead_blank`（列首空格数）、空列/图列/版心 | spec 02 |
| `NN.cord.json` | 框 | 每格在书影上的像素框（不带字） | spec 01 |
| `NN.punct.json` | 标点 | 每条 `mark`、`kind`（point 点号／break 分段／heading 标题）、`pos`（字前/字后）、挂在哪格（`u`，旧数据只有 `anchor` 格位）、`pre_char` 校验字、标题的 `label`/`toc` | spec 04 |
| `NN.entity.json` | 专名 | 每条 `type`（work 书名／people／place／office／dynasty／reign／other）、起止格（`u_start`/`u_end`，旧数据 `anchor.start/end`）、`target`（链到 book-index 的实体 id） | spec 05 |
| `NN.norm.json` | 规范字 | 按格位的例外（四库现在都是空表） | |
| `NN.fig.json` | 图 | 图片格、插图块的说明（第 5、6 册起有） | |

`index.json` 的 `chapters[]` 声明每章用哪几个文件（`char_file`、`punct_file`…）和三条版本线（`text_version`、`punct_version`、`entity_version`）。

**关键点**：标点、专名都**挂在格上**，不存字下标；改字不会让它们漂移。现有生成器都是「沿 char 的读序走一遍格，把挂在格上的标点、专名吐出来」。

## 二、现在有哪几条导出路子

```
                    ┌─ ① book-text  original_char.py ──► NN.lines.md / NN.rich.md（derived 分支）
char+punct+entity ──┤
（book-text 真源）   ├─ ② book-text-util guji-md.ts ────► 网站「下载本册」.md（分行本/标点本/专名本 × 3 种字形）
                    └─ ③ （本次新增）gen_luatex.py ──────► luatex-cn .tex（digital 分行 / full 分段）

cv 产物 ──► ④ guji-manager guji_format_export ──► lines.md、pages.json、char/cord（入库前的上游）
lines.md ─► ⑤ guji-manager siku_extract（LLM）──► punct / entity / rich.md（给标点、专名的上游）
lines.md ─► ⑥ guji-manager reflow / reading_layout / wikisource ──► 分段文本、维基文库 wikitext
```

①②③ 吃的是 book-text 真源；④⑤⑥ 在 book-text 上游（整理流水线里），吃的是 cv 产物或分行稿。

### ① book-text：`original_char.py` → lines.md、rich.md

- **`render_lines(char, fig=None)`** → 分行稿（spec 03 §三）。一列一行，`<!-- pN -->` 分页：
  - 行首 `.` 一个 = 列首空一格（挪抬/低格），`^` = 抬头（出框）；
  - 双行夹注 `<右小列|左小列>`，单边夹注 `<x>`，单行小注 `:jz[…]{type=单行}`；
  - 阙文 `□`/`[[]]`，残字 `□{guess=X}`，组字 `:zi[…]`；给了 fig 时图片格 `:tu[说明]{id=…}`、图列 `::tu[…]`；
  - 空列不出行。与 cv `guji_char_cord.char_to_lines_md` 逐字相同。
- **`render_rich(char, punct, entity, fig=None)`** → 阅读稿（spec 03 §四）。
  - 按 break 分段、按 heading 出 `#`/`##`/`###` 标题；
  - 标点按 pos 插在字前/字后，同一字上的先后固定（`《` 在最后、`》` 在最前）；
  - 专名写 `[/王弼/](book-index://Entity/…)`，书名写 `《[論語集註](book-index://Work/…)》`，未链接的写 `/漢唐/`；两个专名紧挨着时（如「北宋孫復」）各写成指令 `[:zm[北宋]](…)`，免得 `/…//…/` 分不清；
  - 夹注写 `<…>`（不分左右）；
  - **注意**：它现在按格位 `anchor` 定位，不按 `u`（guji-format 00 §4.7 说以 u 为准；本次 gen_luatex 按 u、退回 anchor）。
- **驱动**：`gen_original_derived.py <目录> [--check]` 逐章生成；`publish_original_derived.sh <克隆> [源分支] [derived]` 借临时 worktree 把源分支整棵树 + 生成物推到 **`derived` 分支**（main 不存生成物，`index.json` 该章加 `lines_file`、`rich_file`）。标点层旧格式或锚点对不上的册只出 lines。
- **现状**：derived 可以落后 main，线上不读它（docs/ORIGINAL.md §四）。

### ② 网站下载：book-text-util `export.ts` + `guji-md.ts`

- 阅读页「下载本冊」在**浏览器里现生成**，不预生成、不缓存（A33，11-02 定）；读的就是阅读页正在用的同一批 char/punct/entity/fig。
- `renderLines`/`renderRich` 逐行照抄 ①（测试拿真书几页和手编小样本，与 Python 输出逐字节比对；改规则两边一起改）。
- **三种格式**：分行本（lines）、标点本（rich，只留书名号）、专名本（rich，带或不带 `book-index://` 链接）。没有标点层不出后两种。
- **三种字形**：原书、通行繁体（异体归一）、简体（异体归一 + OpenCC t2cn，全站口径 `lib/to-simplified-core.mjs`）。
- 文件头写 YAML front matter（guji-markdown 0.4）：书名、册、格式、字形、各层版本号。
- 网站一侧只接取数（`kaiyuanguji-web nextjs/src/lib/export/download.ts`，另插入缺页说明 `insertGapNotes`）。

### ③ 本次新增：`gen_luatex.py` → luatex-cn .tex（2026-12-06 起迁到 book-text-util `python/`，`python -m book_text_util luatex gen`）

见 `2026-12-book-text生成luatex-cn.md`（文档二）。一句话：digital 版逐列复刻原书（`ltc-guji-digital`），full 版按段语义排版（`ltc-guji`），都保留小注、标点、专名号、书名号、抬头。

### ④ guji-manager：cv 产物 → guji-format（book-text 的上游）

- `output/guji_format_export.py`（命令 `guji output export format <册>`）：一章出 `NN.lines.md`、`pages.json`（版框/列/字格坐标 + 锚点）、`proof.json`、`norm.json`、`zi.json`；`--format char-cord` 出 book-text 新形态 char/cord/norm；给了 `--punct/--entity` 就按锚点重挂一并写出。
- `formats/guji_char_cord.py`：`from_pages_json` → char/cord/norm，`char_to_lines_md` → 分行稿，`check` 核两者。
- cv `scripts/zhengli/zl.py` 的 `st_export` 就是调这一步。

### ⑤ guji-manager：分行稿 → 标点、专名（LLM）

- `render/siku_extract.py`（CLI cv `scripts/siku_volume_extract.py run --vol N --lines-md …`）：lines.md → 字流＋格位 → `reflow` 分段 → LLM 一问两答（标点 + 专名 `{人:…}{地:…}`《》）→ 只插标点不改字、对齐回格位 → `punct.json`、`entity.json`、`rich.md`、新实体候选。另有交 Gemini 的切份/收回路子。
- `render/punct_extract.py`、`punct_llm.py`、`entity_extract.py`：单层的抽取与对齐。

### ⑥ guji-manager：分行稿 → 阅读文本、维基文库

- `render/reflow_text.py`（`guji output export reflow <md>`）：只吃分行 md，按「列没排满 = 段尾」分段（排满的占位数从整册直方图自动找）。
- `render/reading_layout.py`：旧版分段，要回查 Step3/Step7 产物判排满（书整完产物就删，所以有了上面的 reflow）。
- `render/wikisource.py`（`guji output export wikisource`）：一列一行照刻本，`<poem>` 包页，版心与空列出空行。
- `render/guji_markdown.py`（`guji output export md`）：Step3/Step7 产物 → 逐列 guji-markdown（最上游的分行稿）。

## 三、各格式能保留什么

| 信息 | lines.md | rich.md | 网站下载 | 维基文库 | **luatex .tex（新）** |
|---|---|---|---|---|---|
| 原书分页、分列 | ✓ | 只有页注释 | 分行本 ✓ | ✓ | digital ✓（逐格）；full 重新分页 |
| 抬头、低格 | `^` `.` | ✗ | 分行本 ✓ | 行首空格 | ✓（`\缩进` / `\抬头`） |
| 夹注左右小列 | ✓ | 合成一条 | 分行本 ✓ | ✓ | digital 左右分开；full 合成交给引擎重排 |
| 单行小注 | ✓ | ✓ | ✓ | ✓ | ✓ |
| 标点 | ✗ | ✓ | 标点本 ✓ | ✗ | full 全出；digital 只出句读（不占格） |
| 分段、标题层级 | ✗ | ✓ | ✓ | ✗ | full ✓（段落环境、版心卷名） |
| 专名（人地官朝） | ✗ | 链接 | 专名本 ✓ | ✗ | ✓ 专名号（直线） |
| 书名 | ✗ | 《》+链接 | ✓ | ✗ | ✓ 书名号（波浪线），可选保留《》 |
| 阙文、残字、组字、图片格 | ✓ | ✓ | ✓ | ✓ | □ / 推测字 / 近似字 / □ |
| 字形转换（通行繁体、简体） | ✗ | ✗ | ✓ | ✗ | 未做 |

## 四、要留意的几处不一致

1. **定位口径**：rich.md（①②）按格位 `anchor` 定位，guji-format 说以 `u` 为准；gen_luatex 用 u、退回 anchor。两者现在结果相同，等 anchor 和 u 分开时会出差异。
2. **书名号两处都有**：punct 层的《》和 entity 的 work 类型重复记了一次书名；第 26 册起 punct 不再出《》。排版时要选一个（gen_luatex 缺省：有 work 实体就画波浪线、去掉《》；没有实体的《易》保留括号）。
3. **derived 分支落后 main**，线上不读它；要拿最新 lines/rich 就在本地跑 `gen_original_derived.py`，或用网站下载。
4. **最后一环原先没有方案**：cv `doc/design/流程与模块.md` 写着「高精度 TeX（luatex-cn 的输入）没有方案」，guji-page v0.2 §10.3 也只给了映射。本次 ③ 补上第一版。
