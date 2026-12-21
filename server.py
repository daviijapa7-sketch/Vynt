"""VYNT Alpha: new independent backend, not recovered Genesis. Closed local pilot."""
import asyncio, base64, os, sqlite3, secrets, hashlib, hmac, time, json, re, argparse, getpass, threading, unicodedata
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.responses import JSONResponse, HTMLResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from hardening import reserve_attempt, singleton_headers
import uvicorn
import media
import trade
import business
import shield
import identity
import privacy
import outbox
import admin_mfa
import anyio
import radar as intelligence
BASE=Path(__file__).resolve().parent
APP_ID=0x56594E54 # VYNT
CATS={'Eletrônicos','Veículos','Casa','Moda','Outros'}; CONDITIONS={'Novo','Seminovo','Usado'}
PH=PasswordHasher(time_cost=2,memory_cost=19456,parallelism=1)
HASH_SLOTS=threading.BoundedSemaphore(4)
DUMMY=PH.hash(secrets.token_hex(32))
SCHEMA='''CREATE TABLE users(id INTEGER PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE sessions(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),csrf TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE listings(id INTEGER PRIMARY KEY,owner INTEGER NOT NULL REFERENCES users(id),title TEXT NOT NULL,price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 1 AND 100000000000),city TEXT NOT NULL,category TEXT NOT NULL,condition TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'published' CHECK(status IN ('published','paused','restricted')));
CREATE TABLE favorites(user_id INTEGER REFERENCES users(id),listing_id INTEGER REFERENCES listings(id),PRIMARY KEY(user_id,listing_id));
CREATE TABLE radar(id INTEGER PRIMARY KEY,owner INTEGER NOT NULL REFERENCES users(id),query TEXT NOT NULL,budget_cents INTEGER NOT NULL CHECK(budget_cents BETWEEN 1 AND 100000000000));
CREATE TABLE conversations(id INTEGER PRIMARY KEY,listing_id INTEGER NOT NULL REFERENCES listings(id),buyer INTEGER NOT NULL REFERENCES users(id),seller INTEGER NOT NULL REFERENCES users(id),UNIQUE(listing_id,buyer),CHECK(buyer!=seller));
CREATE TABLE messages(id INTEGER PRIMARY KEY,conversation_id INTEGER NOT NULL REFERENCES conversations(id),sender INTEGER NOT NULL REFERENCES users(id),body TEXT NOT NULL,created INTEGER NOT NULL);
CREATE INDEX message_thread ON messages(conversation_id,id);
CREATE TABLE operations(user_id INTEGER REFERENCES users(id),key TEXT,route TEXT NOT NULL,payload TEXT NOT NULL,result TEXT NOT NULL,PRIMARY KEY(user_id,key));
CREATE TABLE moderation(id INTEGER PRIMARY KEY,listing_id INTEGER REFERENCES listings(id),reason TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE login_limits(key TEXT PRIMARY KEY,window INTEGER NOT NULL,count INTEGER NOT NULL);'''
MIGRATION_2="""ALTER TABLE listings ADD COLUMN revision INTEGER NOT NULL DEFAULT 1;
CREATE TABLE photos(id INTEGER PRIMARY KEY AUTOINCREMENT,listing_id INTEGER NOT NULL REFERENCES listings(id),jpeg BLOB NOT NULL,thumb BLOB NOT NULL,width INTEGER NOT NULL,height INTEGER NOT NULL,sha TEXT NOT NULL,UNIQUE(listing_id,sha));
CREATE INDEX photo_listing ON photos(listing_id,id);
CREATE INDEX catalog_status_id ON listings(status,id DESC);
CREATE INDEX catalog_status_price ON listings(status,price_cents,id);"""
def normalize(s):
 if s.isascii():return s.lower()
 return ''.join(ch for ch in unicodedata.normalize('NFD',s) if unicodedata.category(ch)!='Mn').lower()
def listing_fields(d):
 cat=textval(d,'category',50);cond=textval(d,'condition',50)
 if cat not in CATS or cond not in CONDITIONS:raise Fault(422,'Categoria ou condição inválida')
 return textval(d,'title',160),cents(d,'price_cents'),textval(d,'city',100),cat,cond
class Fault(Exception):
 def __init__(self,status,msg):self.status=status;self.msg=msg

def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def pairs(items):
 d={}
 for k,v in items:
  if k in d:raise ValueError('duplicate')
  d[k]=v
 return d
def textval(d,k,n):
 v=d.get(k)
 if not isinstance(v,str) or not 1<=len(v.strip())<=n or any(ord(c)<32 or 0xd800<=ord(c)<=0xdfff for c in v):raise Fault(422,'Campo inválido: '+k)
 return v.strip()
def cents(d,k):
 v=d.get(k)
 if type(v) is not int or not 1<=v<=100000000000:raise Fault(422,'Valor inválido')
 return v
