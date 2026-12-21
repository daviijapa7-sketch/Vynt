from hardening import reserve_attempt
"""Identity v7: proof-of-email before registration; token digests only; opt-in SMTP."""
import hashlib, secrets, re, time, smtplib, ssl, os, logging, queue, threading
from email.message import EmailMessage
SCHEMA='''CREATE TABLE identity_profiles(user_id INTEGER PRIMARY KEY REFERENCES users(id),display_name TEXT NOT NULL DEFAULT '',city TEXT NOT NULL DEFAULT '',verified_at INTEGER,revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE identity_tokens(email TEXT NOT NULL,purpose TEXT NOT NULL CHECK(purpose IN ('register','reset','verify')),token_hash TEXT NOT NULL UNIQUE,expires INTEGER NOT NULL,issued INTEGER NOT NULL,user_id INTEGER REFERENCES users(id),PRIMARY KEY(email,purpose));
CREATE TABLE identity_limits(key TEXT PRIMARY KEY,window INTEGER NOT NULL,count INTEGER NOT NULL);
ALTER TABLE sessions ADD COLUMN created INTEGER NOT NULL DEFAULT 0;
CREATE INDEX identity_session_user ON sessions(user_id,expires);'''
REQUIRED={'identity_profiles','identity_tokens','identity_limits','identity_session_user'}
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def now():return int(time.time())
def configure_mailer():
 host=os.getenv('VYNT_SMTP_HOST')
 if not host:return None
 port=int(os.getenv('VYNT_SMTP_PORT','465'));sender=os.environ['VYNT_SMTP_FROM'];user=os.environ['VYNT_SMTP_USER'];password=os.environ['VYNT_SMTP_PASSWORD']
 if not 1<=port<=65535 or not sender or not user or not password:raise ValueError('SMTP incompleto')
 def send(email,purpose,code):
  msg=EmailMessage();msg['From']=sender;msg['To']=email;msg['Subject']='VYNT — código de segurança';msg.set_content('Finalidade: '+{'register':'cadastro','reset':'recuperação de senha','verify':'verificação de e-mail'}[purpose]+'\nCódigo válido por 15 minutos:\n'+code+'\nSe não solicitou, ignore. Não compartilhe o código.')
  with smtplib.SMTP_SSL(host,port,context=ssl.create_default_context(),timeout=5) as smtp:
   smtp.login(user,password);smtp.send_message(msg)
 # Only the configured SMTP adapter uses this bounded in-memory transport queue.
 # Avoid exposing a synchronous SMTP timing oracle to the request handler.
 pending=queue.Queue(maxsize=32)
 def worker():
  while True:
   email,purpose,code,deadline=pending.get()
   try:
    if now()<deadline:send(email,purpose,code)
   except Exception:logging.getLogger('vynt.identity').warning('Falha SMTP; nenhum segredo registrado')
   finally:pending.task_done()
 threading.Thread(target=worker,daemon=True,name='vynt-mail').start()
 def enqueue(email,purpose,code):
  try:pending.put_nowait((email,purpose,code,now()+900))
  except queue.Full:logging.getLogger('vynt.identity').warning('Fila SMTP cheia; solicitação sem garantia de entrega')
 return enqueue

def strict_email(d,F):
 e=d.get('email')
 if not isinstance(e,str) or len(e)>254 or not re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',e.strip()):raise F(422,'E-mail inválido')
 e=e.strip().lower();local,domain=e.split('@')
 if local.startswith('.') or local.endswith('.') or '..' in local or any(len(x)>63 or x.startswith('-') or x.endswith('-') for x in domain.split('.')):raise F(422,'E-mail inválido')
 return e

def limit(store,ip,email,action,F):
 # Separate committed transaction: invalid tokens still consume attempts.
 w=now()//900
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM identity_limits WHERE window<?',(w-1,))
  allowed=reserve_attempt(c,'identity_limits',[(action+':ip:'+digest(ip),40),(action+':email:'+digest(email),6)],w)
 if not allowed:raise F(429,'Aguarde antes de tentar novamente')

