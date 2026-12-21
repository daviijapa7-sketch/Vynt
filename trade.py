"""Transactional Trade Engine. All operations run in Store.dispatch's transaction.
No payment processing, escrow, automatic expiry, or implicit operator decisions.
"""
import hashlib, json, re, time

SCHEMA = '''
CREATE TABLE trade_variants(id INTEGER PRIMARY KEY AUTOINCREMENT,listing_id INTEGER NOT NULL REFERENCES listings(id),label TEXT NOT NULL,label_key TEXT NOT NULL,on_hand INTEGER NOT NULL CHECK(on_hand BETWEEN 0 AND 100000),revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>=1),UNIQUE(listing_id,label_key));
INSERT INTO trade_variants(listing_id,label,label_key,on_hand) SELECT id,'Padrão','padrao',1 FROM listings;
CREATE TABLE trade_offers(id INTEGER PRIMARY KEY AUTOINCREMENT,variant_id INTEGER NOT NULL REFERENCES trade_variants(id),listing_id INTEGER NOT NULL REFERENCES listings(id),buyer INTEGER NOT NULL REFERENCES users(id),seller INTEGER NOT NULL REFERENCES users(id),quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 1000),unit_cents INTEGER NOT NULL CHECK(unit_cents BETWEEN 1 AND 100000000000),listing_revision INTEGER NOT NULL,title TEXT NOT NULL,variant_label TEXT NOT NULL,proposer INTEGER NOT NULL REFERENCES users(id),state TEXT NOT NULL CHECK(state IN ('pending','reserved','declined','withdrawn','cancelled','completed')),revision INTEGER NOT NULL DEFAULT 1,buyer_vote TEXT NOT NULL DEFAULT '' CHECK(buyer_vote IN ('','cancel','complete')),seller_vote TEXT NOT NULL DEFAULT '' CHECK(seller_vote IN ('','cancel','complete')),created INTEGER NOT NULL,updated INTEGER NOT NULL,reserved_at INTEGER,CHECK(buyer!=seller),CHECK(proposer IN (buyer,seller)),CHECK(quantity*unit_cents<=100000000000));
CREATE UNIQUE INDEX trade_one_open ON trade_offers(buyer,variant_id) WHERE state IN ('pending','reserved');
CREATE INDEX trade_variant_state ON trade_offers(variant_id,state);
CREATE INDEX trade_buyer_state ON trade_offers(buyer,state,id);
CREATE INDEX trade_seller_state ON trade_offers(seller,state,id);
CREATE INDEX trade_listing_state ON trade_offers(listing_id,state);
CREATE TABLE trade_events(id INTEGER PRIMARY KEY AUTOINCREMENT,offer_id INTEGER NOT NULL REFERENCES trade_offers(id),revision INTEGER NOT NULL,actor INTEGER NOT NULL REFERENCES users(id),action TEXT NOT NULL,state TEXT NOT NULL,unit_cents INTEGER NOT NULL,quantity INTEGER NOT NULL,buyer_vote TEXT NOT NULL,seller_vote TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(offer_id,revision));
CREATE TABLE trade_stock_events(id INTEGER PRIMARY KEY AUTOINCREMENT,variant_id INTEGER NOT NULL REFERENCES trade_variants(id),actor INTEGER REFERENCES users(id),offer_id INTEGER REFERENCES trade_offers(id),action TEXT NOT NULL,on_hand INTEGER NOT NULL,reserved INTEGER NOT NULL,revision INTEGER NOT NULL,created INTEGER NOT NULL,UNIQUE(variant_id,revision));
INSERT INTO trade_stock_events(variant_id,actor,action,on_hand,reserved,revision,created) SELECT id,NULL,'migration',on_hand,0,revision,CAST(strftime('%s','now') AS INTEGER) FROM trade_variants;
CREATE TABLE trade_limits(user_id INTEGER NOT NULL REFERENCES users(id),kind TEXT NOT NULL,window INTEGER NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(user_id,kind));
CREATE VIEW trade_stock AS SELECT v.*,coalesce((SELECT sum(o.quantity) FROM trade_offers o WHERE o.variant_id=v.id AND o.state='reserved'),0) AS reserved FROM trade_variants v;
CREATE VIEW trade_available AS SELECT listing_id,sum(on_hand-reserved) AS available FROM trade_stock GROUP BY listing_id;
'''
# Executed separately because the body contains a semicolon.
TRIGGER = '''CREATE TRIGGER trade_default_variant AFTER INSERT ON listings BEGIN INSERT INTO trade_variants(listing_id,label,label_key,on_hand) VALUES(new.id,'Padrão','padrao',1); INSERT INTO trade_stock_events(variant_id,actor,action,on_hand,reserved,revision,created) SELECT id,new.owner,'initial',1,0,1,CAST(strftime('%s','now') AS INTEGER) FROM trade_variants WHERE listing_id=new.id AND label_key='padrao'; END'''
REQUIRED={'trade_variants','trade_offers','trade_events','trade_stock_events','trade_limits','trade_stock','trade_available','trade_default_variant','trade_one_open'}
MAX_OPEN=100
MAX_HISTORY=1000
MAX_VARIANTS=20
REVIEW_AFTER=48*3600
AVAILABLE_SQL="EXISTS(SELECT 1 FROM trade_stock av WHERE av.listing_id=l.id AND av.on_hand>av.reserved)"

