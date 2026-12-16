# Histórico de aprendizado

## 2026-11-30 — Base documental inicial
- Fonte: pedido do projeto e `HITS_MIGRATION.md` do piloto de Governança.
- Aprendido: piloto usa Python/Playwright/Chromium; separa configuração, autenticação, navegação, leitura e persistência; mantém credenciais fora do código; sanitiza erros; lê cartões visíveis e rejeita estados incompletos/conflitantes.
- Limites: login, seleção de hotel e hosts foram observados no contexto do piloto e precisam ser reconfirmados. Menus/seletores de Governança, esquema SQLite e semântica da fila são exclusivos daquele piloto até evidência em contrário.
- Reservas: nenhum procedimento, campo ou seletor foi observado. Sem implementação de escrita.
- Decisão: iniciar documentação independente em `docs/HITS/`; não copiar código ou banco do projeto Governança.

## 2026-11-30 — Integração do mapeamento de inserção
- Fonte: `mapeamento-hits-insercao/LEIA-ME.md`, `config/selectors.yaml`, `config/campos.yaml`, `codigo/reserva.py`, `codigo/sistema_reservas.py`, `codigo/main.py` e `codigo/hits_api.py`.
- A fonte declara que navegação, seletores e comportamentos foram mapeados ao vivo entre julho e novembro de 2026. Registrados como OBSERVADOS segundo a origem; ainda não testados/validados neste projeto.
- Aprendido: caminho Reserva → Reservas; prevenção pelo Localizador do canal; contato, busca de disponibilidade, tarifa/categoria, apartamento e leitura de voucher; correções posteriores de diária, observação e gestor de canal.
- A referência relata possível diária inicial de BRL 0,00 e correção posterior. Mantido como risco de alta prioridade para reconfirmação, não como comportamento garantido.
- Registrado o inventário de campos de e-mail e seletores HITS. Obrigatoriedade do parser não equivale a obrigatoriedade no formulário.
- Alteracoes observadas segundo a fonte: valor de diaria, observacao e contato; datas, ocupacao e categoria sem fluxo de edicao confirmado. O cancelamento foi observado em testes, mas o motivo e o fluxo final ainda precisam de mapeamento.
- Divergência registrada: domínio/login do piloto Governança versus SSO do mapeamento de inserção; não presumir que sejam o mesmo tenant ou fluxo.
- API descrita em `hits_api.py` é interna ao aplicativo e usa cabeçalhos de autorização. Não se presume autorização para reutilização; manter cabeçalhos como segredos e preferir API oficialmente documentada.
- Decisão: manter o diretório fonte como referência; não executar/importar código, não copiar banco ou regras comerciais e não realizar escrita.

## 2026-11-30 — Acesso visual de leitura ao HITS
- Com o link fornecido pelo usuário, o login foi concluído e a conta apresentou a tela “Select brand”; não foi necessário tratar CAPTCHA ou MFA.
- Inventário visível da conta: 24 unidades. Foi percorrida uma unidade por vez usando o cartão da unidade, menu Reserva → Reservas, abertura do primeiro registro visível e rolagem até a área/controle de Observações.
- Em todos os 24 casos o controle de observação foi alcançado. Não foi digitado texto, aberto formulário de observação, acionado salvar, nem executada alteração/cancelamento/pagamento.
- Nenhum nome/dado de hóspede ou conteúdo de observação foi registrado. A janela ficou aberta na última unidade para acompanhamento.
- Divergência: o catálogo `config/hoteis_rede.yaml` da referência tinha 23 unidades; a conta exibiu também “TRI HOTEL GUAIBA”. Registrar como divergência observada, não atualizar o catálogo fonte automaticamente.
- A navegação confirma ao vivo, neste acesso, o domínio `trihoteis.hitspms.net` com login redirecionado a `login.hitspms.net`, menu “Reserva” → “Reservas”, cartão `.card-property`, controle de troca `.my-hotels`, botão `#btn_new_reservation`, ações de registro `btn_edit_*` e controle `#btn_addNote_reservation`/seção `.accordeon-notes`.
- Estado: OBSERVADO em sessão visual nesta data; não houve validação de regra operacional nem escrita em reserva.

## 2026-11-30 — Tentativa autorizada de reserva exemplo (resultado inconclusivo)
- Escopo solicitado: TRI HOTEL ANTONIO PRADO, empresa indicada pelo usuário, hóspede/celular genéricos, data genérica e tarifa zero.
- A busca da interface apresentou a categoria básica LUXO CA, tarifa exibida BRL 0,00 e disponibilidade; a seleção de empresa e os dados temporários do formulário foram aceitos.
- Após selecionar um apartamento e clicar no controle de confirmação do apartamento, a aplicação permaneceu em `#/reservations/create`; nenhum voucher ficou visível dentro do tempo de espera.
- Não repetir o fluxo automaticamente. A persistência precisa ser verificada primeiro na listagem; não é possível afirmar, apenas pela rota, se houve gravação ou se ficou um rascunho/formulário.
- Nenhuma captura ou informação pessoal foi registrada. O navegador foi mantido aberto nessa tela para revisão visual; nenhuma outra ação será executada enquanto o estado não for esclarecido.
- Resultado: **VOUCHER NÃO CONFIRMADO**; escrita/persistência **INCERTA**.

## 2026-11-30 — Resolução da tentativa exemplo
- Na revisão posterior, a tela de edição do HITS exibiu uma reserva criada para TRI HOTEL ANTONIO PRADO, com voucher **761694**, 1 apartamento, 1 adulto e valores BRL 0,00.
- O campo Empresa da reserva ficou associado a TRI HOTEL ANTONIO PRADO. A área de contato mostra apenas os dados genéricos de teste usados nesta operação.
- A incerteza registrada na tentativa anterior foi resolvida: o voucher aparece na tela `/reservations/761694/edit`. Não foi feita nova gravação após essa verificação.

## 2026-11-30 — Segunda reserva exemplo
- Criada outra reserva de teste no TRI HOTEL ANTONIO PRADO com empresa associada pela sugestão de autocomplete do próprio campo (`.auto-complete-results` → `li.auto-complete-item`), sem usar o seletor de troca de hotel.
- A categoria básica apareceu como “LUXO CA”; a arrumação Casal foi selecionada dentro desse bloco.
- HITS exibiu o voucher **761706** e a diária total permaneceu em BRL 0,00.
- Operação feita diretamente pela automação do navegador; nenhuma captura da área de trabalho foi usada.

