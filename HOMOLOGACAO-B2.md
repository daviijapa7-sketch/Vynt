# Protocolo B2 — critérios de lançamento

**Decisão: NO-GO público. GO apenas para teste local isolado.** Nenhum serviço contratado, deploy, certificado público ou SMTP externo. Os critérios B1 continuam vigentes. Evidências locais não substituem aprovação operacional e comercial real.

| Gate | Critério objetivo | B2 | Evidência ou ação restante |
|---|---|---|---|
| G01 Código | Todas as regressões passam no ambiente final | Local aprovado | 570/570 local; repetir com dependências de produção |
| G02 Dependências | Zero críticas/altas aplicáveis não mitigadas; SCA e scanner de imagem | Bloqueado | Pip e wheel direto falharam; homologar candidatos, dependências transitivas e imagem |
| G03 Proxy/TLS | TLS público válido, acesso privado e origem/host corretos | Pendente | TLS loopback validado; Docker/Caddy/firewall e gateway externos pendentes |
| G04 Identidade | MFA administrativo e e-mail real controlado | Parcial | MFA obrigatório testado localmente; SMTP externo e aparelho autenticador real não homologados |
| G05 Segurança | Auditoria independente sem achados críticos/altos abertos | Pendente | Auditoria própria incremental, não independente |
| G06 Integridade | Zero divergência comercial e restauração segura | Local aprovado | Estoque, reservas, sessões, fatores e índice derivado; reconciliação pós-restauração real pendente |
| G07 Operação | Backup diário off-site criptografado; RPO≤24h, RTO≤4h | Pendente | Ensaiar operação real, alertas e incidentes |
| G08 Performance | P95<1000ms com 24 clientes, sem 5xx e escritas consistentes | Local aprovado | Carga comparável e ampliada; medir novamente em host final |
| G09 UX/A11y | Sem bloqueios de fluxos, teclado, leitor de tela, 320–1440px | Parcial | Chromium via ponte e cinco larguras; aparelhos, navegação nativa e WCAG integral pendentes |
| G10 Privacidade | Canal, retenção, direitos, bases e política homologados | Pendente | Revisão jurídica, procedimento de incidentes e restauração de exclusões |
| G11 Comercial | Estoque protegido; suporte, revisão e termos definidos | Local aprovado | Consenso e regressões; homologação humana e comercial pendente |

## Roteiro privado, sem publicação automática
1. Guardar Master Backup e B1 original fora do host; verificar SHA256SUMS. Usar somente banco sintético. Realizar cópia consistente antes da migração v10; rollback para B1 exige cópia v9 e reconciliação — não abrir v10 em B1.
2. Em host isolado, executar `sh ops/homologate-dependencies.sh`. Instala candidatos em venv separada, verifica pip, inventário, SCA e testes. Não reinstalar `requirements-test.txt` na venv produtiva; ela contém a pilha histórica. Não ignorar falhas de scanner. Revisar resultados e fixar dependências transitivas/hashes. Escanear a imagem Docker e fixar digest.
3. Seguir README-A9 e HOMOLOGACAO-B1 para preparar volume persistente, segredos 0600, Caddy, domínio privado, firewall e restrição de entrada. Executar build, config e Caddy validate, sem expor backend. Segredo MFA é independente do e-mail. Sincronizar relógio NTP. Nunca ativar a pilha histórica na rede pública.
4. Provisionar os moderadores e revisores por operador autorizado; enrolar cada fator via terminal privado e confirmar com autenticador. Verificar login com e sem código, troca de cargo e rotação em contas sintéticas. Não registrar seeds, códigos, senhas, cookies ou a saída do enrolamento.
5. Realizar ensaios com SMTP real apenas para caixa controlada e autorizada, restauração off-site, revogação de sessões/fatores, reconciliação comercial e de privacidade, observabilidade e resposta a incidente. Medir latência em host real com imagens representativas, a mesma carga e cargas de longa duração. Inspecionar resultados negativos.
6. Realizar auditoria externa e teste humano com Android/iOS/desktop, teclado e leitor de tela. Aprovar termos, política de dados e suporte. Só publicar com autorização explícita do operador e todos os gates de produção fechados.

O script de homologação é entregue mas **não executado** neste ambiente; seu primeiro requisito (instalação) não estava disponível. Passar o piso de versão não prova ausência de vulnerabilidades. Não há bypass de MFA para produção.
