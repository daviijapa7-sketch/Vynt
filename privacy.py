"""Privacy v8. All writes run under the caller's BEGIN IMMEDIATE.
Pseudonymization is deliberately conservative; no automatic resolution of trade or Shield records.
"""
import time,secrets,hashlib
import radar,shield,trade
POLICY='privacy-pilot-1'
SCHEMA='''CREATE TABLE privacy_requests(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),state TEXT NOT NULL CHECK(state IN ('pending','held','cancelled','processed')),reason TEXT NOT NULL DEFAULT '',revision INTEGER NOT NULL DEFAULT 1,created INTEGER NOT NULL,updated INTEGER NOT NULL);
CREATE UNIQUE INDEX privacy_one_open ON privacy_requests(user_id) WHERE state IN ('pending','held');
CREATE TABLE privacy_events(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),request_id INTEGER REFERENCES privacy_requests(id),action TEXT NOT NULL,detail TEXT NOT NULL,policy TEXT NOT NULL,created INTEGER NOT NULL);
CREATE INDEX privacy_event_owner ON privacy_events(user_id,id);
CREATE TABLE privacy_retention_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,created INTEGER NOT NULL,sessions INTEGER NOT NULL,tokens INTEGER NOT NULL,login_limits INTEGER NOT NULL,identity_limits INTEGER NOT NULL,radar_limits INTEGER NOT NULL,trade_limits INTEGER NOT NULL);'''
TRIGGERS=[f"CREATE TRIGGER {t}_no_{op.lower()} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT,'Privacy audit append-only'); END" for t in ('privacy_events','privacy_retention_runs') for op in ('UPDATE','DELETE')]
# Record all changes, including the pre-existing Radar screen. No retroactive consent assertion.
for col in ('alerts','opportunities'):
 for op in ('INSERT','UPDATE'):
  when=f'new.{col}=1' if op=='INSERT' else f'new.{col}!=old.{col}'
  TRIGGERS.append(f"CREATE TRIGGER privacy_consent_{col}_{op.lower()} AFTER {op} ON radar_preferences WHEN {when} BEGIN INSERT INTO privacy_events(user_id,action,detail,policy,created) VALUES(new.user_id,'consent_{col}',CASE new.{col} WHEN 1 THEN 'enabled' ELSE 'revoked' END,'{POLICY}',CAST(strftime('%s','now') AS INTEGER)); END")
REQUIRED={'privacy_requests','privacy_one_open','privacy_events','privacy_event_owner','privacy_retention_runs'}|{x.split()[2] for x in TRIGGERS}
def now():return int(time.time())
def audit(c,uid,action,detail='',rid=None):c.execute('INSERT INTO privacy_events(user_id,request_id,action,detail,policy,created) VALUES(?,?,?,?,?,?)',(uid,rid,action,detail,POLICY,now()))
def rows(c,sql,args):return [dict(r) for r in c.execute(sql,args)]
def holds(c,uid):
 p=(uid,uid);out=[]
 if shield.role(c,uid)!='member' or c.execute('SELECT 1 FROM shield_role_events WHERE user_id=?',(uid,)).fetchone():out.append('staff_history')
 if c.execute("SELECT 1 FROM trade_offers WHERE (buyer=? OR seller=?) AND state IN ('pending','reserved')",p).fetchone():out.append('active_trade')
 if c.execute('SELECT 1 FROM trade_offers WHERE buyer=? OR seller=?',p).fetchone():out.append('trade_history')
 if c.execute('SELECT 1 FROM conversations WHERE buyer=? OR seller=?',p).fetchone():out.append('shared_conversations')
 if c.execute('SELECT 1 FROM shield_cases WHERE reporter=? OR subject=? OR moderator=? OR reviewer=? OR listing_id IN (SELECT id FROM listings WHERE owner=?)',(uid,)*5).fetchone() or c.execute('SELECT 1 FROM shield_events WHERE actor=?',(uid,)).fetchone() or c.execute('SELECT 1 FROM moderation m JOIN listings l ON l.id=m.listing_id WHERE l.owner=?',(uid,)).fetchone():out.append('shield_history')
 if c.execute('SELECT 1 FROM business_crm WHERE buyer=? OR seller=?',p).fetchone():out.append('shared_crm')
 return out

def status(c,uid):
 return {'policy':POLICY,'preferences':radar.prefs(c,uid),'requests':rows(c,'SELECT id,state,reason,revision,created,updated FROM privacy_requests WHERE user_id=? ORDER BY id DESC LIMIT 30',(uid,)), 'holds':holds(c,uid),'staff':shield.role(c,uid)!='member','consent_history':rows(c,"SELECT action,detail,policy,created FROM privacy_events WHERE user_id=? AND action LIKE 'consent_%' ORDER BY id DESC LIMIT 100",(uid,))}

