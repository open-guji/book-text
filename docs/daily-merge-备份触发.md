# daily-merge 备份触发（负责人：GM4，2026-12-22 起）

GitHub 的 schedule 事件不可靠（12-22 前后只在 16:00–23:00Z 触发，11:30Z、13:30Z 两点连漏）。以备份触发为准。

- 负责：GM4 线（每小时 tick 里带这一步，不另开定时）。别家不用再触发。
- 时间：每天 11:50Z、13:35Z 各看一次 book-text 的 Actions。
- 触发前先看：①当天（UTC）该跑的 daily-merge 有没有成功的 run；②有没有 in_progress／queued 的 run（有就不触发）；③`compare/main...dev` 的 ahead_by 是否 >0（=0 不用跑）。
- 触发：`gh api -X POST repos/open-guji/book-text/actions/workflows/daily-merge.yml/dispatches -f ref=dev -f 'inputs[mode]=merge'`。
- 跑失败了不要反复重触发，先查原因（看 run 日志与自动开的 issue「每日合并失败」），报 Book。

## 合并后通知网站增量发布（12-22）

Actions 令牌推 main 不会触发别的 workflow，所以 notify-data-fast（main 有新提交时通知网站 data-fast 增量发布已发布书的章节文本）靠 push 事件触发不了。daily-merge 成功且 main 前进了，作业末尾会自动 `workflow_dispatch` 一次 notify-data-fast；main 没前进（没有新提交）不派。data-fast 只处理「只改章节文本」的情形，新书／删书／manifest 变动一律不动、留给 data.yml 全量，所以不会带出新书或网站代码。手动补派：`gh api -X POST repos/open-guji/book-text/actions/workflows/notify-data-fast.yml/dispatches -f ref=main`。

## 12-24 起现行用法（GM2 改，GM4 审）：四班手动触发，每班带放行的提交
每班（UTC 11:30、13:30、16:30、19:30）GM2 核 dev 头发「放行 <完整提交>」，GM4 手动触发 `daily-merge`，并把该提交填进输入 `pin`（或先 `git push -f origin <sha>:refs/tags/merge-approved`）。命令：`gh api -X POST repos/open-guji/book-text/actions/workflows/daily-merge.yml/dispatches -f ref=dev -f 'inputs[mode]=merge' -f 'inputs[pin]=<完整sha>'`。定时触发没有放行记录时直接退出（不合、不报警）。mode=merge 没有 pin 又没有标签会红并开 issue。钉住的提交之后 dev 再有新提交不受影响，留给下一班，所以合并期间**不需要停推**；停推只用于核头那几分钟（核头与放行一致即可）。
