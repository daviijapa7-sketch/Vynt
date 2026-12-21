"""Real Nginx/TLS + Uvicorn subprocess rehearsal, exclusively synthetic loopback.
Not a Docker/Caddy test. Historical dependency floor is NOT relaxed in production.
"""
import base64, collections, concurrent.futures, hashlib, http.client, io, json, os, random, shutil, socket, ssl, statistics, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PIL import Image, ImageDraw
from cryptography.fernet import Fernet
from server import Store,PH
from infrastructure import snapshot,restore,checksum
from hardening import domain_issues
import admin_mfa,media

COUNT=0

def check(label,ok):
 global COUNT
 if not ok:raise AssertionError(label)
 COUNT+=1;print('PASS',label,flush=True)

def freeport():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def fixture(i):
 rng=random.Random(913+i);im=Image.frombytes('RGB',(640,480),rng.randbytes(640*480*3));d=ImageDraw.Draw(im);d.rectangle((60,80,580,400),fill=(30+i*8%200,40,90));d.ellipse((190,115,450,365),fill=(230,180,90));out=io.BytesIO();im.save(out,format='JPEG',quality=87);return base64.b64encode(out.getvalue()).decode()

def stats(rows,elapsed):
 vals=sorted(r[2] for r in rows);return {'requests':len(rows),'seconds':round(elapsed,3),'rps':round(len(rows)/elapsed,2),'p50_ms':round(statistics.median(vals),2),'p95_ms':round(vals[max(0,__import__('math').ceil(.95*len(vals))-1)],2),'max_ms':round(max(vals),2),'status':dict(collections.Counter(str(r[1]) for r in rows))}

