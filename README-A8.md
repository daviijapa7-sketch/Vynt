# VYNT Alpha A8 — Privacy

Evolução incremental do Alpha A7 Identity, núcleo independente do Genesis. Master Backup separado; Alphas A1–A7 preservados, incluindo seus ZIPs originais no pacote completo. Morphosis-original.html permanece idêntico. Não houve implantação pública, entrega SMTP externa ou certificação LGPD.

## Funcionalidades

- Minha conta → VYNT Privacy (também acessível a partir de Identity). Interface com os dois consentimentos opcionais existentes no Radar, histórico de alterações, download JSON, solicitação de encerramento e cancelamento. Os controles são independentes e desativados por padrão para novos usuários. O estado previamente escolhido no A7 é preservado, sem fabricar histórico retroativo. Cada mudança efetiva, inclusive no painel Radar anterior, registra evento com finalidade, valor, política técnica e timestamp via triggers na mesma transação. Revogação interrompe o uso das preferências; não elimina automaticamente os registros de alertas existentes. O usuário pode solicitar eliminação.
- Exportação autenticada em JSON, restrita ao próprio titular pelo ID da sessão, sem parâmetro de usuário. Allowlist de campos: conta, perfil, preferências, anúncios, metadados de fotos, favoritos, procuras, alertas, estoque próprio, ações comerciais, mensagens e denúncias de autoria própria, recursos próprios, pedidos e eventos Privacy. Não serializa hashes de senha, credenciais de sessão, CSRF ou tokens. Não promete detectar segredos/PII de terceiros escritos em campos livres pelo próprio usuário. Conversas recebidas, notas CRM, dados em registros de terceiros, arquivos de fotos e outros dados não estruturados exigem atendimento individual. O JSON não equivale a uma exportação completa ou portabilidade regulatória.
- Encerramento: confirmação explícita `ENCERRAR`, reautenticação Argon2id fora do lock de escrita, limite de 6 verificações por e-mail/15 min e 40 por IP/15 min (janelas fixas), revalidação de sessão e hash da senha dentro da transação, CSRF, máximo de 5 solicitações novas/24h, índice único para pedido aberto e controle de revisão. Estado pending/held/cancelled/processed. O pedido não desativa a conta antes de processamento. Contas administrativas requerem atendimento manual; não há rota HTTP para execução administrativa.
- Operador local processa somente pedido existente e revisão atual. Antes de minimizar qualquer dado, reavalia a existência de histórico administrativo, propostas/reservas ativas, qualquer negociação anterior, conversas, CRM e registros do Shield/moderação. Havendo algum, o pedido fica held com motivos técnicos. Não altera estoque, pagamentos, propostas, reservas ou evidências. O usuário pode cancelar um pedido ainda aberto. Casos compartilhados ficam pendentes de análise individual: o software não tem decisão automática de eliminação parcial/retirada do impedimento, nem prazos jurídicos automáticos.
- Contas sem histórico compartilhado são desativadas; sessões, tokens, perfil, fotos, procuras, preferências, alertas, favoritos, chaves operacionais próprias e limites associados ao e-mail são eliminados. Anúncios são retirados do catálogo, título/cidade e rótulos de variantes substituídos. E-mail vira identificador aleatório não roteável; senha substituída por hash inutilizável e conta fica inativa. ID residual, metadados numéricos de inventário e registros de auditoria são preservados. **É minimização e pseudonimização, não anonimização irreversível**. Registros históricos, backups e informações que terceiros possuam podem permitir reidentificação. `secure_delete=ON` não assegura apagamento físico de WAL, backups, cópias ou dispositivos.
- Retenção executável manualmente ou via agendador local do operador: sessões/códigos expirados, janelas antigas dos limites de autenticação/Radar/Trade. A execução grava contagens, não segredos. Não remove automaticamente registros comerciais ou de auditoria. Eventos de consentimento/solicitação/decisão e execuções de retenção usam triggers que bloqueiam UPDATE/DELETE comuns, mas não são invioláveis frente a administrador SQLite. A auditoria não identifica nominalmente o operador local; exportações GET não são registradas por esse módulo. Sem MFA administrativa ou segregação de papéis operacionais de privacidade ainda.

