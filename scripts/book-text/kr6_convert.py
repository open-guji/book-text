import re,os,glob,json
PB=re.compile(r'<pb:([^>]*)>')
BR=re.compile(r'\[([^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*)\]')   # [..] allowing one nesting level (no nested actually)
GAIJI=re.compile(r'\[([^\[\]]*)\]')
OPS={'*':'⿰','/':'⿱','@':'⿴'}
def ids_of(x):
    pos=[0]
    def expr():
        ts=[atom()]; ops=[]
        while pos[0]<len(x) and x[pos[0]] in OPS:
            ops.append(x[pos[0]]); pos[0]+=1; ts.append(atom())
        if None in ts: return None
        if len(set(ops))>1: return None
        r=ts[-1]
        for op,t in zip(reversed(ops),reversed(ts[:-1])): r=OPS[op]+t+r
        return r
    def atom():
        if pos[0]>=len(x): return None
        c=x[pos[0]]
        if c=='(':
            pos[0]+=1; r=expr()
            if r is None or pos[0]>=len(x) or x[pos[0]]!=')': return None
            pos[0]+=1; return r
        if c in '*/+-@()[]': return None
        pos[0]+=1; return c
    r=expr()
    return r if r is not None and pos[0]==len(x) else None
def conv_text(s,st):
    def g(m):
        inner=m.group(1)
        i=ids_of(inner)
        if i: st['zi_ids']=st.get('zi_ids',0)+1; return ':zi[%s]'%i
        st['zi_txt']=st.get('zi_txt',0)+1
        return ':zi[%s]'%inner
    s=GAIJI.sub(g,s)
    n=s.count('<img:')
    s=re.sub(r'<img:[^>]*>','□',s); st['img']=st.get('img',0)+n
    s=re.sub(r'\*+ ?$|\*{2,} ','',s)
    return s
def conv_juan(path):
    raw=open(path,encoding='utf-8').read().split('\n')
    k=0
    while k<len(raw) and (raw[k].startswith('#+') or raw[k].startswith('# -*-')): k+=1
    body=[('' if l.startswith('#+END') else l) for l in raw[k:] if not l.startswith('#+BEGIN')]
    body=[('' if l.startswith('#+') else l) for l in body]
    out=[]; pbs=[]; st={'pbflush':0,'rejoin':0}
    cur=''
    def emit(s): out.append(s)
    for L in body:
        if L.strip()=='':
            if cur=='': emit('')
            else: st['rejoin']+=1
            continue
        if PB.search(L):
            if cur!='':
                emit(cur); cur=''; st['pbflush']+=1
            for mm in PB.finditer(L): pbs.append((len(out),mm.group(1)))
            L=PB.sub('',L)
            if L in ('','¶'): continue
        segs=L.split('¶')
        for si,sg in enumerate(segs):
            if si<len(segs)-1:
                cur+=sg; emit(cur); cur=''
            else: cur+=sg
    if cur!='': emit(cur); st['endflush']=1
    res=[]; opened=False
    for l in out:
        if re.match(r'^(\*+ )?No\. [^\s].{0,40}$',l) and len(l)<50: st['nolines']=st.get('nolines',0)+1; continue
        l=re.sub(r'^(\s*)\*+ ',lambda m: m.group(1),l)
        l=re.sub(r'(?<=\s)\*+ ','',l)
        l=conv_text(l,st)
        # protect :zi[...]
        parts=re.split(r'(:zi\[[^\]]*\])',l)
        buf=''
        if opened: buf='<'
        for p in parts:
            if p.startswith(':zi['): buf+=p; continue
            for ch in p:
                if ch=='(': buf+='<'; opened=True
                elif ch==')': buf+='>'; opened=False
                else: buf+=ch
        if opened and l!='': buf+='>'
        buf=re.sub(r'<\u3000+','<',buf)
        res.append(buf)
    return res,pbs,st,out
