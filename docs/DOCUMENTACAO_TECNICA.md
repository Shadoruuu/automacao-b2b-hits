# Automação B2B: documentação técnica

Retrato do projeto *automacao-b2b* (Tri Hotéis) em 08/12/2026, na branch `robo-hits-insercao-b2b`. Este documento serve de base para migrar o código para um sistema maior.

A aplicação lê os vouchers de reservas B2B que chegam por e-mail no Outlook, cria cada reserva no HITS PMS com um robô de navegador (Playwright), confere o que ficou gravado e cancela no HITS as reservas que o portal avisa por e-mail que foram canceladas. Tudo é operado por uma interface web interna (FastAPI) com login, onde há três robôs independentes: inserção e conferência, só conferência, e cancelamento.

**Índice**
1. [Visão geral e arquitetura](#1-visão-geral-e-arquitetura)
2. [Mapa dos módulos](#2-mapa-dos-módulos)
3. [Fluxos de ponta a ponta](#3-fluxos-de-ponta-a-ponta)
4. [Modelos de dados e contratos](#4-modelos-de-dados-e-contratos)
5. [Regras de negócio](#5-regras-de-negócio)
6. [Robô do HITS (Playwright)](#6-robô-do-hits-playwright)
7. [Interface web: API e tela](#7-interface-web-api-e-tela)
8. [Bancos e arquivos em disco](#8-bancos-e-arquivos-em-disco)
9. [Configuração](#9-configuração)
10. [Segurança e privacidade](#10-segurança-e-privacidade)
11. [Operação, testes e diagnóstico](#11-operação-testes-e-diagnóstico)
12. [Limitações conhecidas e pendências](#12-limitações-conhecidas-e-pendências)
13. [Guia de migração](#13-guia-de-migração)

---

## 1. Visão geral e arquitetura

### Pilha

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.10 ou mais novo (a máquina atual roda 3.15) |
| Web | FastAPI + uvicorn, HTML/CSS/JS puro (sem framework) em `web/static/` |
| Robô | Playwright síncrono (Chromium), seletores em YAML |
| E-mail | Outlook Classic via COM (`pywin32`): **só funciona em Windows com o Outlook aberto** |
| PDF | `pypdf` |
| HTTP (portal do voucher) | `requests`, sem cookies nem sessão |
| Persistência | Dois SQLite: `automacao.db` (web) e `data/registro_hits.sqlite` (robô) |
| Testes | pytest (301 testes, todos com HITS e Outlook falsos), pyflakes, httpx |

### Diagrama

```
                    ┌──────────────────────── web/ (FastAPI) ────────────────────────┐
 navegador  ──HTTP──▶ app.py: login, /api/coleta, /api/conferencia, /api/log          │
 (operador)         │    │                                                            │
                    │    ▼                                                            │
                    │ robo.py: ROBOS = leitura + inserção + conferência + cancelamento│
                    │   cada um: 1 thread, estado e botão de parar próprios;          │
                    │   no HITS se revezam (_vez_no_hits); tela consulta a cada 1,5 s │
                    │ agenda.py: giro de 30 s → coleta, inserção, cancelamento e      │
                    │            conferência a cada 5 min                             │
                    │ banco.py: automacao.db (users, sessions, fila, conferencias,    │
                    │           log_operacoes)                                        │
                    └────┬──────────────────────────┬──────────────────────────────────┘
                         │                          │
        integrations/outlook + vouchers   integrations/hits
        ┌────────────────────────────┐    ┌──────────────────────────────────────────┐
        │ outlook_classic (COM)      │    │ adaptador_b2b: voucher → Reserva + bloqueios│
        │ selecao: link ou PDF único │───▶│ insercao_b2b.inserir: orquestra            │
        │ b2b_reservas.processor     │    │ sistema_reservas: Playwright no HITS       │
        │   → extractor → validation │    │ regras: funções puras (categoria, valor…)  │
        └────────────────────────────┘    │ registro: data/registro_hits.sqlite        │
                                          │ intervencao, popups, retry, erros, config  │
                                          └──────────────────────────────────────────┘
```

### Princípios de projeto (valem para a migração)

- **Na dúvida, bloqueia.** Qualquer dúvida no voucher vira bloqueio para revisão humana. O robô nunca grava um palpite no HITS.
- **Nunca recria.** O voucher do HITS é gravado no registro local assim que a reserva existe. Uma nova execução do mesmo localizador só retoma a correção ou a conferência.
- **Resultado incerto não se repete.** Depois do clique que confirma a criação, uma falha vira status `incerta`, e só uma pessoa decide o que fazer.
- **Ler é automático, gravar é sob comando.** A coleta e a conferência rodam sozinhas. A inserção no HITS só acontece quando alguém aperta o botão.
- **Robôs independentes, um navegador por vez.** Cada robô roda na sua própria thread (Outlook COM e Playwright síncrono precisam ficar na thread em que foram abertos), com estado e fila próprios. Como todos usam a mesma conta do HITS, eles se revezam no navegador: duas sessões simultâneas nunca foram testadas. `AUTOMACAO_ROBOS_EM_PARALELO=true` desliga o revezamento.
- **Cancelar só com certeza.** O robô só cancela quando acha uma única reserva ativa com o localizador do e-mail, no mesmo hotel, com o mesmo check-in e status Confirmada.

---

## 2. Mapa dos módulos

Situação: **núcleo** = usado em produção; **apoio** = usado só pela linha de comando ou pelos testes; **sem uso** = não é importado por nada (pode ficar de fora da migração).

### `web/`: interface e orquestração

| Arquivo | Situação | Responsabilidade |
|---|---|---|
| `app.py` | núcleo | App FastAPI: autenticação (PBKDF2 + cookie de sessão), endpoints, tarefas de fundo (limpeza diária, agenda) |
| `robo.py` | núcleo | Classe `Robo` e `ROBOS` (leitura, inserção, conferência, cancelamento): disparo, execução, estado de progresso e parada de cada robô; revezamento no HITS; gravação em `fila`, `conferencias` e `log_operacoes` |
| `agenda.py` | núcleo | Trabalhos automáticos (coleta, inserção, cancelamento e conferência) com intervalos do `.env`; coleta do Crédito uma vez por dia |
| `credito.py` | núcleo | Crédito: coleta da rede, marcas "Já cobrei"/"Cartão inválido", anotações na Observação Recepção e relatório de cobranças (seção 3.6) |
| `credito_relatorio.py` | núcleo | Crédito: acompanhamento das reservas identificadas, extrator de relatório por período (Excel com gráficos) e o mensal, entregue no dia 10 (seção 3.6) |
| `banco.py` | núcleo | Conexão SQLite, criação e migração do esquema, `registrar_log` |
| `static/index.html`, `app.js`, `style.css`, `base.css` | núcleo | Tela: faixa dos três robôs; abas Inserção, Conferência, Cancelamento, Log e Equipe; visual da TRI Central de Automações |

### `integrations/outlook/`: leitura dos e-mails

| Arquivo | Situação | Responsabilidade |
|---|---|---|
| `outlook_classic.py` | núcleo | `OutlookClassicReader`: abre a caixa e a pasta via COM, lista os não lidos (até 20), lê os anexos PDF (até 15 MB) e marca como lido |
| `selecao.py` | núcleo | Escolhe a fonte do voucher num e-mail: **exatamente um** link do portal aprovado ou, sem link, **exatamente um** PDF anexado |
| `link_extractor.py` | núcleo | Extrai links do texto e do HTML, sem acessá-los |
| `message.py` | núcleo | Dataclasses `MensagemEmail` e `AnexoPDF` |
| `privacy.py` | núcleo | Mascara nomes, e-mails e assuntos antes de mostrar na tela ou no log |
| `config.py` | núcleo | `OutlookConfig.from_env()` |
| `main.py` | apoio | Linha de comando de leitura (`--listar-emails`, `--extrair-voucher`, `--extrair-nao-lido`) |
| `email_filter.py` | sem uso | Filtro por remetente (não está ligado) |

### `integrations/vouchers/`: extração do voucher

| Arquivo | Situação | Responsabilidade |
|---|---|---|
| `b2b_reservas/processor.py` | núcleo | `processar` (link), `processar_anexo_pdf`, `processar_pdf_local`; completa as datas pelo assunto do e-mail |
| `b2b_reservas/extractor.py` | núcleo | Lê o texto do voucher B2B Reservas por rótulos e monta o dict do voucher, incluindo `hits.observacao_hits` |
| `b2b_reservas/report.py` | apoio | Relatório da linha de comando |
| `voucher_access.py` | núcleo | `baixar_voucher`: GET sem cookies, poucos redirects, todos validados contra o domínio aprovado; arquiva os bytes por hash |
| `url_validator.py` | núcleo | Só HTTPS e só domínios autorizados |
| `document_reader.py`, `pdf_parser.py` | núcleo | Detecta PDF, HTML ou imagem e extrai o texto |
| `schema.py` | núcleo | `novo_voucher()`: estrutura vazia comum (ver 4.1) |
| `validation.py` | núcleo | Campos obrigatórios, ausentes e ambíguos do voucher |
| `voucher_normalizer.py` | sem uso | Normalizador genérico anterior (só usado por `reservations/`) |

### `integrations/hits/`: robô do HITS

| Arquivo | Situação | Responsabilidade |
|---|---|---|
| `adaptador_b2b.py` | núcleo | Voucher (dict aninhado) → `Reserva` (dict plano) + lista de bloqueios e avisos |
| `reserva.py` | núcleo | `Reserva`: localizador do canal, canal de vendas, PDF a anexar, campos faltantes |
| `insercao_b2b.py` | núcleo | `inserir()`: duplicidade → criação → correção → conferência. Também é linha de comando (`--simular`, `--verificar-duplicidade`, `--criar --confirmo-escrita`) |
| `sistema_reservas.py` | núcleo | `SistemaReservas` (cerca de 2.300 linhas): login, troca de hotel, busca, criação, correção e conferência na tela do HITS |
| `regras.py` | núcleo | Funções puras: categoria e upgrade, arrumação, valores, observação, conferência da linha da lista |
| `registro.py` | núcleo | `Registro`: estado por localizador em `data/registro_hits.sqlite` |
| `intervencao.py` | núcleo | Modo acompanhado: pausa com painel na página e grava o que a pessoa fez |
| `popups.py` | núcleo | Bloqueia widgets de terceiros e trata camadas que interceptam cliques |
| `retry.py`, `erros.py` | núcleo | `com_retry` (espera exponencial) e as quatro exceções de domínio |
| `limpeza.py` | núcleo | Apaga capturas de tela de erro antigas |
| `config.py` | núcleo | `.env` + YAMLs (`SELETORES`, `CAMPOS`, `HOTEIS_REDE`) |
| `config/selectors.yaml` | núcleo | Todos os seletores do HITS, com o histórico do que foi achado ao vivo |
| `config/hoteis_rede.yaml` | núcleo | 23 hotéis: nome exato do cartão "Select brand", aliases, taxa de estacionamento |
| `config/campos.yaml` | núcleo | Campos da `Reserva` e quais são obrigatórios |
| `api.py` | sem uso | Leitura pela API interna do HITS (reserva, mapa de quartos, cadastro do hotel). A integração por API foi adiada; ver 12 |

### Outros

| Caminho | Situação | Conteúdo |
|---|---|---|
| `integrations/audit/reservation_history.py` | sem uso | Histórico anterior de mensagens e reservas |
| `integrations/reservations/reservation_validator.py` | sem uso | Validador anterior (APROVADA/REVISÃO/REJEITADA) |
| `mapeamento-hits-insercao/` | referência | Material de origem (Central de Automações) e `codigo/main.py`, a orquestração Coobrastur |
| `docs/HITS/` | referência | Conhecimento do HITS mapeado ao vivo: navegação, campos, seletores, histórico de aprendizado, pendências |
| `docs/compartilhar/conferencia_reservas.md` | referência | A conferência isolada para outro projeto |
| `docs/compartilhar/relatorio_credito.py` | referência | O relatório do Crédito isolado para outro projeto (coleta pela API, marcas, Excel com Gráficos, PDFs), cópia de `automacao_credito` + `web/credito_relatorio.py` em 23/12/2026; `--demo` gera um Excel de exemplo |
| `tests/` | apoio | 15 arquivos de teste; HITS e Outlook sempre falsos |

---

## 3. Fluxos de ponta a ponta

### 3.1 Coleta (só lê)

Disparo: botão "Coletar e-mails não lidos" ou a agenda, a cada 5 min.
Código: `robo.executar_coleta`.

Roda no robô `leitura`, um trabalho à parte que alimenta o robô de inserção e o de cancelamento.

1. Abre o Outlook e lista os **não lidos** da pasta configurada (até 20, `exigir_unico=False`).
2. Para cada e-mail: `selecao.extrair_voucher_da_mensagem`. Se o voucher indica cancelamento (`adaptador_b2b.e_cancelamento`), a linha entra na `fila` com `tipo='cancelamento'` (ver 3.5). Senão: `adaptador_b2b.adaptar` → `insercao_b2b.resumo_simulacao`, com `tipo='reserva'`.
3. Decide o status da linha de reserva:
   - o localizador já está no registro do robô (com status diferente de `bloqueada`): mostra onde o robô parou (`concluida`, `conferir`…);
   - o adaptador bloqueou: `bloqueada`, com os motivos;
   - pode gravar: `pendente`, com os avisos;
   - a extração falhou: `nao_reconhecido`.
4. Grava a linha em `fila` (upsert por `entry_id`) e **apaga da `fila` os e-mails que deixaram de estar não lidos**.
5. Registra no log `coleta`. Na coleta automática, só registra quando o resumo mudou.

### 3.2 Inserção (grava no HITS)

Disparo: "Inserir pendentes no HITS" (status `pendente`, `erro`, `criada`, `correcao_pendente`) ou o botão de uma linha (também aceita `conferir`).
Código: `robo.executar_insercao` → `_inserir_um` → `insercao_b2b.inserir`.

1. Valida a configuração (`HITS_BASE_URL`, usuário e senha).
2. Abre o Outlook e **uma única sessão** do navegador para o lote.
3. Para cada e-mail: relê a mensagem, extrai e adapta de novo (não usa o que a coleta guardou).
4. Se o adaptador bloquear: registra `bloqueada` e segue para o próximo.
5. `inserir(reserva, sistema, registro)`:

```
registro.obter(localizador)
 ├─ concluida / incerta / duplicada  → não toca no HITS, devolve o status
 ├─ conferir (com voucher)           → só a conferência
 ├─ criada / correcao_pendente       → correção + conferência (sem recriar)
 └─ nada                             → criar_reserva  (com retry)
        ├─ ErroDuplicado   → "duplicada"
        ├─ ErroValidacao   → "bloqueada"
        ├─ ErroSistema     → "incerta" se o clique de confirmação já saiu, senão "erro"
        └─ ok              → "criada" + dados_json (voucher, categoria alocada)
    corrigir_reserva (com retry, aba fica aberta)
        └─ falha → "correcao_pendente"
    conferir_reserva (com retry)
        ├─ falha → "conferir"
        ├─ algum campo divergente → "conferir"
        └─ tudo certo/corrigido   → "concluida"
```

6. Atualiza a `fila` e grava no log `insercao`, `alteracao` ou `ocorrencia`. O texto do log avisa quando a categoria alocada difere da vendida.
7. Só com status `concluida`, **marca o e-mail como lido**. Na coleta seguinte ele sai da lista.
8. O botão "Parar" interrompe **depois** da reserva atual. "Cancelar teste" no painel do HITS interrompe na hora (`InterrupcaoManual`).

### 3.3 Conferência (lê e corrige o que é seguro)

Disparo: aba Conferência (selecionadas ou todas) ou a agenda, a cada 5 min, só para as reservas **nunca conferidas**.
Código: `robo.executar_conferencia` → `_conferir_um` → `SistemaReservas.conferir_reserva`.

- Conferíveis: registro com voucher, `dados_json` e status `concluida` ou `conferir`.
- "Nunca conferida": sem nenhuma linha em `conferencias` com resultado `ok`, `corrigido` ou `divergente`. Uma conferência que terminou em `erro` não conta.
- Recria a `Reserva` a partir do `dados_json` guardado na criação: o e-mail não é lido de novo.
- A observação esperada vem do modelo atual: `_atualizar_observacao_esperada` relê o PDF guardado do voucher (`data/vouchers`) e troca a `observacao_hits` do `dados_json`. Sem PDF, ou se a releitura falhar ou trouxer outro localizador, vale a observação guardada.
- Abre a reserva no HITS e confere a observação, o anexo do PDF, o promotor, o Segmento e o Canal de origem, a arrumação e a linha da lista (check-in, check-out, status, hóspedes, valor, categoria). Reserva com a linha ativa "Realizada" (check-in já processado no hotel) não é conferida nem corrigida: a leitura da lista antes de abrir guarda o status, a conferência para (`ReservaRealizada`) e grava resultado `ok` com o aviso, para a agenda não voltar a ela.
- Corrige sozinha a arrumação, o anexo (se o PDF estiver guardado), o promotor (só quando a reserva não tem nenhum: qualquer promotor já gravado vale), o Segmento, o Canal de origem e a observação B2B. Na observação, edita o cartão com a marca "B2B (localizador)", troca só o bloco do robô (do início do cartão até a última linha PAGTO/NF/ESTACIONAMENTO depois da marca) e mantém o que vem depois, como avisos e anotações da equipe (`regras.observacao_corrigida`). Sem cartão com a marca, grava uma Observação Recepção nova.
- Resultado: `divergente` se algum campo for divergente; senão `corrigido` se algum foi corrigido; senão `ok`. Se a conferência falhar, `erro`.
- Grava em `conferencias` (histórico; a tela mostra a última), atualiza o registro (`concluida` ou `conferir`) e a `fila`, e escreve no log.

### 3.4 Agenda automática

`web/agenda.py`, chamada por `app._trabalhos_automaticos` a cada `GIRO_S = 30` s, numa thread (`asyncio.to_thread`).

- **Coleta:** a primeira roda 1 min depois de o servidor subir, depois a cada `AUTOMACAO_COLETA_MIN` (padrão 5).
- **Inserção (grava no HITS):** a primeira roda 2 min depois de o servidor subir, depois a cada `AUTOMACAO_INSERCAO_MIN` (padrão 5).
  - Pega só as reservas `pendente`, `criada` e `correcao_pendente` (`robo.pendentes_de_insercao`).
  - `erro` e `incerta` ficam para o botão: uma reserva com problema não volta ao HITS a cada giro.
  - Sem pendentes, não abre o HITS.
  - Uma pausa de intervenção sem ninguém olhando cancela sozinha em 30 min, e a reserva fica como `erro`.
- **Cancelamento:** a primeira roda 3 min depois de o servidor subir, depois a cada `AUTOMACAO_CANCELAMENTO_MIN` (padrão 5). Só abre o HITS se houver aviso pendente (`robo.pendentes_de_cancelamento`).
- **Conferência:** a primeira roda 4 min depois de o servidor subir, depois a cada `AUTOMACAO_CONFERENCIA_MIN` (padrão 5). Só abre o HITS se houver reserva nunca conferida.
- Os botões manuais de cada aba continuam valendo.
- Cada trabalho só olha o próprio robô: vários podem disparar no mesmo giro. Se o robô dele estiver ocupado (`RoboOcupado`), tenta no próximo giro sem perder a vez.
- O usuário registrado no log é `"Automático"`. Valor `0` desliga o trabalho.
- O estado da agenda (`ultima`, `proxima`, `resultado`) vai junto nas respostas de `/api/coleta`, `/api/conferencia`, `/api/cancelamento` e `/api/robos`.

### 3.5 Cancelamento (grava no HITS)

Disparo: aba Cancelamento ("Cancelar pendentes no HITS" ou o botão da linha) ou a agenda, a cada 5 min.
Código: `robo.executar_cancelamento` → `_cancelar_da_fila` → `_cancelar_um` → `insercao_b2b.cancelar` → `SistemaReservas.cancelar_reserva`.

1. **E-mail**: o portal manda "Cancelamento da Reserva: <localizador> …"; o PDF anexo traz "Reserva: <localizador> Cancelada". O extrator marca `reserva.status_portal = "CANCELADA"` e lê o número.
2. **Pedido**: `adaptador_b2b.adaptar_cancelamento` → `PedidoCancelamento(localizador, hotel, hotel_voucher, check_in, check_out, bloqueios)`. Bloqueia sem localizador, sem hotel da rede ou sem check-in.
3. **Releitura**: o robô relê o e-mail antes de agir. Se ele não indicar mais cancelamento, nada é feito.
4. **No HITS** (`cancelar_reserva`):
   - login → hotel → lista → pesquisa pelo Localizador do Canal (a mesma da duplicidade);
   - nenhuma reserva ativa → `nao_encontrada` (já cancelada ou nunca lançada); mais de uma → `ErroValidacao`, nada é feito;
   - filtra a lista pelo voucher (todos os status) e lê as linhas. Todas Canceladas → `ja_cancelada`;
   - `regras.conferir_antes_de_cancelar`: o check-in da linha precisa ser o do e-mail e o status precisa ser Confirmada; qualquer diferença → `ErroValidacao`;
   - ⋮ **da linha ativa** (o voucher tem uma linha por apartamento, com o mesmo id) → Cancelar → "Toda a reserva" → motivo `HITS_MOTIVO_CANCELAMENTO` (padrão "CANCELOU A RESERVA"; confere o motivo escolhido antes de confirmar) → confirmar;
   - relê a lista até todas as linhas estarem Canceladas. Depois do clique de confirmação, uma falha vira `incerta`.
5. **Registro**: o localizador fica `cancelada` no registro do robô (está em `NAO_TOCAR`): nunca é inserido de novo, mesmo que um e-mail antigo de confirmação ainda esteja na pasta. Uma falha antes da confirmação não cria nem muda entrada no registro.
6. **Tela, log e e-mail**: a linha da fila vai para `cancelada`; o log ganha um registro `cancelamento`; o e-mail é marcado como lido.

O robô de inserção não cancela: se um aviso de cancelamento chegar até ele, a linha passa para `tipo='cancelamento'` e fica com o robô de cancelamento.

### 3.6 Crédito (lê pela API; a gravação na Observação Recepção está desligada)

Guia de uso: [credito.md](credito.md). Disparo: só "Coletar agora" na aba Crédito (padrão 3 dias de check-in); `AUTOMACAO_CREDITO_HORA` (vazio por padrão) liga uma coleta diária nessa hora.

1. **Coleta** (robô `credito`, `web/credito.executar_coleta`): com a vez no HITS, abre `ApiHits(reusar_sessao=True)` e chama `automacao_credito.coletar.coletar` para cada hotel de `hoteis_rede.yaml`.
   - `ApiHits.reservas_por_checkin` lista por período de check-in, dividindo ao meio quando vêm 150.
   - `regras.entra_no_credito` tira não confirmadas, grupo (`IsGroup` "SIM"), Central de Reservas, recepção, balcão e walk-in (`regras.canal_fora` em `SalesChannelName` e na empresa, sem acento nem pontuação, por trecho; `CREDITO_CANAIS_FORA` acrescenta outros), canal fora da lista do Crédito (`regras.tipo_do_canal`: `CANAIS_CREDITO` Booking, Expedia, Decolar, EZ Link, Canal TMC, Kombie, HRS — `CREDITO_CANAIS` troca a lista — ou "MOTOR DE RESERVA"; motivo `canal_nao_considerado`) e crédito ilegível. Do motor, depois de ler o detalhe, só fica a reserva cuja empresa começa com "TRI HOTEL" (`regras.empresa_do_motor`; `CREDITO_EMPRESAS_MOTOR` acrescenta grafias). A tela (`credito.listar`) e o relatório usam `regras.considerada`, então a regra vale na hora para o que já estava guardado. `CreditStateDesc` Nenhum/Parcial/Total vira `sem_credito`/`parcial`/`paga`.
   - Para as não pagas, `ApiHits.resumo_credito` lê a reserva: tira as faturadas (`regras.faturada` na observação) e traz a empresa e o valor pago. O resultado fica em `credito_detalhes` e só é lido de novo quando `regras.precisa_ler_detalhe` manda (reserva nova, que virou parcial, ou leitura com mais de 7 dias).
   - `ErroTemporario` é tentado 2 vezes (espera de 60 s). Qualquer outro erro, ou a 2ª falha, deixa o hotel de fora. Detalhes lidos na 1ª tentativa não são lidos de novo.
   - A rede inteira só é coletada de novo 15 min depois da última (`INTERVALO_COLETAS_MIN`); "Refazer só esses hotéis" não entra nessa conta. O resumo traz quantas requisições foram feitas.
   - A coleta de um hotel substitui as linhas dele em `credito_reservas`; hotel que falhou mantém as linhas da coleta anterior. Cada rodada fica em `credito_coletas` (período, hotéis, falhas, resumo). Hotéis de fora → e-mail pelo Outlook para `CREDITO_EMAIL_AVISO` e botão "Refazer só esses hotéis" (`/api/credito/refazer`, mesmo período).
2. **Marcas** (`credito.marcar` / `desfazer`): ficam em `credito_marcas` com quem marcou, quando e um retrato da reserva. A linha é `regras.linha_observacao` ("CRÉDITO COBRADO - dd/mm/aaaa - Nome" ou "CARTÃO INVÁLIDO - …"). "Já cobrei" numa reserva com cartão inválido desfaz o cartão inválido.
3. **Anotações** (robô `credito_hits`, `credito.executar_escrita`). **Desligadas desde 2026-12-15** (`credito.anotar_no_hits`, `CREDITO_ANOTAR_HITS`, padrão falso): a marca nasce com `hits='descartada'` e `hits_detalhe` "Só no sistema…", `disparar_escrita` não abre o HITS e "Tentar de novo"/"Anotar pendentes" respondem 400. Ligadas, o robô processa a fila em ordem (`hits` = `anotar` → `anotando` → `anotado`; desfeita: `remover` → `removendo` → `removido`; desfeita antes de ir ao HITS: `descartada`). Chama `SistemaReservas.anotar_observacao_reserva` / `remover_linha_observacao_reserva` com `com_retry`. Erro → `hits='erro'` com o motivo (botão "Tentar de novo"). O robô redispara sozinho ao terminar se entrou algo na fila (`Robo.ao_terminar`), menos depois de erro ou parada. No arranque do servidor, o que estava `anotando`/`removendo` volta para a fila e é retomado.
4. **Acesso**: `users.credito` (o ADMIN libera em Equipe; o ADMIN sempre tem). Rotas `/api/credito*` exigem `require_credito`.
5. **Log**: tipo `credito` (coleta, cada anotação e cada relatório mensal); falhas de anotação vão como `ocorrencia`.
6. **Relatórios** (`web/credito_relatorio.py`, aba "Relatórios"):
   - Extrator de qualquer período (até `MAX_DIAS` = 366): `dados_periodo(inicio, fim)` conta pelo check-in (`reservas`, `dias`, `hoteis`, `totais`, como abaixo) e pelo dia da cobrança (`cobrancas`: marcas ativas com `marcada_em` no período, com o retrato da reserva guardado na marca; `por_cobranca`, `equipe` por `usuario`, `totais_cobranca`; antes/depois = dia da marca ≤ check-in). `graficos(dados)` devolve os números da aba Gráficos para a tela (`GET /api/credito/relatorio` → `graficos`; tela própria `#graficosCredito` (menu Crédito › Gráficos), desenhada em `app.js` (`desenharGraficosCredito`; `gBarrasH`, `gColunas`, `gPizza`) em SVG na largura real da tela, sem biblioteca, redesenhada ao mudar o tamanho da janela; tons do laranja em `style.css` (`--g-forte`, `--g-claro`, `--p-1..5`, claro e escuro); cada barra, coluna e fatia tem `<title>` com o número). `planilha_periodo` monta Resumo, Gráficos (`_aba_graficos`: 11 indicadores e 7 gráficos, tudo fórmula sobre as outras abas; canais agrupados sem diferenciar maiúsculas, como o `COUNTIFS`), Por check-in, Por dia da cobrança, Equipe e Por hotel (fórmulas `COUNTIFS`/`SUMIFS` e um gráfico cada; 2 no Resumo) sobre as abas de dados Reservas, Cobranças e Recepção (manual), e uma aba oculta Listas (hotéis, para validação). `_formato_dos_rotulos` acrescenta `sourceLinked="0"` ao formato dos rótulos dos gráficos (o openpyxl não grava e o Excel ignorava o formato que esconde os zeros). Rota `GET /api/credito/relatorio/extrair?de=&ate=&modelo=`; a prévia `GET /api/credito/relatorio` aceita `de`/`ate` além de `mes`. O mensal (`planilha(mes)`) é o mesmo formato com o mês. PDF do dia no modelo da equipe: `GET /api/credito/cobrancas/pdf?dia=` (`cobrancas_do_dia`, `html_do_dia`, `pdf_do_dia`, este pelo Chromium do Playwright; nomes curtos dos hotéis em `HOTEL_CURTO`, operadoras em `OPERADORAS`; 404 se nada foi marcado no dia). Cobradas e não cobradas por check-in: `GET /api/credito/relatorio/situacao?de=&ate=&quais=todas|cobradas|nao_cobradas` (`situacao_do_periodo`, `pdf_da_situacao`). "Já cobrei" em reserva que a coleta trouxe paga (`credito._acompanhar_paga`) cria a linha do acompanhamento com `situacao_inicial` 'paga', para contar como cobrada; desfazer apaga essa linha (`_tirar_paga_do_acompanhamento`). "Cobrado pela recepção": marca `cobrado` com `credito_marcas.recepcao`=1 (coluna criada no `init_db`); nos relatórios vira o tipo `TIPO_RECEPCAO`, que fica fora da Equipe e entra na recepção (`_totais_recepcao` soma os lançamentos da tela e essas marcas; no Excel, as fórmulas de recepção somam a aba Recepção e as linhas desse tipo na aba Cobranças). `observacao_credito` põe PARCIAL pela situação atual do acompanhamento (a do momento da marca, se não houver). Cobranças da recepção: tabela `credito_recepcao` (dia, hotel opcional, quantidade, valor, observação, usuário, `lancada_em`), lançadas na tela por `POST /api/credito/recepcao` e apagadas por `DELETE /api/credito/recepcao/{id}` (`lancar_recepcao`/`apagar_recepcao`, com registro no log; dia no futuro, quantidade fora de 1–1000 e valor negativo são recusados). `dados_periodo` devolve `recepcao`, `totais_recepcao` e `recepcao` em cada dia de `por_cobranca`; `planilha_periodo` já sai com os lançamentos na aba Recepção (uma linha por lançamento; dia sem lançamento sai com uma linha em branco).
   - `acompanhar` roda na mesma transação de cada coleta, sem requisição a mais: grava em `credito_acompanhamento` toda reserva vista `sem_credito`/`parcial` (`identificada_em`, `situacao_inicial`), marca `paga_em` quando uma coleta a vê `paga` e `fora_em` quando ela some do período coletado (volta a `NULL` se reaparecer). Reserva já paga na primeira vez não entra. O banco semeia a tabela com o que já estava em `credito_reservas`.
   - `dados(mes)` (mês do check-in) dá a cada reserva um `resultado`: "Cobrada" (marca `cobrado` ativa até o dia do check-in), "Cobrada após o check-in", "Paga no HITS" (`paga_em` até o check-in), "Saiu da lista", "Cartão inválido" e "Não cobrada", nessa ordem de prioridade. Identificadas = todas menos as que saíram; taxa = (cobradas + pagas) / identificadas. Canal fora (`regras.canal_fora`) não entra.
   - As abas de conta são **fórmulas** sobre as abas de dados (o Resultado e o Tipo têm validação de lista), para a equipe preencher à mão; sem conteúdo sai em branco (`modelo=true`).
   - `entregar_se_devido` roda a cada giro da agenda (`web/app._trabalhos_automaticos`): a partir do dia 10 (`DIA_ENTREGA`), gera uma vez o do mês anterior, guarda o arquivo em `data/relatorios/credito/credito-AAAA-MM.xlsx` e a linha em `credito_relatorios`. Rotas: `GET /api/credito/relatorio?mes=`, `POST /api/credito/relatorio/gerar`, `GET /api/credito/relatorio/arquivo?mes=&modelo=`.

### 3.7 Carga no HITS (pedido de 2026-12-15)

O código faz o mínimo de requisições, sem rajadas que pareçam invasão para o provedor:

- **API** (`integrations/hits/api.py`): toda chamada espera pelo menos `HITS_API_INTERVALO_MS` (padrão 1000) depois da anterior, somando todos os robôs do processo (`_no_ritmo`). Queda de conexão é repetida 1 vez, depois de 5 s. Se o HITS recusar o acesso (401/403), entra de novo **uma** vez; se recusar de novo, para com `ErroSistema` (antes, entrava de novo sem limite).
- **Repetições automáticas** (`web/robo.py`): inserção parada no meio (`criada`, `correcao_pendente`) e conferência que deu `erro` só voltam no automático `ESPERA_REPETICAO_AUTOMATICA_MIN` (60) depois da última tentativa. Pelo botão, na hora. Reserva nova (`pendente`) continua indo na hora.
- **Entrada na API** (`ApiHits._abrir_navegador`): se em 15 s não vierem o acesso e a lista de hotéis (`GetUserProperties` ou, como o HITS faz hoje na escolha de hotel, `User/GetUserBrands/<usuário>/`, com os hotéis em `Properties` de cada marca), abre a escolha de hotel (`#/login`) e recarrega a página (só trocar a âncora não faz o HITS pedir a lista); se ainda faltar, lê a lista do sessionStorage/localStorage da aba, e na falha o log lista as chamadas de API vistas; com a sessão salva válida o HITS abre em `#/home` e não pede a lista. A lista que vem fica em `storage_state_rede_hoteis.json` e é usada se ela não vier. No Crédito, `credito._entrar_no_hits` tenta mais uma vez depois de `ESPERA_S`, e coleta "não concluída" não conta nos 15 min.
- **Idioma da API**: toda chamada direta manda `accept-language: pt-BR`; sem ele o HITS responde em inglês. As regras do Crédito aceitam os dois idiomas, e um hotel cuja maioria vem com a situação do crédito ilegível conta como falha (os dados dele não são trocados).
- **Um navegador por vez** na conta do HITS (`_vez_no_hits`), e os robôs automáticos só abrem o HITS quando há algo a fazer.

---

## 4. Modelos de dados e contratos

### 4.1 Voucher extraído (`integrations/vouchers/schema.py`)

Dict aninhado, preenchido pelo `extractor`. Campo não observado fica `None`: o extrator não inventa nada.

```
portal: "B2B_RESERVAS"
reserva:     numero_confirmacao, localizador, status_portal ("CANCELADA"…)
hospede:     nome_principal, demais_hospedes[], quantidade_hospedes
hotel:       nome, cidade_uf
agencia:     nome, email_contato, cnpj, cnpj_original, nome_faturamento
acomodacao:  categoria, descricao_categoria, tipo_apartamento, composicao, quantidade_unidades
periodo:     checkin, checkout (ISO), quantidade_diarias, *_original
financeiro:  valor_diaria, valor_total, moeda, taxas_adicionais[], *_original
pagamento:   modalidade ("FATURADO"…), empresa_nome…
hits:        composicao_quarto (CASAL/TWIN…), email_contato_hospede, empresa_cnpj, observacao_hits
validacao:   campos_ausentes[], campos_ambiguos[]…
auditoria:   documento {origem, formato, conteudo_registrado_em, nome_original, sha256}, link, links_email[]
```

`auditoria.documento.origem` é `LINK_HTTP`, `ANEXO_PDF_OUTLOOK` ou `ARQUIVO_PDF_LOCAL`. `conteudo_registrado_em` aponta para o PDF arquivado em `data/vouchers/`.

### 4.2 `Reserva.dados` (dict plano, montado por `adaptador_b2b.adaptar`)

| Chave | Exemplo / formato | Uso |
|---|---|---|
| `portal` | `"B2B_RESERVAS"` | Define o canal `B2B` |
| `numero_confirmacao`, `numero_reserva` | `"25587071"` | Localizador do Canal no HITS (chave de duplicidade) |
| `nome_hospede`, `email_hospede`, `celular_hospede` | | Contato da reserva |
| `hotel` | nome exato do cartão HITS | Resolvido por `regras.resolver_hotel` com `hoteis_rede.yaml` |
| `hotel_voucher` | texto do voucher | Só para mensagens |
| `data_entrada`, `data_saida` | `dd/mm/aaaa` | Busca e conferência |
| `qtd_hospedes` | `"2"` | Busca e categoria |
| `tipo_quarto` | `CASAL`, `TWIN`… | Composição |
| `arrumacao` | `["CASAL", …]` | Opções de arrumação, em ordem de preferência |
| `categoria_voucher` | `"LUXO"` | Categoria vendida |
| `categoria_obrigatoria` | `STANDARD` / `LUXO` | Nível mínimo para a escolha de categoria |
| `valor` | `"1.850,00"` | Total da hospedagem em BRL |
| `agencia`, `empresa`, `empresa_cnpj`, `forma_pagamento` | | Empresa no HITS = agência do bloco "Reservado por" (também no faturado) |
| `observacao_hits` | texto | Observação esperada |
| `auditoria` | ver 4.1 | Só `documento` é guardado no registro |
| `categoria_alocada`, `categoria_alocada_codigo` | `"LUXO CA"`, `"CALX"` | Preenchidos depois da criação |
| `refazer_sobre_canceladas` | `["761694"]` | Só pela linha de comando `--refazer-sobre-cancelada` |

### 4.3 Resultado da adaptação

```python
ResultadoAdaptacao(reserva: Reserva | None, bloqueios: list[str], avisos: list[str])
pode_gravar = reserva is not None and not bloqueios
```

### 4.4 Contrato da conferência

```python
dict[campo, (esperado: str, gravado: str, situacao: str)]
# situacao: "correto" | "corrigido" | "divergente" | "nao_aplicavel"
```

Campos: `observacao`, `anexo_pdf`, `promotor`, `segmento`, `canal_origem`, `arrumacao`, `check_in`, `check_out`, `status`, `hospedes`, `valor`, `categoria`. Uma coluna que não foi lida conta como `divergente`.

### 4.5 Estados do registro do robô (`registro.reservas.status`)

| Status | Significado | Próxima execução |
|---|---|---|
| `criada` | voucher existe; correção não rodou ou não terminou | retoma a correção |
| `correcao_pendente` | a correção falhou | retoma a correção |
| `conferir` | criada e corrigida; a conferência falhou ou achou divergência | refaz só a conferência |
| `concluida` | criada, corrigida e conferida | não toca |
| `incerta` | a confirmação da criação saiu, mas o resultado não se confirmou | não toca (pessoa verifica); o botão da linha "Repetir inserção" (nunca o lote) repete depois que a equipe confere no HITS que ela não foi criada: com voucher só retoma a correção, sem voucher cria de novo |
| `duplicada` | o HITS já tinha o localizador | não toca |
| `bloqueada` | dúvida no voucher; nada gravado | tenta de novo se o voucher mudar |
| `erro` | falhou antes de criar | pode tentar de novo |
| `cancelada` | o portal avisou o cancelamento e o robô cancelou no HITS (ou não havia reserva ativa) | não toca: nunca é inserida de novo |

### 4.6 Status da `fila`

`fila.tipo` separa as linhas de cada robô: `reserva` (aba Inserção) ou `cancelamento` (aba Cancelamento).

- Reserva: além dos estados do registro, `pendente`, `nao_reconhecido`, `aguardando` (na fila do lote) e `inserindo`.
- Cancelamento: `cancelamento` (pendente), `cancelando`, `cancelada`, `bloqueada`, `erro`, `incerta`, `nao_reconhecido`.

Se um trabalho parar no meio, `Robo.liberar_fila` devolve as linhas presas: `aguardando`/`inserindo` → `pendente`, `cancelando` → `cancelamento`.

### 4.6.1 Estado de cada robô

`robo.ROBOS[nome].instantaneo()`: `nome, titulo, rodando, tipo, usuario, iniciado_em, concluido_em, total, feitos, atual, etapa, intervencao, parar, resultado, erro, mensagens[60]`. `etapa = "aguardando_hits"` enquanto o robô espera a vez no HITS. As mensagens de log de cada robô são filtradas pela thread dele (`_CapturaLog`).

### 4.7 Exceções de domínio (`integrations/hits/erros.py`)

| Exceção | Quando | Retry? |
|---|---|---|
| `ErroTemporario` | rede, timeout, tela não carregou | sim (`com_retry`: 3 tentativas, 10 s, ×2) |
| `ErroValidacao` | dado ausente ou inválido | não |
| `ErroSistema` | o HITS rejeitou, ou resultado incerto depois da confirmação | não |
| `ErroDuplicado` | o localizador já existe no HITS | não |
| `InterrupcaoManual` (subclasse de `ErroSistema`) | "Cancelar teste" no painel | não; para o lote |

---

## 5. Regras de negócio

Cada regra cita no código a data do pedido que a originou. O histórico completo está em `docs/HITS/historico_aprendizado.md`.

### 5.1 Bloqueios do adaptador (`adaptador_b2b.adaptar`)

A reserva **não** vai para o HITS se:

- o portal não é B2B Reservas, ou o voucher diz CANCELADA;
- falta um campo obrigatório ou há um campo ambíguo (`validation.py`);
- não há número de confirmação ou localizador (sem ele não há como checar a duplicidade);
- o hotel não está em `hoteis_rede.yaml`;
- falta a quantidade de hóspedes ou a composição (CASAL/TWIN);
- o voucher tem mais de 1 quarto (o robô grava 1 apartamento por reserva);
- a moeda não é BRL;
- a categoria está ausente, ou não é Luxo nem Standard;
- não dá para determinar o valor total;
- não há e-mail de contato.

Avisos (não bloqueiam): total diferente de diária × noites; total calculado; moeda assumida BRL.

### 5.2 Categoria e upgrade (`regras.escolher_categoria`)

> As regras de composição abaixo (quantas pessoas vão em que tipo de quarto, SINGLE, exceções por hotel) são **do canal B2B**: o adaptador grava `canal: "B2B"` e `escolher_categoria(..., canal=)` só as aplica para ele. Outros canais, que aceitam mais pessoas, virão pelo código-mãe com regras próprias; sem canal B2B, a escolha não limita a quantidade de pessoas (usa a 1ª categoria utilizável e marca CONFERIR CATEGORIA).

- O nível vendido no voucher manda (`categoria_obrigatoria`).
- Sem quarto no nível vendido, **sobe** na ordem `STANDARD → LUXO → SUPERIOR` e escreve na observação `UPGRADE - SEM DISPONIBILIDADE EM X, ALOCADO EM Y`. **Nunca desce**: Standard só quando o voucher vendeu Standard.
- Dentro do nível, a composição escolhe: 2 hóspedes → CASAL (ou TWIN se pedido), depois CASAL +1; 3 hóspedes → CASAL +1, depois TRIPLO; 4 hóspedes → CASAL +2. Casal nunca vai para twin.
- Exceções por hotel (`regras.py`, 08/12/2026): a categoria `LUXO` do Canela serve para qualquer composição (`CATEGORIAS_TODAS_COMPOSICOES`, 4 camas); o Smart Santa Maria só tem Standard, então voucher de outro nível vai para a Standard com "CONFERIR CATEGORIA" na observação (`HOTEIS_SO_STANDARD`). O Centro Chapecó saiu de `hoteis_rede.yaml` (fora da rede).
- **1 hóspede (SINGLE, pedido de 08/12/2026):** categoria SGL do hotel (nunca no Tri Hotel Executive Brusque, `HOTEIS_SEM_SINGLE`) → CASAL ou TWIN, o que tiver mais quartos disponíveis no bloco da busca (empate: casal) → CASAL +1, TRIPLO, CASAL +2. Só no B2B (com nível vendido). O tipo é lido pelo nome do bloco, porque os códigos variam por hotel; o levantamento dos 23 hotéis está em `docs/HITS/categorias_hoteis.md`.
- Criança de até 5 anos completos não conta como cama (`IDADE_SEM_CAMA`), nem na categoria nem na arrumação (`arrumacoes_da_reserva`, 08/12/2026). O leitor do voucher B2B ainda não extrai idades: o adaptador repassa `hospede.idades_criancas` quando existir.
- Ficam fora: categorias com "0 Disponível", PNE, Suíte, Master, Flat, Slim, Executiva, Temática. **SLIM nunca**, nem no fluxo sem nível vendido.
- Se a janela de apartamentos de uma categoria abrir vazia, o robô fecha, refaz a busca e tenta a próxima categoria pela mesma regra (até 6 vezes, `MAX_CATEGORIAS_SEM_QUARTO`).
- Se nada servir: `ErroTemporario` e a reserva não é criada.
- A tela marca quando a categoria alocada é de nível diferente da vendida (`regras.categoria_diferente`).

### 5.3 Valor

A reserva nasce com diária R$ 0,00 no HITS (o modal da criação se autoconfirma). Na correção, o robô reabre "Atualizar valor de diária" e distribui o total por noite em centavos (`distribuir_centavos_por_noite`; a sobra vai para as primeiras noites). Em seguida lê de volta e confere a soma. A taxa de estacionamento vinculada ao hotel (`taxa_estacionamento_diaria` no YAML) é retirada.

### 5.4 Correção depois da criação (`SistemaReservas.corrigir_reserva`)

Na ordem: valor da diária (com retirada da taxa de estacionamento) → observação → Gestor de Canal (Localizador do Canal + Canal `B2B`) → anexo do PDF `B2B_<localizador>_voucher.pdf` → promotor `HITS_PROMOTOR` (padrão `PILOTO TESTE`; idempotente, confirma relendo os cartões de Promotores) → Segmento e Canal de origem (ver 5.5).

### 5.5 Conferência

- A lista de reservas pode trazer o mesmo voucher em várias linhas (por exemplo, depois de uma troca de apartamento). Vale a primeira linha não cancelada (`escolher_linha_ativa`).
- Datas: o HITS mostra `dd/mm/aa` e o voucher `dd/mm/aaaa`; as duas são normalizadas antes de comparar. Valores são comparados como número, com tolerância de R$ 0,01.
- A observação é lida com até 10 tentativas, a cada 500 ms (os cartões carregam depois do cabeçalho).
- Sem PDF guardado (reservas inseridas antes de 07/12/2026), a falta do anexo é divergência.
- **Reserva cancelada** (pedido de 08/12/2026): antes de abrir uma reserva para corrigir ou conferir, o robô filtra a lista pelo voucher (todos os status). Se todas as linhas estiverem Canceladas, para com `ReservaCancelada` sem mexer em nada: o registro fica `cancelada`, a conferência grava o resultado `cancelada` e o log uma ocorrência. Uma linha cancelada de troca de apartamento ao lado de uma ativa não para.
- **Segmento e Canal de origem** (quadro da Empresa, pedido de 08/12/2026), escolhidos já no formulário de nova reserva, logo depois da Empresa e antes de buscar o quarto (etapa `segmento_canal` de `criar_reserva`; ali as listas ficam liberadas, sem lápis), reaplicados na correção pós-inserção e conferidos de novo na conferência: Canal de origem sempre `B2B`; Segmento `Operadoras` só quando o nome da empresa associada pelo CNPJ traz a palavra OPERADORA, senão `Agência de Viagens` (`regras.segmento_esperado`). O HITS preenche o segmento sozinho pelo cadastro da empresa e erra (Orinter Viagens vinha como Operadoras). Errado → lápis `#btn_edit_reservationCompany`, escolhe nas listas, Salvar (`PUT Reservation/<voucher>/update-company-and-commission`) e relê. Opção inexistente → sai pelo Cancelar, sem gravar. Reserva sem empresa → segmento divergente, sem correção.

### 5.6 Cancelamento

- Só cancela uma reserva ativa achada pelo Localizador do Canal, no hotel do e-mail, com o mesmo check-in e status Confirmada (ver 3.5).
- Cancela "Toda a reserva", nunca um apartamento só.
- Motivo padrão "CANCELOU A RESERVA" (`HITS_MOTIVO_CANCELAMENTO`). Se o motivo não estiver na lista do HITS, fecha a janela sem cancelar.
- Cancelamento não volta: por padrão só roda pelo botão.

### 5.7 Duplicidade

Antes de criar, o robô pesquisa o Localizador do Canal na lista do HITS (todos os status). Se achar qualquer voucher, não cria (`ErroDuplicado`). Mais de 5 vouchers para um localizador indica que o filtro da lista não foi aplicado: o robô repete a pesquisa (`ErroTemporario`) e nunca declara duplicidade nem cria nessa situação. Exceção, só pela linha de comando: `--refazer-sobre-cancelada VOUCHER`, quando todos os vouchers achados estão Cancelados e foram autorizados um a um.

---

## 6. Robô do HITS (Playwright)

### 6.1 Sessão

- `with SistemaReservas() as sistema:` abre o Chromium. Visível e maximizado por padrão; headless se `HITS_HEADLESS=true`.
- A sessão logada fica salva em `storage_state_rede.json` e é reaproveitada. Depois do primeiro login confirmado, as reservas seguintes do lote não refazem o login.
- A conta é de rede: depois do login cai em "Select brand", e o robô troca para o hotel da reserva (`trocar_unidade`). O nome é comparado sem acento, porque o HITS muda a acentuação dos títulos sem aviso.
- Timeout padrão de 15 s (`TIMEOUT_PADRAO_MS`). A espera pela URL `/reservations/<n>/edit` depois da confirmação é de 45 s.

### 6.2 Etapas da criação (`criar_reserva`)

`login → trocar_unidade → lista_reservas → duplicidade → nova_reserva → contato (e-mail, nome, Empresa) → busca_apartamento (datas, hóspedes) → categoria (bloco + arrumação + confirmar tarifa) → apartamento (qualquer livre + confirmar) → voucher (lido da URL)`

O voucher é o número em `/reservations/<voucher>/edit`. A partir do clique de confirmação do apartamento, `_confirmacao_criacao_disparada = True`: qualquer falha dali em diante vira `ErroSistema` (status `incerta`), nunca um novo retry.

### 6.3 Seletores

Ficam todos em `integrations/hits/config/selectors.yaml`, em blocos: `login`, `navegacao`, `contato`, `busca_apartamento`, `resultado_categoria`, `modal_apartamento`, `modal_atualizacao_diaria`, `pagamento`, `busca_localizador_canal`, `busca_voucher`, `promotores`, `segmento_canal`, `observacoes`, `anexos_reserva`, `conferencia`, `taxa_estacionamento`, `contato_edicao`, `gestor_canal`, `detalhe_apartamento`. Os comentários registram quando e em que reserva cada seletor foi achado ao vivo. **Quando o HITS mudar a tela, o conserto quase sempre é só nesse YAML.**

### 6.4 Modo acompanhado (`intervencao.py`)

Ligado por padrão (`HITS_MODO_ACOMPANHADO=true`; exige janela visível). Cada passo roda dentro de `SistemaReservas._etapa`. Se o passo falhar com `ErroTemporario`, `ErroSistema` ou um erro do Playwright:

1. tira uma captura de tela;
2. mostra um painel fixo na página do HITS com o motivo e a orientação do que fazer;
3. grava os cliques, campos e teclas da pessoa (senhas mascaradas) em `data/intervencoes/*.jsonl`;
4. espera um dos botões: **Seguir** (a etapa conta como feita), **Repetir** ou **Cancelar teste** (`InterrupcaoManual`).

Etapas críticas não podem ser puladas (`pode_pular=False`: duplicidade, categoria, voucher) e a etapa do apartamento não pode ser repetida (`pode_repetir=False`). Espera máxima: 30 min. O painel da web mostra o aviso de "intervenção manual pedida".

### 6.5 Popups (`popups.py`)

O navegador do robô bloqueia `userguiding.com` e `movidesk.com` e esconde os hotspots por CSS. `popups.clicar` repete o clique quando uma camada de terceiro intercepta, e espera o "carregando" do HITS. Janelas do **próprio** HITS nunca são fechadas automaticamente.

### 6.6 Linha de comando

```powershell
python -m integrations.hits.insercao_b2b --simular --arquivo voucher.pdf
python -m integrations.hits.insercao_b2b --verificar-duplicidade --nao-lido
python -m integrations.hits.insercao_b2b --criar --confirmo-escrita --id-email <EntryID>
python -m integrations.hits.insercao_b2b --cancelar --confirmo-escrita --nao-lido [--motivo "CANCELOU A RESERVA"] [--manter-nao-lido]
```

Com um e-mail de cancelamento, `--simular` (e também `--criar`) só mostra o pedido de cancelamento: cancelar exige `--cancelar --confirmo-escrita`.

Códigos de saída: 0 ok, 3 bloqueada, 4 erro.

---

## 7. Interface web: API e tela

### 7.1 Autenticação

- O primeiro acesso cria a conta ADMIN (`/api/auth/setup`, só uma vez). O ADMIN cadastra e exclui OPERADORES.
- Senha: PBKDF2-SHA256, 260.000 iterações, sal de 16 bytes, formato `pbkdf2_sha256$iter$sal$hash`. Mínimo de 8 caracteres.
- Sessão: token aleatório no cookie `tri_b2b_session` (httponly, samesite strict). No banco fica só o SHA-256 do token. Expira em 8 h.

### 7.2 Endpoints

| Método e rota | Perfil | Descrição |
|---|---|---|
| `GET /` | público | `index.html` |
| `GET /api/auth/status` | público | `{configured, user}` |
| `POST /api/auth/setup` | público, uma vez | Cria o ADMIN |
| `POST /api/auth/login` / `logout` | público | Sessão |
| `GET/POST /api/admin/users`, `DELETE /api/admin/users/{u}` | admin | Equipe (só exclui operador) |
| `GET /api/robos` | usuário | `{robos: {leitura, insercao, conferencia, cancelamento}, agenda}` |
| `POST /api/robos/{nome}/parar` | usuário | Para o robô depois do item atual (404 nome desconhecido; 409 parado) |
| `GET /api/coleta` | usuário | Robô de inserção: `{robo, robos, agenda, reservas (fila tipo reserva), ultima_coleta, inseriveis, inseriveis_em_lote}` |
| `POST /api/coleta/iniciar` | usuário | Dispara a leitura dos e-mails (202; 409 se já lendo) |
| `POST /api/coleta/inserir` | usuário | `{entry_ids: [...] \| null}`; null = todas as pendentes (202; 400 se vazio; 409 se ocupado) |
| `GET /api/cancelamento` | usuário | Robô de cancelamento: `{robo, robos, agenda, cancelamentos (fila tipo cancelamento), ultima_coleta, cancelaveis, cancelaveis_em_lote}` |
| `POST /api/cancelamento/iniciar` | usuário | `{entry_ids: [...] \| null}`; null = todos os pendentes (202; 400 se vazio; 409 se ocupado) |
| `GET /api/log` | usuário | `?tipo=&busca=&limite=` (até 1.000) → `{registros, totais}` |
| `GET /api/conferencia` | usuário | Reservas do registro + última conferência de cada uma + `conferivel` |
| `POST /api/conferencia/iniciar` | usuário | `{localizadores: [...] \| null}` |

`robo` em cada resposta é o instantâneo do robô da aba (ver 4.6.1); `robos` traz os quatro.

### 7.3 Tela (`web/static/`)

Página única. No topo, uma faixa com os três robôs mostra a situação de cada um (livre, trabalhando, esperando a vez no HITS, pausado, parou com erro) e leva à aba dele. As abas são `Inserção`, `Conferência`, `Cancelamento`, `Log` e `Equipe` (esta só para o ADMIN). A tela consulta a rota da aba aberta: a cada 1,5 s com algum robô rodando, a cada 10 s com todos parados. O botão de parar do painel para o robô da aba. O painel de progresso mostra as etapas `leitura → criação → correção → conferência` e as últimas mensagens do robô. Tema claro e escuro (salvo no `localStorage`), fonte Montserrat local e a marca TRI em `static/marca/`.

---

## 8. Bancos e arquivos em disco

### 8.1 `automacao.db` (raiz; caminho via `AUTOMACAO_WEB_DB`)

| Tabela | Chave | Conteúdo |
|---|---|---|
| `users` | `username` (NOCASE) | `display_name`, `role` (`admin`/`operador`), `password_hash`, `created_at` |
| `sessions` | `token_hash` | `username` (FK, cascade), `expires_at` |
| `fila` | `entry_id` (EntryID do Outlook) | Uma linha por e-mail não lido da última coleta, com `tipo` (`reserva` ou `cancelamento`): localizador, hotel, datas, hóspede (mascarado), composição, categoria e categoria alocada, valor, status, detalhe, voucher |
| `conferencias` | `id` | Histórico: localizador, voucher, hotel, `conferido_em`, `resultado` (`ok`/`corrigido`/`divergente`/`erro`), `campos_json`, detalhe, usuário |
| `log_operacoes` | `id` | `criado_em`, `tipo` (`coleta`, `insercao`, `alteracao`, `cancelamento`, `conferencia`, `ocorrencia`), localizador, voucher, hotel, detalhe, usuário |

Migrações feitas em `banco.init_db`: inclusão de colunas na `fila`; recriação do `log_operacoes` quando entra um tipo novo (o `CHECK` do SQLite não muda com `ALTER`).

### 8.2 `data/registro_hits.sqlite`

| Tabela | Conteúdo |
|---|---|
| `reservas` | Estado atual por `localizador`: hotel, voucher, status, detalhe, `dados_json` (a `Reserva.dados` sem a auditoria, exceto o documento), `atualizado_em` (UTC) |
| `eventos` | Cada mudança de status (trilha de auditoria) |

`registrar()` nunca perde um voucher já conhecido, e `dados_json` só é sobrescrito quando vem um novo.

### 8.3 Pastas em `data/` (fora do git)

| Pasta | Conteúdo | Retenção |
|---|---|---|
| `data/vouchers/` | PDFs e HTML dos vouchers, arquivados por hash | sem limpeza automática |
| `data/screenshots/` | Capturas de erro (150–500 KB cada) | apagadas depois de `HITS_DIAS_CAPTURAS` (30) dias |
| `data/intervencoes/` | `.jsonl` de cada intervenção manual | sem limpeza automática |

---

## 9. Configuração

Tudo no `.env` da raiz (modelo em `.env.example`).

| Variável | Padrão | Efeito |
|---|---|---|
| `HITS_BASE_URL`, `HITS_USERNAME`, `HITS_PASSWORD` | obrigatórias | Login no HITS (os nomes antigos `SISTEMA_*` também valem) |
| `HITS_MULTI_PROPRIEDADE` | `true` | Conta de rede: troca de hotel a cada reserva |
| `HITS_STORAGE_STATE` | `storage_state_rede.json` | Arquivo da sessão salva |
| `HITS_HEADLESS` | `false` | Navegador invisível (exige `HITS_MODO_ACOMPANHADO=false`) |
| `HITS_MODO_ACOMPANHADO` | `true` | Pausa com painel em vez de falhar |
| `HITS_SLOW_MO_MS` | `0` | Atraso entre ações (para depuração) |
| `TIMEOUT_PADRAO_MS` | `15000` | Timeout do Playwright |
| `HITS_TENTATIVAS`, `HITS_ESPERA_INICIAL_SEGUNDOS` | `3`, `10` | Retry de erros temporários |
| `HITS_DIAS_CAPTURAS` | `30` | Retenção das capturas (0 = nunca apaga) |
| `HITS_PROMOTOR` | `PILOTO TESTE` | Promotor posto em toda reserva (vazio desliga) |
| `OUTLOOK_MAILBOX_NAME`, `OUTLOOK_FOLDER_NAME`, `OUTLOOK_FOLDER_PARENT` | `Caixa centralizadora`, `B2B`, `Inbox` | Caixa e pasta lidas |
| `AUTOMACAO_COLETA_MIN`, `AUTOMACAO_INSERCAO_MIN`, `AUTOMACAO_CONFERENCIA_MIN` | `5`, `5`, `5` | Agenda (0 desliga) |
| `AUTOMACAO_CANCELAMENTO_MIN` | `5` | Cancelamento automático dos avisos (0 = só pelo botão) |
| `HITS_MOTIVO_CANCELAMENTO` | `CANCELOU A RESERVA` | Motivo escolhido no HITS ao cancelar |
| `AUTOMACAO_ROBOS_EM_PARALELO` | `false` | `true` deixa os robôs usarem o HITS ao mesmo tempo (não testado) |
| `AUTOMACAO_WEB_DB` | `./automacao.db` | Banco da interface |

Constantes que hoje estão no código e podem virar configuração: `PORTAL_HOST` (`portal.b2breservas.com.br`), `email_limit = 20`, `SESSION_HOURS = 8`, `GIRO_S = 30`, `MAX_CATEGORIAS_SEM_QUARTO = 6`, `IDADE_SEM_CAMA = 5`, `ORDEM_UPGRADE`.

---

## 10. Segurança e privacidade

- **Credenciais**: só no `.env` (fora do git). `storage_state*.json` contém cookies válidos do HITS e também fica fora do git.
- **Links**: só HTTPS, porta 443 e o host aprovado do portal, sem cookies e sem credenciais na URL; o DNS precisa resolver para um endereço público, e cada redirect é validado de novo. Se houver mais de um candidato (links ou PDFs), nada é aberto. As URLs ficam redigidas na auditoria (`[caminho e parâmetros omitidos]`), porque podem levar tokens.
- **Dados pessoais**: a tela, o log e a linha de comando mostram nome, e-mail e assunto mascarados (`privacy.py`). Os dados completos ficam no `dados_json` do registro e nos PDFs em `data/`. Capturas de tela e `.jsonl` de intervenção podem conter dados de hóspedes.
- **Rede**: o servidor não tem HTTPS (`secure=False` no cookie). Use só na rede local.
- **Escrita no HITS**: só `POST /api/coleta/inserir` ou `--criar --confirmo-escrita`. A conferência grava apenas arrumação, anexo, promotor, Segmento e Canal de origem.
- **API interna do HITS** (`api.py`): não é uma API pública e os cabeçalhos capturados são segredos. Precisa de autorização antes de qualquer uso.

---

## 11. Operação, testes e diagnóstico

### Instalação e execução

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
copy .env.example .env   # preencher
iniciar-servidor.bat     # ou: .venv\Scripts\python.exe -m uvicorn web.app:app --host 0.0.0.0 --port 8000
```

Requisitos do computador: Windows, Outlook Classic aberto com a caixa configurada, acesso ao HITS. O robô abre uma janela de navegador **nesse** computador.

Rode o servidor numa janela própria (`iniciar-servidor.bat`): se ele subir dentro de uma sessão de terminal do editor, cai quando essa sessão termina (o processo sai com código 4, sem erro no log).

**Servidor 24/7.** No computador da operação, a interface fica no ar pela tarefa agendada `AutomacaoB2B-Servidor24h`, registrada uma vez com `powershell -ExecutionPolicy Bypass -File instalar-servidor-24h.ps1`.
- A tarefa roda o `servidor-24h.ps1` ao entrar no Windows e de novo a cada 5 minutos. Se já houver um supervisor rodando, a cópia nova sai na hora.
- O supervisor consulta `/api/auth/status` a cada minuto. Se nada escuta na porta 8000, sobe o servidor; se a porta responde mas fica 5 minutos sem resposta, mata o processo e sobe de novo.
- O uvicorn roda num console próprio, minimizado. Ele não subia por `cmd /c` porque um Ctrl+C de outra janela derrubava o servidor e o supervisor juntos (saída 0xC000013A).
- Logs em `logs/`:
  - `servidor-24h.log`: subidas e quedas;
  - `servidor-erros.log`: log do uvicorn;
  - os arquivos `.anterior` guardam a execução anterior.
- Não use `iniciar-servidor.bat` com a tarefa ativa: os dois disputariam a porta.
- A tarefa só roda com o usuário logado (o robô precisa da sessão para abrir o navegador). Depois de reiniciar o Windows é preciso entrar no usuário, ou ligar o logon automático.
- Para remover: `Unregister-ScheduledTask -TaskName AutomacaoB2B-Servidor24h -Confirm:$false`.

### Testes

```powershell
.venv\Scripts\python.exe -m pytest           # 301 testes, cerca de 1 min
.venv\Scripts\python.exe -m pyflakes integrations web tests
```

Os testes trocam `robo.abrir_outlook`, `abrir_hits`, `abrir_registro` e `extrair_voucher` por versões falsas, e usam uma página Playwright falsa para o `SistemaReservas`. Nenhum teste abre o HITS ou o Outlook de verdade.

### Onde olhar quando algo der errado

| Sintoma | Onde |
|---|---|
| A reserva parou numa etapa | Aba Log (ocorrência), `detalhe` na `fila`, `data/screenshots/` |
| O robô "não fez nada" | Status no registro: `concluida`, `incerta` e `duplicada` não são tocadas de novo |
| Seletor quebrado depois de uma atualização do HITS | Captura de tela + `.jsonl` de intervenção → ajustar `selectors.yaml` |
| Divergência na conferência | Aba Conferência → "Ver campos" (tabela Campo / Voucher / Sistema / Resultado) |
| Resultado `incerta` | Procurar o localizador no HITS antes de qualquer nova tentativa |

---

## 12. Limitações conhecidas e pendências

- **Um quarto por reserva**: vouchers com várias unidades são bloqueados.
- **Só Luxo e Standard vendidos**: outras categorias vendidas são bloqueadas para escolha manual.
- **Edição pós-criação limitada**: datas, hóspedes e categoria não têm fluxo de edição mapeado. Divergência nesses campos vira "Conferir no HITS".
- **Voltar para a categoria vendida** quando abrir vaga ("Atualizar/realizar upgrade → Alterar categoria"): ainda não mapeado; depende de uma reserva de teste e de autorização para gravar.
- **Cancelamento parcial**: o robô cancela a reserva inteira; cancelar só um apartamento não está mapeado.
- **Integração pela API do HITS**: adiada. `api.py` está pronto para leitura, mas nada o usa.
- **Dependência do Windows**: Outlook COM obriga o servidor a rodar em Windows, com o Outlook aberto e um usuário logado.
- **Um navegador por vez**: os três robôs são independentes, mas se revezam no HITS. Duas sessões simultâneas na mesma conta não foram testadas.
- **Sem HTTPS** e sem trilha de quem viu o quê; o log só registra as ações.
- Mais itens em aberto em `docs/HITS/pendencias.md`.

---

## 13. Guia de migração

### 13.1 O que levar e com que cuidado

| Bloco | Acoplamento | Recomendação |
|---|---|---|
| `integrations/hits/regras.py` | nenhum (funções puras) | Levar como está, com `tests/test_regras.py` |
| `integrations/hits/config/*.yaml` | lidos por `config.py` | Levar; são o conhecimento mais caro do projeto |
| `sistema_reservas.py`, `intervencao.py`, `popups.py`, `retry.py`, `erros.py` | `config` (módulo global) | Levar; trocar o `config` global por injeção, se o sistema maior tiver o seu próprio |
| `insercao_b2b.inserir` + `registro.py` | `Registro` com SQLite próprio | Levar a lógica; trocar `Registro` por um repositório do banco novo **mantendo a mesma interface** (`obter`, `registrar`, `listar`) e os estados da 4.5 |
| `adaptador_b2b.py`, `reserva.py` | `config.HOTEIS_REDE`, `config.CAMPOS` | Levar; o cadastro de hotéis pode vir do banco do sistema maior |
| `integrations/vouchers/` | nenhum externo | Levar; é a parte mais fácil de virar um serviço isolado |
| `integrations/outlook/` | Windows + COM | Avaliar a troca por Microsoft Graph (o contrato a manter é `MensagemEmail` + `listar_emails`, `obter_mensagem`, `ler_anexos_pdf_da_mensagem`, `marcar_como_lido`) |
| `web/robo.py` | `ROBOS` em memória, uma thread por robô, trava `_HITS` | Reescrever como filas de trabalho (workers) do sistema maior, um por robô, mantendo "um navegador por vez na mesma conta" até testar sessões simultâneas |
| `web/agenda.py` | loop asyncio | Trocar pelo agendador do sistema maior |
| `web/app.py` (auth) | próprio | Trocar pelo login do sistema maior |
| `web/static/` | API desta app | Reaproveitar o layout; ligar nos endpoints novos |
| Módulos "sem uso" (seção 2) | — | Não levar |

### 13.2 Pontos de costura (já existem e facilitam)

- `robo.abrir_outlook`, `abrir_hits`, `abrir_registro` e `extrair_voucher` são fábricas trocáveis: o sistema maior pode injetar as suas implementações.
- `SistemaReservas` é um gerenciador de contexto com três métodos públicos de negócio: `criar_reserva`, `corrigir_reserva` e `conferir_reserva`. O orquestrador só depende deles e de `obter_verificacao`, `usou_fallback_*`, `motivo_fallback`, `categoria_hits` e `categoria_codigo`.
- O contrato da conferência (4.4) e os estados do registro (4.5) são independentes de tela e de banco.

### 13.3 Dados a migrar

1. `data/registro_hits.sqlite`, tabela `reservas`: **obrigatório**. É o que impede recriar reservas que já existem. Levar `localizador`, `voucher`, `status` e `dados_json`.
2. `data/vouchers/`: os PDFs que a conferência usa para reanexar. Atualizar o caminho em `dados_json.auditoria.documento.conteudo_registrado_em`, ou ajustar `Reserva.arquivo_pdf_b2b`, que só aceita arquivos dentro de `PASTA_VOUCHERS`.
3. `automacao.db`: `conferencias` (para "nunca conferidas") e `log_operacoes` (histórico). `fila` é descartável: é refeita na coleta seguinte.
4. `users`: só se o login não for substituído. Os hashes PBKDF2 são portáveis.

### 13.4 Checklist de migração

- [ ] Rodar os 301 testes no novo repositório antes de mexer em qualquer coisa.
- [ ] Manter o bloqueio por dúvida, a checagem de duplicidade antes de criar e o status `incerta` sem retry.
- [ ] Garantir que exista **um só worker com navegador por conta do HITS** (duas sessões simultâneas na mesma conta não foram testadas).
- [ ] Levar a tabela `reservas` do registro antes de ligar a inserção no ambiente novo.
- [ ] Manter credenciais e `storage_state` fora do repositório.
- [ ] Rodar `--simular` e `--verificar-duplicidade` com vouchers reais antes da primeira `--criar` no ambiente novo.
- [ ] Rever as constantes da seção 9 que hoje estão no código.
- [ ] Definir a retenção de `data/vouchers/` e `data/intervencoes/` (hoje sem limpeza).
