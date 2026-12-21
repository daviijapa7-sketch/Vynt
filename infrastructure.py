"""Production entrypoint, bounded telemetry, durable queue worker and offline recovery."""
import argparse, collections, hashlib, json, logging, os, re, shutil, smtplib, sqlite3, ssl, stat, time, urllib.request
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlsplit
import uvicorn
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from server import Store, create_app, APP_ID
from outbox import DurableMailer
from hardening import singleton_headers, require_release_dependencies
from backup_db import backup, verify
import privacy
import admin_mfa
LOG=logging.getLogger('vynt.ops')
def secret(path):
 p=Path(path);s=p.stat()
 if not stat.S_ISREG(s.st_mode) or s.st_mode&0o077:raise ValueError('Segredo deve ser arquivo privado (0600/0400)')
 value=p.read_text().strip()
 if not value:raise ValueError('Segredo vazio')
 return value

def settings():
 origin=os.environ['VYNT_ORIGIN'];u=urlsplit(origin)
 if u.scheme!='https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or u.port or u.netloc!=u.hostname or not re.fullmatch(r'[a-z0-9.-]+',u.hostname) or '.' not in u.hostname:raise ValueError('VYNT_ORIGIN deve ser https://dominio sem porta ou caminho')
 if os.getenv('VYNT_DOMAIN') and os.environ['VYNT_DOMAIN']!=u.hostname:raise ValueError('Domínio Caddy difere da origem')
 db=Path(os.environ['VYNT_DB'])
 if not db.is_absolute() or not db.parent.is_dir():raise ValueError('Diretório persistente obrigatório')
 if os.environ.get('VYNT_SMTP_HOST'):
  for k in ('VYNT_SMTP_FROM','VYNT_SMTP_USER','VYNT_SMTP_PASSWORD_FILE','VYNT_MAIL_KEY_FILE'):
   if not os.environ.get(k):raise ValueError('SMTP incompleto')
  secret(os.environ['VYNT_SMTP_PASSWORD_FILE']);mailer=DurableMailer(secret(os.environ['VYNT_MAIL_KEY_FILE']).encode())
  port=int(os.getenv('VYNT_SMTP_PORT','465'))
  if not 1<=port<=65535:raise ValueError('Porta SMTP inválida')
 else:mailer=None
 return db,origin,mailer

def smtp_transport(email,purpose,code):
 msg=EmailMessage();msg['From']=os.environ['VYNT_SMTP_FROM'];msg['To']=email;msg['Subject']='VYNT — código de segurança';msg.set_content('Finalidade: '+{'register':'cadastro','reset':'recuperação de senha','verify':'verificação de e-mail'}[purpose]+'\nCódigo válido por até 15 minutos:\n'+code+'\nSe não solicitou, ignore. Não compartilhe.')
 with smtplib.SMTP_SSL(os.environ['VYNT_SMTP_HOST'],int(os.getenv('VYNT_SMTP_PORT','465')),context=ssl.create_default_context(),timeout=5) as smtp:
  smtp.login(os.environ['VYNT_SMTP_USER'],secret(os.environ['VYNT_SMTP_PASSWORD_FILE']))
  if smtp.send_message(msg):raise RuntimeError('Destinatário recusado')

def ready(db,min_free=64*1024*1024):
 try:
  if not Path(db).is_file() or shutil.disk_usage(Path(db).parent).free<min_free:return False
  with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro',uri=True,timeout=1) as c:
   return c.execute('PRAGMA application_id').fetchone()[0]==APP_ID and c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT count(*) FROM mail_stats').fetchone()[0]==1
 except (OSError,sqlite3.Error):return False

class OperationalApp:
 def __init__(self,db,origin,mailer=None,metrics_key=None,mfa_key=None,require_mfa=False):
  self.app=create_app(db,origin,mailer,mfa_key,require_mfa);self.db=Path(db);self.host=urlsplit(origin).netloc;self.metrics_key=metrics_key;self.counts=collections.Counter();self.duration=0
 async def __call__(self,scope,receive,send):
  if scope['type']!='http':return await self.app(scope,receive,send)
  started=time.monotonic();status=500;sent=False;path=scope['path'];headers=dict(scope['headers']);method=scope['method']
  async def tracked(message):
   nonlocal status,sent
   if message['type']=='http.response.start':status=message['status'];sent=True
   await send(message)
  async def result(payload,code=200):
   return await JSONResponse(payload,status_code=code,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})(scope,receive,tracked)
  try:
   if not singleton_headers(scope['headers']) or headers.get(b'host',b'').decode('latin1')!=self.host:return await result({'error':'Host inválido'},400)
   if path in ('/health/live','/health/ready'):
    if method!='GET':return await result({'error':'Método inválido'},405)
    ok=path.endswith('/live') or await run_in_threadpool(ready,self.db)
    return await result({'status':'ok' if ok else 'unavailable'},200 if ok else 503)
   if scope.get('scheme')!='https':return await result({'error':'HTTPS obrigatório'},400)
   if path=='/ops/metrics':
    import hmac
    if method!='GET' or not self.metrics_key or not hmac.compare_digest(headers.get(b'authorization',b''),b'Bearer '+self.metrics_key.encode()):return await result({'error':'Não encontrado'},404)
    return await result({'requests_by_status':dict(self.counts),'duration_ms_total':round(self.duration),'mail':await run_in_threadpool(mail_status,self.db)})
   if path.startswith('/ops/'):return await result({'error':'Não encontrado'},404)
   return await self.app(scope,receive,tracked)
  except Exception:
   LOG.error('Falha interna HTTP; detalhes omitidos')
   if not sent:return await result({'error':'Falha interna'},500)
  finally:
   elapsed=(time.monotonic()-started)*1000;self.counts[str(status)]+=1;self.duration+=elapsed
   # No URLs, headers, emails, IPs, payloads or exception text.
   LOG.info(json.dumps({'event':'http','status':status,'ms':round(elapsed,2),'method':method if method in ('GET','POST','PUT','DELETE','HEAD','OPTIONS') else 'other'}))

