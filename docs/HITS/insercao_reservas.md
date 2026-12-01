# Inserção de reservas no HITS

## Fonte e confiabilidade
Fonte principal: `mapeamento-hits-insercao/LEIA-ME.md`, `config/selectors.yaml`, `config/campos.yaml` e `codigo/sistema_reservas.py`. O material declara que o fluxo e os seletores foram mapeados ao vivo entre julho e novembro de 2026 em unidades da rede. Portanto, registramos os itens de interface abaixo como **OBSERVADOS segundo a fonte**, não como teste ou validação deste projeto. Confirmar versão, perfil e hotel antes de qualquer uso automatizado. As regras comerciais da Tri Hotéis citadas no material são políticas do projeto de origem, não regras universais do HITS.

## Fluxo observado (referência, não executar automaticamente)
1. Autenticar no portal SSO via `SISTEMA_URL`; login mapeado em `#Email`, `#Password` e botão `button[type='submit']:has-text('Login')`. O ícone de menu (`role=link[name='menu']`) foi usado como sinal de pós-login.
2. Para conta de rede, selecionar a unidade em “Select brand”. A referência recomenda comparar nomes ignorando acentos; ainda assim, conferir visualmente o hotel ativo. Contas de hotel único não usam essa troca.
3. Abrir menu → “Reserva” → “Reservas”. Há textos duplicados em elementos ocultos de layouts diferentes; a implementação de referência filtra por visibilidade e texto exato.
4. Antes de nova reserva, pesquisar “Localizador do canal” pelo filtro “Mais”. A referência considera qualquer resultado existente como duplicidade e interrompe a criação.
5. Acionar `#btn_new_reservation`.
6. Preencher contato: nome (`#reservationContactName`) e ao menos um entre e-mail/celular, segundo observação da fonte. Empresa (`#Company`) requer escolher a sugestão para preencher dados associados; só digitar não basta.
7. Buscar disponibilidade com check-in, noites, quantidade de quartos, adultos e crianças. Check-out é recalculado pelo sistema. Ao informar crianças, surgem campos de idade individuais.
8. Na lista retornada, expandir a categoria/tarifa desejada e confirmar o plano visível. A referência seleciona entre os resultados da busca.
9. Selecionar quarto específico ou o primeiro disponível e confirmar o modal.
10. A fonte relata que, durante a criação, a janela de diária se fecha rapidamente e a reserva pode nascer com BRL 0,00. O fluxo de referência corrige cada noite imediatamente depois que o voucher é identificado, ainda na mesma página/sessão. A implementação agora confere primeiro a soma dos campos, salva e depois lê o total nos cartões de apartamento; só marca a diária como correta se o valor persistido corresponder ao total esperado. Se não confirmar, registra falha parcial pelo voucher e proíbe recriar automaticamente. O comportamento e os seletores ainda precisam ser revalidados em ambiente de teste.
11. Se surgir a tela “Pagamento” associada a abrir conta/check-in, a referência apenas fecha o modal (`#btn_cancel_payment`) sem preencher. Esta automação não deve executar check-in ou ação financeira.
12. Ler e registrar o voucher assim que a reserva existir; então, sem sair da página, aplicar as correções necessárias (diária, observação e gestor de canal/localizador) e reler os cartões da reserva para confirmar o valor persistido. Se qualquer correção falhar, manter o voucher e registrar sucesso parcial; retomar pelo voucher, nunca refazer a criação.
13. Conferir campos possíveis e registrar resultado. O modelo de origem guarda voucher antes das correções para não recriar reserva caso a etapa posterior falhe.

Este fluxo inclui ações de escrita descritas no material. Sua documentação não autoriza executá-las neste projeto. A criação e correção só poderão ser automatizadas após validação em ambiente seguro, autorização explícita e revisão dos controles.

## Processo recomendado para reduzir risco e tempo

1. Validar o voucher e todos os dados obrigatórios antes de abrir o HITS; qualquer ambiguidade ou ausência bloqueia a gravação.
2. Abrir uma sessão do HITS e mantê-la durante o lote, confirmando a unidade ativa antes de cada reserva.
3. Pesquisar o localizador do canal e só então iniciar a criação. Depois da tentativa de confirmação final do apartamento, não repetir a criação automaticamente: um timeout exige buscar a reserva no HITS.
4. Assim que a URL/voucher da reserva existir, registrar o voucher no controle local e corrigir a diária ainda na mesma tela/sessão. O modal inicial fecha sozinho, então o caminho seguro observado é reabrir o editor da diária.
5. Conferir a soma das diárias antes do salvamento e reler o total nos cartões após salvar. Só classificar como concluída se a leitura persistida corresponder ao total esperado; caso contrário, manter como pendente pelo voucher, sem recriar.
6. Aplicar observação e localizador do canal; guardar verificação, status e evidência mínima. Uma falha após criação é sucesso parcial e deve ser retomada pela reserva existente.

