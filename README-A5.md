# VYNT Alpha A5 — Business Pro

Evolução do núcleo independente Alpha A4, não recuperação do Genesis. Piloto local fechado, não homologado para exposição pública. Preserva `Morphosis-original.html`; A4 original incluído em `checkpoints/`, assim como A1–A3 e Connect R2. Master Backup separado com hash de referência. Consulte README-A1.md a README-A4.md para o histórico.

## Business Pro

- **Visão geral**: snapshot transacional, somente a conta autenticada como vendedora, histórico integral (sem filtro de datas). Propostas abertas, reservas ativas e conclusões bilaterais são estados mutuamente exclusivos. Valores são soma de quantidade × preço unitário atual acordado, em centavos inteiros representados por strings no JSON e BigInt na interface. Não representam receita, pagamento, entrega verificada, caixa, lucro ou valor de vendas externas. Recusas, retiradas e cancelamentos nunca contam como concluídos. Funil histórico conta propostas únicas criadas, propostas que chegaram a uma reserva (inclusive posteriormente canceladas) e as concluídas. Não soma etapas nem mede taxa de conversão por coorte temporal. Contagem de aguardando vendedor considera turno real. Atualização manual, sem polling.
- **Estoque**: físico, reservado, saldo total e saldo disponível nos anúncios publicados. Saldo total inclui anúncios pausados e restritos; saldo publicado não inclui esses estados. Controle detalhado por variante reutiliza as operações A4 com revisão, validação de saldo, histórico e bloqueios. Não há ajuste em massa. O painel de inventário é paginado e filtrável por situação do anúncio. Estado de estoque inconsistente no resumo retorna 409.
- **Negociações**: lista de vendas da conta, filtros por estado e acesso ao detalhe A4. Compras continuam em Minhas negociações. Páginas de 20, ordenação estável dentro de cada consulta; operações entre páginas podem deslocar linhas. Não há cache de valores sensíveis nem exportação de contatos.
- **CRM**: agrupa compradores vinculados ao vendedor por conversas ou ofertas existentes, incluindo conversas sem propostas. Não fornece e-mail, telefone, ID de conta ou histórico de outros vendedores. Referência de contato é uma conversa/uma oferta da relação, não ID global da conta; rótulo pode passar de P- para C- quando surgir conversa. Notas e estágios pertencem à relação vendedor-comprador; estágios `new`, `followup`, `waiting`, `archived` são somente organizacionais. Arquivar não encerra proposta nem cancela reserva. Nota opcional de até 500 caracteres, sem controles, armazenada como texto e mostrada via value/DOM seguro; não inclua dados sensíveis. A primeira atualização exige revisão 0, cada edição incrementa revisão. Uma tentativa concorrente obsoleta recebe 409; recarregue antes de reenviar. Limite de 120 alterações/hora/conta. Não há histórico de versões da nota, criptografia individual no banco, exportação ou gestão de retenção; não confundir com log auditável de negociação.
- **Revisão 48h**: reservas ativas com idade >=48 horas (UTC Unix), mais antigas primeiro; inclui anúncios restritos e pausados. Fila é consultiva: sem liberação automática, sem decisão administrativa, sem pagamentos/estornos. Encerramento segue consenso A4. Ausência de participante pode manter estoque bloqueado.
- **Radar**: reutiliza integralmente a agregação A3, respeitando consentimento, categorias, mínimo de cinco contas e faixas de demanda não atendida. Sem identificação de interessados ou garantia de vendas. Se Radar ocupado, apenas sua seção fica indisponível; demais dados continuam consultáveis.
- **Interface Morphosis**: entrada pela conta ou atalho autenticado na tela inicial, painel responsivo com seis seções, cartões de valores, funil proporcional, filtros, paginação, edição CRM e atalhos aos fluxos existentes. Sem dados de demonstração em operação. Mantém os três temas e preferência de movimento da Morphosis; nenhum motor ou dependência externa adicional. `build.py` reconstrói o HTML usando os arquivos fonte.

## API incremental

