"""B1 targeted tests: actual TCP/TLS, concurrent writes, audit, browser via bridge when needed."""
import concurrent.futures as cf, tempfile, threading, time, json, ssl, subprocess, socket, sqlite3, urllib.request, urllib.error, http.cookiejar, uuid, statistics, collections, os, re, asyncio
from pathlib import Path
import uvicorn
from server import Store, Fault, create_app
from infrastructure import OperationalApp, snapshot, restore, checksum
from hardening import require_release_dependencies, singleton_headers, domain_issues
from backup_db import backup
import identity
BASE=Path(__file__).resolve().parent
count=0

def check(label,condition):
 global count
 assert condition,label
 count+=1; print('PASS',label,flush=True)

def failure(fn,status):
 try:fn()
 except Fault as e:return e.status==status
 return False

class Client:
 def __init__(self,origin,ctx):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,headers=None,raw=None,api=True):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':uuid.uuid4().hex};h.update(headers or {})
  req=urllib.request.Request(self.origin+('/widget-api/v1' if api else '')+path,method=method,data=raw if raw is not None else json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=30)
  except urllib.error.HTTPError as e:r=e
  with r:
   b=r.read();return r.status,json.loads(b) if 'application/json' in r.headers.get('Content-Type','') else b,{k.lower():v for k,v in r.headers.items()}
 def login(self,email,pw):
  r=self.call('/login','POST',{'email':email,'password':pw}); assert r[0]==200,r;self.csrf=self.call('/snapshot')[1]['csrf']

def stat_sample(sample,seconds):
 times=sorted(x[1] for x in sample)
 return {'requests':len(sample),'seconds':round(seconds,3),'rps':round(len(sample)/seconds,2),'p50_ms':round(statistics.median(times),2),'p95_ms':round(times[int(.95*len(times))-1],2),'max_ms':round(max(times),2),'status':dict(collections.Counter(str(x[0]) for x in sample))}

