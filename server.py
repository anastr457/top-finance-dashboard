import os,json,sqlite3,socket,ssl,urllib.error,urllib.request,urllib.parse,xml.etree.ElementTree as ET,statistics,datetime,calendar
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import policy
os.chdir(Path(__file__).parent)
if os.getenv('DATA_DIR'):
 Path(os.environ['DATA_DIR']).mkdir(parents=True,exist_ok=True)
 os.chdir(os.environ['DATA_DIR'])
def get(url,params=None):
 if params:url+='?'+urllib.parse.urlencode(params)
 for attempt in range(2):
  try:
   with urllib.request.urlopen(url,timeout=25) as r:return r.read()
  except (urllib.error.URLError,TimeoutError) as e:
   if attempt or (isinstance(e,urllib.error.HTTPError) and e.code not in (500,502,503,504)):raise
   time.sleep(1)
def ecos(key,code,item,start,end):
 url='https://ecos.bok.or.kr/api/StatisticSearch/'+ '/'.join([urllib.parse.quote(key,safe=''),'json','kr','1','100',code,'M',start,end,item])
 obj=json.loads(get(url)); rows=obj.get('StatisticSearch',{}).get('row',[])
 if not rows:raise ValueError('ECOS 응답 코드: '+str(obj.get('RESULT',{}).get('CODE','없음')))
 if any(r.get('ITEM_CODE1')!=item for r in rows):raise ValueError('통계 항목 불일치')
 return [{'date':r['TIME'][:4]+'-'+r['TIME'][4:6], 'value':float(r['DATA_VALUE']), 'source':'한국은행 ECOS '+code+'/'+item} for r in rows]
# Resolve item codes from official metadata rather than guessing codes.
def finance_extra(key, now, start):
 import math,re
 result={}; errors={}
 def norm(x):return re.sub(r'[^가-힣a-zA-Z0-9]','',str(x)).lower()
 def unit_ok(x):return norm(str(x).replace('％','%')) in ('','연','연리','퍼센트','연퍼센트','연리퍼센트') and bool(x) and ('%' in str(x) or '％' in str(x) or '퍼센트' in str(x))
 def cycle_ok(x,cycle):return cycle in re.split(r'[^A-Z]+',str(x).upper())
 def name_ok(x,aliases):return norm(x) in aliases
 def api(service,*parts):
  url='https://ecos.bok.or.kr/api/'+service+'/'+ '/'.join(urllib.parse.quote(str(x),safe='') for x in [key,'json','kr',*parts])
  obj=json.loads(get(url)); block=obj.get(service,{})
  if not block.get('row'):raise ValueError('ECOS 응답 코드: '+str(obj.get('RESULT',{}).get('CODE','없음')))
  return block
 for code,cycle,specs in [('817Y002','D', [('bond3','국고채 3년', ['국고채3년','국고채3년물','국고채권3년','국고채권3년물']),('bond10','국고채 10년',['국고채10년','국고채10년물','국고채권10년','국고채권10년물'])]),('121Y006','M',[('sme','중소기업 대출금리',['중소기업대출','중소기업대출금리','중소기업']),('corporate','기업 대출금리',['기업대출','기업대출금리','기업','기업대출전체'])])]:
  try:
   block=api('StatisticItemList',1,1000,code); meta=block['row']
   if int(block.get('list_total_count',len(meta)))>len(meta):raise ValueError('메타데이터 페이지 누락')
  except Exception as e:
   for name,_,_ in specs:errors[name]=diagnostic(e)
   continue
  for name,label,aliases in specs:
   try:
    matches=[r for r in meta if name_ok(r.get('ITEM_NAME'),aliases) and cycle_ok(r.get('CYCLE'),cycle) and (unit_ok(r.get('UNIT_NAME')) or not r.get('UNIT_NAME'))]
    if len(matches)!=1:
     candidates=[str(r.get('ITEM_NAME',''))+' / '+str(r.get('CYCLE',''))+' / '+str(r.get('UNIT_NAME','')) for r in meta if any(w in str(r.get('ITEM_NAME','')) for w in ('국고','기업'))]
     raise ValueError('통계 항목 불일치: '+label+' · 후보 '+str(len(matches))+'건 · '+', '.join(candidates[:8]))
    item=matches[0]; ic=item['ITEM_CODE']; a=(now-datetime.timedelta(days=365)).strftime('%Y%m%d') if cycle=='D' else start; b=now.strftime('%Y%m%d' if cycle=='D' else '%Y%m')
    block=api('StatisticSearch',1,1000,code,cycle,a,b,ic); rows=block['row']
    if int(block.get('list_total_count',len(rows)))>len(rows):raise ValueError('페이지 누락')
    clean=[]
    for r in rows:
     if r.get('ITEM_CODE1')!=ic or not name_ok(r.get('ITEM_NAME1'),aliases) or not unit_ok(r.get('UNIT_NAME')) or r.get('STAT_CODE',code)!=code:raise ValueError('통계 항목 불일치')
     try:v=float(r['DATA_VALUE'])
     except (ValueError,TypeError):continue
     if not math.isfinite(v):continue
     t=r['TIME']; date=t[:4]+'-'+t[4:6]+('-'+t[6:8] if cycle=='D' else '')
     clean.append({'date':date,'value':v,'source':'한국은행 ECOS '+code+'/'+ic,'name':r['ITEM_NAME1'],'unit':'%','cycle':cycle,'table':r.get('STAT_NAME','')})
    if not clean:raise ValueError('통계 항목 불일치: 유효값 없음')
    result[name]=sorted(clean,key=lambda r:r['date'])
   except Exception as e:errors[name]=diagnostic(e)
 return result,errors