def mail_status(db):
 with sqlite3.connect(db,timeout=2) as c:
  accepted,retries,failed,heartbeat=c.execute('SELECT accepted,retries,failed,heartbeat FROM mail_stats WHERE id=1').fetchone();pending=c.execute('SELECT count(*) FROM mail_outbox').fetchone()[0]
 return {'pending':pending,'smtp_accepted':accepted,'retries':retries,'failed':failed,'worker_heartbeat':heartbeat}

def checksum(path):
 with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def snapshot(db,dest):
 dest=Path(dest);dest.mkdir(mode=0o700,parents=True,exist_ok=True)
 if dest.stat().st_mode&0o077:raise ValueError('Diretório de backup deve ser privado (0700)')
 name='vynt-'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+os.urandom(4).hex()+'.db';p=backup(db,dest/name)
 with p.open('rb') as f:os.fsync(f.fileno())
 fd=os.open(str(p)+'.sha256',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:f.write(checksum(p)+'  '+p.name+'\n');f.flush();os.fsync(f.fileno())
 fd=os.open(dest,os.O_RDONLY);os.fsync(fd);os.close(fd)
 return p

def restore(src,dst,expected):
 src=Path(src);dst=Path(dst)
 if not re.fullmatch('[0-9a-f]{64}',expected) or checksum(src)!=expected:raise ValueError('Hash inválido')
 if any(Path(str(dst)+s).exists() for s in ('','-wal','-shm','-journal')):raise FileExistsError('Restauração exige destino novo, offline')
 p=backup(src,dst)
 try:
  # Check the source again, then migrate and invalidate restored credentials/tokens.
  if checksum(src)!=expected:raise ValueError('Origem alterada')
  st=Store(p)
  with st.conn() as c:
   c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM sessions');admin_mfa.restore_reset(c);c.execute('DELETE FROM identity_tokens');c.execute('DELETE FROM mail_outbox');c.execute('UPDATE mail_stats SET heartbeat=0')
  with sqlite3.connect(p) as c:verify(c)
  return p
 except BaseException:
  for s in ('','-wal','-shm','-journal'):Path(str(p)+s).unlink(missing_ok=True)
  raise

def main():
 os.umask(0o077);logging.basicConfig(level=logging.INFO,format='%(message)s')
 p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
 for cmd in ('serve','worker','status','health','maintenance'):sub.add_parser(cmd)
 a=sub.add_parser('backup');a.add_argument('directory');a=sub.add_parser('restore');a.add_argument('source');a.add_argument('destination');a.add_argument('sha256');args=p.parse_args()
 if args.cmd=='restore':print(restore(args.source,args.destination,args.sha256));return
 db,origin,mailer=settings()
 if args.cmd=='serve':
  require_release_dependencies()
  key=secret(os.environ['VYNT_METRICS_KEY_FILE']) if os.getenv('VYNT_METRICS_KEY_FILE') else None
  if key and len(key)<32:raise ValueError('Chave de métricas curta')
  proxy=os.getenv('VYNT_TRUSTED_PROXY','172.29.91.2')
  import ipaddress;ipaddress.ip_address(proxy)
  mfa_key=secret(os.environ['VYNT_MFA_KEY_FILE']).encode()
  uvicorn.run(OperationalApp(db,origin,mailer,key,mfa_key,True),host='0.0.0.0',port=8000,workers=1,proxy_headers=True,forwarded_allow_ips=proxy,access_log=False,limit_concurrency=48,timeout_keep_alive=5,log_level='warning')
 elif args.cmd=='worker':
  require_release_dependencies()
  if mailer is None:
   LOG.warning('SMTP desativado; worker ocioso');return
  st=Store(db,mailer)
  while True:
   result='idle'
   try:
    result=mailer.work_once(st,smtp_transport)
    if result!='idle':LOG.info(json.dumps({'event':'mail','result':result}))
   except sqlite3.Error:LOG.warning('Fila indisponível temporariamente')
   time.sleep(0.2 if result=='accepted' else 2)
 elif args.cmd=='status':
  m=mail_status(db);print(json.dumps({'ready':ready(db),'mail_configured':mailer is not None,'worker_fresh':bool(mailer and 0<=int(time.time())-m['worker_heartbeat']<120),'mail':m}))
 elif args.cmd=='health':
  req=urllib.request.Request('http://127.0.0.1:8000/health/ready',headers={'Host':urlsplit(origin).netloc});urllib.request.urlopen(req,timeout=3).close()
 elif args.cmd=='maintenance':print(json.dumps(privacy.retention(Store(db))))
 else:print(snapshot(db,args.directory))
if __name__=='__main__':main()
