"""Host-side Caddy smoke and load over real TLS; fixed loopback target, synthetic only."""
import base64,concurrent.futures as cf,http.client,json,os,random,socket,ssl,sys,threading,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_gateway import fixture,stats
import sys as _sys
_sys.path.insert(0,str(Path(__file__).resolve().parents[1]));import admin_mfa
ORIGIN='https://vynt.test';HOST='vynt.test';PW='synthetic-password-only-B3!';AUTH='Basic '+base64.b64encode(('pilot:'+os.environ['VYNT_CERT_PILOT_PASSWORD']).encode()).decode();ctx=ssl.create_default_context(cafile=sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True);count=0

def check(label,ok):
 global count
 if not ok:raise AssertionError(label)
 count+=1;print('PASS',label,flush=True)
class Client:
 def __init__(self):self.cookie='';self.csrf=''
 def call(self,path,method='GET',data=None,headers=None,authorized=True,api=True,context=ctx):
  con=http.client.HTTPSConnection(HOST,443,context=context,timeout=20);con._create_connection=lambda addr,timeout=20,source_address=None:socket.create_connection(('127.0.0.1',443),timeout,source_address)
  try:
   h={'Origin':ORIGIN,'Content-Type':'application/json','Cookie':self.cookie,'X-Widget-CSRF':self.csrf,'Idempotency-Key':uuid.uuid4().hex}
   if authorized:h['Authorization']=AUTH
   h.update(headers or {});con.request(method,('/widget-api/v1' if api else '')+path,body=json.dumps(data) if data is not None else None,headers=h);r=con.getresponse();raw=r.read();cookie=r.getheader('Set-Cookie')
   if cookie:self.cookie=cookie.split(';',1)[0]
   return r.status,json.loads(raw) if 'application/json' in r.getheader('Content-Type','') else raw,{k.lower():v for k,v in r.getheaders()}
  finally:con.close()
 def login(self,i,otp=None):
  d={'email':f'cert{i}@example.test','password':PW}
  if otp is not None:d['otp']=otp
  r=self.call('/login','POST',d)
  if r[0]==200:self.csrf=self.call('/snapshot')[1]['csrf']
  return r
if len(sys.argv)>3 and sys.argv[3]=='restart':
 c=Client();check('Catálogo persistente após restart',c.call('/snapshot')[1]['total']==2399);check('Login após restart',c.login(0)[0]==200);check('Favoritos persistentes após restart',c.call('/snapshot')[1]['favorite_total']==10);print('TOTAL',count);sys.exit()
g=Client();check('Caddy TLS confiável e catálogo de 2400 itens',g.call('/snapshot')[1]['total']==2400)
check('Caddy exige autenticação piloto',g.call('/snapshot',authorized=False)[0]==401)
check('Rotas internas bloqueadas no Caddy',g.call('/ops/metrics',api=False)[0]==404 and g.call('/health/ready',api=False)[0]==404)
try:g.call('/snapshot',context=ssl.create_default_context());raise AssertionError('CA local indevidamente confiada')
except ssl.SSLCertVerificationError:check('TLS não aceito sem CA',True)
a,b=Client(),Client();check('Login usuários independentes',a.login(0)[0]==200 and b.login(1)[0]==200 and a.csrf!=b.csrf)
check('Origem cruzada bloqueada',a.call('/favorites/500','PUT',{},headers={'Origin':'https://other.example.test'})[0]==403)
check('MFA obrigatório no container',Client().login(23)[0]==401)
otp=admin_mfa.totp(b'B3certificationONLY!',int(time.time())//30);admins=[Client(),Client()]
with cf.ThreadPoolExecutor(max_workers=2) as ex:rs=list(ex.map(lambda c:c.login(23,otp),admins))
check('TOTP simultâneo apenas uma sessão',sorted(r[0] for r in rs)==[200,401]);admin=admins[0] if rs[0][0]==200 else admins[1];check('Shield acessível só ao administrador',admin.call('/shield/panel?scope=queue')[0]==200 and a.call('/shield/panel?scope=queue')[0]==403)
vid=a.call('/trade/listings/1')[1]['variants'][0]['id'];r=b.call('/trade/offers','POST',{'listing_id':1,'variant_id':vid,'quantity':1,'unit_cents':9000});assert r[0]==200,r[0];oid=r[1]['id'];rev=a.call('/trade/offers/'+str(oid))[1]['offer']['revision'];check('Reserva pelo Caddy',a.call('/trade/offers/'+str(oid),'PUT',{'revision':rev,'action':'accept'})[0]==200)
clients=[a,b]+[Client() for _ in range(10)]
for i in range(2,12):assert clients[i].login(i)[0]==200
paths=['/snapshot?limit=24','/snapshot?category=Casa&page=12','/snapshot?q=sintetico&sort=asc&page=20','/snapshot?q=sao%20luis&sort=desc&page=25'];lock=threading.Lock()
def work(i):
 start=time.perf_counter()
 if i<8:
  kind='upload'
  with lock:r=a.call(f'/listings/{2+i}/photos','POST',{'image':fixture(20+i)})
 elif i<128:kind='favorite';r=clients[i%12].call(f'/favorites/{500+i}','PUT',{})
 elif i<248:kind='thumbnail';r=Client().call(f'/photos/{1+i%480}/thumb')
 elif i<288:kind='full_image';r=Client().call(f'/photos/{1+i%480}/full')
 else:kind='catalog';r=(clients[i%12] if i%3==0 else Client()).call(paths[i%4])
 return kind,r[0],(time.perf_counter()-start)*1000
order=list(range(768));random.Random(2026).shuffle(order);start=time.perf_counter()
with cf.ThreadPoolExecutor(max_workers=24) as e:rows=list(e.map(work,order))
elapsed=time.perf_counter()-start;d={'environment':'Docker Compose + Caddy TLS local; synthetic','catalog_records':2400,'initial_photos':480,'concurrency':24,'all':stats(rows,elapsed),'by_kind':{k:stats([r for r in rows if r[0]==k],elapsed) for k in sorted(set(r[0] for r in rows))}};(out/'compose-load.json').write_text(json.dumps(d,indent=2));check('768 respostas HTTP 200',d['all']['status']=={'200':768});check('Meta P95 no Caddy',max(d['all']['p95_ms'],d['by_kind']['catalog']['p95_ms'])<1000);print('TOTAL',count)
