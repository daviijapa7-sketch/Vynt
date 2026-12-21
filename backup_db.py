"""Consistent SQLite backup; no overwrite, no upload. Contains sensitive user data."""
import argparse, os, sqlite3
from pathlib import Path
from server import APP_ID
from hardening import domain_issues

def verify(c):
 if c.execute('PRAGMA application_id').fetchone()[0]!=APP_ID or c.execute('PRAGMA user_version').fetchone()[0] not in (1,2,3,4,5,6,7,8,9,10):raise ValueError('Não é banco VYNT Alpha v1, v2, v3, v4, v5, v6, v7, v8, v9 ou v10')
 if c.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Banco inválido')
 issues=domain_issues(c)
 if issues:raise ValueError('Integridade comercial inválida: '+', '.join(issues))

def backup(src,dst):
 src=Path(src).resolve();dst=Path(dst).resolve()
 if not src.is_file():raise FileNotFoundError(src)
 fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
 try:
  a=sqlite3.connect(src.as_uri()+'?mode=ro',uri=True);b=sqlite3.connect(dst)
  try:
   verify(a);a.backup(b);verify(b)
  finally:a.close();b.close()
 except BaseException:
  dst.unlink(missing_ok=True);raise
 return dst
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('destination');a=p.parse_args();print(backup(a.source,a.destination))
