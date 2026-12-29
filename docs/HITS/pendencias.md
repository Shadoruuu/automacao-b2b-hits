# Pendências para mapear e validar o HITS

## Material já disponível
`mapeamento-hits-insercao/` documenta observações de navegação, seletores e fluxo de criação/edições entre julho e novembro de 2026. Desde 2026-12-03 o código roda em `integrations/hits/` (ver `robo_hits.md`); os testes automatizados não acessam o HITS. Tratar observações como fonte de conhecimento, não autorização para rodar automação.

## Ainda precisa de confirmação
1. Confirmar tenant, ambiente atual, perfil autorizado, domínios de login e versão. Resolver a divergência entre `login.hitspms.net`/callback do piloto de Governança e o `SISTEMA_URL` sob `susceptor.apphotel.one` do mapeamento de inserção.
2. Confirmar seleção inequívoca do hotel e se os nomes/códigos ainda correspondem ao catálogo atual.
3. Verificar com responsáveis as regras atuais da empresa/agência, tarifa, categoria, cama, crianças, valores por noite, observação e localizador do canal.
4. Revalidar comportamento crítico observado: reserva recém-criada pode iniciar em BRL 0,00; modal de diária pode fechar automaticamente; tela Pagamento e modal de atualização de dias.
5. Observar formulário e resultado em ambiente de teste, inclusive confirmação de persistência e recuperação segura após falha parcial.
6. Obter amostras autorizadas de cada portal para validar extração e normalização; não usar emails reais com PII desnecessária.
7. Definir critérios de deduplicação, idempotência e tratamento de correção recebida por email.
8. Confirmar política para screenshot, logs, dados pessoais, retenção e auditoria.
9. Confirmar com fornecedor/administrador se leitura via API interna é autorizada; preferir endpoint documentado oficialmente.
10. Mapear cancelamento apenas se entrar formalmente no escopo e receber aprovação específica.
11. ~~Revalidar o fluxo `Anexos`~~ — anexou o PDF ao vivo em 2026-12-03 (reserva de teste no Xanxerê).
12. ~~Taxa de estacionamento~~ — retirada automática validada ao vivo em 2026-12-03, guiada pelo total (só age quando sobra exatamente a taxa do hotel). Falta ver reserva de várias noites.
13. ~~Confirmar se a pesquisa por Localizador do Canal com "todos os status" inclui reservas Canceladas.~~ RESOLVIDA em 2026-12-03: NÃO inclui (duas reservas canceladas não apareceram na pesquisa por localizador; pela pesquisa por Voucher aparecem). A trava de duplicidade continua valendo para reservas ativas.
14. ~~Marcar o e-mail como lido depois da inserção concluída.~~ FEITO em 2026-12-03: com status `concluida`, a inserção marca o e-mail de origem como lido (`--manter-nao-lido` desliga). Duplicada, bloqueada ou com erro continua não lida.

O conhecimento de tela mais direto já está documentado em `insercao_reservas.md`, `campos_reservas.md`, `navegacao.md` e `interface.md`; pendências aqui tratam de reconfirmação e regras ainda não fechadas.

## Inventário da conta no acesso de 2026-11-30
Estado de login e seleção: **OBSERVADO ao vivo**. A conta alcançou “Select brand” e mostrou 24 cartões; cada unidade foi visitada conforme o histórico. O catálogo de referência tinha 23 entradas e não incluía “TRI HOTEL GUAIBA”. Não atualizar o catálogo da automação a partir desta sessão sem reconciliar o hotel com a operação e o identificador estável. (Resolvido em 2026-12-26: o usuário confirmou, e o Guaíba entrou em `hoteis_rede.yaml` sem taxa de estacionamento.)

13. Resolver a observação de 2026-11-30: após o botão de confirmação do apartamento, a tela permaneceu em `#/reservations/create` e não mostrou voucher. Antes de qualquer nova tentativa, verificar na lista de reservas se o teste foi gravado e confirmar no HITS qual é a ação final de criação para a versão atual.

## Cancelamento - estado de conhecimento atualizado
O usuario informou que os vouchers de teste 761706 e 761757 foram cancelados. A captura de tela mostrou que o HITS apresenta o campo "Motivo do cancelamento" com opcoes. A obrigatoriedade do campo, a acao final de confirmacao e outros cenarios ainda estao pendentes de mapeamento.

## Test cancellation update - 2026-11-30
The user reported test vouchers 761706 and 761757 as cancelled in HITS. Voucher 761757 still appeared as Confirmada in the last independent read; the automated action produced no identifiable application write. The final cancellation status was reported by the user. Preserve this evidence distinction and do not generalize to other scenarios.

## Evidencia de cancelamento recebida em 2026-11-30
Corrigir qualquer anotacao que afirme que nao existe dialogo ou campo de motivo. A tela compartilhada pelo usuario mostrou "Motivo do cancelamento" e opcoes; nao confirmou, por si so, se o campo e obrigatorio.