Prefixo `/widget-api/v1`. Toda rota requer sessão ativa. Mutação exige JSON, origem e CSRF válidos; revisão evita reenvio que sobrescreva outra edição. Consultas aceitam somente os parâmetros listados, máximo 20 registros por página. `page` inteiro positivo até seis dígitos, limitado à última página.

| Método | Rota | Parâmetros / corpo |
|---|---|---|
| GET | `/business/dashboard` | resumo próprio, `as_of`, `period=all_time`, `payment_verified=false`, `states`, `funnel`, `listings`, `stock`, `review_due`, `awaiting_seller`, `contacts` |
| GET | `/business/deals` | `page`, `state=all/pending/reserved/completed/declined/withdrawn/cancelled` |
| GET | `/business/inventory` | `page`, `status=all/published/paused/restricted` |
| GET | `/business/crm` | `page`, `stage=all/new/followup/waiting/archived` |
| PUT | `/business/crm/{offer\|conversation}/{id}` | `stage`, `note`, `revision`; somente vendedor da relação |
| GET | `/business/review` | `page` |
| GET | `/business/opportunities` | faixas Radar existentes |

`business.py` mantém as consultas e gravações no mesmo `Store.dispatch` e na transação de leitura/escrita da conta. Índices por vendedor, estado e relacionamento; migração v4→v5 adiciona tabela de notas CRM e índices, sem reescrever anúncios, estoque ou acordos. Regressões anteriores ajustam somente as expectativas de `user_version=5` e os rótulos correspondentes. O modelo não presume pagamentos. Nenhum acesso público foi realizado.

## Instalação / migração

Python 3.11+, `python -m venv .venv`, ative o ambiente, `python -m pip install -r requirements.txt`, `python build.py`. Crie contas por `python server.py add-user vendedor@example.test` (senha digitada). `python server.py serve`, acesso local http://127.0.0.1:8000. Entre na conta, abra Business Pro. Sem credenciais padrão.

Para A4 existente, pare o servidor e execute `python backup_db.py alpha.sqlite3 alpha-a4-backup.sqlite3`; depois `python backup_db.py alpha.sqlite3 alpha-a5.sqlite3`; inicie `python server.py --db alpha-a5.sqlite3 serve`. As migrações de A1–A4 também funcionam. Não usar banco Genesis. A4 não abre banco v5: rollback é restaurar cópia pré-migração em outro caminho, sem sobrescrever o arquivo migrado. Backup contém dados privados e deve ser protegido. Confirme estoques migrados (A4) antes de negociar.

## Testes

`python -m pip install -r requirements-test.txt`; execute `python test_alpha.py`, `python test_a2.py`, `python test_a3.py`, `python test_a4.py`, `python test_a5.py`. Chromium em `/usr/bin/chromium` ou variável `CHROMIUM`. Os testes usam contas, anúncios e mensagens sintéticos em SQLite temporário, Uvicorn via TCP real, e concorrência real de threads HTTP. O ambiente bloqueia navegação nativa Chromium; o teste usa HTML real via `set_content`, ponte HTTP e cookies Python/localStorage simulado. Capturas demonstram dados gerados durante os testes, não usuários comerciais. Não homologado transporte nativo, CSP efetiva no navegador, aparelhos físicos, acessibilidade completa, carga, multi-instância ou publicação. Consultas atuais são para piloto; dimensionar retenção, volume, paginação e performance antes de produção. Os testes Morphosis isolados históricos e Genesis não foram reexecutados; a regressão executada é A1–A4.

## Próximas pendências

Shield: moderação de denúncias, recursos e revisão administrativa de conflitos com autorização e evidência, sem ação financeira implícita. Identity: cadastro e recuperação segura de contas, sessões, privacidade e retenção/LGPD. Operação: segurança, testes nativos, carga, monitoramento, implantação privada e homologação antes de exposição pública.

Resultado final: **268 verificações aprovadas** (50 A1 + 48 A2 + 52 A3 + 70 A4 + 48 A5). A5: 35 verificações HTTP/SQLite e 13 de interface. A segunda rodada revelou ambiguidade de seletores ao acrescentar o atalho; foi corrigida e todas as suítes reexecutadas no código final.
