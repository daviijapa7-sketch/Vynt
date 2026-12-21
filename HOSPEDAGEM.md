# VYNT A9 — opções de infraestrutura (17/12/2026)

## Recomendação para piloto privado

VPS Linux com Docker Compose, armazenamento persistente, 2 vCPU e 2–4 GB RAM como ponto inicial de avaliação, domínio próprio, HTTPS Caddy, backups off-site criptografados e SMTP transacional. O valor de RAM é uma hipótese operacional, não medição de capacidade. Escolher região, disponibilidade, jurisdição, tráfego, backups, SMTP e impostos antes de contratar. Não foi contratado ou implantado nenhum serviço.

| Alternativa | Condições e restrições | Adequação |
|---|---|---|
| Render Free | Serviço gratuito perde arquivos locais em reinício/redeploy; sem disco persistente gratuito. | Não utilizar com SQLite real ou fotos. Somente demo descartável. |
| Render pago | Serviço web Starter/anúncio Docker a partir de US$7/mês, disco e worker podem gerar cobranças adicionais; disco só se conecta a um serviço/instância. | Exige adaptação para executar worker no mesmo serviço e estratégia de backup. Não é o Compose entregue. |
| Railway Hobby | US$5/mês de base com crédito de uso correspondente; excedentes cobrados; volume US$0,15/GB/mês na tabela consultada. | Exige reconfiguração do proxy e da fila no mesmo serviço/volume, verificar limites/SMTP. Não é preço total garantido. |
| Hetzner Cloud | Comunicado oficial de 15/06/2026 apresenta CX23 a €5,49/mês (uma das regiões/tarifas, sem imposto), sujeito a alterações, disponibilidade, IPv4 e região. | VPS oferece caminho mais direto ao Compose, mas exige operação e segurança próprias. Confirmar preço no checkout. |

Um plano gratuito que não mantém disco persistente não é aceitável para o piloto comercial. Não há garantia de gratuidade permanente, SMTP, domínio ou armazenamento off-site. VPS fora do Brasil requer análise de transferência internacional de dados e latência.

Fontes consultadas (oficiais):
- https://render.com/docs/free
- https://render.com/docs/disks
- https://render.com/hosting/docker
- https://docs.railway.com/pricing
- https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/
- https://caddyserver.com/docs/automatic-https
- https://www.sqlite.org/backup.html
