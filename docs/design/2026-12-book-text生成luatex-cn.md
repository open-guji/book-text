# book-text → luatex-cn .tex：设计与原型（2026-12-04）

> GM5 排版研究 · 文档二。目标：从 book-text 一册的完整信息（char ＋ punct ＋ entity）直接生成 luatex-cn 能编译的 .tex，**先出 digital（分行、逐列复刻原书），再出 full（分段、语义排版）**，尽量保留小注、标点、专名号、书名号、抬头。
> **代码位置（2026-12-06 起）**：open-guji/book-text-util 的 `python/`（包 `book_text_util`，按模块拆成 data／glyph／luatex，测试、例子都在那里；结构见该目录 README）。本文里的 `gen_luatex.py --x`、`check_luatex.py` 依次对应 `python -m book_text_util luatex gen --x`、`… luatex check`，核对 `--verify` 改为子命令 `luatex verify`。原型 `scripts/book-text/gen_luatex.py` 已删。
>
> **标点（2026-12-06 Sheldon 定）**：古籍标点不占格。full 版缺省改句读模式（只出 。，、；：？！ 画在字旁）；原来的标点各占一格改为 `--punct-style occupy`。样张用四库总目（`96mid1ogzk`，殿本，半叶 9 列 × 21 字）。

## 一、结论

