"""Seller-scoped Business Pro. Reads share the authenticated SQLite snapshot.
CRM metadata is private, never changes the Trade Engine or releases stock.
"""
import re,time
import trade
SCHEMA='''CREATE TABLE business_crm(seller INTEGER NOT NULL REFERENCES users(id),buyer INTEGER NOT NULL REFERENCES users(id),stage TEXT NOT NULL CHECK(stage IN ('new','followup','waiting','archived')),note TEXT NOT NULL CHECK(length(note)<=500),revision INTEGER NOT NULL CHECK(revision>=1),updated INTEGER NOT NULL,PRIMARY KEY(seller,buyer),CHECK(seller!=buyer));
CREATE INDEX business_review ON trade_offers(seller,state,reserved_at,id);
CREATE INDEX business_conversation_seller ON conversations(seller,buyer,id);
CREATE INDEX business_offer_contact ON trade_offers(seller,buyer,id);
CREATE INDEX business_listings_owner ON listings(owner,id);'''
REQUIRED={'business_crm','business_review','business_conversation_seller','business_offer_contact','business_listings_owner'}
STATES=('pending','reserved','completed','declined','withdrawn','cancelled')
STAGES=('new','followup','waiting','archived')
PAGE=20

def dashboard(c,uid):
 now=int(time.time()); cutoff=now-trade.REVIEW_AFTER
 states={s:{'count':0,'amount_cents':'0','units':0} for s in STATES}
 for r in c.execute('SELECT state,count(*) n,coalesce(sum(quantity*unit_cents),0) amount,coalesce(sum(quantity),0) units FROM trade_offers WHERE seller=? GROUP BY state',(uid,)):
  states[r['state']]={'count':r['n'],'amount_cents':str(r['amount']),'units':r['units']}
 listing_counts={s:0 for s in ('published','paused','restricted')}
 for r in c.execute('SELECT status,count(*) n FROM listings WHERE owner=? GROUP BY status',(uid,)):listing_counts[r['status']]=r['n']
 stock=dict(c.execute('SELECT count(*) variants,coalesce(sum(v.on_hand),0) physical,coalesce(sum(v.reserved),0) reserved,coalesce(sum(v.on_hand-v.reserved),0) available FROM trade_stock v JOIN listings l ON l.id=v.listing_id WHERE l.owner=?',(uid,)).fetchone())
 stock['published_available']=c.execute("SELECT coalesce(sum(v.on_hand-v.reserved),0) FROM trade_stock v JOIN listings l ON l.id=v.listing_id WHERE l.owner=? AND l.status='published'",(uid,)).fetchone()[0]
 if stock['available']<0 or c.execute('SELECT 1 FROM trade_stock v JOIN listings l ON l.id=v.listing_id WHERE l.owner=? AND v.reserved>v.on_hand LIMIT 1',(uid,)).fetchone():raise ValueError('Estoque inconsistente')
 reached=c.execute("SELECT count(*) FROM trade_offers WHERE seller=? AND reserved_at IS NOT NULL",(uid,)).fetchone()[0]
 due=c.execute("SELECT count(*) FROM trade_offers WHERE seller=? AND state='reserved' AND reserved_at<=?",(uid,cutoff)).fetchone()[0]
 turn=c.execute("SELECT count(*) FROM trade_offers WHERE seller=? AND state='pending' AND proposer!=seller",(uid,)).fetchone()[0]
 contacts=c.execute('SELECT count(*) FROM (SELECT buyer FROM trade_offers WHERE seller=? UNION SELECT buyer FROM conversations WHERE seller=?)',(uid,uid)).fetchone()[0]
 return {'as_of':now,'period':'all_time','payment_verified':False,'states':states,'funnel':{'created':sum(x['count'] for x in states.values()),'ever_reserved':reached,'completed':states['completed']['count']},'listings':listing_counts,'stock':stock,'review_due':due,'awaiting_seller':turn,'contacts':contacts,'review_after_hours':48}

def page_params(params,F,filters=()):
 if set(params)-({'page'}|set(filters)):raise F(422,'Parâmetros Business inválidos')
 p=params.get('page','1')
 if not re.fullmatch(r'[1-9][0-9]{0,5}',p):raise F(422,'Página inválida')
 return int(p)