## Cancelamento - evidencia atualizada em 2026-11-30
- A afirmacao anterior de que nao havia dialogo nem motivo estava incorreta.
- Captura de tela enviada pelo usuario mostrou o campo "Motivo do cancelamento" com uma lista de opcoes (incluindo ALTERACAO, CANCELOU A RESERVA, CARTAO INVALIDO, DUPLICIDADE e NO SHOW).
- O usuario confirmou que os vouchers de teste 761706 e 761757 foram cancelados. Para 761757, a automacao ainda lia Confirmada antes da acao manual do usuario.
- Nao ha verificacao independente de que o motivo seja obrigatorio nem de qual botao confirma a selecao. Nao generalizar sem observar o fluxo completo.

## 2026-11-30 - Third test reservation and user-reported cancellation
- Created test reservation voucher **761757** at TRI HOTEL ANTONIO PRADO, company TRI HOTEL ANTONIO PRADO, 1 room, 1 adult, check-in 15/12/2026, check-out 16/12/2026 and BRL 0.00 rate. Generic test contact.
- HITS showed the voucher as Confirmada. The automated attempt to activate `#cancelReservation` produced no identifiable application write; a subsequent read still showed Confirmada.
- The user later reported that the reservation was cancelled. Record the final state as user-reported; no independent reread followed.
- The user also confirmed that voucher 761706 was manually cancelled in HITS after the first automated attempt had failed.

## Screenshot de cancelamento - complemento do usuario
A interface apresenta um controle chamado "Motivo do cancelamento" e uma lista de motivos. Registrar o texto e as opcoes observadas, mas nao presumir obrigatoriedade ou resultado final sem acompanhar a confirmacao no HITS.

## 2026-12-03 — Reestruturação do código e testes (sem acesso ao HITS)
- O código de `mapeamento-hits-insercao/` foi movido para o pacote `integrations/hits/` e passou a importar só módulos deste projeto (configuração por `.env` com `HITS_*`). Regras puras separadas em `regras.py`.
- Criados: adaptador voucher B2B → `Reserva`, comando `insercao_b2b` (simular / verificar duplicidade / criar com `--confirmo-escrita`), registro local por localizador e modo acompanhado com gravação das intervenções manuais.
- Corrigido: observação B2B usava o modelo Coobrastur; observação duplicada a cada nova tentativa da correção; `campos_faltantes` quebrava com número; validação do PDF duplicada; extrator confundia o contexto de agência por palavras em valores/e-mails.
- Extrator B2B passou a ler hotel (bloco "TRI HOTEL ... / CIDADE, UF") e datas (faixa do bloco "Diárias") do próprio PDF.
- Espera após confirmar o apartamento ampliada de 15 s para 45 s (observação de 2026-11-30).
- Estado: TESTADO localmente (79 testes, sem HITS).

## 2026-12-03 — Primeiro teste ao vivo do robô (somente leitura, voucher 25435360)
- Comando: `--verificar-duplicidade` com janela visível e modo acompanhado. Nada foi gravado no HITS.
- 1ª execução: 3 pausas na etapa `trocar_unidade`, resolvidas pelo usuário (login à mão + clique no cartão do hotel). Causas lidas nas intervenções gravadas:
  - sessão salva vencida: o menu aparecia por um instante e o SPA redirecionava para `login.hitspms.net`; o robô achava que estava logado (falso positivo);
  - depois do login, a conta de rede para em `trihoteis.hitspms.net/#/login` com cartões `div.card-property id="TRI HOTEL SMART CHAPECÓ"`; ali não existe `.my-hotels`.
- Confirmado ao vivo: login em `login.hitspms.net` usa `input#Email`, `input#Password` e `button[type=submit]` "Login".
- Resultado: localizador 25435360 JÁ EXISTE (voucher 762475) no Tri Hotel Smart Chapecó.
- Corrigido no código: checagem de sessão exige menu estável e URL fora do login; `trocar_unidade` refaz o login se a sessão cair e clica direto no cartão na escolha de hotel; no login de rede já entra no hotel da reserva.
- Falha de segurança encontrada e corrigida: o observador gravava o conteúdo do campo de senha no `texto` do alvo (só `valor` era mascarado). Corrigido no JS e com segunda barreira no Python; os 3 arquivos já gravados foram limpos.
- 2ª execução, sem sessão salva: login, escolha de hotel e pesquisa automáticos, zero intervenções; mesmo resultado (voucher 762475). Estado: CONFIRMADO ao vivo para login, troca de unidade e duplicidade.

## 2026-12-03 — Primeira criação ao vivo (reserva de teste, Tri Hotel Xanxerê)
- Autorização específica do usuário para inserir esta reserva. Antes: simulação e duas verificações de duplicidade (somente leitura), localizador livre.
- Extrator: "Forma de pagamento: Cartão de Crédito" (com token) passou a valer como CV mesmo sem a linha "DEBITAR NO CARTAO" (dois vouchers reais da pasta B2B). Cartão + faturado no mesmo voucher continua bloqueado. Regra a confirmar com o usuário.
- Sessão salva abre `#/home` sem hotel escolhido (o storage_state não guarda o hotel da aba) e `.my-hotels` não abre o modal. Plano B: ir para `#/login` e clicar no cartão do hotel. Validado em 3 execuções.
- Empresa: a sugestão do autocomplete mostra nome, e-mail e cidade, não o CNPJ. Pesquisa pelos 14 dígitos com uma sugestão só passou a ser aceita . O botão de limpar fica coberto pela lista aberta: fecha com Escape antes.
- Criada como Confirmada: CAST, apto 008, café da manhã, 1 adulto. Total lido R$ 259,00 contra R$ 249,00 do voucher: o HITS lança sozinho a taxa de estacionamento (R$ 10,00/diária no Xanxerê, igual a `hoteis_rede.yaml`).
- Intervenção do usuário gravada: card → `#link_openModalFees_summary` ("Taxas") → desmarcar `#chkSelectAll` ("Taxas de hospedagem") → botão `saveFee()`. Automatizado dentro da etapa `diaria`, antes da conferência do total.
- Depois da intervenção, observação, Gestor de Canal (B2B) e anexo do PDF saíram automáticos. Estado final no registro: `concluida`.
- Usuário confirmou: "Cartão de Crédito" no B2B é CV. CAST é Casal Standard: a categoria estava ERRADA (o voucher vendeu LUXO).
- A reserva de teste foi cancelada pelo usuário e refeita.

