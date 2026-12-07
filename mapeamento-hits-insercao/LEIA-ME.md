# Mapeamento do HITS PMS — inserção de reservas

Material do projeto **Central de Automações (Tri Hotéis)**, separado em 30/11/2026 para referência.
Tudo aqui foi mapeado **ao vivo** no HITS PMS (appsistemas / apphotel.one) entre julho e novembro de 2026.
São IDs e caminhos reais, não exemplos.

> **Sem credenciais.** A pasta não leva senhas, `.env`, sessões salvas (`storage_state*.json`)
> nem dados de hóspedes. O login e o endereço completo do portal ficam em variáveis de ambiente (ver abaixo).

> **Atualização 2026-12-03:** o código e os YAMLs desta pasta foram **movidos para
> `integrations/hits/`** e passaram a rodar neste projeto (sem `nucleo.*`). Aqui ficou só
> `codigo/main.py`, como referência da orquestração Coobrastur. A tabela abaixo descreve o
> material como chegou; os caminhos atuais são:
>
> | Antes | Agora |
> |---|---|
> | `config/selectors.yaml`, `campos.yaml`, `hoteis_rede.yaml` | `integrations/hits/config/` |
> | `codigo/sistema_reservas.py` | `integrations/hits/sistema_reservas.py` (regras puras em `regras.py`) |
> | `codigo/hits_api.py` | `integrations/hits/api.py` |
> | `codigo/reserva.py` | `integrations/hits/reserva.py` |
> | `codigo/apoio/*` | `integrations/hits/erros.py`, `retry.py`, `popups.py` |
>
> Configuração: o `.env` deste projeto usa `HITS_BASE_URL`, `HITS_USERNAME`, `HITS_PASSWORD`
> (os nomes `SISTEMA_*` abaixo continuam aceitos). Ver `docs/HITS/robo_hits.md`.

## O que tem na pasta (como recebido em 30/11/2026)

| Arquivo | O que é |
|---|---|
| `config/selectors.yaml` | **Todos os seletores de tela da inserção**: login, navegação, formulário de nova reserva, busca de apartamento, categoria, modais, observações, contato, gestor de canal e anexos. Cada bloco tem comentários com o que foi descoberto ao vivo. |
| `config/hoteis_rede.yaml` | Nomes das unidades **exatamente como aparecem na tela "Select brand"** do HITS (usados para trocar de hotel). |
| `config/campos.yaml` | Campos da reserva que o robô espera receber (obrigatórios e opcionais). |
| `codigo/sistema_reservas.py` | O robô (Playwright, Python) que cria, corrige e anota reservas na tela do HITS. É o arquivo principal. |
| `codigo/hits_api.py` | Leitura pela **API interna do HITS** (sem abrir tela): reserva por voucher ou localizador, lista por check-in, mapa de quartos e cadastro do hotel. |
| `codigo/main.py` | Orquestração: valida os campos, evita duplicidade, chama o robô, confere o que ficou gravado e corrige. |
| `codigo/reserva.py` | Modelo `Reserva` (dicionário de dados + validação). |
| `codigo/apoio/` | Exceções (`ErroTemporario`, `ErroValidacao`, `ErroSistema`, `ErroDuplicado`), retry e fechamento de pop-ups. |

O código importa módulos do nosso projeto (`nucleo.config.settings`, `nucleo.utils.logger`, `nucleo.database...`).
Ele é **referência**: para rodar em outro projeto, troque esses imports pelos equivalentes daí.
O que interessa reaproveitar são os seletores, a ordem dos passos e os cuidados abaixo.

## Variáveis de configuração usadas

Os nomes abaixo vêm do nosso `settings.py`. Os valores ficam no `.env` e **não vão nesta pasta**.

