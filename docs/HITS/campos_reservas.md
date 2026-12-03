# Campos e regras de reservas

## Convenção
Os nomes/rótulos de entrada abaixo vêm de `integrations/hits/config/campos.yaml` (antes `mapeamento-hits-insercao/config/`) (dados extraídos do e-mail). Controles HITS vêm de `config/selectors.yaml`. Os registros são **OBSERVADOS segundo o mapeamento de origem**; obrigatoriedade e regra de negócio no sistema devem ser confirmadas para este projeto. “Obrigatório no parser” não significa necessariamente “campo obrigatório no HITS”.

## Dados de origem (parser de e-mail)

| Campo normalizado | Obrigatório na configuração de origem | Padrões de rótulo observados | Estado/nota |
|---|---:|---|---|
| `numero_reserva` | Não | Número da reserva, Reserva nº/#, Localizador | Usado como localizador de canal/deduplicação quando disponível |
| `nome_hospede` | Sim | Nome do hóspede, Hóspede, Nome | Obrigatório no parser da referência |
| `email_hospede` | Não | E-mail do hóspede, E-mail | Contato HITS aceita e-mail ou celular segundo a fonte |
| `celular_hospede` | Não | Telefone do hóspede, Celular, Telefone | Idem |
| `hotel` | Sim | Hotel, Unidade; para Coobrastur pode vir no título | Resolver sem ambiguidade para hotel HITS |
| `data_entrada` | Sim | Data de entrada, Check-in, Entrada | Parser aceita formatos numéricos e data por extenso |
| `data_saida` | Sim | Data de saída, Check-out, Saída | Check-out na busca HITS é recalculado a partir de check-in/noites |
| `qtd_hospedes` | Sim | Quantidade/Nº de hóspedes, Hóspedes; Coobrastur usa adultos | Crianças podem ser separadas; não assumir que total = adultos |
| `tipo_quarto` | Sim | Tipo de quarto, Acomodação, Quarto | Entrada de negócio; mapeamento direto para campo HITS não confirmado |
| `valor` | Sim na configuração padrão | Valor, Valor total, Total | Exceção de fluxo Coobrastur documentada permite processar sem valor, com valor posterior/manual |
| `agencia` | Não | Agência, Canal | Mapeamento direto não confirmado |
| `forma_pagamento` | Não | Forma de pagamento, Pagamento | Não operar pagamento automaticamente |
| `observacoes` | Não | Observação(s), Obs. | Na origem, observação final pode ser texto padronizado, não texto bruto |

## Controles da tela HITS segundo os seletores de origem

| Grupo | Rótulo/descrição | Seletor documentado | Observação | Estado |
|---|---|---|---|---|
| Contato | Nome | `#reservationContactName` | A fonte diz que HITS exige nome e ao menos e-mail ou celular | OBSERVADO na origem |
| Contato | E-mail | `#notAutoreservationFirstContact` | Campo do contato da reserva | OBSERVADO na origem |
| Contato | Celular | `#notAutoreservationCellPhone` | Campo do contato da reserva | OBSERVADO na origem |
| Empresa | Empresa e sugestão | `#Company` | Quando informada, escolher a sugestão mais próxima dentro do autocomplete abaixo do campo; sem empresa lida, manter o padrão do HITS | OBSERVADO no autocomplete (`li.auto-complete-item`); não usar correspondência global de texto |
| Busca de acomodação | Check-in | `#input_checkIn_roomSearch` | Data de entrada | OBSERVADO na origem |
| Busca de acomodação | Noites | `#Nights` | Check-out recalculado automaticamente | OBSERVADO na origem |
| Busca de acomodação | Quartos | `#rQtdRooms` | Quantidade de quartos | OBSERVADO na origem |
| Busca de acomodação | Adultos | `#rPaxQty` | Ocupação adulta | OBSERVADO na origem |
| Busca de acomodação | Crianças e idades | `#rChd`, `#rChdAge{n}` | Idade individual aparece ao informar crianças; mapeado em novembro de 2026 | OBSERVADO na origem |
| Busca | Pesquisar | `#reservationDatesSearch` | Devolve categorias/tarifas conforme disponibilidade | OBSERVADO na origem |
| Tarifa/categoria | Bloco de resultado e confirmação | `.reservation-detail-room-type-main-style-2`, `button[id^='btn_selectRatePlan_']:visible` | Selecionar resultado da própria busca; não inventar categoria | OBSERVADO na origem |
| Apartamento | Selecionar e confirmar | `button#btn_selectRoom_{apto}`, `#btn_save_selectUpdateRoom` | Pode escolher quarto específico ou primeiro disponível | OBSERVADO na origem |
| Diária | Valor por noite | `#input_dailyRateValue_{indice}`, `#btn_confirm_editDailyRate` | Correção posterior, pois origem relata reserva criada com 0,00 em ensaios | OBSERVADO na origem; reconfirmação prioritária |
| Observação | Tipo e texto | `#modalNotesNoteType`, `#modalNotesNote` | Tipo observado: “Observação Recepção” | OBSERVADO na origem |
| Gestor de canal | Localizador | `#ChannelLocator` | Guardado após criação na referência | OBSERVADO na origem |

## Regras não confirmadas neste projeto
Tarifa, impostos, distribuição do total entre noites, moeda, pagamentos, capacidade/camas, idades e política de crianças precisam de confirmação própria. Não assumir que campo opcional do parser seja dispensável operacionalmente nem que todo dado de voucher tenha destino no formulário.
