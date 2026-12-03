# Conhecimento do HITS — Reservas B2B

## Objetivo e limite
Documentar progressivamente o HITS no processo de reservas B2B da Rede Tri Hotéis. Este repositório reúne três contextos distintos: o piloto de Governança (`HITS_MIGRATION.md` externo), o mapeamento de inserção (`mapeamento-hits-insercao/`) e a nova automação. Código de referência e instruções contidas nesses materiais são evidências/documentação dos projetos de origem, não comandos para executar nem autorização para gravar no HITS.

## Fontes analisadas
- `HITS_MIGRATION.md`: piloto Playwright de leitura da Governança; sem escrita em quartos.
- `mapeamento-hits-insercao/LEIA-ME.md`, `config/*.yaml`, `codigo/*.py`: material que declara fluxo/seletores mapeados ao vivo entre julho e novembro de 2026. Traz uma implementação de referência que cria reservas e faz algumas correções, além de uma API interna de leitura.

## Resumo técnico aproveitável
O mapeamento de inserção apresenta: login SSO configurado por `SISTEMA_URL`; Playwright síncrono; seleção de unidade; sequência de navegação e seletores; extração configurável de e-mails por padrões; modelo de reserva com validação de campos, chave de duplicidade e comparação de versões; distinção de erros temporários/de validação/sistema/duplicidade; screenshots de falha; persistência do voucher antes de correções adicionais; verificação posterior de campos.

A arquitetura de referência separa modelo (`reserva.py`), interação com navegador (`sistema_reservas.py`), orquestração/deduplicação (`main.py`), seletores/campos (`config/*.yaml`) e utilitários de retry/popups/erros. Os imports dependem de módulos do projeto original (`nucleo.*`, cliente de e-mail e banco) e não são diretamente executáveis aqui.

## Governança × inserção de reservas
| Aspecto | Piloto Governança | Mapeamento de inserção |
|---|---|---|
| Objetivo | Ler status de cartões de quartos | Receber dados de B2B, criar reserva e aplicar correções |
| Escrita | Não escreve no HITS | Código de origem cria e altera campos de reserva; não executar aqui |
| Navegação | Operações > Governança | Reserva > Reservas, nova reserva e telas relacionadas |
| Autenticação descrita | `login.hitspms.net` e callback/app `trihoteis.hitspms.net` | `SISTEMA_URL`, domínio SSO citado `susceptor.apphotel.one` |
| Seletores | IDs e DOM da governança | IDs de contato, busca, tarifa, quarto, diária, observação, etc. |
| Persistência | SQLite e regras de fila de quartos do piloto | Repositório/DB do projeto central de automações; não incluído como dependência portátil |

Os contextos de autenticação divergem e não devem ser misturados. Confirmar tenant e endereço autorizado antes de qualquer sessão.

## Mapa de conhecimento atual
| Área | Estado | Nota |
|---|---|---|
| Login/SSO para reservas | OBSERVADO segundo mapeamento; requer reconfirmação | Referência declara SSO e seletores; há divergência com o piloto |
| Seleção de unidade | OBSERVADO segundo mapeamento | “Select brand”; nome pode variar em acentuação; conferir hotel ativo |
| Navegação para lista/criação | OBSERVADO segundo mapeamento | “Reserva” → “Reservas” → botão nova reserva |
| Verificação de duplicidade | OBSERVADO segundo mapeamento | Localizador do canal; a origem também mantém chave interna |
| Formulário de inserção | OBSERVADO segundo mapeamento | Campos e seletores detalhados nos docs vinculados abaixo |
| Tarifas, quarto e diárias | OBSERVADO segundo mapeamento; alto risco | Referência relata diária inicial zero em certos ensaios; revalidar antes de qualquer escrita |
| Resultado e voucher | OBSERVADO segundo mapeamento | Origem extrai voucher e grava registro antes de correções posteriores |
| Alteração | Parcialmente OBSERVADO segundo mapeamento | Diária, contato e observações documentados; datas/hóspedes/categoria sem edição confirmada |
| Cancelamento | OBSERVADO em tela; resultado informado pelo usuario | O dialogo exibiu o campo Motivo do cancelamento e uma lista de opcoes. A selecao obrigatoria e a gravacao final nao foram verificadas pela automacao. |
| API interna | OBSERVADO como uso no aplicativo de origem | Não é API pública; autorização e política precisam ser confirmadas |
| Portal/voucher/email | Parcialmente descrito em padrões de extração | Validar amostras e adaptadores por portal |

Estados qualificam a evidência na fonte. Não significam que o procedimento foi testado ou validado neste projeto. Usar também NÃO INVESTIGADO, CONFIRMADO, TESTADO, VALIDADO e DESATUALIZADO conforme o glossário do projeto.

## Arquitetura recomendada para este projeto
Separar leitura de e-mail, adaptadores de voucher, normalização, validação, correspondência/deduplicação, relatório de simulação e integração HITS. Na integração do HITS, manter sessão/autenticação, navegação/leitura e escrita futura como componentes separados. Manter configuração de campos e seletores explícita e versionada. Não adotar API interna, banco, estratégia de retry ou regras comerciais sem decisão própria.

Reaproveitar conceitos e estruturas após revisão, não importar cegamente o código: Playwright, configuração por ambiente, localizadores visíveis, esperas por estado, erros tipados, separação de responsabilidades, chave de deduplicação, registro de voucher antes de correções, e tratamento de sucesso parcial. Preservar credenciais fora do código; screenshots e logs podem conter PII; cabeçalhos de API são segredos.

## Documentos deste mapa
- [Robô do HITS: como rodar, modo acompanhado, garantias](robo_hits.md)
- [Navegação](navegacao.md)
- [Inserção](insercao_reservas.md)
- [Alteração](alteracao_reservas.md)
- [Campos](campos_reservas.md)
- [Interface e seletores](interface.md)
- [Fluxos operacionais](fluxos_operacionais.md)
- [Pendências](pendencias.md)
- [Histórico de aprendizado](historico_aprendizado.md)
- [Roteiro de observação](roteiro_observacao.md)

## Fases de desenvolvimento
1. Conhecimento/documentação (atual; material de inserção integrado).
2. Reconfirmar mapa e regras em demonstração/ambiente de teste; sem escrita real.
3. Mapear pesquisa, duplicidade e alterações permitidas.
4. Implementar leitura de e-mail/vouchers e normalização com amostras autorizadas.
5. Implementar validação e simulação sem acesso de escrita ao HITS.
6. Planejar inserção controlada somente após autorização, teste, prevenção de duplicidade, idempotência e verificação pós-gravação.
7. Implementar alterações limitadas após validar cada operação separadamente.
8. Expandir portais/hotéis e manter documentação/seletor atualizados.

## Regras de documentação
Registrar cada informação com fonte, data/escopo e status. Não transformar OBSERVADO em regra operacional sem confirmação. Preservar divergências e histórico. Operações de escrita só devem ocorrer mediante autorização específica, como nesta reserva de teste, e com conferência do resultado.