Esse caminho evita login e busca adicionais entre criação e correção e impede que uma confirmação lenta gere uma segunda reserva. A verificação de seletores é uma proteção implementada no código, não uma validação ao vivo: antes de produção, executar em ambiente de teste e confirmar o comportamento do modal, do cartão, do total e da resposta final do HITS.

### Pré-checagem obrigatória de duplicidade

Antes do botão de nova reserva, a unidade correspondente ao hotel deve estar ativa e a busca pelo Localizador do Canal deve incluir reservas de todos os status. A automação só libera a criação quando o contador estabilizar em zero. Resultado positivo, contador instável ou ilegível, ou resultado sem voucher legível bloqueiam a gravação. Também bloqueia se o voucher de origem não trouxer Localizador do Canal explícito. O número de confirmação não é tratado como localizador automaticamente. Para vouchers sem localizador, a inserção aguarda o mapeamento e validação de uma busca alternativa confiável no HITS por hóspede, hotel e período.


Antes do botão de nova reserva, a unidade correspondente ao hotel deve estar ativa e a busca pelo Localizador do Canal deve incluir reservas de todos os status. A automação só libera a criação quando o contador estabilizar em zero. Resultado positivo, contador instável ou resultado sem voucher legível bloqueiam a gravação. Também bloqueia se o voucher de origem não trouxer Localizador do Canal explícito. O número de confirmação não é tratado como localizador automaticamente. Para vouchers sem localizador, a inserção aguarda o mapeamento e validação de uma busca alternativa confiável no HITS por hóspede, hotel e período.

## Campos observados na interface
Ver tabela detalhada em `campos_reservas.md`. Em resumo: contato/empresa; busca de estadia e ocupação; categoria/plano de tarifa; apartamento; valor por diária; observação; canal/localizador. A fonte não mapeia uma entrada direta e comprovada para todos os dados extraídos do e-mail (por exemplo, forma de pagamento, tipo de quarto ou agência); alguns são usados em decisões internas e/ou texto de observação.

## Comportamento de falhas descrito
A referência distingue falha temporária, validação, sistema e duplicidade; captura screenshot ao falhar; usa retry para erros considerados temporários; não deve repetir a criação sem verificar se a tentativa anterior gravou. Ela registra voucher antes da correção subsequente e classifica sucesso parcial se essa correção não conclui. Não copiar a política de retry sem revisar idempotência e resultado incerto.

## Regras da Tri Hotéis na referência (não generalizar)
A origem lista preferência de categoria Standard e depois Luxo básica, evita categorias como Superior/Suíte/PNE enquanto houver alternativas, não aloca casal em Twin e trata criança menor de cinco anos sem acrescentar cama. Também usa texto padronizado de observação. Essas decisões dependem de política operacional atual e precisam de confirmação do responsável antes de uso. Não inferir tarifa ou contornar falta de disponibilidade.

## Pontos a validar antes de transformar em implementação
- Confirmar domínio/SSO e diferença em relação ao piloto de Governança.
- Confirmar se `SISTEMA_URL` e seletores seguem atuais em cada tenant.
- Demonstrar formulário em ambiente de teste e verificar o comportamento da diária e dos modais.
- Confirmar como a reserva criada é recuperada e quais campos podem ser lidos de volta.
- Validar seleção do hotel contra identidade/código estável, não só nome textual.
- Confirmar regra atual de contato obrigatório, empresa, canal e localizador.
- Rever retry, screenshots e logs para proteger dados pessoais e evitar gravação duplicada.
- Validar regras operacionais de categoria, cama, crianças, observação e valor.

## Observação ao vivo — 2026-11-30
Foi realizada navegação visual de leitura no endereço fornecido: login → seleção de hotel → Reserva → Reservas → primeiro registro visível → área/controle de observações. A sequência alcançou a área em todas as 24 unidades exibidas pela conta. Nenhuma observação foi aberta para edição ou modificada. O inventário completo foi registrado neste documento e no histórico.
