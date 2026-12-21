"""Expanded local TLS load: 2,400 listings, 480 processed synthetic images, writes and media. No external traffic."""
import base64, collections, concurrent.futures as cf, http.client, io, json, random, socket, ssl, statistics, subprocess, tempfile, threading, time
from pathlib import Path
import uvicorn
from PIL import Image, ImageDraw
from server import Store, PH
from infrastructure import OperationalApp
from hardening import domain_issues
import media
BASE=Path(__file__).resolve().parent;COUNT=0

def check(name,ok):
 global COUNT
 assert ok,name
 COUNT+=1;print('PASS',name,flush=True)

def stats(rows,elapsed):
 times=sorted(r[2] for r in rows)
 return {'requests':len(rows),'seconds':round(elapsed,3),'rps':round(len(rows)/elapsed,2),'p50_ms':round(statistics.median(times),2),'p95_ms':round(times[int(.95*len(times))-1],2),'max_ms':round(max(times),2),'status':dict(collections.Counter(str(r[1]) for r in rows))}

def fixture(i):
 rng=random.Random(913+i);im=Image.frombytes('RGB',(640,480),rng.randbytes(640*480*3));d=ImageDraw.Draw(im);d.rectangle((60,80,580,400),fill=(30+i*8%200,40,90));d.ellipse((190,115,450,365),fill=(230,180,90));out=io.BytesIO();im.save(out,format='JPEG',quality=87);return base64.b64encode(out.getvalue()).decode()

with tempfile.TemporaryDirectory() as td:
 root=Path(td);db=root/'load.db';s=Store(db);pw='synthetic-load-only-2026!';hashed=PH.hash(pw)
 processed=[media.process(fixture(i)) for i in range(16)]
 with s.conn() as c:
  for i in range(24):
   uid=c.execute('INSERT INTO users(email,password) VALUES(?,?)',(f'media{i}@example.test',hashed)).lastrowid
   c.executemany('INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(?,?,?,?,?,?)',[(uid,f'{["Produto sintético","Câmera usada","Cafeteira","Notebook"][j%4]} {i:02d} {j:03d}',10000+i*100+j,['Palmas','São Luís','Belém'][j%3],['Casa','Eletrônicos','Moda'][j%3],'Novo') for j in range(100)])
  for j,lid in enumerate(range(1,2401,5)):
   large,thumb,w,h,sha=processed[j%16];c.execute('INSERT INTO photos(listing_id,jpeg,thumb,width,height,sha) VALUES(?,?,?,?,?,?)',(lid,large,thumb,w,h,sha))
  nbytes=c.execute('SELECT sum(length(jpeg)+length(thumb)) FROM photos').fetchone()[0];check('2.400 anúncios e 480 imagens processadas; integridade inicial',c.execute('SELECT count(*) FROM listings').fetchone()[0]==2400 and c.execute('SELECT count(*) FROM photos').fetchone()[0]==480 and not domain_issues(c))
 cert=root/'crt';pk=root/'key';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(pk),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
 ctx=ssl.create_default_context(cafile=str(cert));sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(256);port=sock.getsockname()[1];origin=f'https://127.0.0.1:{port}';app=OperationalApp(db,origin);srv=uvicorn.Server(uvicorn.Config(app,ssl_certfile=str(cert),ssl_keyfile=str(pk),proxy_headers=False,lifespan='off',access_log=False,log_level='error',limit_concurrency=48));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 class Client:
  def __init__(self):self.cookie='';self.csrf=''
  def call(self,path,method='GET',data=None):
   conn=http.client.HTTPSConnection('127.0.0.1',port,context=ctx,timeout=20)
   try:
    h={'Origin':origin,'Content-Type':'application/json','X-Widget-CSRF':self.csrf,'Cookie':self.cookie};conn.request(method,'/widget-api/v1'+path,body=json.dumps(data) if data is not None else None,headers=h);r=conn.getresponse();raw=r.read();cookie=r.getheader('Set-Cookie');ctype=r.getheader('Content-Type','')
    if cookie:self.cookie=cookie.split(';',1)[0]
    return r.status,json.loads(raw) if 'application/json' in ctype else raw,ctype
   finally:conn.close()
  def login(self,i):
   assert self.call('/login','POST',{'email':f'media{i}@example.test','password':pw})[0]==200;self.csrf=self.call('/snapshot')[1]['csrf']
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  clients=[Client() for _ in range(12)]
  for i,c in enumerate(clients):c.login(i)
  guest=Client();check('Miniatura JPEG válida em HTTPS',guest.call('/photos/1/thumb')[0]==200 and guest.call('/photos/1/thumb')[1].startswith(b'\xff\xd8'))
  paths=['/snapshot?limit=24','/snapshot?category=Casa&page=12','/snapshot?q=sintetico&sort=asc&page=20','/snapshot?q=sao%20luis&sort=desc&page=25'];upload_lock=threading.Lock()
  def work(i):
   start=time.perf_counter()
   if i<8:
    kind='upload';client=clients[0];lid=2+i
    with upload_lock:r=client.call(f'/listings/{lid}/photos','POST',{'image':fixture(20+i)})
   elif i<128:
    kind='favorite';client=clients[i%12];r=client.call(f'/favorites/{500+i}','PUT',{})
   elif i<248:
    kind='thumbnail';r=Client().call(f'/photos/{1+i%480}/thumb')
   elif i<288:
    kind='full_image';r=Client().call(f'/photos/{1+i%480}/full')
   else:
    kind='catalog';client=clients[i%12] if i%3==0 else Client();r=client.call(paths[i%4])
   return kind,r[0],(time.perf_counter()-start)*1000
  order=list(range(768));random.Random(2026).shuffle(order);start=time.perf_counter()
  with cf.ThreadPoolExecutor(max_workers=24) as pool:results=list(pool.map(work,order))
  elapsed=time.perf_counter()-start
  by_kind={k:stats([r for r in results if r[0]==k],elapsed) for k in sorted({r[0] for r in results})};out={'catalog_records':2400,'initial_processed_images':480,'initial_image_bytes':nbytes,'concurrency':24,'all':stats(results,elapsed),'by_kind':by_kind,'environment':'HTTPS loopback, 24 threads, synthetic media, uploads serial by lock within mixed workload, no Caddy/Docker'}
  (BASE/'b2-media-load-results.json').write_text(json.dumps(out,indent=2));print('LOAD',json.dumps(out),flush=True)
  check('768 requisições mistas sem erro HTTP',out['all']['status']=={'200':768})
  with s.conn() as c:check('120 favoritos e oito uploads persistidos, invariantes e FKs preservados',c.execute('SELECT count(*) FROM favorites').fetchone()[0]==120 and c.execute('SELECT count(*) FROM photos').fetchone()[0]==488 and not domain_issues(c) and not c.execute('PRAGMA foreign_key_check').fetchone())
  # P95 is an observation rather than an assertion; retain negative metrics for release decision.
  print('TARGET',out['all']['p95_ms']<1000,'catalog',by_kind['catalog']['p95_ms']<1000,flush=True)
 finally:srv.should_exit=True;th.join(10)
print('TOTAL',COUNT,flush=True)