with tempfile.TemporaryDirectory() as td:
 root=Path(td);db=root/'vynt.db';s=Store(db);pw='test-password-B1-2026!'
 # Seed a saturated account, then attempt repeatedly from another IP.
 saturated='saturated@example.test'
 for _ in range(8):assert failure(lambda:s.login({'email':saturated,'password':'wrong'},'seed',None),401)
 for _ in range(30):assert failure(lambda:s.login({'email':saturated,'password':'wrong'},'other',None),429)
 check('Login: IP continua contabilizado quando conta já bloqueada',failure(lambda:s.login({'email':'different@example.test','password':'wrong'},'other',None),429))
 with s.conn() as c:check('Login: contador por IP limitado e persistente',c.execute("SELECT count FROM login_limits WHERE key='ip:other'").fetchone()[0]==30)
 for _ in range(6):identity.limit(s,'seed','test@example.test','issue',Fault)
 for _ in range(40):assert failure(lambda:identity.limit(s,'other','test@example.test','issue',Fault),429)
 check('Identity: IP bloqueado mesmo com e-mail diferente',failure(lambda:identity.limit(s,'other','other@example.test','issue',Fault),429))
 with s.conn() as c:check('Identity: contador persistente',c.execute('SELECT count FROM identity_limits WHERE key=?',('issue:ip:'+identity.digest('other'),)).fetchone()[0]==40)
 def attempt(_):return failure(lambda:identity.limit(s,'race','test@example.test','issue',Fault),429)
 with cf.ThreadPoolExecutor(max_workers=12) as ex:rr=list(ex.map(attempt,range(48)))
 with s.conn() as c:check('48 rejeições concorrentes não perdem incrementos',all(rr) and c.execute('SELECT count FROM identity_limits WHERE key=?',('issue:ip:'+identity.digest('race'),)).fetchone()[0]==40)
 check('Cabeçalho Host duplicado recusado',not singleton_headers([(b'host',b'a'),(b'host',b'b')]))
 check('Cabeçalho CSRF duplicado recusado',not singleton_headers([(b'x-widget-csrf',b'a'),(b'x-widget-csrf',b'b')]))
 # Exercise gate independently of which dependencies are installed (local or production candidate).
 from unittest.mock import patch
 from hardening import RELEASE_FLOORS
 old={'starlette':'0.50.0','Pillow':'12.3.0','cryptography':'46.0.4'}
 with patch('hardening.version',side_effect=lambda n:old[n]):
  try:require_release_dependencies();raise AssertionError('gate aberto')
  except RuntimeError as e:check('Gate recusa três dependências antigas',all(n in str(e) for n in old))
 with patch('hardening.version',side_effect=lambda n:'.'.join(map(str,RELEASE_FLOORS[n]))):
  require_release_dependencies();check('Gate aceita versões candidatas simuladas; não comprova compatibilidade',True)
 # 2,400 actual synthetic records across 24 accounts; data inserted as fixtures, not claimed as API publications.
 with s.conn() as c:
  c.execute('BEGIN IMMEDIATE');hashed=__import__('server').PH.hash(pw)
  for i in range(24):
   uid=c.execute('INSERT INTO users(email,password) VALUES(?,?)',(f'load{i}@example.test',hashed)).lastrowid
   c.executemany('INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(?,?,?,?,?,?)',[(uid,f'Produto sintético {i:02d} {j:03d}',10000+i*100+j,'Palmas',['Casa','Eletrônicos','Moda'][j%3],'Novo') for j in range(100)])
  # favorites in volume, including outside returned page
  c.execute('INSERT INTO favorites(user_id,listing_id) SELECT 1,id FROM listings WHERE id%3=0')
  check('2.400 anúncios e 2.400 variantes consistentes',c.execute('SELECT count(*) FROM listings').fetchone()[0]==2400 and not domain_issues(c))
 cert=root/'local.crt';pk=root/'local.key';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(pk),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(256);origin=f'https://127.0.0.1:{port}';ctx=ssl.create_default_context(cafile=str(cert));app=OperationalApp(db,origin);srv=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False,ssl_certfile=str(cert),ssl_keyfile=str(pk),proxy_headers=False,lifespan='off',limit_concurrency=48));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  g=Client(origin,ctx);a=Client(origin,ctx);b=Client(origin,ctx);a.login('load0@example.test',pw);b.login('load1@example.test',pw)
  z=g.call('/snapshot');check('Catálogo real TLS, 2.400 resultados, 100 páginas',z[0]==200 and z[1]['total']==2400 and z[1]['pages']==100)
  check('Cabeçalhos de isolamento adicionais',z[2]['cross-origin-resource-policy']=='same-origin' and 'camera=()' in z[2]['permissions-policy'])
  check('Favoritos da página e total individual',a.call('/snapshot')[1]['favorite_total']==800 and len(a.call('/snapshot')[1]['favorites'])==8 and b.call('/snapshot')[1]['favorite_total']==0)
  check('Busca e categoria em página distante',g.call('/snapshot?q=sintetico&category=Casa&page=20')[1]['total']==816)
  check('Exportação privada de dados em catálogo maior',a.call('/privacy/export')[1]['account']['email']=='load0@example.test' and g.call('/privacy/export')[0]==401 and 'load1@example.test' not in json.dumps(a.call('/privacy/export')[1]))
  # Raw HTTP TLS request: duplicate security header; no reliance on client normalization.
  def raw_request(data):
   with socket.create_connection(('127.0.0.1',port),timeout=15) as tcp,ctx.wrap_socket(tcp,server_hostname='127.0.0.1') as tls:
    tls.settimeout(15);tls.sendall(data);return tls.recv(8192)
  host=f'127.0.0.1:{port}'.encode()
  bad=raw_request(b'GET /widget-api/v1/snapshot HTTP/1.1\r\nHost: '+host+b'\r\nOrigin: https://a.example\r\nOrigin: https://b.example\r\nConnection: close\r\n\r\n')
  check('TLS real: origem duplicada recusada',b' 400 ' in bad.split(b'\r\n')[0])
  check('JSON excessivo recusado sem efeitos',g.call('/login','POST',raw=b'x'*16385)[0]==413)
  # One actual slow body; timeout must release request without executing operation.
  slow=raw_request(b'POST /widget-api/v1/login HTTP/1.1\r\nHost: '+host+b'\r\nOrigin: '+origin.encode()+b'\r\nContent-Type: application/json\r\nContent-Length: 50\r\nConnection: close\r\n\r\n{')
  check('TLS real: corpo incompleto encerra com 408',b' 408 ' in slow.split(b'\r\n')[0])
  # Real reservation, then verify consistency and corrupt only a disposable copy.
  lid=1;vid=a.call('/trade/listings/1')[1]['variants'][0]['id'];r=b.call('/trade/offers','POST',{'listing_id':lid,'variant_id':vid,'quantity':1,'unit_cents':9000});assert r[0]==200,r;oid=r[1]['id'];rev=a.call('/trade/offers/'+str(oid))[1]['offer']['revision'];assert a.call('/trade/offers/'+str(oid),'PUT',{'revision':rev,'action':'accept'})[0]==200
  with s.conn() as c:check('Reserva real satisfaz cinco invariantes comerciais',not domain_issues(c))
  snap=snapshot(db,root/'backups');restored=restore(snap,root/'restored.db',checksum(snap));
  with Store(restored).conn() as c:check('Restauração íntegra preserva reserva e revoga sessões',not domain_issues(c) and c.execute('SELECT reserved FROM trade_stock WHERE id=?',(vid,)).fetchone()[0]==1 and c.execute('SELECT count(*) FROM sessions').fetchone()[0]==0)
  with Store(restored).conn() as c:c.execute('UPDATE trade_variants SET on_hand=0 WHERE id=?',(vid,));check('Invariante detecta estoque negativo lógico e histórico incompatível',set(domain_issues(c))>={'over_reserved','stock_history_mismatch'})
  try:backup(restored,root/'rejected.db');raise AssertionError('backup inconsistente aceito')
  except ValueError:check('Backup com estoque inconsistente recusado sem arquivo final',not (root/'rejected.db').exists())
  # Larger mixed read and write traffic using authenticated sessions and 24 concurrent workers.
  clients=[Client(origin,ctx) for _ in range(10)]
  for i,c in enumerate(clients):c.login(f'load{i+2}@example.test',pw)
  reads=['/snapshot?limit=24','/snapshot?category=Casa&page=12','/snapshot?q=sintetico&sort=asc&page=50','/snapshot?sort=desc&page=75']
  def read(i):
   start=time.perf_counter();r=Client(origin,ctx).call(reads[i%4]);return r[0],(time.perf_counter()-start)*1000
  # unique favorite rows for each write; sessions per client not shared across workers, cookie read only
  def write(i):
   c=clients[i%10];target=100+i;start=time.perf_counter();r=c.call(f'/favorites/{target}','PUT',{});return r[0],(time.perf_counter()-start)*1000
  for _ in range(8):read(0)
  start=time.perf_counter()
  with cf.ThreadPoolExecutor(max_workers=24) as ex:sample=list(ex.map(read,range(1600)))
  readstats=stat_sample(sample,time.perf_counter()-start);check('Carga TLS: 1.600 leituras concorrentes sem falha',readstats['status']=={'200':1600})
  start=time.perf_counter()
  with cf.ThreadPoolExecutor(max_workers=24) as ex: mixed=list(ex.map(lambda i:write(i//4) if i%4==0 else read(i),range(480)))
  mixedstats=stat_sample(mixed,time.perf_counter()-start);check('Carga mista: 480 requisições sem falha',mixedstats['status']=={'200':480})
  with s.conn() as c:check('120 escritas mistas persistidas e integridade mantida',c.execute('SELECT count(*) FROM favorites').fetchone()[0]==920 and not domain_issues(c) and not c.execute('PRAGMA foreign_key_check').fetchone())
  stats={'catalog_records':2400,'concurrency':24,'read':readstats,'mixed_360_reads_120_writes':mixedstats,'environment':'loopback TLS; Uvicorn OperationalApp; no Caddy/Docker; synthetic fixtures'};(BASE/'b2-load-results.json').write_text(json.dumps(stats,indent=2));print('LOAD',json.dumps(stats),flush=True)
  # Real Chromium rendering. Use bridge only if native network blocked.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844},ignore_https_errors=True);mode='native';errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   try:page.goto(origin,timeout=5000);page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')",timeout=5000)
   except Exception as e:
    print('BLOCKED native browser',str(e)[:180],flush=True);mode='bridge';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.on('pageerror',lambda e:errors.append(str(e)))
    bridge=Client(origin,ctx)
    def transport(_,x):
     code,body,_=bridge.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':code,'body':body}
    page.expose_binding('b1Transport',transport)
    stub="""<script>const store=new Map([['vynt-widget-fav','[1]'],['vynt-widget-radarform','{\"want\":\"private\"}'],['vynt-widget-sellform','{\"title\":\"private\"}'],['vynt-widget-theme','dark']]);Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.b1Transport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1));page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   check('Interface: título Beta e idioma pt-BR',page.title()=='VYNT — Beta B2' and page.locator('html').get_attribute('lang')=='pt-BR')
   check('Interface: dados comerciais legados removidos',page.evaluate("['vynt-widget-fav','vynt-widget-radarform','vynt-widget-sellform'].every(k=>localStorage.getItem(k)===null)"))
   page.keyboard.press('Tab');check('Acessibilidade: primeiro Tab alcança atalho para catálogo',page.evaluate("document.activeElement.classList.contains('b1-skip')"));page.keyboard.press('Enter');check('Acessibilidade: atalho move foco para título do catálogo',page.evaluate("document.activeElement.id==='catalogtitle'"))
   page.locator('#query').focus();check('Acessibilidade: indicador de foco visível',page.locator('#query').evaluate("e=>getComputedStyle(e).outlineStyle==='solid' && parseFloat(getComputedStyle(e).outlineWidth)>=3"))
   for width in (320,390,768,1024,1440):
    page.set_viewport_size({'width':width,'height':844});assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),width
   check('Interface: cinco larguras sem overflow horizontal',True)
   page.set_viewport_size({'width':390,'height':844});page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(BASE/'b2-mobile.png'));check('Interface: sem erros JavaScript',not errors);browser.close();print('UI',mode,flush=True)
 finally:srv.should_exit=True;th.join(10)
print('TOTAL',count,flush=True)