def export(c,uid):
 # Allowlist only. Counterparty credentials, incoming messages, other sellers' notes,
 # raw session/CSRF tokens, password hashes and token digests are never serialized.
 p=(uid,);u=dict(c.execute('SELECT email FROM users WHERE id=?',p).fetchone())
 profile=rows(c,'SELECT display_name,city,verified_at,revision FROM identity_profiles WHERE user_id=?',p)
 listings=rows(c,'SELECT id,title,price_cents,city,category,condition,status,revision FROM listings WHERE owner=?',p)
 photos=rows(c,'SELECT p.id,p.listing_id,p.width,p.height FROM photos p JOIN listings l ON l.id=p.listing_id WHERE l.owner=?',p)
 return {'format':'vynt-personal-export-v1','generated':now(),'policy':POLICY,'account':u,'profile':profile,'preferences':radar.prefs(c,uid),'listings':listings,'photo_metadata':photos,'stock':rows(c,'SELECT v.id,v.listing_id,v.label,v.on_hand,v.reserved,v.revision FROM trade_stock v JOIN listings l ON l.id=v.listing_id WHERE l.owner=?',p),'trade_actions_authored':rows(c,'SELECT offer_id,revision,action,state,unit_cents,quantity,created FROM trade_events WHERE actor=?',p),'stock_actions_authored':rows(c,'SELECT variant_id,offer_id,action,on_hand,reserved,revision,created FROM trade_stock_events WHERE actor=?',p),'favorites':rows(c,'SELECT listing_id FROM favorites WHERE user_id=?',p),'searches':rows(c,'SELECT id,query,budget_cents,category,active FROM radar WHERE owner=?',p),'alerts':rows(c,'SELECT listing_id,created,read_at FROM radar_alerts WHERE user_id=?',p),'messages_authored':rows(c,'SELECT id,conversation_id,body,created FROM messages WHERE sender=?',p),'trades':rows(c,"SELECT id,listing_id,quantity,unit_cents,state,revision,created,updated,reserved_at,CASE WHEN buyer=? THEN 'buyer' ELSE 'seller' END AS my_role FROM trade_offers WHERE buyer=? OR seller=?",(uid,)*3),'reports_authored':rows(c,'SELECT id,kind,reason,category,state,created FROM shield_cases WHERE reporter=?',p),'appeals_authored':rows(c,"SELECT id,appeal,appeal_at,state FROM shield_cases WHERE subject=? AND appeal_at IS NOT NULL",p),'requests':rows(c,'SELECT id,state,reason,revision,created,updated FROM privacy_requests WHERE user_id=?',p),'privacy_history':rows(c,'SELECT action,detail,policy,created FROM privacy_events WHERE user_id=? ORDER BY id',p),'limitations':['Metadados de fotos; arquivos disponíveis no editor do titular, ou mediante atendimento.','Mensagens recebidas, notas CRM e registros que envolvam terceiros exigem análise humana.','Exportação técnica inicial; não equivale a portabilidade regulatória integral.']}

def read(c,path,uid,F):
 if path=='/privacy/status':return status(c,uid)
 if path=='/privacy/export':return export(c,uid)
 raise F(404,'Rota inexistente')

def mutate(c,path,method,d,uid,F,verified_password=False):
 if path=='/privacy/consents' and method=='PUT':return radar.set_prefs(c,uid,d,F)
 if path=='/privacy/deletion' and method=='POST':
  if not verified_password or set(d)!={'password','confirm'} or d['confirm']!='ENCERRAR':raise F(422,'Confirmação necessária')
  if shield.role(c,uid)!='member':raise F(403,'Conta administrativa: atendimento manual')
  existing=c.execute("SELECT id,state,revision FROM privacy_requests WHERE user_id=? AND state IN ('pending','held')",(uid,)).fetchone()
  if existing:return {'ok':True,**dict(existing)}
  if c.execute('SELECT count(*) FROM privacy_requests WHERE user_id=? AND created>?',(uid,now()-86400)).fetchone()[0]>=5:raise F(429,'Limite temporário')
  t=now();rid=c.execute("INSERT INTO privacy_requests(user_id,state,created,updated) VALUES(?,'pending',?,?)",(uid,t,t)).lastrowid
  audit(c,uid,'deletion_requested',rid=rid);return {'ok':True,'id':rid,'state':'pending','revision':1}
 if path=='/privacy/deletion/cancel' and method=='POST':
  if set(d)!={'id','revision'} or any(type(d[k]) is not int or not 1<=d[k]<=999999999999999 for k in d):raise F(422,'Pedido inválido')
  r=c.execute('SELECT * FROM privacy_requests WHERE id=? AND user_id=?',(d['id'],uid)).fetchone()
  if not r:raise F(404,'Pedido indisponível')
  if r['state'] not in ('pending','held') or r['revision']!=d['revision']:raise F(409,'Pedido alterado')
  c.execute("UPDATE privacy_requests SET state='cancelled',reason='',revision=revision+1,updated=? WHERE id=?",(now(),r['id']));audit(c,uid,'deletion_cancelled',rid=r['id']);return {'ok':True}
 raise F(404,'Rota inexistente')

