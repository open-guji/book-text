# Kanripo KR6（佛藏）入库说明（2026-12-11 起）

- 来源：github.com/kanripo/KR6xxxx（CBETA 转写，CC BY-NC-SA 4.0）；目录 KR-Catalog 共 4,850 部，其中 677 部（KR6t 日本撰述 442、KR6v 新编 101 等）无公开仓库、无正文，不收。
- 原始数据（先存原始再解析）：`/mnt/project-files/kanripo-kr6/raw/kr6-raw.tar.xz`（4,173 仓的 txt＋Readme，去 .git）与 `commits.json`（各仓 HEAD）。
- 转换：`scripts/book-text/kr6_convert.py`（一列一行；`¶` 列尾；叶码 `<pb:…>` 记入 pages.tsv；`[A*B]` 等组字式→`:zi[IDS]`，无 IDS 的写成 `:zi[原文]`；`(…)` 夹注→`<…>` 按行配平；`<img:>`→□；org `*` 记号去掉）。口径以已入库的 223 部 Kanripo 佛典为准反推校准，段落内空行的细节不完全一致。
- 入库：`scripts/book-text/kr6_ingest.py --repos <克隆目录> --root . --map <KR→work_id> --commits commits.json`，经 `add_text.py` 加版本；manifest 版本补 `edition_label`（大正新脩大藏經本等）与 `script: hant`。
- 第一批映射：`Kanripo-KR6入库映射-第一批-20261211.tsv`（book-index 已挂 Kanripo 链接 615 部＋题名与译者唯一对上现有 Work 的部分）。
- 源仓缺卷的（约 70 部）只收仓内现有卷，edition_note 写明缺哪几卷。
