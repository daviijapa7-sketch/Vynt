"""A8: real local HTTP + SQLite, concurrent clients, migration, retention, Chromium."""
import concurrent.futures as cf, json, socket, sqlite3, tempfile, threading, time, urllib.request, urllib.error, http.cookiejar, os, uuid, base64, io
from pathlib import Path
import uvicorn
from PIL import Image
from server import create_app, Store
from backup_db import backup
import privacy, identity
BASE=Path(__file__).resolve().parent
count=0

def check(label,condition):
 global count
 assert condition,label
 count+=1;print('PASS',label,flush=True)

class Client:
 def __init__(self,origin):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,key=None,headers=None):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':key if key is not None else uuid.uuid4().hex};h.update(headers or {})
  req=urllib.request.Request(self.origin+'/widget-api/v1'+path,method=method,data=json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=10)
  except urllib.error.HTTPError as e:r=e
  with r:
   x=r.read();return r.status,(json.loads(x) if 'application/json' in r.headers.get('Content-Type','') else x),dict(r.headers)
 def get(self,path):
  r=self.call(path);assert r[0]==200,r;return r[1]
 def login(self,name,pw):
  r=self.call('/login','POST',{'email':name+'@example.test','password':pw});self.csrf=self.get('/snapshot')['csrf'] or '';return r
 def post(self,path,d):return self.call(path,'POST',d)
 def put(self,path,d):return self.call(path,'PUT',d)

