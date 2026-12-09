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

# V4.7: only explicit publication metadata is accepted.
SOURCES.update({'금융감독원':'https://www.fss.or.kr/','국세청':'https://www.nts.go.kr/','행정안전부':'https://www.mois.go.kr/','국가법령정보센터':'https://www.law.go.kr/'})
WORDS['부동산·개발'] += ['종합부동산세','양도소득세','취득세','재산세','고시','공장','개발사업']
class Article(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=True);self.meta={};self.in_title=False;self.title=[];self.dates=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='meta':self.meta[(a.get('property') or a.get('name') or a.get('itemprop') or '').lower()]=a.get('content','')
  if tag=='title':self.in_title=True
  if tag=='time' and a.get('itemprop','').lower()=='datepublished':self.dates.append(a.get('datetime',''))
 def handle_endtag(self,tag):
  if tag=='title':self.in_title=False
 def handle_data(self,s):
  if self.in_title:self.title.append(s)
def date_only(s):
 m=re.match(r'^\s*(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?:\D|$)',s or '')
 if m:
  try:return datetime.date(*map(int,m.groups())).isoformat()
  except ValueError:pass
 return None
def enrich(item):
 item=dict(item)
 try:
  url=item['url'];req=urllib.request.Request(url,headers={'User-Agent':'TOPFinance/4.7'})
  with urllib.request.urlopen(req,timeout=6) as r:
   if urllib.parse.urlparse(r.geturl()).hostname!=urllib.parse.urlparse(url).hostname:raise ValueError('redirect')
   html=r.read(1500000).decode(r.headers.get_content_charset() or 'utf-8',errors='replace')
  p=Article();p.feed(html);m=p.meta
  dates=[date_only(m.get(k)) for k in ('article:published_time','datepublished','pubdate','publishdate')]+[date_only(x) for x in p.dates]
  dates=set(x for x in dates if x)
  if len(dates)==1:item['published']=dates.pop();item['date_basis']='원문 발표 메타데이터'
  title=m.get('og:title') or m.get('twitter:title')
  if title and len(title.strip())>8:item['title']=' '.join(title.split())[:300]
  desc=m.get('description') or m.get('og:description')
  if desc:item['summary']=' '.join(desc.split())[:240]
  item['detail_status']='원문 확인' if item.get('published') else '발표일 미확인'
 except Exception:item['detail_status']='원문 조회 실패'
 return item
def title_key(s):
 s=re.sub(r'^(경제|정책|뉴스)\s+','',s.strip());s=re.sub(r'\s*순위동일\s*$','',s);return re.sub(r'[^\w]','',s).lower()
def dedup(items):
 out={}
 for x in items:
  k=(x.get('source'),title_key(x.get('title','')))
  if k not in out or (x.get('published') and not out[k].get('published')):out[k]=x
 return sorted(out.values(),key=lambda x:(x.get('published') or '',x.get('first_seen') or ''),reverse=True)
_old_saved=saved
def saved():return dedup(_old_saved())
def collect():
 t=stamp();statuses=[]
 with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(collect_one,SOURCES.items()))
 with db() as c:
  for status,items in results:
   statuses.append(status)
   for item in items:
    item['source']=status['name'];c.execute('INSERT OR IGNORE INTO policy_links VALUES (?,?,?)',(item['url'],json.dumps(item,ensure_ascii=False),t))
  candidates=[json.loads(p) for p, in c.execute('SELECT payload FROM policy_links ORDER BY first_seen DESC LIMIT 80')]
 candidates=[x for x in dedup(candidates) if not x.get('published')][:24]
 with ThreadPoolExecutor(max_workers=6) as pool: enriched=list(pool.map(enrich,candidates))
 with db() as c:
  for item in enriched:c.execute('UPDATE policy_links SET payload=? WHERE url=?',(json.dumps(item,ensure_ascii=False),item['url']))
 return {'retrieved':t,'statuses':statuses,'items':saved()}

