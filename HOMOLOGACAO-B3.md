# Gate B3 — decisão e protocolo de homologação

**NO-GO público e piloto externo. GO para teste local isolado.** Os 11 critérios herdados do B2 continuam obrigatórios. Resultados locais não equivalem a autorização de publicação.

| Gate | Situação B3 | Evidência e requisito de fechamento |
|---|---|---|
| G01 Código | Local aprovado; final pendente | 570 regressões locais; 29 novas funcionais. Reexecutar em ambiente candidato e imagem final. |
| G02 Dependências | BLOQUEADO | Instalação candidata falhou; nenhuma SCA ou scanner de imagem. Fixar versões transitivas e hashes, base/imagens por digest, SCA sem críticas/altas aplicáveis não mitigadas. |
| G03 Proxy/TLS | Parcial | Nginx real/TLS local; Docker/Caddy não executados. Executar Compose, firewall, DNS e certificado válido no host real. |
| G04 Identidade | Parcial | MFA por proxy, replay e SMTP TLS local em workers separados. Testar autenticador físico, NTP, SMTP externo autorizado e monitoramento. |
| G05 Segurança | Pendente | Auditoria própria local; independência e ausência de achados graves abertos pendentes. |
| G06 Integridade | Local aprovado | Reserva e fotos sobreviveram à restauração, sessões/fatores revogados. Validar restauração e reconciliação real. |
| G07 Operação | Pendente | Snapshot/restore local medido. Backup diário offsite cifrado, RPO <=24h, RTO <=4h, alertas e exercícios no host final pendentes. |
| G08 Performance | Local aprovado | P95 de catálogo 84,82 ms pelo proxy, 768/768 HTTP 200, 24 clientes. Repetir carga curta e sustentada na infraestrutura final, P95 <1000 ms, nenhuma 5xx, invariantes íntegras. |
| G09 UX/A11y | Parcial | Teclado e responsividade em Chromium pela ponte; navegação nativa bloqueada, aparelhos e leitor de tela pendentes. |
| G10 Privacidade | Pendente | Revisão jurídica, canal, retenção, incidentes e restauração de exclusões. |
| G11 Comercial | Local aprovado; final pendente | Reserva transacional protegida. Termos, suporte, resolução de conflito e homologação humana pendentes. |

## Pipeline pronto para tentativa em runner descartável

O workflow `.github/workflows/certification-b3.yml` é somente manual, requer repositório privado e confirmação explícita de cota disponível sem cobrança excedente; limite 30 minutos. As ações GitHub ainda estão referenciadas por tags major; antes da execução, o operador deve revisar e fixar commits SHA completos verificados. O scanner exige `VYNT_TRIVY_IMAGE` com digest aprovado do GHCR oficial. Nenhum valor secreto ou banco real deve ser adicionado ao repositório. As referências de produção Caddy/Python permanecem candidatas mutáveis: após pull e inspeção, registrar e fixar digest real antes da aprovação. Não usar runner persistente ou host de produção; a rotina usa volume descartável, porta 443 loopback e `docker compose down -v` no projeto aleatório exclusivo criado pela própria rotina.

No runner Linux descartável autorizado, com Docker Engine, Compose >= 2.24.4, Python 3.13 e rede de pacotes, executar:

```sh
VYNT_CERT_DISPOSABLE=YES bash ops/certify-b3.sh /caminho/novo/relatorio-b3
```

A rotina copia somente código/config para um diretório temporário, instala a pilha candidata em venv, verifica versão e pip check, instala pip-audit isoladamente, instala Chromium, roda as regressões (inclusive SMTP local), verifica P95 e tenta Compose. Registra códigos de saída e falhas. Não copia `.env` original, dados, segredos ou checkpoints. O Compose de ensaio valida a configuração Caddy original e a configuração com CA interna, verifica as portas efetivas, executa build/app e gateway com dados sintéticos, autenticação, MFA, carga de 768 operações, snapshot/restore e reinício, com scanner de ambas as imagens se Trivy verificado estiver presente. Sem scanner, o estágio falha explicitamente. Não usa DNS público, não pede certificado ACME, não envia SMTP externo, não realiza deployment.

**O caminho de sucesso em runner com candidatos/Docker/Caddy não foi executado na sessão B3**; somente o caminho negativo do orquestrador, guardas, sintaxe, estrutura YAML e o ensaio Nginx real. Tratar a CI como candidata a homologação, não como prova. A suíte de teste de piso de versão tem uma verificação condicional extra apenas quando a pilha antiga é detectada; não exigir contagem fixa 570 em ambiente atualizado, exigir saída zero de todos os testes e conferir os relatórios.

## Operação externa posterior

Usar caixa de email de teste controlada e autorização explícita antes de configurar SMTP real. Auditor externo e revisão jurídica/comercial devem ocorrer antes do piloto com dados reais. Verificar quota e teto de gastos; não cadastrar meio de pagamento, contratar VPS ou publicar sem autorização. Somente fechar todos os gates com evidências do ambiente efetivo. Não enfraquecer `require_release_dependencies()` nem copiar a pilha antiga para produção.
