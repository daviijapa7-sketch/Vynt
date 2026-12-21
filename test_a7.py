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

import identity
from collections import Counter
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'a7.db';pw='temporary-test-password!';newpw='new-temporary-password!';st=Store(db);st.add_user('legacy@example.test',pw);st.add_user('staff@example.test',pw);st.set_role('staff@example.test','moderator');st.add_user('other@example.test',pw)
 # Reconstruct v6 from actual migrated DB without Identity objects; verify migration preserves session.
 legacy=Path(temp)/'legacy.db';old=Store(legacy);old.add_user('old@example.test',pw);raw=old.login({'email':'old@example.test','password':pw},'migration',None)
 with old.conn() as c:
  for row in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'privacy_%'").fetchall():c.execute('DROP TRIGGER '+row[0])
  c.execute('DROP TRIGGER catalog_search_invalidate');c.execute('DROP TABLE catalog_search')
  for t in ('admin_mfa_sessions','admin_mfa_events','admin_mfa'):c.execute('DROP TABLE '+t)
  for idx in ('catalog_status_category_price','catalog_status_category_id'):c.execute('DROP INDEX '+idx)
  c.execute('DROP TABLE mail_outbox');c.execute('DROP TABLE mail_stats')
  for table in ('privacy_events','privacy_retention_runs','privacy_requests'):c.execute('DROP TABLE '+table)
  c.execute('DROP INDEX identity_session_user');c.execute('ALTER TABLE sessions DROP COLUMN created');c.execute('DROP TABLE identity_tokens');c.execute('DROP TABLE identity_profiles');c.execute('DROP TABLE identity_limits');c.execute('PRAGMA user_version=6')
 old=Store(legacy)
 with old.conn() as c:check('Migração v6→v10 preserva usuário e sessão sem inventar verificação',c.execute('PRAGMA user_version').fetchone()[0]==10 and old.session(c,raw) is not None and not c.execute('SELECT * FROM identity_profiles').fetchone())
 captured={};lock=threading.Lock()
 def mail(e,p,code):
  with lock:captured.setdefault((e,p),[]).append(code)
 def code(e,p):return captured[e,p][-1]
 def boot(mailer):
  sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);origin=f'http://127.0.0.1:{sock.getsockname()[1]}';srv=uvicorn.Server(uvicorn.Config(create_app(db,origin,mailer),log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started;return sock,origin,srv,th
 sock,origin,srv,th=boot(None)
 try:
  g=Client(origin);check('Sem SMTP, cadastro falha explicitamente',g.call('/identity/register/request','POST',{'email':'disabled@example.test'})[0]==503);check('Sem SMTP, reset falha explicitamente',g.call('/identity/reset/request','POST',{'email':'legacy@example.test'})[0]==503)
  with st.conn() as c:check('Sem SMTP, nenhum token criado',not c.execute('SELECT * FROM identity_tokens').fetchone())
 finally:srv.should_exit=True;th.join(5);sock.close()
 def fail_mail(*args):raise OSError('test-only')
 sock,origin,srv,th=boot(fail_mail)
 try:
  g=Client(origin);r=g.call('/identity/register/request','POST',{'email':'failed@example.test'});check('Falha do transporte não expõe segredo nem confirma envio',r[0]==200 and set(r[1])=={'ok','message'} and 'encaminhado' in r[1]['message'])
  with st.conn() as c:check('Falha de transporte não cria conta',not c.execute("SELECT 1 FROM users WHERE email='failed@example.test'").fetchone())
 finally:srv.should_exit=True;th.join(5);sock.close()
 sock,origin,srv,th=boot(mail)
 try:
  g=Client(origin);a=Client(origin);b=Client(origin);o=Client(origin);staff=Client(origin)
  def post(client,p,d):return client.call('/identity/'+p,'POST',d)
  def req(e,p='register',client=g):return post(client,p+'/request',{'email':e})
  def confirm(e,p='register',client=g,**kw):return post(client,p+'/confirm',{'email':e,'code':code(e,p),'password':pw,'display_name':'<b>Nome literal</b>',**kw})
  e='new@example.test';check('Cadastro exige origem correta',g.call('/identity/register/request','POST',{'email':e},headers={'Origin':'https://evil.example'})[0]==403)
  check('E-mail inválido bloqueado',req('x\n@bad.test')[0]==422)
  with cf.ThreadPoolExecutor(max_workers=4) as ex:rr=list(ex.map(lambda _:req(e,client=Client(origin)),range(4)))
  check('Quatro pedidos simultâneos emitem um código',all(r[0]==200 for r in rr) and len(captured[e,'register'])==1)
  with st.conn() as c:check('Sem usuário antes da prova; token apenas hash',not c.execute('SELECT 1 FROM users WHERE email=?',(e,)).fetchone() and c.execute('SELECT token_hash FROM identity_tokens WHERE email=?',(e,)).fetchone()[0]==identity.digest(code(e,'register')))
  check('Código não aparece na resposta HTTP',code(e,'register') not in json.dumps(rr))
  check('Login antes da prova negado',a.login('new',pw)[0]==401)
  check('Senha curta negada',confirm(e,password='123')[0]==422)
  check('Código não serve para outro endereço',post(g,'register/confirm',{'email':'wrong@example.test','code':code(e,'register'),'password':pw,'display_name':'Nome'})[0]==422)
  check('Código de cadastro não serve para reset',post(g,'reset/confirm',{'email':e,'code':code(e,'register'),'password':pw})[0]==422)
  with cf.ThreadPoolExecutor(max_workers=2) as ex:rr=list(ex.map(lambda _:confirm(e,client=Client(origin)),range(2)))
  check('Consumo concorrente único',sorted(r[0] for r in rr)==[200,422]);check('Reuso do código negado',confirm(e)[0]==422)
  check('Conta verificada entra com senha escolhida',a.login('new',pw)[0]==200 and a.get('/identity/profile')['email_verified'])
  check('Cadastro não permite escolha de função',a.get('/identity/profile')['role']=='member')
  check('Segunda sessão independente',b.login('new',pw)[0]==200)
  check('Perfil privado, sem código e sem senha',a.get('/identity/profile')['display_name']=='<b>Nome literal</b>' and 'password' not in a.get('/identity/profile'))
  check('Terceira conta independente',o.login('other',pw)[0]==200 and o.get('/identity/profile')['email']=='other@example.test')
  check('CSRF de outra conta bloqueado',a.call('/identity/profile','PUT',{'display_name':'Xpto','city':'','revision':1},headers={'X-Widget-CSRF':o.csrf})[0]==403)
  def edit(client,name):return client.call('/identity/profile','PUT',{'display_name':name,'city':'Palmas','revision':1})
  with cf.ThreadPoolExecutor(max_workers=2) as ex:rr=list(ex.map(lambda x:edit(*x),[(a,'Nome A'),(b,'Nome B')]))
  check('Edição concorrente perfil CAS',sorted(r[0] for r in rr)==[200,409]);check('Perfil persiste',a.get('/identity/profile')['revision']==2)
  items=a.get('/identity/sessions')['items'];check('Sessões listadas sem token de autenticação',len(items)==2 and sum(x['current'] for x in items)==1 and all(len(x['id'])==64 for x in items))
  sid=next(x['id'] for x in items if not x['current']);check('Outra conta não revoga sessão',o.call('/identity/sessions/'+sid,'DELETE',{})[0]==404)
  check('Revogação seletiva',a.call('/identity/sessions/'+sid,'DELETE',{})[0]==200 and b.call('/identity/profile')[0]==401 and a.call('/identity/profile')[0]==200)
  check('Conta existente não recebe código de cadastro',req(e)[0]==200 and len(captured[e,'register'])==1)
  check('Reset inexistente tem resposta genérica',req('unknown@example.test','reset')[1]==req(e,'reset')[1] and ('unknown@example.test','reset') not in captured)
  check('Staff não recebe reset público',req('staff@example.test','reset')[0]==200 and ('staff@example.test','reset') not in captured)
  # Another existing member can prove mail with authenticated CSRF.
  legacyc=Client(origin);check('Conta legado não verificada conserva acesso',legacyc.login('legacy',pw)[0]==200 and not legacyc.get('/identity/profile')['email_verified']);check('Verificação exige sessão',post(g,'verify/request',{})[0]==401);check('Verificação exige CSRF',legacyc.call('/identity/verify/request','POST',{},headers={'X-Widget-CSRF':o.csrf})[0]==403)
  check('Pedido de verificação legado',post(legacyc,'verify/request',{})[0]==200)
  check('Verificação ligada à própria sessão',post(o,'verify/confirm',{'code':code('legacy@example.test','verify')})[0]==422)
  check('Prova de posse legado',post(legacyc,'verify/confirm',{'code':code('legacy@example.test','verify')})[0]==200 and legacyc.get('/identity/profile')['email_verified'])
  check('Nova sessão antes de reset',b.login('new',pw)[0]==200)
  # Clear rate window only for distinct reset test; fixed-window throttle tested separately below.
  with st.conn() as c:c.execute('DELETE FROM identity_limits WHERE key LIKE ?',('consume:email:'+identity.digest(e),))
  with cf.ThreadPoolExecutor(max_workers=2) as ex:rr=list(ex.map(lambda _:confirm(e,'reset',Client(origin),password=newpw),range(2)))
  check('Reset concorrente único',sorted(r[0] for r in rr)==[200,422]);check('Reset revoga todas as sessões',a.call('/identity/profile')[0]==401 and b.call('/identity/profile')[0]==401);check('Senha anterior inválida',a.login('new',pw)[0]==401);check('Senha nova válida',a.login('new',newpw)[0]==200)
  check('Revogação geral',a.call('/identity/sessions/revoke-all','POST',{})[0]==200 and a.call('/identity/profile')[0]==401)
  exp='expired@example.test';check('Pedido código expiração',req(exp)[0]==200)
  with st.conn() as c:c.execute('UPDATE identity_tokens SET expires=0 WHERE email=?',(exp,))
  check('Código expirado negado',confirm(exp)[0]==422)
  check('Pedido reset antes de elevação de função',req('other@example.test','reset')[0]==200);st.set_role('other@example.test','reviewer');st.set_role('other@example.test','member');check('Mudança de função invalida tokens e sessão',confirm('other@example.test','reset')[0]==422 and o.call('/identity/profile')[0]==401)
  r=[post(g,'register/confirm',{'email':'brute@example.test','code':'x'*43,'password':pw,'display_name':'Nome'})[0] for _ in range(7)];check('Limite de tentativas persiste após falhas',r==[422]*6+[429])
  check('Sem exposição em catálogo',e not in json.dumps(g.get('/snapshot')))
  cp=backup(db,Path(temp)/'copy.db');withdb=sqlite3.connect(cp);check('Backup v10 íntegro',withdb.execute('PRAGMA user_version').fetchone()[0]==10 and not withdb.execute('PRAGMA foreign_key_check').fetchone());withdb.close()
  # Real Chromium UI, using same HTTP bridge fallback as previous release.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));bc=Client(origin);mode='nativo'
   try:
    response=page.goto(origin,timeout=4000);assert response and response.ok
   except Exception as ex:
    print('BLOCKED: navegador nativo:',str(ex)[:180],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");page.locator('#account').click();page.get_by_role('button',name='Criar conta',exact=True).click();page.locator('#a7IssueEmail').fill('ui-a7@example.test');page.get_by_role('button',name='Solicitar código').click();page.wait_for_function("document.querySelector('#a7Panel [data-bridge-error]')?.textContent.includes('elegível')");page.screenshot(path=str(BASE/'a7-register-mobile.png'));page.locator('#a7Code').fill(code('ui-a7@example.test','register'));page.locator('#a7Name').fill('<b>Perfil</b>');page.locator('#a7Password').fill(pw);page.get_by_role('button',name='Criar minha conta').click();page.locator('#alphaEmail').wait_for();check('UI cadastro com prova via HTTP',True);page.locator('#alphaEmail').fill('ui-a7@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')");page.locator('#account').click();page.get_by_role('button',name='VYNT Identity',exact=True).click();page.locator('#a7ProfileName').wait_for();check('UI perfil literal e verificado',page.locator('.a7-hero h2').text_content()=='<b>Perfil</b>' and page.locator('.a7-hero b').count()==0 and 'E-mail verificado' in page.locator('.a7-hero').text_content());page.locator('#a7ProfileName').fill('Perfil de teste');page.locator('#a7ProfileCity').fill('Palmas');page.get_by_role('button',name='Salvar perfil').click();page.wait_for_function("document.querySelector('.a7-hero h2')?.textContent==='Perfil de teste'");check('UI edição persistente',page.locator('#a7ProfileCity').input_value()=='Palmas');page.screenshot(path=str(BASE/'a7-profile-mobile.png'))
   for width in (320,375,390,768,1280):
    page.set_viewport_size({'width':width,'height':844});assert page.locator('#modal').evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),width
   page.screenshot(path=str(BASE/'a7-profile-desktop.png'));check('UI cinco larguras sem overflow',True);page.get_by_role('button',name='Encerrar todas as sessões').click();page.get_by_role('button',name='Confirmar encerramento').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");check('UI revogação geral e retorno visitante',not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
