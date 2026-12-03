# automacao-b2b-piloto
Código inicial para automação de entrada de reservas B2B. 

Cara ninguem le isso

## Leitor Outlook Classic (piloto somente leitura)

O módulo isolado `integrations.outlook` usa COM via `pywin32` para ler os corpos texto/HTML dos 20 e-mails mais recentes da pasta configurada e listar links sem acessá-los. A opção `--extrair-voucher` acessa somente um link do host B2B Reservas aprovado, extrai dados do documento e os apresenta para revisão. Não baixa anexos de e-mail, não altera mensagens nem grava no HITS. Consulte [configuração Outlook](docs/outlook/configuracao.md) e [extração B2B Reservas](docs/vouchers/b2b_reservas.md).

## Robô do HITS (`integrations/hits/`)

Converte o voucher B2B em reserva no HITS. Por padrão abre o navegador visível em modo acompanhado: se uma etapa falhar, pausa com um painel na página e grava o que a pessoa fizer para automatizarmos depois. Escrita só com `--criar --confirmo-escrita`. Ver [robô do HITS](docs/HITS/robo_hits.md).

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m integrations.hits.insercao_b2b --simular --arquivo <voucher.pdf>
```

