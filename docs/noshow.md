# NO SHOW

Pedido de 2026-12-29. Telas **No show** e **Relatórios no show** (grupo "No show" no menu), para todos os usuários.

## Coleta

- Só pelo botão "Coletar agora" (robô `noshow`). Lê o HITS pela API e **só lê**: nenhuma marcação vai para o HITS.
- Busca as reservas com check-in de 1 a 7 dias atrás até ontem (padrão: 7). A reserva com check-in de hoje ainda pode chegar, então não entra.
- Entra a reserva que continua **Confirmada** e não é de grupo. Vale para todos os canais: agências, Booking, motor, recepção e faturadas.
- Menor número de requisições ao HITS:
  - Uma lista por hotel, com os dias da busca de uma vez (`ApiHits.reservas_por_checkin`).
  - O detalhe da reserva só é lido quando a lista não traz a empresa, e só uma vez por reserva. Se o Crédito ou uma coleta anterior já leu, aproveita o que ficou guardado (`credito_detalhes`, `credito_reservas`, `noshow_reservas`).
  - A rede inteira no máximo a cada 15 min.
  - Hotel que falha é tentado uma vez mais, depois de 1 min; depois disso, "Refazer só esses hotéis".
- A reserva que já estava na lista e deixou de estar Confirmada fica com `saiu_em` e com o status atual do HITS (`status_hits`, por exemplo Hospedada ou Cancelada). Isso acontece quando dão entrada ou cancelam no HITS. Sem marcação, ela vai para a lista "Saíram do HITS".

## Reserva com mais de um quarto

A lista do HITS traz uma linha por quarto, e cada quarto tem o seu status. A reserva entra no no show se algum quarto continua Confirmado. Isso foi achado em 2026-12-29 com o voucher 775202, que tinha um quarto Cancelado e o outro Confirmado.

Quando só parte dos quartos ficou para no show, a coleta guarda `quartos`, `quartos_noshow` e `outros_quartos` (por exemplo "1 Cancelada"). A tela mostra:

- um alerta no topo, com essas reservas;
- na linha da reserva, o aviso "Só 1 de 2 quartos no show" e o status dos outros quartos.

Os relatórios e o Excel contam essas reservas à parte.

## Marcação

"Cobrada no show", "Cancelada" ou "Aguardando retorno", com observação opcional. "Desfazer" volta para "Para marcar". Cada marcação vai para o Log, no tipo "No show". As listas da tela são:

- **Para marcar**
- **Aguardando retorno**
- **Cobradas no show**
- **Canceladas**
- **Saíram do HITS**
- **Todas**

## Remover da lista

Pedido de 2026-12-29. Cada reserva da lista tem uma **lixeira**. Ela pede confirmação, com motivo opcional.

- **O que acontece:** a reserva não é apagada. Ela fica guardada com `removida_em`, `removida_por` e `motivo_remocao`, e sai das listas, dos relatórios, dos gráficos e do Excel. A coleta não a traz de volta. Nada é apagado no HITS.
- **Log:** a remoção vai para o Log, tipo "No show", com hóspede, check-in, a situação que a reserva tinha e o motivo.
- **Restaurar:** pelo botão "Restaurar" no Log, que aparece enquanto a reserva continua removida, ou pela lista "Removidas" da tela No show. A reserva volta com a marcação que tinha, e a restauração também vai para o Log.
- **Marcar:** uma reserva removida não pode ser marcada; é preciso restaurar antes.

## Relatórios

Os números são pelo check-in no período. O padrão vai do dia 1 do mês até ontem. A tela e o Excel trazem as mesmas informações:

- **Agências que mais geram no show:** agrupa pela empresa da reserva ou, sem empresa, pelo canal. As reservas da recepção ficam de fora deste ranking.
- **Reservas da recepção:** a reserva da recepção é a que tem RECEPÇÃO, BALCÃO ou WALK-IN no canal ou na empresa. O relatório mostra quantas são e a parte delas no total de no show.
- **Recepções que mais fazem no show:** as reservas da recepção, agrupadas por hotel.
- **Por hotel:** todas as origens.

O que conta como no show: a reserva marcada, ou a que continua Confirmada no HITS. A reserva que saiu do HITS sem marcação não conta e aparece num total à parte. O Excel tem as abas Resumo, Gráficos, Agências, Recepções, Por hotel e Reservas.

**Gráficos no show** (tela própria, com o mesmo desenho dos gráficos do Crédito, e aba Gráficos do Excel):

- agências que mais geram no show;
- recepções que mais fazem no show;
- o que aconteceu com as reservas;
- no show por dia da semana do check-in;
- no show por dia do check-in;
- no show por hotel, separando agências e canais da recepção;
- valor das reservas pela situação.

Código: `automacao_noshow/` (regras e coleta), `web/noshow.py` (banco, marcação, relatório e Excel) e as rotas `/api/noshow*` em `web/app.py`.
