# VYNT Beta B1 — Release Candidate

**NO-GO para publicação externa. Candidato à homologação local.** Evolução do A9, esquema SQLite v9 inalterado. Preserva a Morphosis original, módulos comerciais, testes e cadeia histórica. Master Backup separado. Nenhum deployment, contratação, SMTP externo ou certificado público foi realizado.

## Entrega
- `AUDITORIA-B1.md`: achados, correções, limitações, referências OWASP, WCAG e avisos de dependências.
- `HOMOLOGACAO-B1.md`: 11 critérios de aprovação, instalação privada e procedimento de incidente.
- `README-A9.md`: arquitetura, comandos operacionais, backup/restauração e configuração do A9; prevalecem as restrições B1 abaixo.
- `b1-results.txt`, `b1-gate-results.txt`, `regression-b1-final/`: evidência real dos testes finais; `b1-initial-results.txt`, `regression-b1/`: falhas iniciais preservadas para rastreabilidade.
- `b1-load-results.json`: carga final; `b1-initial-load-results.json`: primeira medição.
- `runtime-inventory.json`: versões observadas no ambiente de teste, não SCA ou SBOM de produção.
- `audit_db.py`: inspeção somente leitura de integridade e invariantes comerciais.
- `requirements-production.txt`: candidatos de produção ainda não executados.

## Correções
Contadores de autenticação persistem mesmo se o bucket da conta já estiver saturado; cabeçalhos únicos validados, roteamento usa caminho ASGI, corpo tem limite durante leitura e timeout total de 10 s. O backup rejeita divergência de estoque, vínculo entre oferta/anúncio/variante e eventos atuais. Remoção de gravações comerciais legadas no armazenamento do navegador; correção de foco inicial; atalho ao catálogo e destaque de foco. Consulta de favoritos limitada à página; normalização ASCII mais barata. O build mantém `Morphosis-original.html` byte a byte. A denominação Alpha em alguns textos internos da interface é legada, não indica outro backend.

## Teste local (somente ambiente isolado)
Python 3.13, Chromium e OpenSSL. `python -m pip install -r requirements-test.txt`; `sh ops/run-tests.sh`. As dependências locais históricas têm advisories conhecidos: **não exponha o serviço**, não processe dados ou uploads não confiáveis. Para visualizar com dados de teste: `python server.py --db /caminho/isolado/teste.db add-user teste@example.test`; `python server.py --db /caminho/isolado/teste.db serve` (somente loopback). `python build.py` regenera o HTML. `python audit_db.py /caminho/isolado/teste.db` verifica sem migração ou escrita.

## Produção privada (pendente)
O Dockerfile usa `requirements-production.txt` (Starlette 1.10.0, Pillow 13.0.0, cryptography 51.0.1; demais diretas preservadas). A instalação da atualização não foi possível neste runtime; o gate de versão de `infrastructure.py serve/worker` bloqueia dependências locais antigas. Passar o gate não significa que o sistema está seguro nem autorizado a publicar. Instale os candidatos em ambiente novo e rode regressão, SCA, build e validação de proxy conforme HOMOLOGACAO-B1. O Docker/Caddy não foram executados aqui. O script de testes usa dependências instaladas; para testar candidatos sem downgrade instale `playwright==1.57.0` separadamente (requirements-test.txt referencia requirements.txt). Nunca use `server.py serve` como servidor de produção.

## Resultado final medido
487 verificações de regressão + 32 verificações B1 + 7 verificações de gate/auditoria = 526 aprovadas na base local. Alguns testes de gate usam versões simuladas explicitamente; não contam como instalação real. 2.400 anúncios sintéticos criados diretamente como fixtures; 1.600 leituras + 360 leituras/120 escritas em carga mista, 24 clientes simultâneos, HTTPS loopback. 2.080/2.080 HTTP 200, todas as 120 escritas persistidas. P95 final 1531,52 ms leitura, 1534,13 ms mista, acima da meta proposta de 1000 ms. Registros de teste separados dos dados reais; browser Chromium com ponte HTTP devido a bloqueio de navegação direta. Sem WCAG certificada, LGPD certificada, auditoria externa ou capacidade máxima comprovada. Não confundir latência e vazão local com produção.