DISTRICTS={"41591":"만세구","41593":"효행구","41595":"병점구","41597":"동탄구"}
def trade(key,month,kind,region):
 service='RTMSDataSvcLandTrade' if kind=='land' else 'RTMSDataSvcInduTrade'; operation='getRTMSDataSvcLandTrade' if kind=='land' else 'getRTMSDataSvcInduTrade'
 url='https://apis.data.go.kr/1613000/'+service+'/'+operation
 rows=[]; page=1; expected=None; seen_pages=set()
 while True:
  root=ET.fromstring(get(url,{'serviceKey':key,'LAWD_CD':region,'DEAL_YMD':month,'pageNo':page,'numOfRows':1000}))
  if root.findtext('.//resultCode') not in ('00','000','0'):raise ValueError('실거래 API 응답 코드: '+str(root.findtext('.//resultCode') or root.findtext('.//returnReasonCode') or '없음'))
  total=int(root.findtext('.//totalCount')); items=root.findall('.//item')
  if expected is None:expected=total
  if total!=expected:raise ValueError('페이지 누락: 조회 중 전체 건수 변경')
  fingerprint=tuple(ET.tostring(x) for x in items)
  if items and fingerprint in seen_pages:raise ValueError('페이지 누락: 동일 페이지 반복')
  seen_pages.add(fingerprint)
  for item in items:
   actual=(item.findtext('sggCd') or item.findtext('sggCode') or '').strip()
   if actual and actual!=region:raise ValueError('페이지 누락: 요청 지역과 응답 지역 불일치')
  rows.extend(items)
  if len(rows)>total:raise ValueError('페이지 누락 또는 중복')
  if len(rows)==total:break
  if not items:raise ValueError('페이지 누락')
  page+=1
  if page>100:raise ValueError('조회 한도 초과')
 result=[]
 for r in rows:
  cancel=(r.findtext('cdealDay') or r.findtext('cancelDealDay') or '').strip()
  if cancel in ('-',):cancel=''
  # 공장·창고 서비스 전체 집계 (용도별 분류는 명세 검증 후 적용)
  def field(*names):
   return next((r.findtext(n).strip() for n in names if r.findtext(n) and r.findtext(n).strip() not in ('','-')), '')
  def num(*names):
   try:
    v=float(field(*names).replace(',',''));return v if v>0 else None
   except ValueError:return None
  area=num('dealArea','landAr') if kind=='land' else num('landArea','landAr','plottageAr')
  building=num('buildingAr','buildingArea','totalFloorAr','floorArea') if kind=='factory' else None
  amount=num('dealAmount')
  price=amount*3.305785/area if amount and area else None
  result.append({'cancel':cancel,'day':int(r.findtext('dealDay')),'price':price,'building_price':amount*3.305785/building if amount and building else None,'area':area,'building':building,'amount':amount,'district':DISTRICTS.get(region,'기존 화성시'),'locality':field('umdNm','umdName','legalDong') or '미제공','category':field('jimok','landType','buildingUse','buildingUsage') or '미제공','zone':field('landUse','landUseNm','useZone','landUseArea'), 'lot':field('jibun'), 'year':field('buildYear'), 'trade_type':field('dealingGbn'), 'share':field('shareDealingType'), 'fields':sorted({x.tag for x in r})})
 return result
