# VYNT Alpha A6 — Shield

Evolução incremental do Alpha A5 (Business Pro), núcleo independente do Genesis. Piloto local fechado. Preserva Morphosis-original.html, A1–A5 e Connect R2 nos checkpoints; Master Backup permanece separado, identificado por SHA-256. O histórico de A1–A5 está nos README anteriores.

## Shield

- Conta comum: denuncia anúncios publicados de terceiros, acompanha próprios casos; dono recebe decisão de restrição e pode recorrer; denunciante pode recorrer do arquivamento. Motivos: suspeita de fraude, item proibido, informação enganosa, abuso, outro. Relato e recurso de até 1.000 caracteres são privados à parte autora e equipe autorizada. A fundamentação administrativa é visível às partes; não inclua dados pessoais. Há até 10 novos casos em 24 horas por conta, até 20 casos em andamento, deduplicação por denunciante/anúncio e por reserva ativa. A mesma chave idempotente retorna a confirmação original, inclusive depois do encerramento; reenvios com dados divergentes retornam 409.
- Moderador: avalia denúncias em fila, arquiva ou restringe com fundamentação. Restrição oculta anúncio do catálogo, Radar e acesso público a fotos; não cancela acordos nem devolve estoque. O dono pode recorrer. Se a denúncia for arquivada, o denunciante pode recorrer. Não há suspensão de conta nem remoção destrutiva de dados.
- Revisor: papel exclusivo, decide recursos após a primeira decisão. Pode manter a decisão ou reverter uma restrição do próprio caso, restaurando o estado anterior (publicado/pausado), somente se o registro de moderação continuar sendo o mais recente. Se reverter arquivamento, reabre o caso para outro moderador; caso este restrinja, o dono ainda pode recorrer a outro revisor. Não pode assumir restrições anteriores externas ao Shield. Cada conta administrativa atua uma única vez em um mesmo caso, mesmo após troca de papel. Nenhum funcionário decide causa própria ou da qual seja parte. Fila e detalhe são autorizados no servidor, histórico de ações da função disponível aos responsáveis ainda habilitados.
- Conflitos de reservas: qualquer participante pode solicitar revisão de reserva ativa, inclusive antigas ou de anúncio restrito. Uma revisão ativa por oferta. Moderador registra recomendação e revisor distinto conclui análise consultiva. Contexto administrativo restrito inclui dados atuais do anúncio, estado/votos/quantidade/valor e eventos da negociação, sem chat, CRM, senhas, e-mails ou acesso geral às ofertas de terceiros. Partes consultam o estado real do negócio. O fluxo não congela nem altera votos, estoque ou estado comercial. Somente o consenso original A4 conclui ou cancela; a fila A5 mantém reservas antigas enquanto ativas. Nenhuma decisão administrativa libera estoque, verifica pagamentos, transfere fundos, determina estorno ou obriga as partes. Não há adjudicação coercitiva.
- Auditoria: eventos por revisão com ator, função, ação, estado, justificativa e horário, gravados atomicamente junto da decisão. Triggers bloqueiam UPDATE/DELETE normais nas tabelas de auditoria. Não constitui log inviolável contra quem possui acesso administrativo direto ao SQLite. Operador local provisiona funções e alterações são auditadas (identidade do operador não registrada), com revogação das sessões da conta afetada. O comando legado `restrict` continua disponível para intervenção local de emergência, sem ator Shield; não possui reversão via Shield. Proteja o acesso ao banco e ao terminal. Não há acesso administrativo público, cadastro público, identidade verificada, anexos de evidência, análise automatizada de fraude, moderação visual ou sanções de conta.
- Interface Morphosis: entrada em Sua conta → VYNT Shield, ação Denunciar anúncio no detalhe e Solicitar revisão Shield na reserva; fila de trabalho e histórico de função somente para equipe autorizada. Painéis de casos, decisões, recursos, contexto e histórico com textos inseridos via DOM seguro. Temas preservados, sem dependências adicionais. Os indicadores A5 continuam separados de pagamentos.

## API

