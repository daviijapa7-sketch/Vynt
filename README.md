# VYNT Beta B3 — Certification

**NO-GO público/piloto externo. GO para homologação local isolada com dados sintéticos.** B3 preserva integralmente o código de runtime B2 (esquema SQLite v10 e interface B2). Não acrescenta funcionalidades. Master Backup preservado separadamente; ZIP completo carrega o B2 original byte a byte (cadeia histórica B1/A1–A9). ZIP compacto contém o código e relatórios, sem ZIPs aninhados.

## Entrega

- `CERTIFICATION-B3.md`: 599 verificações funcionais locais (570 regressão, 21 proxy real, 8 SMTP com worker separado) e 13 verificações do plano/guardas. 72 reexecuções portáveis B1/B2 não contadas novamente. Nenhuma implantação externa.
- `HOMOLOGACAO-B3.md`: 11 gates, pendências e comandos para homologação em ambiente descartável.
- `AMBIENTES-B3.md`: opções privadas, condições de custo e bloqueios.
- `certification/local/`: logs brutos, medições, evidências negativas e inventário. Os artefatos históricos B2 mantêm seus bytes; as novas capturas/medidas são separadas.
- `ops/certify-b3.sh`, `ops/certify-compose.sh`, `.github/workflows/certification-b3.yml`: pipeline candidato; execução de sucesso em Docker/Caddy pendente. Testada a falha de dependências, não o caminho completo de CI.

## Reproduzir no sandbox local (pilha histórica, nunca produção)

No ambiente isolado Python 3.13 com `requirements-test.txt`, Chromium, OpenSSL, Nginx:

```sh
# Rodar regressões em uma CÓPIA do pacote; suítes regeneram capturas e medições B2.
sh ops/run-tests.sh
python certification/test_gateway.py
python certification/test_mail_worker.py
```

O gateway/worker usam loopback, bancos descartáveis e UID sem root. O Nginx local não substitui Caddy em produção. `CHROMIUM` permite escolher binário para testes B1/B2; default histórico mantido. Os ensaios não usam o CLI produtivo em modo inseguro; testes chamam o app diretamente com a pilha local, sem publicar serviço. O comando produtivo original mantém gate das bibliotecas. Para homologação candidata em Linux descartável, leia HOMOLOGACAO-B3.md antes de autorizar o CI; sem publicação automática.

## Decisão e limitações

P95 local por Nginx 83,03 ms geral, 84,82 ms catálogo, 768/768 HTTP 200; 120 favoritos e oito uploads persistidos. Restauração conservou reserva e fotos, revogou sessões e MFA. Worker recuperou fila e entregou apenas ao servidor SMTP sintético local. Dependências candidatas, SCA, Docker/Caddy, TLS público, SMTP externo, backup offsite, autenticador físico, testes humanos, auditoria independente e revisão jurídica continuam bloqueios. Não houve contratação, criação de repositório, upload externo, envio externo ou certificação jurídica.
