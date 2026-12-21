# VYNT Beta B3 — Certification

**Resultado: GO para ensaios locais isolados, NO-GO para lançamento público e piloto externo.** Não é certificado jurídico, auditoria independente nem homologação final. Base B2, esquema SQLite v10. Não foram acrescentados módulos ou alterado o runtime comercial. A interface continua mostrando Beta B2 porque B3 é o pacote de certificação do mesmo código; 40 arquivos de runtime, incluindo HTML, JS, CSS, servidor e configurações produtivas, conferidos byte a byte contra o ZIP compacto B2.

## Execução efetiva

| Suite | Resultado |
|---|---:|
| Regressão A1–A9/B1/B2, pilha local histórica | 570/570 |
| Ensaio Nginx/TLS + processo Uvicorn sem root | 21/21 |
| Ensaio fila durável + dois processos worker sem root + SMTP TLS local | 8/8 |
| Subtotal verificações funcionais | **599/599** |
| Verificações adicionais de plano, integridade e falha segura | 13/13 |

Os testes B1/B2 de interface receberam apenas a possibilidade de escolher o executável Chromium por variável de ambiente. As 72 verificações desses dois arquivos foram reexecutadas, aprovadas e **não** somadas outra vez. A suíte integral foi executada antes dessa alteração exclusiva dos testes. Os scripts de instalação candidatos foram efetivamente chamados, mas a instalação falhou e o caminho negativo foi validado; Docker/Caddy/SCA não executaram. Nenhuma evidência negativa foi omitida. A navegação nativa Chromium permaneceu bloqueada pelo administrador do sandbox; o fallback por ponte HTTP foi usado.

## Ensaio com proxy real

Nginx 1.26.3, TLS local com certificado conferido, gateway Basic Auth sintético, processos Nginx/Uvicorn separados, aplicação UID 10001, loopback. Limite Uvicorn 48 conexões concorrentes. Catálogo de 2.400 anúncios, 480 imagens processadas, 80.779.830 bytes de imagens iniciais, 24 clientes/threads. Isso é uma aproximação útil da topologia de produção, não um ensaio Caddy/Docker. A aplicação foi inicializada diretamente com `OperationalApp` no teste isolado, nunca pelo CLI de produção com gate desativado; o CLI de produção original mantém os pisos de dependências.

| Medida | Resultado |
|---|---:|
| HTTP 200 | 768/768 |
| P50 geral | 58,09 ms |
| P95 geral | 83,03 ms |
| P95 catálogo | 84,82 ms |
| P95 miniaturas | 42,48 ms |
| P95 fotos ampliadas | 44,89 ms |
| P95 favoritos | 52,56 ms |
| P95 uploads (8 amostras) | 129,30 ms |
| 120 favoritos e 8 uploads | Persistidos |

As medições de loopback não são SLA, capacidade máxima ou latência externa. A carga foi curta, imagens e contas sintéticas, e uploads serializados internamente no teste para evitar disputa artificial pelo mesmo cliente. Não compare velocidades Nginx/B2 como ganho causal: condições não idênticas. O sandbox tinha limite cgroup de 4 CPUs e 4 GiB de memória; não garante desempenho em VPS menor. Repetição original sem proxy: P95 leitura 124,11 ms, mista 126,00 ms, carga com fotos geral 117,43 ms e catálogo 122,07 ms. As evidências anteriores, inclusive a medição negativa B2 (catálogo 1.101,09 ms), permanecem intactas.

Segurança: TLS sem CA confiada foi recusado, gateway bloqueou acesso sem Basic Auth e rotas internas, origem cruzada e acesso administrativo por membro recusados. MFA obrigatório, dois logins simultâneos com mesmo código: um aceito, outro recusado. O proxy substituiu IP e esquema de encaminhamento vindos do cliente. Backend direto sem proxy HTTP recusou rota comercial. Esse último teste não demonstra isolamento da rede Docker; o backend local foi ligado apenas em loopback.

Recuperação: reinício do processo conservou estado e sessões. Snapshot + restauração em banco separado levou 988,73 ms no ensaio local (não é RTO de produção). A reserva ativa permaneceu, fotos preservadas, sessões e fatores foram revogados, e a cópia restaurada iniciou pelo proxy. Reenrolamento administrativo obrigatório. Não há teste offsite, RPO/RTO operacional, reconciliação de dados reais ou continuidade após perda de host.

## SMTP local, com falha real e reinício de processo

Primeiro worker sem root conectou a porta local que recusava conexão: tentativa e backoff persistiram. Para acelerar a prova, o prazo de retentativa foi antecipado **somente no banco sintético**. Outro processo worker leu a fila e realizou SMTP SSL/TLS com autenticação em servidor local. O servidor local aceitou a mensagem, o token recebido permitiu cadastro verificado e o replay foi bloqueado. A fila esvaziou e contadores persistiram. O servidor de teste não encaminha mensagens para internet. Nenhuma credencial real, mensagem externa ou dado pessoal foi utilizado. Aceite SMTP local não significa entrega à caixa postal externa.

## Evidências negativas preservadas

- `certification/local/gateway-initial-failure.txt`: o cliente de teste omitia Idempotency-Key; API rejeitou HTTP 422. Corrigido apenas o cliente e reexecutado; não removida a exigência.
- `certification/local/mail-worker-initial-failure.txt`: a captura de código no teste não tratava CRLF. Corrigido o parser de teste (splitlines), sem mudança no transporte; suíte passou.
- `certification/local/candidate-attempt/`: venv criada, instalação de Starlette candidata falhou; regressão candidata, Compose e SCA foram marcados BLOCKED. Nenhum fallback para pilha antiga em produção.
- `certification/local/environment.json`: Docker, Podman, Caddy, Trivy e pip-audit não disponíveis; não há socket Docker. DNS dos registries/PyPI/Go indisponível; tentativa de baixar release oficial Caddy não obteve artefato verificável. A busca no GitHub conectado não encontrou repo VYNT.
- `certification/local/reexecuted-artifacts/`: novas medições/capturas separadas; `portable-artifacts/`: reexecução das duas suítes portáveis. `b2-media-load-before-cache.json` é a falha de latência histórica original.

## Limites

Dependências candidatas Starlette 1.10.0, Pillow 13.0.0 e cryptography 51.0.1 permanecem não instaladas/não homologadas. A revisão dos avisos B1/B2 e pisos de produção permanecem ativos. Não se realizou SCA atual nem scanner de imagem, auditoria independente ou certificação jurídica. Nginx local é ferramenta de ensaio, não foi proposto como substituição produtiva nem auditado para exposição pública. MFA com segredo sintético não substitui teste em autenticador físico; o certificado local não substitui HTTPS público. Docker, Caddy, serviços externos, backups remotos e hostname real pendentes. Nenhum serviço contratado, publicado, e-mail externo enviado ou repositório criado.