def exact(d,fields,F):
 if set(d)!=set(fields):raise F(422,'Campos de negociação inválidos')
def integer(d,k,lo,hi,F):
 v=d.get(k)
 if type(v) is not int or not lo<=v<=hi:raise F(422,'Campo inválido: '+k)
 return v
def ident(d,k,F):return integer(d,k,1,999999999999999,F)
def amount(d,k,F):return integer(d,k,1,100000000000,F)
def now():return int(time.time())
def rate(c,uid,kind,limit,F):
 w=now()//3600;r=c.execute('SELECT window,count FROM trade_limits WHERE user_id=? AND kind=?',(uid,kind)).fetchone()
 if r and r[0]==w and r[1]>=limit:raise F(429,'Limite temporário de negociação')
 c.execute('INSERT INTO trade_limits VALUES(?,?,?,1) ON CONFLICT(user_id,kind) DO UPDATE SET count=CASE WHEN window=excluded.window THEN count+1 ELSE 1 END,window=excluded.window',(uid,kind,w))
def has_reservation(c,lid):return bool(c.execute("SELECT 1 FROM trade_offers WHERE listing_id=? AND state='reserved' LIMIT 1",(lid,)).fetchone())
def listing(c,lid,uid,F,owner=False):
 l=c.execute('SELECT l.*,u.active FROM listings l JOIN users u ON u.id=l.owner WHERE l.id=?',(lid,)).fetchone()
 if not l or (owner and (l['owner']!=uid or l['status']=='restricted')) or (not owner and l['owner']!=uid and (l['status']!='published' or not l['active'])):raise F(404,'Anúncio indisponível')
 return l
def stock(c,vid,F):
 v=c.execute('SELECT * FROM trade_stock WHERE id=?',(vid,)).fetchone()
 if not v:raise F(404,'Variante indisponível')
 if v['reserved']>v['on_hand']:raise F(409,'Estoque inconsistente; revisão necessária')
 return v
def public_stock(v,owner=False):
 r={'id':v['id'],'label':v['label'],'available':v['on_hand']-v['reserved']}
 if owner:r.update(on_hand=v['on_hand'],reserved=v['reserved'],revision=v['revision'])
 return r
def stock_event(c,vid,uid,action,F,oid=None,bump=True):
 if bump:c.execute('UPDATE trade_variants SET revision=revision+1 WHERE id=?',(vid,))
 v=stock(c,vid,F)
 c.execute('INSERT INTO trade_stock_events(variant_id,actor,offer_id,action,on_hand,reserved,revision,created) VALUES(?,?,?,?,?,?,?,?)',(vid,uid,oid,action,v['on_hand'],v['reserved'],v['revision'],now()))
