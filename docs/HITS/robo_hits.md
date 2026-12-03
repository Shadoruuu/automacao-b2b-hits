# Robô do HITS (`integrations/hits/`)

Pacote que leva um voucher B2B até uma reserva no HITS. Herdado do mapeamento de inserção (`mapeamento-hits-insercao/`), reorganizado em 2026-12-03 para rodar neste projeto.

## Peças

| Arquivo | Papel |
|---|---|
| `insercao_b2b.py` | Comando: voucher → simulação / verificação de duplicidade / criação |
| `adaptador_b2b.py` | Converte o voucher extraído em `Reserva` e decide o que **bloqueia** a gravação |
| `sistema_reservas.py` | Robô Playwright: login, troca de hotel, duplicidade, criação, correção |
| `regras.py` | Regras puras (categoria, ocupação, valores, observação, leitura de cards), testáveis sem navegador |
| `intervencao.py` | Modo acompanhado: pausa com painel na página e gravação das ações manuais |
| `registro.py` | SQLite em `data/registro_hits.sqlite`: o que já foi feito por localizador |
| `api.py` | Leitura pela API interna do HITS (não usada no fluxo; ver pendência 9) |
| `config.py`, `config/*.yaml` | `.env` + seletores, campos e catálogo de hotéis |

## Como rodar

```powershell
# 1. Só leitura local: mostra o que seria gravado e o que bloqueia (não abre o HITS)
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --simular --arquivo data\vouchers\<arquivo>.pdf
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --simular --pasta B2B --id-email <EntryID>

# 2. Abre o HITS (janela visível) e só pesquisa o Localizador do Canal
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --verificar-duplicidade --arquivo <pdf>

# 3. Grava no HITS: exige a confirmação explícita
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --criar --confirmo-escrita --arquivo <pdf>
```

Saída: `0` ok, `3` bloqueada (nada foi aberto/gravado), `4` erro. Testes: `.venv\Scripts\python.exe -m pytest`.

## Bloqueios (nada é gravado)

Voucher cancelado; campo obrigatório ausente ou ambíguo no voucher; sem número de confirmação; hotel fora de `hoteis_rede.yaml`; mais de 1 quarto; moeda diferente de BRL; sem e-mail de contato; composição CASAL/TWIN indefinida; valor total indeterminável. Quando só há diária, o total é diária × noites e isso aparece como aviso.

## Modo acompanhado (padrão)

Com a janela visível (`HITS_HEADLESS=false`, padrão) e `HITS_MODO_ACOMPANHADO=true` (padrão), uma etapa que falha **não derruba o teste**:

1. aparece um painel laranja no canto da página do HITS com a etapa, o erro e "O que fazer";
2. o terminal mostra `### INTERVENÇÃO MANUAL ### etapa=...`;
3. a pessoa resolve na tela e escolhe **Fiz a etapa — seguir**, **Arrumei a tela — repetir etapa** ou **Cancelar teste**;
4. cliques, campos alterados e Enter/Esc/Tab feitos durante a pausa são gravados em `data/intervencoes/<data>_<etapa>.jsonl` (id, name, ng-click, texto do elemento; senha sempre mascarada).

Essas gravações são a base para automatizar o que hoje precisa de mão humana: atualizar seletores em `config/selectors.yaml` ou criar um passo novo. Podem conter dados de hóspedes (valores digitados); ficam em `data/`, fora do Git.

Etapas que **não** aceitam "seguir": `duplicidade` (sem ela não se sabe se a reserva já existe), `categoria` e `voucher`. A etapa `apartamento` **não** aceita "repetir": o clique de confirmação pode já ter criado a reserva.

## Garantias contra reserva duplicada

- Antes de criar, pesquisa o Localizador do Canal no HITS (todos os status) e só segue com o contador estável em zero.
- O voucher vai para o registro local assim que a reserva existe; uma nova execução do mesmo localizador só **retoma a correção**.
- Erro depois do clique de confirmação do apartamento vira estado `incerta`: nunca é retomado automaticamente; conferir no HITS.
- A observação não é gravada duas vezes: antes de gravar, procura uma observação que já contenha a linha com o localizador.

Estados do registro: `criada`, `concluida`, `correcao_pendente`, `incerta`, `duplicada`, `bloqueada`, `erro`.

## Validado ao vivo (2026-12-03, somente leitura)

Login em `login.hitspms.net` (`#Email`, `#Password`, botão "Login"), escolha de hotel da conta de rede, troca de unidade e pesquisa de duplicidade pelo Localizador do Canal: rodou sem intervenção, em ~25 s.

Primeira criação ao vivo (2026-12-03, voucher 25541608 → HITS 763635, Tri Hotel Xanxerê): troca de hotel, duplicidade, Empresa pelo CNPJ, criação, observação, Gestor de Canal e anexo do PDF automáticos. Uma intervenção: retirar a taxa de estacionamento (agora automatizada).

## Ainda não validado ao vivo

- Retirada automática da taxa de estacionamento (gravada a partir da intervenção; roda dentro da etapa `diaria`, antes de conferir o total).
- Reserva com mais de uma noite e reserva FATURADO.