## 2026-12-03 — Reinserção de teste (Tri Hotel Xanxerê)
- Categoria: a regra da Coobrastur ("Standard quando houver") valia também para o B2B. Agora a categoria vendida no voucher manda: LUXO → só Luxo Casal (CALX no Xanxerê); sem Luxo disponível, para (desde 2026-12-07 sobe para Superior; ver abaixo). Categoria fora de Luxo/Standard bloqueia.
- `--refazer-sobre-cancelada VOUCHER`: recria só se os vouchers achados para o localizador forem os informados e estiverem Cancelados.
- A pesquisa de duplicidade NÃO trouxe a reserva cancelada (0 registros): ou o filtro "todos os status" não inclui Cancelada, ou o cancelamento tira o localizador. Não afeta a trava contra duplicidade (reservas ativas aparecem).
- Taxa de estacionamento: a caixa "Taxas de hospedagem" (`#chkSelectAll`) leu desmarcada com a taxa aplicada; o estado dela não serve para decidir. A retirada passou a ser guiada pelo total: só alterna a caixa quando o total excede o voucher exatamente pela taxa do hotel (`hoteis_rede.yaml` × noites), confere e desfaz se não bater. Validado ao vivo: 259,00 → 249,00 sem intervenção.
- A gravação de intervenção passou a guardar se checkbox/radio ficou marcado ou desmarcado (o value era sempre "on").
- Resultado conferido por leitura: CALX, R$ 249,00, Confirmada. Tudo automático, exceto uma pausa de teste na diária (antes da retirada guiada pelo total).

## 2026-12-03 — Cancelamento da reserva de teste (pedido do usuário)
- Caminho confirmado ao vivo (lista de reservas filtrada pelo voucher): `#btn_more_<voucher>` (⋮ "Mais opções" da linha) → `#btn_cancel_<voucher>` ("Cancelar") → modal `.modal-cancel-reservation` → `#btn_optEntireReservation_cancelReservation` ("Toda a reserva") → `<select>` "Motivo do cancelamento" → `#btn_confirm_cancelReservation`. Aviso verde "Reserva de apartamento cancelada"; status da linha passa a "Cancelada". Sem confirmação extra.
- Cuidado: `#cancelReservation` (botão "Cancelar" DENTRO da reserva aberta) só fecha a edição — não cancela nada.
- Motivos disponíveis no Xanxerê: ALTERAÇÃO, CANCELOU A RESERVA, CARTÃO INVALIDO, DUPLICIDADE, HÓSPEDE INDESEJADO, NÃO EFETUOU PAGAMENTO DE GARANTIA, NO SHOW (...), OVER, SEM CONFIRMAÇÃO E HORARIO PREVISTO DE CHEGADA (...), TESTE/TREINAMENTO. Usado: TESTE/TREINAMENTO.
- Pesquisa pelo filtro Voucher com status "todos" MOSTRA a reserva cancelada (diferente da pesquisa por localizador do canal — pendência 13).
- O registro local (SQLite) não sabe do cancelamento: o voucher B2B continua `concluida` lá.

## 2026-12-03 — Inserção dos e-mails não lidos da pasta B2B (pedido do usuário)
- Dois não lidos, simulados antes (sem bloqueios) e criados com `--id-email`:
  - Smart Chapecó, 3 noites: a reserva anterior do mesmo localizador estava Cancelada e não apareceu na pesquisa de duplicidade; criada nova, total 615,00 → taxa de estacionamento 30,00 (10,00 × 3) retirada → 585,00. Primeira reserva de várias noites validada ao vivo.
  - Xanxerê, 1 noite: recriada com `--refazer-sobre-cancelada` sobre a reserva de teste cancelada; 259,00 → 249,00.
- Conferido por leitura: as duas Confirmadas, CALX, valores do voucher.
- Tudo automático, zero intervenções. Uma leitura de conferência depois falhou uma vez com tempo esgotado ao preencher a busca de hotel e passou na repetição.
- Marcar como lido automatizado: só com status `concluida`; validado ao vivo nos dois e-mails (a pasta ficou sem não lidos).

## 2026-12-03 — Arrumação segue a composição do B2B (pedido do usuário)
- Antes o robô escolhia sempre a 1ª opção do `<select>` de Arrumação (CASAL na Luxo Casal), mesmo com 1 hóspede ("SGL" na observação).
- Opções lidas ao vivo no Xanxerê (variam por categoria): SINGLE, CASAL/casal, CASAL+1, CASAL+2, TWIN, TRIPLO SOLTEIRO.
- Regra nova (só B2B, via `dados["arrumacao"]` do adaptador): 1 hóspede → SINGLE; 2 → CASAL ou TWIN (composição do voucher); 3 → CASAL+1 ou TRIPLO SOLTEIRO (twin: só TRIPLO SOLTEIRO); 4 → CASAL+2. Sem a opção na categoria, para antes de confirmar a tarifa (nada gravado). Outros fluxos mantêm o comportamento antigo.
- Conferido ao vivo sem gravar (tarifa não confirmada): 1 hóspede → CALX/SINGLE; 2 casal → CALX/CASAL; 3 → CA+1/CASAL+1.
- Correção de arrumação numa reserva JÁ criada (caminho indicado pelo usuário): seção "Observação de governança e do apartamento" → Ações: `#btn_showRooms_0` (wrap_text, expande os quartos) → lápis `[id^='btn_editTidyingNote_']` → modal `.modal-edit-tidying-note` com `#tidyingUpTasksInputGroup` (Arrumação), recorrência `#input_tidyingOption_0..2` (Não Ocorre / Check-In / Durante Toda Estadia) e `#input_reservationRoomNote_modal` → salvar `#btn_save_tidyingNote`. Existem dois `.modal-edit-tidying-note` no DOM: usar `:visible`.
- Não serve: "Atualizar/realizar upgrade" → Alterar categoria — o HITS recusa trocar a categoria por ela mesma.
- A coluna "Arrumação" da tabela da seção aparece vazia mesmo com a arrumação gravada; conferir pelo modal.
- As duas reservas inseridas em 2026-12-03 (1 hóspede, criadas com CASAL) foram corrigidas para SINGLE com autorização do usuário; recorrência e observação do apto preservadas, conferido reabrindo.

## 2026-12-03 — Tela em branco ao abrir o HITS (velocidade)
- Medido ao vivo (só leitura): a página do HITS em si carrega em ~5 s (3,5 MB, quase tudo `oneapp.js` + `vendors~oneapp.js`).
- A "tela em branco" era o `#/home` sem hotel escolhido: com a sessão salva o HITS abre assim, e o robô tentava 4× o modal "Meus hotéis" (que não abre nesse estado), ~28 s, antes de cair na escolha de hotel em `#/login` (~1 s).
- Mudança: sem hotel escolhido na página, vai direto à escolha de hotel; se o hotel pedido já está aberto, não troca; modal limitado a 2 tentativas; esperas fixas do menu → lista de reservas de 5,5 s para 1,8 s (o clique por texto já repete até o item aparecer).
- Resultado até o fim da pesquisa de duplicidade: 53 s → 24 s. Troca entre hotéis na mesma sessão ~3 s; mesmo hotel 0 s.
- Ainda dá para ganhar: a pesquisa de duplicidade tem ~5,8 s de esperas fixas (parte delas é a dupla leitura do contador, que evita falso positivo) e o navegador baixa os 3,5 MB a cada execução (contexto novo, sem cache).

