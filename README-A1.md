# VYNT Alpha A1 — Morphosis + novo núcleo comercial

**Não é o Genesis recuperado, nem uma versão comercial homologada.** É um núcleo novo e isolado, criado sobre Morphosis Connect R2 para destravar a evolução sem repetir buscas já esgotadas. Não utilize um banco Genesis. A interface Morphosis original permanece intacta. O Master Backup permanece separado, intacto e verificável. O ZIP desta versão inclui o Connect R2 original e o HTML Morphosis original, além das fontes e testes novos.

## O que é efetivamente funcional
- Catálogo persistente em SQLite, filtros, favoritos por conta, publicação de anúncios e pausa/republicação pelo dono. O catálogo é limitado a 500 anúncios publicados, sem dados fictícios por padrão.
- Contas provisionadas por operador local (sem cadastro aberto), autenticação Argon2id, sessões aleatórias com token armazenado como SHA-256, cookies HttpOnly/SameSite Strict, expiração fixa de 12 h e logout com revogação. Limite básico de tentativas (8 por e-mail/30 por IP a cada janela de 5 min) e até 4 operações Argon2 simultâneas.
- Radar: procuras privadas e listagem na conta. **Ainda não há motor de correspondências ou notificações.**
- Conversas privadas de texto por anúncio e comprador; autorização para cada leitura/escrita. Nenhum e-mail de vendedor/comprador exposto na conversa. Atualização manual; restrição do anúncio bloqueia novos envios, preservando histórico. Pausar não bloqueia conversa já existente. Sem anexos, push, bloqueio de usuário ou denúncia de mensagens nesta versão.
- Restrição de anúncio por operador local com motivo registrado, não revertida pelo vendedor.
- Origem exata e Host verificados; token CSRF vinculado à sessão nas escritas autenticadas, SQL parametrizado, limite de 16 KiB de JSON, rejeição de chaves duplicadas, preços em centavos inteiros. CSP com hash do script inline, estilos inline ainda permitidos.
- Criação de anúncios, procuras e mensagens com chave idempotente persistida na mesma transação. Repetição da mesma chave e conteúdo retorna o mesmo resultado; mudança de conteúdo com a mesma chave gera conflito. O cliente gera uma chave por tentativa e não repete automaticamente após resposta incerta. **Reconciliação persistente no cliente após recarga não implementada.**
- Backup consistente SQLite com `backup_db.py`, sem sobrescrita, verificação de integridade e restauração testada em banco separado. Backups de dados reais conterão informações privadas; não incluí-los em pacotes de código.

## Arquitetura e decisões
Python + Starlette + Uvicorn + SQLite WAL e interface existente sem dependências JavaScript externas. A API proposta em Connect R2 passa a ter uma implementação real independente. Não reaproveita as regras comerciais perdidas de Genesis. Por padrão o servidor só escuta loopback; nenhum deploy ou porta pública. Banco novo marcado com application_id e user_version 1. Bancos de outros projetos não são aceitos; nunca apontar a Alpha para bancos de produção.

Alternativas consideradas: (1) esperar pelo Genesis original: preserva regras, mas bloqueia progresso; (2) construir núcleo independente compatível com Connect: escolhido por permitir testes incrementais; (3) migrar para backend gerenciado/marketplace SaaS: exigiria contas, desenho de permissões e custos não autorizados. Não há migração automática de dados Genesis.

## Executar localmente
Python 3.11+ recomendado (validado em 3.13). Extraia o ZIP em pasta privada. Terminal nessa pasta:

```
python -m venv .venv
```
Windows: `.venv\Scripts\activate` (CMD) ou `.venv\Scripts\Activate.ps1` (PowerShell, conforme política local). Linux/macOS: `source .venv/bin/activate`.

```
python -m pip install -r requirements.txt
python server.py add-user comprador@example.test
python server.py add-user vendedor@example.test
python server.py serve
```
Senhas escolhidas no terminal, não incluídas no código. Abra `http://127.0.0.1:8000` no navegador local. Use janelas/perfis separados para cada conta. Use o botão de conta para entrar. O banco `alpha.sqlite3` é criado localmente; sem seed de produtos. Para restringir um anúncio, obtenha o ID no banco em modo leitura ou pela API autorizada e execute `python server.py restrict 1 "motivo da restrição"` (substitua ID e motivo). A ferramenta não tem interface pública. Para usar outro banco, passe `--db caminho` antes do subcomando.

Backup local (não sobrescreve destino): `python backup_db.py alpha.sqlite3 backup-2026-12-17.sqlite3`. Restaure primeiro em uma cópia separada e valide antes de substituir dados de operação. O backup inclui sessões e dados de usuários, portanto deve ser protegido; invalidar sessões em recuperação operacional. Não publicar o banco em GitHub ou hospedagem estática.

## Testes executados
`python -m pip install -r requirements-test.txt`; instale Chromium, e defina `CHROMIUM` para seu executável se não estiver em `/usr/bin/chromium`; `python test_alpha.py`.
- 42 verificações HTTP TCP com Uvicorn, banco SQLite temporário e três contas, incluindo idempotência concorrente, isolamento, restrição, login, logout, expiração, CSRF, backup e proteção de banco estrangeiro.
- 8 verificações de interface Chromium, com HTTP real pela ponte de testes, cookie jar do cliente Python e localStorage simulado. O acesso direto pelo Chromium foi bloqueado (`ERR_BLOCKED_BY_ADMINISTRATOR`); CSP, cookies, armazenamento e navegação nativa do navegador ainda precisam de homologação direta. O teste não ignora a falha de navegação; registra explicitamente o modo utilizado.
- `alpha-chat.png` e `alpha-mobile.png` são capturas do teste. Contêm um texto propositalmente hostil exibido literalmente para verificar renderização segura; não representam dados reais de clientes.
- Não reexecutamos suites históricas de Genesis indisponível nem a regressão integral dos widgets, preservadas no Master Backup. A nova suite cobre as mudanças da integração. `python build.py` regenera `index.html` a partir da Morphosis original e `bridge.js`.

## Critérios restantes antes de disponibilização pública
1. Cadastro verificado, recuperação de senha, gerenciamento de sessões, suspensão de contas, moderação com papéis e revisão, denúncias de perfis/mensagens, limites distribuídos e políticas de privacidade/LGPD. Provisionamento local é deliberado nesta fase.
2. Fotos reais com validação, armazenamento e controles de acesso; catálogo paginado, edição e exclusão/arquivamento de anúncios, pesquisa no servidor, Radar matching. Conversas ainda têm limites de 100 threads por comprador/200 mensagens por thread e listagem de até 100 conversas, sem paginação; avaliar abuso e retenção.
3. Regras de propostas, estoque, reservas, conflitos, cancelamento e auditoria — não foram reconstruídas nesta versão. Sem pagamento ou venda garantida.
4. Transporte nativo Chromium/Safari/mobile, auditoria XSS e CSP, carga e concorrência em ambiente real, versões de dependências revisadas, TLS público, proxy confiável, proteção contra abuso e observabilidade. Não há configuração homologada de produção.
5. Homologação restrita e revisão operacional antes de deploy. Não expor o servidor diretamente à internet.

Referências: OWASP Password Storage, CSRF Prevention e Session Management Cheat Sheets. Dependências fixadas às versões instaladas neste ambiente, não certificadas como livres de vulnerabilidades.