def diagnostic(e):
 if isinstance(e,urllib.error.HTTPError) and e.code==429:return 'HTTP 429 · 요청 제한 · 해당 서비스 추가 호출 중단'
 if isinstance(e,ValueError) and str(e)=='HTTP 429 이후 호출 중단':return str(e)
 if isinstance(e,urllib.error.HTTPError):return 'HTTP '+str(e.code)+' (인증·승인·서비스 주소 또는 서버 상태 확인)'
 if isinstance(e,urllib.error.URLError):return '네트워크 연결 실패 (인터넷·DNS·TLS 확인)'
 if isinstance(e,TimeoutError):return '응답 시간 초과'
 if isinstance(e,ET.ParseError):return 'XML 응답 형식 오류'
 if isinstance(e,json.JSONDecodeError):return 'JSON 응답 형식 오류'
 if isinstance(e,ValueError) and str(e).startswith(('ECOS_KEY 미설정','DATA_GO_KR_KEY 미설정','ECOS 응답 코드:','실거래 API 응답 코드:','통계 항목 불일치','페이지 누락','조회 한도 초과')):return str(e)[:350]
 return '응답 처리 실패: '+type(e).__name__
def archive(out):
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS snapshots (stamp TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  db.execute('INSERT OR REPLACE INTO snapshots VALUES (?,?)',(out['retrieved'],json.dumps(out,ensure_ascii=False)))
def history():
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS snapshots (stamp TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  return [r[0] for r in db.execute('SELECT stamp FROM snapshots ORDER BY stamp DESC LIMIT 365')]
import threading,time
collection_lock=threading.Lock()
KST=datetime.timezone(datetime.timedelta(hours=9))
auto_state={'running':False,'last_attempt':None,'market':'대기','policy':'대기'}
def manual_national_counts():
 # Operator supplies verified official monthly contract-count totals; never infer from local data.
 raw=os.getenv('NATIONAL_COUNTS_JSON','')
 if not raw:return {}
 try:
  import re
  obj=json.loads(raw); result={}
  for k in ('national_land','national_factory'):
   rows=[]; seen=set()
   for r in obj.get(k,[]):
    date=r['date']; count=r['count']; source=r['source']
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',date) or type(count) is not int or count<0 or not isinstance(source,str) or not source.strip() or date in seen:raise ValueError('invalid national counts')
    seen.add(date);rows.append({'date':date,'count':count,'source':source[:300]})
   result[k]=sorted(rows,key=lambda r:r['date'])
  return result
 except (ValueError,TypeError,KeyError,AttributeError):return {}

def industrial_row(r):
 import re
 names=[re.sub(r'\s+','',str(r.get('C'+str(i)+'_NM') or '')) for i in range(1,9)]
 # KOSIS can flatten hierarchy into fewer response dimensions. Only exact national industrial aggregate accepted.
 if names[0]!='전국' or names.count('공업용')!=1:return False
 return all(n in ('','전국','소계','합계','계','건물용도','공업용') for n in names) and names.count('전국')==1

def national_counts(dates):
 import re
 result={}; errors={}; nationwide=None
 key=os.getenv('KOSIS_KEY','').strip()
 for kind,table,items in [('land','DT_408_2006_S0070','13103130732'),('factory','DT_408_2006_S0010','13103114396')]:
  k='national_'+kind
  try:
   if not key:raise ValueError('KOSIS_KEY 미설정')
   query={'orgId':'408','tblId':table,'itmId':items+'T1','objL1':'ALL','objL2':'ALL' if kind=='factory' else '',**{'objL'+str(i):'' for i in range(3,9)},'method':'getList','apiKey':key,'format':'json','jsonVD':'Y','prdSe':'M','newEstPrdCnt':'2'}
   if kind=='factory':
    if nationwide:query['objL1']=nationwide
    query['newEstPrdCnt']='1'
    query['outputFields']='ORG_ID+TBL_ID+OBJ_ID+NM+ITM_ID+ITM_NM+UNIT_NM+PRD_SE+PRD_DE+'
   rows=json.loads(get('https://kosis.kr/openapi/Param/statisticsParameterData.do',query))
   if kind=='factory' and isinstance(rows,list) and rows and 'err' not in rows[0]:
    periods=sorted({str(r.get('PRD_DE','')) for r in rows if re.fullmatch(r'\d{6}',str(r.get('PRD_DE','')))})
    if periods:
     t=datetime.datetime.strptime(periods[-1],'%Y%m').date()-datetime.timedelta(days=1)
     q=dict(query);q.pop('newEstPrdCnt',None);q.update(startPrdDe=t.strftime('%Y%m'),endPrdDe=t.strftime('%Y%m'))
     part=json.loads(get('https://kosis.kr/openapi/Param/statisticsParameterData.do',q))
     if isinstance(part,list) and part and 'err' not in part[0]:rows.extend(part)
   if kind=='factory' and ((isinstance(rows,dict) and str(rows.get('err'))=='31') or (isinstance(rows,list) and rows and str(rows[0].get('err'))=='31')):
    rows=[]
    for offset in range(1,7):
     t=datetime.datetime.now(KST).date().replace(day=1)
     m=(t.year*12+t.month-1-offset); period=f'{m//12}{m%12+1:02}'
     q=dict(query);q.pop('newEstPrdCnt',None);q.update(startPrdDe=period,endPrdDe=period)
     part=json.loads(get('https://kosis.kr/openapi/Param/statisticsParameterData.do',q))
     if isinstance(part,list) and part and 'err' not in part[0]:rows.extend(part)
     if len({r.get('PRD_DE') for r in rows})>=2:break
   if isinstance(rows,dict) or (isinstance(rows,list) and rows and isinstance(rows[0],dict) and 'err' in rows[0]):
    err=rows if isinstance(rows,dict) else rows[0]
    code=str(err.get('err',err.get('code','unknown')))
    code=code if re.fullmatch(r'[A-Za-z0-9_-]{1,24}',code) else 'unknown'
    raise ValueError('KOSIS 오류 코드: '+code)
   if not isinstance(rows,list):raise ValueError('KOSIS 응답 형식 오류')
   clean={}
   def norm(v):return re.sub(r'\s+','',str(v or ''))
   for r in rows:
    if str(r.get('TBL_ID'))!=table or norm(r.get('UNIT_NM')) not in ('필지','필지(필지)') or str(r.get('ITM_ID'))!=items+'T1':continue
    if norm(r.get('C1_NM'))!='전국':continue
    if kind=='land':
     if r.get('C1'):nationwide=str(r['C1'])
     if norm(r.get('C2_NM')) not in ('','소계','합계','계'):continue
    else:
     if not industrial_row(r):continue
    t=str(r.get('PRD_DE',''));v=str(r.get('DT','')).replace(',','')
    if not re.fullmatch(r'\d{4}(0[1-9]|1[0-2])',t) or not re.fullmatch(r'[0-9]+(?:\.0+)?',v):continue
    if t in clean:raise ValueError('중복 분류: 전국 소계 확인 필요')
    clean[t]={'date':t[:4]+'-'+t[4:],'count':int(v.split('.')[0]),'unit':'필지','source':'한국부동산원 · KOSIS '+table+(' · 매매' if kind=='land' else ' · 전체 거래(매매 외 포함 가능)'),'comparable':False}
   if not clean:
    samples=[]
    for r in rows:
     if norm(r.get('C1_NM'))=='전국':
      v=' / '.join(str(r.get('C'+str(i)+'_NM',''))[:30] for i in range(1,9)).strip(' /')+' · '+str(r.get('UNIT_NM',''))[:20]
      if v not in samples:samples.append(v)
    raise ValueError('전국 분류 또는 필지 단위 응답 확인 필요 · '+(' ; '.join(samples[:8]) or '전국 행 없음'))
   result[k]=[clean[t] for t in sorted(clean)]
  except ValueError as e:errors[k]=str(e)[:600] if str(e).startswith(('KOSIS','중복 분류','전국 분류')) else diagnostic(e)
  except Exception as e:errors[k]=diagnostic(e)
 return result,errors

def cached_month(kind,month,region):
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS month_cache (kind TEXT, month TEXT, region TEXT, stamp TEXT, payload TEXT, PRIMARY KEY(kind,month,region))')
  row=db.execute('SELECT stamp,payload FROM month_cache WHERE kind=? AND month=? AND region=?',(kind,month,region)).fetchone()
  return (row[0],json.loads(row[1])) if row else None

def save_month(kind,month,region,stamp,part):
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('INSERT OR REPLACE INTO month_cache VALUES (?,?,?,?,?)',(kind,month,region,stamp,json.dumps(part,ensure_ascii=False)))

def collect_market():
 out={'series':{},'errors':{},'transactions':[],'retrieved':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).isoformat(),'region':('화성시 4개 구 통합' if os.getenv('REGION_CODE','all')=='all' else DISTRICTS[os.getenv('REGION_CODE')])+' (API 관할 검증 필요)' }
 now=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date(); months=[(now.year+(now.month-1-i)//12,(now.month-1-i)%12+1) for i in range(int(os.getenv("MARKET_MONTHS","12")),-1,-1)]; dates=[f'{y}{m:02}' for y,m in months]
 key=os.getenv('ECOS_KEY',''); public=os.getenv('DATA_GO_KR_KEY','')
 for name,code,item in [('base','722Y001','0101000'),]:
  try:
   if not key:raise ValueError('ECOS_KEY 미설정')
   out['series'][name]=ecos(key,code,item,dates[0],dates[-1])
  except Exception as e:out['errors'][name]=diagnostic(e)
 if key:
  extra,extra_errors=finance_extra(key,now,dates[0]);out['series'].update(extra);out['finance_errors']=extra_errors
 else:out['finance_errors']={k:'ECOS_KEY 미설정' for k in ('bond3','bond10','sme','corporate')}
 if out['series'].get('corporate'):out['series']['loan']=out['series']['corporate']
 else:out['errors']['loan']=out['finance_errors'].get('corporate','통계 항목 불일치')
 for kind in ['land','factory']:
  try:
   if not public:raise ValueError('DATA_GO_KR_KEY 미설정')
   data=[]
   selection=os.getenv('REGION_CODE','all'); codes=list(DISTRICTS) if selection=='all' else [selection]
   limited=False
   for month in reversed(dates):
    rows=[]; details=[]; failed=False
    if month<'202602' and selection!='all':
     data.append({'date':month[:4]+'-'+month[4:],'count':None,'amount':None,'source':'구 신설 이전 · 구별 비교 불가','details':[]});continue
    for region in (['41590'] if month<'202602' else codes):
     try:
      cached=cached_month(kind,month,region)
      old_month=month < dates[-3] if len(dates)>=3 else False
      if cached and old_month:
       part=cached[1]; stamp=cached[0]
      else:
       if limited:raise ValueError('HTTP 429 이후 호출 중단')
       part=trade(public,month,kind,region);stamp=out['retrieved'];save_month(kind,month,region,stamp,part)
       time.sleep(1)
      rows.extend(r for r in part if not r['cancel'])
      for r in part: out.setdefault('observed',[]).append(dict(r,month=month[:4]+'-'+month[4:],kind=kind))
      details.append({'region':DISTRICTS.get(region,'기존 화성시'), 'code':region,'count':sum(not r['cancel'] for r in part),'status':'보관 자료 '+stamp[:19] if stamp!=out['retrieved'] else ('응답 수신' if part else '정상 응답 · 유효 거래 0건'),'retrieved':stamp})
      # Validated success code and totalCount=0 are legitimate zero responses.
     except Exception as e:
      if isinstance(e,urllib.error.HTTPError) and e.code==429:limited=True
      if cached:
       part=cached[1];rows.extend(r for r in part if not r['cancel']);details.append({'region':DISTRICTS.get(region,'기존 화성시'),'code':region,'count':sum(not r['cancel'] for r in part),'status':'보관 자료 · '+diagnostic(e),'retrieved':cached[0]})
      else:
       failed=True;details.append({'region':DISTRICTS.get(region,'기존 화성시'),'code':region,'count':None,'status':diagnostic(e)})
    for row in rows:
     out['transactions'].append(dict(row,month=month[:4]+'-'+month[4:],kind=kind,partial=failed))
    bp=[r['building_price'] for r in rows if r['building_price'] is not None]
    prices=[r['price'] for r in rows if r['price'] is not None]
    data.append({'date':month[:4]+'-'+month[4:],'count':None if failed else len(rows),'amount':sum(r['amount'] for r in rows) if not failed and all(r['amount'] is not None for r in rows) else None,'price':statistics.median(prices) if prices and not failed else None,'price_samples':len(prices),'building_price':statistics.median(bp) if bp and not failed else None,'building_samples':len(bp),'source':'국토교통부 실거래 API (잠정 집계)','details':details,'cached':any(x.get('retrieved') and x['retrieved']!=out['retrieved'] for x in details),'oldest_retrieved':min((x['retrieved'] for x in details if x.get('retrieved')),default=out['retrieved'])})
   out['series'][kind]=sorted(data,key=lambda r:r['date'])
  except Exception as e:out['errors'][kind]=diagnostic(e)
 national, national_errors=national_counts(dates);out['series'].update(national);out['national_errors']=national_errors
 try:
  track(out)
  archive(out)
 except Exception:out['archive_error']='로컬 저장 실패'
 return out

def track(out):
 import hashlib,collections
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, payload TEXT, first_seen TEXT, cancelled TEXT)')
  db.execute('CREATE TABLE IF NOT EXISTS coverage (scope TEXT PRIMARY KEY)')
  db.execute('CREATE TABLE IF NOT EXISTS events (stamp TEXT, kind TEXT, payload TEXT)')
  groups=collections.defaultdict(list)
  for r in out.get('observed',[]):groups[(r['kind'],r['month'],r['district'])].append(r)
  for (kind,month,district),rows in groups.items():
   scope='|'.join((kind,month,district)); baseline=db.execute('SELECT 1 FROM coverage WHERE scope=?',(scope,)).fetchone()
   counts=collections.Counter()
   for r in sorted(rows,key=lambda r:bool(r.get('cancel'))):
    identity=json.dumps([r.get(k) for k in ('kind','month','district','day','locality','lot','category','area','building','amount','share','trade_type')],ensure_ascii=False)
    counts[identity]+=1; key=hashlib.sha256((identity+'|'+str(counts[identity])).encode()).hexdigest()
    old=db.execute('SELECT cancelled FROM observations WHERE id=?',(key,)).fetchone(); cancel=r.get('cancel',''); payload=json.dumps(r,ensure_ascii=False)
    event='해제 표시 최초 확인' if cancel and (not old or not old[0]) else '새로 발견된 거래 후보' if baseline and not old and not cancel else None
    if event:db.execute('INSERT INTO events VALUES (?,?,?)',(out['retrieved'],event,payload))
    db.execute('INSERT INTO observations VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,cancelled=excluded.cancelled',(key,payload,out['retrieved'],cancel))
   db.execute('INSERT OR IGNORE INTO coverage VALUES (?)',(scope,))
def changes():
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS events (stamp TEXT, kind TEXT, payload TEXT)')
  return [dict(json.loads(p),seen=t,event=k) for t,k,p in db.execute('SELECT stamp,kind,payload FROM events ORDER BY stamp DESC LIMIT 200')]
def latest():
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS snapshots (stamp TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  for (payload,) in db.execute('SELECT payload FROM snapshots ORDER BY stamp DESC'):
   d=json.loads(payload)
   if not d.get('errors') and not d.get('national_errors') and all(d.get('series',{}).get(k) and all(r.get('count') is not None for r in d['series'][k]) for k in ('land','factory')):return d
 return None

def latest_attempt():
 with sqlite3.connect('market_history.sqlite3') as db:
  db.execute('CREATE TABLE IF NOT EXISTS snapshots (stamp TEXT PRIMARY KEY, payload TEXT NOT NULL)')
  row=db.execute('SELECT payload FROM snapshots ORDER BY stamp DESC LIMIT 1').fetchone()
  return json.loads(row[0]) if row else None

def display_attempt():
 d=latest_attempt()
 if not d:return d
 d['fallback']={}
 with sqlite3.connect('market_history.sqlite3') as db:
  for (payload,) in db.execute('SELECT payload FROM snapshots ORDER BY stamp DESC LIMIT 100'):
   old=json.loads(payload)
   if old.get('region')!=d.get('region'):continue
   for k in ('land','factory','national_land','national_factory','base'):
    current=d.get('series',{}).get(k,[])
    prior=old.get('series',{}).get(k,[])
    if k in ('land','factory'):
     target=(datetime.datetime.now(KST).date().replace(day=1)-datetime.timedelta(days=1)).strftime('%Y-%m')
     if any(r.get('date')==target and r.get('count') is not None for r in current):continue
     if not any(r.get('date')==target and r.get('count') is not None for r in prior):continue
    elif current:continue
    if prior and k not in d['fallback']:d['fallback'][k]={'rows':prior,'retrieved':old.get('retrieved')}
 return d

def health_report():
 d=latest_attempt() or {}; series=d.get('series',{}); errors={**d.get('errors',{}),**d.get('finance_errors',{}),**d.get('national_errors',{})}
 items=[]
 for k in ('base','loan','bond3','bond10','sme','corporate','land','factory','national_land','national_factory'):
  rows=series.get(k,[]); valid=[r for r in rows if r.get('count' if k in ('land','factory','national_land','national_factory') else 'value') is not None]
  failures=[x for r in rows for x in r.get('details',[]) if x.get('count') is None]
  items.append({'id':k,'status':'오류' if k in errors else '부분 조회' if rows and (len(valid)<len(rows) or any(r.get('cached') for r in rows)) else '수신 완료' if valid else '미조회','detail':errors.get(k) or ('지역별 실패 '+str(len(failures))+'건: '+ '; '.join(sorted({str(x.get('region'))+' '+str(x.get('status')) for x in failures}))[:500] if failures else ''),'valid':len(valid),'total':len(rows),'date':valid[-1].get('date') if valid else None})
 return {'retrieved':d.get('retrieved'),'items':items,'ecos':bool(os.getenv('ECOS_KEY')),'public':bool(os.getenv('DATA_GO_KR_KEY')),'kosis':bool(os.getenv('KOSIS_KEY')),'hosted':bool(os.getenv('PORT')),'auto':dict(auto_state)}

def scheduler():
 last_run=0
 while True:
  now=datetime.datetime.now(KST); day=now.date().isoformat()
  if auto_state['last_attempt']!=day:
   auto_state.update(running=True,last_attempt=day)
   try:
    if os.getenv('ECOS_KEY') or os.getenv('DATA_GO_KR_KEY'):
     with collection_lock: d=collect_market()
     auto_state['market']='완료' if not d.get('errors') and not d.get('national_errors') and all(d.get('series',{}).get(k) and all(r.get('count') is not None for r in d['series'][k]) for k in ('land','factory')) else '부분 조회 또는 오류'
    else:auto_state['market']='인증키 등록 대기'
    with collection_lock: result=policy.collect()
    auto_state['policy']='기관별 결과 확인 필요 · '+str(len(result['items']))+'건 보관'
   except Exception as e:auto_state['policy']='수집 오류: '+type(e).__name__
   finally:auto_state['running']=False;last_run=time.monotonic()
  time.sleep(30)

class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(Path(__file__).resolve().parent),**kwargs)
 def log_message(self,*args): pass
 def end_headers(self):
  self.send_header("Cache-Control","no-store")
  super().end_headers()
 def do_POST(self):
  if os.getenv('PORT') or self.path!='/api/config' or self.headers.get('Origin')!='http://127.0.0.1:8769':self.send_error(403);return
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<4096:raise ValueError()
   d=json.loads(self.rfile.read(n)); region=d.get('region','all')
   if region not in ('all',*DISTRICTS):raise ValueError()
   for field,env in [('ecos','ECOS_KEY'),('public','DATA_GO_KR_KEY')]:
    if d.get(field):os.environ[env]=urllib.parse.unquote(d[field].strip())
   os.environ['REGION_CODE']=region
   months=int(d.get('months',6))
   if months not in (3,6,12):raise ValueError()
   os.environ['MARKET_MONTHS']=str(months)
   if auto_state['market']=='인증키 등록 대기':auto_state['last_attempt']=None
   self.send_response(200);self.end_headers();self.wfile.write(b'OK')
  except Exception:self.send_error(400)

 def do_GET(self):
  if self.path in ('/api/diagnostics','/api/attempt'):
   body=json.dumps(health_report() if self.path=='/api/diagnostics' else display_attempt(),ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(body);return
  if self.path=='/api/changes':
   body=json.dumps(changes(),ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(body);return
  if self.path=='/health':
   self.send_response(200);self.end_headers();self.wfile.write(b'OK');return
  if os.getenv('PORT') and self.path in ('/api/market','/api/policy'):
   self.send_error(403,'Hosted mode uses scheduled collection');return
  if self.path in ('/api/latest','/api/auto'):
   body=json.dumps(latest() if self.path=='/api/latest' else auto_state,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(body);return
  if self.path in ('/api/policy','/api/policy/saved'):
   try:
    with collection_lock: result=policy.collect() if self.path=='/api/policy' else {'items':policy.saved(),'statuses':[]}
    body=json.dumps(result,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(body)
   except Exception:self.send_error(500)
   return
  if self.path=='/api/history':
   body=json.dumps(history()).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body);return
  if self.path not in ('/api/market','/api/status','/','/index.html'):self.send_error(404);return
  if self.path=='/api/status':
   body=json.dumps({'ecos':bool(os.getenv('ECOS_KEY')),'public':bool(os.getenv('DATA_GO_KR_KEY')),'region':os.getenv('REGION_CODE','all'),'kosis':bool(os.getenv('KOSIS_KEY')),'hosted':bool(os.getenv('PORT'))}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(body);return
  if self.path!='/api/market':return super().do_GET()
  with collection_lock: out=collect_market()
  body=json.dumps(out,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(body)
if __name__=='__main__':
 port=int(os.getenv('PORT','8769')); server=ThreadingHTTPServer(('0.0.0.0' if os.getenv('PORT') else '127.0.0.1',port),Handler)
 import webbrowser, threading
 print('TOP Finance V5.3.2 | http://127.0.0.1:8769',flush=True)
 if not os.getenv('PORT'):threading.Timer(0.5, lambda: webbrowser.open('http://127.0.0.1:8769')).start()
 threading.Thread(target=scheduler,daemon=True).start()
 server.serve_forever()