# V4.8: official municipal notice tables, bounded pagination.
CITY_BOARDS=[('고시','https://www.hscity.go.kr/www/gosi/BD_notice.do','01'),('일반공고','https://www.hscity.go.kr/www/gosi/BD_selectGosiList.do','04')]
CITY_GROUPS={'산업단지·공장':['산업단지','공장설립','공장등록','산업시설'],'도로·교통':['도로','철도','교통망','IC 설치'],'농지·산지':['농지','농업진흥','개간사업','보전산지','산지전용','초지'],'도시계획·개발':['도시계획','도시관리계획','성장관리계획','개발행위','개발제한구역','지구단위','택지개발','개발사업','지형도면'],'토지보상·규제':['수용재결','토지보상','보상계획','토지거래허가','개발부담금','지적재조사']}
class NoticeTable(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=True);self.rows=[];self.row=None;self.cell=None
 def handle_starttag(self,tag,attrs):
  if tag=='tr':self.row=[]
  elif tag=='td' and self.row is not None:self.cell=[]
 def handle_data(self,s):
  if self.cell is not None:self.cell.append(s)
 def handle_endtag(self,tag):
  if tag=='td' and self.cell is not None:self.row.append(' '.join(' '.join(self.cell).split()));self.cell=None
  elif tag=='tr' and self.row is not None:self.rows.append(self.row);self.row=None

def city_parse(html,board,url):
 p=NoticeTable();p.feed(html);out=[];recognized=0
 for row in p.rows:
  if len(row)<4:continue
  number,title,department,date=row[:4];date=date_only(date)
  if not date or not re.search(r'제\s*\d{4}\s*-\s*\d+\s*호',number):continue
  recognized+=1
  if any(w in title for w in ('도로명주소','주민등록','무단전출')):continue
  cats=[k for k,words in CITY_GROUPS.items() if any(w in title for w in words)]
  if not cats:continue
  # Store the actual board page, not an invented article URL.
  out.append(dict(url=url,title=title,source='화성특례시',category=' / '.join(cats),published=date,date_basis='공식 게시판 게재일',notice_no=number,department=department,board=board,posting_period=row[4] if len(row)>4 else '',city_notice=True,detail_status='목록 확인 · 개별 원문 및 시행일 별도 확인'))
 return recognized,out

def city_collect():
 statuses=[];items=[]
 for board,base,code in CITY_BOARDS:
  pages=0;seen=set();count=0;error=None
  for page in range(1,6):
   url=base+'?'+urllib.parse.urlencode(dict(q_cp=page,q_currPage=page,q_notAncmtSeCode=code,q_rowPerPage=10))
   try:
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'TOPFinance/4.8'}),timeout=8) as r:
     if urllib.parse.urlparse(r.geturl()).hostname!='www.hscity.go.kr':raise ValueError('redirect')
     html=r.read(3000000).decode(r.headers.get_content_charset() or 'utf-8',errors='replace')
    recognized,rows=city_parse(html,board,url)
    if not recognized:raise ValueError('게시판 행 미인식')
    pages+=1
    for item in rows:
     key=item['notice_no']
     if key not in seen:seen.add(key);items.append(item);count+=1
   except Exception as e:error=type(e).__name__;break
  statuses.append(dict(name='화성시 '+board,url=base,status=f'{pages}/5 페이지 확인'+(' · 부분 수집/실패 '+error if error else ' · 전체 게시판 아님'),count=count if pages else None))
 return statuses,items

def city_saved():
 with db() as c:
  c.execute('CREATE TABLE IF NOT EXISTS city_notices (notice_no TEXT PRIMARY KEY,payload TEXT NOT NULL,first_seen TEXT NOT NULL)')
  return [dict(json.loads(p),first_seen=t) for p,t in c.execute('SELECT payload,first_seen FROM city_notices ORDER BY first_seen DESC LIMIT 500')]
_general_saved=saved
_general_collect=collect
def saved():return _general_saved()+city_saved()
def collect():
 result=_general_collect();statuses,items=city_collect();t=stamp()
 with db() as c:
  c.execute('CREATE TABLE IF NOT EXISTS city_notices (notice_no TEXT PRIMARY KEY,payload TEXT NOT NULL,first_seen TEXT NOT NULL)')
  for item in items:c.execute('INSERT INTO city_notices VALUES (?,?,?) ON CONFLICT(notice_no) DO UPDATE SET payload=excluded.payload',(item['notice_no'],json.dumps(item,ensure_ascii=False),t))
 result['statuses']+=statuses;result['items']=saved();return result