def name(d,F):
 v=d.get('display_name')
 if not isinstance(v,str) or not 2<=len(v.strip())<=80 or any(ord(x)<32 or 0x7f<=ord(x)<=0x9f or 0xd800<=ord(x)<=0xdfff for x in v):raise F(422,'Nome inválido')
 return v.strip()
def password(d,F):
 p=d.get('password')
 if not isinstance(p,str) or not 12<=len(p)<=128 or any(0xd800<=ord(x)<=0xdfff for x in p):raise F(422,'Senha: 12 a 128 caracteres')
 return p

def issue(store,d,ip,purpose,mailer,F,role,token=None,csrf=''):
 if mailer is None:raise F(503,'Entrega de e-mail não configurada')
 if purpose=='verify':
  with store.conn() as c:
   s=store.session(c,token)
   if not s:raise F(401,'Entre na sua conta')
   import hmac
   if not hmac.compare_digest(csrf.encode(),s['csrf'].encode()):raise F(403,'CSRF inválido')
   e=s['email'];uid=s['user_id']
 else:e=strict_email(d,F);uid=None
 limit(store,ip,e,'issue',F);t=now();code=secrets.token_urlsafe(32);deliver=False
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM identity_tokens WHERE expires<=?',(t,))
  if hasattr(mailer,'enqueue_in_tx'):mailer.check_capacity(c,F)
  u=c.execute('SELECT id,active FROM users WHERE email=?',(e,)).fetchone()
  if purpose=='verify':
   s=store.session(c,token)
   if not s or s['user_id']!=uid:raise F(401,'Entre na sua conta')
  eligible=(purpose=='register' and not u) or (purpose=='reset' and u and u['active'] and role(c,u['id'])=='member') or (purpose=='verify' and u and u['active'] and u['id']==uid)
  prev=c.execute('SELECT issued FROM identity_tokens WHERE email=? AND purpose=?',(e,purpose)).fetchone()
  if eligible and (not prev or prev[0]<=t-60):
   c.execute('DELETE FROM identity_tokens WHERE email=? AND purpose=?',(e,purpose))
   c.execute('INSERT INTO identity_tokens VALUES(?,?,?,?,?,?) ON CONFLICT(email,purpose) DO UPDATE SET token_hash=excluded.token_hash,expires=excluded.expires,issued=excluded.issued,user_id=excluded.user_id',(e,purpose,digest(code),t+900,t,u['id'] if u else None));deliver=True
   if hasattr(mailer,'enqueue_in_tx'):
    mailer.enqueue_in_tx(c,e,purpose,code,digest(code),t+900);deliver=False
 if deliver:
  try:mailer(e,purpose,code)
  except Exception:logging.getLogger('vynt.identity').warning('Falha de transporte de e-mail; nenhum segredo registrado')
 return {'ok':True,'message':'Se a solicitação for elegível, o código será encaminhado.'}

def valid_token(c,e,purpose,code):
 return c.execute('SELECT * FROM identity_tokens WHERE email=? AND purpose=? AND token_hash=? AND expires>?',(e,purpose,digest(code),now())).fetchone()