1. **digital 版已经能逐格复刻原书**。第 02 册（186 半叶）30478/30478 格、第 05 册（含图片格、无法识别字）28915/28915 格全部落在 char 记的同一页、同一列、同一格、同一小列上；第 01 册 24344/24374（99.88%），差的 30 格全是一个扩展 H 区字「𲄳」字体里没有、被当成两格引起的串位（见 §六·2）。
2. **full 版能编译、字一个不少**。01/02/05 三册各 218～222 页，零错误零警告；把版面导出的字与 char 逐字比对，三册一个不少，多出的只是标点（标点在 full 版占格）。
3. **luatex-cn 数字化模式顺手修了 3 个排版 bug**（第一行写满一列多出空列、`\换半页` 后多一列、列首缩进双列后正文压字），已开 [luatex-cn PR #253](https://github.com/open-guji/luatex-cn/pull/253)。不修这 3 个，digital 版会多出空列、正文压在夹注上，逐格核对对不上。
4. 编译很快：一册 186 半叶约 6～7 秒，卷一 36 半叶约 3 秒。

## 二、两种版本的取舍

| | digital（分行版） | full（分段版） |
|---|---|---|
| 文档类 | `ltc-guji-digital` | `ltc-guji` |
| 一行源码 | = 原书一列（obeylines） | = 一个自然段 |
| 分页 | 一张书影 = 一个半叶，`\换半页`，页码与书影一一对应 | 引擎自己分页（标点占格，会重新分页） |
| 用途 | 复刻、对照书影、校对版面、做「原书影印式」的电子版 | 阅读、出版、改版式（换模板、字号、行数） |
| 夹注 | 左右小列分开写，照原书断行 | 同一段里相邻的夹注合成一条 `\夹注{}`，引擎重新分左右 |
| 标点 | 只出句读（。，、；：？！），句读模式画在字右下，**不占格**，所以不破坏原书格位 | 全出（缺省「正常标点」占格；`--judou` 改句读模式） |
| 专名号、书名号 | 出，跨列的专名每列各包一段 | 出，跨列不断开 |

先做 digital 的理由：它的每个字的位置都能拿 char 的格位核对，**能证明生成器没丢字、没错位**；full 在它的基础上只改「怎么接起来」，字与标点、专名的挂法共用同一套代码。

## 三、映射表：book-text 的信息 → luatex-cn 命令

### 3.1 字层（char）

| char | digital | full |
|---|---|---|
| 一列（`columns[]`） | 一行源码；每半叶补足 9 列，没字的列、空列、图列写 `\空格{}` 占一列 | 按读序接进当前段 |
| 列首格号 `g`（第 1 格起，抬头为负格，没有第 0 格） | `\缩进[g-1]`；抬头负格 → `\缩进[负数]` | 段的 `indent` = 续列首格的众数 −1；`first-indent` = 段首列；段内某列比本段高 → `\抬头[−(g−1)]`（luatex-cn：`\抬头[N]` 把这一列的缩进设成 −N，N=0 即平抬） |
| 列中跳格（挪抬、空格） | 按格号差补 `\空格{}` | `\空抬{}`（列首的空格已由缩进表示） |
| 双行夹注（格位后缀 `a`右／`b`左） | `\双列{\右小列{…}\左小列{…}}`，小列内也按格号补 `\空格{}` | 同段相邻的合成一条 `\夹注{右…左…}` |
| 单行小注（`solo` 道） | `\单行夹注{…}` | `\单行夹注{…}` |
| 阙文 `lacuna`、无法识别 `unk`、图片格 `fig` | `\缺字{}`（□） | 同左 |
| 残字 `guess_c`、组字 `zi` | 出推测字、近似字 | 同左 |
| 版心列 | 不出（模板自己画版心） | 不出 |

### 3.2 标点层（punct）

| punct | digital | full |
|---|---|---|
| `point`，pos after/before | 只出句读（。，、；：？！），挂在字后；其余（「」《》等）不出 | 全出，按 pos 放字前/字后，同一字上的先后同 rich.md（`《` 在最后，`》` 在最前） |
| `break`（分段） | 不用（分列照原书） | 段落边界：`\begin{段落}[indent=…, first-indent=…] … \end{段落}` |
| `heading`（标题） | 不用 | 一级标题（卷）另出 `\章节标记{卷名}`，版心随之换卷名；各级标题本身按其缩进出成单独一段 |

### 3.3 专名层（entity）

| entity type | 命令 | 说明 |
|---|---|---|
| `work`（书名） | `\书名号{…}`（波浪线） | `--book-marks wavy`（缺省）时去掉与它同起止的《》；`brackets` 只出《》；`both` 都出。没有实体的《易》保留括号 |
| people / place / office / dynasty / reign / other | `\专名号{…}`（直线） | luatex-cn 没有地名双线，暂时全用直线（见 §六·1） |

专名首字前、末字后的标点留在命令外；相邻两个专名（「北宋孫復」）各包一个。

### 3.4 定位

标点按 `u` 挂格、专名按 `u_start`/`u_end`，没有 u 的旧数据退回格位 `anchor`。与 guji-format 00 §4.7「以 u 为准」一致（rich.md 现在仍按 anchor，见 `2026-12-从book-text导出各种格式.md` §四）。

### 3.5 文件头

前面是 `% key: value` 注释：书名、章题、book_id、册、三条版本线、页范围、许可、列数字数——拿到 .tex 就知道它出自哪一版数据。然后：

```tex
\documentclass[四库全书彩色]{ltc-guji-digital}   % full 用 ltc-guji
\contentSetup{n-column=9, n-char-per-col=21}
\设置字体族{TW-Kai, Jigmo, Jigmo2}                % 回退链：楷体 → Jigmo 补扩展区
\句读模式                                         % full 缺省 \正常标点模式
\title{欽定四庫全書總目}
\chapter{經部總敘·易類一至三}
\begin{document}
\begin{正文}
```

## 四、样张（卷一）

digital：

```tex
% p2
\缩进[2]洛閩繼起，道學大昌，擺落\专名号{漢唐}，獨研義理，凡經師
\缩进[2]也悍，\双列{\右小列{如\专名号{王柏}、\专名号{吳澄}攻駁經}\左小列{文，動輒刪改之類，}}學脈旁分，攀緣日衆，驅
\缩进[2]遷。及其𡚁也黨，\双列{\右小列{如\书名号{論語集註}誤引\专名号{包咸}夏瑚商璉}\左小列{之說，\专名号{張存中}\书名号{四書通證}卽闕此一}}
```

full：

```tex
\begin{段落}[indent=2]
經禀聖裁，埀型萬世，……及其𡚁也悍，\夹注{如\专名号{王柏}、\专名号{吳澄}攻駁經文，動輒刪改之類，}學脈旁分，……
自\专名号{明}\专名号{正德}\专名号{嘉靖}以後，……於是博雅之儒，引古義以抵其隙。\抬头[-1]國初諸家，其學徴實不誣；……%
\end{段落}
```

样张（卷一两版的 .tex、.pdf，书影与两版第 5 页的对照图）不入库，在 GM5 项目文件 `gm5-typesetting/samples/`；用下面「怎么跑」随时可重出。

## 五、怎么验证

- **digital 逐格核对**：编译时加 `ENABLE_EXPORT=1`，luatex-cn 写出 `*-layout.json`（每页每列每个字的行号、夹注小列）。`gen_luatex.py … --verify x-layout.json` 把它和 char 的格位逐格比：半叶号、列号、格号、小列都要相同。跨页对开时，第 1～9 列是右半叶，第 10 列是版心，第 11～19 列是左半叶。
- **full 逐字核对**：同样导出 layout，把版面上的字（去掉标点）和 char 的字做多重集比对：一个不能少，多出的只能是标点。
- **单测**：自造一页（卷题、低两格带夹注与人名的正文列、续列、提一格抬头列），查两版的关键命令。

| 册 | digital 格位核对 | full 页数 | full 字数核对 |
|---|---|---|---|
| 01（186 半叶） | 24344 / 24374（99.88%，§六·2） | 220 | 不少；多出标点 |
| 02（186 半叶） | 30478 / 30478 | 222 | 不少；多出标点 |
| 05（186 半叶，含图片格） | 28915 / 28915 | 218 | 不少；多出标点 |
| 02 卷一（36 半叶） | 5790 / 5790 | 42 | 不少；多出标点 |

**附带的好处**：digital 核对对 char 本身也是一道检查——char 里格位跳号、列超出版框、夹注左右不齐，编译后都会对不上。可以考虑放进 book-text 的每夜检查。

## 六、缺口与要定的事

1. **地名双线**（2026-12-06 已做）：luatex-cn #262 加了双直线 `\地名号`（`\线标[类型=double]`）。生成器 `--place-marks double` 时 entity 的 place 出 `\地名号`，缺省仍与人名同画单线。
2. **扩展 H 区字缺字体**（2026-12-06 已做）：第 01 册「𲄳」（U+32133）要 Jigmo3。luatex-cn #261 把 Jigmo3 加进字体清单和 `Jigmo` 别名（可选成员，缺了只警告），`\设置字体族{TW-Kai, Jigmo, Jigmo2}` 这种列表里的别名也展开。01 册逐格 24344 → 24371/24374，剩下 3 格是第 100 页名单那面有第 10 列（数据超出 9 列版框）。
3. **书名、版式参数**（2026-12-06 已做）：书名从 book-index 取（`--book-index`，缺省环境变量 `BOOK_INDEX` 或本仓旁边的 book-index 克隆）；半叶列数取各页最大列号的众数，每列字数取各列末格格号的众数；一张扫描图是整个对开叶（列数为奇数且 ≥15，如北行日錄 19 = 9＋版心＋9）就拆成两个半叶、跳过版心列。`--title`、`--n-column`、`--n-char`、`--spread`、`--template` 仍可手给。
4. **版心**（2026-12-06）：两版都在一级标题（带 label 的卷题）处出 `\章节标记{卷名}`，版心中部换成卷名、叶码从一重新起算。四库总目各卷都从奇数扫描页（右半叶）起，所以 digital 的叶码与原书版心叶码一致（05 册卷九首叶核对过）。要 luatex-cn #260（修了「换篇后叶码重起、篇名不换」）。char 的 `label`（原书叶码）四库总目没有填；哪本书有了，再照 label 出叶码（luatex-cn 现在只有全文档一个的 `\版心页码`，逐页要先给 luatex-cn 加命令）。
5. **full 的标题层级**（2026-12-06 已做）：一级标题出 `\章节标记{}` 换版心卷名；二级标题出 `\section{}`，三级出 `\subsection{}`（含书名＋夹注，四库总目卷一一～八页编译核对通过），字号缩进用 `\sectionSetup` 调；`--heading-style paragraph` 退回独立段。
6. **还没用上的层**：norm（规范字，四库现在是空表）、字形转换（通行繁体、简体，网站下载已有）、图片格的图（`--figures` 时接同章 `fig.json`，出 `\行内图{图文件}`，占一格、随列走，正文、夹注都行；要 luatex-cn #257。缺省仍出 □，免得旧版 luatex-cn 编译不过。05 册 digital 逐格核对 28914/28914，图片格不计）、残字的标记（现在直接出推测字，不提示）。
7. **全书规模**（2026-12-06 已做）：`--chapter` 收 `01,03`、`01-05`、`all`，多章拼成一份（digital 各章从新半叶起）；full 加 `--toc` 在正文前出目录（一、二级标题，`toc:false` 的不收；luatex-cn 还没有目录命令，只列名目不带页码）。
8. **字形**（2026-12-06 已做）：`--script norm` 照 norm.json 异体归一（通行繁体），`--script simp` 再 OpenCC t2s（简体，按列整串转，字数不变才逐格对回，否则逐字转，格位不动）；书名、卷名一起转。现有各书 norm 都是空表，通行繁体暂时等于原书。

## 七、下一步建议

1. 定 §六·1（地名要不要双线）和 §六·2（缺字体的字怎么出）。
2. 合并 luatex-cn #253 后发一个补丁版本，book-text 端写明最低 luatex-cn 版本。
3. 把 `gen_luatex.py` 接到出版链：guji-manager `guji output export tex`，或网站「下载本册」加 .tex／.pdf。
4. digital 逐格核对做成 book-text 的定期检查（每次 char 升版都编译一遍核对）。
5. 换一本非四库版式的书（每列字数不同、白口、有界栏差异）试模板映射。

## 八、2026-12-06 续：更多书、全书核对、luatex-cn 修的 bug

**luatex-cn 这一轮的 PR**（都已合或待合）：#257 `\行内图`；#260 换篇后版心篇名不换；#261 Jigmo3、列表里的别名展开；#262 `\地名号`；#264 `\抬头[-1]` 拼出 Lua 注释 `--1`；#265 digital 里 `\换半页` 后首列只有一个抬头字（`\缩进[-1]聖`）时，该列行末被吞、下一列并进来（不带 `-halt-on-error` 时照样出 PDF、只是那列位置错，以前的「零错误」其实漏看了这条；full 版段内比本段低的列都会出 `\抬头[-N]`，每册都有）。

**换书试映射**（各取第一章，`--place-marks double`，luatex-cn 上述 PR 合在一起）：

| 书 | 版式（自动量） | digital 逐格 | full |
|---|---|---|---|
| 欽定全唐文 `995ejelvk0` 001 | 9×20 | 23589/23589 | 编译过 |
| 史記 `988g3f0wsu` 01 | 8×21 | 11770/11770 | 编译过 |
| 朱楓林集 `98y6h42f41` | 9×20 | 13636/13636 | 逐字 13636，缺 0 |
| 北行日錄 `988g7gsqhd` | 对开 19 列 → 9×21 | 18281/18282 | 逐字 18282，缺 0 |
| 脈經 `99k3i35yww` | 12×20 | 11356/11370 | 编译过 |

北行日錄差的 1 格：char 是兼容区「著」U+FA5F，排出来是 U+8457（字体把兼容字映到统一字，full 的逐字核对按 NFC 比所以不算差）。脈經差的 14 格在第 30 页第 7 列：夹注 `9b` 与正文 `9` 同格、`17b` 与 `17` 同格，是 char 本身的格位冲突，digital 核对正好把它挑出来。

**全书核对**：`scripts/book-text/check_luatex.py <版本目录>` 一条命令逐章生成 digital、full，编译，核对，出 Markdown 表（`--json` 另存）。

**《四库全书总目》全书 99 章**（`--figures --place-marks double`，`-halt-on-error`）：

- full：99 章全部编译通过，逐字核对 2,608,798 字，缺 0、多出非标点 0。
- digital：97 章逐格全对；共 2,608,798 格对上 2,608,699 格。两处差异：
  - 卷一百六（49 章）第 161 叶差 96 格：luatex-cn 的 bug，见 #265，修后该叶对上。
  - 卷首（01 章）第 100 叶差 3 格：char 在这一半叶标了第 10 列（版式 9 列），是数据问题。生成器现在会报「版式溢出」（核对表也带上）；6 部有 char 的书只查出这一处。
- 另：职名表一类两截排的页，正文格号可到 30 以上（大于每列 21 格），版面照样放得下，核对也全对，不算溢出。


## 附：怎么跑

```bash
export PYTHONPATH=<book-text-util>/python/src      # 或 pip install -e <book-text-util>/python
S=Book/g/z/k/96mid1ogzk/default
# 生成
python3 -m book_text_util luatex gen $S --chapter 02 --mode digital --pages 1-36 -o j1d.tex
python3 -m book_text_util luatex gen $S --chapter 02 --mode full    --pages 1-36 -o j1f.tex
# 编译（TeX Live 2026 + luatex-cn；字体经 OSFONTDIR 指到 luatex-cn 的 test/fonts）
OSFONTDIR=<luatex-cn>/test/fonts ENABLE_EXPORT=1 lualatex -halt-on-error j1d.tex
# digital 逐格核对（full 同样，做逐字核对）
python3 -m book_text_util luatex verify $S --chapter 02 --mode digital --pages 1-36 j1d-layout.json
# 全书一键：生成、编译、核对两版
python3 -m book_text_util luatex check $S --figures --place-marks double --fonts-dir <luatex-cn>/test/fonts --json report.json
# 简体全书一册、带目录
python3 -m book_text_util luatex gen $S --chapter all --mode full --toc --script simp -o all.tex
```

云端装环境的做法：TeX Live 2026 `scheme-basic` 加 luatex-cn 依赖包，luatex-cn 源码目录软链到 `$TEXMFHOME/tex/latex/luatex-cn`，`sh scripts/download_test_fonts.sh` 下字体。
