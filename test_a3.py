"""Tests on real Uvicorn TCP + SQLite; temporary data only."""
import concurrent.futures as cf, hashlib, json, socket, sqlite3, tempfile, threading, time, urllib.request, urllib.error, http.cookiejar, os
from pathlib import Path
import uvicorn
from server import create_app, Store
BASE=Path(__file__).resolve().parent
count=0
def check(label,condition):
 global count
 assert condition,label
 count+=1;print('PASS',label,flush=True)
class Client:
 def __init__(self,origin):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,key='',headers=None,raw=None):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':key};h.update(headers or {})
  req=urllib.request.Request(self.origin+('/widget-api/v1'+path if path!='/' else '/'),method=method,data=raw if raw is not None else json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=8)
  except urllib.error.HTTPError as e:r=e
  with r:
   x=r.read();return r.status,(json.loads(x) if 'application/json' in r.headers.get('Content-Type','') else x.decode()),dict(r.headers)
 def snap(self):
  status,s,_=self.call('/snapshot');assert status==200;self.csrf=s['csrf'] or '';return s
 def login(self,email,pw):
  r=self.call('/login','POST',{'email':email,'password':pw});self.snap();return r
from server import APP_ID,SCHEMA,MIGRATION_2
import radar
from backup_db import backup
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'alpha.db';pw='temporary-test-password!'
 with sqlite3.connect(db) as c:
  c.executescript(SCHEMA+';'+MIGRATION_2);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=2');c.execute("INSERT INTO users VALUES(1,'legacy@example.test','legacy-placeholder',1)");c.execute("INSERT INTO radar(owner,query,budget_cents) VALUES(1,'Antigo',100)")
 st=Store(db)
 with st.conn() as c:check('Migração A2→B2 preserva procura, consentimento desligado',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT query,category,active FROM radar').fetchone()[:]==('Antigo',None,1) and radar.prefs(c,1)=={'alerts':False,'opportunities':False})
 check('Migração repetível',Store(db).path==db)
 bad=Path(temp)/'bad.db'
 with sqlite3.connect(bad) as c:c.executescript(SCHEMA+';'+MIGRATION_2);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=2');c.execute('CREATE TABLE radar_alerts(bad INTEGER)')
 try:Store(bad);raise AssertionError('Migração parcial aceita')
 except sqlite3.OperationalError:pass
 with sqlite3.connect(bad) as c:check('Rollback de migração A3',c.execute('PRAGMA user_version').fetchone()[0]==2 and 'active' not in [r[1] for r in c.execute('PRAGMA table_info(radar)')])
 names=['alice','bob','other','d','e','f','g','quota','ui']
 for n in names:st.add_user(n+'@example.test',pw)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  a,b,o,d,e,f,g,quota,ui=[Client(origin) for _ in names];guest=Client(origin)
  for cli,n in zip([a,b,o,d,e,f,g,quota,ui],names):assert cli.login(n+'@example.test',pw)[0]==200
  seq=0
  def post(cli,path,body,key=None):
   global seq
   seq+=1;return cli.call(path,'POST',body,key=key or 'a3-operation-%08d'%seq)
  def create(cli,q,budget=100000,cat=None):
   r=post(cli,'/radar',{'query':q,'budget_cents':budget,'category':cat});assert r[0]==200,r;return r[1]['id']
  def listing(cli,title,price=10000,cat='Eletrônicos'):
   r=post(cli,'/listings',{'title':title,'price_cents':price,'city':'Palmas','category':cat,'condition':'Usado'});assert r[0]==200,r;return r[1]['id']
  def pref(cli,alerts,opp):return cli.call('/radar/preferences','PUT',{'alerts':alerts,'opportunities':opp})
  def panel(cli):
   r=cli.call('/radar/panel');assert r[0]==200,r;return r[1]
  def bands(cli=a):return cli.call('/radar/opportunities')[1]['categories']
  check('Visitante não acessa painel nem oportunidades',guest.call('/radar/panel')[0]==401 and guest.call('/radar/opportunities')[0]==401)
  check('Snapshot público não contém procuras ou alertas privados',guest.snap()['radar']=={'alerts':False,'unread':0})
  check('Preferências padrão desativadas',panel(a)['preferences']=={'alerts':False,'opportunities':False})
  check('Preferências rejeitam tipos ambíguos',a.call('/radar/preferences','PUT',{'alerts':1,'opportunities':False})[0]==422)
  check('Preferências exigem CSRF',a.call('/radar/preferences','PUT',{'alerts':True,'opportunities':False},headers={'X-Widget-CSRF':b.csrf})[0]==403)
  rid=create(a,'Câmera digital',20000,'Eletrônicos');lid=listing(b,'Câmera digital usada',19000)
  check('Sem alerta antes de consentimento',panel(a)['notifications']==[])
  check('Opt-in local e correspondência retroativa',pref(a,True,False)[0]==200 and panel(a)['notifications'][0]['listing_id']==lid)
  check('Snapshot indica alerta real',a.snap()['radar']=={'alerts':True,'unread':1})
  note=panel(a)['notifications'][0]['id']
  check('Terceiro não marca alerta lido',b.call(f'/radar/notifications/{note}/read','PUT',{})[0]==404)
  check('Terceiro não encerra procura',b.call(f'/radar/searches/{rid}','DELETE',{})[0]==404)
  check('Isolamento de buscas e alertas',panel(b)['searches']==[] and panel(b)['notifications']==[])
  check('Marcar leitura persistente e idempotente',a.call(f'/radar/notifications/{note}/read','PUT',{})[0]==200 and a.call(f'/radar/notifications/{note}/read','PUT',{})[0]==200 and panel(a)['unread']==0 and panel(a)['notifications'][0]['read_at'] is not None)
  same=create(a,'digital CAMERA',20000,'Eletrônicos');check('Deduplicação semântica com outra chave',same==rid and len(panel(a)['searches'])==1)
  create(a,'Câmera',20000,'Eletrônicos');check('Duas procuras compatíveis não duplicam alerta',len(panel(a)['notifications'])==1)
  listing(a,'Câmera digital própria',10000);listing(b,'Câmera digital cara',21000);listing(b,'Câmera digital decoração',10000,'Casa');listing(b,'Camareira digital',10000)
  check('Exclui anúncios próprios, fora do orçamento, categoria e substring',len(panel(a)['notifications'])==1)
  new=listing(b,'Câmera digital compacta',15000);check('Publicação nova gera alerta',panel(a)['unread']==1 and len(panel(a)['notifications'])==2)
  check('Pausa oculta alerta',b.call(f'/listings/{new}/status','PUT',{'status':'paused'})[0]==200 and len(panel(a)['notifications'])==1)
  check('Republicação não duplica registro',b.call(f'/listings/{new}/status','PUT',{'status':'published'})[0]==200 and len(panel(a)['notifications'])==2)
  st.restrict(new,'teste de moderação');check('Moderação oculta alerta',len(panel(a)['notifications'])==1)
  edit=listing(b,'Câmera digital premium',50000);x=b.call(f'/listings/{edit}')[1];x={k:x[k] for k in ('title','price_cents','city','category','condition','revision')};x['price_cents']=12000
  check('Edição de preço gera correspondência',b.call(f'/listings/{edit}','PUT',x)[0]==200 and any(n['listing_id']==edit for n in panel(a)['notifications']))
  x['revision']+=1;x['price_cents']=50000;check('Edição incompatível oculta alerta',b.call(f'/listings/{edit}','PUT',x)[0]==200 and all(n['listing_id']!=edit for n in panel(a)['notifications']))
  check('Opt-out oculta todos os alertas',pref(a,False,False)[0]==200 and panel(a)['notifications']==[] and a.snap()['radar']['unread']==0)
  check('Reativação preserva leitura sem duplicar',pref(a,True,False)[0]==200 and len(panel(a)['notifications'])==1 and panel(a)['unread']==0)
  check('Encerrar uma procura mantém outra compatível',a.call(f'/radar/searches/{rid}','DELETE',{})[0]==200 and len(panel(a)['notifications'])==1)
  rid2=[x['id'] for x in panel(a)['searches'] if x['active']][0];check('Encerrar última procura oculta alerta',a.call(f'/radar/searches/{rid2}','DELETE',{})[0]==200 and not panel(a)['notifications'])
  check('Rejeita procura só pontuação',post(a,'/radar',{'query':'!!!','budget_cents':100})[0]==422)
  check('Rejeita categoria inválida',post(a,'/radar',{'query':'Teste','budget_cents':100,'category':[]})[0]==422)
  # Publication and search racing on distinct sessions: one result, whichever wins.
  assert pref(o,True,False)[0]==200
  def race_search():return post(o,'/radar',{'query':'Tablet raro','budget_cents':20000,'category':'Eletrônicos'})
  def race_listing():return post(b,'/listings',{'title':'Tablet raro','price_cents':10000,'city':'Palmas','category':'Eletrônicos','condition':'Novo'})
  with cf.ThreadPoolExecutor(2) as pool:r1=pool.submit(race_search);r2=pool.submit(race_listing);z1,z2=r1.result(),r2.result()
  check('Publicação e procura concorrentes sem perder correspondência',z1[0]==z2[0]==200 and len(panel(o)['notifications'])==1 and panel(o)['notifications'][0]['listing_id']==z2[1]['id'])
  def simultaneous(i):
   c=Client(origin);c.jar.set_cookie(next(iter(o.jar)));c.csrf=o.csrf;return c.call('/radar','POST',{'query':'Roteador AX','budget_cents':10000},key=f'concurrent-radar-{i:08d}')
  with cf.ThreadPoolExecutor(6) as pool:rr=list(pool.map(simultaneous,range(6)))
  check('Seis chaves concorrentes para mesma procura, um registro',all(x[0]==200 for x in rr) and len({x[1]['id'] for x in rr})==1)
  # Opportunity is only explicit category, opt-in, distinct active owners.
  for cli in [a,o,d,e]:create(cli,'Violino raro',20000,'Outros');assert pref(cli,False,True)[0]==200
  create(a,'Violino raro clássico',20000,'Outros');check('Quatro contas + procura extra não atingem limiar',bands()==[])
  create(f,'Violino raro',20000,'Outros');check('Quinta conta sem opt-in não contribui',bands()==[])
  assert pref(f,False,True)[0]==200;check('Cinco contas exibem somente faixa e categoria',bands()==[{'category':'Outros','band':'5–9'}])
  check('Oportunidades não expõem textos, IDs, orçamentos ou contatos',set(bands()[0])=={'category','band'})
  opp=listing(b,'Violino raro clássico',15000,'Outros');check('Oferta compatível elimina procura não atendida',bands()==[])
  b.call(f'/listings/{opp}/status','PUT',{'status':'paused'});check('Oferta pausada restaura faixa',bands()==[{'category':'Outros','band':'5–9'}])
  pref(f,False,False);check('Revogar participação remove contribuição',bands()==[])
  # Quota and same-user alerts across matching listings.
  assert pref(quota,True,False)[0]==200;create(quota,'Monitor especial',20000,'Eletrônicos')
  for i in range(22):listing(b,'Monitor especial '+str(i),10000)
  check('Limite de 20 alertas por janela móvel de 24h',len(panel(quota)['notifications'])==20 and panel(quota)['unread']==20)
  for i in range(14):create(quota,'busca extra '+str(i),20000)
  check('Limite de 15 criações por hora',post(quota,'/radar',{'query':'busca acima limite','budget_cents':20000})[0]==429)
  # Test transactional failure: no alert or listing committed if emitter fails.
  before=guest.snap()['total'];old=radar.emit
  def explode(*_):raise sqlite3.OperationalError('injected failure')
  radar.emit=explode
  try:check('Falha injetada reverte publicação e alerta',post(b,'/listings',{'title':'Monitor especial rollback','price_cents':10000,'city':'Palmas','category':'Eletrônicos','condition':'Novo'})[0]==503 and guest.snap()['total']==before)
  finally:radar.emit=old
  original_cap=radar.MAX_PARTICIPATING;radar.MAX_PARTICIPATING=0
  try:check('Capacidade do piloto reverte novo consentimento',pref(g,True,True)[0]==409 and panel(g)['preferences']=={'alerts':False,'opportunities':False})
  finally:radar.MAX_PARTICIPATING=original_cap
  original_cap=radar.MAX_CATALOG;radar.MAX_CATALOG=1
  try:check('Estatística recusa catálogo acima do limite sem falsear dados',a.call('/radar/opportunities')[0]==503)
  finally:radar.MAX_CATALOG=original_cap
  # quota is full but emit is invoked before its internal check, so rollback applies.
  cp=Path(temp)/'backup.sqlite';backup(db,cp)
  with sqlite3.connect(cp) as c:check('Backup B2 inclui notificações persistentes',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT count(*) FROM radar_alerts').fetchone()[0]>=20)
  # UI: actual backend, login via UI, create search, opt-in, view, mark, close.
  pref(f,False,True)
  create(ui,'Celular teste visual',20000,'Eletrônicos');listing(b,'Celular teste visual <b>literal</b>',12000);pref(ui,True,False)
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));mode='nativo';bc=Client(origin)
   try:
    response=page.goto(origin,timeout=5000);assert response and response.ok
   except Exception as ex:
    print('BLOCKED: navegador nativo:',str(ex)[:180],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");page.locator('#a3RadarOpen').click();page.locator('#alphaEmail').fill('ui@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   check('UI badge usa estado real do servidor',page.locator('.a3-radarstrip p').inner_text()=='1 alerta novo')
   page.locator('#a3RadarOpen').click();page.wait_for_function("document.querySelector('#a3RadarPanel')?.textContent.includes('literal') && !document.querySelector('.a3-opportunities')?.textContent.includes('Consultando')")
   check('UI alerta, busca e dados privados renderizados como texto',page.locator('.a3-unread strong').inner_text()=='Celular teste visual <b>literal</b>' and page.locator('.a3-unread strong b').count()==0)
   page.screenshot(path=str(BASE/'a3-radar-mobile.png'));page.locator('.a3-opportunities').scroll_into_view_if_needed();page.screenshot(path=str(BASE/'a3-opportunities-mobile.png'));page.get_by_role('button',name='Marcar lido').click();page.wait_for_function("document.querySelector('#a3RadarPanel .a3-dashboardhead strong')?.textContent==='0'")
   check('UI marca leitura no backend',panel(ui)['unread']==0)
   page.locator('.a3-prefdetails summary').click();page.locator('#a3pref_alerts').uncheck();page.get_by_role('button',name='Salvar preferências').click();page.wait_for_function("document.querySelector('#a3RadarPanel')?.textContent.includes('Ative os alertas')")
   check('UI revogação persistida',not panel(ui)['preferences']['alerts'] and not panel(ui)['notifications'])
   page.get_by_role('button',name='Encerrar',exact=True).click();page.wait_for_function("document.querySelector('#a3RadarPanel')?.textContent.includes('Nenhuma procura ativa')")
   check('UI encerra procura',not any(x['active'] for x in panel(ui)['searches']))
   page.get_by_role('button',name='Criar procura',exact=True).last.click();page.locator('#want').fill('Teclado novo');page.locator('#budget').fill('100');page.locator('#a3RadarCategory').select_option('Eletrônicos');page.locator('#radarform button').click();page.wait_for_function("!document.querySelector('#modal').open && document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   check('UI cria procura categorizada no backend',any(x['query']=='Teclado novo' and x['category']=='Eletrônicos' for x in panel(ui)['searches']))
   check('UI mobile sem overflow e sem erros JS',page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
