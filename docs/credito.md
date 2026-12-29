# Crédito

> Reservas confirmadas com check-in próximo que ainda não têm o pagamento (cartão virtual) lançado.

## Para que serve

Mostra, por hotel, quais reservas estão chegando sem o crédito lançado
(nenhum pagamento ou só parcial), pra equipe cobrar antes do check-in.
Evita hóspede chegar sem garantia de pagamento.

**Só entram estes canais de venda:** Booking, Expedia, Decolar, EZ Link,
Canal TMC, Kombie, HRS e o **motor de reservas**. Do motor, só as reservas
com o nome do hotel na empresa ("TRI HOTEL CANELA", "TRI HOTEL E FLAT
CAXIAS"…, qualquer grafia que comece com "TRI HOTEL"). As do motor com outra
empresa ("WHATSAPP CENTRAL", "TRANSFÊRENCIA ENTRE UNIDADES"…) ficam de fora.
Também não entram, mesmo nesses canais: **Central de Reservas**, **recepção**,
**balcão** e **walk-in** (pelo canal ou pela empresa), grupo e faturadas.
B2B, BestBuy, Coobrastur, Paytrack, reservas sem canal e os demais ficam de fora.

## Como funciona

- A coleta **só roda quando alguém clica em "Coletar agora"** (padrão: os
  próximos 3 dias de check-in), percorrendo a rede no HITS
  (hotéis de `integrations/hits/config/hoteis_rede.yaml`). Busca em partes
  quando o HITS corta a lista (sem limite de reservas).
- Para não pesar no HITS, a coleta faz o mínimo de requisições: as chamadas
  saem uma por segundo, no máximo; o detalhe de cada reserva (faturada,
  empresa, valor pago) fica guardado e só é lido de novo se a reserva virar
  parcial ou a leitura tiver mais de 7 dias; e a rede inteira só pode ser
  coletada de novo 15 min depois da última coleta. O resumo da coleta diz
  quantas requisições foram feitas.
- Se um hotel falha (HITS lento), o sistema tenta de novo sozinho, uma vez,
  1 min depois; se ainda falhar, termina com os outros, avisa por e-mail qual ficou de fora (se
  `CREDITO_EMAIL_AVISO` estiver preenchido) e mostra **"Refazer só esses
  hotéis"**.
- **Por enquanto não escreve no HITS** (pedido de 2026-12-15, para evitar
  requisições): "Já cobrei" e "Cartão inválido" ficam só no sistema (tela,
  Cobranças e relatório mensal), e a linha mostra "Só no sistema (não vai ao
  HITS)". Com `CREDITO_ANOTAR_HITS=true` no `.env`, volta a anotar
  "CRÉDITO COBRADO - data - nome" / "CARTÃO INVÁLIDO - data - nome" na
  Observação Recepção da reserva (~1 min cada; desfazer tira a linha).
- A lista fica em abas: **Cobrar agora**, Sem crédito, Parcial, Pagas,
  **Cartão inválido** e Todas.

## Como usar

1. A tela abre em **"Cobrar agora"** (check-in nos próximos 3 dias sem crédito
   ou parcial). Com "Check-in de / até" preenchido, ela mostra o que falta
   cobrar no período escolhido. **"Coletar agora"** busca no HITS (período de check-in
   padrão 3 dias, ajustável até 60). Sem clique, nada é coletado.
2. **"Já cobrei"** tira a reserva de "Cobrar agora" pra toda a equipe (com seu
   nome e hora). Quando o HITS mostrar o crédito, ela vai
   para "Pagas" na próxima coleta.
   Reserva que a coleta já trouxe com crédito (aba **Pagas**) também tem
   "Já cobrei": use quando a equipe cobrou antes de a coleta passar. Ela entra
   no relatório de cobranças e nos relatórios do período como cobrada.
   **"Cobrado pela recepção"** é o mesmo "Já cobrei", para quando foi a
   recepção que cobrou: a reserva sai de "Cobrar agora", a linha no HITS
   (quando ligada) diz "CRÉDITO COBRADO PELA RECEPÇÃO", e nos relatórios ela
   conta para a recepção, não para quem clicou. Nos PDFs sai "RECEPÇÃO" na
   observação. "Desfazer" vale para as duas.
3. **"Cartão inválido"** marca a reserva (a linha fica vermelha pra equipe).
   Quando for cobrada, use "Já cobrei" nela: o cartão inválido sai e fica o
   crédito cobrado.
4. Filtre por hotel, empresa e período de check-in. A etiqueta amarela
   **"conferência"** liga pra uma diferença aberta daquela reserva na aba
   Conferência.
5. **Crédito › Cobranças:** relatório de quem cobrou o quê no dia, com total
   por pessoa e exportação em Excel (CSV), impressão e Word.
   **"PDF do dia"** baixa o PDF no modelo da equipe (COBRANÇAS - DD_MM):
   uma linha por reserva marcada no dia, separada por hotel; "Já cobrei" sai
   VALIDO e "Cartão inválido" sai INVALIDO (com as duas marcas, vale a
   cobrança). Booking, Expedia, Decolar, HRS e o motor saem com o próprio
   nome; os demais, como OPERADORA, com o nome na observação.
6. **Crédito › Relatórios:** veja a seção abaixo.

## Relatórios (extrator de qualquer período; o do mês sai todo dia 10)

- **Período:** escolha **De** e **Até** (ou um **Mês**, que preenche os dois) e
  clique **"Extrair relatório"**: baixa o Excel completo, com gráficos e os
  números de agora. A tela mostra a prévia do mesmo período.
