# Fluxos operacionais

## Fluxo de negócio-alvo
E-mail B2B → identificar portal e hotel → obter/ler voucher → normalizar e validar → resolver campos ausentes → verificar possível duplicidade → simular/conferir → (futuro e autorizado) inserir → ler voucher gerado → completar correções necessárias → verificar e auditar.

## Evidência atual de inserção
O diretório `mapeamento-hits-insercao` documenta um fluxo de criação no HITS: login/seleção da unidade → lista “Reserva > Reservas” → busca de duplicidade pelo Localizador do canal → formulário de nova reserva → contato/empresa → disponibilidade → categoria/tarifa → apartamento → voucher → correções posteriores de diária, observação e gestor de canal. Ver `insercao_reservas.md`.

O fluxo é **OBSERVADO segundo material de referência ao vivo**. Não está implementado nem autorizado para execução neste projeto. Parte da correção ocorre após gravar, então falhas podem resultar em reserva criada com correções pendentes.

## Entrada e normalização de dados
A referência usa `campos.yaml` com expressões regulares por portal/variação textual, requisitos por campo e conversão de datas. O modelo calcula campos ausentes, chave de deduplicação e diferenças entre mensagens sucessivas. Isso é arquitetura de referência. Não copiar chaves hash, esquema de banco ou padrões de portal sem avaliar idempotência e requisitos de auditoria.

## Duplicidade
Há duas barreiras na origem: chave interna (localizador quando presente; caso contrário, combinação de hóspede/hotel/datas) e pesquisa HITS pelo Localizador do canal antes da criação. Correspondência alternativa não deve aprovar inserção automaticamente quando houver ambiguidade. Uma falha com resultado incerto exige consulta antes de repetir.

## API interna citada na referência
`hits_api.py` descreve GETs internos do aplicativo para ler reserva/hotel e procurar localizador, após observar cabeçalhos de chamadas do app. Não é documentação de API pública nem especificação contratual. Cabeçalhos de autorização são credenciais temporárias: não copiar, registrar ou persistir no projeto. Preferir integração oficialmente autorizada; não automatizar captura/reuso até confirmar política, escopo e controles do fornecedor.

## Condições de parada
Hotel ambíguo; voucher incompleto/inconsistente; tarifa ou regra financeira desconhecida; correspondência possivelmente duplicada; resultado incerto após timeout; erro do HITS; tela inesperada; necessidade de CAPTCHA/MFA não atendida; ausência de autorização para a ação.