## 2026-12-03 — Sessão única: duplicidade → inserção → conferência (pedido do usuário)
- Medição antes (voucher 763782, Smart Caxias, 3 noites): verificar 27,6 s + inserir 66,4 s + conferir 28,8 s ≈ 2 min 03 s, cada etapa abrindo o próprio navegador (login, hotel e busca repetidos) e a duplicidade pesquisada duas vezes.
- Agora `--criar` faz tudo no mesmo navegador: duplicidade → criação → correção (diária, taxa, observação, gestor, anexo) → conferência final na reserva que continua aberta (`corrigir_reserva(fechar_aba=False)` → `conferir_reserva`). Não precisa rodar `--verificar-duplicidade` antes.
- A conferência relê o gravado e compara com o voucher: observação (cartão), anexo do PDF (janela Anexos, fecha com `#btn_cancel_attachment`), arrumação (lápis da governança) e, na linha da lista (cabeçalho → célula, 16 colunas lidas ao vivo), check-in, check-out, status Confirmada, adultos+crianças, valor e código da categoria.
- Corrige sozinha o que tem caminho de edição conhecido: arrumação (troca e relê) e anexo ausente (anexa de novo). O resto que divergir vira status `conferir` no registro (não é retomado, e-mail fica não lido).
- A conferência vale mais que a verificação feita durante o preenchimento (relê o que ficou gravado).
- Validado ao vivo só a leitura, na 763782 (tudo correto, 32,7 s com navegador próprio). O caminho na mesma sessão e a correção automática de arrumação dentro do robô ainda não rodaram ao vivo: falta a próxima inserção real.
- O log termina com os tempos por etapa e o tempo total da sessão.
- 1ª rodada real da sessão única (763788): até a correção, 60 s; a conferência falhou porque o anexo do PDF deixa a janela Anexos aberta (URL `.../<voucher>/attachment`, não `/edit`), e a volta pelo menu travou com o submenu "Reservas" sem abrir e o `.overlay-nav` interceptando cliques. Corrigido: fecha Anexos antes de conferir, clica de novo em "Reserva" se o submenu não abrir, fecha o menu aberto antes de navegar. Status `conferir` passou a ser retomável (nova execução refaz só a conferência) — assim a 763788 terminou conferida (35 s com navegador próprio).
- O HITS guarda os filtros da última busca: depois de uma conferência a lista abriu só com o filtro de voucher, sem o chip "Status (Confirmada)", e a pesquisa de duplicidade parou (nada gravado). Agora, sem o chip, clica em "Restaurar" (filtros padrão) e segue. O caminho do "Restaurar" ainda não foi exercitado ao vivo (na rodada seguinte o chip estava lá).
- Rodada completa cronometrada (voucher 763793, Smart Caxias, 3 noites): **64 s do comando ao fim** — ler e-mail + navegador + login + hotel + lista 15 s, duplicidade 8 s, criação 12 s, correção 23 s, conferência 5 s; todos os 9 campos conferidos corretos. Antes: ~2 min 03 s em três execuções separadas.

## 2026-12-03 — Empresa/agência e taxa de estacionamento mais rápidas
- Empresa: ~1 s depois de abrir o formulário o HITS associa "Particular - Sem documento" e bloqueia o campo, sobrescrevendo o que já foi digitado; o botão de limpar só existe com o campo bloqueado; e logo depois de digitar aparecem itens `li.auto-complete-item` visíveis FORA do campo (lista velha), que faziam a busca pelo CNPJ desistir antes da resposta. Agora: espera o padrão chegar, limpa só se bloqueado, conta só sugestões sob o campo. CNPJ 4/4 (só leitura) e na rodada real; contato+empresa 1,6–2,9 s (antes ~5 s, com queda para a busca pelo nome).
- Taxa: espera o total assentar no valor do voucher OU valor + taxa (antes esperava 3 s pelo valor do voucher, que nunca vinha com a taxa lançada); espera a janela de Taxas fechar em vez de 1 s fixo; sem a espera de 3 s pelo modal "Pagamento" logo após a criação. Correção 23 s → 16 s.
- Duplicidade, dois falsos resultados vistos ao vivo (nada gravado em nenhum): (1) o contador ficou parado em "150 registro(s)" (lista anterior, todos os status) enquanto o filtro do localizador carregava — duas leituras iguais deram "duplicada"; (2) o aviso "Por favor aguarde..." (`.block-ui-container`) fica no DOM com opacidade 0 quando parado e o Playwright o considera visível. Agora o contador só vale sem block-ui com opacidade > 0, e mais de 5 reservas para um localizador vira erro temporário (repete a busca), nunca duplicidade.
- Rodada completa (763816): **55 s** do comando ao fim — duplicidade+inserção 30 s, correção 16 s, conferência 5 s; 9 campos conferidos corretos. Antes desta rodada: 64 s.

## 2026-12-07 — Categoria: upgrade quando não há quarto, Standard sem rótulo
- Reserva 25597312 bloqueada por "categoria ausente": o PDF trazia `STANDARD` sozinho abaixo da cidade do hotel, e o extrator só aceitava `LUXO` nessa posição. Agora aceita LUXO, STANDARD e STD; outra palavra ali continua sem virar categoria.
- Pedido do usuário: sem quarto na categoria vendida (a Standard às vezes nem aparece na tela de seleção), o robô sobe um nível — Standard → Luxo → Superior — em vez de parar. Nunca desce: Standard só quando o voucher vendeu Standard. Categoria que aparece com "0 Disponível" conta como sem quarto. O upgrade vai na observação (`UPGRADE - SEM DISPONIBILIDADE EM <vendida>, ALOCADO EM <usada> (<categoria>)`). Sem Superior também, a reserva não é criada.
- Voucher que vendeu Superior (ou outra categoria acima) continua bloqueado no adaptador.
- Ao vivo, 25597312 (Executive Caxias, voucher STANDARD): a busca listou a Standard, mas a janela de apartamentos (`selectUpdateRoom`) veio vazia e o robô travou 15 s no clique do apartamento — nada gravado. Agora espera até 10 s pelo 1º `btn_selectRoom_*`; sem nenhum, fecha a janela (`#btn_cancel_selectUpdateRoom`, gravado na intervenção), refaz a busca e escolhe a próxima categoria pela regra (mesmo nível; senão Luxo, depois Superior, com o aviso de UPGRADE). Sem categoria restante, para antes de confirmar.
- A busca do HITS esconde categorias sem vaga; elas só aparecem com a caixa "listar categorias sem disponibilidade" marcada.

