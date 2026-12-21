"""Tests on real Uvicorn TCP + SQLite; temporary data only."""
import concurrent.futures as cf, hashlib, json, socket, sqlite3, tempfile, threading, time, urllib.request, urllib.error, http.cookiejar, os
from pathlib import Path
import uvicorn
from server import create_app, Store, APP_ID, SCHEMA
BASE=Path(__file__).resolve().parent
count=0
def check(label,condition):
 global count
 assert condition,label
 count+=1;print('PASS',label,flush=True)
class Client:
 def __init__(self,origin):
  self.origin=origin;self.jar=http.cookiejar.CookieJar();self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar));self.csrf=''
 def call(self,path,method='GET',body=None,key='',headers=None,raw=None):
  h={'Origin':self.origin,'X-Widget-CSRF':self.csrf,'Content-Type':'application/json','Idempotency-Key':key};h.update(headers or {})
  req=urllib.request.Request(self.origin+('/widget-api/v1'+path if path!='/' else '/'),method=method,data=raw if raw is not None else json.dumps(body).encode() if body is not None else None,headers=h)
  try:r=self.opener.open(req,timeout=8)
  except urllib.error.HTTPError as e:r=e
  with r:
   x=r.read();return r.status,(json.loads(x) if 'application/json' in r.headers.get('Content-Type','') else x.decode()),dict(r.headers)
 def snap(self):
  status,s,_=self.call('/snapshot');assert status==200;self.csrf=s['csrf'] or '';return s
 def login(self,email,pw):
  r=self.call('/login','POST',{'email':email,'password':pw});self.snap();return r

import io,base64,struct,zlib
from PIL import Image,ImageDraw,PngImagePlugin
from media import MAX_BODY
from urllib.parse import urlencode

def encoded(b):return {'image':base64.b64encode(b).decode()}
def fixture(i=0,fmt='JPEG',metadata=False):
 im=Image.new('RGB',(1800,1000),(25+20*i,45,65));draw=ImageDraw.Draw(im);draw.rounded_rectangle((525,140,1275,835),radius=40,fill=(115,126,142));draw.rectangle((575,190,1225,720),fill=(18,22,30));draw.text((630,400),'FOTO DE TESTE '+str(i),fill='white',font_size=48);draw.rectangle((590,750,1210,790),fill=(170,177,180));out=io.BytesIO();kw={}
 if metadata:
  exif=im.getexif();exif[274]=6;exif[270]='PRIVATE_METADATA';kw['exif']=exif
 im.save(out,format=fmt,**kw);return out.getvalue()
def binary(c,path):
 req=urllib.request.Request(c.origin+'/widget-api/v1'+path)
 try:r=c.opener.open(req,timeout=8)
 except urllib.error.HTTPError as e:r=e
 with r:return r.status,r.read(),dict(r.headers)
def png_chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body)&0xffffffff)
def too_big_png():return b'\x89PNG\r\n\x1a\n'+png_chunk(b'IHDR',struct.pack('>IIBBBBB',5000,5000,8,2,0,0,0))+png_chunk(b'IDAT',zlib.compress(b''))+png_chunk(b'IEND',b'')

