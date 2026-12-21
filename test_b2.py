"""B2: local real TLS, MFA proof, concurrent replay, migration, restore and search parity."""
import os, base64, concurrent.futures as cf, http.client, json, sqlite3, ssl, socket, subprocess, tempfile, threading, time, urllib.parse
from pathlib import Path
import uvicorn
from cryptography.fernet import Fernet
from server import Store, Fault, normalize, digest
from infrastructure import OperationalApp, snapshot, restore, checksum
from hardening import domain_issues
import admin_mfa as mfa
COUNT=0
BASE=Path(__file__).resolve().parent

def check(name,ok):
 global COUNT
 assert ok,name
 COUNT+=1;print('PASS',name,flush=True)

def rejected(fn,error):
 try:fn()
 except error:return True
 return False

# RFC 6238 Appendix B SHA1 vector (8 digits) and 6-digit check.
seed=b'12345678901234567890'
check('RFC 6238 SHA-1: seis vetores de referência',all(mfa.totp(seed,t//30,8)==v for t,v in [(59,'94287082'),(1111111109,'07081804'),(1111111111,'14050471'),(1234567890,'89005924'),(2000000000,'69279037'),(20000000000,'65353130')]))
check('Janela de tolerância ±1 e formato estrito',mfa.candidate(seed,mfa.totp(seed,1),now=60)==1 and mfa.candidate(seed,mfa.totp(seed,4),now=60) is None and mfa.candidate(seed,'12345',now=60) is None)
check('Reutilização e contador antigo recusados',mfa.candidate(seed,mfa.totp(seed,2),now=60,last=2) is None)
with tempfile.TemporaryDirectory() as td:
 root=Path(td);db=root/'live.db';key=Fernet.generate_key();pw='synthetic-admin-password-2026!';s=Store(db)
 for name in ('moderator','reviewer','member','other'):s.add_user(name+'@example.test',pw)
 s.set_role('moderator@example.test','moderator');s.set_role('reviewer@example.test','reviewer')
 legacy=s.login({'email':'moderator@example.test','password':pw},'legacy',None)
 member_legacy=s.login({'email':'member@example.test','password':pw},'legacy',None)
 with s.conn() as c:
  c.execute('DROP TRIGGER catalog_search_invalidate');c.execute('DROP TABLE catalog_search')
  for table in ('admin_mfa_sessions','admin_mfa_events','admin_mfa'):c.execute('DROP TABLE '+table)
  for idx in ('catalog_status_category_price','catalog_status_category_id'):c.execute('DROP INDEX '+idx)
  c.execute('PRAGMA user_version=9')
 s=Store(db,mfa_key=key,require_mfa=True)
 with s.conn() as c:
  check('Migração v9→v10 preserva membros e bloqueia sessão administrativa legada',c.execute('PRAGMA user_version').fetchone()[0]==10 and s.session(c,legacy) is None and s.session(c,member_legacy) is not None)
 check('Modo MFA obrigatório falha sem chave',rejected(lambda:Store(db,require_mfa=True),ValueError))
 check('Membro não pode receber fator administrativo',rejected(lambda:mfa.enroll(s,'member@example.test',key,seed,mfa.totp(seed,5),now=150),ValueError))
 check('Código de confirmação incorreto não cria fator',rejected(lambda:mfa.enroll(s,'moderator@example.test',key,seed,'invalid'),ValueError))
 # Different fixed synthetic seed for reviewer, previous time window for enrollment (no wall-clock wait).
 seeds={'moderator':seed,'reviewer':b'abcdefghijklmnopqrst'};previous=int(time.time())//30-2
 for name,sec in seeds.items():mfa.enroll(s,name+'@example.test',key,sec,mfa.totp(sec,previous),now=previous*30)
 with s.conn() as c:
  entries=c.execute('SELECT user_id,secret,last_counter FROM admin_mfa ORDER BY user_id').fetchall()
  check('Segredos cifrados, contador de cadastro e histórico sem segredo',len(entries)==2 and all(row[1]!=seeds[name] and base64.b32encode(seeds[name]) not in row[1] and row[2]==previous for row,name in zip(entries,seeds)) and c.execute('SELECT count(*) FROM admin_mfa_events').fetchone()[0]==2)
  check('Cadastro revoga todas as sessões administrativas antigas',not c.execute('SELECT 1 FROM sessions WHERE token=?',(digest(legacy),)).fetchone())
  check('Fator cifrado não pode ser transferido para outro usuário',rejected(lambda:mfa.decrypt(key,entries[1][0],entries[0][1]),ValueError))
 check('Chave errada bloqueia inicialização do modo obrigatório',rejected(lambda:Store(db,mfa_key=Fernet.generate_key(),require_mfa=True),ValueError))
 # Search parity across languages, accents, case and substrings of the concatenated fields.
 rows=[('Café Açúcar','Eletrônicos','São Luís'),('CAFE ACUCAR','Casa','Palmas'),('CAFÉ\u0301','Moda','Belém'),('Notebook','Eletrônicos','Palmas'),('ΑΒΣ','Casa','Tóquio'),('Straße','Outros','İstanbul'),('Água','Veículos','Goiânia')]
 with s.conn() as c:
  c.executemany("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(3,?,1000,?,?,'Novo')",[(title,city,cat) for title,cat,city in rows]);c.execute('BEGIN') if not c.in_transaction else None
  all_items=[dict(r) for r in c.execute('SELECT id,title,category,city FROM listings')]
  terms=['cafe','ACUCAR','eletronicos','sao luis','notebook eletronicos','casa palmas','αβς','straße','istanbul','agua','goiania','é','ausente']
  for q in terms:
   expected={r['id'] for r in all_items if normalize(q) in normalize(r['title']+' '+r['category']+' '+r['city'])};observed={r['id'] for r in s.catalog(c,None,{'q':q})['listings']}
   assert observed==expected,(q,observed,expected)
  check('Busca otimizada mantém semântica anterior em 13 consultas multilíngues',True)
  for r in all_items:s.refresh_search(c,r['id'])
  for q in terms:
   expected={r['id'] for r in all_items if normalize(q) in normalize(r['title']+' '+r['category']+' '+r['city'])};observed={r['id'] for r in s.catalog(c,None,{'q':q})['listings']};assert observed==expected,(q,observed,expected)
  check('Cache de busca mantém a mesma semântica multilíngue',True)
  first=all_items[0]['id'];c.execute("UPDATE listings SET title='Novo título exclusivo',city='Recife',category='Casa' WHERE id=?",(first,))
  check('Atualização SQL invalida cache; busca usa os dados novos sem texto antigo',not c.execute('SELECT 1 FROM catalog_search WHERE listing_id=?',(first,)).fetchone() and first not in {x['id'] for x in s.catalog(c,None,{'q':'açúcar'})['listings']} and first in {x['id'] for x in s.catalog(c,None,{'q':'titulo exclusivo'})['listings']})
  s.refresh_search(c,first);check('Atualização explícita reconstitui texto normalizado',c.execute('SELECT search_text FROM catalog_search WHERE listing_id=?',(first,)).fetchone()[0]=='novo titulo exclusivo casa recife')
  indexes={r[1] for r in c.execute('PRAGMA index_list(listings)')};check('Índices de categoria/ordenação migrados',{'catalog_status_category_price','catalog_status_category_id'}<=indexes)
 # Use real Uvicorn TLS, each HTTP client has independent cookie and csrf.
 cert=root/'crt';pk=root/'key';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(pk),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
 ctx=ssl.create_default_context(cafile=str(cert));sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);port=sock.getsockname()[1];origin=f'https://127.0.0.1:{port}'
 app=OperationalApp(db,origin,mfa_key=key,require_mfa=True);srv=uvicorn.Server(uvicorn.Config(app,ssl_certfile=str(cert),ssl_keyfile=str(pk),proxy_headers=False,lifespan='off',access_log=False,log_level='error'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 class Client:
  def __init__(self):self.cookie='';self.csrf=''
  def call(self,path,method='GET',data=None,cookie=None):
   conn=http.client.HTTPSConnection('127.0.0.1',port,context=ctx,timeout=10)
   try:
    headers={'Origin':origin,'Content-Type':'application/json','X-Widget-CSRF':self.csrf,'Cookie':self.cookie if cookie is None else cookie};conn.request(method,'/widget-api/v1'+path,body=json.dumps(data) if data is not None else None,headers=headers);r=conn.getresponse();body=json.loads(r.read());h=r.getheader('Set-Cookie')
    if h:self.cookie=h.split(';',1)[0]
    return r.status,body,h
   finally:conn.close()
  def login(self,name,otp=None,pwd=pw):
   d={'email':name+'@example.test','password':pwd};d.update({'otp':otp} if otp is not None else {});r=self.call('/login','POST',d)
   if r[0]==200:self.csrf=self.call('/snapshot')[1]['csrf']
   return r
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  guest=Client();member=Client();check('Visitante não acessa fila administrativa',guest.call('/shield/panel?scope=queue')[0]==401)
  check('Senha sozinha não cria sessão de administrador',guest.login('moderator')[0]==401 and not guest.cookie)
  check('Código malformado rejeitado sem sessão',guest.login('moderator','12345')[0]==401 and not guest.cookie)
  check('Membro entra sem MFA e não acessa fila Shield',member.login('member')[0]==200 and member.call('/shield/panel?scope=queue')[0]==403)
  check('Senha errada não consome o TOTP correto',guest.login('moderator',mfa.totp(seed,int(time.time())//30),'incorrect-password')[0]==401)
  c1,c2=Client(),Client();code=mfa.totp(seed,int(time.time())//30)
  with cf.ThreadPoolExecutor(max_workers=2) as ex:res=list(ex.map(lambda cli:cli.login('moderator',code),[c1,c2]))
  check('Duas autenticações TLS com mesmo TOTP: apenas uma sessão',sorted(r[0] for r in res)==[200,401]);winner=c1 if res[0][0]==200 else c2;accepted=next(r for r in res if r[0]==200)
  check('Cookie seguro HttpOnly SameSite Strict emitido após MFA',all(x in accepted[2].lower() for x in ('secure','httponly','samesite=strict')))
  check('Sessão com MFA acessa a fila real do Shield',winner.call('/shield/panel?scope=queue')[0]==200)
  check('Reenvio do TOTP já utilizado não cria sessão',Client().login('moderator',code)[0]==401)
  check('Recuperação pública sem transporte de e-mail retorna indisponibilidade',Client().call('/identity/reset/request','POST',{'email':'moderator@example.test'})[0]==503) # transport not configured
  rev=Client();check('Segundo administrador com fator próprio acessa Shield',rev.login('reviewer',mfa.totp(seeds['reviewer'],int(time.time())//30))[0]==200 and rev.call('/shield/panel?scope=queue')[0]==200)
  with s.conn() as c:
   check('Provas MFA persistem apenas vinculadas a sessões existentes',c.execute('SELECT count(*) FROM admin_mfa_sessions').fetchone()[0]==2 and not c.execute('PRAGMA foreign_key_check').fetchone())
  # Rotation and privilege changes invalidate existing sessions, including proof rows.
  fresh_seed=b'ZYXWVUTSRQPONMLKJIHG';prior=int(time.time())//30-2;mfa.enroll(s,'moderator@example.test',key,fresh_seed,mfa.totp(fresh_seed,prior),now=prior*30)
  check('Rotação offline revoga a sessão anterior',winner.call('/shield/panel?scope=queue')[0]==401)
  with s.conn() as c:check('Rotação remove prova antiga e registra evento',c.execute('SELECT count(*) FROM admin_mfa_sessions').fetchone()[0]==1 and c.execute("SELECT count(*) FROM admin_mfa_events WHERE action='replace'").fetchone()[0]==1)
  # Exercise the actual login field and fetch payload in Chromium. No real authenticator or external network.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844},ignore_https_errors=True);mode='native';ui=Client();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   try:page.goto(origin,timeout=4000);page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')",timeout=4000)
   except Exception as exc:
    print('BLOCKED native browser',str(exc)[:180],flush=True);mode='bridge';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=ui.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'));return {'status':status,'body':body}
    page.expose_binding('b2Transport',transport)
    stub="""<script>const b2store=new Map([['vynt-widget-theme','dark']]);Object.defineProperty(window,'localStorage',{value:{getItem:k=>b2store.get(k)||null,setItem:(k,v)=>b2store.set(k,String(v)),removeItem:k=>b2store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.b2Transport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1));page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   page.locator('#account').click();otp=page.locator('#alphaOTP');check('Chromium: campo OTP rotulado e autocomplete one-time-code',otp.is_visible() and otp.get_attribute('autocomplete')=='one-time-code' and page.locator('label[for=alphaOTP]').count()==1)
   page.screenshot(path=str(BASE/'b2-mfa-mobile.png'));page.locator('#alphaEmail').fill('moderator@example.test');page.locator('#alphaPassword').fill(pw);otp.fill(mfa.totp(fresh_seed,int(time.time())//30));page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')")
   check('Chromium: login MFA integrado ao servidor',not errors)
   if mode=='bridge':ui.csrf=ui.call('/snapshot')[1]['csrf'];assert ui.call('/logout','POST',{})[0]==200
   else:
    # Native path if available; obtain CSRF via browser and revoke the actual session.
    assert page.evaluate("async()=>{const s=await (await fetch('/widget-api/v1/snapshot')).json();return (await fetch('/widget-api/v1/logout',{method:'POST',headers:{'Content-Type':'application/json','X-Widget-CSRF':s.csrf},body:'{}'})).ok}")
   browser.close();print('UI',mode,flush=True)
  # Audit log rejects common mutations; trusted DB administrators remain out of threat model.
  with s.conn() as c:
   check('Auditoria MFA rejeita UPDATE e DELETE',rejected(lambda:c.execute("UPDATE admin_mfa_events SET action='demote'"),sqlite3.IntegrityError) and rejected(lambda:c.execute('DELETE FROM admin_mfa_events'),sqlite3.IntegrityError))
  # Reset path after restore requires operator to re-enroll, no stale admin session or OTP.
  snap=snapshot(db,root/'backups');dest=restore(snap,root/'restored.db',checksum(snap));rs=Store(dest,mfa_key=key,require_mfa=True)
  with rs.conn() as c:
   check('Restauração revoga sessões, fatores e provas administrativas',not c.execute('SELECT 1 FROM sessions').fetchone() and not c.execute('SELECT 1 FROM admin_mfa').fetchone() and not c.execute('SELECT 1 FROM admin_mfa_sessions').fetchone() and c.execute("SELECT count(*) FROM admin_mfa_events WHERE action='restore_reset'").fetchone()[0]==2 and not domain_issues(c))
  from backup_db import backup
  with rs.conn() as c:
   c.execute("UPDATE catalog_search SET search_text='stale synthetic' WHERE listing_id=(SELECT min(listing_id) FROM catalog_search)")
   check('Auditoria detecta texto de busca adulterado', 'catalog_search_mismatch' in domain_issues(c))
  check('Backup rejeita índice de busca derivado adulterado',rejected(lambda:backup(dest,root/'invalid-search.db'),ValueError) and not (root/'invalid-search.db').exists())
  check('Restauração não permite login administrativo sem novo enrolamento',rejected(lambda:rs.login({'email':'reviewer@example.test','password':pw,'otp':mfa.totp(seeds['reviewer'],int(time.time())//30)},'restored',None),Fault))
  s.set_role('reviewer@example.test','member');check('Remoção do cargo revoga sessão e elimina fator',rev.call('/shield/panel?scope=queue')[0]==401)
  with s.conn() as c:check('Despromoção registrada e sem prova remanescente',not c.execute('SELECT 1 FROM admin_mfa WHERE user_id=2').fetchone() and not c.execute('SELECT 1 FROM admin_mfa_sessions').fetchone() and c.execute("SELECT count(*) FROM admin_mfa_events WHERE action='demote'").fetchone()[0]==1)
  s.set_role('other@example.test','reviewer');check('Promoção sem fator é bloqueada no modo obrigatório',Client().login('other')[0]==401)
 finally:srv.should_exit=True;th.join(10)
print('TOTAL',COUNT,flush=True)
