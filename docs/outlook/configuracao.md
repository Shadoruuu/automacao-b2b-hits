# Outlook Classic: pasta piloto B2B

## Escopo

O leitor usa Outlook Classic por COM (`pywin32`) e acessa somente a caixa configurada, a Caixa de Entrada e a pasta filha configurada. Lista no máximo os 20 e-mails mais recentes e lê remetente, assunto, data, ID, indicador de anexos e os corpos texto/HTML em memória para extrair links. Não baixa anexos, não abre links e não modifica mensagens, incluindo estado de leitura, movimentação ou exclusão.

## Pré-requisitos

- Windows com Outlook Classic instalado e perfil já configurado para a caixa centralizadora.
- Outlook Classic deve estar aberto no mesmo usuário e sessão do terminal, com o perfil carregado.
- Python 3.10 ou superior e dependências instaladas no ambiente virtual do projeto.

O Outlook novo não expõe este modelo COM. Se o perfil ou a caixa não estiver disponível, o comando encerra com erro legível; não inicia outra instância e não usa Graph como alternativa.

## Configuração

No `.env` local, configure o nome da caixa como aparece na lista de caixas do perfil:

```dotenv
OUTLOOK_MAILBOX_NAME=Caixa centralizadora
OUTLOOK_FOLDER_NAME=B2B
OUTLOOK_FOLDER_PARENT=Inbox
```

Os nomes de pasta ficam centralizados nessa configuração. `OUTLOOK_FOLDER_PARENT` começa em `Inbox`; o leitor percorre somente o caminho declarado e procura o nome configurado como pasta filha direta do pai. Ele não varre pastas irmãs.

## Comando do piloto

```powershell
python -m integrations.outlook.main --listar-emails --pasta B2B
```

O parâmetro `--pasta` substitui o nome piloto configurado para aquela execução. Sem ele, usa `OUTLOOK_FOLDER_NAME`. A saída é JSON Lines, um objeto por mensagem, com remetente, assunto, data, ID original, `links_count`, destinos encontrados, domínios, indicação heurística `possible_voucher` e `has_attachments`, seguido do total listado. O nome, o endereço e possíveis dados pessoais no assunto são mascarados; query string, fragmento e segmentos de caminho longos de URLs também são omitidos na saída. O corpo completo não é impresso nem salvo.

Se `B2B` não existir diretamente sob a Caixa de Entrada, o comando informa que a pasta precisa ser criada ali. Se `OUTLOOK_MAILBOX_NAME` não corresponder a uma caixa do perfil, o erro mostra os nomes disponíveis para corrigir a configuração. Se houver mais de uma correspondência, o leitor não escolhe uma caixa arbitrariamente.

## Expansão futura para hotéis

O caminho pai é configurável e pode ser aninhado. Para selecionar futuramente uma pasta de hotel dentro de `B2B`, configure `OUTLOOK_FOLDER_PARENT=Inbox/B2B` e `OUTLOOK_FOLDER_NAME=<nome do hotel>`. Cada execução continua limitada a uma pasta terminal específica; não percorre as 23 pastas automaticamente.

## Limites desta etapa

- A extração identifica `href`, `data-href`, `formaction`, `action`, URLs textuais e URLs literais em `onclick`; nenhum JavaScript é executado.
- Links malformados são reportados como malformados, sem tentativa de correção ou acesso.
- Endereços completos ficam apenas em memória durante a extração. A saída mascara parâmetros/fragmentos e caminhos longos que possam conter tokens.
- `--listar-emails` não abre links nem lê anexos. No modo de extração, se a mensagem selecionada não tiver link candidato autorizado, somente anexos PDF dessa mensagem são lidos em arquivo temporário, removido ao final; PDFs não são executados nem enviados a serviços externos.
- Links de domínios não autorizados nunca são abertos. A leitura continua sem gravação no HITS.

