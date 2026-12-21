"""Fail closed on missing measurements, non-200 responses, or P95 >= 1s."""
import json,sys,math
from pathlib import Path
root=Path(sys.argv[1]);a=json.loads((root/'b2-load-results.json').read_text());b=json.loads((root/'b2-media-load-results.json').read_text())
assert a['catalog_records']==b['catalog_records']==2400 and a['concurrency']==b['concurrency']==24 and b['initial_processed_images']==480
for name,m,n in [('read',a['read'],1600),('mixed',a['mixed_360_reads_120_writes'],480),('media_all',b['all'],768),('media_catalog',b['by_kind']['catalog'],480)]:
 assert m['requests']==n and m['status']=={'200':n} and math.isfinite(m['p95_ms']) and 0<=m['p95_ms']<1000,(name,m)
 print('PASS',name,'P95',m['p95_ms'])
