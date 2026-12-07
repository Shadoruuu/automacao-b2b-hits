# automacao-b2b-piloto
Código inicial para automação de entrada de reservas B2B. 

Cara ninguem le isso

## Leitor Outlook Classic (piloto somente leitura)

O módulo isolado `integrations.outlook` usa COM via `pywin32` para ler os corpos texto/HTML dos 20 e-mails mais recentes da pasta configurada e listar links sem acessá-los. A opção `--extrair-voucher` acessa somente um link do host B2B Reservas aprovado, extrai dados do documento e os apresenta para revisão. Não baixa anexos de e-mail, não altera mensagens nem grava no HITS. Consulte [configuração Outlook](docs/outlook/configuracao.md) e [extração B2B Reservas](docs/vouchers/b2b_reservas.md).

## Interface web (`web/`)

Login no mesmo modelo da aplicação de governança: no primeiro acesso cria-se a conta ADMIN, que cadastra os operadores na aba Equipe. Usuários, fila e log ficam em `automacao.db` na raiz do projeto (fora do git).

- **Coleta**: "Coletar e-mails não lidos" lê todos os não lidos da pasta do Outlook (até 20 por vez), extrai cada voucher e mostra a situação: pendente, bloqueada (com o motivo), não reconhecido ou onde o robô parou antes. Só lê, não grava nada. "Inserir pendentes no HITS" (ou o botão de cada linha) abre o HITS **neste computador** e roda o mesmo fluxo do `--criar`, mostrando a etapa atual (leitura → duplicidade e criação → correção → conferência) e as mensagens do robô. O modo acompanhado continua valendo: se o robô pausar, a tela avisa e alguém conclui na janela do HITS. E-mail de reserva concluída é marcado como lido e sai da lista na coleta seguinte.
- **Conferência**: lista as reservas que o robô inseriu (registro em `data/registro_hits.sqlite`) e, para as selecionadas, reabre cada uma no HITS e compara com os dados do voucher guardados na criação: check-in, check-out, status, hóspedes, valor, observação, promotor (PILOTO TESTE; se faltar, põe) e se o voucher (`B2B_<localizador>_voucher.pdf`) está nos Anexos. Se o voucher faltar e o PDF estiver guardado, reanexa; sem PDF guardado (reservas inseridas antes de 07/12/2026), a falta é divergência e alguém anexa à mão. O resto só lê. Divergência deixa a reserva como "Conferir no HITS"; o detalhe campo a campo fica na tela.
- **Log**: inserções, alterações (correções feitas na conferência ou retomadas), cancelamentos, ocorrências e coletas, com data, reserva e quem acionou. O robô ainda não cancela reservas; a categoria fica pronta para quando cancelar.

- **Automático**: com o servidor no ar, a leitura dos e-mails roda sozinha a cada 10 min (só lê, não insere) e, a cada 1 h, a conferência das reservas que nunca tiveram uma conferência concluída; quem já foi conferida não é repassada. Aparece no log como "Automático"; a leitura só registra quando o resultado muda. Se o robô estiver ocupado, espera e roda em seguida. Intervalos em `AUTOMACAO_COLETA_MIN` e `AUTOMACAO_CONFERENCIA_MIN` (0 desliga).

O servidor precisa rodar no computador que tem o Outlook Classic aberto e o `.env` do HITS configurado.

```powershell
.venv\Scripts\python.exe -m uvicorn web.app:app --host 0.0.0.0 --port 8000
```

Acesse <http://127.0.0.1:8000>. Só use na rede local: o servidor não tem HTTPS.

## Robô do HITS (`integrations/hits/`)

Converte o voucher B2B em reserva no HITS. Por padrão abre o navegador visível em modo acompanhado: se uma etapa falhar, pausa com um painel na página e grava o que a pessoa fizer para automatizarmos depois. Escrita só com `--criar --confirmo-escrita`. Ver [robô do HITS](docs/HITS/robo_hits.md).

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --simular --arquivo <voucher.pdf>
```