## 2026-12-07 — Promotor "PILOTO TESTE" em toda reserva inserida (pedido do usuário)
- Seção "Promotores" no fim da reserva: busca `#TravelsAgency` ("Procurar por Promotores de Vendas"), sugestões em `#input_travelsAgency_commission li` ("PILOTO TESTE / 0%"). Escolher a sugestão grava na hora (`PUT Reservation/<voucher>/create-commission`), sem modal nem botão salvar; o cartão fica "PILOTO TESTE · Promotor de Vendas · 0%" e continua depois de recarregar.
- Validado ao vivo na 765423 (Smart Caxias, inserida pelo robô): gravado e relido.
- Robô: etapa `promotor` no fim da correção (depois do anexo), idempotente. A conferência confere o promotor e, se faltar, põe (resultado "corrigido"). Nome em `HITS_PROMOTOR` (vazio desliga).

## 2026-12-07 — Falsa divergência de status depois de troca de apartamento
- 25587071 (voucher 765423, Smart Caxias) aparecia como "Cancelada" na conferência com a reserva ativa. Na lista do HITS o voucher tinha duas linhas: apto 0308 "Cancelada" (o antigo, depois de uma troca de apartamento) e 0322 "Confirmada". O robô lia só a primeira.
- Agora lê todas as linhas do voucher e confere a primeira não cancelada (`regras.escolher_linha_ativa`); só dá "Cancelada" se todas estiverem. Conferido ao vivo, só leitura: lê 0322 Confirmada.

## 2026-12-08 — Cancelamento pelo e-mail do portal (ao vivo, com autorização)
- E-mail do portal: assunto "Cancelamento da Reserva: <localizador> (...) - Check-in: dd/mm/aaaa"; corpo e PDF anexo trazem "Reserva: <localizador> Cancelada", hotel e período. O extrator passou a aceitar "Cancelada" além de "Confirmada" depois do número.
- 25565785 (Tri Hotel Chapecó, voucher 763438) não estava no registro do robô (inserida por outra pessoa): achada pela pesquisa de Localizador do Canal.
- O voucher tinha DUAS linhas na lista (apto 0606 "Cancelada" de troca de quarto e 0622 "Confirmada"), cada uma com o seu ⋮ de mesmo id `#btn_more_<voucher>`. O menu da linha cancelada não tem "Cancelar": o robô precisa abrir o ⋮ da linha ativa (n-ésimo).
- Janela de cancelamento (mapeada só lendo e fechada sem confirmar): `#btn_optOnlyThisApartment_cancelReservation` / `#btn_optEntireReservation_cancelReservation`; o motivo NÃO é `<select>`: abre em `#btn_dropdownReason_cancelReservation` e cada opção é `li#btn_selectReason_<n>_cancelReservation` (texto do motivo); o escolhido aparece no `label` do dropdown; `#btn_confirm_cancelReservation` confirma e `#btn_cancel_cancelReservation` fecha sem cancelar.
- Cancelado com "Toda a reserva" e motivo "CANCELOU A RESERVA"; a lista filtrada pelo voucher mostrou as duas linhas "Cancelada" em ~4 s.
- Na 1ª tentativa (menu errado) a pessoa que acompanhava apertou "Cancelar teste"; a gravação mostrou que ela editou o Gestor de Canal dessa reserva (localizador redigitado com espaço no fim).

