"""Read-only release check. Report categories, not personal records."""
import argparse, json, sqlite3
from pathlib import Path
from backup_db import verify
from hardening import domain_issues

def inspect(path):
    p=Path(path).resolve()
    with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
        c.execute('BEGIN')
        v=c.execute('PRAGMA user_version').fetchone()[0]
        try:verify(c)
        except (ValueError,sqlite3.Error):
            try:issues=domain_issues(c) if v>=4 else []
            except sqlite3.Error:issues=['schema_incomplete']
            return {'ok':False,'schema':v,'domain_issues':issues,'message':'Banco inconsistente; não restaurar nem publicar'}
        return {'ok':True,'schema':v,'domain_issues':[],'message':'Verificações locais; não substitui reconciliação de dados e auditoria independente'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('database');a=p.parse_args();r=inspect(a.database);print(json.dumps(r,ensure_ascii=False));raise SystemExit(0 if r['ok'] else 1)
