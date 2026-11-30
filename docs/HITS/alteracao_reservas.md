# Alteração de reservas

## Estado e escopo
O material `mapeamento-hits-insercao` descreve operacoes especificas em reservas existentes, observadas ao vivo em datas indicadas. Parte das alteracoes esta **OBSERVADA segundo a fonte**, mas nao foi validada neste projeto. Cancelamento foi observado em vouchers de teste; dialogo e selecao de motivo ainda precisam de mapeamento completo.

## Operações observadas na referência
- Localizar pelo voucher usando filtro “Voucher”; após abrir, aguardar a navegação para `reservations/<voucher>/edit` e confirmar voucher no cabeçalho.
- Corrigir valor das diárias reabrindo o editor no card e preenchendo um campo por noite. Há um modal subsequente perguntando se deve aplicar aos dias seguintes; a referência escolhe “Não”. Validar essa semântica antes de qualquer uso.
- Acrescentar ou remover uma linha em observação sem substituir o texto restante. Remoção exige confirmação; isso é escrita e não está autorizada nesta fase.
- Editar contato de reserva já criada: a referência relata que e-mail, celular e telefone ficam editáveis, mas nome permanece bloqueado. Salvar ou descartar são ações distintas.
- Atualizar localizador do canal pelo gestor de canal após a criação, como parte da correção de origem.
- Em emails subsequentes para a mesma chave, o pipeline de origem detecta campos alterados; aplica automaticamente apenas valor da diária. Demais diferenças ficam pendentes de ação manual.

## Limites explicitamente relatados pela fonte
Datas, quantidade de hóspedes e categoria não têm fluxo de edição pós-criação confirmado na interface de origem. Não inferir que sejam editáveis. Alterar tarifa, contato, observação ou localizador modifica dado persistido; requer autorização específica e conferência do registro certo.

## Identificação e segurança
A referência usa voucher e verifica o cabeçalho. Para este projeto, exigir identificação inequívoca antes de qualquer edição; se voucher, hotel ou detalhe divergirem, parar. Não repetir escrita após timeout sem consultar primeiro o estado atual. Alteração e cancelamento devem ter documentação e autorização separadas.

## Cancelamento - evidencia atualizada
A interface mostrou `#cancelReservation` com o rotulo "Cancelar". A captura de tela posterior do usuario exibiu um dialogo com o campo "Motivo do cancelamento" e opcoes. Corrige-se a anotacao anterior que dizia nao haver dialogo/motivo. O usuario informou que os vouchers 761706 e 761757 foram cancelados; para 761757, a automacao ainda lia Confirmada antes da acao manual. Obrigatoriedade do motivo e fluxo de confirmacao nao foram validados independentemente.

## Update - test vouchers reported cancelled by the user
On 2026-11-30, the user reported vouchers 761706 and 761757 as cancelled in HITS. For 761757, automation did not confirm the state and an independent read still showed Confirmada before the user's manual action. No reread independently verified the final status.
