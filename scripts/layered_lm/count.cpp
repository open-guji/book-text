// 分层计数：对每个待判位置，在各层里数“同样上下文下出现过哪个候选字、几次”。
// 用法: count docs.tsv fold.tsv groups.txt out.bin evidence.tsv [questions.tsv|-] [每组每书抽样数] [每书断句抽样数] [掺错版本数，默认 1=不掺]
// docs.tsv: 目录 书名(折简) 类目 自整理(0/1) 来源 留出测试(0/1)
// questions.tsv: 题号 目录 章文件名 位置(只数汉字和□，从 0 起) [字组序号]；给了字组就按它判，该处可以是□或组外字，现作记 -1
// out.bin 每条: int32[7]{书,章,组,现作,位置,题号,书在 docs 的行号} + uint32[5 层][12 种上下文][4 候选] + uint32[5 种长上下文][4 候选]
// 层: 0 通用(去掉同一作品) 1 同类(去掉同一作品) 2 同作品的其他版本 3 同书他章 4 本章(去掉前后 30 字)
// 掺错版本: 把测试书自己的字(近层和上下文)改错，标准答案和远层不变。1: 形近字 5% 改成同组别字、其他字 2% 改成乱字；2: 15% 和 5%；
//   3: 成系统的错，每书每组有三成机会选一对字，一半的甲都错成乙；其他字 2%。掺错版本里“其他版本”层不可用。int32[7] 的第 1 项 t 按 书×版本 编号。
// 长上下文(平行文本)数的是不同书名的个数，不是次数，已去掉同一作品。
#include <bits/stdc++.h>
#include <filesystem>
#include <thread>
#include <atomic>
using namespace std; namespace fs=std::filesystem;
typedef uint64_t u64; typedef uint32_t u32;
const int K=12, NL=4, NP=5, LY=5, PG=1000, NEAR=30;
vector<u32> fold_(0x30000);
unordered_map<u32,pair<int,int>> grp; int NG=0;
struct Txt{ vector<u32> raw,f; vector<uint8_t> p; };
static bool isPun(u32 c){return c==0x3002||c==0xff0c||c==0x3001||c==0xff1b||c==0xff1a||c==0xff1f||c==0xff01;}
static bool han(u32 c){return (c>=0x3400&&c<0xa000)||(c>=0xf900&&c<0xfb00)||(c>=0x20000&&c<0x30000)||c==0x25a1;}
string slurp(const string&p){ifstream f(p,ios::binary);return string(istreambuf_iterator<char>(f),{});}
void parse(const string&s,Txt&t){
  size_t i=0,n=s.size(); bool ls=true,hd=false;
  while(i<n){unsigned char c=s[i];u32 cp;int l;
    if(c<0x80){cp=c;l=1;}else if(c<0xe0){cp=c&31;l=2;}else if(c<0xf0){cp=c&15;l=3;}else{cp=c&7;l=4;}
    for(int k=1;k<l&&i+k<n;k++)cp=cp<<6|(s[i+k]&63); i+=l;
    if(cp=='\n'){ls=true;hd=false;continue;}
    if(ls&&cp=='#')hd=true; ls=false; if(hd)continue;
    if(han(cp)){t.raw.push_back(cp);t.f.push_back(cp<0x30000?fold_[cp]:cp);t.p.push_back(0);}
    else if(isPun(cp)&&t.p.size())t.p.back()=1;}
}
vector<string> mds(const string&d){vector<string>v;for(auto&e:fs::directory_iterator(d))if(e.path().extension()==".md")v.push_back(e.path());sort(v.begin(),v.end());return v;}
static inline u64 mix(u64 h,u64 x){h^=x+0x9e3779b97f4a7c15ULL+(h<<6)+(h>>2);h*=0xff51afd7ed558ccdULL;h^=h>>33;return h;}
static inline u64 H(int g,int ty){return mix(mix(1469598103934665603ULL,g),ty+77);}
// L、R: 左右第一个邻字的下标
static inline void keys(const Txt&t,long L,long R,int g,u64*k){
  auto F=[&](long i)->u64{return i<0||i>=(long)t.f.size()?1:t.f[i];};
  u64 l1=F(L),l2=F(L-1),l3=F(L-2),l4=F(L-3),r1=F(R),r2=F(R+1),r3=F(R+2),r4=F(R+3);
  k[0]=H(g,0);k[1]=mix(H(g,1),l1);k[2]=mix(H(g,2),r1);k[3]=mix(mix(H(g,3),l1),r1);k[4]=mix(mix(H(g,4),l2),l1);k[5]=mix(mix(H(g,5),r1),r2);
  k[6]=mix(k[4]^H(g,6),r1);k[7]=mix(k[5]^H(g,7),l1);k[8]=mix(k[4]^H(g,8),l3);k[9]=mix(k[5]^H(g,9),r3);k[10]=mix(mix(k[4]^H(g,10),r1),r2);
  k[11]=mix(mix(mix(k[8]^H(g,11),l4),mix(k[9],r4)),3);
}
static inline void pkeys(const Txt&t,long L,long R,int g,u64*k){
  static const int W[NP][2]={{4,4},{8,0},{0,8},{6,1},{1,6}}; long n=t.f.size();
  for(int j=0;j<NP;j++){ if(L-W[j][0]+1<0||R+W[j][1]>n){k[j]=0;continue;}
    u64 h=H(g,40+j); for(int a=0;a<W[j][0];a++)h=mix(h,t.f[L-a]); h=mix(h,7); for(int a=0;a<W[j][1];a++)h=mix(h,t.f[R+a]); k[j]=h?h:1; }
}
struct Map{ vector<u64>k; vector<u32>v; u64 m=0; size_t n=0;
  void init(size_t c){size_t s=16;while(s<c*2)s<<=1;k.assign(s,0);v.assign(s,0);m=s-1;}
  u32 add(u64 x){u64 i=x&m;while(k[i]&&k[i]!=x)i=(i+1)&m;if(!k[i]){k[i]=x;v[i]=n++;}return v[i];}
  long find(u64 x)const{u64 i=x&m;while(k[i]){if(k[i]==x)return v[i];i=(i+1)&m;}return -1;} };