def result(c,sql,args,page,convert=dict):
 total=c.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()[0]
 pages=max(1,(total+PAGE-1)//PAGE);page=min(page,pages)
 rows=c.execute(sql+' LIMIT ? OFFSET ?',(*args,PAGE,(page-1)*PAGE)).fetchall()
 return {'items':[convert(r) for r in rows],'page':page,'pages':pages,'total':total}

CONTACTS='''WITH links AS (SELECT buyer,id offer_id,NULL thread_id,updated touched FROM trade_offers WHERE seller=? UNION ALL SELECT t.buyer,NULL,t.id,coalesce((SELECT max(m.created) FROM messages m WHERE m.conversation_id=t.id),0) FROM conversations t WHERE t.seller=?), groups AS (SELECT buyer,min(offer_id) first_offer,max(offer_id) offer_id,min(thread_id) first_thread,max(thread_id) thread_id,max(touched) touched,count(offer_id) offers,count(thread_id) conversations FROM links GROUP BY buyer) SELECT g.*,coalesce(n.stage,'new') stage,coalesce(n.note,'') note,coalesce(n.revision,0) revision,n.updated FROM groups g LEFT JOIN business_crm n ON n.seller=? AND n.buyer=g.buyer'''
def contact_display(r):
 kind='conversation' if r['first_thread'] is not None else 'offer';ref=r['first_thread'] if kind=='conversation' else r['first_offer']
 return {'kind':kind,'ref':ref,'label':('Contato C-' if kind=='conversation' else 'Contato P-')+str(ref),'offer_id':r['offer_id'],'conversation_id':r['thread_id'],'offers':r['offers'],'conversations':r['conversations'],'stage':r['stage'],'note':r['note'],'revision':r['revision'],'updated':r['updated']}

def read(c,path,uid,params,F,radar):
 if path=='/business/dashboard':
  if params:raise F(422,'Parâmetros inválidos')
  try:return dashboard(c,uid)
  except ValueError:raise F(409,'Estoque inconsistente; revisão necessária')
 if path=='/business/opportunities':
  if params:raise F(422,'Parâmetros inválidos')
  return radar.opportunities(c,F)
 if path=='/business/inventory':
  p=page_params(params,F,('status',));status=params.get('status','all')
  if status not in ('all','published','paused','restricted'):raise F(422,'Filtro inválido')
  sql='SELECT l.id,l.title,l.status,count(v.id) variants,coalesce(sum(v.on_hand),0) physical,coalesce(sum(v.reserved),0) reserved,coalesce(sum(v.on_hand-v.reserved),0) available FROM listings l LEFT JOIN trade_stock v ON v.listing_id=l.id WHERE l.owner=?';args=[uid]
  if status!='all':sql+=' AND l.status=?';args.append(status)
  return result(c,sql+' GROUP BY l.id ORDER BY l.id DESC',args,p)
 if path in ('/business/deals','/business/review'):
  p=page_params(params,F,('state',) if path.endswith('deals') else ());state=params.get('state','all');args=[uid];sql='SELECT * FROM trade_offers WHERE seller=?'
  if path.endswith('review'):sql+=" AND state='reserved' AND reserved_at<=?";args.append(int(time.time())-trade.REVIEW_AFTER);order=' ORDER BY reserved_at,id'
  else:
   if state not in ('all',*STATES):raise F(422,'Filtro inválido')
   if state!='all':sql+=' AND state=?';args.append(state)
   order=" ORDER BY CASE WHEN state IN ('pending','reserved') THEN 0 ELSE 1 END,updated DESC,id DESC"
  return result(c,sql+order,args,p,lambda r:trade.display(r,uid))
 if path=='/business/crm':
  p=page_params(params,F,('stage',));stage=params.get('stage','all');args=[uid,uid,uid];sql=CONTACTS
  if stage not in ('all',*STAGES):raise F(422,'Filtro inválido')
  if stage!='all':sql+=" WHERE coalesce(n.stage,'new')=?";args.append(stage)
  return result(c,sql+' ORDER BY touched DESC,g.buyer DESC',args,p,contact_display)
 raise F(404,'Rota inexistente')

def mutate(c,method,path,d,uid,F,textval):
 m=re.fullmatch(r'/business/crm/(offer|conversation)/([1-9][0-9]{0,14})',path)
 if not m or method!='PUT':raise F(404,'Rota inexistente')
 table='trade_offers' if m[1]=='offer' else 'conversations'
 r=c.execute('SELECT buyer FROM '+table+' WHERE id=? AND seller=?',(int(m[2]),uid)).fetchone()
 if not r:raise F(404,'Contato indisponível')
 buyer=r['buyer'];trade.exact(d,('stage','note','revision'),F);rev=trade.integer(d,'revision',0,999999999999999,F)
 if d['stage'] not in STAGES or not isinstance(d['note'],str):raise F(422,'CRM inválido')
 note=d['note'];note=textval(d,'note',500) if note.strip() else ''
 if len(d['note'])>500 or any(ord(ch)<32 or 0xd800<=ord(ch)<=0xdfff for ch in d['note']):raise F(422,'Nota inválida')
 old=c.execute('SELECT revision FROM business_crm WHERE seller=? AND buyer=?',(uid,buyer)).fetchone()
 if rev!=(old[0] if old else 0):raise F(409,'Contato alterado; atualize')
 trade.rate(c,uid,'business_crm',120,F)
 c.execute('INSERT INTO business_crm VALUES(?,?,?,?,?,?) ON CONFLICT(seller,buyer) DO UPDATE SET stage=excluded.stage,note=excluded.note,revision=excluded.revision,updated=excluded.updated',(uid,buyer,d['stage'],note,rev+1,int(time.time())))
 return {'ok':True,'revision':rev+1}
