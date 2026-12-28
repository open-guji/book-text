// 找平行文本：对一部书的每一格，在全库里找前后文相同的别处，看那里写什么字。任何字都查，不限形近字组。
// 用法: parallel docs.tsv fold.tsv <书的目录，docs.tsv 里要有> out.tsv [只查的册文件名…]
// 上下文按归一字比（折简、折异体），前后共 7–8 字：4+4、8+0、0+8、6+1、1+6 五种，任一种对上就算。
// out.tsv 每行: 册文件名 位置(只数汉字和□，从 0 起) 字 种数 同作品来源(、分隔) 书名(最多 4 个)；只列与现字不同(归一后)的字，
//   现字本身有别处同写的，也列一行（字＝现字），好比两边各有几家。本书自己的目录不算；同作品别本单列。
#include <bits/stdc++.h>
#include <filesystem>
#include <thread>
#include <atomic>
using namespace std; namespace fs=std::filesystem;
typedef uint64_t u64; typedef uint32_t u32;
const int NP=5, W[NP][2]={{4,4},{8,0},{0,8},{6,1},{1,6}};
vector<u32> fold_(0x30000);
static bool han(u32 c){return (c>=0x3400&&c<0xa000)||(c>=0xf900&&c<0xfb00)||(c>=0x20000&&c<0x30000)||c==0x25a1;}
string slurp(const string&p){ifstream f(p,ios::binary);return string(istreambuf_iterator<char>(f),{});}
struct Txt{vector<u32> raw,f;vector<u64> h;};
const u64 B=0x9e3779b97f4a7c15ULL|1; u64 PW[16];
void parse(const string&s,Txt&t){ t.raw.clear();t.f.clear();
  size_t i=0,n=s.size();bool ls=true,hd=false;
  while(i<n){unsigned char c=s[i];u32 cp;int l;
    if(c<0x80){cp=c;l=1;}else if(c<0xe0){cp=c&31;l=2;}else if(c<0xf0){cp=c&15;l=3;}else{cp=c&7;l=4;}
    for(int k=1;k<l&&i+k<n;k++)cp=cp<<6|(s[i+k]&63);i+=l;
    if(cp=='\n'){ls=true;hd=false;continue;} if(ls&&cp=='#')hd=true;ls=false;if(hd)continue;
    if(han(cp)){t.raw.push_back(cp);t.f.push_back(cp<0x30000?fold_[cp]:cp);}}
  t.h.assign(t.f.size()+1,0);for(size_t k=0;k<t.f.size();k++)t.h[k+1]=t.h[k]*B+t.f[k]+7;}
