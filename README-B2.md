# VYNT Beta B2 — Hardening & Performance

**NO-GO para lançamento público.** GO para homologação local isolada, apenas com dados sintéticos. Evolução incremental de B1; SQLite v10. Master Backup preservado separadamente. O ZIP completo inclui B1 original com cadeia histórica A9→A8→A1–A7. O pacote compacto contém todo o código atual, testes, capturas e relatórios, sem repetir ZIPs históricos. Nenhum deploy/contratação/SMTP externo.

## O que mudou
- Busca: tabela derivada normalizada `catalog_search`, índices de categoria e ordenação, invalidação por trigger, refresh na mesma transação de edição/criação e fallback seguro para fonte atual. Limite de quatro consultas de snapshot concorrentes. Não há cache de sessão, dados privados de usuário ou disponibilidade; as regras comerciais permanecem transacionais. Busca conserva semântica de B1.
- MFA administrativo TOTP de seis dígitos, 30 segundos, tolerância ±1 janela, seed de 160 bits cifrada com Fernet e vinculada ao usuário. Rejeita replay dentro da mesma transação de login. Provas de MFA ligadas às sessões; troca de cargo, rotação e restauração revogam acesso. Eventos administrativos append-only. Sem SMS, email como segundo fator, recovery codes ou WebAuthn.
- Backup/auditoria ampliados para detectar inconsistências de busca, vínculos de fatores e provas de sessão. Preservação da proteção de estoque, negociação e privacidade.

## Executar localmente
Somente loopback isolado, Python 3.13, Chromium, OpenSSL e dependências históricas (`requirements-test.txt`) — **não usar em produção**, pois existem advisories. `python build.py` regenera HTML. `sh ops/run-tests.sh` roda as regressões e benchmarks. `python server.py --db /caminho/teste.db add-user teste@example.test`; `python server.py --db /caminho/teste.db serve` é o modo histórico de teste sem MFA obrigatório para contas não enroladas; **nunca expor via proxy ou rede pública**. O teste `test_b2.py` usa modo obrigatório sobre TLS real. Os testes de interface usam ponte HTTP quando navegador direto é bloqueado. `python audit_db.py /caminho/teste.db` é leitura somente. Os testes escrevem apenas em bancos temporários.

## MFA no ambiente de homologação de produção (pendente)
`python ops/init-secrets.py` gera chaves `mail-key`, `metrics-key` e `mfa-key` sem sobrescrever existentes. Configure `VYNT_MFA_KEY_FILE` em `.env` para arquivo privado (0600/0400); ajuste permissões/UID no host conforme README-A9. `infrastructure.py serve` não inicia sem chave MFA válida e as dependências mínimas. Moderadores/revisores não enrolados não conseguem entrar.

Procedimento do operador autorizado, em terminal privado, com ambiente de produção já homologado e volume persistente configurado:
```
docker compose run --rm --no-deps app python server.py --db /data/alpha.sqlite3 set-role moderador@example.test moderator
docker compose run --rm --no-deps app python admin_mfa_cli.py /data/alpha.sqlite3 moderador@example.test /run/vynt-secrets/mfa-key
```
O CLI gera seed aleatória, exibe apenas na sessão de terminal privada e exige confirmação com código do autenticador e palavra ENROLAR. Nunca grave tela/terminal, e-mail, histórico ou compartilhe seed. Repetir procedimento gera novo fator e revoga sessões. Para recuperação, verificar identidade do funcionário por procedimento interno aprovado; não existe recuperação pública. TOTP depende de relógio confiável; não é resistente a phishing. Restauração B2 invalida todos os fatores e sessões e exige reenrolamento por operador. Proteja chaves independentemente dos backups e reconcilie eventos de negócio e exclusões ao restaurar. Docker e procedimento em host externo não foram testados aqui.

## Dependências
Mantidos candidatos Starlette 1.10.0, Pillow 13.0.0 e cryptography 51.0.1; AnyIO 4.13.0 agora explícita. Disponibilidade nas páginas PyPI não comprova instalação. Pip download e download direto de wheel falharam neste ambiente. `requirements-homologation.txt` e `ops/homologate-dependencies.sh` permitem rodar instalação isolada, pip check, inventário, SCA e regressão no host autorizado. Script não executado aqui; gate de versão permanece ativo. `pip-check-local.txt` preserva conflito do moviepy global (não dependência VYNT). Não relaxar o gate.

## Evidências
`AUDITORIA-B2.md` e `HOMOLOGACAO-B2.md`: achados, decisão, 11 gates. `regression-b2-final/`: execução final, códigos de saída e totais. `b2-results.txt`: 40 novas verificações. `b2-media-load-run.txt`: quatro verificações adicionais. `b1-load-results.json`, `b2-load-before-cache.json`, `b2-media-load-before-cache.json` e respectivos logs: evidências históricas e medição negativa preservadas. `b2-load-results.json` e `b2-media-load-results.json`: cargas finais. `runtime-inventory-b2.json` é inventário local, não SCA. `dependency-install-attempt.txt`: bloqueio de instalação. `MANIFESTO.json` e `SHA256SUMS.txt`: integridade de arquivos da distribuição. Capturas são da execução Chromium com dados sintéticos; não são mockups.

## Resultado local
526 verificações herdadas do B1 + 40 B2 (MFA, busca e recuperação) + 4 carga ampliada = 570 aprovadas. Carga original 2.400 anúncios e 24 clientes: 2.080/2.080 HTTP 200, 120 escritas preservadas; P95 leitura 107,97 ms, mista 108,83 ms. Carga ampliada: 2.400 anúncios, 480 fotos sintéticas reprocessadas (80.779.830 bytes); 768/768 HTTP 200, 120 favoritos e oito uploads preservados; P95 geral 127,29 ms, catálogo 131,27 ms. Medição anterior à materialização com fotos: P95 geral 1.064,59 ms e catálogo 1.101,09 ms, meta não atingida. Todos em TLS local, sem proxy e sem rede externa. Resultados não são SLO de produção nem capacidade máxima.

## Próxima prioridade
Homologar dependências em ambiente independente, executar Docker/Caddy, autenticação real em aparelho, SMTP controlado, backup externo e auditoria de segurança. Não adicionar novas funcionalidades antes de eliminar gates de publicação.