def emailval(d):
 e=textval(d,'email',254).lower()
 if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',e):raise Fault(422,'E-mail inválido')
 return e
class Store:
 def __init__(self,path,mailer=None,mfa_key=None,require_mfa=False):
  self.path=path;self.mailer=mailer;self.disabled_password=DUMMY;self.mfa_key=mfa_key;self.require_mfa=require_mfa
  if require_mfa:
   from cryptography.fernet import Fernet
   if not mfa_key:raise ValueError("Chave MFA obrigatória")
   Fernet(mfa_key)
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE')
   v=c.execute('PRAGMA user_version').fetchone()[0];app_id=c.execute('PRAGMA application_id').fetchone()[0]
   if app_id not in (0,APP_ID) or (v!=0 and app_id!=APP_ID):raise RuntimeError('Banco não pertence à Alpha')
   if v==0:
    if c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone():raise RuntimeError('Banco não vazio sem versão; não é banco Alpha.')
    for sql in SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=1')
   elif v not in (1,2,3,4,5,6,7,8,9,10):raise RuntimeError('Versão de banco incompatível')
   if v in (0,1):
    for sql in MIGRATION_2.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA user_version=2')
   if v in (0,1,2):
    for sql in intelligence.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA user_version=3')
   if v in (0,1,2,3):
    for sql in trade.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute(trade.TRIGGER)
    c.execute('PRAGMA user_version=4')
   if v in (0,1,2,3,4):
    for sql in business.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA user_version=5')
   if v in (0,1,2,3,4,5):
    for sql in shield.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    for sql in shield.TRIGGERS:c.execute(sql)
    c.execute('PRAGMA user_version=6')
   if v in (0,1,2,3,4,5,6):
    for sql in identity.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA user_version=7')
   if v in (0,1,2,3,4,5,6,7):
    for sql in privacy.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    for sql in privacy.TRIGGERS:c.execute(sql)
    c.execute('PRAGMA user_version=8')
   if v in (0,1,2,3,4,5,6,7,8):
    for sql in outbox.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    c.execute('PRAGMA user_version=9')
   if v<10:
    for sql in admin_mfa.SCHEMA.split(';'):
     if sql.strip():c.execute(sql)
    for sql in admin_mfa.TRIGGERS:c.execute(sql)
    c.execute('CREATE INDEX catalog_status_category_price ON listings(status,category,price_cents,id DESC)')
    c.execute('CREATE INDEX catalog_status_category_id ON listings(status,category,id DESC)')
    c.execute('CREATE TABLE catalog_search(listing_id INTEGER PRIMARY KEY REFERENCES listings(id) ON DELETE CASCADE,search_text TEXT NOT NULL)')
    c.execute('CREATE TRIGGER catalog_search_invalidate AFTER UPDATE OF title,category,city ON listings BEGIN DELETE FROM catalog_search WHERE listing_id=old.id; END')
    c.execute('PRAGMA user_version=10')
   if not {'catalog_search','catalog_search_invalidate','catalog_status_category_price','catalog_status_category_id'} <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')}:raise RuntimeError('Esquema de busca incompleto')
   if not admin_mfa.REQUIRED <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')}:raise RuntimeError('Esquema MFA incompleto')
   if not outbox.REQUIRED <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')}:raise RuntimeError('Esquema Outbox incompleto')
   if not privacy.REQUIRED <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')}:raise RuntimeError('Esquema Privacy incompleto')
   if not identity.REQUIRED <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')} or 'created' not in {r[1] for r in c.execute('PRAGMA table_info(sessions)')}:raise RuntimeError('Esquema Identity incompleto')
   if not shield.REQUIRED <= {r[0] for r in c.execute('SELECT name FROM sqlite_master')}:raise RuntimeError('Esquema Shield incompleto')
   if not business.REQUIRED <= {r[0] for r in c.execute("SELECT name FROM sqlite_master")}:raise RuntimeError('Esquema Business incompleto')
   if not trade.REQUIRED <= {r[0] for r in c.execute("SELECT name FROM sqlite_master")}:raise RuntimeError('Esquema Trade incompleto')
   if not {'category','active'} <= {r[1] for r in c.execute('PRAGMA table_info(radar)')} or not {'radar_alerts','radar_preferences','radar_limits'} <= {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}:raise RuntimeError('Esquema Radar incompleto')
   if not {'revision'} <= {r[1] for r in c.execute('PRAGMA table_info(listings)')} or not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='photos'").fetchone():raise RuntimeError('Esquema Alpha incompleto')
   c.execute("INSERT INTO catalog_search(listing_id,search_text) SELECT l.id,vynt_norm(l.title||' '||l.category||' '||l.city) FROM listings l WHERE NOT EXISTS(SELECT 1 FROM catalog_search cs WHERE cs.listing_id=l.id)")
  with self.conn() as c:c.execute('PRAGMA journal_mode=WAL')
  if self.require_mfa:admin_mfa.validate_key(self)
 @contextmanager
 def conn(self):
  c=sqlite3.connect(self.path,timeout=5);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.create_function('vynt_norm',1,normalize,deterministic=True);c.create_function('radar_match',2,intelligence.match,deterministic=True)
  try:
   with c:yield c
  finally:c.close()
 def add_user(self,email,password):
  email=emailval({'email':email})
  if not 12<=len(password)<=128:raise ValueError('Senha: 12 a 128 caracteres')
  hashed=PH.hash(password)
  with self.conn() as c:c.execute('INSERT INTO users(email,password) VALUES(?,?)',(email,hashed))
 def set_role(self,email,new):
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE');u=c.execute('SELECT id FROM users WHERE email=?',(emailval({'email':email}),)).fetchone()
   if not u:raise ValueError('Conta inexistente')
   if shield.role(c,u[0])!=new:c.execute('DELETE FROM identity_tokens WHERE user_id=?',(u[0],))
   if new=='member':admin_mfa.remove(c,u[0],'demote')
   shield.assign(c,u[0],new)
 def restrict(self,id,reason):
  reason=textval({'reason':reason},'reason',500)
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE')
   if not c.execute("UPDATE listings SET status='restricted' WHERE id=? AND status!='restricted'",(id,)).rowcount:raise ValueError('Anúncio inexistente ou já restrito')
   c.execute('INSERT INTO moderation(listing_id,reason,created) VALUES(?,?,?)',(id,reason,int(time.time())))
 def session(self,c,token):
  if not token or not re.fullmatch(r'[A-Za-z0-9_-]{43}',token):return None
  hashed=digest(token)
  row=c.execute('SELECT s.user_id,s.csrf,u.email FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND u.active=1',(hashed,int(time.time()))).fetchone()
  if row and shield.role(c,row['user_id'])!='member':
   enrolled=c.execute('SELECT 1 FROM admin_mfa WHERE user_id=?',(row['user_id'],)).fetchone()
   if (self.require_mfa or enrolled) and (not self.mfa_key or not c.execute('SELECT 1 FROM admin_mfa_sessions WHERE token=?',(hashed,)).fetchone()):return None
  return row
 def login(self,d,ip,oldtoken):
  email=emailval(d);pw=d.get('password')
  if not isinstance(pw,str) or not 1<=len(pw)<=128 or any(0xd800<=ord(x)<=0xdfff for x in pw):raise Fault(422,'Credenciais inválidas')
  now=int(time.time());window=now//300
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM login_limits WHERE window<?',(window-1,))
   blocked=not reserve_attempt(c,'login_limits',[('ip:'+ip,30),('email:'+digest(email),8)],window)
   u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone() if not blocked else None
  if blocked:raise Fault(429,'Aguarde antes de tentar novamente')
  if not HASH_SLOTS.acquire(blocking=False):raise Fault(503,'Serviço ocupado')
  try:
   try:valid=PH.verify(u['password'] if u else DUMMY,pw)
   except VerificationError:valid=False
  finally:HASH_SLOTS.release()
  if not valid or not u or not u['active']:raise Fault(401,'Credenciais inválidas')
  raw=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE');fresh=c.execute('SELECT password,active FROM users WHERE id=?',(u['id'],)).fetchone()
   if not fresh or not fresh['active'] or fresh['password']!=u['password']:raise Fault(401,'Credenciais inválidas')
   verified=admin_mfa.verify_login(c,u['id'],self.mfa_key,d.get('otp'),self.require_mfa,Fault) if shield.role(c,u['id'])!='member' else False
   c.execute('DELETE FROM sessions WHERE expires<=?',(now,))
   if oldtoken:c.execute('DELETE FROM sessions WHERE token=?',(digest(oldtoken),))
   c.execute('DELETE FROM sessions WHERE user_id=? AND token IN (SELECT token FROM sessions WHERE user_id=? ORDER BY created DESC,token LIMIT -1 OFFSET 19)',(u['id'],u['id']))
   c.execute('INSERT INTO sessions(token,user_id,csrf,expires,created) VALUES(?,?,?,?,?)',(digest(raw),u['id'],csrf,now+43200,now))
   if verified:c.execute('INSERT INTO admin_mfa_sessions VALUES(?)',(digest(raw),))
  return raw
 def photo_write_auth(self,c,id,token,csrf):
  sess=self.session(c,token)
  if not sess:raise Fault(401,'Entre na sua conta')
  if not hmac.compare_digest(csrf.encode(),sess['csrf'].encode()):raise Fault(403,'CSRF inválido')
  l=c.execute("SELECT id FROM listings WHERE id=? AND owner=? AND status!='restricted'",(id,sess['user_id'])).fetchone()
  if not l:raise Fault(404,'Anúncio indisponível')
  if trade.has_reservation(c,id):raise Fault(409,'Galeria protegida durante reserva')
  return sess['user_id']
 def prepare_photo(self,id,token,csrf):
  with self.conn() as c:self.photo_write_auth(c,id,token,csrf)
 def upload(self,id,d,token,csrf):
  self.prepare_photo(id,token,csrf)
  try:large,thumb,w,h,sha=media.process(d.get('image'))
  except media.MediaError as e:raise Fault(422,str(e)) from None
  except media.MediaBusy as e:raise Fault(503,str(e)) from None
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE');uid=self.photo_write_auth(c,id,token,csrf)
   existing=c.execute('SELECT id FROM photos WHERE listing_id=? AND sha=?',(id,sha)).fetchone()
   if existing:return {'ok':True,'id':existing[0]}
   if c.execute('SELECT count(*) FROM photos WHERE listing_id=?',(id,)).fetchone()[0]>=media.MAX_PHOTOS:raise Fault(409,'Limite de cinco fotos')
   used=c.execute('SELECT coalesce(sum(length(p.jpeg)+length(p.thumb)),0) FROM photos p JOIN listings l ON l.id=p.listing_id WHERE l.owner=?',(uid,)).fetchone()[0]
   if used+len(large)+len(thumb)>media.MAX_ACCOUNT_BYTES:raise Fault(409,'Limite de armazenamento')
   cur=c.execute('INSERT INTO photos(listing_id,jpeg,thumb,width,height,sha) VALUES(?,?,?,?,?,?)',(id,large,thumb,w,h,sha));return {'ok':True,'id':cur.lastrowid}
 def photo_bytes(self,id,variant,token):
  with self.conn() as c:
   c.execute('BEGIN');sess=self.session(c,token);uid=sess['user_id'] if sess else None
   col='thumb' if variant=='thumb' else 'jpeg'
   row=c.execute(f"SELECT p.{col} FROM photos p JOIN listings l ON l.id=p.listing_id JOIN users u ON u.id=l.owner WHERE p.id=? AND ((l.status='published' AND u.active=1) OR l.owner=?)",(id,uid)).fetchone()
   if not row:raise Fault(404,'Foto indisponível')
   return row[0]
 def photo_ids(self,c,id):return [r[0] for r in c.execute('SELECT id FROM photos WHERE listing_id=? ORDER BY id',(id,))]
 def refresh_search(self,c,id):
  c.execute("INSERT INTO catalog_search(listing_id,search_text) SELECT id,vynt_norm(title||' '||category||' '||city) FROM listings WHERE id=? ON CONFLICT(listing_id) DO UPDATE SET search_text=excluded.search_text",(id,))
 def catalog(self,c,s,params):
  uid=s['user_id'] if s else None
  allowed={'q','category','max_cents','sort','view','page','limit'}
  if set(params)-allowed:raise Fault(422,'Filtro inválido')
  def integer(key,default,lo,hi):
   v=params.get(key,str(default))
   if not re.fullmatch(r'[0-9]{1,15}',v) or not lo<=int(v)<=hi:raise Fault(422,'Filtro inválido')
   return int(v)
  page=integer('page',1,1,10000);limit=integer('limit',24,1,48);maximum=integer('max_cents',100000000000,1,100000000000)
  q=params.get('q','').strip();cat=params.get('category','Todos');sort=params.get('sort','default');view=params.get('view','home')
  if len(q)>160 or any(ord(x)<32 for x in q) or cat not in CATS|{'Todos'} or sort not in ('default','asc','desc') or view not in ('home','fav'):raise Fault(422,'Filtro inválido')
  where=["l.status='published'","u.active=1",'l.price_cents<=?',trade.AVAILABLE_SQL];args=[maximum]
  if q:
   # Derived text is populated with the exact original normalization. The trigger invalidates
   # rows for any writer; a missing cache row falls back to the current source, never stale text.
   where.append("instr(coalesce(cs.search_text,vynt_norm(l.title||' '||l.category||' '||l.city)),?)>0");args.append(normalize(q))
  if cat!='Todos':where.append('l.category=?');args.append(cat)
  if view=='fav':where.append('EXISTS(SELECT 1 FROM favorites f WHERE f.listing_id=l.id AND f.user_id=?)');args.append(uid)
  source=' FROM listings l JOIN users u ON u.id=l.owner'+(' LEFT JOIN catalog_search cs ON cs.listing_id=l.id' if q else '')+' WHERE '+' AND '.join(where)
  total=c.execute('SELECT count(*)'+source,args).fetchone()[0];pages=max(1,(total+limit-1)//limit);page=min(page,pages)
  order={'default':'l.id DESC','asc':'l.price_cents ASC,l.id DESC','desc':'l.price_cents DESC,l.id DESC'}[sort]
  items=[dict(x) for x in c.execute('SELECT l.id,l.title,l.price_cents,l.city,l.category,l.condition'+source+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,limit,(page-1)*limit))]
  by_id={x['id']:x for x in items}
  for x in items:x['photos']=[]
  if by_id:
   for p in c.execute('SELECT listing_id,id FROM photos WHERE listing_id IN ('+','.join('?' for _ in by_id)+') ORDER BY id',tuple(by_id)):by_id[p['listing_id']]['photos'].append(p['id'])
  ids=tuple(by_id);fav=[r[0] for r in c.execute('SELECT listing_id FROM favorites WHERE user_id=? AND listing_id IN ('+','.join('?' for _ in ids)+') ORDER BY listing_id',(uid,*ids))] if uid and ids else []
  ft=c.execute("SELECT count(*) FROM favorites f JOIN listings l ON l.id=f.listing_id JOIN users u ON u.id=l.owner WHERE f.user_id=? AND l.status='published' AND u.active=1 AND "+trade.AVAILABLE_SQL,(uid,)).fetchone()[0] if uid else 0
  return dict(version=1,fixture=False,account={'authenticated':bool(uid)},csrf=s['csrf'] if s else None,listings=items,favorites=fav,favorite_total=ft,radar=intelligence.summary(c,uid),page=page,pages=pages,total=total,limit=limit)
 def dispatch(self,method,path,d,token,csrf,key,ip,params=None):
  if method=='POST':
   m=re.fullmatch(r'/identity/(register|reset|verify)/(request|confirm)',path)
   if m:
    if m[2]=='request':return identity.issue(self,d,ip,m[1],self.mailer,Fault,shield.role,token,csrf),None
    return identity.consume(self,d,ip,m[1],Fault,shield.role,PH,HASH_SLOTS,token,csrf),None
  if method=='POST' and path=='/login':return {'ok':True},self.login(d,ip,token)
  password_proof=None
  if method=='POST' and path=='/privacy/deletion':
   pw=d.get('password')
   if set(d)!={'password','confirm'} or d.get('confirm')!='ENCERRAR' or not isinstance(pw,str) or not 1<=len(pw)<=128 or any(0xd800<=ord(x)<=0xdfff for x in pw):raise Fault(422,'Confirmação inválida')
   with self.conn() as c:
    s=self.session(c,token)
    if not s:raise Fault(401,'Entre na sua conta')
    if not hmac.compare_digest(csrf.encode(),s['csrf'].encode()):raise Fault(403,'CSRF inválido')
    u=c.execute('SELECT password,email FROM users WHERE id=?',(s['user_id'],)).fetchone()
   identity.limit(self,ip,u['email'],'privacy_reauth',Fault)
   if not HASH_SLOTS.acquire(blocking=False):raise Fault(503,'Serviço ocupado')
   try:
    try:valid=PH.verify(u['password'],pw)
    except VerificationError:valid=False
   finally:HASH_SLOTS.release()
   if not valid:raise Fault(403,'Confirmação inválida')
   password_proof=(s['user_id'],u['password'])
  with self.conn() as c:
   c.execute('BEGIN IMMEDIATE' if method!='GET' else 'BEGIN')
   s=self.session(c,token);uid=s['user_id'] if s else None
   if method=='GET' and path=='/snapshot':
    return self.catalog(c,s,params or {}),None
   if not s:raise Fault(401,'Entre na sua conta')
   if method=='GET' and path.startswith('/privacy/'):return privacy.read(c,path,uid,Fault),None
   if method=='GET' and path.startswith('/identity/'):return identity.read(c,path,s,token,Fault,shield.role,self.mailer is not None),None
   if method=='GET' and path.startswith('/shield/'):return shield.read(c,path,uid,params or {},Fault),None
   if method=='GET' and path.startswith('/business/'):return business.read(c,path,uid,params or {},Fault,intelligence),None
   if method=='GET' and path.startswith('/trade/'):return trade.read(c,path,uid,Fault),None
   if method=='GET' and path=='/radar/panel':return intelligence.panel(c,uid,Fault),None
   if method=='GET' and path=='/radar/opportunities':return intelligence.opportunities(c,Fault),None
   if method=='GET' and path=='/mine':
    return {'email':s['email'],'listings':[dict(x) for x in c.execute('SELECT id,title,status FROM listings WHERE owner=? ORDER BY id DESC',(uid,))],'radar':[dict(x) for x in c.execute('SELECT id,query,budget_cents FROM radar WHERE owner=? AND active=1 ORDER BY id DESC',(uid,))],'conversations':[dict(x) for x in c.execute('SELECT t.id,l.title,l.status FROM conversations t JOIN listings l ON l.id=t.listing_id WHERE t.buyer=? OR t.seller=? ORDER BY t.id DESC LIMIT 100',(uid,uid))]},None
   edit=re.fullmatch(r'/listings/([1-9][0-9]{0,14})',path)
   if edit and method=='GET':
    l=c.execute('SELECT id,title,price_cents,city,category,condition,status,revision FROM listings WHERE id=? AND owner=?',(int(edit[1]),uid)).fetchone()
    if not l:raise Fault(404,'Anúncio indisponível')
    return {**dict(l),'photos':self.photo_ids(c,l['id'])},None
   thread=re.fullmatch(r'/conversations/([1-9][0-9]{0,14})(/messages)?',path)
   if thread:
    conv=c.execute('SELECT t.*,l.title,l.status FROM conversations t JOIN listings l ON l.id=t.listing_id WHERE t.id=? AND (t.buyer=? OR t.seller=?)',(int(thread[1]),uid,uid)).fetchone()
    if not conv:raise Fault(404,'Conversa indisponível')
    if method=='GET' and not thread[2]:
     messages=[dict(x) for x in c.execute('SELECT id,body,created,sender=? AS mine FROM messages WHERE conversation_id=? ORDER BY id',(uid,conv['id']))]
     return {'id':conv['id'],'title':conv['title'],'writable':conv['status']!='restricted','messages':messages},None
   if method=='GET':raise Fault(404,'Rota inexistente')
   if not hmac.compare_digest(csrf.encode(),s['csrf'].encode()):raise Fault(403,'CSRF inválido')
   if path.startswith('/privacy/'):
    proof=bool(password_proof and password_proof==(uid,c.execute('SELECT password FROM users WHERE id=?',(uid,)).fetchone()[0]))
    return privacy.mutate(c,path,method,d,uid,Fault,proof),None
   if path.startswith('/identity/'):return identity.mutate(c,method,path,d,s,token,Fault)
   if path.startswith('/shield/'):return shield.mutate(c,method,path,d,uid,key,Fault,textval,intelligence),None
   if path.startswith('/business/'):return business.mutate(c,method,path,d,uid,Fault,textval),None
   if path.startswith('/trade/'):return trade.mutate(c,method,path,d,uid,key,Fault,textval,normalize,intelligence),None
   if path=='/logout' and method=='POST':
    c.execute('DELETE FROM sessions WHERE token=?',(digest(token),));return {'ok':True},''
   if method=='PUT' and path=='/radar/preferences':return intelligence.set_prefs(c,uid,d,Fault),None
   rm=re.fullmatch(r'/radar/searches/([1-9][0-9]{0,14})',path)
   if rm and method=='DELETE':
    if not c.execute('UPDATE radar SET active=0 WHERE id=? AND owner=?',(int(rm[1]),uid)).rowcount:raise Fault(404,'Procura indisponível')
    return {'ok':True},None
   rm=re.fullmatch(r'/radar/notifications/([1-9][0-9]{0,14})/read',path)
   if rm and method=='PUT':
    if not c.execute('UPDATE radar_alerts SET read_at=coalesce(read_at,?) WHERE id=? AND user_id=?',(int(time.time()),int(rm[1]),uid)).rowcount:raise Fault(404,'Alerta indisponível')
    return {'ok':True},None
   if edit and method=='PUT':
    rev=d.get('revision')
    if type(rev) is not int or not 1<=rev<=999999999999999:raise Fault(422,'Revisão inválida')
    id=int(edit[1]);l=c.execute("SELECT revision FROM listings WHERE id=? AND owner=? AND status!='restricted'",(id,uid)).fetchone()
    if not l:raise Fault(404,'Anúncio indisponível')
    if l['revision']!=rev:raise Fault(409,'Anúncio alterado; atualize antes de editar')
    if trade.has_reservation(c,id):raise Fault(409,'Anúncio protegido durante reserva')
    fields=listing_fields(d);c.execute('UPDATE listings SET title=?,price_cents=?,city=?,category=?,condition=?,revision=revision+1 WHERE id=?',(*fields,id))
    self.refresh_search(c,id);intelligence.on_listing(c,id)
    return {'ok':True,'revision':rev+1},None
   deletion=re.fullmatch(r'/listings/([1-9][0-9]{0,14})/photos/([1-9][0-9]{0,14})',path)
   if deletion and method=='DELETE':
    self.photo_write_auth(c,int(deletion[1]),token,csrf)
    c.execute('DELETE FROM photos WHERE listing_id=? AND id=?',(int(deletion[1]),int(deletion[2])))
    return {'ok':True},None
   m=re.fullmatch(r'/favorites/([1-9][0-9]{0,14})',path)
   if m and method in ('PUT','DELETE'):
    id=int(m[1]);
    if method=='PUT':
     if not c.execute("SELECT 1 FROM listings WHERE id=? AND status='published'",(id,)).fetchone():raise Fault(404,'Anúncio indisponível')
     c.execute('INSERT OR IGNORE INTO favorites VALUES(?,?)',(uid,id))
    else:c.execute('DELETE FROM favorites WHERE user_id=? AND listing_id=?',(uid,id))
    return {'ok':True},None
   m=re.fullmatch(r'/listings/([1-9][0-9]{0,14})/status',path)
   if m and method=='PUT':
    status=d.get('status')
    if status not in ('published','paused'):raise Fault(422,'Estado inválido')
    if not c.execute("UPDATE listings SET status=? WHERE id=? AND owner=? AND status!='restricted'",(status,int(m[1]),uid)).rowcount:raise Fault(404,'Anúncio indisponível')
    if status=='published':intelligence.on_listing(c,int(m[1]))
    return {'ok':True},None
   if method=='POST' and path=='/conversations':
    id=d.get('listing_id')
    if type(id) is not int or not 1<=id<=999999999999999:raise Fault(422,'Anúncio inválido')
    l=c.execute('SELECT owner,status FROM listings WHERE id=?',(id,)).fetchone()
    if not l or l['owner']==uid:raise Fault(404,'Anúncio indisponível')
    existing=c.execute('SELECT id FROM conversations WHERE listing_id=? AND buyer=?',(id,uid)).fetchone()
    if existing:return {'ok':True,'id':existing[0]},None
    if l['status']!='published':raise Fault(404,'Anúncio indisponível')
    if c.execute('SELECT count(*) FROM conversations WHERE buyer=?',(uid,)).fetchone()[0]>=100:raise Fault(422,'Limite de conversas')
    cur=c.execute('INSERT INTO conversations(listing_id,buyer,seller) VALUES(?,?,?)',(id,uid,l['owner']));return {'ok':True,'id':cur.lastrowid},None
   is_message=bool(thread and thread[2])
   if method!='POST' or (path not in ('/radar','/listings') and not is_message):raise Fault(404,'Rota inexistente')
   if not re.fullmatch(r'[A-Za-z0-9_-]{16,100}',key):raise Fault(422,'Chave de operação obrigatória')
   payload=digest(json.dumps(d,sort_keys=True,ensure_ascii=True));prev=c.execute('SELECT * FROM operations WHERE user_id=? AND key=?',(uid,key)).fetchone()
   if prev:
    if prev['route']!=path or prev['payload']!=payload:raise Fault(409,'Chave já utilizada com outros dados')
    return json.loads(prev['result']),None
   if is_message:
    if conv['status']=='restricted':raise Fault(409,'Conversa restrita')
    if c.execute('SELECT count(*) FROM messages WHERE conversation_id=?',(conv['id'],)).fetchone()[0]>=200:raise Fault(422,'Limite de mensagens')
    cur=c.execute('INSERT INTO messages(conversation_id,sender,body,created) VALUES(?,?,?,?)',(conv['id'],uid,textval(d,'body',1000),int(time.time())))
   elif path=='/radar':
    cat=d.get('category')
    if cat is not None and (not isinstance(cat,str) or cat not in CATS):raise Fault(422,'Categoria inválida')
    rid=intelligence.create(c,uid,textval(d,'query',160),cents(d,'budget_cents'),cat,Fault)
    result={'ok':True,'id':rid};c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(uid,key,path,payload,json.dumps(result)));return result,None
   else:
    fields=listing_fields(d)
    if c.execute('SELECT count(*) FROM listings WHERE owner=?',(uid,)).fetchone()[0]>=100:raise Fault(422,'Limite de anúncios')
    cur=c.execute('INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(?,?,?,?,?,?)',(uid,*fields));self.refresh_search(c,cur.lastrowid);intelligence.on_listing(c,cur.lastrowid)
   result={'ok':True,'id':cur.lastrowid};c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(uid,key,path,payload,json.dumps(result)));return result,None

