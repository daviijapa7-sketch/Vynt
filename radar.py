"""Radar Intelligence for restricted pilot. All mutations share caller's transaction."""
import re, time, unicodedata, threading
from trade import AVAILABLE_SQL
SCHEMA='''ALTER TABLE radar ADD COLUMN category TEXT;
ALTER TABLE radar ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1));
CREATE TABLE radar_preferences(user_id INTEGER PRIMARY KEY REFERENCES users(id),alerts INTEGER NOT NULL CHECK(alerts IN (0,1)),opportunities INTEGER NOT NULL CHECK(opportunities IN (0,1)));
CREATE TABLE radar_alerts(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),listing_id INTEGER NOT NULL REFERENCES listings(id),created INTEGER NOT NULL,read_at INTEGER,UNIQUE(user_id,listing_id));
CREATE INDEX radar_alert_owner ON radar_alerts(user_id,created DESC,id DESC);
CREATE INDEX radar_active_owner ON radar(owner,active);
CREATE TABLE radar_limits(user_id INTEGER NOT NULL REFERENCES users(id),kind TEXT NOT NULL,window INTEGER NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(user_id,kind));'''
MAX_PARTICIPATING=1000
MAX_CATALOG=5000
DAILY=20
OPPORTUNITY_SLOTS=threading.BoundedSemaphore(2)

def tokens(s):
 return frozenset(re.findall(r'[^\W_]+',''.join(x for x in unicodedata.normalize('NFD',s.casefold()) if unicodedata.category(x)!='Mn'),re.UNICODE))
def canonical(s):return ' '.join(sorted(tokens(s)))
def match(q, title):
 a=tokens(q);return bool(a) and a<=tokens(title)
def prefs(c,uid):
 r=c.execute('SELECT alerts,opportunities FROM radar_preferences WHERE user_id=?',(uid,)).fetchone()
 return {'alerts':bool(r and r[0]),'opportunities':bool(r and r[1])}
def rate(c,uid,kind,limit,Fault):
 w=int(time.time())//3600;r=c.execute('SELECT window,count FROM radar_limits WHERE user_id=? AND kind=?',(uid,kind)).fetchone()
 if r and r[0]==w and r[1]>=limit:raise Fault(429,'Limite temporário do Radar')
 c.execute('INSERT INTO radar_limits VALUES(?,?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET count=CASE WHEN window=excluded.window THEN count+1 ELSE 1 END,window=excluded.window',(uid,kind,w))
def capacity(c,Fault):
 n=c.execute('SELECT count(*) FROM radar r JOIN radar_preferences p ON p.user_id=r.owner WHERE r.active=1 AND (p.alerts=1 OR p.opportunities=1)').fetchone()[0]
 if n>MAX_PARTICIPATING:raise Fault(409,'Capacidade do piloto Radar atingida')
def listings(c,Fault):
 rows=c.execute("SELECT l.id,l.owner,l.title,l.price_cents,l.category FROM listings l JOIN users u ON u.id=l.owner WHERE l.status='published' AND u.active=1 AND "+AVAILABLE_SQL+" ORDER BY l.id DESC LIMIT ?",(MAX_CATALOG+1,)).fetchall()
 if len(rows)>MAX_CATALOG:raise Fault(503,'Radar: catálogo excede capacidade do piloto')
 return rows

def compatible(r,l):return r['owner']!=l['owner'] and l['price_cents']<=r['budget_cents'] and (r['category'] is None or r['category']==l['category']) and match(r['query'],l['title'])
def emit(c,uid,lid,now):
 if c.execute('SELECT 1 FROM radar_alerts WHERE user_id=? AND listing_id=?',(uid,lid)).fetchone():return
 if c.execute('SELECT count(*) FROM radar_alerts WHERE user_id=? AND created>?',(uid,now-86400)).fetchone()[0]>=DAILY:return
 c.execute('INSERT INTO radar_alerts(user_id,listing_id,created) VALUES(?,?,?)',(uid,lid,now))
def on_listing(c,lid):
 l=c.execute("SELECT l.* FROM listings l JOIN users u ON u.id=l.owner WHERE l.id=? AND l.status='published' AND u.active=1 AND "+AVAILABLE_SQL,(lid,)).fetchone()
 if not l:return
 rs=c.execute('SELECT r.* FROM radar r JOIN radar_preferences p ON p.user_id=r.owner JOIN users u ON u.id=r.owner WHERE r.active=1 AND p.alerts=1 AND u.active=1 AND r.owner!=? AND r.budget_cents>=? AND (r.category IS NULL OR r.category=?) ORDER BY r.id',(l['owner'],l['price_cents'],l['category'])).fetchall();now=int(time.time())
 for uid in {r['owner'] for r in rs if compatible(r,l)}:emit(c,uid,lid,now)