Prefixo `/widget-api/v1`. Sessão ativa em todas as rotas. POST/PUT exigem origem válida, CSRF, JSON, chave idempotente de 16–100 caracteres. GET aceita apenas os filtros documentados. Revisões concorrentes são serializadas pelo `BEGIN IMMEDIATE` e a segunda operação recebe 409 ou 404 conforme visibilidade. Limite 20 casos/página.

| Método | Rota | Campos |
|---|---|---|
| GET | `/shield/panel` | `scope=mine/queue/handled`, `page` |
| GET | `/shield/cases/{id}` | detalhe autorizado e histórico |
| POST | `/shield/cases` | `kind=listing/trade`, `target`, `category=fraud/prohibited/misleading/abuse/other`, `reason` |
| PUT | `/shield/cases/{id}` | `action`, `revision`, `reason`; ações `dismiss`, `restrict`, `appeal`, `uphold`, `overturn`, `recommend`, `review` conforme estado e função |

## Instalação e migração

Python 3.11+, `python -m venv .venv`, ative, `python -m pip install -r requirements.txt`, `python build.py`. Crie contas distintas com `python server.py add-user moderador@example.test` e `python server.py add-user revisor@example.test` (senha solicitada). Atribua papéis pelo operador local:

```
python server.py set-role moderador@example.test moderator
python server.py set-role revisor@example.test reviewer
python server.py serve
```

Para revogar: `python server.py set-role moderador@example.test member`. Acesse http://127.0.0.1:8000. Para todos os comandos com banco específico, forneça `--db CAMINHO` antes do subcomando. Não existem credenciais padrão. Se houver apenas um moderador/revisor, determinados casos reabertos podem exigir provisionamento de outra conta independente.

Pare A5; execute `python backup_db.py alpha.sqlite3 alpha-a5-backup.sqlite3` e `python backup_db.py alpha.sqlite3 alpha-a6.sqlite3`. Inicie `python server.py --db alpha-a6.sqlite3 serve`. Migração v5→v6 é transacional, acrescenta tabelas/índices/triggers, sem reescrever acordos, estoques ou CRM. Migrações A1–A4 preservadas; não usar banco Genesis. A5 não abre v6: rollback usa cópia pré-migração em outro caminho. Backup inclui dados privados: proteja-o. Teste `python backup_db.py alpha-a6.sqlite3 alpha-a6-copy.sqlite3` em arquivo não existente.

## Testes e limites

`python -m pip install -r requirements-test.txt`; execute `python test_alpha.py`, `python test_a2.py`, `python test_a3.py`, `python test_a4.py`, `python test_a5.py`, `python test_a6.py`. Usam SQLite temporário, Uvicorn via TCP local, concorrência por threads e Chromium (variável CHROMIUM ou `/usr/bin/chromium`). Navegação nativa Chromium bloqueada pelo ambiente; testes de interface via set_content, ponte HTTP real e armazenamento simulado. Não equivalem a testes de transporte nativo/CSP efetiva, dispositivos físicos, carga ou auditoria independente. A regressão é dos Alphas A1–A5, não suítes isoladas históricas Morphosis ou Genesis. Expectativas de versão do banco anteriores atualizadas para 6. As capturas são dados sintéticos criados nos testes. A falha de auditoria foi injetada no SQLite, não em produção. Limites por conta não substituem prevenção distribuída de spam, operação multi-instância ou segurança de produção.

Próxima prioridade: Identity (cadastro seguro, verificação de e-mail, recuperação de conta, gestão de sessões), privacidade/retenção, operações e homologação. Sem publicação na internet.

Resultado final: **326 verificações aprovadas** (50 A1 + 48 A2 + 52 A3 + 70 A4 + 48 A5 + 58 A6). A6: 51 verificações de servidor/migração/SQLite e 7 de interface. As cinco suítes anteriores foram reexecutadas sobre o código final; o cabeçalho móvel foi corrigido após inspeção da captura. Consulte `a6-results.txt`, `regression-*-a6.txt` e `integrity-a6.txt`.
