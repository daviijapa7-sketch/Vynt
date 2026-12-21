# Critérios de lançamento — VYNT B1

## Estado de aprovação
**Bloqueado para lançamento externo.** Piloto local com dados sintéticos permitido. Não publique a configuração local `requirements.txt` nem remova o gate para contorná-lo. Em infraestrutura privada, use `requirements-production.txt`, valide instalação, SCA, regressão e configure piloto restrito antes de qualquer acesso externo. Nenhuma cobrança, conta real ou mensagem externa foi autorizada nesta entrega.

## Gates obrigatórios

| Gate | Critério objetivo | Evidência exigida |
|---|---|---|
| G01 Código | Todas as regressões e testes B1 passam no ambiente final | Logs executados, versão de runtime e hash do commit/pacote |
| G02 Dependências | Zero vulnerabilidades críticas/altas aplicáveis não mitigadas, inventário transitivo e imagens verificadas | pip-audit, scanner de containers, revisão e exceções assinadas e temporárias |
| G03 Proxy/TLS | HTTPS público certificado, acesso privado obrigatório, origem e host corretos, headers falsos recusados | Compose build, Caddy validate e smoke test de rede real, firewall/portas |
| G04 Identidade | MFA administrativo ou controle compensatório formal; códigos e sessões revogados, reset e confirmação entregues a caixa de teste controlada | Teste SMTP externo, logs sem segredos, aprovação do responsável |
| G05 Segurança | Teste independente de autorização, upload, abuso, CSRF/XSS e configuração | Relatório de revisão, correção de achados críticos/altos |
| G06 Integridade | Zero divergência de estoque, eventos e FKs; restauro preserva reserva e não reativa sessões; plano de reconciliação | audit_db.py, backup restaurado em destino novo, teste com snapshot e revisão humana |
| G07 Operação | Backup diário off-site criptografado e restauração ensaiada com RPO <=24h, RTO <=4h (metas propostas) | Horários e checksum; alerta de disco/fila/erro; teste incidente e rollback |
| G08 Performance | P95 <=1000 ms em 24 clientes (meta inicial), sem 5xx, consistência das escritas; ensaio adicional de fotos e dados próximos ao piloto | Benchmark final na VPS real com carga controlada, sem tráfego externo não autorizado |
| G09 UX/A11y | Zero bloqueio em login, busca, anúncio, chat, proposta, reserva, conclusão e privacidade; teclado e leitor de tela; 320–1440px | Teste humano em Android/iOS e desktop, verificação WCAG 2.2 AA sem alegação de certificação |
| G10 Privacidade | Canal de titulares, política de retenção e termos aprovados; procedimento de incidentes, base legal, reconciliação de exclusões | Aprovação humana/jurídica, inventário de dados e exercício de direitos |
| G11 Comercial | Nenhum estoque liberado sem consenso; comunicação explícita de não verificação de pagamentos; moderação e suporte definidos | Casos de aceite, conflito, denúncia/recurso, reserva e pseudonimização em ambiente isolado |

## Roteiro de homologação privada
1. Verificar hashes do A9 e Master Backup; criar cópia offline do banco de teste. Não usar banco real antes de revisão.
2. Criar ambiente virtual novo, instalar `requirements-production.txt`, `requirements-test.txt` **sem reinstalar requirements.txt** (instalar Playwright diretamente). Executar `python -m pip check`, `pip-audit` e `sh ops/run-tests.sh`. O script usa a biblioteca já instalada. Teste de gate simula versões candidatas, não comprova compatibilidade. Inspecionar relatórios e testes que usam ponte HTTP.
3. Instalar Docker/Compose/Caddy no host privado. Usar `.env.example` conforme README-A9, segredos com 0600 e volume persistente. `docker compose config --quiet`; `docker compose build`; `docker compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile`. Escanear imagem final antes de iniciar.
4. Implantar apenas em rede/piloto autorizado, com domínio, TLS, autenticação de entrada e IPs/firewall controlados. Testar navegador nativo sem ponte, CSP, cookies e gateway. Não publicar backend diretamente.
5. Realizar testes de SMTP em endereço controlado e consentido, recuperação da fila, backup externo, restauração em destino separado e revogação. Validar `python audit_db.py /data/alpha.sqlite3` (ajustar caminho real).
6. Homologar fluxos com usuários convidados e dados sintéticos. Registrar defeitos e reexecutar gates afetados. Só abrir acesso externo após todas as evidências e autorização do operador.

## Incidentes e rollback
Fechar entrada do piloto (Caddy/firewall), interromper worker se houver risco de reenvio, preservar evidências, proteger segredos e backups; não publicar logs com dados pessoais. Revogar sessões e credenciais afetadas com procedimento aprovado. Nunca restaurar snapshot sem reconciliar propostas, reservas, conclusões e exclusões desde a cópia. Restaurar em caminho novo, rodar auditoria de banco e validar dados; reabrir somente após aprovação. Registrar incidentes e avaliar obrigações legais com responsável pelo tratamento.
