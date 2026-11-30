# Roteiro de observação — módulo de reservas HITS

Use este roteiro durante uma demonstração autorizada do HITS. Registre apenas o que foi efetivamente visto. Não avance por ações que salvem, alterem ou cancelem uma reserva real. Se a tela exigir uma confirmação final para revelar o próximo passo, pare e registre a pendência.

## Registro da sessão

- Data/hora:
- Ambiente (teste/homologação/produção, se conhecido):
- Hotel selecionado e evidência visual:
- Perfil/permissões (sem registrar credenciais):
- Versão ou identificação da interface, se disponível:
- Pessoa que demonstrou / fonte da informação:
- Capturas autorizadas e local protegido onde foram guardadas:

## A. Login e seleção do hotel

| Passo | Ação observada | Texto/elemento visível | Resultado | Estado do conhecimento | Dúvidas |
|---|---|---|---|---|---|
| Login | | | | | |
| Etapa adicional de autenticação | | | | | |
| Seleção do hotel | | | | | |
| Confirmação do hotel ativo | | | | | |

Não registrar senha, token, URL com query sensível, cookies, código MFA ou dados de sessão.

## B. Navegação até reservas

| Ordem | Menu/tela observada | Rótulo literal | Como se chegou | Evidência | Estado |
|---|---|---|---|---|---|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |

Anotar caminhos alternativos, menus recolhidos, carregamentos, novas abas, modais, alertas e comportamento de voltar. Não reutilizar caminhos da Governança sem observação direta.

## C. Pesquisa de reservas (observar antes de qualquer escrita)

| Item | Observação |
|---|---|
| Campos de busca e rótulos literais | |
| Filtros e formatos aceitos | |
| Como resultados são apresentados | |
| Dados que distinguem reservas semelhantes | |
| Paginação/limites/estado sem resultados | |
| Como abrir e retornar ao detalhe | |
| Alertas e mensagens de erro | |

Não abrir nem alterar registro real sem autorização operacional específica. Se dados reais aparecerem em captura, proteger ou ocultar antes de compartilhá-la.

## D. Formulário de nova reserva (somente observar)

Para cada campo observado, preencher uma linha em `campos_reservas.md` com:

| Rótulo literal | Tipo/controle | Obrigatório? (evidência) | Formato/regra observada | Condição/dependência | Origem candidata | Estado |
|---|---|---|---|---|---|---|
| | | | | | | |

Registrar também a ordem das etapas, valores padrão visíveis (sem assumir que são regras), listas de seleção, campos que aparecem condicionalmente, validações e erros. Não preencher nem confirmar uma reserva real para investigar o formulário.

## E. Confirmação e resultado

- A confirmação final foi apenas demonstrada ou acionada? (não acionar em produção)
- Que mensagem/tela sugere sucesso?
- Qual identificador fica disponível?
- Como se verifica que o registro persistiu?
- Há risco de duplo clique, timeout ou resultado incerto?
- Qual evidência ainda falta para confirmar a gravação?

Marcar como **OBSERVADO** quando visto na interface; **CONFIRMADO** quando validado por responsável/documentação; **TESTADO** somente em ambiente de teste; **VALIDADO** após operação controlada autorizada. Registrar divergências no histórico antes de atualizar qualquer regra.

## F. Fechamento da sessão

- Novas descobertas a registrar:
- Divergências com documentação anterior:
- Itens que continuam não investigados:
- Próxima demonstração necessária:
- Confirmar que não houve gravação, alteração ou cancelamento:
