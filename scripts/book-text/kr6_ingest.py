#!/usr/bin/env python3
"""Kanripo KR6（佛藏，CBETA 转写）→ book-text 条目。
用法：kr6_ingest.py --repos <KR6 克隆目录> --root <book-text> --map <map.json: {KR号: work_id}> [--only KR6xxxx ...] [--dry-run]
"""
import argparse,json,os,re,shutil,subprocess,sys,tempfile
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from kr6_convert import conv_juan
EDLABEL={'T':'大正新脩大藏經','X':'卍續藏經','J':'嘉興藏','W':'藏外佛教文獻','F':'房山石經','L':'乾隆大藏經','P':'永樂北藏','C':'中華大藏經','K':'高麗大藏經','G':'佛教大藏經','A':'趙城金藏','U':'洪武南藏','S':'宋藏遺珍','M':'卍正藏','B':'大藏經補編','D':'國家圖書館善本佛典','H':'正史佛教資料類編','I':'北朝佛教石刻拓片'}
def work_dir(root,wid):
    return os.path.join(root,'Work',wid[-3],wid[-2],wid[-1],wid)
def props(path):
    d={}
    for l in open(path,encoding='utf-8'):
        m=re.match(r'#\+PROPERTY: (\w+) ?(.*)',l.rstrip('\n'))
        if m: d.setdefault(m.group(1),m.group(2).strip())
        if not l.startswith('#') : break
    return d
