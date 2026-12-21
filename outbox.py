"""Durable encrypted transactional identity queue. SMTP acceptance is not delivery."""
import json, secrets, time
from cryptography.fernet import Fernet, InvalidToken
SCHEMA='''CREATE TABLE mail_outbox(token_hash TEXT PRIMARY KEY REFERENCES identity_tokens(token_hash) ON DELETE CASCADE, payload BLOB NOT NULL, expires INTEGER NOT NULL, next_attempt INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, lease TEXT, lease_until INTEGER NOT NULL DEFAULT 0);
CREATE INDEX mail_due ON mail_outbox(next_attempt,lease_until);
CREATE TABLE mail_stats(id INTEGER PRIMARY KEY CHECK(id=1),accepted INTEGER NOT NULL DEFAULT 0,retries INTEGER NOT NULL DEFAULT 0,failed INTEGER NOT NULL DEFAULT 0,heartbeat INTEGER NOT NULL DEFAULT 0);
INSERT INTO mail_stats(id) VALUES(1);'''
REQUIRED={'mail_outbox','mail_due','mail_stats'}
class DurableMailer:
 def __init__(self,key,capacity=1000):
  self.crypto=Fernet(key);self.capacity=capacity
 def enqueue_in_tx(self,c,email,purpose,code,token_hash,expires):
  payload=self.crypto.encrypt(json.dumps([email,purpose,code],ensure_ascii=True).encode())
  c.execute('INSERT INTO mail_outbox(token_hash,payload,expires,next_attempt) VALUES(?,?,?,?)',(token_hash,payload,expires,int(time.time())))
 def check_capacity(self,c,F):
  if c.execute('SELECT count(*) FROM mail_outbox').fetchone()[0]>=self.capacity:raise F(503,'Entrega temporariamente indisponível')
 def work_once(self,store,transport,clock=None):
  now=int(time.time()) if clock is None else int(clock);lease=secrets.token_hex(16)
  with store.conn() as c:
   c.execute('BEGIN IMMEDIATE');c.execute('UPDATE mail_stats SET heartbeat=? WHERE id=1',(now,))
   c.execute('DELETE FROM mail_outbox WHERE expires<=?',(now,))
   exhausted=c.execute('DELETE FROM mail_outbox WHERE attempts>=5 AND lease_until<=?',(now,)).rowcount
   if exhausted:c.execute('UPDATE mail_stats SET failed=failed+? WHERE id=1',(exhausted,))
   row=c.execute('SELECT * FROM mail_outbox WHERE next_attempt<=? AND lease_until<=? ORDER BY next_attempt,token_hash LIMIT 1',(now,now)).fetchone()
   if not row:return 'idle'
   c.execute('UPDATE mail_outbox SET lease=?,lease_until=?,attempts=attempts+1 WHERE token_hash=?',(lease,now+90,row['token_hash']))
  outcome='accepted'
  try:
   email,purpose,code=json.loads(self.crypto.decrypt(row['payload']))
   actual_now=int(time.time()) if clock is None else now
   with store.conn() as c:
    valid=c.execute('SELECT 1 FROM mail_outbox m JOIN identity_tokens t ON t.token_hash=m.token_hash WHERE m.token_hash=? AND m.lease=? AND t.email=? AND t.purpose=? AND t.expires>?',(row['token_hash'],lease,email,purpose,actual_now)).fetchone()
   if not valid:return 'stale'
   transport(email,purpose,code)
  except InvalidToken:outcome='failed'
  except Exception:outcome='retry' if row['attempts']+1<5 and now+min(60*2**row['attempts'],240)<row['expires'] else 'failed'
  with store.conn() as c:
   c.execute('BEGIN IMMEDIATE')
   if outcome=='retry':
    n=c.execute('UPDATE mail_outbox SET lease=NULL,lease_until=0,next_attempt=? WHERE token_hash=? AND lease=?',(now+min(60*2**row['attempts'],240),row['token_hash'],lease)).rowcount
    if n:c.execute('UPDATE mail_stats SET retries=retries+1 WHERE id=1')
   else:
    n=c.execute('DELETE FROM mail_outbox WHERE token_hash=? AND lease=?',(row['token_hash'],lease)).rowcount
    if n:c.execute('UPDATE mail_stats SET '+('accepted' if outcome=='accepted' else 'failed')+'='+('accepted' if outcome=='accepted' else 'failed')+'+1 WHERE id=1')
  return outcome if n else 'stale'
