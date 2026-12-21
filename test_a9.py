"""A9 local real TLS/HTTP, SQLite, concurrent clients, outbox restart, operational tests."""
import concurrent.futures as cf, tempfile, threading, time, json, os, ssl, subprocess, socket, sqlite3, urllib.request, urllib.error, http.cookiejar, uuid, logging, statistics, contextlib, io
from pathlib import Path
import uvicorn
from cryptography.fernet import Fernet
from infrastructure import OperationalApp, ready, snapshot, restore, checksum, secret, settings, mail_status, smtp_transport
from server import Store, Fault
from outbox import DurableMailer
import identity, shield
BASE=Path(__file__).resolve().parent
count=0
def check(label,condition):
 global count
 assert condition,label
 count+=1;print('PASS',label,flush=True)
def raises(fn,exc):
 try:fn()
 except exc:return True
 return False
class Client:
 def __init__(self,origin,context):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=context),urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,headers=None,api=True):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':uuid.uuid4().hex};h.update(headers or {})
  req=urllib.request.Request(self.origin+('/widget-api/v1' if api else '')+path,method=method,data=json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=15)
  except urllib.error.HTTPError as e:r=e
  with r:
   raw=r.read();return r.status,json.loads(raw) if 'application/json' in r.headers.get('Content-Type','') else raw,{k.lower():v for k,v in r.headers.items()}
 def login(self,email,pw):
  r=self.call('/login','POST',{'email':email,'password':pw});self.csrf=self.call('/snapshot')[1]['csrf'];return r
 def post(self,path,body):return self.call(path,'POST',body)
