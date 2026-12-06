# book-text → luatex-cn .tex：设计与原型（2026-12-04）

> GM5 排版研究 · 文档二。目标：从 book-text 一册的完整信息（char ＋ punct ＋ entity）直接生成 luatex-cn 能编译的 .tex，**先出 digital（分行、逐列复刻原书），再出 full（分段、语义排版）**，尽量保留小注、标点、专名号、书名号、抬头。
> 原型：book-text `scripts/book-text/gen_luatex.py`（含单测 `tests/test_gen_luatex.py`）。样张用四库总目（`96mid1ogzk`，殿本，半叶 9 列 × 21 字）。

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

1. **地名双线**：现代古籍整理里地名常用双直线，luatex-cn 只有直线（专名号）和波浪线（书名号）。要不要分？分的话要给 luatex-cn 加一种线型。原型暂时人、地、官、朝一律直线。
2. **扩展 H 区字缺字体**：第 01 册「𲄳」（U+32133）在 TW-Kai、Jigmo、Jigmo2 里都没有（要 Jigmo3），luatex-cn 字体清单还没有 Jigmo3；缺字时字形宽度不对，后面串位。要么 luatex-cn 字体清单加 Jigmo3，要么生成器对没字形的字出 `\缺字`／组字图。
3. **书名、版式参数不在 book-text**：书名在 book-index，半叶列数、每列字数在册配置。原型缺省 9×21 和四库书名，`--title`、`--n-column`、`--n-char` 可改；接入时应从 D1 的册配置取。
4. **版心**：现在版心用模板自动出的书名、卷名、页码，不是原书版心的叶码与篇名。char 里有版心列的话可以照出。
5. **full 的标题层级**（2026-12-06 已做）：一级标题出 `\章节标记{}` 换版心卷名；二级标题出 `\section{}`，三级出 `\subsection{}`（含书名＋夹注，四库总目卷一一～八页编译核对通过），字号缩进用 `\sectionSetup` 调；`--heading-style paragraph` 退回独立段。
6. **还没用上的层**：norm（规范字，四库现在是空表）、字形转换（通行繁体、简体，网站下载已有）、图片格的图（现在出 □。2026-12-06 试过 `\includegraphics` 放进格里：编译不报错，但 luatex-cn 的竖排流程会丢掉非字符节点，PDF 里没有图，该格留空，比 □ 更糟。要接 `fig.json` 得先在 luatex-cn 加行内图命令，占一格、随列走）、残字的标记（现在直接出推测字，不提示）。
7. **全书规模**：现在一次一章（一册）；全书要拼章、出目录。

## 七、下一步建议

1. 定 §六·1（地名要不要双线）和 §六·2（缺字体的字怎么出）。
2. 合并 luatex-cn #253 后发一个补丁版本，book-text 端写明最低 luatex-cn 版本。
3. 把 `gen_luatex.py` 接到出版链：guji-manager `guji output export tex`，或网站「下载本册」加 .tex／.pdf。
4. digital 逐格核对做成 book-text 的定期检查（每次 char 升版都编译一遍核对）。
5. 换一本非四库版式的书（每列字数不同、白口、有界栏差异）试模板映射。

## 附：怎么跑

```bash
# 生成
python3 scripts/book-text/gen_luatex.py Book/g/z/k/96mid1ogzk/default --chapter 02 --mode digital --pages 1-36 -o j1d.tex
python3 scripts/book-text/gen_luatex.py Book/g/z/k/96mid1ogzk/default --chapter 02 --mode full   --pages 1-36 -o j1f.tex
# 编译（TeX Live 2026 + luatex-cn；字体经 OSFONTDIR 指到 luatex-cn 的 test/fonts）
OSFONTDIR=<luatex-cn>/test/fonts ENABLE_EXPORT=1 lualatex -interaction=nonstopmode j1d.tex
# digital 逐格核对
python3 scripts/book-text/gen_luatex.py Book/g/z/k/96mid1ogzk/default --chapter 02 --mode digital --pages 1-36 \
    -o j1d-verify.json --verify j1d-layout.json
```

云端装环境的做法：TeX Live 2026 `scheme-basic` 加 luatex-cn 依赖包，luatex-cn 源码目录软链到 `$TEXMFHOME/tex/latex/luatex-cn`，`sh scripts/download_test_fonts.sh` 下字体。
