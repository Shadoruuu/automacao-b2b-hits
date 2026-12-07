# Interface e seletores

## Procedência
Os seletores abaixo estão em `integrations/hits/config/selectors.yaml` (antes `mapeamento-hits-insercao/config/`), cujo cabeçalho afirma mapeamento ao vivo em julho de 2026 em TRI HOTEL CANELA e TRI HOTEL SMART CAXIAS. Seletor real na origem ainda não equivale a seletor validado neste projeto. Reconfirmar após alterações no HITS, tenant, permissões ou layout.

## Seletores de navegação e inserção

| Tela/controle | Seletor ou texto | Uso relatado |
|---|---|---|
| Login | `#Email`, `#Password`, `button[type='submit']:has-text('Login')` | Login SSO; URL fica em `SISTEMA_URL` |
| Pós-login/menu | `role=link[name='menu']` | Indicador após login e abertura de menu |
| Navegação | textos exatos “Reserva” → “Reservas” | DOM duplica textos em layouts; usar item visível |
| Nova reserva | `#btn_new_reservation` | Abre formulário |
| Contato | `#reservationContactName`, `#notAutoreservationFirstContact`, `#notAutoreservationCellPhone` | Nome, email e celular |
| Empresa | `#Company` | Buscar e selecionar sugestão; configuração de sugestão Coobrastur é específica à origem |
| Busca de quarto | `#input_checkIn_roomSearch`, `#Nights`, `#rQtdRooms`, `#rPaxQty`, `#rChd`, `#rChdAge{n}`, `#reservationDatesSearch` | Datas/noites, ocupação e busca |
| Resultado de tarifa | `.reservation-detail-room-type-main-style-2`, `button[id^='btn_selectRatePlan_']:visible` | Bloco e confirmação da categoria/tarifa retornada |
| Apartamento | `button#btn_selectRoom_{apto}`, `button[id^='btn_selectRoom_']`, `#btn_save_selectUpdateRoom` | Seleção e confirmação de quarto |
| Diária | `button[id^='btn_editDailyRate_card_']`, `#input_dailyRateValue_{indice}`, `#btn_confirm_editDailyRate` | Corrigir diárias após criação |
| Pagamento | `#btn_cancel_payment` | Fechar janela ligada a abrir conta/check-in; não preencher |
| Duplicidade | texto “Mais” → “Localizador do canal”; campo de busca da listagem | Consultar localizador do canal antes de criar |
| Buscar reserva | filtro “Voucher”, `input[placeholder='Pesquisar por...']`, `#btn_edit_{voucher}` | Localizar e abrir pelo voucher |
| Observação | `#btn_addNote_reservation`, `#modalNotesNoteType`, `#modalNotesNote`, `button[ng-click='cardNoteConfirm(note)']` | Criar observação |
| Contato já criado | `#btn_edit_reservationContact`, `#btn_save_reservationContact`, `#abandonContact` | Editar contato ou descartar |
| Gestor de canal | `#ChannelLocator`, `#SalesChannel`, `#btn_edit_channelManager`, `#btn_save_channelManager` | Localizador e canal de vendas |
| Anexos da reserva | `#btn_attachments_reservation`, `#input_file_attachment`, `#btn_send_attachment` | Abre Anexos, seleciona o arquivo e confirma pelo botão Anexar; sucesso indicado pelo aviso “Salvo com sucesso” e pela linha do arquivo |

## Novas ações pós-inserção (referência)

- A correção procura uma linha de taxa/tarifa com rótulo exato de estacionamento e só a remove se o controle de exclusão e o diálogo confirmarem o item. Texto em observações, como “ESTACIONAMENTO COM CUSTO”, não é removido.
- Quando a origem de auditoria é `ANEXO_PDF_OUTLOOK`, `ARQUIVO_PDF_LOCAL` ou, desde 2026-12-07, `LINK_HTTP` com formato PDF (o voucher baixado do portal), o processador B2B guarda o caminho do PDF arquivado. A inserção tenta anexar esses bytes à reserva como `B2B_<localizador>_voucher.pdf` e confere o nome na lista do HITS. A conferência sempre verifica esse anexo: ausente sem PDF para reanexar é divergência. Erros deixam a reserva criada como sucesso parcial; não devem provocar nova criação.
- O fluxo de upload foi observado: a janela de anexos lista Nome do arquivo/URL, recebe PDF por `#input_file_attachment` e salva por `#btn_send_attachment`. A implementação falha com erro claro sem o aviso “Salvo com sucesso” e o nome do arquivo na lista.

## Robustez citada na implementação de origem
- Textos “Reserva”, “Reservas” e opções de filtros existem também em cópias ocultas; a referência exige exatidão e visibilidade, não `.first` genérico.
- Algumas telas usam grid virtualizado, sem `<tr>` convencional.
- Esperar condição e conferir voucher/cabeçalho em vez de confiar apenas na URL.
- A origem captura screenshot nas falhas; qualquer artefato deve ser protegido e sanitizado por poder conter PII.

## Limite
Não adaptar automaticamente nenhum seletor ou estratégia ao código deste projeto sem inspeção atual. Os IDs citados são evidência histórica/contextual, não garantia de estabilidade.