struct Site{int t,ch,g,lab,q;long pos;u64 k[K],p[NP];};
struct Doc{string dir,title,cls;bool orig,test;int tid;};
struct Hit{u32 key;uint8_t lab;u32 tid;bool operator<(const Hit&o)const{return tie(key,lab,tid)<tie(o.key,o.lab,o.tid);}bool operator==(const Hit&o)const{return key==o.key&&lab==o.lab&&tid==o.tid;}};
template<class Fn> void scan(const Txt&t,bool pun,Fn fn){ long n=t.raw.size();
  for(long i=0;i<n;i++){auto it=grp.find(t.raw[i]); if(it!=grp.end())fn(i,i-1,i+1,it->second.first,it->second.second);
    if(pun&&i+1<n)fn(i,i,i+1,PG,(int)t.p[i]);} }
bool punctuated(const Txt&t){size_t c=0;for(auto x:t.p)c+=x;return c>t.p.size()*0.06;}
vector<string> split(const string&l){vector<string>c;string x;stringstream ss(l);while(getline(ss,x,'\t'))c.push_back(x);return c;}
int main(int ac,char**av){
  if(ac<6){fprintf(stderr,"参数不足\n");return 1;}
  int capG=ac>7?atoi(av[7]):400, capP=ac>8?atoi(av[8]):4000, NV=ac>9?atoi(av[9]):1;
  for(u32 i=0;i<fold_.size();i++)fold_[i]=i; {ifstream f(av[2]);u32 a,b;while(f>>a>>b)if(a<fold_.size())fold_[a]=b;}
  {ifstream f(av[3]);string l;while(getline(f,l)){Txt t;parse(l,t);if(t.raw.size()<2)continue;for(size_t i=0;i<t.raw.size();i++)grp[t.raw[i]]={NG,(int)i};NG++;}}
  vector<Doc>D;map<string,int>tid;vector<string>tname;map<string,int>byDir;
  {ifstream f(av[1]);string l;while(getline(f,l)){auto c=split(l);if(!tid.count(c[1])){tid[c[1]]=tname.size();tname.push_back(c[1]);}byDir[c[0]]=D.size();D.push_back({c[0],c[1],c[2],c[3]=="1",c[5]=="1",tid[c[1]]});}}
  map<tuple<int,string,long>,pair<int,int>>Q; if(ac>6&&string(av[6])!="-"){ifstream f(av[6]);string l;while(getline(f,l)){auto c=split(l);int d=byDir.at(c[1]);Q[{d,c[2],stol(c[3])}]={stoi(c[0]),c.size()>4?stoi(c[4]):-1};D[d].test=true;}}
  vector<int>T,V;for(int v=0;v<NV;v++)for(size_t i=0;i<D.size();i++)if(D[i].test){T.push_back(i);V.push_back(v);}
  vector<vector<u32>>gc(NG);for(auto&[c,x]:grp){auto&g=gc[x.first];if((int)g.size()<=x.second)g.resize(x.second+1);g[x.second]=c;}
  int NT=T.size(),ND=D.size(); mt19937_64 rng(5); vector<Site>S; vector<vector<Txt>>tx(NT),cl(NT);
  for(int t=0;t<NT;t++){ size_t tot=0,pu=0; vector<string>nm; for(auto&f:mds(D[T[t]].dir)){Txt x;parse(slurp(f),x);if(x.raw.empty())continue;tot+=x.raw.size();for(auto p:x.p)pu+=p;tx[t].push_back(move(x));nm.push_back(fs::path(f).filename());}
    bool pun=pu>tot*0.06; map<int,vector<Site>>by; cl[t]=tx[t];
    if(V[t]){ mt19937_64 rn(100+t); auto U=[&]{return (rn()>>11)*0x1.0p-53;}; double e1=V[t]==1?.05:V[t]==2?.15:0,e2=V[t]==2?.05:.02; map<int,pair<int,int>>sys;
      if(V[t]==3)for(int g=0;g<NG;g++)if(U()<.3){int n=gc[g].size(),a=rn()%n,b=(a+1+rn()%(n-1))%n;sys[g]={a,b};}
      for(auto&x:tx[t]){long n=x.raw.size();for(long i=0;i<n;i++){auto it=grp.find(x.raw[i]);u32 c=0;
        if(it!=grp.end()){auto[g,l]=it->second;int m=gc[g].size();if(U()<e1)c=gc[g][(l+1+rn()%(m-1))%m];else if(auto z=sys.find(g);z!=sys.end()&&z->second.first==l&&U()<.5)c=gc[g][z->second.second];}
        else if(U()<e2){c=x.raw[rn()%n];if(grp.count(c))c=0;}
        if(c){x.raw[i]=c;x.f[i]=c<0x30000?fold_[c]:c;}}} }
    auto mk=[&](int c,long i,int g,int l,int q){Site s{t,c,g,l,q,i};long L=g==PG?i:i-1;keys(tx[t][c],L,i+1,g,s.k);pkeys(tx[t][c],L,i+1,g,s.p);return s;};
    for(int c=0;c<(int)tx[t].size();c++){auto&x=cl[t][c];
      for(long i=0;i<(long)x.raw.size();i++){auto it=grp.find(x.raw[i]);auto z=Q.find({T[t],nm[c],i});bool in=it!=grp.end();if(!in&&(z==Q.end()||z->second.second<0))continue;
        if(z!=Q.end()){int g=z->second.second<0?it->second.first:z->second.second;S.push_back(mk(c,i,g,in&&it->second.first==g?it->second.second:-1,z->second.first));} else if(capG)by[it->second.first].push_back(mk(c,i,it->second.first,it->second.second,-1));}
      if(pun&&capP&&x.raw.size()>1)for(int r=0;r<(int)((double)capP*x.raw.size()/tot)+1;r++){long i=rng()%(x.raw.size()-1);S.push_back(mk(c,i,PG,x.p[i],-1));}}
    for(auto&[g,v]:by){shuffle(v.begin(),v.end(),rng);if((int)v.size()>capG)v.resize(capG);S.insert(S.end(),v.begin(),v.end());} }
  fprintf(stderr,"测试书 %d 位置 %zu\n",NT,S.size());
  Map M;M.init(S.size()*K);for(auto&s:S)for(int k=0;k<K;k++)M.add(s.k[k]);
  Map P;P.init(S.size()*NP);for(auto&s:S)for(int k=0;k<NP;k++)if(s.p[k])P.add(s.p[k]);
  vector<atomic<u32>>G(M.n*NL);for(auto&a:G)a=0;
  // 每部测试书的局部表: 0 同一作品(含本书) 1 同类 2 本书
  vector<Map>L(NT);vector<vector<atomic<u32>>>A(NT);
  {vector<size_t>c(NT);for(auto&s:S)c[s.t]++;for(int t=0;t<NT;t++)L[t].init(c[t]*K+1);for(auto&s:S)for(int k=0;k<K;k++)L[s.t].add(s.k[k]);for(int t=0;t<NT;t++){A[t]=vector<atomic<u32>>(L[t].n*NL*3);for(auto&a:A[t])a=0;}}
  // 同一作品: 书名相同，或包含测试书名(注本、选本)；两部都是自整理书的不算(後漢書 含 漢書)
  auto same=[&](int d,int t){auto&a=D[d];auto&b=D[T[t]];if(a.title==b.title)return true;if(a.orig&&b.orig)return false;return b.title.size()>=6&&a.title.find(b.title)!=string::npos&&!(b.title=="汉书"&&a.title.find("后汉书")!=string::npos);};
  vector<vector<pair<int,int>>>R(ND);vector<unordered_set<u32>>ex(NT);
  for(int t=0;t<NT;t++)for(int d=0;d<ND;d++){if(same(d,t)){R[d].push_back({t,0});ex[t].insert(D[d].tid);}else if(D[d].cls==D[T[t]].cls)R[d].push_back({t,1});}
  vector<size_t>dsz(ND);for(int d=0;d<ND;d++)for(auto&f:mds(D[d].dir))dsz[d]+=fs::file_size(f);
  vector<int>o2(ND);iota(o2.begin(),o2.end(),0);sort(o2.begin(),o2.end(),[&](int a,int b){return dsz[a]>dsz[b];});
  atomic<size_t>nx{0},chars{0}; vector<vector<Hit>>hit(4);
  auto work=[&](int w){ size_t q; u64 k[K],p[NP]; auto&hv=hit[w]; while((q=nx++)<(size_t)ND){int d=o2[q]; size_t h0=hv.size(); for(auto&f:mds(D[d].dir)){Txt x;parse(slurp(f),x);if(x.raw.empty())continue;chars+=x.raw.size();
      scan(x,punctuated(x),[&](long i,long l0,long r0,int g,int l){keys(x,l0,r0,g,k);for(int j=0;j<K;j++){long z=M.find(k[j]);if(z<0)continue;G[z*NL+l].fetch_add(1,memory_order_relaxed);for(auto&[t,c]:R[d]){long y=L[t].find(k[j]);if(y>=0)A[t][(y*NL+l)*3+c].fetch_add(1,memory_order_relaxed);}}
        pkeys(x,l0,r0,g,p);for(int j=0;j<NP;j++)if(p[j]){long z=P.find(p[j]);if(z>=0)hv.push_back({(u32)z,(uint8_t)l,(u32)D[d].tid});}});}
      sort(hv.begin()+h0,hv.end());hv.erase(unique(hv.begin()+h0,hv.end()),hv.end());}};
  {vector<thread>th;for(int i=0;i<4;i++)th.emplace_back(work,i);for(auto&t:th)t.join();}
  vector<Hit>hs;for(auto&h:hit){hs.insert(hs.end(),h.begin(),h.end());vector<Hit>().swap(h);}sort(hs.begin(),hs.end());hs.erase(unique(hs.begin(),hs.end()),hs.end());
  fprintf(stderr,"全库 %zu 字；平行命中 %zu\n",chars.load(),hs.size());
  for(int t=0;t<NT;t++)for(auto&x:tx[t])scan(x,true,[&](long i,long l0,long r0,int g,int l){u64 k[K];keys(x,l0,r0,g,k);for(int j=0;j<K;j++){long y=L[t].find(k[j]);if(y>=0)A[t][(y*NL+l)*3+2]++;}});
  FILE*fo=fopen(av[4],"wb"),*fe=fopen(av[5],"w"); sort(S.begin(),S.end(),[](const Site&a,const Site&b){return tie(a.t,a.ch,a.g,a.pos)<tie(b.t,b.ch,b.g,b.pos);});
  size_t a=0;while(a<S.size()){size_t b=a;while(b<S.size()&&S[b].t==S[a].t&&S[b].ch==S[a].ch)b++;int t=S[a].t;auto&x=tx[t][S[a].ch];
    Map m;m.init((b-a)*K);for(size_t i=a;i<b;i++)for(int k=0;k<K;k++)m.add(S[i].k[k]);vector<u32>cn(m.n*NL);
    scan(x,true,[&](long i,long l0,long r0,int g,int l){u64 k[K];keys(x,l0,r0,g,k);for(int j=0;j<K;j++){long z=m.find(k[j]);if(z>=0)cn[z*NL+l]++;}});
    for(size_t i=a;i<b;i++){auto&s=S[i];vector<u32>nr(K*NL);u64 k[K];
      for(long q=max(0L,s.pos-NEAR);q<=min((long)x.raw.size()-1,s.pos+NEAR);q++){int l;
        if(s.g==PG){if(q+1>=(long)x.raw.size())continue;l=x.p[q];keys(x,q,q+1,PG,k);}
        else{auto it=grp.find(x.raw[q]);if(it==grp.end()||it->second.first!=s.g)continue;l=it->second.second;keys(x,q-1,q+1,s.g,k);}
        for(int j=0;j<K;j++)if(k[j]==s.k[j])nr[j*NL+l]++;}
      int hd[7]={s.t,s.ch,s.g,s.lab,(int)s.pos,s.q,T[t]};fwrite(hd,4,7,fo);
      u32 out[LY*K*NL],po[NP*NL]={};
      for(int j=0;j<K;j++){long z=M.find(s.k[j]),y=L[t].find(s.k[j]),w=m.find(s.k[j]);for(int l=0;l<NL;l++){auto*c=&A[t][(y*NL+l)*3];
        u32 h=cn[w*NL+l],o[LY]={G[z*NL+l]-c[0],c[1],c[0]-c[2],c[2]-h,h-nr[j*NL+l]};for(int q=0;q<LY;q++)out[(q*K+j)*NL+l]=o[q];}}
      for(int j=0;j<NP;j++)if(s.p[j]){long z=P.find(s.p[j]);auto it=lower_bound(hs.begin(),hs.end(),Hit{(u32)z,0,0});map<int,int>sh;for(;it!=hs.end()&&it->key==(u32)z;++it)if(!ex[t].count(it->tid)){po[j*NL+it->lab]++;if(s.q>=0&&sh[it->lab]++<5)fprintf(fe,"%d\t%d\t%d\t%s\n",s.q,j,it->lab,tname[it->tid].c_str());}}
      fwrite(out,4,LY*K*NL,fo);fwrite(po,4,NP*NL,fo);}
    a=b;}
  fclose(fo);fclose(fe);
}
