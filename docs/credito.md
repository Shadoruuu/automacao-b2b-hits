# Crédito

> Reservas confirmadas com check-in próximo que ainda não têm o pagamento (cartão virtual) lançado.

## Para que serve

Mostra, por hotel, quais reservas estão chegando sem o crédito lançado
(nenhum pagamento ou só parcial), pra equipe cobrar antes do check-in.
Reservas de grupo e já faturadas não entram. Evita hóspede chegar sem
garantia de pagamento.

## Como funciona

- A coleta roda **sozinha todo dia às 6h**, percorrendo a rede no HITS
  (hotéis de `integrations/hits/config/hoteis_rede.yaml`). Busca em partes
  quando o HITS corta a lista (sem limite de reservas).
- Se um hotel falha (HITS lento), o sistema tenta de novo sozinho; se ainda
  falhar, termina com os outros, avisa por e-mail qual ficou de fora (se
  `CREDITO_EMAIL_AVISO` estiver preenchido) e mostra **"Refazer só esses
  hotéis"**.
- **Escreve no HITS** quando a equipe age: ao marcar **"Já cobrei"**,
  acrescenta "CRÉDITO COBRADO - data - nome" na Observação Recepção da
  reserva; ao marcar **"Cartão inválido"**, acrescenta "CARTÃO INVÁLIDO -
  data - nome". Desfazer remove a linha do HITS. Cada gravação leva ~1 min e
  mostra o andamento ("Anotando no HITS…" → "anotado").
- A lista fica em abas: **Cobrar agora**, Sem crédito, Parcial, Pagas,
  **Cartão inválido** e Todas.

## Como usar

1. A tela abre em **"Cobrar agora"** (check-in nos próximos 3 dias sem crédito
   ou parcial). **"Coletar agora"** atualiza na hora (período de check-in
   ajustável, até 60 dias).
2. **"Já cobrei"** tira a reserva de "Cobrar agora" pra toda a equipe (com seu
   nome e hora) e anota no HITS. Quando o HITS mostrar o crédito, ela vai
   para "Pagas" na próxima coleta.
3. **"Cartão inválido"** marca a reserva e anota no HITS (a linha fica
   vermelha pra equipe). Quando for cobrada, use "Já cobrei" nela: a linha
   do cartão inválido sai do HITS e entra a do crédito cobrado.
4. Filtre por hotel, empresa e período de check-in. A etiqueta amarela
   **"conferência"** liga pra uma diferença aberta daquela reserva na aba
   Conferência.
5. **Crédito › Cobranças:** relatório de quem cobrou o quê no dia, com total
   por pessoa e exportação em Excel (CSV), PDF (pela impressão) e Word.

## Acesso e observações

- **Acesso:** o ADMIN libera por pessoa, em **Equipe** (caixa "Crédito"). O
  ADMIN sempre tem. Como o módulo **escreve no HITS**, convém liberar só a
  quem cobra.
- **Código:** `automacao_credito/` (regras e coleta) e `web/credito.py`
  (tela, marcas e anotações no HITS).
- Se uma anotação der erro, a linha mostra "Não foi ao HITS" com o motivo e o
  botão "Tentar de novo". Se o robô parar (HITS fora do ar), as anotações
  esperam na fila e a tela mostra "Anotar pendentes no HITS".

## O que ainda precisa ser confirmado ao vivo

- A coleta lê a **API interna do HITS** (a mesma de `integrations/hits/api.py`).
  Em 2026-12-07 ficou decidido deixar essa API para depois; o Crédito depende
  dela para ler a rede.
- **Faturada:** a lista do HITS não diz se a reserva é faturada. O Crédito
  tira as reservas cuja observação diz FATURAR/FATURADO/FATURADA (modelo da
  equipe para o B2B). Faturada de outro canal sem isso na observação entra na
  lista.
- **Empresa:** o nome da empresa vem do detalhe da reserva para as que estão a
  cobrar. Nas pagas, só aparece se a lista do HITS trouxer.
- **Reserva com vários quartos:** entra uma vez, com o valor da primeira linha
  da lista.