def process(store,rid,revision):
 """Local trusted operator, not an HTTP permission. Recheck obligations inside write lock."""
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT * FROM privacy_requests WHERE id=?',(rid,)).fetchone()
  if not r or r['revision']!=revision or r['state'] not in ('pending','held'):raise ValueError('Pedido inexistente, encerrado ou revisão desatualizada')
  uid=r['user_id']; blockers=holds(c,uid);t=now()
  if blockers:
   reason=','.join(blockers);c.execute("UPDATE privacy_requests SET state='held',reason=?,revision=revision+1,updated=? WHERE id=?",(reason,t,rid));audit(c,uid,'deletion_held',reason,rid);return {'state':'held','reasons':blockers}
  # No shared commercial or moderation history. Retain non-reusable surrogate identity and minimal audit.
  email=c.execute('SELECT email FROM users WHERE id=?',(uid,)).fetchone()[0]
  c.execute('PRAGMA secure_delete=ON')
  c.execute('DELETE FROM sessions WHERE user_id=?',(uid,));c.execute('DELETE FROM identity_tokens WHERE user_id=? OR email=?',(uid,email));c.execute('DELETE FROM identity_profiles WHERE user_id=?',(uid,))
  email_hash=hashlib.sha256(email.encode()).hexdigest();c.execute('DELETE FROM login_limits WHERE key=?',('email:'+email_hash,));c.execute('DELETE FROM identity_limits WHERE key LIKE ?',('%:email:'+email_hash,))
  c.execute('DELETE FROM radar_alerts WHERE user_id=? OR listing_id IN (SELECT id FROM listings WHERE owner=?)',(uid,uid));c.execute('DELETE FROM favorites WHERE user_id=? OR listing_id IN (SELECT id FROM listings WHERE owner=?)',(uid,uid));c.execute('DELETE FROM radar WHERE owner=?',(uid,))
  c.execute('UPDATE radar_preferences SET alerts=0,opportunities=0 WHERE user_id=?',(uid,));c.execute('DELETE FROM radar_preferences WHERE user_id=?',(uid,))
  for table in ('radar_limits','trade_limits','operations'):c.execute(f'DELETE FROM {table} WHERE user_id=?',(uid,))
  c.execute('DELETE FROM photos WHERE listing_id IN (SELECT id FROM listings WHERE owner=?)',(uid,))
  c.execute("UPDATE listings SET title='Anúncio encerrado',city='Não informado',status='restricted',revision=revision+1 WHERE owner=?",(uid,))
  c.execute("UPDATE trade_variants SET label='Variante encerrada',label_key='removed-'||id WHERE listing_id IN (SELECT id FROM listings WHERE owner=?)",(uid,))
  # Random non-routable email + unusable password; old ID is not reassigned.
  c.execute('UPDATE users SET email=?,password=?,active=0 WHERE id=?',('deleted-'+secrets.token_hex(24)+'@invalid.invalid',store.disabled_password,uid))
  c.execute("UPDATE privacy_requests SET state='processed',reason='pseudonymized_no_shared_history',revision=revision+1,updated=? WHERE id=?",(t,rid));audit(c,uid,'deletion_processed','pseudonymized_no_shared_history',rid)
  return {'state':'processed','method':'pseudonymization'}

def queue(store):
 with store.conn() as c:
  c.execute('BEGIN')
  return rows(c,"SELECT id,state,reason,revision,created,updated FROM privacy_requests WHERE state IN ('pending','held') ORDER BY created,id LIMIT 100",())

def retention(store):
 """Only ephemeral security records; never remove trade, Shield, consent, or request histories."""
 t=now();results={}
 with store.conn() as c:
  c.execute('BEGIN IMMEDIATE');c.execute('PRAGMA secure_delete=ON')
  for table,col,cut in [('sessions','expires',t),('identity_tokens','expires',t),('login_limits','window',t//300-2),('identity_limits','window',t//900-2),('radar_limits','window',t//3600-2),('trade_limits','window',t//3600-2)]:
   results[table]=c.execute(f'DELETE FROM {table} WHERE {col}<=?',(cut,)).rowcount
  c.execute('INSERT INTO privacy_retention_runs(created,sessions,tokens,login_limits,identity_limits,radar_limits,trade_limits) VALUES(?,?,?,?,?,?,?)',(t,*results.values()))
 return results
