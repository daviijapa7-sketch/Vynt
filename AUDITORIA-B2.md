# VYNT Beta B2 — auditoria incremental

**NO-GO público; GO para teste local isolado com dados sintéticos.** Base B1 intacta. Migração v9→v10. Não é auditoria independente nem certificação.

| Achado / risco B1 | Tratamento B2 | Resultado / limite |
|---|---|---|
| P95 de catálogo acima de 1 s | Índices por categoria/ordenação; limita concorrência de snapshots a 4 threads; tabela derivada de busca normalizada com invalidação SQL na alteração de título, cidade ou categoria; recomposição no mesmo commit de anúncio; fallback para texto atual quando registro derivado ausente. | Busca mantém semântica de substring, acentos e caso; sem cache de respostas, sessão ou disponibilidade. Medições locais aprovadas, VPS pendente. |
| Consulta Unicode concorrente sobre catálogo acentuado | Primeira tentativa com fast path ASCII reduziu latência do cenário B1, mas teste ampliado com imagens e acentos falhou na meta. Substituída por materialização exata da normalização. | Evidência negativa mantida em `b2-media-load-before-cache.json` e `.txt`; teste repetido após correção. |
| Ausência de MFA administrativo | TOTP RFC 6238, SHA-1, 6 dígitos / 30 s, seed aleatória de 160 bits cifrada por Fernet com chave distinta da fila de e-mails, vinculada ao ID; tolerância ±1 período; contador de uso persistente; autenticação e consumo do código na mesma transação do cookie de sessão. | Teste com dois logins TLS simultâneos: um 200 e um 401. Produção exige chave e MFA de moderador/revisor, sem fallback por e-mail. TOTP não é resistente a phishing. |
| Sessões administrativas antigas / troca de função | Sessões exigem prova MFA no modo obrigatório; cadastro/rotação e mudança de função revogam sessões; despromoção remove fator; restauração remove fatores e provas administrativas, requer novo enrolamento. | Testado com duas contas; cadastro de fator é exclusivamente por operador confiável, terminal privado, não há reset público ou recovery codes. |
| Auditoria e consistência de novas tabelas | Eventos administrativos append-only com triggers; verificação de esquema, fator vinculado a função, prova vinculada a sessão e igualdade do texto normalizado nas auditorias/backups. | Testes de corrupção de cópia e bloqueio de UPDATE/DELETE; não é inviolável contra administrador do SQLite. |
| Dependências vulneráveis/antigas | Mantidos candidatos de produção definidos no B1: Starlette 1.10.0, Pillow 13.0.0, cryptography 51.0.1; AnyIO 4.13.0 passa a ser dependência direta. Gate produtivo não foi relaxado. | Pip download indisponível; tentativa alternativa de wheel oficial também falhou. Não foram instaladas/homologadas as versões novas. SCA, lock transitivo com hashes e scanner de imagem pendentes. `pip check` global indicou conflito do moviepy (fora da pilha VYNT). |
| Proteções anteriores de requisições, autenticação, estoque, privacidade | Preservadas e reexecutadas as suítes anteriores sobre esquema v10. | 526 verificações herdadas e 44 novas. A regressão de migração foi adaptada apenas à versão 10 e à remoção das novas tabelas/índices de fixtures que simulam esquemas anteriores; B1 original preservado. |

## Referências
- RFC 6238: https://www.rfc-editor.org/rfc/rfc6238.html (incluindo vetores oficiais, apêndice B).
- OWASP MFA Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Multifactor_Authentication_Cheat_Sheet.html
- PyPI: https://pypi.org/project/starlette/1.10.0/ ; https://pypi.org/project/pillow/13.0.0/ ; https://pypi.org/project/cryptography/51.0.1/
- Avisos, análise e critérios herdados: `AUDITORIA-B1.md`, `HOMOLOGACAO-B1.md`.

## Limites de segurança e arquitetura
A aplicação segue restrita a um host/SQLite WAL. Não há teste independente, serviço de e-mail externo, Docker/Caddy executados, backup off-site, hardware de autenticação ou homologação legal. MFA por TOTP não substitui WebAuthn, supervisão de operadores, proteção de chaves, NTP, gestão de dispositivos e resposta a incidentes. Os testes de regressão legados instanciam a aplicação com modo MFA obrigatório desligado para reproduzir a lógica comercial anterior, apenas em loopback; o teste B2 usa `require_mfa=True`. `infrastructure.py serve` exige modo MFA obrigatório e as versões mínimas de produção. Nunca publique `server.py serve` (modo local de teste). Não há autorização para lançamento externo. 

O índice derivado contém somente texto dos anúncios e é invalidado também por alteração decorrente de Privacy. Backups antigos ainda contêm dados históricos e credenciais cifradas; reconciliar exclusões e proteger chaves fora do backup. Não alegar anonimização definitiva. Sem pagamento verificado, sem liberação unilateral de reservas. Testes de latência são locais, com catálogo sintético, não medem WAN, proxy, VPS, aparelhos físicos ou escala máxima.