def create_app(db,origin,mailer=None,mfa_key=None,require_mfa=False):
 parsed=urlsplit(origin)
 if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username:raise ValueError('Origin inválida')
 if parsed.scheme=='http' and parsed.hostname not in ('127.0.0.1','localhost','::1'):raise ValueError('HTTP apenas loopback')
 html=(BASE/'index.html').read_text(); scripts=re.findall(r'<script>(.*?)</script>',html,re.S); script_policy=' '.join("'sha256-"+base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()+"'" for x in scripts);store=Store(db,mailer,mfa_key,require_mfa);catalog_slots=anyio.CapacityLimiter(4);secure=parsed.scheme=='https';cookie='__Host-vynt_alpha' if secure else 'vynt_alpha'
 def headers(r):
  r.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=(), payment=()','Cross-Origin-Resource-Policy':'same-origin','Content-Security-Policy':f"default-src 'none'; script-src {script_policy}; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})
  if secure:r.headers['Strict-Transport-Security']='max-age=31536000'
  return r
 async def endpoint(req):
  try:
   if not singleton_headers(req.scope['headers']) or req.headers.get('host')!=parsed.netloc:raise Fault(400,'Cabeçalhos ou host inválidos')
   request_path=req.scope['path']
   if request_path=='/' and req.method=='GET':return headers(HTMLResponse(html))
   if not request_path.startswith('/widget-api/v1/'):raise Fault(404,'Rota inexistente')
   path=request_path.removeprefix('/widget-api/v1');d={}
   token_in=req.cookies.get(cookie);csrf=req.headers.get('x-widget-csrf','')
   photo=re.fullmatch(r'/photos/([1-9][0-9]{0,14})/(thumb|full)',path)
   if photo and req.method=='GET':
    image=await run_in_threadpool(store.photo_bytes,int(photo[1]),photo[2],token_in)
    return headers(Response(image,media_type='image/jpeg'))
   upload=re.fullmatch(r'/listings/([1-9][0-9]{0,14})/photos',path) if req.method=='POST' else None
   params=dict(req.query_params)
   if len(params)!=len(req.query_params.multi_items()) or (params and path!='/snapshot' and not (req.method=='GET' and path.startswith(('/business/','/shield/')))):raise Fault(422,'Parâmetros inválidos')
   if req.method!='GET':
    if req.headers.get('origin')!=origin or req.headers.get('sec-fetch-site') not in (None,'same-origin'):raise Fault(403,'Origem inválida')
    if req.headers.get('content-type','').split(';')[0].strip()!='application/json':raise Fault(415,'JSON obrigatório')
    if upload:await run_in_threadpool(store.prepare_photo,int(upload[1]),token_in,csrf)
    limit=media.MAX_BODY if upload else 16384
    length=req.headers.get('content-length')
    if length is not None:
     if not re.fullmatch(r'[0-9]{1,12}',length):raise Fault(400,'Content-Length inválido')
    raw=bytearray()
    try:
     async with asyncio.timeout(10):
      async for chunk in req.stream():
       if len(chunk)>limit-len(raw):raise Fault(413,'Corpo excede limite')
       raw.extend(chunk)
    except TimeoutError:raise Fault(408,'Tempo de envio excedido') from None
    except ClientDisconnect:raise Fault(400,'Envio interrompido') from None
    try:
     d=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
     if not isinstance(d,dict):raise ValueError()
    except (ValueError,UnicodeError,RecursionError):raise Fault(400,'JSON inválido')
   if upload:result,token=await run_in_threadpool(store.upload,int(upload[1]),d,token_in,csrf),None
   else:
    args=(req.method,path,d,token_in,csrf,req.headers.get('idempotency-key',''),req.client.host if req.client else 'unknown',params)
    if req.method=='GET' and path=='/snapshot':result,token=await anyio.to_thread.run_sync(store.dispatch,*args,limiter=catalog_slots)
    else:result,token=await run_in_threadpool(store.dispatch,*args)
   r=JSONResponse(result)
   if token is not None:
    if token:r.set_cookie(cookie,token,max_age=43200,secure=secure,httponly=True,samesite='strict',path='/')
    else:r.delete_cookie(cookie,secure=secure,httponly=True,samesite='strict',path='/')
   return headers(r)
  except Fault as e:return headers(JSONResponse({'error':e.msg},status_code=e.status))
  except sqlite3.OperationalError:return headers(JSONResponse({'error':'Serviço temporariamente indisponível'},status_code=503))
 return Starlette(routes=[Route('/',endpoint),Route('/{path:path}',endpoint,methods=['GET','POST','PUT','DELETE'])])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--db',default=str(BASE/'alpha.sqlite3'));sub=p.add_subparsers(dest='cmd',required=True);a=sub.add_parser('add-user');a.add_argument('email');r=sub.add_parser('restrict');r.add_argument('id',type=int);r.add_argument('reason');g=sub.add_parser('set-role');g.add_argument('email');g.add_argument('role',choices=['member','moderator','reviewer']);pr=sub.add_parser('privacy-process');pr.add_argument('id',type=int);pr.add_argument('revision',type=int);sub.add_parser('privacy-retention');sub.add_parser('privacy-queue');s=sub.add_parser('serve');s.add_argument('--port',type=int,default=8000);args=p.parse_args()
 if args.cmd=='serve':uvicorn.run(create_app(args.db,f'http://127.0.0.1:{args.port}',identity.configure_mailer()),host='127.0.0.1',port=args.port,limit_concurrency=32,timeout_keep_alive=5,proxy_headers=False)
 elif args.cmd=='add-user':
  pw=getpass.getpass('Senha: ');confirm=getpass.getpass('Repita: ')
  if pw!=confirm:raise SystemExit('Senhas diferentes')
  Store(args.db).add_user(args.email,pw)
 elif args.cmd=='set-role':Store(args.db).set_role(args.email,args.role)
 elif args.cmd=='privacy-process':print(json.dumps(privacy.process(Store(args.db),args.id,args.revision),ensure_ascii=False))
 elif args.cmd=='privacy-queue':print(json.dumps(privacy.queue(Store(args.db)),ensure_ascii=False))
 elif args.cmd=='privacy-retention':print(json.dumps(privacy.retention(Store(args.db)),ensure_ascii=False))
 else:Store(args.db).restrict(args.id,args.reason)
