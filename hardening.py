"""Beta B1 operational controls; schema unchanged."""
import re
from importlib.metadata import version

def reserve_attempt(c,table,buckets,window):
    if table not in ('login_limits','identity_limits'):raise ValueError('Tabela inválida')
    for key,cap in buckets:
        row=c.execute(f'SELECT window,count FROM {table} WHERE key=?',(key,)).fetchone()
        if row and row[0]==window and row[1]>=cap:return False
        c.execute(f'INSERT INTO {table} VALUES(?,?,1) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN window=excluded.window THEN count+1 ELSE 1 END,window=excluded.window',(key,window))
    return True

def singleton_headers(headers):
    seen=set()
    for key,_ in headers:
        key=key.lower()
        if key in (b'host',b'origin',b'content-length',b'content-type',b'authorization',b'x-widget-csrf',b'idempotency-key',b'sec-fetch-site',b'cookie'):
            if key in seen:return False
            seen.add(key)
    return True

RELEASE_FLOORS={'starlette':(1,10,0),'Pillow':(13,0,0),'cryptography':(51,0,1)}
def require_release_dependencies():
    # Selected candidate versions, not a complete advisory database or compatibility test.
    outdated=[]
    for name,floor in RELEASE_FLOORS.items():
        installed=version(name)
        if not re.fullmatch(r'\d+\.\d+\.\d+',installed) or tuple(map(int,installed.split('.')))<floor:
            outdated.append(name+' '+installed)
    if outdated:
        raise RuntimeError('PUBLICAÇÃO BLOQUEADA: atualizar e homologar requirements-production.txt: '+', '.join(outdated))

def domain_issues(c):
    if c.execute('PRAGMA user_version').fetchone()[0]<4:return []
    rules={
      'over_reserved': 'SELECT 1 FROM trade_stock WHERE reserved>on_hand LIMIT 1',
      'offer_listing_mismatch': 'SELECT 1 FROM trade_offers o JOIN trade_variants v ON v.id=o.variant_id JOIN listings l ON l.id=o.listing_id WHERE v.listing_id!=o.listing_id OR l.owner!=o.seller LIMIT 1',
      'reserved_timestamp_missing': "SELECT 1 FROM trade_offers WHERE state IN ('reserved','completed','cancelled') AND reserved_at IS NULL LIMIT 1",
      'offer_history_mismatch': 'SELECT 1 FROM trade_offers o WHERE NOT EXISTS (SELECT 1 FROM trade_events e WHERE e.offer_id=o.id AND e.revision=o.revision AND e.state=o.state AND e.unit_cents=o.unit_cents AND e.quantity=o.quantity AND e.buyer_vote=o.buyer_vote AND e.seller_vote=o.seller_vote) LIMIT 1',
      'stock_history_mismatch': 'SELECT 1 FROM trade_stock v WHERE NOT EXISTS (SELECT 1 FROM trade_stock_events e WHERE e.variant_id=v.id AND e.revision=v.revision AND e.on_hand=v.on_hand AND e.reserved=v.reserved) LIMIT 1',
    }
    issues=[name for name,sql in rules.items() if c.execute(sql).fetchone()]
    if c.execute('PRAGMA user_version').fetchone()[0]>=10:
        from admin_mfa import REQUIRED
        from server import normalize
        required=REQUIRED|{'catalog_search','catalog_search_invalidate','catalog_status_category_price','catalog_status_category_id'}
        if not required<={r[0] for r in c.execute('SELECT name FROM sqlite_master')}:return issues+['schema_v10_incomplete']
        if c.execute('SELECT 1 FROM admin_mfa a LEFT JOIN shield_roles r ON r.user_id=a.user_id WHERE r.user_id IS NULL LIMIT 1').fetchone():issues.append('mfa_factor_without_admin')
        if c.execute('SELECT 1 FROM admin_mfa_sessions p JOIN sessions s ON s.token=p.token LEFT JOIN admin_mfa a ON a.user_id=s.user_id LEFT JOIN shield_roles r ON r.user_id=s.user_id WHERE a.user_id IS NULL OR r.user_id IS NULL LIMIT 1').fetchone():issues.append('mfa_proof_invalid')
        for row in c.execute('SELECT cs.search_text,l.title,l.category,l.city FROM catalog_search cs JOIN listings l ON l.id=cs.listing_id'):
            if row[0]!=normalize(row[1]+' '+row[2]+' '+row[3]):issues.append('catalog_search_mismatch');break
    return issues
