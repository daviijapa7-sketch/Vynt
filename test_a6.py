"""Shield A6 real HTTP, SQLite transactions, Chromium interaction."""
import concurrent.futures as cf,json,socket,sqlite3,tempfile,threading,time,urllib.request,urllib.error,http.cookiejar,os,uuid
from pathlib import Path
import uvicorn
from server import create_app,Store,APP_ID,SCHEMA,MIGRATION_2
import trade,radar,business,shield
from backup_db import backup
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
  req=urllib.request.Request(self.origin+('/widget-api/v1'+path if path!='/' else '/'),method=method,data=json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=10)
  except urllib.error.HTTPError as e:r=e
  with r:
   x=r.read();return r.status,(json.loads(x) if 'application/json' in r.headers.get('Content-Type','') else x.decode()),dict(r.headers)
 def get(self,path):
  r=self.call(path);assert r[0]==200,r;return r[1]
 def login(self,name,pw):
  r=self.call('/login','POST',{'email':name+'@example.test','password':pw});self.csrf=self.get('/snapshot')['csrf'] or '';return r
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'a6.db';pw='temporary-test-password!'
 def v5(path,bad=False):
  with sqlite3.connect(path) as c:
   c.executescript(SCHEMA+';'+MIGRATION_2+';'+radar.SCHEMA+';'+trade.SCHEMA+';'+trade.TRIGGER+';'+business.SCHEMA+';');c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=5');c.execute("INSERT INTO users VALUES(1,'legacy@example.test','legacy-placeholder',1)");c.execute("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(1,'Anterior',100,'Palmas','Casa','Usado')")
   if bad:c.execute('CREATE TABLE shield_events(bad INTEGER)')
 v5(db);st=Store(db)
 with st.conn() as c:check('Migração v5→v10 preserva anúncio e estoque',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT title FROM listings').fetchone()[0]=='Anterior' and c.execute('SELECT on_hand FROM trade_stock').fetchone()[0]==1 and not c.execute('SELECT * FROM shield_roles').fetchone())
 check('Migração repetível',Store(db).path==db)
 bad=Path(temp)/'bad.db';v5(bad,True)
 try:Store(bad);raise AssertionError('Migração parcial aceita')
 except sqlite3.OperationalError:pass
 with sqlite3.connect(bad) as c:check('Rollback integral da migração Shield',c.execute('PRAGMA user_version').fetchone()[0]==5 and not c.execute("SELECT 1 FROM sqlite_master WHERE name='shield_roles'").fetchone())
 names=['seller','buyer','other','mod','mod2','rev','rev2','ui'];[st.add_user(n+'@example.test',pw) for n in names]
 for n,r in [('mod','moderator'),('mod2','moderator'),('rev','reviewer'),('rev2','reviewer')]:st.set_role(n+'@example.test',r)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  s,b,o,m,m2,r,r2,u,g=[Client(origin) for _ in range(9)]
  for cli,n in zip([s,b,o,m,m2,r,r2,u],names):assert cli.login(n,pw)[0]==200
  def listing(cli=s,title='Notebook Shield'):
   x=cli.call('/listings','POST',{'title':title,'price_cents':15000,'city':'Palmas','category':'Eletrônicos','condition':'Usado'});assert x[0]==200,x;return x[1]['id']
  def inventory(lid):return s.get('/trade/listings/'+str(lid))['variants'][0]
  def report(cli,target,kind='listing',reason='Relato privado <script>literal</script>',key=None,**extra):return cli.call('/shield/cases','POST',{'kind':kind,'target':target,'category':'fraud','reason':reason,**extra},key=key)
  def detail(cli,id):return cli.get('/shield/cases/'+str(id))['case']
  def act(cli,id,action,rev,reason='Decisão fundamentada',key=None,**extra):return cli.call('/shield/cases/'+str(id),'PUT',{'action':action,'revision':rev,'reason':reason,**extra},key=key)
  def queue(cli,scope='queue'):return cli.get('/shield/panel?scope='+scope)['items']
  def states(cli):return {x['id']:x['state'] for x in queue(cli)}
  lid=listing();vid=inventory(lid)['id'];path='/shield/cases'
  check('Visitante sem acesso aos casos',g.call('/shield/panel')[0]==401 and report(g,lid)[0]==401)
  check('Membro não vê fila administrativa',b.call('/shield/panel?scope=queue')[0]==403 and b.call('/shield/panel?scope=handled')[0]==403)
  check('CSRF, origem e chave obrigatórios',b.call(path,'POST',{},headers={'X-Widget-CSRF':'x'})[0]==403 and b.call(path,'POST',{},headers={'Origin':'https://evil.test'})[0]==403 and report(b,lid,key='')[0]==422)
  check('Campos, categorias, razão e alvo validados',all(x[0]==422 for x in (report(b,lid,role='moderator'),report(b,lid,reason=''),report(b,True),report(b,lid,reason='a'*1001),report(b,lid,kind='unknown'))))
  check('Auto denúncia e alvo inexistente bloqueados',report(s,lid)[0]==404 and report(b,99999)[0]==404)
  with cf.ThreadPoolExecutor(max_workers=4) as p:results=list(p.map(lambda _:report(b,lid),range(4)))
  check('Denúncia concorrente deduplicada',all(x[0]==200 for x in results) and len({x[1]['id'] for x in results})==1);cid=results[0][1]['id']
  check('Denúncia conflitante não sobrescreve relato',report(b,lid,reason='Outro texto')[0]==409 and detail(b,cid)['reason'].startswith('Relato privado'))
  check('Terceiro e dono não leem denúncia inicial',o.call(f'{path}/{cid}')[0]==404 and s.call(f'{path}/{cid}')[0]==404)
  check('Fila apenas moderador, evidência textual literal',states(m)=={cid:'open'} and states(r)=={} and detail(m,cid)['context']['listing']['title']=='Notebook Shield' and '<script>' in detail(m,cid)['reason'])
  check('Denunciante não decide e revisor não atua antes do recurso',act(b,cid,'restrict',1)[0]==403 and act(r,cid,'restrict',1)[0]==404)
  check('Não é possível inserir campos administrativos',act(m,cid,'restrict',1,role='reviewer')[0]==422)
  # Two staff act on same revision, one restriction only.
  with cf.ThreadPoolExecutor(max_workers=2) as p:results=list(p.map(lambda cli:act(cli,cid,'restrict',1),[m,m2]))
  check('Restrição concorrente: um único aceite',sorted(x[0] for x in results)==[200,409] or sorted(x[0] for x in results)==[200,404]);winner=m if results[0][0]==200 else m2;loser=m2 if winner is m else m
  check('Restrição retira anúncio do catálogo e Radar sem alterar estoque',lid not in [x['id'] for x in g.get('/snapshot')['listings']] and inventory(lid)['on_hand']==1 and inventory(lid)['reserved']==0)
  check('Dono vê decisão, não relato ou identidade', 'reason' not in detail(s,cid) and 'actor_id' not in json.dumps(detail(s,cid)) and detail(s,cid)['can_appeal'])
  check('Denunciante não pode recorrer da restrição',act(b,cid,'appeal',2)[0]==403)
  ap=act(s,cid,'appeal',2,'Recurso privado <b>literal</b>');check('Recurso persistente e privado',ap[0]==200 and 'appeal' not in detail(b,cid) and detail(r,cid)['appeal'].startswith('Recurso privado'))
  check('Mesmo moderador e outro moderador não julgam recurso',act(winner,cid,'overturn',3)[0]==403 and act(loser,cid,'overturn',3)[0]==404)
  check('Revisor pode restaurar apenas restrição do caso',act(r,cid,'overturn',3)[0]==200 and inventory(lid)['on_hand']==1 and lid in [x['id'] for x in g.get('/snapshot')['listings']])
  check('Histórico completo, quatro eventos e decisão rastreável',len(detail(r,cid)['history'])==4 and detail(r,cid)['history'][-1]['actor_role']=='reviewer' and detail(b,cid)['state']=='restored')
  check('Repetição de decisão obsoleta não muda estoque',act(r,cid,'overturn',3)[0]==409 and inventory(lid)['on_hand']==1)
  # Report dismissed, reporter appeals, independent moderator reopens and restriction may be appealed by owner.
  l2=listing(title='Denúncia reaberta');c2=report(b,l2,key='a6-replay-report-0001')[1]['id'];check('Chave idempotente retorna mesmo caso',report(b,l2,key='a6-replay-report-0001')[1]['id']==c2 and report(b,l2,reason='mudou',key='a6-replay-report-0001')[0]==409)
  assert act(m,c2,'dismiss',1)[0]==200;check('Denunciante pode recorrer do arquivamento',detail(b,c2)['can_appeal'] and act(b,c2,'appeal',2)[0]==200)
  check('Revisor reabre sem restringir unilateralmente',act(r,c2,'overturn',3)[0]==200 and detail(b,c2)['state']=='reopened' and l2 in [x['id'] for x in g.get('/snapshot')['listings']])
  check('Reabertura exige outro moderador',act(m,c2,'restrict',4)[0]==403 and c2 in states(m2) and act(m2,c2,'restrict',4)[0]==200)
  check('Dono conserva direito a recurso após reabertura',act(s,c2,'appeal',5)[0]==200 and act(r,c2,'overturn',6)[0]==403 and act(r2,c2,'uphold',6)[0]==200)
  # Role changes cannot permit reviewing own earlier decision, and revoke sessions.
  l3=listing(title='Separação de função');c3=report(b,l3)[1]['id'];assert act(m,c3,'restrict',1)[0]==200 and act(s,c3,'appeal',2)[0]==200
  st.set_role('mod@example.test','reviewer');check('Troca de função revoga sessão',m.call('/shield/panel')[0]==401);assert m.login('mod',pw)[0]==200
  check('Troca de função não permite julgar própria decisão',act(m,c3,'overturn',3)[0]==403 and c3 not in states(m));assert act(r,c3,'uphold',3)[0]==200
  st.set_role('mod@example.test','moderator');assert m.login('mod',pw)[0]==200
  l4=listing(m,title='Anúncio de funcionário');c4=report(b,l4)[1]['id'];check('Funcionário não acessa denúncia do próprio anúncio',m.call(f'{path}/{c4}')[0]==404 and c4 not in states(m));assert act(m2,c4,'dismiss',1)[0]==200
  l5=listing(title='Restrição anterior');c5=report(b,l5)[1]['id'];st.restrict(l5,'Restrição legada');check('Shield não assume restrição legada',act(m,c5,'restrict',1)[0]==409 and detail(b,c5)['state']=='open')
  # Trade review with an actual reserved unit.
  tradeid=listing(title='Reserva protegida');v=inventory(tradeid)['id'];offer=b.call('/trade/offers','POST',{'listing_id':tradeid,'variant_id':v,'quantity':1,'unit_cents':12000})[1]['id'];assert s.call('/trade/offers/'+str(offer),'PUT',{'action':'accept','revision':1})[0]==200
  with st.conn() as c:c.execute('UPDATE trade_offers SET reserved_at=? WHERE id=?',(int(time.time())-49*3600,offer))
  check('Terceiro não abre revisão de negociação',report(o,offer,'trade')[0]==404)
  with cf.ThreadPoolExecutor(max_workers=2) as p:res=list(p.map(lambda cli:report(cli,offer,'trade'),[b,s]))
  check('Somente um conflito ativo por reserva',sorted(x[0] for x in res)==[200,409]);tc=next(x[1]['id'] for x in res if x[0]==200)
  check('Ambos veem caso e apenas relator vê seu relato',sum('reason' in detail(cli,tc) for cli in (s,b))==1 and detail(s,tc)['trade_state']=='reserved')
  check('Moderador vê contexto, não chat nem CRM',detail(m,tc)['context']['trade']['state']=='reserved' and 'messages' not in json.dumps(detail(m,tc)['context']) and m.call('/trade/offers/'+str(offer))[0]==404)
  check('Moderador não pode liberar estoque ou concluir reserva',act(m,tc,'release',1)[0]==422 and act(m,tc,'complete',1)[0]==422 and inventory(tradeid)['reserved']==1)
  assert act(m,tc,'recommend',1,'Conferir entrega e conversar')[0]==200
  check('Revisão independente não pode ser feita pelo primeiro moderador',act(m,tc,'review',2)[0]==403 and act(r,tc,'release',2)[0]==422)
  check('Revisão administrativa não libera, nem conclui',act(r,tc,'review',2,'Aguardar consenso')[0]==200 and detail(s,tc)['trade_state']=='reserved' and inventory(tradeid)['reserved']==1 and s.get('/business/review')['total']==1)
  check('Reserva não pode ter estoque reduzido por vendedor',s.call('/trade/variants/'+str(v),'PUT',{'revision':inventory(tradeid)['revision'],'on_hand':0})[0]==409)
  assert b.call('/trade/offers/'+str(offer),'PUT',{'action':'cancel','revision':2})[0]==200
  check('Voto unilateral mantém reserva',inventory(tradeid)['reserved']==1 and detail(s,tc)['trade_state']=='reserved')
  assert s.call('/trade/offers/'+str(offer),'PUT',{'action':'cancel','revision':3})[0]==200
  check('Consenso original libera uma vez, histórico Shield preservado',inventory(tradeid)['reserved']==0 and inventory(tradeid)['on_hand']==1 and detail(s,tc)['trade_state']=='cancelled' and detail(s,tc)['state']=='reviewed')
  check('Reserva encerrada não recebe novo conflito',report(b,offer,'trade')[0]==409)
  check('Página e filtro inválidos rejeitados',m.call('/shield/panel?page=0')[0]==422 and m.call('/shield/panel?scope=all')[0]==422 and m.call('/shield/panel?x=1')[0]==422)
  # A failed audit insert must roll back the restriction itself.
  roll=listing(title='Rollback Shield');rc=report(o,roll)[1]['id']
  with st.conn() as c:c.execute("CREATE TRIGGER shield_test_fail BEFORE INSERT ON shield_events WHEN NEW.case_id="+str(rc)+" AND NEW.action='restrict' BEGIN SELECT RAISE(ABORT,'injected'); END")
  # Exercise Store directly to avoid returning an expected internal failure to the HTTP client.
  try:
   with st.conn() as c:
    c.execute('BEGIN IMMEDIATE');uid=c.execute("SELECT id FROM users WHERE email='mod@example.test'").fetchone()[0];from server import Fault,textval
    shield.mutate(c,'PUT','/shield/cases/'+str(rc),{'action':'restrict','revision':1,'reason':'Teste rollback'},uid,uuid.uuid4().hex,Fault,textval,radar)
   raise AssertionError('Falha de auditoria não abortou')
  except sqlite3.IntegrityError:pass
  with st.conn() as c:c.execute('DROP TRIGGER shield_test_fail');check('Falha de auditoria reverte restrição e estado atomicamente',c.execute('SELECT status FROM listings WHERE id=?',(roll,)).fetchone()[0]=='published' and c.execute('SELECT state FROM shield_cases WHERE id=?',(rc,)).fetchone()[0]=='open' and c.execute('SELECT count(*) FROM moderation WHERE listing_id=?',(roll,)).fetchone()[0]==0)
  paused=listing(title='Anúncio pausado');pc=report(o,paused)[1]['id'];assert s.call('/listings/'+str(paused)+'/status','PUT',{'status':'paused'})[0]==200;assert act(m,pc,'restrict',1)[0]==200 and act(s,pc,'appeal',2)[0]==200
  with cf.ThreadPoolExecutor(max_workers=2) as p:rr=list(p.map(lambda cli:act(cli,pc,'overturn',3),[r,r2]))
  check('Recursos concorrentes revertem uma vez e preservam pausa',sum(x[0]==200 for x in rr)==1 and s.get('/listings/'+str(paused))['status']=='paused' and len(detail(s,pc)['history'])==4)
  # 10/day by account and no case creation on cap.
  for i in range(10):assert report(u,listing(title='Teste limite '+str(i)))[0]==200
  check('Limite diário de denúncias',report(u,listing(title='Limite excedido'))[0]==429 and u.get('/shield/panel')['total']==10)
  with st.conn() as c:
   check('Auditoria sem revisões duplicadas',not c.execute('SELECT case_id,revision,count(*) FROM shield_events GROUP BY case_id,revision HAVING count(*)>1').fetchone());check('Papéis auditados no banco',c.execute('SELECT count(*) FROM shield_role_events').fetchone()[0]==6)
  for sql in ('UPDATE shield_events SET note=\'adulterado\'','DELETE FROM shield_events','DELETE FROM shield_role_events'):
   try:
    with st.conn() as c:c.execute(sql)
    raise AssertionError('Auditoria alterável')
   except sqlite3.IntegrityError:pass
  check('Triggers impedem UPDATE e DELETE do histórico',True)
  cp=backup(db,Path(temp)/'copy.db')
  with sqlite3.connect(cp) as c:check('Backup contém Shield e integridade referencial',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT count(*) FROM shield_cases').fetchone()[0]>=16 and not c.execute('PRAGMA foreign_key_check').fetchone())
  # Browser with same HTTP bridge fallback as previous releases.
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
   def login(name):
    page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");page.locator('#account').click();page.locator('#alphaEmail').fill(name+'@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   def logout():
    if page.locator('#modal').evaluate('(e)=>e.open'):page.locator('#close').click()
    page.locator('#account').click();page.get_by_role('button',name='Sair da conta').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   def panel():
    page.locator('#account').click();page.get_by_role('button',name='VYNT Shield',exact=True).click();page.locator('.a6-hero').wait_for()
   ui_lid=listing(title='Anúncio interface Shield');login('buyer');panel();check('UI membro não vê fila administrativa',not page.get_by_role('button',name='Fila de trabalho').count());page.locator('#close').click();page.locator('#query').fill('Anúncio interface Shield');page.locator('#query').press('Enter');page.locator(f'[data-detail="{ui_lid}"]').first.click();page.locator('#a6ReportEntry').click();page.locator('#a6reason').fill('<b>Teste literal</b>');check('UI cabeçalho empilhado em tela estreita',page.locator('.a6-hero').evaluate("e=>getComputedStyle(e).display==='grid'"));page.screenshot(path=str(BASE/'a6-report-mobile.png'));page.get_by_role('button',name='Registrar caso').click();page.wait_for_function("document.querySelector('#a6Panel .a6-hero h2')?.textContent==='Anúncio interface Shield'");check('UI denúncia cria caso e renderiza texto sem HTML',page.locator('#a6Panel').get_by_text('<b>Teste literal</b>',exact=True).count()==1 and page.locator('#a6Panel .a6-case b').count()==0)
   ui_cid=b.get('/shield/panel')['items'][0]['id'];logout();login('mod');panel();page.get_by_role('button',name='Fila de trabalho').click();page.locator('.a6-case').filter(has_text='Anúncio interface Shield').get_by_role('button',name='Abrir caso').click();page.locator('#a6action').select_option('restrict');page.locator('#a6reason').fill('Restrição de teste');page.screenshot(path=str(BASE/'a6-moderation-mobile.png'));page.get_by_role('button',name='Registrar decisão').click();page.wait_for_function("document.querySelector('#a6Panel .a6-hero')?.textContent.includes('Anúncio restrito')");check('UI moderação persiste restrição',detail(b,ui_cid)['state']=='restricted');logout();login('seller');panel();page.locator('.a6-case').filter(has_text='Anúncio interface Shield').get_by_role('button',name='Abrir caso').click();page.locator('#a6reason').fill('Recurso de teste');page.get_by_role('button',name='Registrar decisão').click();page.wait_for_function("document.querySelector('#a6Panel .a6-hero')?.textContent.includes('Recurso pendente')");check('UI vendedor registra recurso',detail(s,ui_cid)['state']=='appealed');logout();login('rev');panel();page.get_by_role('button',name='Fila de trabalho').click();page.locator('.a6-case').filter(has_text='Anúncio interface Shield').get_by_role('button',name='Abrir caso').click();page.locator('#a6action').select_option('overturn');page.locator('#a6reason').fill('Recurso aceito');page.screenshot(path=str(BASE/'a6-appeal-mobile.png'));page.get_by_role('button',name='Registrar decisão').click();page.wait_for_function("document.querySelector('#a6Panel .a6-hero')?.textContent.includes('Restrição revertida')");check('UI revisor restaura anúncio',detail(b,ui_cid)['state']=='restored');page.set_viewport_size({'width':1280,'height':900});page.screenshot(path=str(BASE/'a6-review-desktop.png'))
   for width in (320,375,390,768,1280):
    page.set_viewport_size({'width':width,'height':844});assert page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),width
   check('UI cinco larguras sem overflow e sem erro JS',not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
