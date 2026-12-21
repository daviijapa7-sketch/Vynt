from unittest.mock import patch
from importlib.metadata import version
from hardening import RELEASE_FLOORS, require_release_dependencies
from pathlib import Path
import tempfile, sqlite3
from server import Store
from audit_db import inspect
old={'starlette':'0.50.0','Pillow':'12.3.0','cryptography':'46.0.4'}
candidate={n:'.'.join(map(str,v)) for n,v in RELEASE_FLOORS.items()}
count=0
def check(name,v):
 global count
 assert v,name
 print('PASS',name);count+=1
for name in old:
 versions=candidate|{name:old[name]}
 with patch('hardening.version',side_effect=lambda n:versions[n]):
  try:require_release_dependencies();raise AssertionError('gate aberto')
  except RuntimeError as e:check('Gate bloqueia '+name+' isoladamente',name in str(e))
with patch('hardening.version',side_effect=lambda n:candidate[n]):
 require_release_dependencies();check('Versões candidatas passam condição de versão simulada',True)
try:
 require_release_dependencies();print('INFO: versões locais satisfazem piso; ainda requer SCA e homologação')
except RuntimeError as e:check('Gate real recusa versões locais antigas',all(n in str(e) for n in old if version(n)==old[n]))
with tempfile.TemporaryDirectory() as t:
 p=Path(t)/'test.db';s=Store(p);s.add_user('test@example.test','temporary-test-password')
 with s.conn() as c:c.execute("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(1,'Synthetic',100,'Palmas','Casa','Novo')")
 check('Auditoria somente leitura aprova banco consistente',inspect(p)['ok'])
 with s.conn() as c:c.execute('UPDATE trade_variants SET on_hand=2')
 check('Auditoria rejeita divergência de estoque e histórico',inspect(p)['domain_issues']==['stock_history_mismatch'] and not inspect(p)['ok'])
print('TOTAL',count)
