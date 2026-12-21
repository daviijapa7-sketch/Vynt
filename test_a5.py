"""Business Pro tests: real HTTP, SQLite snapshots, Chromium bridge fallback."""
import concurrent.futures as cf, json, socket, sqlite3, tempfile, threading, time, urllib.request, urllib.error, http.cookiejar, os, hashlib
from pathlib import Path
import uvicorn
from server import create_app, Store, APP_ID, SCHEMA, MIGRATION_2
from backup_db import backup
import radar,trade,business
BASE=Path(__file__).resolve().parent
count=0
def check(label,condition):
 global count
 assert condition,label
 count+=1;print('PASS',label,flush=True)
class Client:
 def __init__(self,origin):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,key='',headers=None):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':key};h.update(headers or {})
  req=urllib.request.Request(self.origin+('/widget-api/v1'+path if path!='/' else '/'),method=method,data=json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=8)
  except urllib.error.HTTPError as e:r=e
  with r:
   x=r.read();return r.status,(json.loads(x) if 'application/json' in r.headers.get('Content-Type','') else x.decode()),dict(r.headers)
 def get(self,path):
  r=self.call(path);assert r[0]==200,r;return r[1]
 def login(self,email,pw):
  r=self.call('/login','POST',{'email':email,'password':pw});self.csrf=self.get('/snapshot')['csrf'] or '';return r
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'a5.db';pw='temporary-test-password!'
 def make_v4(path,bad=False):
  with sqlite3.connect(path) as c:
   c.executescript(SCHEMA+';'+MIGRATION_2+';'+radar.SCHEMA+';'+trade.SCHEMA+';'+trade.TRIGGER+';');c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=4');c.execute("INSERT INTO users VALUES(1,'legacy@example.test','legacy-placeholder',1)");c.execute("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(1,'Anterior',100,'Palmas','Casa','Usado')")
   if bad:c.execute('CREATE INDEX business_review ON listings(id)')
 make_v4(db);st=Store(db)
 with st.conn() as c:check('Migração A4→B2 preserva anúncio e estoque',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT label,on_hand,reserved FROM trade_stock').fetchone()[:]==('Padrão',1,0) and c.execute('SELECT count(*) FROM business_crm').fetchone()[0]==0)
 check('Reabertura A5',Store(db).path==db)
 bad=Path(temp)/'bad.db';make_v4(bad,True)
 try:Store(bad);raise AssertionError('Migração parcial aceita')
 except sqlite3.OperationalError:pass
 with sqlite3.connect(bad) as c:check('Rollback integral da migração Business',c.execute('PRAGMA user_version').fetchone()[0]==4 and not c.execute("SELECT 1 FROM sqlite_master WHERE name='business_crm'").fetchone())
 names=['seller','buyer','other','third','fourth','fifth','sixth'];[st.add_user(n+'@example.test',pw) for n in names]
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  clients=[Client(origin) for _ in names];s,b,o,t,f,fi,si=clients;g=Client(origin)
  for cli,n in zip(clients,names):assert cli.login(n+'@example.test',pw)[0]==200
  seq=0
  def call(cli,path,method='POST',body=None,key=None,headers=None):
   global seq
   seq+=1;return cli.call(path,method,body,key=key or 'a5-operation-%08d'%seq,headers=headers)
  def listing(cli,title,price=10000):
   r=call(cli,'/listings',body={'title':title,'price_cents':price,'city':'Palmas','category':'Eletrônicos','condition':'Usado'});assert r[0]==200,r;lid=r[1]['id'];return lid,cli.get('/trade/listings/'+str(lid))['variants'][0]['id']
  def offer(cli,lid,vid,price=10000):
   r=call(cli,'/trade/offers',body={'listing_id':lid,'variant_id':vid,'quantity':1,'unit_cents':price});assert r[0]==200,r;return r[1]['id']
  def act(cli,oid,action,rev=None):
   if rev is None:rev=cli.get('/trade/offers/'+str(oid))['offer']['revision']
   return call(cli,'/trade/offers/'+str(oid),'PUT',{'revision':rev,'action':action})
  def dash(cli=s):return cli.get('/business/dashboard')
  check('Visitante não acessa nenhum painel Business',all(g.call('/business/'+k)[0]==401 for k in ('dashboard','deals','inventory','crm','review','opportunities')))
  check('Painel vazio não inventa indicadores',dash()['funnel']=={'created':0,'ever_reserved':0,'completed':0} and dash()['stock']['physical']==0 and dash()['contacts']==0)
  p,v=listing(s,'Notebook <b>literal</b>');rr,rv=listing(s,'Reserva antiga');cc,cv=listing(s,'Concluído');can,cav=listing(s,'Cancelado');dc,dv=listing(s,'Recusado');pa,pav=listing(s,'Pausado');other,ov=listing(o,'Outro vendedor')
  check('Estoque próprio separado de outro vendedor',dash()['stock']['physical']==6 and dash(o)['stock']['physical']==1)
  po=offer(b,p,v,9000);ro=offer(b,rr,rv,8000);co=offer(b,cc,cv,7000);cao=offer(o,can,cav,6000);do=offer(o,dc,dv,5000);oo=offer(b,other,ov,3000)
  assert act(s,ro,'accept')[0]==200 and act(s,co,'accept')[0]==200 and act(s,cao,'accept')[0]==200
  assert act(b,co,'complete')[0]==200 and act(s,co,'complete')[0]==200
  assert act(o,cao,'cancel')[0]==200 and act(s,cao,'cancel')[0]==200
  assert act(s,do,'decline')[0]==200 and call(s,f'/listings/{pa}/status','PUT',{'status':'paused'})[0]==200
  d=dash();check('Propostas abertas, reservas e concluídos separados em centavos',[(d['states'][k]['count'],d['states'][k]['amount_cents']) for k in ('pending','reserved','completed')]==[(1,'9000'),(1,'8000'),(1,'7000')])
  check('Cancelamentos e recusas não entram em concluídos',d['states']['cancelled']['count']==1 and d['states']['declined']['count']==1 and d['funnel']=={'created':5,'ever_reserved':3,'completed':1})
  check('Conclusão bilateral não é pagamento verificado',d['payment_verified'] is False and d['period']=='all_time')
  check('Estoque físico inclui reservado; pausado não é saldo publicado',d['stock']=={'variants':6,'physical':5,'reserved':1,'available':4,'published_available':3} and d['listings']=={'published':5,'paused':1,'restricted':0})
  check('Aguardando vendedor calcula turno real',d['awaiting_seller']==1)
  check('Compras não contam como vendas do comprador',dash(b)['funnel']['created']==0 and dash(o)['funnel']['created']==1)
  check('Lista de negociações não inclui dados pessoais nem negócios alheios',set(x['id'] for x in s.get('/business/deals')['items'])=={po,ro,co,cao,do} and all('buyer' not in x and 'seller' not in x and 'email' not in x for x in s.get('/business/deals')['items']))
  check('Filtros de estados e estoque corretos',s.get('/business/deals?state=completed')['items'][0]['id']==co and s.get('/business/inventory?status=paused')['items'][0]['id']==pa)
  check('Parâmetros inválidos recusados',all(s.call(x)[0]==422 for x in ('/business/deals?page=-1','/business/deals?state=x','/business/crm?stage=x','/business/inventory?status=x','/business/dashboard?page=1','/business/review?page=1&page=2','/business/deals?uid=1')))
  check('Fila vazia para reserva recente',s.get('/business/review')['total']==0)
  with st.conn() as c:c.execute('UPDATE trade_offers SET reserved_at=? WHERE id=?',(int(time.time())-49*3600,ro))
  st.restrict(rr,'teste revisão protegida')
  check('Fila inclui reserva antiga mesmo com anúncio restrito',s.get('/business/review')['items'][0]['id']==ro and dash()['review_due']==1)
  check('Terceiro e comprador não têm fila comercial do vendedor',o.get('/business/review')['total']==0 and b.get('/business/review')['total']==0)
  check('Revisão não libera estoque',s.get('/trade/listings/'+str(rr))['variants'][0]['reserved']==1 and s.get('/trade/offers/'+str(ro))['offer']['state']=='reserved')
  # CRM grouping from chat + trade, scoped by seller. Buyer B has 3 deals with seller, and one with other seller.
  thread=call(b,'/conversations',body={'listing_id':p});assert thread[0]==200;tid=thread[1]['id'];thread2=call(t,'/conversations',body={'listing_id':p});assert thread2[0]==200
  cs=s.get('/business/crm');check('CRM deduplica contatos de conversa e proposta',cs['total']==3 and dash()['contacts']==3 and any(x['conversations']==1 and x['offers']==3 for x in cs['items']))
  contact=next(x for x in cs['items'] if x['conversation_id']==tid);path='/business/crm/'+contact['kind']+'/'+str(contact['ref']);data={'stage':'followup','note':'<img src=x onerror=alert(1)>','revision':0}
  check('CRM bloqueia acesso cruzado e visitante',call(o,path,'PUT',data)[0]==404 and call(b,path,'PUT',data)[0]==404 and call(g,path,'PUT',data)[0]==401)
  check('CRM exige CSRF e origem',call(s,path,'PUT',data,headers={'X-Widget-CSRF':'bad'})[0]==403 and call(s,path,'PUT',data,headers={'Origin':'https://bad.example'})[0]==403)
  check('CRM valida estágio, campos, tipo, revisão e nota',all(call(s,path,'PUT',x)[0]==422 for x in ({**data,'stage':'invalid'},{**data,'note':123},{**data,'note':'a'*501},{**data,'revision':True},{**data,'buyer':1},{**data,'note':'line\nbreak'})))
  check('CRM persiste nota literal e estágio',call(s,path,'PUT',data)[0]==200 and s.get('/business/crm?stage=followup')['items'][0]['note']==data['note'])
  check('Nota não é visível ao comprador ou outro vendedor',data['note'] not in json.dumps(b.get('/business/crm')) and data['note'] not in json.dumps(o.get('/business/crm')) and data['note'] not in json.dumps(b.get('/conversations/'+str(tid))))
  check('CRM por outra referência aponta ao mesmo contato',call(s,'/business/crm/offer/'+str(po),'PUT',{'stage':'waiting','note':'Acompanhar','revision':1})[0]==200 and s.get('/business/crm?stage=waiting')['items'][0]['revision']==2)
  with cf.ThreadPoolExecutor(max_workers=2) as pool:
   results=list(pool.map(lambda note:call(s,path,'PUT',{'stage':'followup','note':note,'revision':2}),['A','B']))
  check('CRM concorrente aceita só uma revisão',sorted(r[0] for r in results)==[200,409] and s.get('/business/crm?stage=followup')['items'][0]['revision']==3)
  check('CRM arquivamento não muda estado de negociação',call(s,path,'PUT',{'stage':'archived','note':'','revision':3})[0]==200 and s.get('/trade/offers/'+str(po))['offer']['state']=='pending')
  # Radar aggregate reuses existing consent and suppression.
  for cli in (b,o,t,f,fi):
   assert call(cli,'/radar/preferences','PUT',{'alerts':False,'opportunities':True})[0]==200;assert call(cli,'/radar',body={'query':'Produto inexistente XYZ','budget_cents':5000,'category':'Casa'})[0]==200
  opp=s.get('/business/opportunities');check('Radar Business usa faixa agregada original',opp==s.get('/radar/opportunities') and opp['categories']==[{'category':'Casa','band':'5–9'}])
  assert call(fi,'/radar/preferences','PUT',{'alerts':False,'opportunities':False})[0]==200
  check('Revogação de consentimento suprime faixa imediatamente',s.get('/business/opportunities')['categories']==[])
  # Pagination with 21 additional listings (quota existing API allows).
  for i in range(21):listing(s,'Extra '+str(i))
  first=s.get('/business/inventory?page=1');second=s.get('/business/inventory?page=2');check('Paginação não trunca contagem total',first['total']==27 and first['pages']==2 and len(first['items'])==20 and len(second['items'])==7 and not set(x['id'] for x in first['items'])&set(x['id'] for x in second['items']))
  check('Página fora do intervalo retorna última página',s.get('/business/inventory?page=99')['page']==2)
  # Consistency in a snapshot while a trade is accepted: no mixed stock/count.
  with cf.ThreadPoolExecutor(max_workers=3) as pool:
   futures=[pool.submit(dash) for _ in range(2)]+[pool.submit(act,s,po,'accept')];snapshots=[f.result() for f in futures[:2]];accepted=futures[2].result()
  check('Aceite concorrente e snapshots consistentes',accepted[0]==200 and all(x['stock']['reserved']==x['states']['reserved']['units'] and x['stock']['physical']==x['stock']['reserved']+x['stock']['available'] for x in snapshots+[dash()]))
  assert act(b,ro,'cancel')[0]==200 and act(s,ro,'cancel')[0]==200
  check('Cancelamento remove fila, preserva histórico do funil',s.get('/business/review')['total']==0 and dash()['funnel']['ever_reserved']==4 and dash()['states']['cancelled']['count']==2)
  copy=backup(db,Path(temp)/'copy.db')
  with sqlite3.connect(copy) as c:check('Backup B2 contém CRM e integridade referencial',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT stage FROM business_crm').fetchone()[0]=='archived' and not c.execute('PRAGMA foreign_key_check').fetchone())
  # Browser UI; use same real HTTP transport fallback as prior versions.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(10000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));mode='nativo';bc=Client(origin)
   try:
    response=page.goto(origin,timeout=5000);assert response and response.ok
   except Exception as ex:
    print('BLOCKED: navegador nativo:',str(ex)[:180],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(10000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   def ui_login(name):
    page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");page.locator('#account').click();page.locator('#alphaEmail').fill(name+'@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   def go(tab):
    page.locator('.a5-nav').get_by_role('button',name=tab,exact=True).click();page.wait_for_function("document.querySelector('.a5-hero h2')?.textContent === "+json.dumps(tab))
   ui_login('seller');check('UI atalho comercial visível para conta autenticada',page.get_by_role('button',name='Abrir Business Pro').is_visible());page.get_by_role('button',name='Abrir Business Pro').click();page.locator('[data-metric=completed]').wait_for();check('UI mostra valor concluído real e ressalva de pagamento',page.locator('[data-metric=completed] strong').inner_text()=='R$ 70,00' and 'não faturamento' in page.locator('.a5-warning').inner_text());page.screenshot(path=str(BASE/'a5-dashboard-mobile.png'));page.locator('.a5-section').first.scroll_into_view_if_needed();page.screenshot(path=str(BASE/'a5-funnel-mobile.png'));page.locator('#modal').evaluate('(e)=>e.scrollTop=0')
   page.set_viewport_size({'width':1280,'height':900});page.screenshot(path=str(BASE/'a5-dashboard-desktop.png'));check('UI desktop sem overflow do painel',page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'));page.set_viewport_size({'width':390,'height':844})
   go('Negociações');page.locator('#a5filter').select_option('completed');page.wait_for_function("document.querySelector('#a5filter')?.value==='completed' && document.querySelectorAll('.a5-record').length===1");check('UI filtro concluídos usa API',page.locator('.a5-record strong').inner_text()=='Concluído')
   go('Estoque');check('UI lista paginada de estoque',page.locator('.a5-record').count()==20);page.locator('.a5-pagination').get_by_role('button',name='Próxima').click();page.wait_for_function("document.querySelector('.a5-pagination span')?.textContent.startsWith('2 /')");check('UI navega para segunda página',page.locator('.a5-record').count()==7);page.screenshot(path=str(BASE/'a5-inventory-mobile.png'))
   go('CRM');row=page.locator('.a5-record').filter(has_text=contact['label']);row.locator('input').fill('<b>nota literal</b>');row.locator('select').select_option('followup');row.get_by_role('button',name='Salvar contato').click();page.wait_for_function("Array.from(document.querySelectorAll('.a5-record input')).some(e=>e.value==='<b>nota literal</b>') && !document.querySelector('#a5Panel button[disabled]:not(.a5-pagination button)')");check('UI salva CRM com texto literal no servidor',s.get('/business/crm?stage=followup')['items'][0]['note']=='<b>nota literal</b>' and not page.locator('.a5-record input b').count());page.screenshot(path=str(BASE/'a5-crm-mobile.png'))
   with st.conn() as c:c.execute('UPDATE trade_offers SET reserved_at=? WHERE id=?',(int(time.time())-49*3600,po))
   go('Revisão 48h');check('UI fila mostra reserva antiga sem botão de liberação',page.locator('.a5-record').count()==1 and 'Reservada desde' in page.locator('.a5-record').inner_text() and page.locator('.a5-record button').count()==1);page.screenshot(path=str(BASE/'a5-review-mobile.png'))
   go('Radar');check('UI Radar vazio explicita mínimo de privacidade','mínimo de 5' in page.locator('#a5Panel').inner_text())
   for width in (320,375,390,768,1280):
    page.set_viewport_size({'width':width,'height':844});assert page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),width
   page.set_viewport_size({'width':390,'height':844});check('UI cinco larguras sem overflow',True)
   check('UI sem erros JS e sem overflow mobile',not errors and page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1') and page.evaluate('document.documentElement.scrollWidth<=innerWidth'))
   page.locator('#close').click();page.locator('#account').click();page.get_by_role('button',name='Sair da conta').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");check('UI esconde atalho após logout',not page.get_by_role('button',name='Abrir Business Pro').is_visible());ui_login('buyer');page.locator('#account').click();page.get_by_role('button',name='Business Pro',exact=True).click();page.locator('[data-metric=completed]').wait_for();check('UI nova conta não herda métricas do vendedor',page.locator('[data-metric=completed] strong').inner_text()=='R$ 0,00');browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
