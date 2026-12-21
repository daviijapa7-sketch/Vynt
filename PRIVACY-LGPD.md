# Privacy — matriz técnica preliminar de LGPD

Referências consultadas em 17/12/2026. Este documento mapeia decisões técnicas, não é parecer jurídico ou certificação. Não há controlador formalmente definido, canal oficial de atendimento publicado nem inventário completo de dados e fornecedores. Antes de lançamento, o responsável pelo produto precisa validar as bases legais por finalidade, aviso de privacidade, retenção, responsabilidades e procedimentos com assessoria adequada.

Fontes oficiais:
- Lei nº 13.709/2018, texto compilado: https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709compilado.htm
- ANPD, direitos dos titulares: https://www.gov.br/anpd/pt-br/assuntos/titular-de-dados-1/direito-dos-titulares
- ANPD, perguntas frequentes: https://www.gov.br/anpd/pt-br/acesso-a-informacao/perguntas-frequentes
- ANPD, petição de titular: https://www.gov.br/anpd/pt-br/canais_atendimento/cidadao-titular-de-dados/denuncia-peticao-de-titular-referente-lgpd

## Relação entre requisitos e recursos

| Referência LGPD | Implementação A8 | Pendência |
|---|---|---|
| Art. 6º: finalidade, adequação, necessidade, transparência, segurança e responsabilização | Allowlist de exportação; registros de escolha; minimização e controles de acesso | Inventário completo, avaliação de risco e bases legais |
| Arts. 7º–9º: bases e consentimento | Preferências separadas Radar; revogação facilitada sem impedir uso básico | Validar bases legais de cadastro, contrato, segurança, moderação e estatísticas; atualizar informações por finalidade |
| Arts. 15–16: término do tratamento e hipóteses de conservação | Minimização em conta sem registros compartilhados; bloqueio de execução automática nos casos de histórico | Definir critérios de necessidade, hipóteses legais, prazo e revisão de cada categoria; procedimento de exclusão parcial |
| Arts. 18–19: direitos do titular e acesso | Acesso imediato à cópia técnica, edição do perfil A7, revogação, pedido gratuito e estado do pedido | Acesso integral via atendimento, correção de outros dados, informação de compartilhamento, oposição, portabilidade e canal para petição |
| Arts. 37, 41, 46–49: registros, governança, segurança e incidentes | Eventos append-only, autenticação, CSRF, teste de concorrência e retenção | Registro das atividades, responsáveis, política de segurança, resposta a incidentes, avaliação de fornecedores e segurança independente |

A ANPD orienta confirmação/acesso simplificado imediato e declaração completa em até 15 dias nos casos previstos no art. 19, ressalvadas as regras específicas aplicáveis. Isso não é um prazo genérico de 15 dias para qualquer exclusão. A exclusão de dados tratados com consentimento comporta as hipóteses de conservação da lei. A existência de qualquer relação comercial não é autorização automática para reter tudo indefinidamente: o bloqueio técnico conservador do A8 exige análise humana e justificativa jurídica, não substitui essa decisão. Não exigir justificativa do titular para revogar consentimento ou solicitar direitos.

## Política técnica de retenção (proposta para piloto, não prazo legal)

| Categoria | Retenção operacional implementada | Observação |
|---|---|---|
| Sessão | 12h conforme A7; purge quando expirada | Executar manutenção diariamente (agendamento não instalado) |
| Código de e-mail | 15 min conforme A7; purge quando expirado | Códigos externos não testados |
| Limites de login | Janela de 5 min; manutenção elimina janela atual menos 2 e anteriores | Proteção de abuso |
| Limites Identity/reautenticação | Janela de 15 min; elimina janela atual menos 2 e anteriores | Proteção de abuso |
| Limites Radar/Trade | Janela de 1h; elimina janela atual menos 2 e anteriores | Proteção de abuso |
| Alertas, procuras e preferências | Revogar interrompe uso opcional; limpeza no encerramento elegível | Rever necessidade e prazos específicos; alertas antigos não são apagados por simples opt-out |
| Negociações, estoque, CRM, Shield, mensagens | Sem eliminação automática no A8 | Definir base, necessidade, prazo e revisão individual |
| Auditoria e pedidos | Preservados; minimização de campos | Definir prazo, evidência e controle do operador |
| Backups, WAL, logs de infraestrutura | Fora do purge automático | Definir criptografia, acesso, descarte e reaplicação de exclusões após restauração |

## Procedimento de atendimento pendente de homologação

Registrar pedido, confirmar identidade de forma proporcional, enviar resposta e acompanhar prazos. Verificar outras bases legais, deveres de conservação e direitos de terceiros antes de decisão. Minimizar dados que não precisam ser conservados, informar motivos quando uma providência imediata não for possível e disponibilizar canal de contestação. Em pedido held, não simplesmente arquivar ou esperar indefinidamente: encaminhar ao responsável e registrar a decisão em processo autorizado. A ferramenta não implementa esse fluxo jurídico completo. Não divulgar dados privados de outras pessoas ou segredos de autenticação.

A pseudonimização reduz exposição e revoga acesso, mas não comprova a condição de dado anonimizado dos arts. 5º e 12: podem persistir vínculos indiretos e cópias anteriores. A restauração de backup precisa de procedimento controlado para evitar reintrodução de dados já removidos. Não publicar o VYNT como plenamente conforme à LGPD com base apenas na suíte técnica.