def consume(store,d,ip,purpose,F,role,PH,SLOTS,token=None,csrf=''):
 if purpose=='verify':
  with store.conn() as c:
   s=store.session(c,token)
   if not s:raise F(401,'Entre na sua conta')
   import hmac
   if not hmac.compare_digest(csrf.encode(),s['csrf'].encode()):raise F(403,'CSRF inválido')
   e=s['email'];uid=s['user_id']
 else:e=strict_email(d,F);uid=None
 limit(store,ip,e,'consume',F);code=d.get('code')
 if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',code):raise F(422,'Código inválido ou expirado')
 with store.conn() as c:
  if not valid_token(c,e,purpose,code):raise F(422,'Código inválido ou expirado')
 hashed=None;display=None
 if purpose!='verify':
  p=password(d,F)
  if purpose=='register':display=name(d,F)
  if not SLOTS.acquire(blocking=False):raise F(503,'Serviço ocupado')
  try:hashed=PH.hash(p)
  finally:SLOTS.release()
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');r=valid_token(c,e,purpose,code)
  if not r:raise F(422,'Código inválido ou expirado')
  u=c.execute('SELECT id,active FROM users WHERE email=?',(e,)).fetchone()
  if purpose=='register':
   if u:raise F(422,'Código inválido ou expirado')
   uid=c.execute('INSERT INTO users(email,password) VALUES(?,?)',(e,hashed)).lastrowid
   c.execute('INSERT INTO identity_profiles(user_id,display_name,verified_at) VALUES(?,?,?)',(uid,display,now()))
  elif purpose=='reset':
   if not u or not u['active'] or u['id']!=r['user_id'] or role(c,u['id'])!='member':raise F(422,'Código inválido ou expirado')
   uid=u['id'];c.execute('UPDATE users SET password=? WHERE id=?',(hashed,uid));c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
   c.execute('INSERT INTO identity_profiles(user_id,verified_at) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET verified_at=excluded.verified_at,revision=revision+1',(uid,now()))
  else:
   s=store.session(c,token)
   if not s or s['user_id']!=uid or r['user_id']!=uid:raise F(422,'Código inválido ou expirado')
   c.execute('INSERT INTO identity_profiles(user_id,verified_at) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET verified_at=excluded.verified_at,revision=revision+1',(uid,now()))
  c.execute('DELETE FROM identity_tokens WHERE email=?' if purpose!='verify' else 'DELETE FROM identity_tokens WHERE email=? AND purpose=\'verify\'',(e,))
 return {'ok':True}

def profile(c,s):
 r=c.execute('SELECT display_name,city,verified_at,revision FROM identity_profiles WHERE user_id=?',(s['user_id'],)).fetchone()
 return {'email':s['email'],'display_name':r[0] if r else '', 'city':r[1] if r else '', 'email_verified':bool(r and r[2]),'revision':r[3] if r else 0}
def session_id(stored):return digest('identity-session:'+stored)
def read(c,path,s,token,F,role,enabled):
 if path=='/identity/profile':return {**profile(c,s),'role':role(c,s['user_id']),'email_transport_configured':enabled}
 if path=='/identity/sessions':return {'items':[{'id':session_id(r[0]),'created':r[1] or None,'expires':r[2],'current':r[0]==digest(token)} for r in c.execute('SELECT token,created,expires FROM sessions WHERE user_id=? AND expires>? ORDER BY created DESC,token',(s['user_id'],now()))]}
 raise F(404,'Rota inexistente')
def mutate(c,method,path,d,s,token,F):
 uid=s['user_id']
 if method=='PUT' and path=='/identity/profile':
  old=profile(c,s);rev=d.get('revision');city=d.get('city','')
  if type(rev) is not int or rev!=old['revision']:raise F(409,'Perfil alterado; atualize')
  if not isinstance(city,str) or len(city)>100 or any(ord(x)<32 or 0xd800<=ord(x)<=0xdfff for x in city):raise F(422,'Cidade inválida')
  display=name(d,F);c.execute('INSERT INTO identity_profiles(user_id,display_name,city) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name,city=excluded.city,revision=revision+1',(uid,display,city.strip()));return {'ok':True},None
 if method=='POST' and path=='/identity/sessions/revoke-all':
  c.execute('DELETE FROM sessions WHERE user_id=?',(uid,));return {'ok':True},''
 m=re.fullmatch(r'/identity/sessions/([a-f0-9]{64})',path)
 if method=='DELETE' and m:
  for r in c.execute('SELECT token FROM sessions WHERE user_id=?',(uid,)).fetchall():
   if session_id(r[0])==m[1]:
    c.execute('DELETE FROM sessions WHERE token=? AND user_id=?',(r[0],uid));return {'ok':True},'' if r[0]==digest(token) else None
  raise F(404,'Sessão indisponível')
 raise F(404,'Rota inexistente')