- **Duas formas de contar:**
  - **pelo check-in:** das reservas que o Crédito **identificou** (entraram
    para cobrar: sem crédito ou parcial) com check-in no período, quantas foram
    **cobradas pela equipe** ("Já cobrei" até o dia do check-in), quantas
    apareceram **pagas no HITS** antes do check-in, quantas ficaram com
    **cartão inválido**, quantas **não foram cobradas**, as cobradas depois do
    check-in e as que **saíram da lista** (canceladas, faturadas…, fora da conta);
  - **pelo dia da cobrança:** cada "Já cobrei" e "Cartão inválido" conta no dia
    em que foi feito, seja qual for o check-in (no dia 15 cobrei reservas do
    dia 31: contam como cobradas no dia 15), separando antes/depois do check-in.
- **Por membro da equipe:** quantas cada pessoa cobrou (antes e depois do
  check-in), cartões inválidos marcados e o valor das reservas cobradas.
- **Recepção:** em **"Cobranças da recepção"**, na própria tela, lance quantas
  reservas a recepção cobrou: dia da cobrança e quantidade (hotel, valor e
  observação são opcionais). O sistema guarda o lançamento, com quem lançou e
  quando, e ele aparece nos cartões, na tabela por dia e em todo relatório
  extraído, já preenchido na aba **Recepção** do Excel. Lançou errado:
  **Apagar** na linha e lançar de novo. Um relatório já guardado não muda:
  para incluir um lançamento novo, use **"Guardar o mês"** de novo. Na aba
  Recepção do Excel também dá para digitar à mão; ela entra no Resumo, no Por
  dia da cobrança, na Equipe e no Por hotel.
- **Dia 10:** o sistema gera sozinho o relatório do **mês anterior inteiro** e
  o guarda. Na tela, **"Relatórios guardados"** tem o link para baixar. Se o
  servidor estiver desligado no dia 10, ele gera assim que voltar. **"Guardar o
  mês"** guarda na hora o do mês escolhido (substitui o guardado).
- **Como os dados são guardados:** a cada coleta, o sistema registra cada
  reserva identificada, quando foi vista paga e quando saiu da lista. Isso
  não faz nenhuma requisição a mais ao HITS. Como a coleta só roda pelo
  botão, "Paga no HITS" só aparece se alguém coletou entre o pagamento e o
  check-in. O registro começou em 15/12/2026: o relatório de dezembro cobre
  só a partir daí.
- **A planilha (Excel):** **Resumo** (os dois fluxos, com gráficos),
  **Gráficos** (indicadores no alto: % cobradas ou pagas antes do check-in,
  valor garantido e valor ainda sem cobrança, antecedência média, dia com mais
  cobranças; e gráficos de valor por resultado, cobranças por dia da equipe e
  da recepção, equipe × recepção, dias entre a cobrança e o check-in, por
  canal, % por hotel e por dia da semana; os mesmos números e gráficos aparecem
  na tela **Crédito › Gráficos**, que abre no mês atual e aceita mês ou De/Até), **Por check-in**, **Por dia da cobrança**, **Equipe** e **Por hotel** (cada
  uma com gráfico), e as abas de dados: **Reservas** (as identificadas, com o
  resultado), **Cobranças** (todas as cobranças e cartões inválidos marcados
  no período, com quem e quando) e **Recepção** (o que foi lançado na tela,
  e onde dá para digitar à mão).

### Reservas cobradas e não cobradas (PDF)

Em **Crédito › Relatórios**, escolha De / Até (check-in), depois "Cobradas e
não cobradas", "Cobradas" ou "Não cobradas", e clique em **"Baixar PDF"**. Cada
linha diz se foi cobrada, quem marcou e em que dia. "Não cobradas" inclui as de
cartão inválido. As pagas no HITS sem "Já cobrei" só saem na opção com todas, e
as canceladas sem cobrança não entram.

**PARCIAL** aparece na observação quando o HITS mostra só parte do crédito na
última coleta: neste PDF, no PDF do dia, na exportação de Cobranças e nas abas
Reservas e Cobranças do Excel. Se a reserva for quitada, o aviso sai na coleta
seguinte.

### Preencher à mão

As abas de conta são fórmulas sobre as abas de dados: digitar ou corrigir ali
refaz tudo, gráficos inclusive. **"Planilha em branco"** baixa o modelo do
período, sem dados:

- **Recepção:** dia da cobrança e reservas cobradas (hotel, check-in e valor
  são opcionais);
- **Cobranças:** dia, tipo (Cobrada ou Cartão inválido, pela lista), membro,
  hotel e check-in; "Antes/depois do check-in" se calcula sozinho;
- **Reservas:** data de check-in, hotel e o **Resultado**, pela lista (Cobrada,
  Paga no HITS, Cobrada após o check-in, Cartão inválido, Não cobrada, Saiu da
  lista). Para alguém que não está na Equipe, digite o nome numa linha vazia
  dessa aba.

O mesmo vale para corrigir o relatório gerado pelo sistema.

## Acesso e observações

- **Acesso:** o ADMIN libera por pessoa, em **Equipe** (caixa "Crédito"). O
  ADMIN sempre tem. Com a anotação ligada o módulo **escreve no HITS**, então
  convém liberar só a quem cobra.
- **Código:** `automacao_credito/` (regras e coleta) e `web/credito.py`
  (tela, marcas e anotações no HITS) e `web/credito_relatorio.py` (relatório
  mensal).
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
