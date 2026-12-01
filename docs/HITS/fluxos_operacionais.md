# Fluxos operacionais

## Fluxo de negócio-alvo
E-mail B2B → identificar portal e hotel → obter/ler voucher → normalizar e validar → resolver campos ausentes → verificar possível duplicidade → simular/conferir → (futuro e autorizado) inserir → ler voucher gerado → completar correções necessárias → verificar e auditar.

## Evidência atual de inserção
O diretório `mapeamento-hits-insercao` documenta um fluxo de criação no HITS: login/seleção da unidade → lista “Reserva > Reservas” → busca de duplicidade pelo Localizador do canal → formulário de nova reserva → contato/empresa → disponibilidade → categoria/tarifa → apartamento → voucher → correções posteriores de diária, observação e gestor de canal. Ver `insercao_reservas.md`.

O fluxo é **OBSERVADO segundo material de referência ao vivo**, mas não está integrado ao processador Outlook/vouchers nem foi revalidado neste projeto. A referência precisa criar a reserva para obter o voucher e então corrige a diária na mesma sessão. O código de referência agora confere o valor persistido nos cartões antes de declarar a correção concluída e trata timeout após o clique final como resultado incerto, sem repetir a criação. A execução real ainda depende de validação em ambiente de teste e autorização específica.

## Entrada e normalização de dados
A referência usa `campos.yaml` com expressões regulares por portal/variação textual, requisitos por campo e conversão de datas. O modelo calcula campos ausentes, chave de deduplicação e diferenças entre mensagens sucessivas. Isso é arquitetura de referência. Não copiar chaves hash, esquema de banco ou padrões de portal sem avaliar idempotência e requisitos de auditoria.

## Duplicidade
Há duas barreiras na origem: chave interna (localizador quando presente; caso contrário, combinação de hóspede/hotel/datas) e pesquisa HITS pelo Localizador do canal antes da criação. Correspondência alternativa não deve aprovar inserção automaticamente quando houver ambiguidade. Uma falha com resultado incerto exige consulta antes de repetir.

Na criação, a pré-checagem remota usa o filtro “Localizador do canal” da unidade ativa e inclui todos os status. A automação só continua após o contador da busca estabilizar em zero; se estabilizar acima de zero, não for possível interpretá-lo ou não for possível ler os vouchers, bloqueia a criação. Sem Localizador do Canal explícito, também bloqueia. O voucher B2B analisado até agora não apresentou localizador; seu número de confirmação não será usado como substituto sem regra confirmada. Para esse caso, é preciso mapear uma busca confiável no HITS por hóspede, hotel e datas, ou fornecer o localizador antes da inserção.


## API interna citada na referência
`hits_api.py` descreve GETs internos do aplicativo para ler reserva/hotel e procurar localizador, após observar cabeçalhos de chamadas do app. Não é documentação de API pública nem especificação contratual. Cabeçalhos de autorização são credenciais temporárias: não copiar, registrar ou persistir no projeto. Preferir integração oficialmente autorizada; não automatizar captura/reuso até confirmar política, escopo e controles do fornecedor.

## Condições de parada
Hotel ambíguo; voucher incompleto/inconsistente; tarifa ou regra financeira desconhecida; correspondência possivelmente duplicada; resultado incerto após timeout; erro do HITS; tela inesperada; necessidade de CAPTCHA/MFA não atendida; ausência de autorização para a ação.