## 2026-12-08 — Segmento e Canal de origem na conferência (pedido do usuário)
- Regra: reserva lida da pasta B2B tem Canal de origem "B2B (Canal de Origem)" e Segmento "Agência de Viagens (Segmentação de Mercado)"; "Operadoras" só quando o nome da empresa puxada pelo CNPJ traz OPERADORA.
- Quadro da Empresa da reserva: `#input_marketSegment_reservation` e `#input_sourceChannel_reservation` são div.custom-select (valor em `a.dropdown-toggle span`, opções em `li[role=presentation] a`), travadas (`ng-disabled="!isEditingReservationCompany"`) até o lápis `#btn_edit_reservationCompany`, que vira `#btn_save_reservationCompany` / `#btn_cancel_reservationCompany`. Abrir a edição e cancelar não grava nada (conferido sem nenhum PUT).
- O HITS herda o segmento do cadastro da empresa: a 765423 (ORINTER VIAGENS E TURISMO S/A) estava como Operadoras.
- Corrigido ao vivo com autorização na 765423 (Smart Caxias): Salvar fez `PUT Reservation/765423/update-company-and-commission` e `PUT .../add-bulk-routing-tags` (o HITS reenvia as marcações de lançamento do quadro), sem modal. Relido depois de recarregar: Agência de Viagens / B2B.
- Achado no mesmo dia: com a sessão salva válida, o HITS às vezes abre direto na escolha de hotel (#/login com `.card-property`) sem passar pelo SSO; o login esperava o campo de e-mail até estourar. Agora escolhe o hotel ali mesmo.
- Pedido seguinte: Segmento e Canal de origem passam a ser aplicados já na correção pós-inserção (etapa `segmento_canal`). Refeito ao vivo na 765423 com as DUAS caixas erradas pelo usuário (Operadoras / Omnibees): um único Salvar corrigiu as duas; relido depois de recarregar.

## 2026-12-08 — Reserva cancelada: parar antes de corrigir (pedido do usuário)
- Antes de abrir uma reserva para corrigir/conferir, `_buscar_voucher` filtra a lista pelo voucher com todos os status e lê as linhas; todas "Cancelada" → `ReservaCancelada` (sem abrir, sem gravar). Linha cancelada de troca de apartamento junto de uma ativa não para.
- Conferido ao vivo, só leitura: 763438 (Chapecó, cancelada pelo robô) parou; 765423 (Smart Caxias) também parou — o usuário a cancelou para o teste: as duas linhas (aptos 0308 e 0322) estão "Cancelada".

## 2026-12-08 — Hotel "E" × "&" e Segmento antes do quarto (pedidos do usuário)
- Voucher B2B escreve "TRI HOTEL E FLAT CAXIAS"; o cadastro é "Tri Hotel & Flat Caxias" e a reserva era bloqueada. `normalizar_nome_hotel` passou a tratar "&" como "e"; os 23 hotéis continuam distintos.
- Pedido: preencher Segmento e Canal de origem ANTES de selecionar o quarto. No formulário de Nova reserva (mapeado só lendo, sem gravar) os campos têm os mesmos ids da edição (`#input_marketSegment_reservation`, `#input_sourceChannel_reservation`) e ficam liberados; Segmento nasce "Particular" e o Canal de origem vazio, e a Empresa troca o segmento pelo cadastro dela. Etapa `segmento_canal` logo depois do contato/Empresa.
- Reserva do Flat Caxias ficou "incerta": o navegador fechou logo depois do clique de confirmação (TargetClosedError em wait_for_url) e a pessoa cancelou pelo painel; url final ainda #/reservations/create. Pedido: poder repetir. Agora a linha "Incerta" tem o botão "Repetir inserção" (só pelo botão, com aviso para conferir no HITS antes): com voucher retoma a correção; sem voucher cria de novo — a checagem de duplicidade pelo Localizador do Canal não acha uma reserva criada sem ele, por isso a conferência humana antes.

## 2026-12-08 — Reserva SINGLE: SGL, depois casal/twin pelo que tem mais quartos (pedido do usuário)
- Regra (B2B, 1 hóspede), dentro do nível vendido e depois em cada nível do upgrade: categoria SGL do hotel (nunca no Tri Hotel Executive Brusque) → CASAL ou TWIN, o que tiver mais quartos disponíveis (empate: casal) → CASAL+1, TRIPLO, CASAL+2. SLIM nunca, em nenhum hotel e em nenhum fluxo; PNE continua fora.
- Levantamento ao vivo dos 23 hotéis (só leitura, busca de 1 adulto, sem escolher categoria): ver `docs/HITS/categorias_hoteis.md`. Os códigos variam (CAS/TWI, CALX/TWLX, CAST/TWST, CASP/TWSP); o robô lê o tipo pelo nome do bloco.
- Arrumação: categorias SGL, CA e TW olhadas (Smart Caxias, Lajeado, Centro Chapecó) têm a opção SINGLE — abertas sem confirmar tarifa.
- Simulação da regra nos dados levantados: voucher Luxo de 1 hóspede não acha categoria em Canela (a Luxo se chama só "LUXO", sem CA/TW), Smart Santa Maria e Centro Chapecó (sem Luxo nem Superior) — já acontecia antes; o robô para antes de confirmar.- Decisões do usuário no mesmo dia: (1) a "LUXO" do Canela tem sempre 4 camas — serve para qualquer composição, o robô só escolhe a arrumação (lidas ao vivo, sem confirmar tarifa: CASAL, CASAL+1, CASAL+2, QUADRUPLO SOLTEIRO, SINGLE, TRIPLO SOLTEIRO, TWIN); (2) o Smart Santa Maria só tem Standard — voucher Luxo vai para a Standard com "CONFERIR CATEGORIA - VOUCHER LUXO, O HOTEL SÓ TEM STANDARD"; (3) o Centro Chapecó saiu da rede (só tem o cadastro): removido de `hoteis_rede.yaml`, voucher dele fica bloqueado.
- Junto: 4 hóspedes passaram a procurar CASAL+2 (antes não havia nenhuma composição para 4 e a reserva sempre parava), coerente com a arrumação CASAL+2 já usada para 4.
- Pedido seguinte: os limites de composição são só do B2B — a integração futura com o código-mãe trará canais que aceitam mais pessoas. O adaptador grava `canal: "B2B"` nos dados da reserva e `escolher_categoria` só aplica a regra SINGLE, o CASAL+2 para 4 pessoas e as exceções de hotel (Canela, Smart Santa Maria, Brusque) com `canal="B2B"`. A arrumação pela composição já era montada só pelo adaptador B2B. SLIM continua proibida em qualquer canal.

## 2026-12-08 — Arrumação sem o bebê (pedido do usuário)
- A arrumação passa a contar só quem ocupa cama, como a categoria: bebê com menos de 5 anos não entra (`regras.arrumacoes_da_reserva`, usada pelo adaptador B2B depois de montar os dados). Ex.: 2 adultos + bebê de 2 anos → CASAL, não CASAL+1.
- Achado ao conferir: o leitor do voucher B2B não extrai crianças nem idades, e nenhum dos 16 vouchers guardados em data/vouchers traz criança (formato "Hóspedes (1 ADT): (NOME)"). Na prática o desconto do bebê ainda não acontecia nem na categoria. O adaptador agora repassa `hospede.idades_criancas` para quando o leitor souber ler; falta um voucher real com criança para mapear o formato.
- Decisão do usuário no mesmo dia: criança de **até 5 anos completos** não conta como cama (antes: menos de 5). `ocupantes_de_cama` passou a usar `idade <= IDADE_SEM_CAMA`.

## 2026-12-08 — Sair da janela Anexos antes do promotor (pedido do usuário)
- Na inserção, depois de anexar o voucher a janela Anexos ficava aberta (URL `.../<voucher>/attachment`) e o passo seguinte, o promotor, falhava por não achar os campos. `_anexar_pdf_b2b_se_disponivel` agora fecha a janela ao terminar, também quando o PDF já estava anexado (nova tentativa).
- `_fechar_janela_anexos` ficou mais firme: clica em fechar; se a janela continuar, usa Esc; se a rota ficar em `/attachment`, volta para `/edit`; e acusa erro se a janela ainda estiver aberta.

## 2026-12-08 — Reserva "Realizada" na conferência (pedido do usuário)
- Status "Realizada" na lista do HITS significa que o check-in já foi processado. A conferência não acusa mais divergência: o campo Status fica correto, com o gravado "Check-in efetuado (Realizada)" (`regras.conferir_linha_lista`). Caso real: 765496 (Executive Caxias), que tinha dado divergente em status.

## 2026-12-09 — Extras autorizados na linha do pagamento (pedido do usuário)
- Alguns vouchers B2B autorizam debitar ou faturar também os extras, no campo "Despesas autorizadas". Ex.: 25609884, "FATURAR DIARIAS E EXTRAS (EXCETO BEBIDAS ALCOOLICAS)".
- O leitor guarda isso em `pagamento.despesas_extras` (`_despesas_extras` no extractor B2B).
- Modelo do usuário para reserva **faturada**: a observação abre com "FATURAR DIÁRIAS" ou "FATURAR DIÁRIAS E EXTRAS (EXCETO BEBIDAS ALCOOLICAS)" (a exceção do voucher entre parênteses) e não leva mais a linha "PAGTO ... FATURADO PARA CNPJ DA EMPRESA (B2B)". No **cartão** continua a linha PAGTO, com os extras quando houver: "PAGTO DAS DIÁRIAS E EXTRAS VIA CV (B2B)".
- Faturado com "SOMENTE DIARIAS" (com ou sem café) abre com "FATURAR DIÁRIAS", sem extras. Dos 18 vouchers em data/vouchers, só o 25609884 traz extras.

## 2026-12-09 — Conferência corrige a observação (pedido do usuário)
- Quando a observação B2B da reserva no HITS não confere, a conferência edita o cartão (lápis) e troca o bloco do robô pelo texto do modelo atual, mantendo o que vem depois da última linha do modelo (avisos, "Cartão inválido" etc.). Sem cartão do robô, grava uma Observação Recepção nova. O campo sai como "corrigido".
- A conferência relê o PDF guardado do voucher para montar a observação esperada, porque o `dados_json` guarda o texto do dia da inserção. Simulado nos 10 registros: mudam as faturadas 25587071, 25597312 e 25609884 (passam a abrir com "FATURAR DIÁRIAS...").
- A agenda só confere reservas nunca conferidas: as já conferidas só são corrigidas quando alguém pede a conferência na aba Conferência.

## 2026-12-09 — Promotor existente e reservas Realizadas (pedido do usuário)
- Já havendo promotor gravado na reserva, qualquer um, o robô não põe outro, nem na inserção nem na conferência; a conferência dá o campo como correto e mostra o nome gravado. A leitura dos promotores agora espera até 3 s pelos cartões, que carregam depois do resto da reserva.
- Reserva com a linha ativa "Realizada" (check-in já processado) não é conferida: o status é lido na lista antes de abrir a reserva (`_parar_se_cancelada` guarda `_status_ativo`), e a conferência para com `ReservaRealizada`. Fica registrada como conferida (`ok`) com o aviso, para a agenda não voltar a ela.

## 2026-12-10 — Empresa no HITS é sempre a agência (pedido do usuário)
- O CNPJ e o nome da empresa vêm sempre do bloco "Reservado por" do voucher (a agência), também em reserva faturada. Antes, no faturado, valia o bloco "Reservado para" (a empresa do hóspede).
- O CNPJ de "Reservado para" continua lido em `pagamento.empresa_cnpj`, só como registro.
- Caso do pedido: 25630670, com PROMOTIONAL TRAVEL 40434458000173 em vez de DIVCOM 03755215000534.
- A conferência não compara a empresa, então reservas já inseridas não mudam.

## 2026-12-10 — Leitura, inserção e cancelamento automáticos a cada 5 min (pedido do usuário)
- A agenda passa a ler os e-mails, inserir no HITS, cancelar e conferir a cada 5 min (conferência só das nunca conferidas). Os botões manuais continuam.
- A inserção automática pega só as reservas novas (`pendente`) e as paradas no meio (`criada`, `correcao_pendente`).
- `erro` e `incerta` ficam para o botão. Sem essa trava, uma reserva com problema voltaria ao HITS a cada 5 min, e uma incerta poderia virar duplicada.
- Uma intervenção pedida sem ninguém olhando cancela sozinha em 30 min. Nesse tempo os outros robôs esperam a vez no HITS.

## 2026-12-10 — Conferência altera a observação existente, nunca grava outra (pedido do usuário)

- Achado ao vivo (25627594, voucher 767341): a observação antiga estava numa linha só
  ("SGL LUXO R$ 229,00 - B2B (25627594) - PAGTO ... - ESTACIONAMENTO COM CUSTO."). A
  correção só reconhecia "B2B (localizador)" como linha inteira, não achou o cartão do
  robô e gravou uma Observação Recepção nova ao lado da antiga.
- Agora a marca vale também no meio da linha (a linha inteira é o bloco do robô; o que
  a equipe escreveu nas linhas seguintes fica).
- Com observação na reserva mas nenhuma com a marca, a conferência não grava nada e
  deixa a reserva como divergente. Só grava uma observação nova se a reserva não tem nenhuma.

## 2026-12-10 — Aba "Check-in já passou" na conferência (pedido do usuário)

- A tela de conferência tem duas abas: "Em aberto" e "Check-in já passou". Vai para a
  segunda a reserva com check-in (data_entrada do voucher) antes de hoje ou que o HITS
  já deu como Realizada. Contadores, filtros e seleção valem para a aba aberta.
- Cada linha mostra a data de check-in. A conferência automática não mudou.

## 2026-12-10 — Hotel sem a palavra "HOTEL" no voucher B2B

- Achado ao vivo (25634309): o PDF trouxe o bloco do hotel como "TRI SMART SANTA / MARIA"
  e a categoria "Standard" logo abaixo de "SANTA MARIA, RS". O leitor só aceitava
  blocos começando com "TRI HOTEL", e a categoria só com "hotel" nas linhas de cima;
  a reserva ficou bloqueada (hotel.nome e acomodacao.categoria ausentes).
- Agora o bloco pode começar com "TRI ", a categoria vale logo depois da linha
  "CIDADE, UF", e resolver_hotel casa o nome sem "HOTEL" se só uma unidade bater.

## 2026-12-10 — Pergunta "deseja realizar o check-in agora?" (entrada hoje, todos os hotéis)

- Achado ao vivo (25634309, Smart Santa Maria; intervenção gravada): com check-in para
  hoje, depois de confirmar o apartamento o HITS abre o sweet-alert "A data de entrada
  da reserva é hoje, deseja realizar o check-in agora?" (Não = button.cancel, Sim) e não
  vai para reservations/<voucher>/edit até alguém responder. O robô esperava 45 s e caía
  em intervenção.
- Agora _esperar_reserva_criada responde "Não" sozinho (o check-in é da recepção) e
  segue. Seletores em selectors.yaml → pergunta_check_in.

## 2026-12-10 — Anexo do voucher tenta de novo (pedido do usuário)

- Se o anexo do PDF falhar (janela não abre, envio não confirmado, erro do navegador),
  o robô fecha a janela Anexos, espera 2 s e tenta de novo, até 3 vezes
  (TENTATIVAS_ANEXO). Só depois a etapa falha como antes.
- Cada nova tentativa espera até ~4 s a lista de anexos carregar e, se o PDF já
  apareceu (envio anterior confirmado atrasado), não envia outra vez.
- Vale na inserção e na conferência (as duas usam _anexar_pdf_b2b_se_disponivel).

## 2026-12-10 — HITS travado: recarrega a página e continua (pedido do usuário)

- Toda etapa do robô (_etapa) que falha por menu que não abre, tela travada ou tempo
  esgotado recarrega a página (_recarregar_pagina: mesma URL; janela Anexos volta para a
  edição; sessão caída faz login, escolhe o hotel e volta) e repete só aquela etapa, até
  2 vezes (RECARGAS_POR_ETAPA). Depois, o comportamento de antes (painel no modo
  acompanhado, erro fora dele).
- Não recarregam: etapas que nunca se repetem (confirmar o apartamento, que grava a
  reserva; confirmar o cancelamento), erros de validação/duplicidade, navegador fechado.
- O formulário de nova reserva some ao recarregar: se travar antes de confirmar, recarrega,
  volta à lista e preenche tudo de novo, uma vez (RECOMECOS_FORMULARIO).
- A conferência recarrega antes da nova tentativa do com_retry.
- A observação espera até 3 s os cartões carregarem antes de concluir que não existe
  (depois de recarregar eles chegam por último) — evita gravar uma segunda.

## 2026-12-10 — Pausar o automático e escolher o intervalo; canceladas fora de "nunca conferidas"

- Tela de Inserção: botão "Pausar automático" (leitura dos e-mails + inserção no HITS) com
  uma seta ao lado para escolher o intervalo (5, 10, 15, 30 min ou 1 h). Pausado, o botão
  vira "Retomar automático" (intervalo de antes) e a seta "Retomar a cada…". A primeira
  rodada sai no próximo giro (até 30 s). O que já está rodando termina normalmente.
- A escolha fica em data/agenda.json (vale depois de reiniciar o servidor; o .env só dá
  o intervalo inicial) e vai para o Log ("Automático pausado/retomado"). Rotas
  POST /api/agenda/pausar e /api/agenda/retomar. Cancelamento e conferência seguem no .env.
- Conferência: reserva cancelada sem conferência aparece como "Cancelada" e não conta
  em "Nunca conferidas" (a conferência automática já não as pegava).

## 2026-12-11 — Faturado sem CNPJ da empresa não bloqueia mais

- Achado ao vivo (25642997, Multicidades → Executive Caxias): voucher FATURADO com a linha
  "Empresa: ATENDIMENTO - MULTICIDADES MATRIZ" sem CNPJ ficou bloqueado por
  "Campo ausente no voucher: pagamento.empresa_cnpj".
- Desde 2026-12-10 a empresa e o CNPJ do HITS são sempre os da agência; o CNPJ do bloco
  Empresa só fica registrado. A validação não exige mais esse CNPJ (formato inválido,
  quando ele vem, continua indo para conferência).

## 2026-12-15 — Crédito trazido para cá

- Módulo Crédito implementado neste projeto a partir da descrição do módulo de origem
  (docs/credito.md): `automacao_credito/` (regras e coleta) e `web/credito.py` (tela,
  marcas, anotações). Aba Crédito e Crédito › Cobranças; acesso por pessoa em Equipe.
- Leitura pela API interna do HITS (`ApiHits.reservas_por_checkin` e o novo
  `resumo_credito`). Escrita pela tela, com os métodos que já tinham vindo do Crédito
  (`anotar_observacao_reserva` / `remover_linha_observacao_reserva`).
- Testado só com HITS falso (testes e navegador headless). Não rodou contra o HITS de
  verdade. Falta confirmar ao vivo: campo de faturada (hoje pela observação), nome da
  empresa na lista e reserva com vários quartos.

## 2026-12-15 — Menos requisições ao HITS

- Pedido do usuário: o mínimo de requisições, para não pesar e não parecer invasão ao
  provedor. API com intervalo mínimo de 1 s entre chamadas (HITS_API_INTERVALO_MS) e no
  máximo um novo login por sessão (antes, um 401/403 repetido entrava em laço de logins).
- Crédito: detalhe da reserva guardado em credito_detalhes (lido de novo só se virar
  parcial ou tiver mais de 7 dias), hotel com falha tentado só mais uma vez, depois de
  1 min, e coleta da rede inteira no máximo a cada 15 min.
- Inserção parada no meio e conferência com erro só voltam no automático depois de 1 h
  (antes, a cada 5 min). Pelo botão, na hora.

## 2026-12-15 — Crédito só pelo botão; recepção, balcão e walk-in fora

- A coleta do Crédito não roda mais sozinha às 6h: só quando alguém clica em "Coletar agora"
  (padrão: 3 dias de check-in). AUTOMACAO_CREDITO_HORA religa a coleta diária.
- Ficam fora as reservas com RECEPÇÃO, BALCÃO, WALK-IN ou CENTRAL DE RESERVAS no canal
  (SalesChannelName) ou na empresa, sem acento nem pontuação ("Walk In" = "WALK-IN").

## 2026-12-15 — Crédito: sem anotação no HITS e relatório mensal

- As marcas "Já cobrei" e "Cartão inválido" não vão mais para a Observação Recepção
  (menos requisições). Ficam só no sistema; CREDITO_ANOTAR_HITS=true religa.
- Relatório mensal entregue todo dia 10 (mês anterior, por check-in), feito só com o que
  as coletas já viram: nenhuma requisição a mais ao HITS.

## 2026-12-15 — Crédito: só os canais do crédito

- Entram só Booking, Expedia, Decolar, EZ Link, Canal TMC, Kombie, HRS e o motor de reservas.
  No HITS, o motor vem com canal "MOTOR DE RESERVAS" e o nome do hotel na empresa ("TRI HOTEL
  CANELA", "TRI HOTEL E FLAT CAXIAS"); no mesmo canal também aparecem "WHATSAPP CENTRAL" e
  "TRANSFÊRENCIA ENTRE UNIDADES", que ficam de fora. Na coleta de 15/12: 387 de 716 reservas.

## 2026-12-15 — Lista de hotéis que não vem com a sessão salva

- Coleta do Crédito das 12:11 parou em "HITS abriu, mas não consegui ler a lista de hotéis da conta
  de rede". Às 10:43 (login completo) funcionou. Com a sessão salva ainda válida, o HITS abre direto
  em #/home e não chama GetUserProperties, que só vem na escolha de hotel (#/login).
- ApiHits agora abre #/login uma vez quando a lista não vem em 15 s; guarda a lista em
  storage_state_rede_hoteis.json e a usa se ela não vier de jeito nenhum. A mensagem de erro diz o que
  faltou (acesso ou lista) e em que tela parou.
- O Crédito tenta entrar de novo uma vez, 1 min depois; coleta que não entrou no HITS não conta na
  trava de 15 min. A confirmar na próxima coleta ao vivo.
- Coleta seguinte (13:4x) falhou de novo, já em #/login: ir de #/home para #/login só troca a âncora,
  a página não recarrega e o HITS mostra os cartões de hotel sem pedir a lista ao servidor. A sessão
  salva (localStorage) não tem a lista. Agora: recarrega a página em #/login; se ainda não vier,
  procura a lista no sessionStorage/localStorage da aba; e, se falhar, o log registra as chamadas de API
  que o HITS fez (para saber o nome da chamada certa).
- Diagnóstico ao vivo (14:00, só leitura): ao recarregar #/login o HITS chama User/GetAuth e
  User/GetUserBrands/<usuário>/ — NÃO chama mais GetUserProperties. GetUserBrands devolve as marcas,
  cada uma com "Properties" (IdProperty, Name, City...): 24 hotéis. ApiHits lê as duas respostas.
  Entrada real conferida: 31 s, 24 hotéis, os 22 do Crédito com id.
- Coleta das 14:04 (id 6) deu 0 reservas: a API (versão 2026.9.365) passou a responder em INGLÊS
  ("None"/"Full"/"Partially", "Confirmed", "YES") nas chamadas diretas, que não mandavam
  Accept-Language. As regras leem português e descartaram tudo como crédito ilegível; o acompanhamento
  marcou as 598 reservas como "saiu da lista" (desfeito no banco, com backup em data/backup/).
  Com `accept-language: pt-BR` volta em português (conferido ao vivo). ApiHits manda sempre; as regras
  aceitam também o inglês; e o hotel cuja maioria vem com crédito ilegível vira falha, sem trocar dados.