with tempfile.TemporaryDirectory() as temp:
 db=Path(temp)/'alpha.db';pw='temporary-test-password!'
 # Recreate exact v1 schema without executing an old application or redoing its tests.
 with sqlite3.connect(db) as c:
  c.executescript(SCHEMA);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=1');c.execute("INSERT INTO users VALUES(1,'legacy@example.test','legacy-placeholder',1)");c.execute("INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(1,'Anterior',100,'Palmas','Casa','Usado')")
 st=Store(db)
 with st.conn() as c:check('Migração v1→v10 preserva anúncio anterior',c.execute('PRAGMA user_version').fetchone()[0]==10 and c.execute('SELECT title,revision FROM listings').fetchone()[:]==('Anterior',1))
 check('Migração repetível sem recriar tabelas',Store(db).path==db)
 # Fail a partial migration and prove transactional rollback of ALTER TABLE.
 bad=Path(temp)/'partial.db'
 with sqlite3.connect(bad) as c:c.executescript(SCHEMA);c.execute('PRAGMA application_id='+str(APP_ID));c.execute('PRAGMA user_version=1');c.execute('CREATE TABLE photos(bad INTEGER)')
 try:Store(bad);raise AssertionError('Esquema parcial aceito')
 except sqlite3.OperationalError:pass
 with sqlite3.connect(bad) as c:check('Rollback em migração incompleta',c.execute('PRAGMA user_version').fetchone()[0]==1 and 'revision' not in [r[1] for r in c.execute('PRAGMA table_info(listings)')])
 for e in ('alice','bob','other'):st.add_user(e+'@example.test',pw)
 sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(128);origin=f'http://127.0.0.1:{port}';app=create_app(db,origin);srv=uvicorn.Server(uvicorn.Config(app,log_level='error',proxy_headers=False,lifespan='off'));th=threading.Thread(target=lambda:srv.run(sockets=[sock]),daemon=True);th.start()
 try:
  for _ in range(100):
   if srv.started:break
   time.sleep(.03)
  assert srv.started
  a,b,g=[Client(origin) for _ in range(3)];assert a.login('alice@example.test',pw)[0]==200 and b.login('bob@example.test',pw)[0]==200
  item={'title':'Câmera de teste','price_cents':125025,'city':'Palmas','category':'Eletrônicos','condition':'Usado'}
  status,res,_=a.call('/listings','POST',item,key='a2-listing-create-001');assert status==200;id=res['id'];path=f'/listings/{id}';up=path+'/photos';raw=fixture(metadata=True)+b'PRIVATE_TRAILING_PAYLOAD';payload=encoded(raw)
  check('Upload visitante bloqueado',g.call(up,'POST',payload)[0]==401)
  check('Upload de terceiro bloqueado',b.call(up,'POST',payload)[0]==404)
  check('Upload sem CSRF bloqueado',a.call(up,'POST',payload,headers={'X-Widget-CSRF':''})[0]==403)
  check('Upload origem externa bloqueado',a.call(up,'POST',payload,headers={'Origin':'https://evil.example'})[0]==403)
  check('Upload rejeita SVG',a.call(up,'POST',encoded(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'))[0]==422)
  check('Upload rejeita base64 inválido',a.call(up,'POST',{'image':'@@@@'})[0]==422)
  check('Upload rejeita JPEG truncado',a.call(up,'POST',encoded(raw[:130]))[0]==422)
  check('Upload rejeita dimensões excessivas',a.call(up,'POST',encoded(too_big_png()))[0]==422)
  check('Upload limita corpo antes de processar',a.call(up,'POST',raw=b'x'*(MAX_BODY+1))[0]==413)
  out=io.BytesIO();Image.new('RGB',(30,30),'red').save(out,format='WEBP',save_all=True,append_images=[Image.new('RGB',(30,30),'blue')],duration=50,loop=0);check('Upload rejeita WebP animado',a.call(up,'POST',encoded(out.getvalue()))[0]==422)
  r=a.call(up,'POST',payload);assert r[0]==200,r;pid=r[1]['id'];pp=f'/photos/{pid}';r2=a.call(up,'POST',payload);check('Upload repetido não duplica imagem',r2[1]==r[1] and a.call(path)[1]['photos']==[pid])
  status,full,h=binary(g,pp+'/full');assert status==200
  with Image.open(io.BytesIO(full)) as im:check('JPEG reconstruído, EXIF e anexos descartados, orientação aplicada',im.format=='JPEG' and im.size==(889,1600) and not im.getexif() and not im.info.get('icc_profile') and b'PRIVATE_' not in full)
  with Image.open(io.BytesIO(binary(g,pp+'/thumb')[1])) as im:check('Miniatura limitada a 480 px',max(im.size)==480)
  check('Headers de mídia segura',h['content-type']=='image/jpeg' and h['cache-control']=='no-store' and h['x-content-type-options']=='nosniff')
  second=a.call(up,'POST',encoded(fixture(1,'PNG')));assert second[0]==200;pid2=second[1]['id'];check('Galeria ordenada e capa estável',g.snap()['listings'][0]['photos']==[pid,pid2])
  check('Terceiro não lê editor privado nem remove foto',b.call(path)[0]==404 and b.call(up+'/'+str(pid),'DELETE',{})[0]==404)
  check('Pausa bloqueia mídia pública; dono mantém acesso',a.call(path+'/status','PUT',{'status':'paused'})[0]==200 and binary(g,pp+'/full')[0]==404 and binary(b,pp+'/thumb')[0]==404 and binary(a,pp+'/thumb')[0]==200)
  assert a.call(path+'/status','PUT',{'status':'published'})[0]==200
  edit={**item,'title':'Câmera revisada','revision':1,'price_cents':99999}
  check('Edição de terceiro bloqueada',b.call(path,'PUT',edit)[0]==404)
  check('Edição rejeita categoria inválida',a.call(path,'PUT',{**edit,'category':'inválida'})[0]==422)
  def simultaneous(n):
   c=Client(origin);c.jar.set_cookie(next(iter(a.jar)));c.csrf=a.csrf;return c.call(path,'PUT',{**edit,'title':'Câmera revisada '+str(n)})[0]
  with cf.ThreadPoolExecutor(max_workers=2) as ex:rs=list(ex.map(simultaneous,range(2)))
  check('Controle de revisão impede sobrescrita concorrente',sorted(rs)==[200,409] and a.call(path)[1]['revision']==2)
  check('Edição preserva fotos e aparece no catálogo',g.snap()['listings'][0]['price_cents']==99999 and g.snap()['listings'][0]['photos']==[pid,pid2])
  check('Edição obsoleta não altera conteúdo',a.call(path,'PUT',edit)[0]==409 and a.call(path)[1]['revision']==2)
  # Upload concurrent limits, retry transient saturation if necessary, no uncontrolled writes.
  def addphoto(n):
   c=Client(origin);c.jar.set_cookie(next(iter(a.jar)));c.csrf=a.csrf
   for _ in range(10):
    r=c.call(up,'POST',encoded(fixture(n)))
    if r[0]!=503:return r[0]
    time.sleep(.1)
   return r[0]
  with cf.ThreadPoolExecutor(max_workers=4) as ex:rs=list(ex.map(addphoto,range(2,6)))
  check('Limite de galeria transacional sob concorrência',sorted(rs)==[200,200,200,409] and len(a.call(path)[1]['photos'])==5)
  check('Remoção idempotente e foto antiga indisponível',a.call(up+'/'+str(pid),'DELETE',{})[0]==200 and a.call(up+'/'+str(pid),'DELETE',{})[0]==200 and binary(g,pp+'/full')[0]==404 and a.call(path)[1]['photos'][0]==pid2)
  # More than one page, using actual API writes.
  for n in range(26):
   assert a.call('/listings','POST',{**item,'title':f'Produto lote {n:02}','price_cents':1000+n},key=f'a2-lote-create-{n:04}')[0]==200
  first=g.snap();secondpage=g.call('/snapshot?page=2')[1]
  check('Paginação default sem truncamento do total',first['total']==28 and first['pages']==2 and len(first['listings'])==24 and len(secondpage['listings'])==4 and not ({x['id'] for x in first['listings']}&{x['id'] for x in secondpage['listings']}))
  check('Busca global sem acento encontra item fora da primeira página',g.call('/snapshot?q=CAMERA')[1]['listings'][0]['id']==id)
  check('Filtros globais de categoria, preço e ordem',g.call('/snapshot?category=Eletr%C3%B4nicos&max_cents=1010&sort=asc&limit=5')[1]['total']==11 and [x['price_cents'] for x in g.call('/snapshot?category=Eletr%C3%B4nicos&max_cents=1010&sort=asc&limit=5')[1]['listings']]==list(range(1000,1005)))
  check('Parâmetros duplicados e inválidos rejeitados',all(g.call('/snapshot?'+q)[0]==422 for q in ['page=1&page=2','limit=49','sort=foo','page=0','unknown=1','max_cents=-1']))
  check('Padrão de busca literal, sem wildcard ou SQL',g.call('/snapshot?'+urlencode({'q':"%_' OR 1=1"}))[1]['total']==0)
  assert b.call(f'/favorites/{id}','PUT',{})[0]==200
  check('Favoritos paginados por conta, inclusive fora da página',b.snap()['favorite_total']==1 and not b.snap()['favorites'] and b.call('/snapshot?view=fav')[1]['listings'][0]['id']==id and a.call('/snapshot?view=fav')[1]['total']==0 and g.call('/snapshot?view=fav')[1]['total']==0)
  from backup_db import backup
  restored=backup(db,Path(temp)/'restored.db')
  with Store(restored).conn() as c:check('Backup v2 preserva galeria e revisão',c.execute('SELECT count(*) FROM photos WHERE listing_id=?',(id,)).fetchone()[0]==4 and c.execute('SELECT revision FROM listings WHERE id=?',(id,)).fetchone()[0]==2)
  # Create a separate listing for moderation and show owner-only access.
  modid=a.call('/listings','POST',item,key='a2-mod-listing-001')[1]['id'];mp=f'/listings/{modid}';mid=a.call(mp+'/photos','POST',payload)[1]['id'];st.restrict(modid,'Teste');check('Moderação bloqueia acesso público e alterações de mídia',binary(g,f'/photos/{mid}/full')[0]==404 and a.call(mp+'/photos','POST',payload)[0]==404 and a.call(mp+'/photos/'+str(mid),'DELETE',{})[0]==404 and a.call(mp,'PUT',edit)[0]==404 and binary(a,f'/photos/{mid}/full')[0]==200)
  import media
  quotaid=a.call('/listings','POST',item,key='a2-quota-listing-01')[1]['id'];qp=f'/listings/{quotaid}/photos'
  oldlimit=media.MAX_ACCOUNT_BYTES
  try:
   media.MAX_ACCOUNT_BYTES=1;check('Quota por conta bloqueia armazenamento excedente',a.call(qp,'POST',payload)[0]==409 and a.call(f'/listings/{quotaid}')[1]['photos']==[])
  finally:media.MAX_ACCOUNT_BYTES=oldlimit
  # Restrict after decode begins: permission must be rechecked in the committing transaction.
  entered,release=threading.Event(),threading.Event();orig_process=media.process
  def wait_process(x):
   entered.set();assert release.wait(5);return orig_process(x)
  media.process=wait_process
  try:
   with cf.ThreadPoolExecutor(max_workers=1) as pool:
    f=pool.submit(a.call,qp,'POST',payload);assert entered.wait(4)
    try:st.restrict(quotaid,'Restrição durante processamento')
    finally:release.set()
    check('Revalidação de autorização após processamento fora do lock',f.result()[0]==404 and a.call(f'/listings/{quotaid}')[1]['photos']==[])
  finally:media.process=orig_process;release.set()
  print(count,'verificações novas HTTP/SQLite aprovadas.',flush=True)
  # Native network test, fallback explicitly labeled. Only the browser transport is bridged; server is real.
  from playwright.sync_api import sync_playwright
  with sync_playwright() as p:
   browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM','/usr/bin/chromium'),args=['--no-sandbox']);page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));mode='nativo';bc=Client(origin)
   try:
    response=page.goto(origin,timeout=5000);assert response and response.ok
   except Exception as e:
    print('BLOCKED: navegador nativo:',str(e)[:200],flush=True);mode='ponte HTTP';page.close();page=browser.new_page(viewport={'width':390,'height':844});page.set_default_timeout(8000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    def transport(_,x):
     status,body,_=bc.call(x['path'].removeprefix('/widget-api/v1'),x['method'],x.get('body'),headers=x['headers']);return {'status':status,'body':body}
    page.expose_binding('alphaTransport',transport)
    # Resolve image bytes from the actual TCP API with the same cookie jar; data URL is test-only.
    def image_transport(_,path):
     status,body,_=binary(bc,path.removeprefix('/widget-api/v1'));return 'data:image/jpeg;base64,'+base64.b64encode(body).decode() if status==200 else ''
    page.expose_binding('imageTransport',image_transport)
    stub="""<script>const store=new Map();Object.defineProperty(window,'localStorage',{value:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)}});window.fetch=async(p,o)=>{const x=await window.alphaTransport({path:p,method:o.method,body:o.body?JSON.parse(o.body):null,headers:o.headers});return {ok:x.status>=200&&x.status<300,status:x.status,json:async()=>x.body}};const desc=Object.getOwnPropertyDescriptor(HTMLImageElement.prototype,'src');Object.defineProperty(HTMLImageElement.prototype,'src',{get:desc.get,set(v){if(typeof v==='string'&&v.startsWith('/widget-api/v1/photos/')){const token=Symbol();this.__imgToken=token;window.imageTransport(v).then(url=>{if(this.__imgToken===token&&url)desc.set.call(this,url)})}else desc.set.call(this,v)}});</script>"""
    page.set_content((BASE/'index.html').read_text().replace('<head>','<head>'+stub,1))
   page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Visitante')")
   check('UI primeira página 24 produtos',page.locator('.product').count()==24 and page.locator('.a2-pages').is_visible())
   page.get_by_role('button',name='Próxima',exact=True).click();page.wait_for_function("document.querySelector('.a2-pages span').textContent.includes('2 de 2')");check('UI página seguinte',page.locator('.product').count()==4)
   page.locator('#query').fill('camera');page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('1 anúncio') && document.querySelectorAll('.product').length===1");check('UI busca global e retorno à primeira página',page.locator('.product h3').inner_text().startswith('Câmera revisada'))
   page.wait_for_function("document.querySelector('.a2-cover')?.naturalWidth>0");check('UI miniatura recebida do servidor',page.locator('.a2-cover').is_visible());page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(BASE/'a2-catalog-mobile.png'))
   page.locator('.details').click();page.wait_for_function("document.querySelector('.a2-stage img')?.naturalWidth>0 && !document.querySelector('.a2-stage img').hidden");check('UI galeria com quatro fotos, sem placeholder duplicado',page.locator('.a2-thumbs button').count()==4 and page.locator('#modalBody .detailphoto').count()==0)
   page.get_by_role('button',name='Próxima foto').click();page.wait_for_function("document.querySelector('.a2-stage span').textContent==='2 / 4' && document.querySelector('.a2-stage img')?.naturalWidth>0 && !document.querySelector('.a2-stage img').hidden");check('UI navegação galeria e miniaturas',page.locator('.a2-thumbs button').nth(1).get_attribute('aria-pressed')=='true');page.screenshot(path=str(BASE/'a2-gallery-mobile.png'))
   page.locator('#close').click();page.locator('#account').click();page.locator('#alphaEmail').fill('alice@example.test');page.locator('#alphaPassword').fill(pw);page.locator('#alphaLogin button').click();page.wait_for_function("document.querySelector('#bridgeStatus').textContent.includes('Conta autenticada')");page.locator('#account').click();page.wait_for_function("document.querySelector('#alphaMine')?.textContent.includes('Câmera revisada')");row=page.locator('.a2-account-row').filter(has_text='Câmera revisada');row.get_by_role('button',name='Editar e fotos').click();page.locator('#a2_title').wait_for();check('UI edição preenche dados reais',page.locator('#a2_title').input_value().startswith('Câmera revisada'))
   page.locator('#a2File').set_input_files({'name':'foto.png','mimeType':'image/png','buffer':fixture(7,'PNG')});page.get_by_role('button',name='Enviar foto').click();page.wait_for_function("document.querySelectorAll('.a2-media-row').length===5 && document.querySelector('#a2Editor').textContent.includes('Foto adicionada')");check('UI envio real de imagem e limite',page.locator('#a2File').is_disabled());page.screenshot(path=str(BASE/'a2-editor-mobile.png'))
   page.get_by_role('button',name='Remover foto 5').click();page.wait_for_function("document.querySelectorAll('.a2-media-row').length===4");check('UI remoção e reabertura de limite',not page.locator('#a2File').is_disabled())
   page.locator('#a2_title').fill('Câmera final');page.get_by_role('button',name='Salvar alterações').click();page.wait_for_function("!document.querySelector('#modal').open && document.querySelector('.product h3')?.textContent==='Câmera final'");check('UI edição persistente',a.call(path)[1]['title']=='Câmera final')
   check('UI mobile sem overflow e sem erros JS',page.evaluate('document.documentElement.scrollWidth<=innerWidth') and not errors);browser.close();print('Modo UI:',mode,flush=True)
 finally:srv.should_exit=True;th.join(5);sock.close()
print('TOTAL',count,flush=True)
