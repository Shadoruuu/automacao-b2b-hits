# Automação B2B: o que ela faz

## Em uma frase

Ela pega as reservas B2B que chegam por e-mail e as lança sozinha no HITS, conferindo depois se tudo ficou certo. Antes, a equipe fazia esse trabalho à mão.

## O problema que resolve

As agências fecham reservas no portal **B2B Reservas**, e o portal manda um e-mail com o voucher de cada uma. Antes, alguém da equipe precisava:

1. abrir cada e-mail e ler o voucher;
2. ver se a reserva já não estava no HITS;
3. criar a reserva no HITS, escolhendo hotel, datas, hóspedes, categoria e quarto;
4. acertar o valor, a observação, o canal de vendas e o anexo do voucher;
5. conferir se tudo ficou certo.

A automação faz esses cinco passos. A equipe só entra quando há uma dúvida que a máquina não deve resolver sozinha.

## Como funciona, passo a passo

**1. Leitura dos e-mails (a cada 10 minutos, sozinha)**
O sistema olha a pasta B2B do Outlook e lê os e-mails não lidos. De cada um, tira os dados do voucher: hóspede, hotel, datas, categoria, valor e localizador. Mostra tudo numa lista, com a situação de cada reserva. Nessa etapa, nada é gravado em lugar nenhum.

**2. Lançamento no HITS (quando alguém aperta o botão)**
Com um clique em "Inserir pendentes no HITS", o robô abre o HITS na tela do computador e, para cada reserva:
- confere se o localizador já existe no HITS. Se existir, não cria outra;
- cria a reserva no hotel certo, na categoria vendida;
- acerta o valor das diárias, a observação, o canal B2B, o promotor e anexa o PDF do voucher;
- confere o resultado.

Quando a reserva fica certa, o e-mail é marcado como lido e sai da lista.

**3. Conferência (a cada 1 hora, sozinha)**
O robô reabre no HITS as reservas que lançou e ainda não tinham sido conferidas. Compara campo a campo com o voucher: datas, status, hóspedes, valor, categoria, observação, promotor e anexo. O que dá para corrigir com segurança, ele corrige. O resto fica marcado como "Conferir no HITS" para alguém ajustar.

## As regras que protegem a operação

- **Na dúvida, não grava.** Se o voucher tiver um dado faltando ou confuso, o sistema não lança a reserva. Ela fica como "Bloqueada" e mostra o motivo. Exemplos: hotel desconhecido, mais de um quarto, moeda estrangeira, categoria diferente de Luxo ou Standard.
- **Nunca lança duas vezes.** O sistema guarda cada reserva que já lançou. Se algo falhar no meio, ele continua de onde parou, sem criar outra.
- **Categoria: só sobe.** A reserva vai para a categoria vendida. Se ela estiver lotada, o sistema sobe para a próxima (Standard → Luxo → Superior) e registra o upgrade na observação. Nunca coloca o hóspede numa categoria abaixo da que ele comprou.
- **Lançar exige uma pessoa.** Ler e conferir são automáticos. Gravar reservas novas no HITS só acontece quando alguém aperta o botão.
- **Quando trava, pede ajuda.** Se uma tela do HITS não responder como esperado, o robô pausa e mostra um aviso na própria janela do HITS. A pessoa resolve e manda o robô seguir. O que ela fez fica registrado para ensinar o robô depois.

## A tela

O acesso é por navegador, na rede interna, com usuário e senha.

| Aba | Para que serve |
|---|---|
| **Coleta** | Lista os e-mails recebidos e a situação de cada reserva. Daqui se lançam as reservas no HITS. |
| **Conferência** | Mostra o resultado da conferência de cada reserva lançada. "Ver campos" mostra, campo a campo, o que diz o voucher e o que está no HITS. |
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

## O que ela ainda não faz

- Não cancela reservas.
- Não muda datas, hóspedes ou categoria de uma reserva já lançada: só aponta a diferença.
- Não lança vouchers com mais de um quarto.
- Precisa de um computador com Windows, o Outlook aberto e o servidor ligado. Se esse computador desligar, a automação para.

## Onde ela roda hoje

Num computador da rede interna que tem o Outlook da caixa centralizadora aberto. O robô usa a tela desse computador para operar o HITS. O código está sendo preparado para ser levado a um sistema maior.

## Para quem vai mexer no código

Instalação, configuração, estrutura do código, regras em detalhe e guia de migração estão na [documentação técnica](docs/DOCUMENTACAO_TECNICA.md).
