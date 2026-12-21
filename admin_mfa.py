"""Offline operator enrollment; encrypted RFC 6238 TOTP and transaction-bound replay prevention."""
import base64, hashlib, hmac, re, secrets, struct, time
from cryptography.fernet import Fernet, InvalidToken
SCHEMA='''CREATE TABLE admin_mfa(user_id INTEGER PRIMARY KEY REFERENCES users(id),secret BLOB NOT NULL,last_counter INTEGER NOT NULL CHECK(last_counter>=0));
CREATE TABLE admin_mfa_sessions(token TEXT PRIMARY KEY REFERENCES sessions(token) ON DELETE CASCADE);
CREATE TABLE admin_mfa_events(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),action TEXT NOT NULL CHECK(action IN ('enroll','replace','demote','restore_reset')),created INTEGER NOT NULL);'''
TRIGGERS=("CREATE TRIGGER admin_mfa_events_no_update BEFORE UPDATE ON admin_mfa_events BEGIN SELECT RAISE(ABORT,'MFA audit append-only'); END","CREATE TRIGGER admin_mfa_events_no_delete BEFORE DELETE ON admin_mfa_events BEGIN SELECT RAISE(ABORT,'MFA audit append-only'); END")
REQUIRED={'admin_mfa','admin_mfa_sessions','admin_mfa_events','admin_mfa_events_no_update','admin_mfa_events_no_delete'}
def totp(seed,counter,digits=6):
 mac=hmac.new(seed,struct.pack('>Q',counter),hashlib.sha1).digest();offset=mac[-1]&15
 return str((int.from_bytes(mac[offset:offset+4],'big')&0x7fffffff)%(10**digits)).zfill(digits)
def candidate(seed,code,now=None,last=-1):
 if not isinstance(code,str) or not re.fullmatch(r'[0-9]{6}',code):return None
 step=int(time.time() if now is None else now)//30
 matches=[n for n in (step-1,step,step+1) if n>=0 and n>last and hmac.compare_digest(totp(seed,n),code)]
 return max(matches,default=None)
def event(c,uid,action):c.execute('INSERT INTO admin_mfa_events(user_id,action,created) VALUES(?,?,?)',(uid,action,int(time.time())))
def encrypt(key,uid,seed):return Fernet(key).encrypt(str(uid).encode()+b':'+base64.b32encode(seed))
def decrypt(key,uid,blob):
 if not key:raise ValueError('Chave MFA indisponível')
 try:
  subject,encoded=Fernet(key).decrypt(blob).split(b':',1)
  if subject!=str(uid).encode():raise ValueError('Identidade inválida')
  seed=base64.b32decode(encoded)
  if len(seed)!=20:raise ValueError('Seed inválida')
  return seed
 except (InvalidToken,ValueError,TypeError) as e:raise ValueError('Credencial MFA indisponível') from None
def enroll(store,email,key,seed,code,now=None):
 import shield
 if len(seed)!=20:raise ValueError('Seed inválida')
 n=candidate(seed,code,now)
 if n is None:raise ValueError('Código inválido')
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');u=c.execute('SELECT id,active FROM users WHERE email=?',(email,)).fetchone()
  if not u or not u['active'] or shield.role(c,u['id'])=='member':raise ValueError('Conta administrativa ativa obrigatória')
  uid=u['id'];old=c.execute('SELECT 1 FROM admin_mfa WHERE user_id=?',(uid,)).fetchone()
  c.execute('INSERT INTO admin_mfa VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret,last_counter=excluded.last_counter',(uid,encrypt(key,uid,seed),n))
  c.execute('DELETE FROM sessions WHERE user_id=?',(uid,));event(c,uid,'replace' if old else 'enroll')
def verify_login(c,uid,key,code,required,F):
 row=c.execute('SELECT secret,last_counter FROM admin_mfa WHERE user_id=?',(uid,)).fetchone()
 if not row:
  if required:raise F(401,'Credenciais inválidas')
  return False
 try:seed=decrypt(key,uid,row[0])
 except ValueError:raise F(401,'Credenciais inválidas') from None
 n=candidate(seed,code,last=row[1])
 if n is None:raise F(401,'Credenciais inválidas')
 if c.execute('UPDATE admin_mfa SET last_counter=? WHERE user_id=? AND last_counter<?',(n,uid,n)).rowcount!=1:raise F(401,'Credenciais inválidas')
 return True
def remove(c,uid,action):
 if c.execute('DELETE FROM admin_mfa WHERE user_id=?',(uid,)).rowcount:event(c,uid,action)
def restore_reset(c):
 for uid, in c.execute('SELECT user_id FROM admin_mfa').fetchall():remove(c,uid,'restore_reset')
def validate_key(store):
 with store.conn() as c:
  for uid,secret in c.execute('SELECT user_id,secret FROM admin_mfa'):decrypt(store.mfa_key,uid,secret)
