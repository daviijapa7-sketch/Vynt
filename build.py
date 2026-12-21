from pathlib import Path
import re,sys
src=Path(sys.argv[1] if len(sys.argv)>1 else 'Morphosis-original.html')
s=src.read_text()
s,n=re.subn(r'const data=\[.*?\];const cats=', 'const data=[];const cats=',s,count=1);assert n==1
s=s.replace("try{fav=new Set(JSON.parse(localStorage.getItem('vynt-widget-fav')||'[]'))}catch{}",'')
# Encode strings only at HTML insertion points; leave search/comparison raw.
s=re.sub(r"try\{fav=new Set\(JSON.parse\(localStorage.getItem\('vynt-widget-fav'\).*?catch\{\}",'',s,count=1)
s=re.sub(r"function save\(\)\{try\{localStorage.setItem\('vynt-widget-fav'.*?catch\{\}\}",'function save(){}',s,count=1)
s=re.sub(r"function restoreDraftFields\(\)\{.*?catch\{\}\}\}",'function restoreDraftFields(){}',s,count=1)
s=s.replace("try{localStorage.setItem('vynt-widget-'+e.target.id,JSON.stringify(values));notify('Rascunho de teste salvo neste dispositivo.')}catch{notify('Armazenamento local indisponível.')}","notify('Use a publicação conectada.');")
s=s.replace('const data=[];', '''const escapeHTML=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const data=[];''')
for field in ('title','category','city','condition'):
 s=s.replace('${x.'+field+'}', '${escapeHTML(x.'+field+')}')
s=s.replace('${art[x.kind]}','${art[x.kind]||\'\'}').replace('<small>Ilustração</small>','<small>Sem foto</small>')
s=s.replace('<svg viewBox="0 0 200 160" aria-hidden="true">${art[x.kind]||\'\'}</svg>', '<svg viewBox="0 0 24 24" aria-hidden="true" style="width:38px;height:38px;stroke:currentColor;stroke-width:1.4"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="2"/><path d="m3 18 6-6 4 4 3-3 5 5"/></svg>')
s=s.replace('Exemplo demonstrativo, sem vendedor real.','Dados do serviço conectado.').replace('Produto ilustrativo; contato indisponível neste laboratório.','Converse pelo VYNT. Não compartilhe senhas ou códigos.').replace('Catálogo demonstrativo. Compare os atributos disponíveis.','Compare os atributos recebidos do serviço.').replace('Sua coleção local.','Coleção da conta.').replace('Este laboratório não executa correspondências reais.','Consulte suas procuras e alertas no Radar Intelligence.').replace('Nenhum anúncio será publicado.','Revise os dados antes de publicar.').replace('Demonstração local.','Envio ao serviço conectado.').replace('Salvar procura de teste','Registrar procura').replace('Salvar rascunho de teste','Publicar anúncio').replace('Laboratório de interface, sem autenticação real.','A autenticação é administrada pelo serviço conectado.')
s=s.replace('Laboratório independente de interface. Produtos, valores e ilustrações são demonstrativos. Nenhuma negociação real.','VYNT Alpha — acesso restrito. Sem processamento de pagamentos nesta versão.')
s=s.replace('<form class="searchbar" id="search">','<div id="bridgeStatus" role="status" style="padding:12px 15px;margin:0 0 12px;border:1px solid var(--line);border-radius:12px;background:var(--panel)">Conectando ao serviço…</div><form class="searchbar" id="search">',1)
s=s.replace("function draft(k){try{const v=JSON.parse(localStorage.getItem('vynt-widget-'+k));return v&&typeof v==='object'?v:null}catch{return null}}", 'function draft(k){return null}')
s=s.replace('function restoreDraftFields(){','function restoreDraftFieldsLegacy(){').replace('modal.showModal();restoreDraftFields()', 'modal.showModal()')
s=s.replace('O que você busca, encontra você.','Registre o que procura.').replace('Registre sua procura e encontre produtos compatíveis.','Salve sua procura e ative alertas para receber correspondências.');
s=s.replace('Converse pelo VYNT. Não compartilhe senhas ou códigos.</p>`)', 'Converse pelo VYNT. Não compartilhe senhas ou códigos.</p><button class="primary" data-alpha-contact="${x.id}">Conversar com vendedor</button>`)');
# Pagination and search belong to the server, not the current page of cards.
s,n=re.subn(r"let items=data\.filter\(x=>.*?\);if\(\$\('#sort'\)\.value==='asc'\)items\.sort\(\(a,b\)=>a\.price-b\.price\);if\(\$\('#sort'\)\.value==='desc'\)items\.sort\(\(a,b\)=>b\.price-a\.price\);", "let items=data.slice();",s,count=1);assert n==1
s=s.replace('</style></head>',Path(__file__).with_name('gallery.css').read_text()+'\n'+Path(__file__).with_name('radar.css').read_text()+'\n'+Path(__file__).with_name('trade.css').read_text()+'\n'+Path(__file__).with_name('business.css').read_text()+'\n'+Path(__file__).with_name('shield.css').read_text()+'\n'+Path(__file__).with_name('identity.css').read_text()+'\n'+Path(__file__).with_name('privacy.css').read_text()+'\n</style></head>',1)
s=s.replace('</script></body></html>',Path(__file__).with_name('bridge.js').read_text().replace('// TRADE_UI_INSERT',Path(__file__).with_name('trade-ui.js').read_text()).replace('// BUSINESS_UI_INSERT',Path(__file__).with_name('business-ui.js').read_text()).replace('// SHIELD_UI_INSERT',Path(__file__).with_name('shield-ui.js').read_text()).replace('// IDENTITY_UI_INSERT',Path(__file__).with_name('identity-ui.js').read_text()).replace('// PRIVACY_UI_INSERT',Path(__file__).with_name('privacy-ui.js').read_text())+'\n</script></body></html>')
s=s.replace('<title>VYNT — Morphosis 6.0</title>','<title>VYNT — Beta B2</title>')
s=s.replace("$('#mcompareclear').onclick=()=>{selected.clear();sync();$('#sort').focus()}","$('#mcompareclear').onclick=e=>{selected.clear();sync();if(e.isTrusted)$('#sort').focus()}",1)
s=s.replace('<body><main class="shell">','<body><a class="b1-skip" href="#catalogtitle">Ir ao catálogo</a><main class="shell">',1).replace('id="catalogtitle"','id="catalogtitle" tabindex="-1"',1)
s=s.replace('</style></head>',Path(__file__).with_name('b1.css').read_text()+'\n</style></head>',1)
s=s.replace('</script></body></html>',Path(__file__).with_name('b1-ui.js').read_text()+'\n</script></body></html>',1)
Path(__file__).with_name('index.html').write_text(s)
