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
with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'alpha.db';st=Store(db);pw='temporary-test-password!';st.add_user('alice@example.test',pw);st.add_user('bob@example.test',pw);st.add_user('other@example.test',pw)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';app=create_app(db,origin);srv=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  a,b,g=[Client(origin) for _ in range(3)]
  check('TCP real / página',g.call('/')[0]==200)
  check('Sem catálogo fictício',g.snap()['listings']==[] and not g.snap()['account']['authenticated'])
  check('Visitante bloqueado',g.call('/radar','POST',{'query':'Notebook','budget_cents':1000},key='visitor-test-key-01')[0]==401)
  check('Senha incorreta',a.login('alice@example.test','wrong')[0]==401)
  r=a.login('alice@example.test',pw);check('Login e cookie HttpOnly SameSite',r[0]==200 and 'HttpOnly' in r[2]['set-cookie'] and 'SameSite=strict' in r[2]['set-cookie'])
  check('Segunda conta independente',b.login('bob@example.test',pw)[0]==200 and b.csrf!=a.csrf)
  check('Origem externa rejeitada',a.call('/radar','POST',{'query':'x','budget_cents':100},key='origin-test-key-01',headers={'Origin':'https://example.org'})[0]==403)
  check('CSRF de outra sessão rejeitado',a.call('/radar','POST',{'query':'x','budget_cents':100},key='csrf-test-key-001',headers={'X-Widget-CSRF':b.csrf})[0]==403)
  check('Host inválido',g.call('/snapshot',headers={'Host':'evil.example'})[0]==400)
  check('JSON duplicado rejeitado',a.call('/radar','POST',raw=b'{"query":"x","query":"y","budget_cents":1}',key='duplicate-key-001')[0]==400)
  check('NaN rejeitado',a.call('/radar','POST',raw=b'{"query":"x","budget_cents":NaN}',key='nan-test-key-0001')[0]==400)
  check('Corpo excessivo bloqueado',a.call('/radar','POST',raw=b'x'*16385,key='large-key-000001')[0]==413)
  check('Centavos inteiros obrigatórios',a.call('/radar','POST',{'query':'x','budget_cents':True},key='bool-test-key-001')[0]==422)
  item={'title':'<img src=x onerror=alert(1)> Produto','price_cents':125025,'city':'Palmas','category':'Eletrônicos','condition':'Usado'}
  status,res,_=a.call('/listings','POST',item,key='listing-create-01');assert status==200;id=res['id'];check('Criação real e centavos preservados',g.snap()['listings'][0]['price_cents']==125025)
  check('Repetição idempotente',a.call('/listings','POST',item,key='listing-create-01')[1]==res and len(g.snap()['listings'])==1)
  check('Chave com outro conteúdo dá conflito',a.call('/listings','POST',{**item,'price_cents':1},key='listing-create-01')[0]==409)
  def concurrent(_):
   c=Client(origin);c.jar.set_cookie(next(iter(a.jar)));c.csrf=a.csrf;return c.call('/radar','POST',{'query':'Privado Alice','budget_cents':100050},key='radar-concurrent-001')[:2]
  with cf.ThreadPoolExecutor(max_workers=6) as ex:rr=list(ex.map(concurrent,range(6)))
  check('Seis criações concorrentes, um único registro',all(x[0]==200 and x[1]==rr[0][1] for x in rr) and len(a.call('/mine')[1]['radar'])==1)
  check('Radar privado',b.call('/mine')[1]['radar']==[] and 'Privado Alice' not in json.dumps(g.snap()))
  check('Proprietário exclusivo',b.call(f'/listings/{id}/status','PUT',{'status':'paused'})[0]==404 and len(g.snap()['listings'])==1)
  check('Favorito persistente e isolado',b.call(f'/favorites/{id}','PUT',{})[0]==200 and b.snap()['favorites']==[id] and a.snap()['favorites']==[])
  check('Favorito PUT idempotente',b.call(f'/favorites/{id}','PUT',{})[0]==200 and b.snap()['favorites']==[id])
  check('Pausa remove anúncio e favorito público',a.call(f'/listings/{id}/status','PUT',{'status':'paused'})[0]==200 and not g.snap()['listings'] and not b.snap()['favorites'])
  check('Republicação pelo dono',a.call(f'/listings/{id}/status','PUT',{'status':'published'})[0]==200 and b.snap()['favorites']==[id])
  c=Client(origin);assert c.login('other@example.test',pw)[0]==200
  ct=b.call('/conversations','POST',{'listing_id':id});assert ct[0]==200;tid=ct[1]['id']
  check('Conversa única comprador/anúncio',b.call('/conversations','POST',{'listing_id':id})[1]==ct[1])
  check('Não conversa com próprio anúncio',a.call('/conversations','POST',{'listing_id':id})[0]==404)
  check('Terceira conta não lê nem envia mensagem',c.call(f'/conversations/{tid}')[0]==404 and c.call(f'/conversations/{tid}/messages','POST',{'body':'invasão'},key='outside-msg-key-01')[0]==404)
  msg={'body':'<img src=x onerror=alert(1)> Olá'};r=b.call(f'/conversations/{tid}/messages','POST',msg,key='message-create-001');assert r[0]==200
  check('Mensagem idempotente e privada',b.call(f'/conversations/{tid}/messages','POST',msg,key='message-create-001')[1]==r[1] and len(a.call(f'/conversations/{tid}')[1]['messages'])==1 and not a.call(f'/conversations/{tid}')[1]['messages'][0]['mine'])
  check('Resposta do vendedor',a.call(f'/conversations/{tid}/messages','POST',{'body':'Disponível'},key='message-reply-0001')[0]==200 and len(b.call(f'/conversations/{tid}')[1]['messages'])==2)
  st.restrict(id,'Restrição de teste');check('Restrição bloqueia mensagem e preserva histórico',b.call(f'/conversations/{tid}/messages','POST',{'body':'teste'},key='message-block-0001')[0]==409 and not b.call(f'/conversations/{tid}')[1]['writable'] and len(b.call(f'/conversations/{tid}')[1]['messages'])==2)
  check('Moderação não contornável pelo dono',a.call(f'/listings/{id}/status','PUT',{'status':'published'})[0]==404 and not g.snap()['listings'])
  check('Favorito novo em anúncio restrito bloqueado',a.call(f'/favorites/{id}','PUT',{})[0]==404)
  check('Remover favorito oculto permitido',b.call(f'/favorites/{id}','DELETE',{})[0]==200)
  old=next(iter(a.jar));check('Logout revoga sessão',a.call('/logout','POST',{})[0]==200 and not a.snap()['account']['authenticated']);a.jar.set_cookie(old);check('Cookie revogado não autentica',not a.snap()['account']['authenticated'])
  check('Senha hash Argon2id e sessão hash',all(x[0].startswith('$argon2id$') and pw not in x[0] for x in sqlite3.connect(db).execute('SELECT password FROM users')) and all(len(x[0])==64 for x in sqlite3.connect(db).execute('SELECT token FROM sessions')))
  with st.conn() as c:c.execute('UPDATE sessions SET expires=0')
  check('Sessão expirada',not b.snap()['account']['authenticated'] and b.call('/mine')[0]==401)
  check('Reabertura do banco preserva dados',Store(db).path==db and sqlite3.connect(db).execute('SELECT count(*) FROM listings').fetchone()[0]==1)
  # Separate account for throttle to avoid affecting browser login.
  for _ in range(8):assert g.call('/login','POST',{'email':'missing@example.test','password':'wrong'})[0]==401
  check('Limite por credencial',g.call('/login','POST',{'email':'missing@example.test','password':'wrong'})[0]==429)
  check('CSP script hash',"script-src 'sha256-" in g.call('/')[2]['content-security-policy'] and 'no-store'==g.call('/snapshot')[2]['cache-control'])
  from backup_db import backup
  restored=backup(db,Path(temp)/'restored.db');check('Backup SQLite consistente e restaurável',Store(restored).path==restored and sqlite3.connect(restored).execute('SELECT count(*) FROM messages').fetchone()[0]==2)
  try:backup(db,restored);raise AssertionError('Sobrescrita permitida')
  except FileExistsError:check('Backup não sobrescreve arquivo',True)
  foreign=Path(temp)/'foreign.db'
  with sqlite3.connect(foreign) as f:f.execute('CREATE TABLE foreign_table(x)');f.execute('PRAGMA user_version=1')
  try:Store(foreign);raise AssertionError('Banco estrangeiro aceito')
  except RuntimeError:check('Banco de outro projeto recusado',True)
  print(count,'verificações HTTP/SQLite/backup aprovadas.',flush=True)
  # Native browser: no bridge. Browser network restrictions are not silently bypassed.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(5000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   mode='nativo';bc=Client(origin)
   try:
    response=page.goto(origin,timeout=5000);assert response and response.ok
   except Exception as e:
    print('BLOCKED: navegador nativo:',str(e)[:200],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(5000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   check('UI visitante',page.locator('.product').count()==0)
   page.locator('#account').click();page.locator('#alphaEmail').fill('alice@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')");check('UI login com sessão HTTP',any(x['httpOnly'] for x in page.context.cookies()) if mode=='nativo' else bool(list(bc.jar)))
   page.locator('.widget [data-view=sell]').click();page.locator('#title').fill('<img src=x onerror=alert(1)> Notebook');page.locator('#value').fill('123.45');page.locator('#bridgeCity').fill('Palmas');page.locator('#sellform button').click();page.wait_for_function("document.querySelectorAll('.product').length===1");check('UI publicação e XSS literal',page.locator('.product h3').inner_text()=='<img src=x onerror=alert(1)> Notebook' and page.locator('.product img').count()==0)
   page.locator('.favorite').click();page.wait_for_function("document.querySelector('.favorite')?.getAttribute('aria-pressed')==='true'");check('UI favorito real',True)
   page.locator('.hero [data-view=radar]').click();page.locator('#want').fill('Cadeira');page.locator('#budget').fill('99.90');page.locator('#radarform button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada') && !document.querySelector('#modal').open")
   page.locator('#account').click();page.wait_for_function("document.querySelector('#alphaMine')?.textContent.includes('Cadeira')");check('UI Radar e painel privado',True);page.get_by_role('button',name='Sair da conta').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')");check('UI logout',not page.context.cookies() if mode=='nativo' else not list(bc.jar))
   page.locator('#account').click();page.locator('#alphaEmail').fill('bob@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   page.locator('.details').click();page.get_by_role('button',name='Conversar com vendedor').click();page.locator('#alphaMessage').fill('Olá! <img src=x onerror=alert(1)>');page.get_by_role('button',name='Enviar mensagem').click();page.wait_for_function("document.querySelector('#alphaThread')?.textContent.includes('Olá!')");check('UI mensagem e HTML literal',page.locator('#alphaThread img').count()==0);page.screenshot(path=str(BASE/'alpha-chat.png'));page.locator('#close').click();page.screenshot(path=str(BASE/'alpha-mobile.png'));check('Sem erros JS',not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
