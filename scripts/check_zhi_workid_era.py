"""檢查志書整理本（藝文志／經籍志／解題等）節的 work_ids 是否指向「成書晚於該志」的作品。

背景（2026-12-29，GUJI-909）：整理本按題名把節繫到 Work，同題異書就會掛錯——
如《崇文總目》「周易十卷。王弼註」曾繫到江戶山井鼎輯本《周易》。回填腳本
(backfill_indexed_by.py / reproject_indexed_by.py) 以整理本為真源，整理本錯則索引側
被補回。故在整理本一側把關：作品 period 晚於志書成書期者，必為同題異書。

只查「有可靠作者（authors[].dynasty 非空）」之作品，無作者者不判（斷代可能不準）。
用法：python3 scripts/check_zhi_workid_era.py --text . --meta ../book-index [--fix]
退出碼：有違例且未 --fix 為 1。
"""
import argparse, glob, json, os, sys

ORDER = ['pre-qin', 'qin-han', 'three-kingdoms', 'jin', 'nanbeichao', 'sui-tang',
         'five-dynasties', 'song', 'liao-jin-yuan', 'ming', 'qing']
O = {k: i for i, k in enumerate(ORDER)}
ERA = {'d59f23o7ygw2': 'qin-han', 'd59f28nmafwh': 'sui-tang', 'd59f2gcburcx': 'sui-tang',
       'd59f2hl0cmio': 'sui-tang', 'd59f2hqc0c1t': 'song', 'd59gc4hif56o': 'song',
       'd59f2htm01du': 'song', 'd59f2hpm3myp': 'song', 'd59f2gdp696q': 'liao-jin-yuan',
       'd59f2nl40936': 'ming'}  # 漢志 隋志 舊唐志 新唐志 崇文 通志略 直齋 郡齋 宋志 國史經籍志

ap = argparse.ArgumentParser()
ap.add_argument('--text', default='.')
ap.add_argument('--meta', required=True, help='book-index 根目錄')
ap.add_argument('--fix', action='store_true', help='把違例 work_id 自節中移除（節仍保留 work_ids 鍵）')
a = ap.parse_args()

info = {}
for p in glob.glob(os.path.join(a.meta, 'Work', '*', '*', '*', '*.json')):
    i = os.path.basename(p).split('-')[0]
    try:
        d = json.load(open(p, encoding='utf8'))
    except Exception:
        continue
    info[i] = (d.get('period'), any(x.get('dynasty') for x in d.get('authors', [])))

bad = 0
for sid, era in ERA.items():
    for f in glob.glob(os.path.join(a.text, 'Work', '*', '*', '*', sid, 'default', '*.json')):
        raw = open(f, encoding='utf8').read()
        d = json.loads(raw)
        ch = False
        for s in d.get('sections', []):
            ids = s.get('work_ids') or []
            for w in list(ids):
                per, has_au = info.get(w, (None, False))
                if per in O and has_au and O[per] > O[era]:
                    bad += 1
                    print(f'{sid} {os.path.basename(f)} 《{s.get("title")}》 -> {w} period={per} 晚於志書({era})')
                    if a.fix:
                        ids.remove(w)
                        ch = True
        if ch:
            open(f, 'w', encoding='utf8').write(json.dumps(d, ensure_ascii=False, indent=2) + ('\n' if raw.endswith('\n') else ''))
print(f'違例 {bad} 處')
sys.exit(1 if bad and not a.fix else 0)