with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'a8.db';pw='temporary-test-password!';st=Store(db)
 for name in ('clean','seller','buyer','stranger','staff','late','ui','race'):st.add_user(name+'@example.test',pw)
 st.set_role('staff@example.test','reviewer')
 with st.conn() as c:ids={r['email'].split('@')[0]:r['id'] for r in c.execute('SELECT id,email FROM users')}
 # Reconstruct version 7 using real v8 baseline, then test migration with existing preferences.
 legacy=Path(temp)/'legacy.db';old=Store(legacy);old.add_user('legacy@example.test',pw);raw=old.login({'email':'legacy@example.test','password':pw},'migration',None)
 with old.conn() as c:
  for row in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'privacy_%'").fetchall():c.execute('DROP TRIGGER '+row[0])
  c.execute('DROP TRIGGER catalog_search_invalidate');c.execute('DROP TABLE catalog_search')
  for t in ('admin_mfa_sessions','admin_mfa_events','admin_mfa'):c.execute('DROP TABLE '+t)
  for idx in ('catalog_status_category_price','catalog_status_category_id'):c.execute('DROP INDEX '+idx)
  c.execute('DROP TABLE mail_outbox');c.execute('DROP TABLE mail_stats')
  for table in ('privacy_events','privacy_retention_runs','privacy_requests'):c.execute('DROP TABLE '+table)
  c.execute('INSERT INTO radar_preferences VALUES(1,1,0)');c.execute('PRAGMA user_version=7')
 old=Store(legacy)
 with old.conn() as c:check('Migração v7→v10 preserva sessão e escolhas, sem inventar consentimento histórico',c.execute('PRAGMA user_version').fetchone()[0]==10 and old.session(c,raw) is not None and privacy.status(c,1)['preferences']=={'alerts':True,'opportunities':False} and not privacy.status(c,1)['consent_history'])
 # Local API; SMTP deliberately absent.
 sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);origin=f'http://127.0.0.1:{sock.getsockname()[1]}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  a,a2,s,b,o,staff,l,race,g=[Client(origin) for _ in range(9)]
  for cli,n in zip([a,a2,s,b,o,staff,l,race],['clean','clean','seller','buyer','stranger','staff','late','race']):assert cli.login(n,pw)[0]==200
  def state(cli):return cli.get('/privacy/status')
  def ask(cli,ps=pw):return cli.post('/privacy/deletion',{'password':ps,'confirm':'ENCERRAR'})
  def listing(cli,title):
   q=cli.post('/listings',{'title':title,'price_cents':10000,'city':'Cidade confidencial','category':'Casa','condition':'Novo'});assert q[0]==200,q;return q[1]['id']
  def reserve(seller,buyer,lid):
   vid=seller.get('/trade/listings/'+str(lid))['variants'][0]['id'];z=buyer.post('/trade/offers',{'listing_id':lid,'variant_id':vid,'quantity':1,'unit_cents':9000});assert z[0]==200,z;oid=z[1]['id'];return oid,vid
  check('Visitante não acessa painel ou exportação',g.call('/privacy/status')[0]==g.call('/privacy/export')[0]==401)
  check('Visitante não cria pedido',ask(g)[0]==401)
  check('Preferências opcionais desativadas por padrão',state(a)['preferences']=={'alerts':False,'opportunities':False})
  check('CSRF exigido para preferências',a.call('/privacy/consents','PUT',{'alerts':True,'opportunities':True},headers={'X-Widget-CSRF':o.csrf})[0]==403)
  check('Consentimento estritamente booleano',a.put('/privacy/consents',{'alerts':1,'opportunities':False})[0]==422)
  check('Ativação independente e audível',a.put('/privacy/consents',{'alerts':True,'opportunities':False})[0]==200 and len(state(a)['consent_history'])==1)
  check('Radar e Privacy compartilham as mesmas escolhas',a.put('/radar/preferences',{'alerts':True,'opportunities':True})[0]==200 and state(a)['preferences']=={'alerts':True,'opportunities':True} and len(state(a)['consent_history'])==2)
  check('Consentimento repetido não gera duplicação',a.put('/privacy/consents',{'alerts':True,'opportunities':True})[0]==200 and len(state(a)['consent_history'])==2)
  check('Revogação registrada e efetiva',a.put('/privacy/consents',{'alerts':False,'opportunities':False})[0]==200 and len(state(a)['consent_history'])==4 and not a.get('/radar/panel')['preferences']['alerts'])
  check('Outra conta não herda preferências',not state(o)['consent_history'] and not state(o)['preferences']['alerts'])
  lid=listing(a,'Item privado do titular');lid2=listing(s,'Item comercial alheio')
  with st.conn() as c:
   c.execute('INSERT INTO identity_profiles(user_id,display_name,city,verified_at) VALUES(?,?,?,?)',(ids['clean'],'Nome pessoal exclusivo','Cidade pessoal exclusiva',int(time.time())))
   c.execute('INSERT INTO identity_profiles(user_id,display_name,city) VALUES(?,?,?)',(ids['stranger'],'MARCADOR-TERCEIRO','Cidade alheia'))
  # Authored data, including photo metadata; use actual upload pipeline.
  buf=io.BytesIO();Image.new('RGB',(64,64),'red').save(buf,format='JPEG');img=base64.b64encode(buf.getvalue()).decode();photo=a.post(f'/listings/{lid}/photos',{'image':img});assert photo[0]==200,photo
  assert a.post('/radar',{'query':'procura exclusiva','budget_cents':12345,'category':'Casa'})[0]==200
  assert o.put(f'/favorites/{lid}',{})[0]==200
  export=a.get('/privacy/export');serialized=json.dumps(export)
  check('Exportação própria inclui perfil, anúncio, estoque, procura e metadados de foto',export['account']['email']=='clean@example.test' and export['profile'][0]['display_name']=='Nome pessoal exclusivo' and export['listings'][0]['id']==lid and export['stock'][0]['listing_id']==lid and export['searches'][0]['query']=='procura exclusiva' and len(export['photo_metadata'])==1)
  check('Exportação não contém segredos nem perfil de terceiros',all(x not in serialized for x in ('MARCADOR-TERCEIRO','Item comercial alheio','stranger@example.test','argon2','csrf','password','token_hash')))
  check('Exportação tem cabeçalho no-store',a.call('/privacy/export')[2].get('Cache-Control',a.call('/privacy/export')[2].get('cache-control'))=='no-store')
  check('Parâmetro de outro titular não aceito',a.call('/privacy/export?user_id='+str(ids['stranger']))[0]==422)
  check('Solicitação exige senha correta',ask(a,'senha incorreta')[0]==403)
  check('Solicitação exige confirmação explícita',a.post('/privacy/deletion',{'password':pw,'confirm':'sim'})[0]==422)
  check('Solicitação exige CSRF correto',a.call('/privacy/deletion','POST',{'password':pw,'confirm':'ENCERRAR'},headers={'X-Widget-CSRF':o.csrf})[0]==403)
  check('Conta administrativa não solicita encerramento automático',ask(staff)[0]==403)
  with cf.ThreadPoolExecutor(2) as pool: rr=list(pool.map(ask,(a,a2)))
  check('Solicitação concorrente única',all(x[0]==200 for x in rr) and rr[0][1]['id']==rr[1][1]['id'] and len(state(a)['requests'])==1)
  rid=rr[0][1]['id'];check('Outro titular não vê ou cancela pedido',not state(o)['requests'] and o.post('/privacy/deletion/cancel',{'id':rid,'revision':1})[0]==404)
  check('Pedido não revoga sessão nem exclui dados antes da revisão',a.get('/identity/profile')['email']=='clean@example.test' and len(a.get('/privacy/export')['listings'])==1)
  check('Nenhum endpoint administrativo permite processar pedido',staff.post('/privacy/process',{'id':rid,'revision':1})[0]==404)
  check('Pedido pode ser cancelado pelo titular',a.post('/privacy/deletion/cancel',{'id':rid,'revision':1})[0]==200 and state(a)['requests'][0]['state']=='cancelled')
  try:privacy.process(st,rid,1);raise AssertionError('stale')
  except ValueError:check('Operador não processa pedido cancelado ou revisão antiga',True)
  r=ask(a);assert r[0]==200,r;rid=r[1]['id'];check('Fila operacional não retorna e-mail',any(x['id']==rid for x in privacy.queue(st)) and 'clean@example.test' not in json.dumps(privacy.queue(st)))
  # A failed audit must roll back every minimization statement.
  with st.conn() as c:c.execute("CREATE TRIGGER test_privacy_fail BEFORE INSERT ON privacy_events WHEN new.action='deletion_processed' BEGIN SELECT RAISE(ABORT,'forced'); END")
  try:privacy.process(st,rid,1);raise AssertionError('rollback')
  except sqlite3.IntegrityError:pass
  check('Falha na auditoria reverte desativação e dados',a.get('/identity/profile')['email']=='clean@example.test' and a.get('/privacy/export')['listings'][0]['title']=='Item privado do titular' and state(a)['requests'][0]['state']=='pending')
  with st.conn() as c:c.execute('DROP TRIGGER test_privacy_fail')
  result=privacy.process(st,rid,1);check('Conta sem histórico compartilhado passa por pseudonimização',result=={'state':'processed','method':'pseudonymization'})
  check('Todas as sessões revogadas e login antigo bloqueado',a.call('/privacy/status')[0]==a2.call('/privacy/export')[0]==401 and a.login('clean',pw)[0]==401)
  with st.conn() as c:
   row=c.execute('SELECT email,active FROM users WHERE id=?',(ids['clean'],)).fetchone();check('Identificador antigo não reutilizado, e-mail substituído',row['active']==0 and row['email'].endswith('@invalid.invalid') and row['email']!='clean@example.test')
   check('Dados opcionais, perfil, fotos e procuras removidos',not c.execute('SELECT 1 FROM identity_profiles WHERE user_id=?',(ids['clean'],)).fetchone() and not c.execute('SELECT 1 FROM photos WHERE listing_id=?',(lid,)).fetchone() and not c.execute('SELECT 1 FROM radar WHERE owner=?',(ids['clean'],)).fetchone() and not c.execute('SELECT 1 FROM radar_preferences WHERE user_id=?',(ids['clean'],)).fetchone())
   check('Anúncio despublicado e campos identificáveis minimizados',c.execute('SELECT title,city,status FROM listings WHERE id=?',(lid,)).fetchone()[:]==('Anúncio encerrado','Não informado','restricted'))
   check('Auditoria mínima persistida sem PII direta',c.execute("SELECT count(*) FROM privacy_events WHERE user_id=? AND action='deletion_processed'",(ids['clean'],)).fetchone()[0]==1 and not c.execute('PRAGMA foreign_key_check').fetchone())
   check('Limites de reautenticação ligados ao e-mail antigo removidos',not c.execute('SELECT 1 FROM identity_limits WHERE key LIKE ?',('%:email:'+identity.digest('clean@example.test'),)).fetchone())
  check('Catálogo e fotos removidos do acesso de terceiros',all(x['id']!=lid for x in g.get('/snapshot')['listings']) and g.call(f'/photos/{photo[1]["id"]}/full')[0]==404)
  check('Favorito de produto encerrado deixa de aparecer',o.get('/snapshot')['favorite_total']==0)
  # Reservation created AFTER the request; processing must check live state.
  r=ask(s);assert r[0]==200,r;rid2=r[1]['id'];oid,vid=reserve(s,b,lid2)
  z=s.put(f'/trade/offers/{oid}',{'action':'accept','revision':1});assert z[0]==200,z
  before=s.get('/trade/listings/'+str(lid2))['variants'][0];check('Reserva criada após pedido é detectada',before['reserved']==1 and 'active_trade' in state(s)['holds'])
  res=privacy.process(st,rid2,1);after=s.get('/trade/listings/'+str(lid2))['variants'][0];check('Revisão bloqueia encerramento sem alterar estoque ou negociação',res['state']=='held' and 'active_trade' in res['reasons'] and before==after and b.get(f'/trade/offers/{oid}')['offer']['state']=='reserved')
  check('Razões de retenção visíveis apenas ao titular',state(s)['requests'][0]['state']=='held' and 'active_trade' in state(s)['requests'][0]['reason'] and not state(o)['requests'])
  check('Pedido em revisão pode ser cancelado',s.post('/privacy/deletion/cancel',{'id':rid2,'revision':2})[0]==200)
  check('Comprador também tem impedimento de reserva', 'active_trade' in state(b)['holds'])
  # Test Shield and shared conversation independently.
  lid3=listing(l,'Item em revisão');thread=o.post('/conversations',{'listing_id':lid3});assert thread[0]==200,thread
  assert o.post(f'/conversations/{thread[1]["id"]}/messages',{'body':'MENSAGEM PRIVADA DO OUTRO'})[0]==200
  assert l.post(f'/conversations/{thread[1]["id"]}/messages',{'body':'MENSAGEM DO TITULAR'})[0]==200
  check('Exportação de mensagem é limitada à autoria do titular', 'MENSAGEM DO TITULAR' in json.dumps(l.get('/privacy/export')) and 'MENSAGEM PRIVADA DO OUTRO' not in json.dumps(l.get('/privacy/export')))
  check('Histórico compartilhado exige revisão mesmo sem reserva','shared_conversations' in state(l)['holds'])
  with st.conn() as c:
   c.execute("INSERT INTO shield_cases(kind,target,listing_id,reporter,subject,reason,category,title,state,created,updated) VALUES('listing',?,?,?,?,?,?,?,'open',?,?)",(lid3,lid3,ids['stranger'],ids['late'],'denúncia de teste','other','Item em revisão',privacy.now(),privacy.now()))
  check('Histórico Shield impede pseudonimização automática','shield_history' in state(l)['holds'])
  r=ask(l);assert r[0]==200,r;check('Processamento conserva provas compartilhadas',privacy.process(st,r[1]['id'],1)['state']=='held' and l.get('/privacy/export')['listings'][0]['id']==lid3)
  # Race process vs cancellation with same revision: exactly one can win.
  r=ask(race);assert r[0]==200,r;rrid=r[1]['id']
  def operator():
   try:return privacy.process(st,rrid,1)['state']
   except ValueError:return 'stale'
  with cf.ThreadPoolExecutor(2) as pool:
   x=pool.submit(operator);y=pool.submit(race.post,'/privacy/deletion/cancel',{'id':rrid,'revision':1});x,y=x.result(),y.result()
  check('Cancelamento e processamento concorrentes têm um único resultado',(x=='processed' and y[0] in (401,409)) or (x=='stale' and y[0]==200))
  # Retention only touches ephemeral tables.
  with st.conn() as c:
   c.execute('INSERT INTO sessions(token,user_id,csrf,expires,created) VALUES(?,?,?,?,?)',('expired-token',ids['seller'],'expired-csrf',privacy.now()-100,0));c.execute('INSERT INTO identity_tokens(email,purpose,token_hash,expires,issued) VALUES(?,?,?,?,?)',('expire@example.test','register','expired-token-hash',privacy.now()-100,0));c.execute('INSERT INTO login_limits VALUES(?,?,?)',('old-key',0,1));c.execute('INSERT INTO identity_limits VALUES(?,?,?)',('old-key',0,1));c.execute('INSERT INTO radar_limits VALUES(?,?,?,?)',(ids['seller'],'old-key',0,1));c.execute('INSERT INTO trade_limits VALUES(?,?,?,?)',(ids['seller'],'old-key',0,1))
   before=tuple(c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('trade_offers','shield_cases','privacy_events','privacy_requests'))
  cleaned=privacy.retention(st);check('Retenção elimina sessões, códigos e limites expirados',all(cleaned[t]>=1 for t in ('sessions','identity_tokens','login_limits','identity_limits','radar_limits','trade_limits')))
  with st.conn() as c:
   check('Retenção mantém registros comerciais, Shield e auditoria',before==tuple(c.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('trade_offers','shield_cases','privacy_events','privacy_requests')) and c.execute('SELECT count(*) FROM privacy_retention_runs').fetchone()[0]==1)
   try:c.execute('UPDATE privacy_events SET detail=\'changed\'');raise AssertionError('audit')
   except sqlite3.IntegrityError:check('Auditoria append-only bloqueia atualização',True)
   try:c.execute('DELETE FROM privacy_events');raise AssertionError('audit')
   except sqlite3.IntegrityError:check('Auditoria append-only bloqueia exclusão',True)
  check('Sessões ativas preservadas pela retenção',s.get('/identity/profile')['email']=='seller@example.test')
  restored=backup(db,Path(temp)/'backup.db')
  with sqlite3.connect(restored) as c:check('Backup v10 mantém integridade referencial e reserva',c.execute('PRAGMA user_version').fetchone()[0]==10 and not c.execute('PRAGMA foreign_key_check').fetchone() and c.execute("SELECT count(*) FROM trade_offers WHERE state='reserved'").fetchone()[0]==1)
  # Real Chromium, native if permitted; otherwise bridge to the same actual local API.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844},accept_downloads=True);page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));bc=Client(origin);mode='nativo'
   try:
    response=page.goto(origin,timeout=4000);assert response and response.ok
   except Exception as ex:
    print('BLOCKED: navegador nativo:',str(ex)[:180],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844},accept_downloads=True);page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");page.locator('#account').click();page.locator('#alphaEmail').fill('ui@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')");page.locator('#account').click();page.get_by_role('button',name='VYNT Privacy',exact=True).click();page.locator('#a8Alerts').wait_for();page.screenshot(path=str(BASE/'a8-privacy-mobile.png'));check('UI abre painel com consentimentos reais',not page.locator('#a8Alerts').is_checked())
   page.locator('#a8Alerts').check();page.get_by_role('button',name='Salvar consentimentos').click();page.wait_for_function("document.querySelector('#a8Alerts')?.checked && !document.querySelector('#a8Alerts')?.disabled");page.locator('#a8Panel details summary').click();check('UI exibe consentimento persistente', 'Ativado' in page.locator('#a8Panel details').text_content())
   with page.expect_download() as dl:page.get_by_role('button',name='Baixar meus dados (JSON)').click()
   d=json.loads(Path(dl.value.path()).read_text());check('UI baixa JSON efetivamente gerado pela API',d['account']['email']=='ui@example.test' and d['preferences']['alerts'])
   page.locator('#a8Password').fill(pw);page.locator('#a8Confirm').fill('ENCERRAR');page.get_by_role('button',name='Solicitar encerramento').click();page.get_by_text('Aguardando revisão',exact=False).wait_for();page.locator('.a8-request').scroll_into_view_if_needed();page.screenshot(path=str(BASE/'a8-request-mobile.png'));check('UI registra pedido e apresenta estado',page.locator('.a8-request').count()==1)
   page.get_by_role('button',name='Cancelar pedido',exact=False).click();page.locator('.a8-request strong').filter(has_text='Cancelado').wait_for();check('UI cancela pedido e mantém conta', 'Cancelado' in page.locator('.a8-request').text_content())
   for width in (320,375,390,768,1280):
    page.set_viewport_size({'width':width,'height':844});assert page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),width
   page.locator('.a8-hero').scroll_into_view_if_needed();page.screenshot(path=str(BASE/'a8-privacy-desktop.png'));check('UI cinco larguras sem overflow ou erro JS',not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