def build(kr,repo,commit,tmp):
    fs=sorted(f for f in os.listdir(repo) if re.match(r'%s_\d+\.txt$'%kr,f))
    if not fs: return None
    p1=props(os.path.join(repo,fs[0]))
    title=None
    for l in open(os.path.join(repo,'Readme.org'),encoding='utf-8'):
        m=re.match(r'#\+TITLE: (.*)',l)
        if m: title=m.group(1).strip(); break
    base=p1.get('BASEEDITION','')
    chapters=[];pbrows=[];tot={}
    catalog=None; missing=[]
    nums=[int(re.search(r'_(\d+)\.txt',f).group(1)) for f in fs]
    for i,(f,jn) in enumerate(zip(fs,nums),1):
        lines,pbs,st,_=conv_juan(os.path.join(repo,f))
        # 记下目录行（No. ...），不入正文
        raw=open(os.path.join(repo,f),encoding='utf-8').read()
        if catalog is None:
            m=re.search(r'^(No\. [^\n¶]*)¶',raw,re.M)
            if m: catalog=m.group(1)
        lead=0
        while lines and lines[0]=='': lines.pop(0); lead+=1
        while lines and lines[-1]=='': lines.pop()
        fn='%03d'%i
        body='## 卷%d\n\n'%jn+'\n'.join(lines)+'\n'
        # pb → pages.tsv 行号（相对 md 文件：前 2 行标题＋空行）
        for li,pb in pbs:
            pbrows.append((fn+'.md',max(li-lead,0)+3,pb))
        open(os.path.join(tmp,fn+'.md'),'w',encoding='utf-8').write(body)
        chapters.append({'n':i,'file':fn,'title':'卷%d'%jn,'has_json':False,'md_len':len(body)})
        for k,v in st.items(): tot[k]=tot.get(k,0)+v
    gap = nums!=list(range(1,len(nums)+1))
    if gap:
        have=set(nums); mx=max(nums); missing=[n for n in range(1,mx+1) if n not in have]
    if pbrows:
        open(os.path.join(tmp,'pages.tsv'),'w',encoding='utf-8').write('file\tline_no\tpb\n'+''.join('%s\t%d\t%s\n'%r for r in pbrows))
    allt=''.join(open(os.path.join(tmp,c['file']+'.md'),encoding='utf-8').read() for c in chapters)
    notes=['底本 %s（CBETA 转写）'%EDLABEL.get(base,base)+('（Kanripo 仓 %s）'%base if False else ''),
      '含 CBETA 新式标点，照原样保留；按 Kanripo 的 ¶ 还原底本的列（一行＝一列），CBETA 在列中插的分段已接回（%d 处）'%tot.get('rejoin',0),
      '遇叶码或档尾时列未收尾、按缺 ¶ 收尾 %d 处'%(tot.get('pbflush',0)+tot.get('endflush',0))]
    notes.append('CBETA 组字式转 :zi[IDS] %d 处、无对应 IDS 的写成 :zi[…] 文字形式 %d 处'%(tot.get('zi_ids',0),tot.get('zi_txt',0)))
    if tot.get('img'): notes.append('图位 <img:> 记 □ %d 处'%tot['img'])
    notes.append('org 标题／目次记号 * 已去掉')
    if '【' in allt: notes.append('含 CBETA 校勘记号（【宋】【元】【明】等），照原样保留')
    notes.append('底本 %s（Kanripo 著录：%s）'%(base,p1.get('SOURCE','')))
    if missing: notes.append('Kanripo 源仓缺卷 %s，本版只收仓内现有 %d 卷'%('、'.join(map(str,missing[:20]))+('…' if len(missing)>20 else ''),len(chapters)))
    notes.append('异体字未统一（Kanripo 底本本身有系统性异体归并），仅做机械格式转换。')
    idx={'version_label':'%s（Kanripo %s 本）'%(title,base),'edition_note'  :'；'.join(notes),
      'fetched_at':'2026-12-11','line_is_column':True,'revision':'1.0.0','chapters':chapters,
      'source':{'name':'Kanripo','url':'https://github.com/kanripo/%s'%kr,'license':'CC BY-NC-SA 4.0','base_edition':base,'commit':commit,'catalog_line':catalog,
        'upstream':{'name':'CBETA 電子佛典集成','url':'https://www.cbeta.org/','license':'CC BY-NC-SA 4.0','license_url':'https://www.cbeta.org/copyright','note':'Kanripo 此仓转自 CBETA；CBETA 限非营利使用，再传播须附其版权说明及版本信息'}},
      'total_chapters':len(chapters),'text_quality':{'grade':'source'}}
    return idx,base
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--repos',required=True);ap.add_argument('--root',required=True);ap.add_argument('--map',required=True)
    ap.add_argument('--commits',required=True);ap.add_argument('--only',nargs='*');ap.add_argument('--dry-run',action='store_true')
    a=ap.parse_args()
    mp=json.load(open(a.map));commits=json.load(open(a.commits))
    ok=0;fail=[]
    for kr,wid in mp.items():
        if a.only and kr not in a.only: continue
        if not os.path.isdir(os.path.join(a.repos,kr)): fail.append((kr,wid,'无源仓')); continue
        owner=work_dir(a.root,wid)
        if not os.path.isdir(owner): os.makedirs(owner,exist_ok=True)
        # 已有该 KR 版本则跳过
        mf=os.path.join(owner,'manifest.json')
        if os.path.exists(mf) and kr in open(mf).read(): fail.append((kr,wid,'已入库')); continue
        tmp=tempfile.mkdtemp(prefix='kr6_')
        try:
            r=build(kr,os.path.join(a.repos,kr),commits.get(kr),tmp)
            if not r: fail.append((kr,wid,'无正文')); continue
            idx,base=r
            idx['work_id']=wid
            json.dump(idx,open(os.path.join(tmp,'index.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=2)
            cmd=[sys.executable,os.path.join(a.root,'scripts/book-text/add_text.py'),'--root',a.root,'--owner',os.path.relpath(owner,a.root),'--src',tmp]
            if a.dry_run: cmd.append('--dry-run')
            p=subprocess.run(cmd,capture_output=True,text=True)
            if p.returncode: fail.append((kr,wid,'add_text: '+(p.stderr or p.stdout)[-200:])); continue
            if not a.dry_run:
                m=json.load(open(mf,encoding='utf-8'))
                for v in m['versions']:
                    if (v.get('source_url') or '').endswith('/'+kr):
                        v['edition_label']=EDLABEL.get(base,base)+'本（CBETA）'; v['script']='hant'
                json.dump(m,open(mf,'w',encoding='utf-8'),ensure_ascii=False,indent=2); open(mf,'a').write('\n')
            ok+=1
        finally: shutil.rmtree(tmp,ignore_errors=True)
    print('ok',ok,'fail',len(fail))
    for f in fail[:50]: print(f)
    json.dump(fail,open('ingest_fail.json','w'),ensure_ascii=False)
if __name__=='__main__': main()
