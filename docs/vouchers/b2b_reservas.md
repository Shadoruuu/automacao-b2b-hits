# Extração do voucher B2B Reservas

## Execução

Com Outlook Classic aberto e `.env` configurado:

```powershell
python -m integrations.outlook.main --extrair-voucher --pasta B2B
```

O comando lê até os 20 e-mails mais recentes da pasta selecionada. Processa link candidato do host aprovado `portal.b2breservas.com.br`; quando não há link candidato, pode ler exatamente um PDF anexado à mensagem selecionada. Se houver mais de um e-mail com anexos ou mais de um PDF na mensagem, interrompe para evitar escolher um documento arbitrariamente. Para restringir a uma mensagem, use `--id-email <EntryID>`. Para ler só o único e-mail não lido, use `--extrair-nao-lido --pasta B2B`. A listagem normal (`--listar-emails`) continua sem acessar links ou ler anexos.

Por padrão, o relatório mascara nomes, e-mails, CNPJ e identificadores. Em terminal local controlado, `--mostrar-dados-pessoais` exibe os campos completos para conferência.

## Fluxo técnico e limites

1. Reaproveita a leitura Outlook COM e o extrator de links já existente.
2. Faz uma requisição HTTP sem cookies, credenciais ou sessão. A allowlist é o host exato do portal; cada redirecionamento é validado e deve permanecer no mesmo host. Não altera User-Agent para se passar por navegador, não configura proxy, não repete automaticamente a requisição e interrompe em respostas HTTP não exitosas.
3. Identifica HTML, PDF, texto, imagem ou outro formato. HTML usa o parser da biblioteca padrão; PDF usa `pypdf`. Imagens são identificadas, mas ainda não passam por OCR.
3a. Quando o voucher está anexado, o Outlook salva temporariamente apenas o PDF selecionado; o programa extrai o texto localmente, remove o temporário e arquiva o conteúdo por hash em `data/vouchers/`. A auditoria conserva o nome original sanitizado e a origem `ANEXO_PDF_OUTLOOK`, para a etapa HITS poder anexar o mesmo conteúdo sem reler ou modificar o e-mail.
4. O adaptador `b2b_reservas` extrai campos por rótulos observados no documento. Valores não explicitamente encontrados permanecem nulos. O acesso a portal, autenticação, captcha e Playwright não são tentados como forma de contornar uma restrição.
5. O relatório registra status HTTP, formato, resultado da leitura, tamanho e hash SHA-256. O conteúdo recebido é preservado em `data/vouchers/`, diretório ignorado pelo Git, com nome baseado no hash; links assinados não são armazenados. Cada execução faz uma única busca, sem retries automáticos, e não grava cópias locais idênticas.

O PDF recebido como anexo no e-mail de exemplo tem um formato próprio: o contato da agência está no bloco superior; o código após “Reserva:” seguido de “Confirmada” é o número de confirmação; a categoria “LUXO” aparece sem rótulo e fica como candidata. O calendário mostra as datas sem ano; quando o check-in do assunto coincide com a primeira data do calendário, o ano é associado às datas e a regra fica registrada na auditoria. O valor médio explicitamente rotulado preenche a diária. O localizador permanece nulo se não for apresentado.

No voucher real inicial obtido por HTTP, os rótulos observados incluem “Hóspedes”, “Cliente”, “Confirmação da Reserva”, “Check-In”, “Check-Out”, “Categoria”, “Tipo Apto”, “Valor médio da Diária para o período”, “Nome para faturamento” e “CNPJ para faturamento”. O campo “Cliente” é apresentado como candidato à agência, pois não foi confirmado como sinônimo do nome de faturamento. Número de confirmação e localizador permanecem em campos distintos.

## Campos e revisão

- Check-in/check-out são normalizados em ISO e as diárias são calculadas pela diferença entre as datas.
- Categoria e descrição (por exemplo, metragem) ficam separados do tipo original do apartamento. Código como `SGL` é preservado sem converter em configuração de camas.
- A seção de hóspedes informa quantidade e nomes quando disponíveis. Para uma pessoa, a preparação do quarto usa `CASAL` e a observação inclui `SINGLE`. Para duas pessoas, usa `TWIN` por padrão; se o voucher especificar `CASAL`, troca para `CASAL` e reflete essa composição na observação.
- `hits.observacao_hits` é montada no formato `SGL/TWIN/CASAL + categoria + diária`, `B2B (número de confirmação)`, modalidade de pagamento, `NF CONFORME VOUCHER` e `ESTACIONAMENTO COM CUSTO` (sempre, logo abaixo da NF, cobre o voucher ou não; `pagamento.estacionamento_com_custo` continua registrando se o voucher menciona a cobrança).
- Instruções em despesas autorizadas, itens de faturamento, forma de pagamento e observação são registradas em `pagamento`, sem preencher `hits.observacao_hits`. “Debitar no cartão” classifica como `CV`; “faturado” como `FATURADO` e preserva o CNPJ da empresa; “pagamento direto” como `PAGAMENTO_DIRETO`. `hits.empresa_cnpj` é sempre o CNPJ da agência, do bloco "Reservado por", em qualquer modalidade, inclusive `FATURADO`. O CNPJ sob o rótulo `Empresa` ("Reservado para") fica registrado só em `pagamento.empresa_cnpj`.
- Apenas o rótulo explícito de valor médio/diária preenche `valor_diaria`. Valor total não é dividido nem transformado em diária.
- CNPJ é normalizado para letras/dígitos e o original permanece em `agencia.cnpj_original`/auditoria. Nome e CNPJ sob faturamento são preservados nesses campos; qualquer CNPJ fora desse contexto não é atribuído automaticamente à agência.
- E-mails que coincidem com o domínio do remetente do hotel são excluídos do contato da agência. A seleção de e-mail por domínio compatível com nome de faturamento fica registrada como regra de origem; opções sem correspondência permanecem ambíguas.
- `localizador` fica nulo se não for apresentado. Para validação da referência da reserva, o número de confirmação pode suprir o localizador quando este estiver ausente. O status permanece `AGUARDANDO_VALIDACAO` enquanto outros campos obrigatórios estiverem pendentes; não há etapa de inserção no HITS.

