# scripts/

> 2026-10-15 起（GUJI-361）overview 拆空，原在 overview 的脚本全部迁入本目录；**本仓是唯一一份**，不再有"两份同改"和 drift 检查（已删 `check_drift.py`、`overview-copies.sha256` 与 CI 的 drift 步骤）。

| 目录／文件 | 用途 |
|---|---|
| `validate_text_format.py`、`format_baseline.json` | 格式校验器，CI V2：`python3 scripts/validate_text_format.py . --strict --baseline scripts/format_baseline.json` |
| `local_check.py` | **提交前本地检查**：只查改动条目的 V2，加 V1／V3 与索引一致，几秒；`--all` 全仓。PR 不再跑云端 CI，用它代替 |
| `check_punct_coverage.py` | 整段漏标检查：有标点的册里连续 120 字以上没有标点就失败，整段没有专名只提示；`local_check.py` 会自动跑，`--all` 查全仓 |
| `validate-collated.py` | 整理本校验（manifest／index.json／磁盘章文件一一对应），CI V1 |
| `check_license.py` | 授权串校验，CI V3 |
| `original_version.py` | `original` 三线版本号规则（F-OV-01～04） |
| `zi_convert.py` | 组字候选转正字 |
| `annotation_check.py` | **叠格与标注层的校验函数**（纯函数，由 `validate_text_format.py` 调）：F-OV-20 叠格后缀 `.n`（从 .1 起连续、至少两项、相邻、不与无后缀并存；cord 里各有一框、自上而下互不重叠；schema 写 char v0.8／cord v0.4）；F-OV-21 标注层 `NNN.annotation.json`（登记表、u 在 char 里且 anchor 同格、text 等于 char 拼接、同 type＋kind 不重叠、stroke_count 解成 1–60）；F-OV-21s 圈框了多个格号只警告。规范见 guji-format 02 §二、11。测试 `tests/test_annotation_check.py` |
| `table_check.py` | **表格的公用库**（纯函数，guji-format 12）：F-OV-22 校验（短行与块、整表接法、单元格框、制表符对格内空行）；印本位置换整表、换现代行列的参考实现抄自 guji-format `scripts/check-tables.py`，改规则先改那边 |
| `cell_uid.py` | **字格永久编号 u 公用库**（所有按格干活的脚本都用它，别自己写）：查 u、按 u 重挂（`relink`）、改字发号与作废、F-OV-18 检查；`hydrate`（内存里现算字下标）＋`seal`（写盘前按 u 收口、删下标、定不了格拒写）。改字用 `book-text/char_edits.py uid`，key 与 u 不一致用 `book-text/remap_anchors.py --by-u`；新书的 u 由 guji-manager 导出时按身份账写入，不在本仓补（存量迁移 2026-11-24 已全库完成，`u_migrate.py` 已删）。用法见 guji-format 00 §4.7 |
| `book-text/` | 原 overview 根 `scripts/book-text/`：`bump_original.py`（升版本，打印版本记录行写进提交信息）、`build_texts_index.py`（重建 `index/texts`）、`add_text.py`（入库）、`entity_*.py`、`punct_compare.py`、`auto_remap.py`（新文本进来后一键对齐标点、实体：分档、修标题符位置、升版、出复核单；**已上 u 的册（2026-11-24 起全库）改字后按 u 重挂：`char_edits.py uid` 或 `remap_anchors.py --by-u`**；没上 u 的旧册格号变了才带 `--cell-map`，不带表会按文字猜对齐、切坏专名）、`punct_redo.py`（文本改字后只重标受影响的句子：plan 出工作稿，apply 写回 punct／entity）等。生成 luatex-cn .tex 的排版脚本 2026-12-06 起迁到 open-guji/book-text-util `python/`（`python -m book_text_util luatex …`），设计见 `docs/design/2026-12-book-text生成luatex-cn.md` |
| `entity/` | 原 `古籍文本/scripts/t_entity_*.py`（含测试）：专名候选、复合、拆分、命中统计 |
| `tools/` | 一次性／维护脚本：`table_convert.py`、`verify_md.py`、`recut_songshi_md.py`、`fill_missing_keys.py`、`fix_level_d59f2hr9pypt.py`、`tilda_missed_names.py` |
| `muse_qc/` | muse 质检驱动、提示词、schema。**jsonl 结果没有迁**（约 10.9M）：在 overview 提交 `af1f3f6f3` 的 `项目进展/古籍文本/scripts/muse_qc/*.jsonl` 可取 |
| `layered_lm/` | **分层语料模型**：给形近字待审格出上下文把握、建议和别书用例，只作第二证据与待审排序；用法与实测见其 README |
| `progress/` | `push_punct_progress.py`：把各册标点／专名版本与统计写进中心库 `progress.volume`（A33，后台「文本整理」用）；默认只打印，`--apply` 才写，各册合入 main 后再跑一次 |
| `tests/` | CI 的 pytest 目录；`book-text/tests/`、`entity/test_*.py` 为随脚本迁入的测试，暂未接入 CI |

脚本里原来写死的 `/home/user/overview/...` 路径已改为相对本文件目录；个别脚本仍读 overview 里的数据文件路径参数，使用时按需传参。