- `SISTEMA_URL`: link de login do portal SSO (domínio `susceptor.apphotel.one`). Peça o link completo à parte.
- `SISTEMA_USUARIO` / `SISTEMA_SENHA`: conta de **um hotel só**.
- `REDE_SISTEMA_USUARIO` / `REDE_SISTEMA_SENHA`: conta de **rede**, que enxerga todos os hotéis e cai na tela "Select brand".
- `SISTEMA_MULTI_PROPRIEDADE=true`: avisa o robô que a conta é de rede e que precisa trocar de unidade antes de cada reserva.
- `FORMATO_DATA_SISTEMA=%d/%m/%Y` e `TIMEOUT_PADRAO_MS=15000`.
- `STORAGE_STATE_PATH` / `STORAGE_STATE_REDE_PATH`: onde a sessão logada é salva, para não refazer o login a cada reserva.

## Fluxo de criação de uma reserva (`SistemaReservas.criar_reserva`)

1. **Login** (`login.*`). O portal SSO é uma landing page com vários botões `submit`. O botão certo é
   `button[type='submit']:has-text('Login')`. O login confirmou quando aparece o ícone de menu (`role=link[name='menu']`).
2. **Conta de rede → "Select brand"**: clicar no cartão do hotel (`trocar_unidade`). Compare o nome **sem acento**:
   o HITS muda a acentuação dos títulos sem aviso.
3. **Lista de reservas**: menu → "Reserva" → "Reservas". O DOM tem **cópias ocultas** dos textos (layout mobile e desktop).
   Clique sempre no elemento **visível** com texto exato (`_clicar_texto_visivel`), nunca num `.first` ingênuo.
4. **Antes de criar, confira duplicidade** pelo *Localizador do canal* (`busca_localizador_canal.*`: filtro "Mais" →
   "Localizador do canal"). Se já existe, não cria.
5. **Nova reserva**: `#btn_new_reservation`.
6. **Contato** (`contato.*`): o nome vai em `#reservationContactName`. O HITS **exige pelo menos um** e-mail ou celular.
   Depois, a **Empresa** (`#Company`), quando vier informada na reserva: digitar o nome lido e escolher a sugestão mais próxima dentro de `li.auto-complete-item`, abaixo do campo. A busca não usa texto global da página, para não clicar no seletor de hotel do cabeçalho. Só digitar não preenche CNPJ e segmento; sem empresa informada, manter a opção padrão do HITS.
7. **Busca de apartamento** (`busca_apartamento.*`): check-in, noites (o check-out é recalculado sozinho), quartos,
   adultos e crianças. Ao mudar `#rChd`, o HITS abre um campo de idade por criança, `#rChdAge{n}`.
8. **Categoria** (`resultado_categoria.*`): cada bloco é uma categoria com tarifa. A escolha usa os blocos que a própria
   busca devolveu. Confirmar no `btn_selectRatePlan_*` visível.
9. **Apartamento** (`modal_apartamento.*`): um específico (`btn_selectRoom_{apto}`) ou o primeiro livre, depois
   `#btn_save_selectUpdateRoom`.
10. **Diária** (`modal_atualizacao_diaria.*`): para gravar o valor certo, reabrir pelo `btn_editDailyRate_card_*`,
    preencher `#input_dailyRateValue_{indice}` e confirmar.
11. **Modal de pagamento**: às vezes aparece sozinho; fechar em `#btn_cancel_payment`.
12. **Voucher**: ler o número gerado (`_extrair_voucher`).
13. **Observação** (`observacoes.*`): `#btn_addNote_reservation` → tipo "Observação Recepção" → texto → confirmar.
14. **Gestor de canal** (`gestor_canal.*`): gravar o localizador do canal (`#ChannelLocator`) pelo lápis `#btn_edit_channelManager`.

Em qualquer falha, o robô tira uma foto da tela (`capturar_tela`) e lança `ErroTemporario` (vale tentar de novo),
`ErroValidacao` (dados ruins, não vale) ou `ErroSistema`.

## Outras operações mapeadas (mesmo arquivo)

- **Abrir uma reserva existente** (`_buscar_voucher` + `_abrir_reserva_conferida`): filtro "Voucher" na lista.
  A URL vira `.../reservations/<voucher>/edit` **com atraso**: espere até 15 s e confira o voucher no cabeçalho.
