#!/usr/bin/env python3
"""单篇单文件条目校验（2026-12-11 用户定）：Work/<c1>/<c2>/<c3>/<id>/default.md，无 manifest／index.json。

用法：validate_single_file.py <仓根> [--path 条目目录…]   不给 --path 则查全仓同类条目。退出码 0=全过。
规则：S-01 YAML 头含必填键；S-02 work_id 等于目录名且目录分片等于 id 末三位；S-03 license 只许 CC BY-SA 4.0 或「来自网络，版权未知」；
S-04 头后正文非空，且以「## 题名」开头；S-05 目录下只许 default.md。
"""
import argparse, glob, json, os, sys
REQ = ['work_id', 'title', 'source', 'source_name', 'source_url', 'license', 'quality', 'script']
LIC = {'CC BY-SA 4.0', '来自网络，版权未知'}


def check(f):
    d = os.path.dirname(f)
    oid = os.path.basename(d)
    out = []
    parts = d.replace('\\', '/').split('/')
    if parts[-4:-1] != [oid[-3], oid[-2], oid[-1]]:
        out.append('S-02 目录分片与 id 末三位不符')
    others = [x for x in os.listdir(d) if x != 'default.md']
    if others:
        out.append(f'S-05 目录下有多余文件 {others}')
    lines = open(f, encoding='utf-8').read().split('\n')
    if not lines or lines[0].strip() != '---' or '---' not in [x.strip() for x in lines[1:]]:
        return out + ['S-01 缺 YAML 头']
    end = [i for i, x in enumerate(lines[1:], 1) if x.strip() == '---'][0]
    meta = {}
    for x in lines[1:end]:
        k, _, v = x.partition(':')
        v = v.strip()
        try:
            meta[k.strip()] = json.loads(v) if v.startswith('"') else v
        except ValueError:
            out.append(f'S-01 {k} 值不是合法 JSON 字符串')
    for k in REQ:
        if not meta.get(k):
            out.append(f'S-01 缺键 {k}')
    if meta.get('work_id') != oid:
        out.append('S-02 work_id 与目录名不符')
    if meta.get('license') not in LIC:
        out.append(f'S-03 license={meta.get("license")!r} 不在允许集')
    body = '\n'.join(lines[end + 1:]).strip()
    if not body.startswith('## ') or len(body.split('\n', 1)[-1].strip()) == 0:
        out.append('S-04 正文为空或不以「## 题名」开头')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--path', nargs='*')
    a = ap.parse_args()
    if a.path is None:
        fs = [f for f in glob.glob(os.path.join(a.root, 'Work/*/*/*/*/default.md'))
              if not os.path.isfile(os.path.join(os.path.dirname(f), 'manifest.json'))]
    else:
        fs = [os.path.join(p, 'default.md') for p in a.path]
    bad = 0
    for f in sorted(fs):
        for m in check(f):
            bad += 1
            print(f'{os.path.relpath(f, a.root)}: {m}')
    print(f'单篇单文件 {len(fs)} 个，问题 {bad} 处')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
