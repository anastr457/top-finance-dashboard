import datetime, sqlite3, urllib.request, urllib.parse, re, json
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
SOURCES={'정부 정책브리핑':'https://www.korea.kr/','금융위원회':'https://www.fsc.go.kr/','농림축산식품부':'https://www.mafra.go.kr/','국토교통부':'https://www.molit.go.kr/','화성특례시':'https://www.hscity.go.kr/','경기도':'https://www.gg.go.kr/','한국은행':'https://www.bok.or.kr/'}
WORDS={'금융':['금리','통화정책','담보대출','기업대출','부동산금융','가계대출','연체율'],'농지':['농지','농업진흥지역','농지전용'],'부동산·개발':['부동산','산업단지','도시계획','도시관리계획','개발행위','토지거래','지적도','토지대장','철도망','공장설립','택지']}
def stamp():return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(timespec='seconds')
class Links(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=True);self.links=[];self.current=None
 def handle_starttag(self,tag,attrs):
  if tag=='a':self.current=[dict(attrs).get('href',''),[]]
 def handle_data(self,s):
  if self.current:self.current[1].append(s)
 def handle_endtag(self,tag):
  if tag=='a' and self.current:self.links.append((self.current[0],' '.join(' '.join(self.current[1]).split())));self.current=None

def parse(html,url):
 p=Links();p.feed(html);out={}
 for href,title in p.links:
  if not href or len(title)<12 or len(title)>300:continue
  link=urllib.parse.urljoin(url,href);u=urllib.parse.urlparse(link)
  if u.scheme!='https' or u.hostname!=urllib.parse.urlparse(url).hostname:continue
  if not re.search(r'(?i)(newsId=|articleNo=|nttId=|nttSn=|bbsId=|boardId=|seq=|idx=|dataSid=|view\.do|view\.jsp|view/)',link):continue
  cats=[k for k,words in WORDS.items() if any(w in title for w in words)]
  if not cats:continue
  out[link]={'url':link,'title':title,'category':' / '.join(cats),'published':None}
 return list(out.values())
def collect_one(pair):
 name,url=pair
 try:
  req=urllib.request.Request(url,headers={'User-Agent':'TOPFinance/4.0 (public policy link monitor)'})
  with urllib.request.urlopen(req,timeout=12) as r:
   if urllib.parse.urlparse(r.geturl()).hostname!=urllib.parse.urlparse(url).hostname:raise ValueError('redirect')
   raw=r.read(3000000);html=raw.decode(r.headers.get_content_charset() or 'utf-8',errors='replace')
  items=parse(html,url);return {'name':name,'url':url,'status':'후보 링크 수집' if items else '후보 미발견 · 전체 게시판 미검증','count':len(items)},items
 except Exception as e:return {'name':name,'url':url,'status':'수집 실패: '+type(e).__name__,'count':None},[]
def db():
 c=sqlite3.connect('market_history.sqlite3');c.execute('CREATE TABLE IF NOT EXISTS policy_links (url TEXT PRIMARY KEY, payload TEXT NOT NULL, first_seen TEXT NOT NULL)');return c
def saved():
 with db() as c:return [dict(json.loads(p),first_seen=t) for p,t in c.execute('SELECT payload,first_seen FROM policy_links ORDER BY first_seen DESC LIMIT 500')]
def collect():
 t=stamp();statuses=[]
 with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(collect_one,SOURCES.items()))
 with db() as c:
  for status,items in results:
   statuses.append(status)
   for item in items:
    item['source']=status['name'];c.execute('INSERT OR IGNORE INTO policy_links VALUES (?,?,?)',(item['url'],json.dumps(item,ensure_ascii=False),t))
 return {'retrieved':t,'statuses':statuses,'items':saved()}