- **Acrescentar uma linha na observação** sem apagar o texto (`anotar_observacao_reserva`) e **tirar a linha**
  (`remover_linha_observacao_reserva`): use os cartões `.accordeon-notes`. O lápis abre o mesmo modal já preenchido.
- **Editar o contato de reserva já criada** (`editar_contato_reserva`): lápis `#btn_edit_reservationContact` libera
  e-mail, celular e telefone (o nome continua travado). Gravar em `#btn_save_reservationContact` ou descartar em `#abandonContact`.
- **Corrigir o valor depois de criada** (`corrigir_reserva` / `alterar_reserva`). Datas e número de hóspedes **não** têm
  fluxo de edição confirmado depois de criada.
- **Taxa de estacionamento**: a correção procura somente uma linha de taxa/tarifa com rótulo exato de estacionamento.
  Não remove texto da Observação. Se houver mais de uma linha, faltar um controle de exclusão reconhecível ou o diálogo
  não identificar estacionamento, interrompe para conferência em vez de apagar outro item.
- **Anexo B2B**: se `reserva.dados['auditoria']['documento']` indicar `origem='ANEXO_PDF_OUTLOOK'` (ou, desde 2026-12-07, `LINK_HTTP` com formato PDF), usa o PDF arquivado
  em `data/vouchers/` pelo processador B2B e o controle `#btn_attachments_reservation`. Confirma a presença do nome do
  arquivo na lista de anexos; se o controle de upload da versão do HITS não for reconhecido, sinaliza correção parcial.

## API interna do HITS (`hits_api.py`, leitura)

O app do HITS chama `<endereço>/api/...` com os cabeçalhos `authorization` + `x-api-*`.
A gente faz login uma vez com o navegador, **copia esses cabeçalhos** de uma chamada real e troca só o
`x-api-property-code` pelo código do hotel consultado. Depois chama direto por HTTP.

| Chamada | Devolve |
|---|---|
| `GET api/Reservation/<voucher>` | Reserva completa: hóspedes, contato (`ContactMail`, `ContactCellPhone`, `ContactPhone`), empresa, créditos e observações (`NoteTypes`). **Com o código de outro hotel volta quase vazia.** |
| `GET api/Reservation?Status[]=1..4&IdReservation=<voucher>` | Resumo: check-in, check-out, status, valor, hóspede principal. |
| `GET api/Reservation?Status[]=1..4&IdReservationChannelManager=<localizador>` | Busca pelo localizador do canal. Serve para conferir duplicidade sem abrir a tela. |
| `GET api/Reservation?Status[]=1..4&CheckInStartDate=&CheckInEndDate=` | Lista por período de check-in. **Máximo de 150 por consulta, sem paginação**: dividir o período ao meio até caber. |
| `GET api/Timeline/GetRoomOccupancyTimelineMap?StartDate=&EndDate=` | Mapa de quartos (até cerca de 31 dias por chamada). |
| `GET api/Property/<id>` | Cadastro do hotel (razão social, CNPJ, contatos, endereço). |

Na lista, os campos úteis são `SalesChannelName` (canal), `CreditStateDesc` (crédito Nenhum/Parcial/Total),
`Status` (1 = Confirmada), `IsGroup` (vem como **texto** "SIM"/"NÃO") e `IdReservationChannelManager` (localizador).

## Regras de negócio que são **nossas**, não do HITS

`sistema_reservas.py` também tem regras da Tri Hotéis. Avalie antes de copiar:

- **Categoria**: Standard primeiro, depois Luxo básica. Nunca Superior, Suíte, PNE etc. enquanto houver outra.
  Sem nenhuma que sirva, usa qualquer uma e marca "CONFERIR CATEGORIA".
- **Casal nunca vai em twin.**
- Criança com menos de 5 anos entra com a idade, mas não conta como cama.
- Texto padrão da observação (ex.: "CASAL STD R$ …").
