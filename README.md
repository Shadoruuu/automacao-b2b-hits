# automacao-b2b-piloto
Código inicial para automação de entrada de reservas B2B. 

Cara ninguem le isso

## Leitor Outlook Classic (piloto somente leitura)

O módulo isolado `integrations.outlook` usa COM via `pywin32` para ler os corpos texto/HTML dos 20 e-mails mais recentes da pasta configurada e listar links sem acessá-los. A opção `--extrair-voucher` acessa somente um link do host B2B Reservas aprovado, extrai dados do documento e os apresenta para revisão. Não baixa anexos de e-mail, não altera mensagens nem grava no HITS. Consulte [configuração Outlook](docs/outlook/configuracao.md) e [extração B2B Reservas](docs/vouchers/b2b_reservas.md).