static inline u64 seg(const Txt&t,long a,long b){return t.h[b]-t.h[a]*PW[b-a];}
static inline u64 fin(u64 x){x^=x>>33;x*=0xff51afd7ed558ccdULL;x^=x>>33;x*=0xc4ceb9fe1a85ec53ULL;x^=x>>33;return x?x:1;}
static inline u64 key(const Txt&t,long i,int j){long n=t.f.size(),a=i-W[j][0],b=i+1+W[j][1];if(a<0||b>n)return 0;return fin(seg(t,a,i)*0xd6e8feb86659fd93ULL+seg(t,i+1,b)+j*0x1234567ULL);}
vector<string> mds(const string&d){vector<string>v;for(auto&e:fs::directory_iterator(d))if(e.path().extension()==".md")v.push_back(e.path());sort(v.begin(),v.end());return v;}
vector<string> split(const string&l){vector<string>c;string x;stringstream ss(l);while(getline(ss,x,'\t'))c.push_back(x);return c;}
string u8(u32 c){string s;if(c<0x800){s+=0xc0|c>>6;s+=0x80|(c&63);}else if(c<0x10000){s+=0xe0|c>>12;s+=0x80|(c>>6&63);s+=0x80|(c&63);}else{s+=0xf0|c>>18;s+=0x80|(c>>12&63);s+=0x80|(c>>6&63);s+=0x80|(c&63);}return s;}
struct Doc{string dir,title,src;};
struct Hit{u32 k,c,d;auto operator<=>(const Hit&)const=default;};
int main(int ac,char**av){
  if(ac<5){fprintf(stderr,"参数不足\n");return 1;}
  PW[0]=1;for(int i=1;i<16;i++)PW[i]=PW[i-1]*B;
  for(u32 i=0;i<fold_.size();i++)fold_[i]=i;{ifstream f(av[2]);u32 a,b;while(f>>a>>b)if(a<fold_.size())fold_[a]=b;}
  vector<Doc>D;int me=-1;{ifstream f(av[1]);string l;while(getline(f,l)){auto c=split(l);if(c[0]==av[3])me=D.size();D.push_back({c[0],c[1],c[4]});}}
  if(me<0){fprintf(stderr,"docs.tsv 里没有 %s\n",av[3]);return 1;}
  set<string>only;for(int i=5;i<ac;i++)only.insert(av[i]);
  vector<string>nm;vector<Txt>T;for(auto&f:mds(av[3])){string b=fs::path(f).filename();if(only.size()&&!only.count(b))continue;nm.push_back(b);T.emplace_back();parse(slurp(f),T.back());}
  size_t tot=0;for(auto&t:T)tot+=t.f.size(); size_t cap=16;while(cap<tot*NP*2)cap<<=1; vector<u64>K(cap,0);u64 m=cap-1;
  size_t bl=64;while(bl<tot*NP*16)bl<<=1; vector<u64>bf(bl/64,0);
  auto slot=[&](u64 x){u64 i=x&m;while(K[i]&&K[i]!=x)i=(i+1)&m;return i;};
  for(auto&t:T)for(long i=0;i<(long)t.f.size();i++)for(int j=0;j<NP;j++)if(u64 x=key(t,i,j)){K[slot(x)]=x;u64 q=(x>>20)&(bl-1);bf[q>>6]|=1ULL<<(q&63);}
  vector<size_t>sz(D.size());for(size_t d=0;d<D.size();d++)for(auto&f:mds(D[d].dir))sz[d]+=fs::file_size(f);
  vector<int>o(D.size());iota(o.begin(),o.end(),0);sort(o.begin(),o.end(),[&](int a,int b){return sz[a]>sz[b];});
  atomic<size_t>nx{0};vector<vector<Hit>>H(4);
  auto work=[&](int w){size_t q;Txt x;auto&h=H[w];while((q=nx++)<o.size()){int d=o[q];if(d==me)continue;size_t h0=h.size();
    for(auto&f:mds(D[d].dir)){parse(slurp(f),x);for(long i=0;i<(long)x.f.size();i++){if(x.raw[i]==0x25a1)continue;for(int j=0;j<NP;j++){u64 k=key(x,i,j);if(!k)continue;u64 z=(k>>20)&(bl-1);if(!(bf[z>>6]>>(z&63)&1))continue;u64 s=slot(k);if(K[s])h.push_back({(u32)s,x.raw[i],(u32)d});}}}
    sort(h.begin()+h0,h.end());h.erase(unique(h.begin()+h0,h.end()),h.end());}};
  {vector<thread>th;for(int i=0;i<4;i++)th.emplace_back(work,i);for(auto&t:th)t.join();}
  vector<Hit>h;for(auto&v:H){h.insert(h.end(),v.begin(),v.end());vector<Hit>().swap(v);}sort(h.begin(),h.end());
  FILE*fo=fopen(av[4],"w");size_t cov=0;
  auto same=[&](int d){auto&a=D[d].title,&b=D[me].title;return a==b||(b.size()>=6&&a.find(b)!=string::npos&&!(b=="汉书"&&a.find("后汉书")!=string::npos));};
  for(size_t v=0;v<T.size();v++){auto&t=T[v];for(long i=0;i<(long)t.f.size();i++){
    map<u32,pair<map<u32,int>,set<u32>>>g;  // 归一字 → (原字计数, 出处)
    for(int j=0;j<NP;j++)if(u64 x=key(t,i,j)){u32 s=slot(x);for(auto p=lower_bound(h.begin(),h.end(),Hit{s,0,0});p!=h.end()&&p->k==s;++p){auto&e=g[p->c<0x30000?fold_[p->c]:p->c];e.first[p->c]++;e.second.insert(p->d);}}
    if(g.empty())continue;cov++;if(g.size()==1&&g.begin()->first==t.f[i])continue;
    for(auto&[c,e]:g){u32 best=0;int bn=0;for(auto&[r,n]:e.first)if(n>bn){bn=n;best=r;}set<string>ti,sw;for(u32 d:e.second)if(same(d))sw.insert(D[d].src);else ti.insert(D[d].title);
      string a,b;for(auto&s:sw)a+=(a.empty()?"":"、")+s;int k=0;for(auto&s:ti)if(k++<4)b+=(b.empty()?"":"、")+s;
      fprintf(fo,"%s\t%ld\t%s\t%zu\t%s\t%s\n",nm[v].c_str(),i,u8(c==t.f[i]?t.raw[i]:best).c_str(),ti.size(),a.c_str(),b.c_str());}}}
  fclose(fo);fprintf(stderr,"%zu 格，有平行文本的 %zu 格\n",tot,cov);
}
