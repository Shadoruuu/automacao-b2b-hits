# Automação B2B: o que ela faz

## Em uma frase

Ela pega as reservas B2B que chegam por e-mail e as lança sozinha no HITS, confere depois se tudo ficou certo e cancela no HITS as reservas que o portal avisa que foram canceladas. Antes, a equipe fazia esse trabalho à mão.

## O problema que resolve

As agências fecham reservas no portal **B2B Reservas**, e o portal manda um e-mail com o voucher de cada uma. Antes, alguém da equipe precisava:

1. abrir cada e-mail e ler o voucher;
2. ver se a reserva já não estava no HITS;
3. criar a reserva no HITS, escolhendo hotel, datas, hóspedes, categoria e quarto;
4. acertar o valor, a observação, o canal de vendas e o anexo do voucher;
5. conferir se tudo ficou certo.

Quando uma reserva é cancelada no portal, chega outro e-mail, e alguém precisava achar a reserva no HITS e cancelá-la.

A automação faz tudo isso. A equipe só entra quando há uma dúvida que a máquina não deve resolver sozinha.

## Os três robôs

A automação tem três robôs independentes. Cada um tem a sua tela, o seu botão e o seu botão de parar:

| Robô | O que faz |
|---|---|
| **Inserção e conferência** | Lança as reservas novas no HITS e confere o que ficou gravado |
| **Conferência** | Só confere reservas já lançadas, sem lançar nada |
| **Cancelamento** | Cancela no HITS as reservas que o portal avisou que foram canceladas |

Como os três usam a mesma conta do HITS, eles se revezam: se um está no HITS, o outro espera a vez e segue em seguida.

## Como funciona, passo a passo

**1. Leitura dos e-mails (a cada 10 minutos, sozinha)**
O sistema olha a pasta B2B do Outlook e lê os e-mails não lidos. De cada um, tira os dados do voucher: hóspede, hotel, datas, categoria, valor e localizador. Separa os e-mails em dois grupos: reservas novas vão para o robô de inserção, e avisos de cancelamento vão para o robô de cancelamento. Nessa etapa, nada é gravado em lugar nenhum.

**2. Lançamento no HITS (quando alguém aperta o botão)**
Com um clique em "Inserir pendentes no HITS", o robô de inserção abre o HITS na tela do computador e, para cada reserva:
- confere se o localizador já existe no HITS. Se existir, não cria outra;
- cria a reserva no hotel certo, na categoria vendida;
- acerta o valor das diárias, a observação, o canal B2B, o promotor e anexa o PDF do voucher;
- confere o resultado.

Quando a reserva fica certa, o e-mail é marcado como lido e sai da lista.

**3. Conferência (a cada 1 hora, sozinha)**
O robô de conferência reabre no HITS as reservas que lançou e ainda não tinham sido conferidas. Compara campo a campo com o voucher: datas, status, hóspedes, valor, categoria, observação, promotor e anexo. O que dá para corrigir com segurança, ele corrige. O resto fica marcado como "Conferir no HITS" para alguém ajustar.

**4. Cancelamento (quando alguém aperta o botão)**
Com um clique em "Cancelar pendentes no HITS", o robô de cancelamento procura cada reserva no HITS pelo localizador do e-mail. Antes de cancelar, confere que é uma só reserva, no hotel do e-mail, com o mesmo check-in e ainda confirmada. Se algo não bater, não cancela nada e mostra o motivo. Se bater, cancela a reserva inteira com o motivo "CANCELOU A RESERVA", relê para ter certeza de que ficou cancelada e marca o e-mail como lido. Uma reserva cancelada assim nunca é lançada de novo pelo robô.

## As regras que protegem a operação

- **Na dúvida, não grava.** Se o voucher tiver um dado faltando ou confuso, o sistema não lança a reserva. Ela fica como "Bloqueada" e mostra o motivo. Exemplos: hotel desconhecido, mais de um quarto, moeda estrangeira, categoria diferente de Luxo ou Standard.
- **Nunca lança duas vezes.** O sistema guarda cada reserva que já lançou. Se algo falhar no meio, ele continua de onde parou, sem criar outra.
- **Categoria: só sobe.** A reserva vai para a categoria vendida. Se ela estiver lotada, o sistema sobe para a próxima (Standard → Luxo → Superior) e registra o upgrade na observação. Nunca coloca o hóspede numa categoria abaixo da que ele comprou.
- **Lançar e cancelar exigem uma pessoa.** Ler e conferir são automáticos. Lançar ou cancelar reservas no HITS só acontece quando alguém aperta o botão. O cancelamento automático pode ser ligado na configuração, mas vem desligado.
- **Cancelar só com certeza.** O robô só cancela se achar exatamente uma reserva ativa com o localizador do e-mail, no mesmo hotel e com o mesmo check-in.
- **Quando trava, pede ajuda.** Se uma tela do HITS não responder como esperado, o robô pausa e mostra um aviso na própria janela do HITS. A pessoa resolve e manda o robô seguir. O que ela fez fica registrado para ensinar o robô depois.

## A tela

O acesso é por navegador, na rede interna, com usuário e senha. No topo, uma faixa mostra o que cada um dos três robôs está fazendo agora: livre, trabalhando, esperando a vez no HITS ou pausado pedindo ajuda.

| Aba | Para que serve |
|---|---|
| **Inserção** | Robô de inserção e conferência: lista as reservas novas dos e-mails e a situação de cada uma. Daqui se lançam as reservas no HITS. |
| **Conferência** | Robô de conferência: mostra o resultado da conferência de cada reserva lançada. "Ver campos" mostra, campo a campo, o que diz o voucher e o que está no HITS. |
| **Cancelamento** | Robô de cancelamento: lista os avisos de cancelamento dos e-mails. Daqui se cancelam as reservas no HITS. |
| **Log** | Histórico de tudo o que foi feito: lançamentos, correções, conferências e problemas, com data e quem acionou. |
| **Equipe** | O administrador cadastra quem pode usar. |

## O que cada situação quer dizer

| Situação | Significado | O que fazer |
|---|---|---|
| Pendente | Pronta para lançar | Inserir no HITS |
| Concluída | Lançada e conferida, tudo certo | Nada |
| Conferir no HITS | Lançada, mas algum dado está diferente do voucher | Ver os campos e ajustar no HITS |
| Bloqueada | O voucher tem uma dúvida | Ler o motivo e lançar à mão, se for o caso |
| Já existe no HITS | A reserva já estava lá | Nada (o robô não cria outra) |
| Incerta | O lançamento foi enviado, mas não deu para confirmar | Procurar a reserva no HITS antes de qualquer coisa |
| Erro | Falhou antes de lançar | Tentar de novo |
| Cancelamento pendente | O portal avisou o cancelamento | Cancelar no HITS |
| Cancelada no HITS | O robô cancelou a reserva, ou ela já não estava ativa no HITS | Nada |

## O que ela ainda não faz

- Não cancela só um dos quartos de uma reserva: cancela a reserva inteira.
- Não muda datas, hóspedes ou categoria de uma reserva já lançada: só aponta a diferença.
- Não lança vouchers com mais de um quarto.
- Precisa de um computador com Windows, o Outlook aberto e o servidor ligado. Se esse computador desligar, a automação para.

## Onde ela roda hoje

Num computador da rede interna que tem o Outlook da caixa centralizadora aberto. O robô usa a tela desse computador para operar o HITS. O código está sendo preparado para ser levado a um sistema maior.

## Para quem vai mexer no código

Instalação, configuração, estrutura do código, regras em detalhe e guia de migração estão na [documentação técnica](docs/DOCUMENTACAO_TECNICA.md).