def backfill(c,uid,Fault):
 if not prefs(c,uid)['alerts']:return
 rs=c.execute('SELECT * FROM radar WHERE owner=? AND active=1',(uid,)).fetchall()
 if not rs:return
 now=int(time.time());remaining=DAILY-c.execute('SELECT count(*) FROM radar_alerts WHERE user_id=? AND created>?',(uid,now-86400)).fetchone()[0]
 if remaining<=0:return
 for l in listings(c,Fault):
  if any(compatible(r,l) for r in rs):
   before=c.total_changes;emit(c,uid,l['id'],now);remaining-=c.total_changes-before
   if remaining<=0:break
# Verify availability and current query at read time, not only creation time.
VISIBLE=""" FROM radar_alerts a JOIN listings l ON l.id=a.listing_id JOIN users u ON u.id=l.owner JOIN radar_preferences p ON p.user_id=a.user_id WHERE a.user_id=? AND p.alerts=1 AND l.status='published' AND u.active=1 AND l.owner!=a.user_id AND EXISTS(SELECT 1 FROM radar r WHERE r.owner=a.user_id AND r.active=1 AND r.budget_cents>=l.price_cents AND (r.category IS NULL OR r.category=l.category) AND radar_match(r.query,l.title)) AND """+AVAILABLE_SQL
def summary(c,uid):
 if uid is None:return {'alerts':False,'unread':0}
 return {'alerts':prefs(c,uid)['alerts'],'unread':c.execute('SELECT count(*)'+VISIBLE+' AND a.read_at IS NULL',(uid,)).fetchone()[0]}
def panel(c,uid,Fault):
 return {'preferences':prefs(c,uid),'searches':[dict(r) for r in c.execute('SELECT id,query,budget_cents,category,active FROM radar WHERE owner=? ORDER BY id DESC',(uid,))], 'notifications':[dict(r) for r in c.execute('SELECT a.id,a.listing_id,a.created,a.read_at,l.title,l.price_cents,l.city'+VISIBLE+' ORDER BY a.id DESC LIMIT 100',(uid,))],**summary(c,uid)}
def opportunities(c,Fault):
 if not OPPORTUNITY_SLOTS.acquire(blocking=False):raise Fault(503,'Radar ocupado; tente mais tarde')
 try:return _opportunities(c,Fault)
 finally:OPPORTUNITY_SLOTS.release()
def _opportunities(c,Fault):
 rs=c.execute('SELECT r.* FROM radar r JOIN radar_preferences p ON p.user_id=r.owner JOIN users u ON u.id=r.owner WHERE r.active=1 AND r.category IS NOT NULL AND p.opportunities=1 AND u.active=1').fetchall()
 if not rs:return {'categories':[],'minimum':5}
 ls=listings(c,Fault);bycat={}
 for l in ls:bycat.setdefault(l['category'],[]).append((l,tokens(l['title'])))
 groups={}
 for r in rs:
  q=tokens(r['query'])
  if q and not any(l['owner']!=r['owner'] and l['price_cents']<=r['budget_cents'] and q<=t for l,t in bycat.get(r['category'],[])):groups.setdefault(r['category'],set()).add(r['owner'])
 return {'categories':[{'category':cat,'band':'20+' if len(ids)>=20 else '10–19' if len(ids)>=10 else '5–9'} for cat,ids in sorted(groups.items()) if len(ids)>=5],'minimum':5}
def set_prefs(c,uid,d,Fault):
 if set(d)!={'alerts','opportunities'} or any(type(d[k]) is not bool for k in d):raise Fault(422,'Preferências inválidas')
 old=prefs(c,uid)
 if old==d:return {'ok':True}
 rate(c,uid,'preferences',20,Fault);c.execute('INSERT INTO radar_preferences VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET alerts=excluded.alerts,opportunities=excluded.opportunities',(uid,int(d['alerts']),int(d['opportunities'])))
 capacity(c,Fault)
 if d['alerts'] and not old['alerts']:backfill(c,uid,Fault)
 return {'ok':True}
def create(c,uid,query,budget,cat,Fault):
 q=canonical(query)
 if not q:raise Fault(422,'Digite termos de pesquisa')
 rate(c,uid,'create',15,Fault)
 for r in c.execute('SELECT id,query FROM radar WHERE owner=? AND active=1 AND budget_cents=? AND category IS ?',(uid,budget,cat)):
  if canonical(r['query'])==q:return r['id']
 if c.execute('SELECT count(*) FROM radar WHERE owner=?',(uid,)).fetchone()[0]>=100:raise Fault(422,'Limite de procuras')
 id=c.execute('INSERT INTO radar(owner,query,budget_cents,category) VALUES(?,?,?,?)',(uid,query,budget,cat)).lastrowid
 capacity(c,Fault);backfill(c,uid,Fault);return id
