# Automação B2B: Tri Hotéis

Automação da entrada de reservas B2B no HITS PMS. Os vouchers do portal B2B Reservas chegam por e-mail. A aplicação lê esses e-mails no Outlook, extrai cada voucher, cria a reserva no HITS com um robô de navegador e depois confere o que ficou gravado. A operação é feita por uma interface web interna, com login.

> **Estado:** piloto em uso na rede Tri Hotéis. A leitura dos e-mails e a conferência rodam sozinhas. A gravação no HITS só acontece quando alguém aperta o botão.

## Sumário

- [Como funciona](#como-funciona)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Configuração](#configuração)
- [Como rodar](#como-rodar)
- [Usando a interface](#usando-a-interface)
- [Linha de comando](#linha-de-comando)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Dados gerados](#dados-gerados)
- [Testes](#testes)
- [Segurança](#segurança)
- [Problemas comuns](#problemas-comuns)
- [Documentação](#documentação)

## Como funciona

```
Outlook (pasta B2B) ─▶ Coleta ─▶ Voucher extraído ─▶ Inserção no HITS ─▶ Conferência
   e-mails não lidos     só lê     link do portal       duplicidade → criação   relê o que ficou
                                   ou PDF anexado        → correção             gravado e compara
```

1. **Coleta**: lê os e-mails não lidos da pasta do Outlook e extrai o voucher de cada um, pelo link do portal ou pelo PDF anexado. Depois mostra a situação: pendente, bloqueada (com o motivo), não reconhecido, ou onde o robô parou antes. Não grava nada.
2. **Inserção**: abre o HITS neste computador. Para cada reserva, verifica se o localizador já existe, cria a reserva e corrige o que nasce errado: valor da diária, observação, Gestor de Canal, anexo do voucher e promotor. Depois confere o resultado. Quando a reserva fica concluída, o e-mail é marcado como lido.
3. **Conferência**: reabre no HITS as reservas que o robô inseriu e compara campo a campo com o voucher. Corrige sozinha o que tem caminho seguro (arrumação, anexo, promotor) e marca o resto como divergência para alguém ajustar.

As regras principais:
- **Na dúvida, bloqueia.** Um voucher com campo ausente ou ambíguo, hotel desconhecido, mais de um quarto, moeda que não é BRL ou categoria fora de Luxo e Standard não vai para o HITS.
- **Nunca cria duas vezes.** O voucher do HITS é guardado assim que a reserva existe. Uma nova execução do mesmo localizador só retoma de onde parou.
- **Categoria:** a reserva vai para a categoria vendida. Se não houver quarto nela, sobe na ordem Standard → Luxo → Superior, e a observação registra o upgrade. Nunca desce de categoria.

## Requisitos

- Windows, com o **Outlook Classic** aberto e o perfil da caixa centralizadora carregado. O Outlook novo não serve, porque não tem a interface COM.
- Python 3.10 ou mais novo.
- Acesso ao HITS PMS com uma conta de rede, que enxerga todos os hotéis.
- Navegador Chromium do Playwright. É instalado no passo abaixo.

## Instalação

```powershell
git clone <url-do-repositorio>
cd automacao-b2b
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
copy .env.example .env
```

Depois, preencha o `.env` (ver abaixo).

## Configuração

O `.env` fica na raiz do projeto e não vai para o git. O modelo é o [.env.example](.env.example).

| Variável | Obrigatória | Padrão | Para que serve |
|---|---|---|---|
| `HITS_BASE_URL` | sim | | Endereço de login do HITS |
| `HITS_USERNAME`, `HITS_PASSWORD` | sim | | Conta de rede do HITS |
| `OUTLOOK_MAILBOX_NAME` | | `Caixa centralizadora` | Caixa como aparece em Arquivo > Configurações de Conta |
| `OUTLOOK_FOLDER_NAME` | | `B2B` | Pasta lida |
| `OUTLOOK_FOLDER_PARENT` | | `Inbox` | Pasta onde a pasta lida fica |
| `HITS_PROMOTOR` | | `PILOTO TESTE` | Promotor de Vendas posto em toda reserva (vazio desliga) |
| `AUTOMACAO_COLETA_MIN` | | `10` | Leitura automática dos e-mails, em minutos (0 desliga) |
| `AUTOMACAO_CONFERENCIA_MIN` | | `60` | Conferência automática das reservas nunca conferidas (0 desliga) |
| `HITS_HEADLESS` | | `false` | Navegador invisível (exige `HITS_MODO_ACOMPANHADO=false`) |
| `HITS_MODO_ACOMPANHADO` | | `true` | Se uma etapa falhar, pausa e pede ajuda na própria tela do HITS |
| `HITS_DIAS_CAPTURAS` | | `30` | Dias que as capturas de tela de erro ficam guardadas |
| `HITS_TENTATIVAS`, `HITS_ESPERA_INICIAL_SEGUNDOS` | | `3`, `10` | Novas tentativas em falhas temporárias |

Os hotéis da rede, os seletores de tela do HITS e os campos da reserva ficam em [integrations/hits/config/](integrations/hits/config/). Um hotel novo precisa entrar em `hoteis_rede.yaml` com o nome exato do cartão na tela "Select brand" do HITS.

## Como rodar

Dê dois cliques em **`iniciar-servidor.bat`**. A janela mostra o endereço de acesso pela rede, por exemplo `http://<ip-do-computador>:8000`. Deixe essa janela aberta: fechá-la desliga o servidor.

O comando equivalente é:

```powershell
.venv\Scripts\python.exe -m uvicorn web.app:app --host 0.0.0.0 --port 8000
```

Neste computador, acesse <http://127.0.0.1:8000>. O servidor precisa rodar no computador que tem o Outlook aberto, porque o robô abre o HITS na tela desse computador.

## Usando a interface

No **primeiro acesso**, a tela pede para criar a conta ADMIN. O ADMIN cadastra os operadores na aba Equipe. As sessões expiram em 8 horas.

| Aba | O que faz |
|---|---|
| **Coleta** | "Coletar e-mails não lidos" atualiza a lista. "Inserir pendentes no HITS" insere todas as pendentes; o botão de cada linha insere só aquela. O painel mostra a etapa atual (leitura → criação → correção → conferência) e as mensagens do robô. "Parar" interrompe depois da reserva atual. A tela avisa quando a categoria alocada difere da vendida. |
| **Conferência** | Lista as reservas que o robô inseriu, com o resultado da última conferência e filtros (todas, nunca conferidas, com e sem divergência). Confere uma reserva, as selecionadas ou todas. "Ver campos" abre a tabela Campo / Voucher / Sistema / Resultado. |
| **Log** | Inserções, alterações, conferências, ocorrências e coletas, com data, reserva e quem acionou. O que a agenda roda aparece como "Automático". |
| **Equipe** | Só para o ADMIN: cadastra e exclui operadores. |

**Trabalhos automáticos:** com o servidor no ar, a leitura dos e-mails roda a cada 10 min (só lê, não insere). A cada 1 h roda a conferência das reservas que nunca tiveram uma conferência concluída; quem já foi conferida não é repassada. Se o robô estiver ocupado, o trabalho espera e roda em seguida.

**Modo acompanhado:** se uma etapa falhar, o robô pausa e mostra um painel na janela do HITS. A pessoa resolve na tela e escolhe "Seguir", "Repetir" ou "Cancelar teste". O que ela fizer fica gravado para virar automação depois.

## Linha de comando

Também é possível rodar sem a interface, uma reserva por vez:

```powershell
# Só mostra o que seria gravado e o que bloqueia (não abre o HITS)
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --simular --arquivo voucher.pdf

# Abre o HITS e só pesquisa se o localizador já existe
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --verificar-duplicidade --nao-lido

# Grava no HITS (exige a confirmação explícita)
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --criar --confirmo-escrita --id-email <EntryID>

# Só leitura do Outlook
.venv\Scripts\python.exe -m integrations.outlook.main --listar-emails
.venv\Scripts\python.exe -m integrations.outlook.main --extrair-nao-lido
```

O voucher pode vir de `--arquivo`, `--id-email`, `--nao-lido` ou `--pasta`. Códigos de saída: `0` ok, `3` bloqueada, `4` erro. Mais opções em [docs/HITS/robo_hits.md](docs/HITS/robo_hits.md).

## Estrutura do projeto

```
automacao-b2b/
├── web/                      Interface web (FastAPI)
│   ├── app.py                Login, endpoints, tarefas de fundo
│   ├── robo.py               Coleta, inserção e conferência (um trabalho por vez)
│   ├── agenda.py             Trabalhos automáticos
│   ├── banco.py              SQLite da interface (automacao.db)
│   └── static/               Tela (HTML, CSS, JS, marca)
├── integrations/
│   ├── outlook/              Leitura do Outlook Classic (COM) e escolha do voucher
│   ├── vouchers/             Download, leitura de PDF e extração do voucher B2B
│   └── hits/                 Robô do HITS (Playwright)
│       ├── insercao_b2b.py   Orquestração e linha de comando
│       ├── adaptador_b2b.py  Voucher → reserva + bloqueios
│       ├── sistema_reservas.py  Telas do HITS: criar, corrigir, conferir
│       ├── regras.py         Regras puras (categoria, valores, observação)
│       ├── registro.py       O que já foi feito por localizador
│       └── config/           Seletores, hotéis e campos (YAML)
├── tests/                    Testes (HITS e Outlook falsos)
├── docs/                     Documentação técnica e do HITS
└── iniciar-servidor.bat      Sobe a interface na rede local
```

## Dados gerados

Nada disto vai para o git:

| Caminho | Conteúdo |
|---|---|
| `automacao.db` | Usuários, sessões, lista da coleta, conferências e log |
| `data/registro_hits.sqlite` | Estado de cada localizador no HITS. **Não apague:** é o que impede o robô de criar reservas de novo |
| `data/vouchers/` | PDFs dos vouchers, usados para anexar e reanexar na reserva |
| `data/screenshots/` | Capturas de tela de erro, apagadas depois de 30 dias |
| `data/intervencoes/` | O que foi feito à mão em cada pausa do modo acompanhado |
| `storage_state_rede.json` | Sessão salva do HITS, para não refazer o login a cada reserva |

## Testes

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pyflakes integrations web tests
```

São 211 testes. Nenhum deles abre o HITS ou o Outlook de verdade: os dois são substituídos por versões falsas.

## Segurança

- Credenciais só no `.env`. A sessão salva do HITS (`storage_state*.json`) também dá acesso e fica fora do git.
- O robô só abre links HTTPS do domínio aprovado do portal B2B Reservas, sem cookies. Se um e-mail tiver mais de um link ou PDF candidato, nada é aberto.
- A tela e o log mostram nomes e e-mails de hóspedes mascarados. Os dados completos ficam só em `data/`. As capturas de tela também podem ter dados de hóspedes.
- O servidor não tem HTTPS: use só na rede interna.
- Senhas da interface guardadas com PBKDF2-SHA256; o cookie de sessão é httponly.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| A interface parou de responder | Veja se a janela do `iniciar-servidor.bat` continua aberta. Se o servidor foi iniciado por um terminal do editor, ele cai junto com esse terminal |
| "Configuração do HITS" ao inserir | Preencha `HITS_BASE_URL`, `HITS_USERNAME` e `HITS_PASSWORD` no `.env` |
| A coleta falha ao abrir o Outlook | Abra o Outlook Classic no mesmo usuário do Windows e confira `OUTLOOK_MAILBOX_NAME` |
| Reserva "Bloqueada" | Leia o motivo na linha. O voucher tem dúvida que só uma pessoa resolve; nada foi gravado |
| Reserva "Incerta — verificar no HITS" | A criação foi enviada, mas o resultado não se confirmou. Procure o localizador no HITS antes de qualquer nova tentativa |
| Reserva "Já existe no HITS" | O localizador já estava no HITS; o robô não cria outra |
| "Conferir no HITS" | Abra "Ver campos" na aba Conferência e ajuste no HITS o que estiver divergente |
| O robô travou numa tela que mudou | Veja a captura em `data/screenshots/` e ajuste o seletor em `integrations/hits/config/selectors.yaml` |

## Documentação

- [Documentação técnica completa](docs/DOCUMENTACAO_TECNICA.md): arquitetura, contratos de dados, regras de negócio, bancos e guia de migração.
- [Robô do HITS](docs/HITS/robo_hits.md): como rodar, modo acompanhado e garantias.
- [Conhecimento do HITS](docs/HITS/README.md): navegação, campos, seletores, histórico e pendências.
- [Configuração do Outlook](docs/outlook/configuracao.md)
- [Extração do voucher B2B Reservas](docs/vouchers/b2b_reservas.md)
- [Conferência de reservas (para reaproveitar em outro projeto)](docs/compartilhar/conferencia_reservas.md)
