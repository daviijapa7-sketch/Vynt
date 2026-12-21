"""Run locally as trusted operator in private terminal; never capture output."""
import argparse, base64, getpass, secrets, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from server import Store,emailval
from infrastructure import secret
from admin_mfa import enroll
p=argparse.ArgumentParser();p.add_argument('database');p.add_argument('email');p.add_argument('key_file');a=p.parse_args()
if not sys.stdin.isatty() or not sys.stdout.isatty():raise SystemExit('Terminal privado interativo obrigatório')
store=Store(a.database);email=emailval({'email':a.email});key=secret(a.key_file).encode();seed=secrets.token_bytes(20)
print('Configure no autenticador: TOTP, SHA-1, 6 dígitos, 30 segundos. Não registre esta chave em logs.')
print(base64.b32encode(seed).decode());code=getpass.getpass('Código atual do autenticador: ')
if input('Confirme ENROLAR para revogar sessões anteriores: ')!='ENROLAR':raise SystemExit('Cancelado')
enroll(store,email,key,seed,code);print('Fator configurado. Use um novo código no próximo intervalo para entrar.')