with tempfile.TemporaryDirectory() as td:
 root=Path(td);db=root/'live.db';key=Fernet.generate_key();mailer=DurableMailer(key);store=Store(db,mailer);pw='test-password-A9-2026!';email='seller@example.test';store.add_user(email,pw);store.add_user('buyer@example.test',pw)
 # Explicit v8 -> v9 migration, existing rows preserved.
 with store.conn() as c:
  c.execute('DROP TRIGGER catalog_search_invalidate');c.execute('DROP TABLE catalog_search')
  for t in ('admin_mfa_sessions','admin_mfa_events','admin_mfa'):c.execute('DROP TABLE '+t)
  for idx in ('catalog_status_category_price','catalog_status_category_id'):c.execute('DROP INDEX '+idx)
  c.execute('DROP TABLE mail_outbox');c.execute('DROP TABLE mail_stats');c.execute('PRAGMA user_version=8')
 store=Store(db,mailer)
 with store.conn() as c:check('Migração v8→v10 preserva contas',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT count(*) FROM users').fetchone()[0]==2)
 check('Readiness falha em banco ausente',not ready(root/'absent.db'))
 check('Readiness saudável e limite de disco',ready(db) and not ready(db,10**20))
 sec=root/'secret';sec.write_text('abc');sec.chmod(0o644);check('Segredo permissivo recusado',raises(lambda:secret(sec),ValueError));sec.chmod(0o600);check('Segredo privado lido',secret(sec)=='abc')
 saved=os.environ.copy()
 try:
  os.environ.update(VYNT_ORIGIN='http://example.test',VYNT_DB=str(db),VYNT_SMTP_HOST='');check('Produção recusa HTTP',raises(settings,ValueError))
  os.environ['VYNT_ORIGIN']='https://example.test';check('Configuração HTTPS sem SMTP é explícita',settings()[2] is None)
  os.environ['VYNT_SMTP_HOST']='smtp.example.test';check('SMTP parcial falha na inicialização',raises(settings,(KeyError,ValueError,FileNotFoundError)))
 finally:os.environ.clear();os.environ.update(saved)
 # Real TLS with a local self-signed certificate, verified by the test client.
 crt=root/'cert.pem';pk=root/'key.pem';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1','-keyout',str(pk),'-out',str(crt)],check=True,capture_output=True)
 ctx=ssl.create_default_context(cafile=str(crt));sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);origin=f'https://127.0.0.1:{sock.getsockname()[1]}';metric='local-test-metrics-key-01234567890123456789';app=OperationalApp(db,origin,mailer,metric);logs=io.StringIO();handler=logging.StreamHandler(logs);logger=logging.getLogger('vynt.ops');logger.addHandler(handler);logger.setLevel(logging.INFO)
 srv=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=False,lifespan='off',ssl_certfile=str(crt),ssl_keyfile=str(pk),access_log=False));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(200):
   if srv.started:break
   time.sleep(.02)
  assert srv.started
  g=Client(origin,ctx);a=Client(origin,ctx);b=Client(origin,ctx)
  check('TLS real com certificado local verificado',g.call('/health/live',api=False)[0]==200)
  check('CA desconhecida rejeita certificado de teste',raises(lambda:Client(origin,ssl.create_default_context()).call('/health/live',api=False),urllib.error.URLError))
  check('Health readiness via HTTPS',g.call('/health/ready',api=False)[0]==200)
  check('Host falso bloqueado',g.call('/health/live',api=False,headers={'Host':'evil.example'})[0]==400)
  check('Método inválido no health check',g.call('/health/live','POST',{},api=False)[0]==405)
  check('Métricas privadas sem token',g.call('/ops/metrics',api=False)[0]==404)
  check('Métricas privadas com token errado',g.call('/ops/metrics',api=False,headers={'Authorization':'Bearer wrong'})[0]==404)
  logged=a.login(email,pw);cookie=logged[2].get('set-cookie','');check('Login TLS: cookie __Host, Secure, HttpOnly, SameSite',logged[0]==200 and '__Host-vynt_alpha' in cookie and 'Secure' in cookie and 'HttpOnly' in cookie and 'samesite=strict' in cookie.lower())
  check('HSTS e CSP em resposta HTTPS',logged[2].get('strict-transport-security')=='max-age=31536000' and 'sha256-' in logged[2].get('content-security-policy',''))
  check('Origem cruzada rejeitada',g.call('/identity/register/request','POST',{'email':'cross@example.test'},headers={'Origin':'https://evil.example'})[0]==403)
  check('Conta independente autenticada',b.login('buyer@example.test',pw)[0]==200)
  # Durable issue with concurrent requests; no transport invoked by HTTP.
  address='new@example.test'
  def issue(_):return Client(origin,ctx).post('/identity/register/request',{'email':address})[0]
  with cf.ThreadPoolExecutor(max_workers=5) as pool:codes=list(pool.map(issue,range(5)))
  with store.conn() as c:
   rows=c.execute('SELECT * FROM mail_outbox').fetchall();token=c.execute('SELECT token_hash FROM identity_tokens WHERE email=?',(address,)).fetchone()[0]
   check('Cinco solicitações concorrentes: um token e uma fila',codes==[200]*5 and len(rows)==1 and rows[0]['token_hash']==token)
   payload=rows[0]['payload'];plain=json.loads(Fernet(key).decrypt(payload));check('Payload cifrado, código não armazenado em claro',plain[0]==address and plain[2].encode() not in payload and address.encode() not in payload and identity.digest(plain[2])==token)
  check('Fila permanece após reconstrução da instância Store',mail_status(db)['pending']==1 and Store(db,DurableMailer(key)) is not None)
  t=int(time.time());captured=[]
  def transport_fail(*args):raise OSError('simulated-local-transport-error')
  check('Falha no transporte local gera retry persistente',DurableMailer(key).work_once(Store(db),transport_fail,t)=='retry' and mail_status(db)['retries']==1)
  check('Backoff impede tentativa antes do prazo',mailer.work_once(store,lambda *x:captured.append(x),t+1)=='idle' and not captured)
  # Simulate dead worker's lease, then concurrent workers reclaim after lease.
  with store.conn() as c:c.execute("UPDATE mail_outbox SET lease='abandoned',lease_until=?,next_attempt=?",(t+100,t+60))
  check('Lease ativa impede outro worker',mailer.work_once(store,lambda *x:captured.append(x),t+61)=='idle')
  def work(_):return DurableMailer(key).work_once(Store(db),lambda *x:captured.append(x),t+101)
  with cf.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(work,range(2)))
  check('Após lease expirada, somente um worker aceita a tarefa',sorted(results)==['accepted','idle'] and len(captured)==1 and mail_status(db)['pending']==0)
  check('Aceite de transporte local não expõe código no endpoint',g.call('/ops/metrics',api=False,headers={'Authorization':'Bearer '+metric})[1]['mail']['smtp_accepted']==1)
  code=captured[0][2];check('Código da fila recuperada permite criar conta',g.post('/identity/register/confirm',{'email':address,'code':code,'password':pw,'display_name':'Novo comprador'})[0]==200)
  check('Código consumido não pode ser reutilizado',g.post('/identity/register/confirm',{'email':address,'code':code,'password':pw,'display_name':'Novo comprador'})[0]==422)
  # Test rollback of issue transaction with injected queue failure.
  class Broken(DurableMailer):
   def enqueue_in_tx(self,*args):raise sqlite3.OperationalError('injected')
  st=Store(db,Broken(key));other='rollback@example.test'
  check('Falha no enqueue reverte a operação',raises(lambda:identity.issue(st,{'email':other},'rollback','register',st.mailer,Fault,shield.role),sqlite3.OperationalError))
  with st.conn() as c:check('Nenhum token órfão após falha transacional',not c.execute('SELECT 1 FROM identity_tokens WHERE email=?',(other,)).fetchone())
  # Cancellation via token deletion, queue cap and wrong encryption key.
  for target in ('cancel@example.test','badkey@example.test'):
   assert g.post('/identity/register/request',{'email':target})[0]==200
  with store.conn() as c:c.execute("DELETE FROM identity_tokens WHERE email='cancel@example.test'")
  check('Revogação de token remove fila via FK',mail_status(db)['pending']==1)
  full=DurableMailer(key,capacity=1);st=Store(db,full)
  check('Fila cheia não admite mais códigos',raises(lambda:identity.issue(st,{'email':'full@example.test'},'full','register',full,Fault,shield.role),Fault))
  check('Chave errada falha sem expor conteúdo',DurableMailer(Fernet.generate_key()).work_once(store,lambda *x:captured.append(x))=='failed' and mail_status(db)['failed']==1)
  assert g.post('/identity/register/request',{'email':'expired@example.test'})[0]==200
  with store.conn() as c:c.execute("UPDATE mail_outbox SET expires=?",(t-1,))
  check('Fila expirada não é entregue',mailer.work_once(store,lambda *x:captured.append(x))=='idle' and mail_status(db)['pending']==0)
  # Actual local SMTP protocol over TLS; never connects to the internet.
  listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(10);port=listener.getsockname()[1];received=[];commands=[];smtp_errors=[]
  def smtp_local():
   try:
    sc=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);sc.load_cert_chain(crt,pk)
    raw,_=listener.accept()
    with sc.wrap_socket(raw,server_side=True) as conn:
     conn.settimeout(8)
     with conn.makefile('rb') as reader:
      conn.sendall(b'220 localhost test only\r\n')
      while True:
       line=reader.readline(65536)
       if not line:break
       cmd=line.split(b' ',1)[0].strip().upper();commands.append(cmd)
       if cmd==b'EHLO':conn.sendall(b'250-localhost\r\n250 AUTH PLAIN\r\n')
       elif cmd==b'AUTH':conn.sendall(b'235 authenticated\r\n')
       elif cmd in (b'MAIL',b'RCPT'):conn.sendall(b'250 ok\r\n')
       elif cmd==b'DATA':
        conn.sendall(b'354 end with dot\r\n');parts=[]
        while True:
         line=reader.readline(65536)
         if line in (b'.\r\n',b''):break
         parts.append(line)
        received.append(b''.join(parts));conn.sendall(b'250 queued locally\r\n')
       elif cmd==b'QUIT':conn.sendall(b'221 bye\r\n');break
       else:conn.sendall(b'500 unsupported\r\n')
   except Exception as e:smtp_errors.append(type(e).__name__)
   finally:listener.close()
  st_thread=threading.Thread(target=smtp_local,daemon=True);st_thread.start();saved=os.environ.copy()
  try:
   os.environ.update(VYNT_SMTP_HOST='127.0.0.1',VYNT_SMTP_PORT=str(port),VYNT_SMTP_FROM='pilot@example.test',VYNT_SMTP_USER='test-user',VYNT_SMTP_PASSWORD_FILE=str(sec),SSL_CERT_FILE=str(crt));smtp_transport('local@example.test','verify','local-code-no-external-delivery')
  finally:os.environ.clear();os.environ.update(saved);st_thread.join(12)
  from email import policy
  from email.parser import BytesParser
  msg=BytesParser(policy=policy.default).parsebytes(received[0]) if received else None
  check('SMTP_SSL real local: autenticação e DATA aceitos, sem envio externo',not smtp_errors and commands==[b'EHLO',b'AUTH',b'MAIL',b'RCPT',b'DATA',b'QUIT'] and msg is not None and msg['To']=='local@example.test' and 'local-code-no-external-delivery' in msg.get_content())
  # An untrusted peer cannot turn plaintext into HTTPS by forging X-Forwarded-Proto.
  hs=socket.socket();hs.bind(('127.0.0.1',0));hs.listen(32);plain_origin=f'http://127.0.0.1:{hs.getsockname()[1]}';plain_srv=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=True,forwarded_allow_ips='172.29.91.2',lifespan='off',access_log=False));ht=threading.Thread(target=lambda:plain_srv.run(sockets=[hs]),daemon=True);ht.start()
  try:
   for _ in range(100):
    if plain_srv.started:break
    time.sleep(.02)
   req=urllib.request.Request(plain_origin+'/widget-api/v1/snapshot',headers={'Host':origin.removeprefix('https://'),'X-Forwarded-Proto':'https','X-Forwarded-For':'192.0.2.5'})
   try:urllib.request.urlopen(req,timeout=5);status=200
   except urllib.error.HTTPError as e:status=e.code;e.close()
   check('HTTP comercial com X-Forwarded-Proto falsificado é recusado',status==400)
  finally:plain_srv.should_exit=True;ht.join(5)
  # Real business records and reserve; backup while writes occur.
  listing=a.post('/listings',{'title':'Produto A9','price_cents':10000,'city':'Palmas','category':'Casa','condition':'Novo'});assert listing[0]==200,listing;lid=listing[1]['id'];vid=a.call('/trade/listings/'+str(lid))[1]['variants'][0]['id'];offer=b.post('/trade/offers',{'listing_id':lid,'variant_id':vid,'quantity':1,'unit_cents':9000});assert offer[0]==200,offer
  # Check A4 API acceptance contract from the same backend.
  oid=offer[1]['id'];z=a.call('/trade/offers/'+str(oid));assert z[0]==200,z
  result=a.call('/trade/offers/'+str(oid),'PUT',{'revision':z[1]['offer']['revision'],'action':'accept'});assert result[0]==200,result
  check('Reserva ativa antes do backup',a.call('/trade/offers/'+str(oid))[1]['offer']['state']=='reserved')
  # Backup concurrent writes on existing DB, each committed pair.
  with store.conn() as c:c.execute('CREATE TABLE ops_test_pair(k INTEGER PRIMARY KEY,a INTEGER,b INTEGER CHECK(a=b))')
  def writer():
   for i in range(80):
    with store.conn() as c:c.execute('INSERT INTO ops_test_pair VALUES(?,?,?)',(i,i,i))
  with cf.ThreadPoolExecutor(max_workers=1) as pool:
   fut=pool.submit(writer);snap=snapshot(db,root/'backups');fut.result()
  sha=checksum(snap);check('Backup online tem SHA-256 e permissão privada',sha==Path(str(snap)+'.sha256').read_text().split()[0] and snap.stat().st_mode&0o077==0)
  dst=root/'restored.db';check('Restauração rejeita hash errado',raises(lambda:restore(snap,dst,'0'*64),ValueError) and not dst.exists())
  check('Restauração em destino novo',restore(snap,dst,sha)==dst)
  with Store(dst).conn() as c:check('Restauração mantém proposta, anúncio e consistência transacional',c.execute("SELECT count(*) FROM trade_offers WHERE state='reserved'").fetchone()[0]==1 and c.execute('SELECT reserved FROM trade_stock').fetchone()[0]==1 and c.execute('SELECT count(*) FROM listings').fetchone()[0]==1 and c.execute('SELECT count(*) FROM ops_test_pair WHERE a!=b').fetchone()[0]==0 and not c.execute('PRAGMA foreign_key_check').fetchone())
  with Store(dst).conn() as c:check('Restauração revoga sessões e tokens e não reenvia fila',all(c.execute('SELECT count(*) FROM '+table).fetchone()[0]==0 for table in ('sessions','identity_tokens','mail_outbox')))
  check('Restauração não sobrescreve destino',raises(lambda:restore(snap,dst,sha),FileExistsError))
  bad=root/'damaged.db';bad.write_bytes(snap.read_bytes()[:-256]);check('Backup adulterado é rejeitado',raises(lambda:restore(bad,root/'badrestore.db',sha),ValueError))
  # Actual concurrent TLS GET benchmark. Separate clients per request, no shared cookie jar.
  def load(i):
   started=time.perf_counter();r=Client(origin,ctx).call('/snapshot?limit=24');return r[0],(time.perf_counter()-started)*1000
  for _ in range(10):load(0)
  begin=time.perf_counter()
  with cf.ThreadPoolExecutor(max_workers=16) as pool:sample=list(pool.map(load,range(400)))
  elapsed=time.perf_counter()-begin;times=sorted(x[1] for x in sample);stats={'requests':len(sample),'concurrency':16,'seconds':round(elapsed,3),'rps':round(len(sample)/elapsed,2),'p50_ms':round(statistics.median(times),2),'p95_ms':round(times[int(.95*len(times))-1],2),'max_ms':round(max(times),2),'status':dict(__import__('collections').Counter(str(x[0]) for x in sample))}
  print('LOAD',json.dumps(stats),flush=True);(BASE/'load-results.json').write_text(json.dumps(stats,indent=2))
  check('400 requisições TLS concorrentes sem erros',all(x[0]==200 for x in sample))
  metrics=g.call('/ops/metrics',api=False,headers={'Authorization':'Bearer '+metric})
  check('Métricas reais agregadas',metrics[0]==200 and metrics[1]['requests_by_status']['200']>=400 and metrics[1]['duration_ms_total']>0)
  check('Telemetria não inclui e-mails, senha, código ou token de métricas',all(x not in logs.getvalue() for x in (address,email,pw,code,metric)))
 finally:
  srv.should_exit=True;th.join(10);logger.removeHandler(handler)
print('TOTAL',count,flush=True)
