"""Run as deployment operator; never overwrite existing secret files."""
import os, secrets
from pathlib import Path
from cryptography.fernet import Fernet
os.umask(0o077)
root=Path(__file__).resolve().parent.parent/'secrets';root.mkdir(mode=0o700,exist_ok=True)
if root.stat().st_mode&0o077:raise SystemExit('Diretório de segredos precisa de permissão 0700')
for name,value in [('mail-key',Fernet.generate_key().decode()),('metrics-key',secrets.token_urlsafe(48)),('mfa-key',Fernet.generate_key().decode())]:
 p=root/name
 if p.exists():continue
 fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:f.write(value+'\n')
print('Chaves geradas ou preservadas; nenhum valor exibido. Ajuste proprietário 10001:10001 para Compose.')
