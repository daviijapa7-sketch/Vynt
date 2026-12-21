"""Static certification-plan validation and real fail-closed checks. Not Docker execution."""
import json,os,re,subprocess,sys,tempfile,zipfile
from pathlib import Path
import yaml
R=Path(__file__).resolve().parents[1];n=0

def check(label,ok):
 global n
 assert ok,label
 n+=1;print('PASS',label,flush=True)

if __name__=='__main__':
 base=Path(sys.argv[1]);z=zipfile.ZipFile(base)
 runtime=[x for x in z.namelist() if '/' not in x and (x.endswith(('.js','.css','.html')) or (x.endswith('.py') and not x.startswith('test_')) or x in ('Dockerfile','compose.yaml','Caddyfile','.dockerignore','requirements-production.txt','requirements.txt','requirements-homologation.txt'))]
 check('Runtime B2 e interface byte a byte preservados',all((R/x).read_bytes()==z.read(x) for x in runtime))
 print('RUNTIME_FILES',len(runtime))
 c=yaml.safe_load((R/'compose.yaml').read_text());check('Compose original: backend sem portas, readonly e cap_drop',not c['services']['app'].get('ports') and c['services']['app']['read_only'] and 'ALL' in c['services']['app']['cap_drop'])
 class Loader(yaml.SafeLoader):pass
 Loader.add_constructor('!override',lambda loader,node:loader.construct_sequence(node))
 overlay=yaml.load((R/'certification/compose.certification.yaml').read_text(),Loader=Loader)
 check('Overlay de certificação: apenas porta 443 loopback',overlay['services']['caddy']['ports']==['127.0.0.1:443:443'] and '!override' in (R/'certification/compose.certification.yaml').read_text())
 orig=(R/'Caddyfile').read_text().strip();cert=(R/'certification/Caddyfile.certification').read_text().strip();stripped=cert[cert.index('{$VYNT_DOMAIN}'):].replace('    tls internal\n','')
 check('Caddyfile de ensaio preserva regras de roteamento e acrescenta CA local',stripped==orig and 'skip_install_trust' in cert and 'auto_https disable_redirects' in cert)
 w=yaml.load((R/'.github/workflows/certification-b3.yml').read_text(),Loader=yaml.BaseLoader);job=w['jobs']['certify'];check('Workflow manual, privado, confirmação explícita e timeout',set(w['on'])=={'workflow_dispatch'} and 'private == true' in job['if'] and 'authorize_quota == true' in job['if'] and w['on']['workflow_dispatch']['inputs']['authorize_quota']['default']=='false' and job['timeout-minutes']=='30')
 check('CI somente leitura e preserva falhas',w['permissions']=={'contents':'read'} and job['steps'][0]['with']['persist-credentials']=='false' and job['steps'][-1]['if']=='always()')
 check('Scripts passam sintaxe bash',all(subprocess.run(['bash','-n',str(R/'ops'/f)]).returncode==0 for f in ('certify-b3.sh','certify-compose.sh')))
 with tempfile.TemporaryDirectory() as td:
  env=os.environ.copy();env.pop('VYNT_CERT_DISPOSABLE',None)
  for f in ('certify-b3.sh','certify-compose.sh'):
   p=Path(td)/f;res=subprocess.run(['bash',str(R/'ops'/f),str(p)],env=env,capture_output=True)
   check(f+' recusa execução sem autorização do runner descartável',res.returncode==2 and not p.exists())
  evidence=R/'certification/local/reexecuted-artifacts';cmd=[sys.executable,str(R/'certification/performance_gate.py')]
  check('Gate P95 aceita medições reais aprovadas',subprocess.run(cmd+[str(evidence)],capture_output=True).returncode==0)
  p=Path(td);(p/'b2-load-results.json').write_bytes((evidence/'b2-load-results.json').read_bytes());(p/'b2-media-load-results.json').write_bytes((R/'b2-media-load-before-cache.json').read_bytes())
  check('Gate P95 rejeita evidência histórica negativa B2',subprocess.run(cmd+[str(p)],capture_output=True).returncode!=0)
  (p/'b2-media-load-results.json').unlink();check('Gate P95 rejeita evidência ausente',subprocess.run(cmd+[str(p)],capture_output=True).returncode!=0)
 a=(R/'certification/local/candidate-attempt/stages.tsv').read_text();check('Tentativa real de dependências mantém Compose e SCA bloqueados', 'install\t1' in a and 'compose\tBLOCKED' in a and 'sca\tBLOCKED' in a)
 print('TOTAL',n)
