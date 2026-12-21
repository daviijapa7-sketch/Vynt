"""Executed inside disposable Compose container via stdin. Synthetic fixture only."""
import os,time
from pathlib import Path
from server import Store,PH
from infrastructure import secret
import admin_mfa
from cryptography.fernet import Fernet
import io,base64,random
from PIL import Image,ImageDraw
import media
assert os.environ['VYNT_DOMAIN']=='vynt.test'
assert os.environ['VYNT_DB']=='/data/alpha.sqlite3'
assert not os.getenv('VYNT_SMTP_HOST')
key=secret(os.environ['VYNT_MFA_KEY_FILE']).encode();s=Store(os.environ['VYNT_DB'],mfa_key=key,require_mfa=True)
pw='synthetic-password-only-B3!';hashed=PH.hash(pw)
with s.conn() as c:
 assert not c.execute('SELECT 1 FROM users').fetchone(),'Banco não está vazio; recusado'
 for i in range(24):
  u=c.execute('INSERT INTO users(email,password) VALUES(?,?)',(f'cert{i}@example.test',hashed)).lastrowid
  c.executemany('INSERT INTO listings(owner,title,price_cents,city,category,condition) VALUES(?,?,?,?,?,?)',[(u,f'{["Produto sintético","Câmera usada","Cafeteira","Notebook"][j%4]} {i:02d} {j:03d}',10000+i*100+j,['Palmas','São Luís','Belém'][j%3],['Casa','Eletrônicos','Moda'][j%3],'Novo') for j in range(100)])
 processed=[]
 for i in range(16):
  rng=random.Random(913+i);im=Image.frombytes('RGB',(640,480),rng.randbytes(640*480*3));d=ImageDraw.Draw(im);d.rectangle((60,80,580,400),fill=(30+i*8%200,40,90));d.ellipse((190,115,450,365),fill=(230,180,90));out=io.BytesIO();im.save(out,format='JPEG',quality=87);processed.append(media.process(base64.b64encode(out.getvalue()).decode()))
 for j,lid in enumerate(range(1,2401,5)):
  large,thumb,w,h,sha=processed[j%16];c.execute('INSERT INTO photos(listing_id,jpeg,thumb,width,height,sha) VALUES(?,?,?,?,?,?)',(lid,large,thumb,w,h,sha))
 for lid in range(1,2401):s.refresh_search(c,lid)
 print('FIXTURE',c.execute('SELECT count(*) FROM listings').fetchone()[0],c.execute('SELECT count(*) FROM photos').fetchone()[0])
s.set_role('cert23@example.test','moderator');seed=b'B3certificationONLY!';prior=int(time.time())//30-2;admin_mfa.enroll(s,'cert23@example.test',key,seed,admin_mfa.totp(seed,prior),now=prior*30)
print('Synthetic fixture ready; no production user or credential.')
