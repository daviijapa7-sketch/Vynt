"""Separate non-root worker processes + a local SMTP TLS sink. No external email."""
import base64,os,re,socket,ssl,subprocess,sys,tempfile,threading,time
from pathlib import Path
from email import policy
from email.parser import BytesParser
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from cryptography.fernet import Fernet
from server import Store,Fault,PH,HASH_SLOTS
from outbox import DurableMailer
import identity,shield
count=0
def check(label,ok):
 global count
 assert ok,label
 count+=1;print('PASS',label,flush=True)
with tempfile.TemporaryDirectory(prefix='vynt-b3-mail-') as td:
 d=Path(td);uid=10001 if os.geteuid()==0 else os.geteuid();gid=10001 if os.geteuid()==0 else os.getegid();key=Fernet.generate_key();(d/'key').write_bytes(key);(d/'key').chmod(0o600);(d/'smtp-password').write_text('synthetic-smtp-password');(d/'smtp-password').chmod(0o600)
 db=d/'mail.db';mailer=DurableMailer(key);store=Store(db,mailer);email='synthetic-local@example.test';identity.issue(store,{'email':email},'127.0.0.1','register',mailer,Fault,shield.role)
 with store.conn() as c:check('Solicitação Identity cria token e fila durável',c.execute('SELECT count(*) FROM identity_tokens').fetchone()[0]==1 and c.execute('SELECT count(*) FROM mail_outbox').fetchone()[0]==1)
 cert=d/'cert';pk=d/'private';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(pk),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,capture_output=True)
 if os.geteuid()==0:
  for p in [d,*d.iterdir()]:os.chown(p,uid,gid)
 def worker(port):
  script='import os,sys; from pathlib import Path; from server import Store; from outbox import DurableMailer; from infrastructure import smtp_transport; p=Path(sys.argv[1]);m=DurableMailer((p/"key").read_bytes());s=Store(p/"mail.db",m);print(os.geteuid(),m.work_once(s,smtp_transport),flush=True)'
  env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','VYNT_SMTP_HOST':'127.0.0.1','VYNT_SMTP_PORT':str(port),'VYNT_SMTP_FROM':'pilot@example.test','VYNT_SMTP_USER':'synthetic-user','VYNT_SMTP_PASSWORD_FILE':str(d/'smtp-password'),'SSL_CERT_FILE':str(cert)}
  args={'user':uid,'group':gid,'extra_groups':[]} if os.geteuid()==0 else {}
  return subprocess.run([sys.executable,'-c',script,str(d)],env=env,cwd=ROOT,check=True,capture_output=True,text=True,timeout=15,**args).stdout.strip()
 # Bound but not listening socket: real local connection refusal; no uncontrolled host/port.
 with socket.socket() as closed:
  closed.bind(('127.0.0.1',0));check('Worker separado sem root registra falha SMTP real',worker(closed.getsockname()[1])==f'{uid} retry' and uid!=0)
 with store.conn() as c:
  row=c.execute('SELECT attempts,next_attempt,lease FROM mail_outbox').fetchone();check('Backoff e tentativa persistem após saída do worker',row[0]==1 and row[1]>int(time.time()) and row[2] is None and c.execute('SELECT retries FROM mail_stats').fetchone()[0]==1)
  # Synthetic test acceleration: make retry due rather than sleeping 60s.
  c.execute('UPDATE mail_outbox SET next_attempt=?',(int(time.time())-1,))
 with socket.socket() as listener:
  listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(10);received=[];commands=[];errors=[]
  def sink():
   try:
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,pk);raw,_=listener.accept()
    with context.wrap_socket(raw,server_side=True) as conn:
     conn.settimeout(8);conn.sendall(b'220 local certification only\r\n')
     with conn.makefile('rb') as reader:
      while True:
       line=reader.readline(65536)
       if not line:break
       cmd=line.split(b' ',1)[0].strip().upper();commands.append(cmd)
       if cmd==b'EHLO':conn.sendall(b'250-localhost\r\n250 AUTH PLAIN\r\n')
       elif cmd==b'AUTH':
        assert base64.b64decode(line.split()[2])==b'\x00synthetic-user\x00synthetic-smtp-password';conn.sendall(b'235 authenticated\r\n')
       elif cmd in (b'MAIL',b'RCPT'):conn.sendall(b'250 ok\r\n')
       elif cmd==b'DATA':
        conn.sendall(b'354 end with dot\r\n');parts=[]
        while True:
         line=reader.readline(65536)
         if line in (b'.\r\n',b''):break
         parts.append(line)
        received.append(b''.join(parts));conn.sendall(b'250 accepted locally\r\n')
       elif cmd==b'QUIT':conn.sendall(b'221 bye\r\n');break
       else:conn.sendall(b'500 unsupported\r\n')
   except Exception as e:errors.append(type(e).__name__)
  t=threading.Thread(target=sink,daemon=True);t.start();result=worker(listener.getsockname()[1]);t.join(12)
  check('Novo processo worker recupera fila e conclui SMTP_TLS local',result==f'{uid} accepted' and not errors and commands==[b'EHLO',b'AUTH',b'MAIL',b'RCPT',b'DATA',b'QUIT'] and len(received)==1)
  msg=BytesParser(policy=policy.default).parsebytes(received[0]);code=next((line for line in msg.get_content().splitlines() if re.fullmatch(r'[A-Za-z0-9_-]{43}',line)),None)
  check('Mensagem aceita somente pelo destinatário sintético local',msg['To']==email and code is not None)
 with store.conn() as c:check('Fila esvaziada, contadores persistidos e token utilizável',c.execute('SELECT count(*) FROM mail_outbox').fetchone()[0]==0 and tuple(c.execute('SELECT accepted,retries,failed FROM mail_stats').fetchone())==(1,1,0) and c.execute('SELECT token_hash FROM identity_tokens').fetchone()[0]==identity.digest(code))
 data={'email':email,'code':code,'password':'synthetic-password-only-B3!','display_name':'Synthetic worker'};identity.consume(store,data,'127.0.0.1','register',Fault,shield.role,PH,HASH_SLOTS)
 with store.conn() as c:check('Código entregue localmente cria conta verificada sem fila restante',c.execute('SELECT count(*) FROM identity_profiles WHERE verified_at IS NOT NULL').fetchone()[0]==1 and not c.execute('SELECT 1 FROM identity_tokens').fetchone())
 try:identity.consume(store,data,'127.0.0.1','register',Fault,shield.role,PH,HASH_SLOTS);raise AssertionError('replay aceito')
 except Fault as e:check('Código entregue não pode ser reutilizado',e.status==422)
print('TOTAL',count,flush=True)
