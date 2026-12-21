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
from backup_db import backup
import radar,trade
from io import BytesIO
from PIL import Image
import base64
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'alpha.db';pw='temporary-test-password!'
 with sqlite3.connect(db) as c:
  c.executescript(SCHEMA+';'+MIGRATION_2+';'+radar.SCHEMA);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=3');c.execute("INSERT INTO users VALUES(1,'legacy@example.test','legacy-placeholder',1)");c.execute("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(1,'Anterior',100,'Palmas','Casa','Usado')")
 st=Store(db)
 with st.conn() as c:check('Migração A3→B2 preserva anúncio e cria variante padrão',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT label,on_hand,reserved FROM trade_stock').fetchone()[:]==('Padrão',1,0) and c.execute('SELECT action,actor FROM trade_stock_events').fetchone()[:]==('migration',None))
 check('Migração A4 repetível',Store(db).path==db)
 bad=Path(temp)/'bad.db'
 with sqlite3.connect(bad) as c:c.executescript(SCHEMA+';'+MIGRATION_2+';'+radar.SCHEMA);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=3');c.execute('CREATE TABLE trade_events(bad INTEGER)')
 try:Store(bad);raise AssertionError('Migração parcial aceita')
 except sqlite3.OperationalError:pass
 with sqlite3.connect(bad) as c:check('Rollback integral da migração Trade',c.execute('PRAGMA user_version').fetchone()[0]==3 and not c.execute("SELECT 1 FROM sqlite_master WHERE name='trade_variants'").fetchone())
 for n in ['seller','buyer','other','ui']:st.add_user(n+'@example.test',pw)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  s,b,o,u,g=[Client(origin) for _ in range(5)]
  for cli,n in zip([s,b,o,u],['seller','buyer','other','ui']):assert cli.login(n+'@example.test',pw)[0]==200
  seq=0
  def call(cli,path,method='POST',body=None,key=None):
   global seq
   seq+=1;return cli.call(path,method,body,key=key or 'a4-operation-%08d'%seq)
  def listing(title='Notebook disputa',price=15000):
   body={'title':title,'price_cents':price,'city':'Palmas','category':'Eletrônicos','condition':'Usado'};r=call(s,'/listings',body=body);assert r[0]==200,r;lid=r[1]['id'];return lid,inventory(lid)['variants'][0]['id'],body
  def inventory(lid,cli=s):
   r=cli.call('/trade/listings/'+str(lid));assert r[0]==200,r;return r[1]
  def variant(lid,vid):return next(v for v in inventory(lid)['variants'] if v['id']==vid)
  def stock(lid,vid,n,rev=None,cli=s,key=None):return call(cli,f'/trade/variants/{vid}','PUT',{'revision':variant(lid,vid)['revision'] if rev is None else rev,'on_hand':n},key)
  def propose(cli,lid,vid,q=1,price=12000,key=None):return call(cli,'/trade/offers',body={'listing_id':lid,'variant_id':vid,'quantity':q,'unit_cents':price},key=key)
  def get(cli,oid):
   r=cli.call(f'/trade/offers/{oid}');assert r[0]==200,r;return r[1]
  def act(cli,oid,action,rev=None,key=None,**extra):return call(cli,f'/trade/offers/{oid}','PUT',{'revision':get(cli,oid)['offer']['revision'] if rev is None else rev,'action':action,**extra},key)
  lid,vid,fields=listing();v=variant(lid,vid)
  check('Estoque inicial e histórico do novo anúncio',v['available']==v['on_hand']==1 and inventory(lid)['stock_history'][0]['action']=='initial')
  check('Visitante não acessa negociação',g.call('/trade/panel')[0]==401 and g.call(f'/trade/listings/{lid}')[0]==401)
  check('Comprador recebe apenas estoque disponível',set(inventory(lid,b)['variants'][0])=={'id','label','available'})
  check('Terceiro não altera estoque',stock(lid,vid,10,cli=o)[0]==404)
  check('CSRF exigido para mutação Trade',s.call(f'/trade/variants/{vid}','PUT',{'revision':1,'on_hand':5},key='a4-wrong-csrf-key',headers={'X-Widget-CSRF':o.csrf})[0]==403)
  check('Chave idempotente obrigatória',b.call('/trade/offers','POST',{'listing_id':lid,'variant_id':vid,'quantity':1,'unit_cents':12000})[0]==422)
  check('Estoque rejeita booleanos e negativos',stock(lid,vid,True)[0]==422 and stock(lid,vid,-1)[0]==422)
  r=call(s,f'/trade/listings/{lid}/variants',body={'label':'Preto / M','on_hand':2});assert r[0]==200,r;v2=r[1]['id'];check('Variante independente e nome normalizado',variant(lid,v2)['available']==2 and call(s,f'/trade/listings/{lid}/variants',body={'label':'PRETO / M','on_hand':2})[0]==409)
  lid2,vid2,_=listing('Produto separado');check('Variante de outro anúncio recusada',propose(b,lid,vid2)[0]==404)
  check('Proposta para anúncio próprio recusada',propose(s,lid,vid)[0]==404)
  check('Quantidade, preço e total validados',propose(b,lid,vid,True)[0]==422 and propose(b,lid,vid,1,0)[0]==422 and propose(b,lid,vid,2,100000000000)[0]==422)
  check('Quantidade além do disponível recusada',propose(b,lid,vid,2)[0]==409)
  p=propose(b,lid,vid,key='a4-proposal-first-key');assert p[0]==200,p;oid=p[1]['id'];check('Proposta não reserva estoque',variant(lid,vid)['available']==1 and get(b,oid)['offer']['state']=='pending')
  check('Replay da mesma proposta e duplicata semântica',propose(b,lid,vid,key='a4-proposal-first-key')[1]==p[1] and propose(b,lid,vid)[1]['id']==oid and len(get(b,oid)['history'])==1)
  check('Chave reutilizada com outros termos recusada',propose(b,lid,vid,price=100,key='a4-proposal-first-key')[0]==409)
  check('Terceiro não lê ou altera proposta',o.call(f'/trade/offers/{oid}')[0]==404 and act(o,oid,'accept',rev=1)[0]==404 and o.call('/trade/panel')[1]['offers']==[])
  check('Comprador não aceita própria proposta',act(b,oid,'accept')[0]==409)
  check('Contraproposta inválida rejeitada',act(s,oid,'counter',unit_cents=12000)[0]==422)
  r=act(s,oid,'counter',unit_cents=13000);check('Contraproposta atualiza valor e troca turno',r[0]==200 and get(b,oid)['offer']['your_turn'] and get(b,oid)['offer']['unit_cents']==13000)
  check('Revisão antiga não aceita termos alterados',act(b,oid,'accept',rev=1)[0]==409)
  check('Vendedor não aceita própria contraproposta',act(s,oid,'accept')[0]==409)
  # Reserve the last unit from two different buyers, accepted concurrently by seller and buyer.
  other=propose(o,lid,vid);assert other[0]==200,other;oid2=other[1]['id']
  with cf.ThreadPoolExecutor(max_workers=2) as pool:
   futures=[pool.submit(act,b,oid,'accept',2,'a4-concurrent-buyer-1'),pool.submit(act,s,oid2,'accept',1,'a4-concurrent-seller-2')];out=[f.result() for f in futures]
  check('Concorrência pela última unidade: uma reserva',sorted(x[0] for x in out)==[200,409] and variant(lid,vid)['available']==0 and variant(lid,vid)['reserved']==1)
  winner=oid if out[0][0]==200 else oid2;loser=oid2 if winner==oid else oid;buyer=b if winner==oid else o;loserBuyer=o if winner==oid else b
  check('Variante separada não afetada pela reserva',variant(lid,v2)['available']==2)
  check('Estoque não pode cair abaixo de reservas',stock(lid,vid,0)[0]==409)
  check('Edição de anúncio congelada durante reserva',s.call(f'/listings/{lid}','PUT',{**fields,'title':'Alterado','revision':1})[0]==409)
  im=BytesIO();Image.new('RGB',(32,32),'blue').save(im,format='PNG');check('Upload de foto congelado durante reserva',s.call(f'/listings/{lid}/photos','POST',{'image':base64.b64encode(im.getvalue()).decode()})[0]==409)
  check('Uma confirmação de cancelamento não libera',act(buyer,winner,'cancel')[0]==200 and variant(lid,vid)['available']==0)
  check('Votos conflitantes não concluem nem liberam',act(s,winner,'complete')[0]==200 and get(s,winner)['offer']['state']=='reserved' and variant(lid,vid)['on_hand']==1)
  with st.conn() as c:c.execute('UPDATE trade_offers SET reserved_at=? WHERE id=?',(int(time.time())-49*3600,winner))
  check('Reserva antiga sinalizada sem liberação automática',get(s,winner)['offer']['review_due'] and variant(lid,vid)['reserved']==1)
  check('Retirada do voto preserva a reserva',act(s,winner,'clear_vote')[0]==200 and get(s,winner)['offer']['state']=='reserved')
  key='a4-consensus-cancel-key';rev=get(s,winner)['offer']['revision'];r=act(s,winner,'cancel',rev,key);check('Cancelamento consensual libera uma unidade',r[0]==200 and r[1]['state']=='cancelled' and variant(lid,vid)['available']==1 and variant(lid,vid)['on_hand']==1)
  check('Replay do cancelamento não libera duas vezes',act(s,winner,'cancel',rev,key)[1]==r[1] and variant(lid,vid)['available']==1 and len([e for e in inventory(lid)['stock_history'] if e['action']=='release'])==1)
  check('Estado terminal rejeita nova ação',act(s,winner,'complete')[0]==409)
  # Loser remains pending and can accept after release with proper actor.
  lo=get(loserBuyer,loser)['offer'];acceptor=loserBuyer if lo['your_turn'] else s
  check('Proposta concorrente pode reservar após liberação',act(acceptor,loser,'accept')[0]==200 and variant(lid,vid)['reserved']==1)
  check('Primeira conclusão não consome estoque',act(loserBuyer,loser,'complete')[0]==200 and variant(lid,vid)['on_hand']==1)
  rev=get(s,loser)['offer']['revision'];key='a4-complete-final-key';r=act(s,loser,'complete',rev,key);check('Conclusão bilateral consome uma unidade',r[0]==200 and r[1]['state']=='completed' and variant(lid,vid)['on_hand']==0 and variant(lid,vid)['reserved']==0)
  check('Replay da conclusão não consome novamente',act(s,loser,'complete',rev,key)[1]==r[1] and variant(lid,vid)['on_hand']==0)
  check('Histórico conserva valores, atores e revisões',len(get(s,winner)['history'])==get(s,winner)['offer']['revision'] and all(e['quantity']==1 for e in get(s,winner)['history']) and get(b,oid)['history'][1]['unit_cents']==13000)
  # Stock revision, multi-quantity, same-idempotency concurrent requests.
  old=variant(lid,v2)['revision'];check('Ajuste de estoque com revisão',stock(lid,v2,3,old)[0]==200 and stock(lid,v2,4,old)[0]==409)
  with cf.ThreadPoolExecutor(max_workers=4) as pool:rs=list(pool.map(lambda i:propose(b,lid,v2,2,10000,key='a4-same-concurrent-key'),range(4)))
  check('Quatro envios concorrentes idempotentes',all(r[0]==200 and r[1]['id']==rs[0][1]['id'] for r in rs));m=rs[0][1]['id']
  check('Reserva de múltiplas unidades',act(s,m,'accept')[0]==200 and variant(lid,v2)['reserved']==2 and variant(lid,v2)['available']==1)
  check('Moderação não libera reservas automaticamente',st.restrict(lid,'teste de moderação') is None and variant(lid,v2)['reserved']==2 and propose(o,lid,v2)[0]==404)
  check('Terceiro não acessa estoque restrito',o.call(f'/trade/listings/{lid}')[0]==404)
  check('Partes ainda resolvem reserva moderada',act(b,m,'cancel')[0]==200 and act(s,m,'cancel')[0]==200 and variant(lid,v2)['reserved']==0)
  p=propose(b,lid2,vid2);assert p[0]==200;stale=p[1]['id'];orig=s.call(f'/listings/{lid2}')[1];edit={k:orig[k] for k in ('title','price_cents','city','category','condition','revision')};edit['title']='Produto alterado';assert s.call(f'/listings/{lid2}','PUT',edit)[0]==200
  check('Mudança do anúncio invalida aceite de proposta antiga',act(s,stale,'accept')[0]==409 and act(s,stale,'decline')[0]==200)
  check('Recusa não modifica estoque',variant(lid2,vid2)['available']==1)
  p=propose(b,lid2,vid2);assert p[0]==200;check('Retirada unilateral antes de reserva',act(b,p[1]['id'],'withdraw')[0]==200 and variant(lid2,vid2)['available']==1)
  # Radar reacts to stock transitions with no new duplicate.
  radlid,radvid,_=listing('Camera teste estoque',10000);assert b.call('/radar/preferences','PUT',{'alerts':True,'opportunities':False})[0]==200;assert call(b,'/radar',body={'query':'Camera teste estoque','budget_cents':20000,'category':'Eletrônicos'})[0]==200
  def alerts():return [x for x in b.call('/radar/panel')[1]['notifications'] if x['listing_id']==radlid]
  check('Radar reconhece estoque disponível',len(alerts())==1);alertid=alerts()[0]['id'];p=propose(b,radlid,radvid);assert p[0]==200;radid=p[1]['id'];assert act(s,radid,'accept')[0]==200
  check('Reserva integral oculta catálogo e alertas',radlid not in [x['id'] for x in g.snap()['listings']] and alerts()==[])
  assert act(b,radid,'cancel')[0]==200 and act(s,radid,'cancel')[0]==200
  check('Liberação restaura catálogo e alerta sem duplicação',radlid in [x['id'] for x in g.snap()['listings']] and len(alerts())==1 and alerts()[0]['id']==alertid)
  # Transaction rollback if side-effect fails with controlled SQLite error.
  p=propose(b,radlid,radvid);assert p[0]==200;rollbackid=p[1]['id'];oldhook=radar.on_listing
  def fail(c,l):raise sqlite3.OperationalError('fault injection')
  radar.on_listing=fail
  try:check('Falha após alteração reverte reserva e auditoria',act(s,rollbackid,'accept')[0]==503 and get(s,rollbackid)['offer']['state']=='pending' and len(get(s,rollbackid)['history'])==1 and variant(radlid,radvid)['reserved']==0)
  finally:radar.on_listing=oldhook
  check('Aceite funciona após rollback',act(s,rollbackid,'accept')[0]==200)
  # Additional concurrent resolution and stock adjustment race.
  raceid,racevid,_=listing('Estoque e aceite simultâneos');p=propose(o,raceid,racevid);assert p[0]==200;raceoffer=p[1]['id'];rrev=variant(raceid,racevid)['revision']
  with cf.ThreadPoolExecutor(max_workers=2) as pool:
   fs=[pool.submit(act,s,raceoffer,'accept',1,'a4-race-accept-key'),pool.submit(stock,raceid,racevid,0,rrev,s,'a4-race-stock-key')];rs=[f.result() for f in fs]
  check('Aceite e ajuste de estoque concorrentes não violam saldo',sorted(x[0] for x in rs)==[200,409] and variant(raceid,racevid)['on_hand']>=variant(raceid,racevid)['reserved'])
  if rs[0][0]!=200:
   assert stock(raceid,racevid,1)[0]==200 and act(s,raceoffer,'accept')[0]==200
  revision=get(s,raceoffer)['offer']['revision']
  with cf.ThreadPoolExecutor(max_workers=2) as pool:
   fs=[pool.submit(act,s,raceoffer,'cancel',revision,'a4-race-vote-seller'),pool.submit(act,o,raceoffer,'cancel',revision,'a4-race-vote-buyer0')];rs=[f.result() for f in fs]
  check('Votos concorrentes com revisão idêntica não perdem atualização',sorted(x[0] for x in rs)==[200,409] and variant(raceid,racevid)['reserved']==1)
  other_voter=o if rs[0][0]==200 else s
  check('Retry com revisão nova encerra exatamente uma vez',act(other_voter,raceoffer,'cancel')[0]==200 and variant(raceid,racevid)['available']==1 and len([e for e in inventory(raceid)['stock_history'] if e['action']=='release'])==1)
  p=propose(o,raceid,racevid);assert p[0]==200;pauseoffer=p[1]['id'];assert s.call(f'/listings/{raceid}/status','PUT',{'status':'paused'})[0]==200
  check('Pausa impede novo aceite mas permite recusa',act(s,pauseoffer,'accept')[0]==409 and act(s,pauseoffer,'decline')[0]==200)
  # Real rate limit (controlled existing counter).
  with st.conn() as c:
   uid=c.execute("SELECT id FROM users WHERE email='buyer@example.test'").fetchone()[0];c.execute('INSERT INTO trade_limits VALUES(?,?,?,?) ON CONFLICT(user_id,kind) DO UPDATE SET window=excluded.window,count=excluded.count',(uid,'offer',int(time.time())//3600,30))
  check('Quota de criação aplicada pelo servidor',propose(b,lid2,vid2)[0]==429)
  restored=backup(db,Path(temp)/'restored.db')
  with sqlite3.connect(restored) as c:check('Backup B2 mantém reservas e eventos',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute("SELECT count(*) FROM trade_offers WHERE state='reserved'").fetchone()[0]>=1 and c.execute('SELECT count(*) FROM trade_events').fetchone()[0]>10)
  with st.conn() as c:check('Invariantes finais de estoque e FK',not c.execute('SELECT 1 FROM trade_stock WHERE reserved>on_hand OR reserved<0').fetchone() and not c.execute('PRAGMA foreign_key_check').fetchone())
  # UI real server, fresh buyer and seller. Browser transport fallback matches historical harness.
  uiid,uivid,_=listing('Notebook UI <b>literal</b>',19900)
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
   def ui_logout():
    if page.locator('#modal').evaluate('(e)=>e.open'):page.locator('#close').click()
    page.locator('#account').click();page.get_by_role('button',name='Sair da conta').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   ui_login('ui');page.locator(f'[data-detail="{uiid}"]').click();page.locator('#a4OfferEntry').click();page.locator('#a4price').fill('179.00');check('UI proposta mostra preço unitário e total',page.locator('.a4-total').inner_text().endswith('179,00'));page.screenshot(path=str(BASE/'a4-proposal-mobile.png'));page.get_by_role('button',name='Enviar proposta').click();page.wait_for_function("document.querySelector('#a4Panel')?.textContent.includes('Aguardando resposta')")
   offers=u.call('/trade/panel')[1]['offers'];ui_offer=next(x['id'] for x in offers if x['listing_id']==uiid);check('UI proposta persiste e renderiza HTML como texto',get(u,ui_offer)['offer']['unit_cents']==17900 and page.locator('.a4-heading h3').inner_text()=='Notebook UI <b>literal</b>' and page.locator('.a4-heading h3 b').count()==0)
   ui_logout();ui_login('seller');page.locator('#account').click();page.get_by_role('button',name='Minhas negociações').click();row=page.locator('.a4-row').filter(has_text='Notebook UI');row.get_by_role('button',name='Ver negociação').click();page.get_by_role('button',name='Aceitar e reservar').click();page.wait_for_function("document.querySelector('#a4Panel')?.textContent.includes('Unidades reservadas')");check('UI aceite cria reserva no backend',get(s,ui_offer)['offer']['state']=='reserved' and variant(uiid,uivid)['reserved']==1);page.screenshot(path=str(BASE/'a4-reservation-mobile.png'))
   page.get_by_role('button',name='Solicitar cancelamento').click();page.wait_for_function("document.querySelector('#a4Panel')?.textContent.includes('Você: Cancelar')");check('UI registra voto unilateral sem liberar',variant(uiid,uivid)['reserved']==1)
   ui_logout();ui_login('ui');page.locator('#account').click();page.get_by_role('button',name='Minhas negociações').click();page.locator('.a4-row').filter(has_text='Notebook UI').get_by_role('button',name='Ver negociação').click();page.get_by_role('button',name='Solicitar cancelamento').click();page.wait_for_function("document.querySelector('#a4Panel')?.textContent.includes('Negociação encerrada')");check('UI cancelamento bilateral libera unidade',get(s,ui_offer)['offer']['state']=='cancelled' and variant(uiid,uivid)['available']==1)
   page.locator('.a4-history summary').click();check('UI exibe histórico real',page.locator('.a4-history .a4-row').count()==4)
   ui_logout();ui_login('seller');page.locator('#account').click();page.locator('.a2-account-row').filter(has_text='Notebook UI').get_by_role('button',name='Estoque e variantes').click();page.locator('#a4variant').fill('Azul');page.locator('#a4variantqty').fill('3');page.get_by_role('button',name='Adicionar variante').click();page.wait_for_function("document.querySelector('#a4Panel')?.textContent.includes('Azul')");check('UI adiciona variante persistente',any(v['label']=='Azul' and v['on_hand']==3 for v in inventory(uiid)['variants']));page.screenshot(path=str(BASE/'a4-stock-mobile.png'))
   check('UI sem overflow e sem erros JS',page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