## Rotas

Prefixo `/widget-api/v1`; sessão válida em todas as rotas. Mutações exigem JSON, Origin e CSRF válidos. O servidor mantém Cache-Control: no-store.

| Método | Rota | Dados |
|---|---|---|
| GET | `/privacy/status` | Nenhum; preferências, pedidos e razões de revisão do titular |
| GET | `/privacy/export` | Nenhum; JSON restrito ao titular |
| PUT | `/privacy/consents` | alerts e opportunities (booleanos) |
| POST | `/privacy/deletion` | password, confirm='ENCERRAR' |
| POST | `/privacy/deletion/cancel` | id, revision |

## Operação local e migração

Python 3.11+, ambiente virtual, `python -m pip install -r requirements.txt`, `python build.py`. Pare o A7 e faça cópias novas (nunca sobrescreva):

```sh
python backup_db.py alpha.sqlite3 alpha-a7-backup.sqlite3
python backup_db.py alpha.sqlite3 alpha-a8.sqlite3
python server.py --db alpha-a8.sqlite3 serve
```

Acesse http://127.0.0.1:8000. A migração v7→v8 é transacional, acrescenta tabelas, índices e triggers Privacy, sem recriar usuários, consentimentos históricos ou modificar acordos. A8 aceita bancos Alpha v1–v8; A7 não abre v8. Para rollback use cópia pré-migração em caminho distinto; não restaure dados eliminados sem procedimento autorizado para reaplicar pedidos e verificar retenção.

CLI de operador local autorizado (fora do servidor HTTP):

```sh
python server.py --db alpha-a8.sqlite3 privacy-queue
python server.py --db alpha-a8.sqlite3 privacy-process ID REVISION
python server.py --db alpha-a8.sqlite3 privacy-retention
```

Antes de processar, valide o pedido e o contexto fora do sistema conforme procedimento do controlador. O CLI não oferece override de impedimentos. A fila contém até 100 pedidos ordenados por criação, sem e-mail. Proteja o acesso ao sistema operacional e ao banco. Sem orquestrador/agendamento instalado: configure a manutenção local e monitore sucesso/falhas. `PRIVACY-LGPD.md` detalha decisões, fontes oficiais e pontos jurídicos pendentes. A política exibida é técnica do piloto e não substitui aviso formal.

## SMTP

Configuração herdada do A7. Consulte README-A7.md. Sem SMTP configurado, cadastro/reset/verificação continuam retornando 503. Nenhuma entrega externa foi realizada ou validada pelo A8. Não inclua credenciais no ZIP.

## Validação

`python -m pip install -r requirements-test.txt`; execute `python test_alpha.py`, `python test_a2.py`, `python test_a3.py`, `python test_a4.py`, `python test_a5.py`, `python test_a6.py`, `python test_a7.py`, `python test_a8.py`. Relatórios atuais em regression-a8/ e a8-results.txt. As expectativas de versão de esquema foram atualizadas para v8 e fixture de migração A6 remove os objetos A8 antes de reconstruir a versão anterior; nenhum teste de funcionalidade foi removido. 381 verificações anteriores + 58 novas (52 servidor/SQLite, 6 interface) = 439 verificações aprovadas. No primeiro teste A8, um seletor de teste de cancelamento era ambíguo por coincidir também com o toast; corrigido no teste e suíte A8 inteira reexecutada. Testes com Uvicorn TCP local, SQLite temporário, concorrência e Chromium; navegação direta bloqueada pelo ambiente, ponte HTTP real e armazenamento local simulado. Download JSON efetivo observado. Capturas em cinco larguras (320, 375, 390, 768, 1280 px). Sem testes de carga, auditoria independente, homologação em hardware físico, CSP/cookies em navegador conectado diretamente ou apagamento forense. Não é certificação LGPD.

## Próxima etapa

Infraestrutura e operação: implantação privada com TLS, variáveis de ambiente e segredos, banco persistente e backups com ciclo de retenção/restauração, fila de e-mail durável, observabilidade sem PII desnecessária, testes de carga, revisão de privacidade e critérios de go/no-go antes de publicação. Não abrir o piloto ao público antes de homologação operacional e jurídica.