def get_offer(c,oid,uid,F):
 o=c.execute('SELECT * FROM trade_offers WHERE id=? AND (buyer=? OR seller=?)',(oid,uid,uid)).fetchone()
 if not o:raise F(404,'Negociação indisponível')
 return o
def display(o,uid):
 return {k:o[k] for k in ('id','listing_id','variant_id','title','variant_label','quantity','unit_cents','state','revision','created','updated','reserved_at')}|{'role':'buyer' if o['buyer']==uid else 'seller','your_turn':o['proposer']!=uid and o['state']=='pending','your_vote':o['buyer_vote'] if o['buyer']==uid else o['seller_vote'],'other_vote':o['seller_vote'] if o['buyer']==uid else o['buyer_vote'],'review_due':o['state']=='reserved' and now()-o['reserved_at']>=REVIEW_AFTER}
def history(c,o,uid):
 return [dict(revision=e['revision'],actor='you' if e['actor']==uid else 'other',action=e['action'],state=e['state'],unit_cents=e['unit_cents'],quantity=e['quantity'],buyer_vote=e['buyer_vote'],seller_vote=e['seller_vote'],created=e['created']) for e in c.execute('SELECT * FROM trade_events WHERE offer_id=? ORDER BY revision',(o['id'],))]
def event(c,o,uid,action):
 c.execute('INSERT INTO trade_events(offer_id,revision,actor,action,state,unit_cents,quantity,buyer_vote,seller_vote,created) VALUES(?,?,?,?,?,?,?,?,?,?)',(o['id'],o['revision'],uid,action,o['state'],o['unit_cents'],o['quantity'],o['buyer_vote'],o['seller_vote'],now()))
def tradeable(c,o,F):
 l=c.execute('SELECT l.*,u.active FROM listings l JOIN users u ON u.id=l.owner WHERE l.id=?',(o['listing_id'],)).fetchone()
 if not l or l['owner']!=o['seller'] or l['status']!='published' or not l['active'] or not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(o['buyer'],)).fetchone():raise F(409,'Anúncio ou participante indisponível')
 if l['revision']!=o['listing_revision']:raise F(409,'Anúncio alterado; encerre esta proposta e crie outra')
 v=stock(c,o['variant_id'],F)
 if v['listing_id']!=l['id'] or v['on_hand']-v['reserved']<o['quantity']:raise F(409,'Estoque insuficiente')
 return v

def mutate(c,method,path,d,uid,key,F,textval,normalize,radar):
 if not re.fullmatch(r'[A-Za-z0-9_-]{16,100}',key):raise F(422,'Chave de operação obrigatória')
 route=method+' '+path;payload=hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=True).encode()).hexdigest()
 prev=c.execute('SELECT * FROM operations WHERE user_id=? AND key=?',(uid,key)).fetchone()
 if prev:
  if prev['route']!=route or prev['payload']!=payload:raise F(409,'Chave já utilizada com outros dados')
  return json.loads(prev['result'])
 result=_mutate(c,method,path,d,uid,F,textval,normalize,radar)
 c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(uid,key,route,payload,json.dumps(result)))
 return result

