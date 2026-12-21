# VYNT Alpha A7 — Identity

Evolução incremental do A6 Shield, núcleo independente do Genesis. Master Backup separado; checkpoints Alpha A1–A6 incluídos e intactos; Morphosis original intacta. Histórico em README-A1.md até README-A6.md. Nenhuma implantação pública ou entrega SMTP externa comprovada.

## Identity

- Cadastro em duas fases: solicitação de código (somente e-mail) e confirmação com código, nome e senha escolhida **após** a prova de posse do endereço. Não há conta ou credencial pré-cadastrada pelo solicitante. Conta nova sempre tem função member; não aceita elevação de privilégios. Endereços ASCII normalizados em minúsculas; IDN/endereços internacionalizados não suportados nesta versão.
- Senhas 12–128 caracteres, Argon2id com parâmetros herdados do A6, limite de quatro cálculos simultâneos. Tokens de 256 bits gerados por secrets, armazenados apenas por SHA-256 no SQLite; vinculados ao endereço/finalidade e, para contas existentes, ao ID; validade de 15 minutos; consumo único dentro de BEGIN IMMEDIATE. A senha é calculada fora da transação, com revalidação do token dentro dela. Sem códigos em respostas HTTP, URLs ou logs de aplicação. Contas provisionadas antigas continuam funcionando, sem verificação fictícia; podem verificar o e-mail estando autenticadas. Recuperação pública apenas para contas member ativas; ao trocar a senha, todas as sessões e tokens pendentes são revogados. Trocas de função Shield invalidam sessões e tokens pendentes. Recuperação de funcionários depende do operador (procedimento operacional de reset de staff ainda pendente; não se deve demover para contornar proteção).
- Limites persistentes: 6 solicitações e 6 confirmações por e-mail por janela fixa de 15 min, 40 de cada por IP, cooldown de 60 s por e-mail/finalidade, limites de login herdados. Resposta genérica para endereço elegível ou não, sem confirmar entrega. Não constitui proteção distribuída, nem garante indistinguibilidade temporal absoluta. Sem MFA ou CAPTCHA.
- Perfil privado (nome, cidade opcional, e-mail, status de verificação, função Shield). Atualização com revisão otimista; nenhum perfil público ou alteração de e-mail. Sessões de 12 horas, até 20 por conta no próximo login, listagem de início/expiração e encerramento de uma ou todas. Sessões legadas preservadas e início desconhecido. Identificador de gerenciamento derivado por hash separado, não é credencial. Nenhum dispositivo/IP exposto; não há identificação confiável de hardware.
- Interface Morphosis: login preservado, entradas Criar conta e Esqueci minha senha, Minha conta → VYNT Identity → perfil, verificação e sessões. Usa DOM textContent e API real. Mantém permissões comerciais e Shield do A6.

## E-mail — configuração opcional, desativada por padrão

Sem `VYNT_SMTP_HOST`, pedidos de cadastro/reset/verificação retornam HTTP 503 e não criam tokens. O login das contas provisionadas continua funcional. Configure, no ambiente do processo e fora do código:

```
VYNT_SMTP_HOST=smtp.seu-provedor.example
VYNT_SMTP_PORT=465
VYNT_SMTP_FROM=remetente@seu-dominio.example
VYNT_SMTP_USER=usuario-smtp
VYNT_SMTP_PASSWORD=segredo-do-provedor
```

Adaptador usa SMTP_SSL com validação de certificado, autenticação e fila em memória de 32 mensagens, timeout de socket de 5 segundos; entrega ocorre fora da requisição e da transação. Falhas e fila cheia geram aviso genérico sem segredo. Não há garantia de entrega, retry durável, webhook, confirmação de recebimento, monitoramento ou SPF/DKIM/DMARC verificado. Reinício pode perder mensagens pendentes. A fila conserva códigos temporariamente na memória, não no banco em texto claro. O teste injeta uma função capturadora exclusivamente no processo de testes; não existe modo de teste acessível pela API ou pelo CLI. Nunca use um capturador como transporte em produção. Não foram fornecidas credenciais ou enviadas mensagens externas. Antes de publicar: validar provedor/destinatário autorizado, configurar TLS na aplicação/reverse proxy, proteção de abuso, MFA administrativo, fila durável segura e procedimentos de operação.

## API adicional

Prefixo `/widget-api/v1`. Todas as mutações exigem JSON e Origin correto; rotas autenticadas exigem CSRF. Rotas de emissão e confirmação públicas não iniciam sessão automaticamente.

| Método | Rota | Campos |
|---|---|---|
| POST | `/identity/register/request` | email |
| POST | `/identity/register/confirm` | email, code, password, display_name |
| POST | `/identity/reset/request` | email |
| POST | `/identity/reset/confirm` | email, code, password |
| POST | `/identity/verify/request` | sessão, {} |
| POST | `/identity/verify/confirm` | sessão, code |
| GET | `/identity/profile` | sessão |
| PUT | `/identity/profile` | display_name, city, revision |
| GET | `/identity/sessions` | sessão |
| DELETE | `/identity/sessions/{id}` | sessão, {} |
| POST | `/identity/sessions/revoke-all` | sessão, {} |

## Instalação, backup e migração

Python 3.11+, `python -m venv .venv`, ative, `python -m pip install -r requirements.txt`, `python build.py`. Pare A6, faça cópia com `python backup_db.py alpha.sqlite3 alpha-a6-backup.sqlite3` e `python backup_db.py alpha.sqlite3 alpha-a7.sqlite3` (destinos inéditos). Inicie `python server.py --db alpha-a7.sqlite3 serve`. Acesse http://127.0.0.1:8000. Migração v6→v7 acrescenta tabelas Identity e coluna de início das sessões, sem alterar senhas, acordos, estoque, CRM, moderação ou verificação das contas anteriores. Para rollback, restaure cópia pré-migração em outro caminho; A6 não abre v7. O Master Backup é separado. Proteja dados e backups, especialmente tokens de sessão e senhas hash.

## Validação

`python -m pip install -r requirements-test.txt`; execute `python test_alpha.py`, `python test_a2.py`, `python test_a3.py`, `python test_a4.py`, `python test_a5.py`, `python test_a6.py`, `python test_a7.py`. Testes Uvicorn via TCP local, SQLite temporário, threads concorrentes, Chromium com ponte HTTP e armazenamento simulado (navegação nativa bloqueada). Capturas de dados sintéticos. Expectativas de versão de banco nos testes históricos atualizadas para 7, sem remoção de verificações. Regressões A1–A6: 326 aprovadas; novas A7: 55 (50 servidor/SQLite, 5 interface). Total 381. A mudança final no adaptador SMTP configurável foi testada indiretamente com falha injetada, não por conexão externa; suíte histórica executada antes desse ajuste isolado, e suíte A7 reexecutada depois. Não equivale a auditoria de segurança, testes de carga, CSP efetiva no navegador, dispositivos físicos, entrega SMTP, MFA, LGPD ou homologação pública.

Próxima etapa: Privacy, retenção e direitos dos titulares, exportação, anonimização com preservação de obrigações comerciais, consentimento, auditoria e operação. Sem lançamento público.