if __name__=='__main__':
 if not shutil.which('nginx'):raise SystemExit('Nginx não disponível; sem teste de proxy')
 outdir=Path(os.environ.get('VYNT_CERT_OUTPUT',ROOT/'certification/local'));outdir.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='vynt-b3-proxy-') as td:
  d=Path(td);uid=10001 if os.geteuid()==0 else os.geteuid();gid=10001 if os.geteuid()==0 else os.getegid();children=[]
  pw='synthetic-password-only-B3!';pilot='synthetic-pilot-only-B3!';db=d/'catalog.db';mfa_key=Fernet.generate_key();(d/'mfa-key').write_bytes(mfa_key);(d/'mfa-key').chmod(0o600)
  s=Store(db,mfa_key=mfa_key,require_mfa=True);seed=b'B3certificationONLY!';assert len(seed)==20
  hashed=PH.hash(pw);processed=[media.process(fixture(i)) for i in range(16)]
  with s.conn() as c:
   for i in range(24):
    owner=c.execute('INSERT INTO users(email,password) VALUES(?,?)',(f'cert{i}@example.test',hashed)).lastrowid
    c.executemany('INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(?,?,?,?,?,?)',[(owner,f'{["Produto sintético","Câmera usada","Cafeteira","Notebook"][j%4]} {i:02d} {j:03d}',10000+i*100+j,['Palmas','São Luís','Belém'][j%3],['Casa','Eletrônicos','Moda'][j%3],'Novo') for j in range(100)])
   for j,lid in enumerate(range(1,2401,5)):
    large,thumb,w,h,sha=processed[j%16];c.execute('INSERT INTO photos(listing_id,jpeg,thumb,width,height,sha) VALUES(?,?,?,?,?,?)',(lid,large,thumb,w,h,sha))
   sids=[r[0] for r in c.execute('SELECT id FROM listings')]
   for lid in sids:s.refresh_search(c,lid)
   nbytes=c.execute('SELECT sum(length(jpeg)+length(thumb)) FROM photos').fetchone()[0]
  s.set_role('cert23@example.test','moderator');prior=int(time.time())//30-2;admin_mfa.enroll(s,'cert23@example.test',mfa_key,seed,admin_mfa.totp(seed,prior),now=prior*30)
  with s.conn() as c:check('Catálogo representativo, fotos e invariantes',len(sids)==2400 and c.execute('SELECT count(*) FROM photos').fetchone()[0]==480 and not domain_issues(c))
  cert=d/'cert.pem';key=d/'key.pem';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
  password_hash=subprocess.check_output(['openssl','passwd','-apr1','-stdin'],input=(pilot+'\n').encode()).decode().strip();(d/'htpasswd').write_text('pilot:'+password_hash+'\n');(d/'htpasswd').chmod(0o600)
  front=freeport();back=freeport();origin=f'https://127.0.0.1:{front}';host=f'127.0.0.1:{front}';auth='Basic '+base64.b64encode(('pilot:'+pilot).encode()).decode();ctx=ssl.create_default_context(cafile=str(cert))
  config=f'''daemon off; worker_processes 1; pid {d}/nginx.pid; error_log {d}/nginx-error.log warn;
events {{ worker_connections 1024; }}
http {{ access_log off; client_body_temp_path {d}/body; proxy_temp_path {d}/proxy; fastcgi_temp_path {d}/fastcgi; uwsgi_temp_path {d}/uwsgi; scgi_temp_path {d}/scgi;
server {{ listen 127.0.0.1:{front} ssl; server_name localhost; ssl_certificate {cert}; ssl_certificate_key {key}; ssl_protocols TLSv1.2 TLSv1.3; client_max_body_size 5m;
location ~ ^/(ops|health)/ {{ return 404; }}
location / {{ auth_basic "VYNT synthetic pilot"; auth_basic_user_file {d}/htpasswd; proxy_pass http://127.0.0.1:{back}; proxy_http_version 1.1; proxy_set_header Host $http_host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Forwarded-For $remote_addr; proxy_set_header X-Forwarded-Host $host; proxy_set_header Authorization ""; proxy_set_header Connection ""; }}
}} }}'''
  (d/'nginx.conf').write_text(config)
  if os.geteuid()==0:
   for p in [d,*d.iterdir()]:os.chown(p,uid,gid)
  def launch(args,name):
   kwargs={'user':uid,'group':gid,'extra_groups':[]} if os.geteuid()==0 else {}
   f=(d/(name+'.log')).open('wb');p=subprocess.Popen(args,stdout=f,stderr=subprocess.STDOUT,cwd=ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},**kwargs);f.close();children.append(p);return p
  def stop(p):
   if p.poll() is None:
    p.terminate()
    try:p.wait(10)
    except subprocess.TimeoutExpired:p.kill();p.wait()
  def start_backend(path):
   # Deliberately isolated rehearsal of installed dependencies, not the production CLI.
   script='import os,sys,uvicorn; from infrastructure import OperationalApp; from pathlib import Path; print("UID",os.geteuid(),"CODE_WRITABLE",os.access(os.getcwd(),os.W_OK),flush=True); uvicorn.run(OperationalApp(sys.argv[1],sys.argv[2],mfa_key=Path(sys.argv[4]).read_bytes(),require_mfa=True),host="127.0.0.1",port=int(sys.argv[3]),workers=1,proxy_headers=True,forwarded_allow_ips="127.0.0.1",access_log=False,limit_concurrency=48,log_level="warning")'
   p=launch([sys.executable,'-c',script,str(path),origin,str(back),str(d/'mfa-key')],'backend');wait_backend(p);return p
  def wait_backend(p):
   for _ in range(120):
    try:
     h=http.client.HTTPConnection('127.0.0.1',back,timeout=1);h.request('GET','/health/ready',headers={'Host':host});r=h.getresponse();r.read();h.close()
     if r.status==200:return
    except OSError:pass
    if p.poll() is not None:raise RuntimeError('backend encerrou: '+(d/'backend.log').read_text()[-1000:])
    time.sleep(.05)
   raise RuntimeError('backend indisponível')
  class Client:
   def __init__(self):self.cookie='';self.csrf=''
   def call(self,path,method='GET',data=None,headers=None,authorized=True,api=True,context=ctx):
    conn=http.client.HTTPSConnection('127.0.0.1',front,context=context,timeout=20)
    try:
     h={'Origin':origin,'Content-Type':'application/json','X-Widget-CSRF':self.csrf,'Cookie':self.cookie,'Idempotency-Key':__import__('uuid').uuid4().hex}
     if authorized:h['Authorization']=auth
     h.update(headers or {});conn.request(method,('/widget-api/v1' if api else '')+path,body=json.dumps(data) if data is not None else None,headers=h);r=conn.getresponse();raw=r.read();cookie=r.getheader('Set-Cookie');ctype=r.getheader('Content-Type','')
     if cookie:self.cookie=cookie.split(';',1)[0]
     return r.status,json.loads(raw) if 'application/json' in ctype else raw,{k.lower():v for k,v in r.getheaders()}
    finally:conn.close()
   def login(self,i,otp=None,headers=None):
    data={'email':f'cert{i}@example.test','password':pw}
    if otp is not None:data['otp']=otp
    r=self.call('/login','POST',data,headers)
    if r[0]==200:self.csrf=self.call('/snapshot')[1]['csrf']
    return r
  try:
   app=start_backend(db);check('Processo ASGI sem root',uid!=0 and f'UID {uid}' in (d/'backend.log').read_text())
   nginx=launch(['nginx','-p',str(d),'-c',str(d/'nginx.conf')],'nginx');g=Client()
   for _ in range(100):
    try:
     if g.call('/snapshot')[0]==200:break
    except OSError:pass
    if nginx.poll() is not None:raise RuntimeError((d/'nginx.log').read_text()[-1000:])
    time.sleep(.05)
   check('Nginx real: TLS local verificado, catálogo disponível',g.call('/snapshot')[1]['total']==2400)
   check('Autenticação de piloto impede acesso anônimo',g.call('/snapshot',authorized=False)[0]==401)
   check('Rotas internas de operação ocultas no gateway',g.call('/ops/metrics',api=False)[0]==404 and g.call('/health/ready',api=False)[0]==404)
   try:g.call('/snapshot',context=ssl.create_default_context());raise AssertionError('certificado não confiável aceito')
   except ssl.SSLCertVerificationError:check('Cliente não confia em certificado local sem CA',True)
   h=http.client.HTTPConnection('127.0.0.1',back,timeout=5);h.request('GET','/widget-api/v1/snapshot',headers={'Host':host});r=h.getresponse();r.read();h.close();check('Backend HTTP direto sem proxy recusa aplicação',r.status==400)
   a=Client();b=Client();check('Usuários comuns autenticados pelo proxy e CSRF individual',a.login(0)[0]==200 and b.login(1)[0]==200 and a.csrf!=b.csrf)
   check('Origem externa recusada no gateway real',a.call('/favorites/50','PUT',{},headers={'Origin':'https://external.example.test'})[0]==403)
   check('Conta comum não acessa fila administrativa',a.call('/shield/panel?scope=queue')[0]==403)
   check('MFA obrigatório através do proxy',Client().login(23)[0]==401)
   otp=admin_mfa.totp(seed,int(time.time())//30);admins=[Client(),Client()]
   with concurrent.futures.ThreadPoolExecutor(max_workers=2) as e:results=list(e.map(lambda x:x.login(23,otp,{'X-Forwarded-For':'198.51.100.45','X-Forwarded-Proto':'http'}),admins))
   check('Concorrência MFA real através do proxy: um aceite, um bloqueio',sorted(r[0] for r in results)==[200,401]);admin=admins[0] if results[0][0]==200 else admins[1];ok=next(x for x in results if x[0]==200)
   check('Cookie TLS seguro e acesso administrativo autorizado',all(v in ok[2]['set-cookie'].lower() for v in ['secure','httponly','samesite=strict']) and admin.call('/shield/panel?scope=queue')[0]==200)
   with s.conn() as c:check('Gateway sobrescreve IP e esquema encaminhados pelo cliente',c.execute("SELECT 1 FROM login_limits WHERE key='ip:127.0.0.1'").fetchone() is not None and not c.execute("SELECT 1 FROM login_limits WHERE key='ip:198.51.100.45'").fetchone())
   vid=a.call('/trade/listings/1')[1]['variants'][0]['id'];r=b.call('/trade/offers','POST',{'listing_id':1,'variant_id':vid,'quantity':1,'unit_cents':9000});assert r[0]==200,r;oid=r[1]['id'];rev=a.call('/trade/offers/'+str(oid))[1]['offer']['revision'];check('Reserva comercial através do proxy',a.call('/trade/offers/'+str(oid),'PUT',{'revision':rev,'action':'accept'})[0]==200)
   # Same 768-operation mix as B2, using 24 concurrent clients through Nginx.
   clients=[a,b]+[Client() for _ in range(10)]
   for i in range(2,12):assert clients[i].login(i)[0]==200
   paths=['/snapshot?limit=24','/snapshot?category=Casa&page=12','/snapshot?q=sintetico&sort=asc&page=20','/snapshot?q=sao%20luis&sort=desc&page=25'];import threading;upload_lock=threading.Lock()
   def work(i):
    start=time.perf_counter()
    if i<8:
     kind='upload'
     with upload_lock:r=a.call(f'/listings/{2+i}/photos','POST',{'image':fixture(20+i)})
    elif i<128:kind='favorite';r=clients[i%12].call(f'/favorites/{500+i}','PUT',{})
    elif i<248:kind='thumbnail';r=Client().call(f'/photos/{1+i%480}/thumb')
    elif i<288:kind='full_image';r=Client().call(f'/photos/{1+i%480}/full')
    else:kind='catalog';r=(clients[i%12] if i%3==0 else Client()).call(paths[i%4])
    return kind,r[0],(time.perf_counter()-start)*1000
   order=list(range(768));random.Random(2026).shuffle(order);start=time.perf_counter()
   with concurrent.futures.ThreadPoolExecutor(max_workers=24) as e:rows=list(e.map(work,order))
   elapsed=time.perf_counter()-start;summary={'environment':'Nginx TLS loopback + Uvicorn subprocess non-root, historical deps, no Docker/Caddy','nginx':subprocess.run(['nginx','-v'],capture_output=True,text=True).stderr.strip(),'uid':uid,'catalog_records':2400,'initial_photos':480,'initial_image_bytes':nbytes,'concurrency':24,'all':stats(rows,elapsed),'by_kind':{k:stats([r for r in rows if r[0]==k],elapsed) for k in sorted(set(r[0] for r in rows))}}
   (outdir/'gateway-load.json').write_text(json.dumps(summary,indent=2));print('LOAD',json.dumps(summary),flush=True)
   check('Carga proxy: 768 respostas HTTP 200',summary['all']['status']=={'200':768})
   with s.conn() as c:check('120 favoritos e oito fotos persistidos, reserva intacta',c.execute('SELECT count(*) FROM favorites').fetchone()[0]==120 and c.execute('SELECT count(*) FROM photos').fetchone()[0]==488 and c.execute('SELECT reserved FROM trade_stock WHERE id=?',(vid,)).fetchone()[0]==1 and not domain_issues(c) and not c.execute('PRAGMA foreign_key_check').fetchone())
   print('TARGET',summary['all']['p95_ms']<1000 and summary['by_kind']['catalog']['p95_ms']<1000,flush=True)
   # Process restart on same on-disk database, then separate restored copy.
   stop(app);app=start_backend(db);check('Reinício preserva sessão e estado persistente',a.call('/snapshot')[1]['account']['authenticated'] and admin.call('/shield/panel?scope=queue')[0]==200)
   start=time.monotonic();p=snapshot(db,d/'backups');restored=restore(p,d/'restored.db',checksum(p));recovery_ms=round((time.monotonic()-start)*1000,2)
   with Store(restored).conn() as c:check('Restauração preserva reserva e dados, elimina sessões e fatores',c.execute('SELECT reserved FROM trade_stock WHERE id=?',(vid,)).fetchone()[0]==1 and c.execute('SELECT count(*) FROM photos').fetchone()[0]==488 and c.execute('SELECT count(*) FROM sessions').fetchone()[0]==0 and c.execute('SELECT count(*) FROM admin_mfa').fetchone()[0]==0 and not domain_issues(c))
   stop(app)
   if os.geteuid()==0:
    for p in d.glob('restored.db*'):os.chown(p,uid,gid)
   app=start_backend(restored);check('Backup restaurado inicia ASGI pelo proxy e revoga sessão antiga',a.call('/snapshot')[1]['account']['authenticated'] is False and admin.call('/shield/panel?scope=queue')[0]==401)
   check('Administrador restaurado exige reenrolamento',Client().login(23,admin_mfa.totp(seed,int(time.time())//30))[0]==401)
   (outdir/'gateway-recovery.json').write_text(json.dumps({'snapshot_and_restore_ms':recovery_ms,'restore_service_restart':True,'offsite':False,'synthetic_only':True},indent=2));print('TOTAL',COUNT,flush=True)
  finally:
   for p in reversed(children):stop(p)
   # Record only aggregate metrics. Logs could contain transient secrets/errors; never export full raw gateway configs.