def _mutate(c,method,path,d,uid,F,textval,normalize,radar):
 m=re.fullmatch(r'/trade/listings/([1-9][0-9]{0,14})/variants',path)
 if m and method=='POST':
  exact(d,('label','on_hand'),F);lid=int(m[1]);listing(c,lid,uid,F,owner=True);label=textval(d,'label',80);label_key=normalize(' '.join(label.split()));quantity=integer(d,'on_hand',0,100000,F)
  if c.execute('SELECT count(*) FROM trade_variants WHERE listing_id=?',(lid,)).fetchone()[0]>=MAX_VARIANTS:raise F(409,'Limite de variantes')
  if c.execute('SELECT 1 FROM trade_variants WHERE listing_id=? AND label_key=?',(lid,label_key)).fetchone():raise F(409,'Variante já cadastrada')
  rate(c,uid,'stock',120,F);vid=c.execute('INSERT INTO trade_variants(listing_id,label,label_key,on_hand) VALUES(?,?,?,?)',(lid,label,label_key,quantity)).lastrowid
  stock_event(c,vid,uid,'create',F,bump=False);radar.on_listing(c,lid);return {'ok':True,'id':vid}
 m=re.fullmatch(r'/trade/variants/([1-9][0-9]{0,14})',path)
 if m and method=='PUT':
  exact(d,('revision','on_hand'),F);vid=int(m[1]);v=stock(c,vid,F);listing(c,v['listing_id'],uid,F,owner=True)
  if v['revision']!=ident(d,'revision',F):raise F(409,'Estoque alterado; atualize')
  quantity=integer(d,'on_hand',0,100000,F)
  if quantity<v['reserved']:raise F(409,'Estoque não pode ficar abaixo das reservas')
  if quantity==v['on_hand']:return {'ok':True,'id':vid,'revision':v['revision']}
  rate(c,uid,'stock',120,F);c.execute('UPDATE trade_variants SET on_hand=? WHERE id=?',(quantity,vid));stock_event(c,vid,uid,'adjust',F);radar.on_listing(c,v['listing_id']);return {'ok':True,'id':vid,'revision':v['revision']+1}
 if path=='/trade/offers' and method=='POST':
  exact(d,('listing_id','variant_id','quantity','unit_cents'),F);lid=ident(d,'listing_id',F);vid=ident(d,'variant_id',F);q=integer(d,'quantity',1,1000,F);price=amount(d,'unit_cents',F)
  if q*price>100000000000:raise F(422,'Total excede limite')
  l=listing(c,lid,uid,F);v=stock(c,vid,F)
  if l['owner']==uid or l['status']!='published' or not l['active'] or v['listing_id']!=lid:raise F(404,'Anúncio ou variante indisponível')
  if v['on_hand']-v['reserved']<q:raise F(409,'Estoque insuficiente')
  existing=c.execute("SELECT * FROM trade_offers WHERE buyer=? AND variant_id=? AND state IN ('pending','reserved')",(uid,vid)).fetchone()
  if existing:
   if existing['state']=='pending' and existing['proposer']==uid and existing['quantity']==q and existing['unit_cents']==price and existing['listing_revision']==l['revision']:return {'ok':True,'id':existing['id'],'revision':existing['revision']}
   raise F(409,'Já existe negociação aberta para esta variante')
  for col,who in (('buyer',uid),('seller',l['owner'])):
   if c.execute(f"SELECT count(*) FROM trade_offers WHERE {col}=? AND state IN ('pending','reserved')",(who,)).fetchone()[0]>=MAX_OPEN:raise F(409,'Limite de negociações abertas')
  if c.execute('SELECT count(*) FROM trade_offers WHERE buyer=?',(uid,)).fetchone()[0]>=MAX_HISTORY:raise F(409,'Limite histórico do piloto')
  rate(c,uid,'offer',30,F);t=now();oid=c.execute("INSERT INTO trade_offers(variant_id,listing_id,buyer,seller,quantity,unit_cents,listing_revision,title,variant_label,proposer,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,'pending',?,?)",(vid,lid,uid,l['owner'],q,price,l['revision'],l['title'],v['label'],uid,t,t)).lastrowid
  o=get_offer(c,oid,uid,F);event(c,o,uid,'propose');return {'ok':True,'id':oid,'revision':1}
 m=re.fullmatch(r'/trade/offers/([1-9][0-9]{0,14})',path)
 if not m or method!='PUT':raise F(404,'Rota inexistente')
 oid=int(m[1]);o=get_offer(c,oid,uid,F);action=d.get('action');rev=ident(d,'revision',F)
 if not isinstance(action,str):raise F(422,'Ação inválida')
 exact(d,('action','revision','unit_cents') if action=='counter' else ('action','revision'),F)
 if rev!=o['revision']:raise F(409,'Negociação alterada; atualize')
 new=o['state'];price=o['unit_cents'];proposer=o['proposer'];bv=o['buyer_vote'];sv=o['seller_vote'];reserved_at=o['reserved_at'];stock_action=None
 if new=='pending':
  if action=='withdraw' and proposer==uid:new='withdrawn'
  elif action=='decline' and proposer!=uid:new='declined'
  elif action in ('accept','counter') and proposer!=uid:
   tradeable(c,o,F)
   if action=='counter':
    price=amount(d,'unit_cents',F)
    if price*o['quantity']>100000000000 or price==o['unit_cents']:raise F(422,'Contraproposta inválida')
    if rev>=190:raise F(409,'Limite de contrapropostas; encerre a proposta')
    proposer=uid
   else:new='reserved';reserved_at=now();stock_action='reserve'
  else:raise F(409,'Ação incompatível com a proposta ou participante')
 elif new=='reserved':
  vote={'cancel':'cancel','complete':'complete','clear_vote':''}.get(action)
  if vote is None:raise F(409,'Reserva exige decisão das partes')
  mine=bv if uid==o['buyer'] else sv
  if mine==vote:return {'ok':True,'id':oid,'revision':rev,'state':new}
  if uid==o['buyer']:bv=vote
  else:sv=vote
  if bv==sv=='cancel':new='cancelled';stock_action='release'
  elif bv==sv=='complete':new='completed';stock_action='complete'
  if stock_action=='complete':
   v=stock(c,o['variant_id'],F)
   if v['on_hand']<o['quantity']:raise F(409,'Estoque inconsistente')
   c.execute('UPDATE trade_variants SET on_hand=on_hand-? WHERE id=?',(o['quantity'],v['id']))
 else:raise F(409,'Negociação encerrada')
 rate(c,uid,'action',120,F)
 c.execute('UPDATE trade_offers SET state=?,unit_cents=?,proposer=?,buyer_vote=?,seller_vote=?,reserved_at=?,updated=?,revision=revision+1 WHERE id=?',(new,price,proposer,bv,sv,reserved_at,now(),oid))
 fresh=get_offer(c,oid,uid,F);event(c,fresh,uid,action)
 if stock_action:stock_event(c,o['variant_id'],uid,stock_action,F,oid);radar.on_listing(c,o['listing_id'])
 return {'ok':True,'id':oid,'revision':fresh['revision'],'state':new}

