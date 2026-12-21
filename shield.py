"""Shield: separate moderation and review roles. Dispute outcomes are advisory only.
All HTTP transitions run in the existing BEGIN IMMEDIATE transaction.
"""
import re,time,hashlib,json
import trade
SCHEMA='''
CREATE TABLE shield_roles(user_id INTEGER PRIMARY KEY REFERENCES users(id),role TEXT NOT NULL CHECK(role IN ('moderator','reviewer')));
CREATE TABLE shield_role_events(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),old_role TEXT NOT NULL,new_role TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE shield_cases(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL CHECK(kind IN ('listing','trade')),target INTEGER NOT NULL,listing_id INTEGER NOT NULL REFERENCES listings(id),reporter INTEGER NOT NULL REFERENCES users(id),subject INTEGER NOT NULL REFERENCES users(id),reason TEXT NOT NULL,category TEXT NOT NULL,title TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('open','dismissed','restricted','appealed','upheld','restored','recommended','reviewed','reopened')),revision INTEGER NOT NULL DEFAULT 1,moderator INTEGER REFERENCES users(id),reviewer INTEGER REFERENCES users(id),decision TEXT NOT NULL DEFAULT '',appeal TEXT NOT NULL DEFAULT '',appeal_at INTEGER,prior_status TEXT,moderation_id INTEGER REFERENCES moderation(id),created INTEGER NOT NULL,updated INTEGER NOT NULL,CHECK(reporter!=subject));
CREATE UNIQUE INDEX shield_listing_open ON shield_cases(reporter,target) WHERE kind='listing' AND state IN ('open','restricted','appealed','reopened');
CREATE UNIQUE INDEX shield_trade_open ON shield_cases(target) WHERE kind='trade' AND state IN ('open','recommended');
CREATE INDEX shield_reporter ON shield_cases(reporter,id);
CREATE INDEX shield_subject ON shield_cases(subject,id);
CREATE INDEX shield_queue ON shield_cases(state,id);
CREATE TABLE shield_events(id INTEGER PRIMARY KEY AUTOINCREMENT,case_id INTEGER NOT NULL REFERENCES shield_cases(id),actor INTEGER NOT NULL REFERENCES users(id),actor_role TEXT NOT NULL,action TEXT NOT NULL,state TEXT NOT NULL,revision INTEGER NOT NULL,note TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(case_id,revision));
'''
TRIGGERS=[f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Shield audit is append-only'); END" for table in ('shield_events','shield_role_events') for op in ('UPDATE','DELETE')]
REQUIRED={'shield_roles','shield_role_events','shield_cases','shield_events','shield_listing_open','shield_trade_open','shield_queue','shield_reporter','shield_subject'}|{f'{t}_no_{o}' for t in ('shield_events','shield_role_events') for o in ('update','delete')}
CATEGORIES={'fraud','prohibited','misleading','abuse','other'}

def now():return int(time.time())
def reasonval(d,F):
 v=d.get('reason')
 if not isinstance(v,str) or not 1<=len(v.strip())<=1000 or any((ord(ch)<32 and ch not in '\n\t') or 0xd800<=ord(ch)<=0xdfff for ch in v):raise F(422,'Fundamentação inválida')
 return v.strip()
def role(c,uid):
 r=c.execute('SELECT role FROM shield_roles WHERE user_id=?',(uid,)).fetchone();return r[0] if r else 'member'
def assign(c,uid,new):
 if new not in ('member','moderator','reviewer'):raise ValueError('Função inválida')
 old=role(c,uid)
 if old==new:return
 if new=='member':c.execute('DELETE FROM shield_roles WHERE user_id=?',(uid,))
 else:c.execute('INSERT INTO shield_roles VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET role=excluded.role',(uid,new))
 c.execute('INSERT INTO shield_role_events(user_id,old_role,new_role,created) VALUES(?,?,?,?)',(uid,old,new,now()))
 c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
def record(c,x,uid,action,note='',actor_role=None):
 c.execute('INSERT INTO shield_events(case_id,actor,actor_role,action,state,revision,note,created) VALUES(?,?,?,?,?,?,?,?)',(x['id'],uid,actor_role or role(c,uid),action,x['state'],x['revision'],note,now()))
def case(c,id,F):
 x=c.execute('SELECT * FROM shield_cases WHERE id=?',(id,)).fetchone()
 if not x:raise F(404,'Caso indisponível')
 return x
def eligible(c,x,uid,r):
 if uid in (x['reporter'],x['subject']) or c.execute("SELECT 1 FROM shield_events WHERE case_id=? AND actor=? AND actor_role IN ('moderator','reviewer')",(x['id'],uid)).fetchone():return False
 if r=='moderator':return x['state'] in ('open','reopened') and uid!=x['moderator'] and uid!=x['reviewer']
 if r=='reviewer':return x['state'] in ('appealed','recommended') and uid!=x['moderator'] and uid!=x['reviewer']
 return False
def participant(x,uid):
 return uid==x['reporter'] or (uid==x['subject'] and (x['kind']=='trade' or x['moderation_id'] is not None))
def visible(c,x,uid,r):return participant(x,uid) or eligible(c,x,uid,r) or (r!='member' and uid not in (x['reporter'],x['subject']) and bool(c.execute("SELECT 1 FROM shield_events WHERE case_id=? AND actor=? AND actor_role IN ('moderator','reviewer')",(x['id'],uid)).fetchone()))
def view(c,x,uid,r,detail=False):
 staff=not participant(x,uid) and r!='member' and visible(c,x,uid,r)
 a={'id':x['id'],'kind':x['kind'],'title':x['title'],'state':x['state'],'revision':x['revision'],'created':x['created'],'updated':x['updated'],'category':x['category'] if staff or uid==x['reporter'] else None,'decision':x['decision'],'can_decide':eligible(c,x,uid,r),'can_appeal':x['kind']=='listing' and x['appeal_at'] is None and ((x['state']=='restricted' and uid==x['subject']) or (x['state']=='dismissed' and uid==x['reporter']))}
 if x['kind']=='trade':
  o=c.execute('SELECT state,reserved_at FROM trade_offers WHERE id=?',(x['target'],)).fetchone();a['trade_state']=o['state'];a['reserved_at']=o['reserved_at'];a['offer_id']=x['target']
 if staff or uid==x['reporter']:a['reason']=x['reason']
 if staff or (x['appeal_at'] is not None and ((x['moderation_id'] is not None and uid==x['subject']) or (x['moderation_id'] is None and uid==x['reporter']))):a['appeal']=x['appeal']
 if detail and staff:
  l=c.execute('SELECT title,category,condition,price_cents,status,revision FROM listings WHERE id=?',(x['listing_id'],)).fetchone();a['context']={'listing':dict(l)}
  if x['kind']=='trade':
   o=c.execute('SELECT state,quantity,unit_cents,buyer_vote,seller_vote,revision,reserved_at FROM trade_offers WHERE id=?',(x['target'],)).fetchone();a['context']['trade']=dict(o)
   a['context']['trade_history']=[dict(e) for e in c.execute('SELECT revision,action,state,unit_cents,quantity,buyer_vote,seller_vote,created FROM trade_events WHERE offer_id=? ORDER BY revision',(x['target'],))]
 if detail:
  a['history']=[{'revision':e['revision'],'action':e['action'],'state':e['state'],'created':e['created'],'actor':('you' if e['actor']==uid else ('staff' if e['actor_role'] in ('moderator','reviewer') and e['action'] not in ('report','appeal') else 'participant')),**({'actor_id':e['actor'],'actor_role':e['actor_role'],'note':e['note']} if staff else ({'note':e['note']} if e['action'] not in ('report','appeal') else {}))} for e in c.execute('SELECT * FROM shield_events WHERE case_id=? ORDER BY revision',(x['id'],))]
 return a

def read(c,path,uid,params,F):
 r=role(c,uid)
 if path=='/shield/panel':
  if set(params)-{'page','scope'}:raise F(422,'Filtro inválido')
  p=params.get('page','1');scope=params.get('scope','mine')
  if not re.fullmatch(r'[1-9][0-9]{0,5}',p) or scope not in ('mine','queue','handled'):raise F(422,'Filtro inválido')
  if scope!='mine' and r=='member':raise F(403,'Função insuficiente')
  if scope=='mine':where="reporter=? OR (subject=? AND (kind='trade' OR moderation_id IS NOT NULL))";args=(uid,uid)
  elif scope=='queue':
   states="('open','reopened')" if r=='moderator' else "('appealed','recommended')"
   where=f"state IN {states} AND reporter!=? AND subject!=? AND coalesce(moderator,0)!=? AND coalesce(reviewer,0)!=? AND NOT EXISTS(SELECT 1 FROM shield_events e WHERE e.case_id=shield_cases.id AND e.actor=? AND e.actor_role IN ('moderator','reviewer'))";args=(uid,)*5
  else:where="EXISTS(SELECT 1 FROM shield_events e WHERE e.case_id=shield_cases.id AND e.actor=? AND e.actor_role IN ('moderator','reviewer')) AND reporter!=? AND subject!=?";args=(uid,)*3
  n=c.execute('SELECT count(*) FROM shield_cases WHERE '+where,args).fetchone()[0];pages=max(1,(n+19)//20);p=min(int(p),pages)
  rows=c.execute('SELECT * FROM shield_cases WHERE '+where+' ORDER BY id DESC LIMIT 20 OFFSET ?',(*args,(p-1)*20)).fetchall()
  return {'role':r,'scope':scope,'page':p,'pages':pages,'total':n,'items':[view(c,x,uid,r) for x in rows]}
 m=re.fullmatch(r'/shield/cases/([1-9][0-9]{0,14})',path)
 if m and not params:
  x=case(c,int(m[1]),F)
  if not visible(c,x,uid,r):raise F(404,'Caso indisponível')
  return {'role':r,'case':view(c,x,uid,r,True)}
 raise F(404,'Rota inexistente')

def mutate(c,method,path,d,uid,key,F,textval,radar):
 if not re.fullmatch(r'[A-Za-z0-9_-]{16,100}',key):raise F(422,'Chave de operação obrigatória')
 route=method+' '+path;payload=hashlib.sha256(json.dumps(d,sort_keys=True,ensure_ascii=True).encode()).hexdigest()
 prev=c.execute('SELECT * FROM operations WHERE user_id=? AND key=?',(uid,key)).fetchone()
 if prev:
  if prev['route']!=route or prev['payload']!=payload:raise F(409,'Chave já utilizada com outros dados')
  return json.loads(prev['result'])
 result=_mutate(c,method,path,d,uid,F,textval,radar)
 c.execute('INSERT INTO operations VALUES(?,?,?,?,?)',(uid,key,route,payload,json.dumps(result)))
 return result

def _mutate(c,method,path,d,uid,F,textval,radar):
 r=role(c,uid);t=now()
 if path=='/shield/cases' and method=='POST':
  trade.exact(d,('kind','target','category','reason'),F);kind=d.get('kind');cat=d.get('category');target=trade.ident(d,'target',F);reason=reasonval(d,F)
  if kind not in ('listing','trade') or not isinstance(cat,str) or cat not in CATEGORIES:raise F(422,'Tipo ou categoria inválida')
  if kind=='listing':
   l=c.execute("SELECT * FROM listings WHERE id=? AND status='published' AND owner!=? AND EXISTS(SELECT 1 FROM users u WHERE u.id=listings.owner AND u.active=1)",(target,uid)).fetchone()
   # Retry also works after moderation; never returns another reporter's case.
   prev=c.execute("SELECT * FROM shield_cases WHERE kind='listing' AND target=? AND reporter=? AND state IN ('open','restricted','appealed','reopened')",(target,uid)).fetchone()
   if prev:
    if prev['reason']==reason and prev['category']==cat:return {'ok':True,'id':prev['id'],'revision':prev['revision']}
    raise F(409,'Já existe denúncia em andamento')
   if not l:raise F(404,'Anúncio indisponível')
   lid=target;subject=l['owner'];title=l['title']
  else:
   o=trade.get_offer(c,target,uid,F)
   prev=c.execute("SELECT * FROM shield_cases WHERE kind='trade' AND target=? AND state IN ('open','recommended')",(target,)).fetchone()
   if prev:
    if prev['reporter']==uid and prev['reason']==reason and prev['category']==cat:return {'ok':True,'id':prev['id'],'revision':prev['revision']}
    raise F(409,'Já existe revisão em andamento')
   if o['state']!='reserved':raise F(409,'Revisão exige reserva ativa')
   lid=o['listing_id'];subject=o['seller'] if uid==o['buyer'] else o['buyer'];title=o['title']
  if c.execute('SELECT count(*) FROM shield_cases WHERE reporter=? AND created>?',(uid,t-86400)).fetchone()[0]>=10:raise F(429,'Limite diário de denúncias')
  if c.execute("SELECT count(*) FROM shield_cases WHERE reporter=? AND state IN ('open','recommended','appealed','reopened')",(uid,)).fetchone()[0]>=20:raise F(409,'Limite de casos abertos')
  id=c.execute("INSERT INTO shield_cases(kind,target,listing_id,reporter,subject,reason,category,title,state,created,updated) VALUES(?,?,?,?,?,?,?,?,'open',?,?)",(kind,target,lid,uid,subject,reason,cat,title,t,t)).lastrowid
  record(c,case(c,id,F),uid,'report',reason,'member');return {'ok':True,'id':id,'revision':1}
 m=re.fullmatch(r'/shield/cases/([1-9][0-9]{0,14})',path)
 if not m or method!='PUT':raise F(404,'Rota inexistente')
 trade.exact(d,('action','revision','reason'),F);x=case(c,int(m[1]),F);action=d.get('action');rev=trade.ident(d,'revision',F);reason=reasonval(d,F)
 if not visible(c,x,uid,r):raise F(404,'Caso indisponível')
 if not isinstance(action,str):raise F(422,'Ação inválida')
 if rev!=x['revision']:raise F(409,'Caso alterado; atualize')
 id=x['id'];state=x['state'];values={}
 if action=='appeal':
  if not view(c,x,uid,r)['can_appeal']:raise F(403,'Recurso indisponível')
  if x['state']=='dismissed' and c.execute("SELECT 1 FROM shield_cases WHERE id!=? AND kind='listing' AND target=? AND reporter=? AND state IN ('open','restricted','appealed','reopened')",(id,x['target'],uid)).fetchone():raise F(409,'Já existe outra denúncia em andamento')
  values={'state':'appealed','appeal':reason,'appeal_at':t}
 else:
  if not eligible(c,x,uid,r):raise F(403,'Separação de responsabilidades ou função insuficiente')
  if r=='moderator' and x['kind']=='listing':
   if action not in ('dismiss','restrict'):raise F(422,'Ação inválida')
   values={'state':'dismissed' if action=='dismiss' else 'restricted','moderator':uid,'decision':reason}
   if action=='restrict':
    l=c.execute('SELECT status FROM listings WHERE id=?',(x['listing_id'],)).fetchone()
    if l['status']=='restricted':raise F(409,'Anúncio já restrito por outra decisão')
    mid=c.execute('INSERT INTO moderation(listing_id,reason,created) VALUES(?,?,?)',(x['listing_id'],reason,t)).lastrowid
    c.execute("UPDATE listings SET status='restricted',revision=revision+1 WHERE id=?",(x['listing_id'],))
    values.update(prior_status=l['status'],moderation_id=mid,appeal='',appeal_at=None)
  elif r=='moderator' and x['kind']=='trade':
   if action!='recommend':raise F(422,'Somente recomendação consultiva')
   values={'state':'recommended','moderator':uid,'decision':reason}
  elif r=='reviewer' and x['kind']=='trade':
   if action!='review':raise F(422,'Somente revisão consultiva')
   values={'state':'reviewed','reviewer':uid,'decision':reason}
  elif r=='reviewer' and x['kind']=='listing':
   if action=='uphold':values={'state':'upheld','reviewer':uid,'decision':reason}
   elif action=='overturn':
    if x['moderation_id'] is not None:
     latest=c.execute('SELECT max(id) FROM moderation WHERE listing_id=?',(x['listing_id'],)).fetchone()[0]
     l=c.execute('SELECT status FROM listings WHERE id=?',(x['listing_id'],)).fetchone()
     if latest!=x['moderation_id'] or l['status']!='restricted' or x['prior_status'] not in ('paused','published'):raise F(409,'Restrição não pertence a este caso')
     c.execute('UPDATE listings SET status=?,revision=revision+1 WHERE id=?',(x['prior_status'],x['listing_id']))
     if x['prior_status']=='published':radar.on_listing(c,x['listing_id'])
     values={'state':'restored','reviewer':uid,'decision':reason}
    else:values={'state':'reopened','reviewer':uid,'decision':reason}
   else:raise F(422,'Ação inválida')
  else:raise F(403,'Ação indisponível')
 c.execute('UPDATE shield_cases SET '+','.join(k+'=?' for k in values)+',revision=revision+1,updated=? WHERE id=?',(*values.values(),t,id))
 fresh=case(c,id,F);record(c,fresh,uid,action,reason,'member' if action=='appeal' else r)
 return {'ok':True,'id':id,'revision':fresh['revision'],'state':fresh['state']}