def read(c,path,uid,F):
 if path=='/trade/panel':
  rows=c.execute("SELECT * FROM trade_offers WHERE buyer=? OR seller=? ORDER BY CASE WHEN state IN ('pending','reserved') THEN 0 ELSE 1 END,id DESC LIMIT 300",(uid,uid)).fetchall()
  return {'offers':[display(o,uid) for o in rows],'review_after_hours':48,'payment_verified':False}
 m=re.fullmatch(r'/trade/offers/([1-9][0-9]{0,14})',path)
 if m:
  o=get_offer(c,int(m[1]),uid,F);return {'offer':display(o,uid),'history':history(c,o,uid)}
 m=re.fullmatch(r'/trade/listings/([1-9][0-9]{0,14})',path)
 if m:
  l=listing(c,int(m[1]),uid,F);owner=l['owner']==uid
  vs=c.execute('SELECT * FROM trade_stock WHERE listing_id=? ORDER BY id',(l['id'],)).fetchall()
  if any(v['on_hand']<v['reserved'] for v in vs):raise F(409,'Estoque inconsistente')
  result={'id':l['id'],'title':l['title'],'price_cents':l['price_cents'],'owner':owner,'status':l['status'],'variants':[public_stock(v,owner) for v in vs]}
  if owner:result['stock_history']=[dict(e) for e in c.execute('SELECT e.variant_id,e.action,e.on_hand,e.reserved,e.revision,e.created,e.offer_id FROM trade_stock_events e JOIN trade_variants v ON v.id=e.variant_id WHERE v.listing_id=? ORDER BY e.id DESC LIMIT 100',(l['id'],))]
  return result
 raise F(404,'Rota inexistente')
