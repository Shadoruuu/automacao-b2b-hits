# Navegação do HITS — Reservas

## Referência de navegação da inserção
O diretório `mapeamento-hits-insercao` declara mapeamento ao vivo no HITS entre julho e novembro de 2026:

1. Login SSO via URL configurada em `SISTEMA_URL` (domínio mencionado: `susceptor.apphotel.one`). Campos `#Email`, `#Password`; botão `button[type='submit']:has-text('Login')`; sinal pós-login `role=link[name='menu']`.
2. Conta de rede chega a “Select brand” e seleciona hotel/unidade. A fonte relata variação/inconsistência de acentuação e usa comparação sem acentos; ainda assim, conferir visualmente o hotel ativo.
3. Menu → “Reserva” → “Reservas”; abrir nova reserva com `#btn_new_reservation`.

Estado: **OBSERVADO segundo o material de origem**. Não é login atual validado neste projeto.

## Divergência com o piloto de Governança
`HITS_MIGRATION.md` descreve `login.hitspms.net`, callback OIDC em `trihoteis.hitspms.net` e app `trihoteis.hitspms.net`. O mapeamento de inserção descreve landing SSO em `susceptor.apphotel.one` e configuração via `SISTEMA_URL`. São referências de projetos/fluxos diferentes; não unificar domínios nem parâmetros de autenticação sem confirmar tenant e código em uso.

## Navegação da busca e edição
A referência entra pela listagem, usa filtro “Mais” → “Localizador do canal” para prevenir duplicidade, e filtro “Voucher” para localizar uma reserva existente. Ao abrir, a URL termina em `reservations/<voucher>/edit`, mas a navegação pode levar até 15 segundos; o código verifica o voucher no cabeçalho antes de continuar.

Seletores/textos detalhados estão em `integrations/hits/config/selectors.yaml` (movido de `mapeamento-hits-insercao/config/` em 2026-12-03). Trate-os como evidência de origem com data, não como seletores automaticamente aprovados para automação neste projeto.

## Inventário de unidades visível na conta (observação ao vivo — 2026-11-30)
A tela “Select brand” apresentou 24 cartões, e a navegação sequencial alcançou a área/controle de observações de uma reserva em cada unidade sem salvar alterações:

1. TRI HOTEL CHAPECÓ
2. TRI HOTEL & FLAT CAXIAS
3. TRI HOTEL ANTONIO PRADO
4. TRI HOTEL BENTO GONÇALVES
5. TRI HOTEL CANELA
6. TRI HOTEL CENTRO CHAPECO
7. TRI HOTEL EXECUTIVE BRUSQUE
8. TRI HOTEL EXECUTIVE CAXIAS
9. TRI HOTEL EXECUTIVE CRICIUMA
10. TRI HOTEL EXECUTIVE LAJEADO
11. TRI HOTEL EXECUTIVE OSORIO
12. TRI HOTEL EXECUTIVE SANTA MARIA
13. TRI HOTEL FLORIANOPOLIS
14. TRI HOTEL GUAIBA
15. TRI HOTEL LAJEADO
16. TRI HOTEL PRAIA GRANDE
17. TRI HOTEL PREMIUM CRICIUMA
18. TRI HOTEL PREMIUM ITAPEMA
19. TRI HOTEL SMART CAXIAS
20. TRI HOTEL SMART CHAPECÓ
21. TRI HOTEL SMART SANTA MARIA
22. TRI HOTEL SÃO JOÃO BATISTA
23. TRI HOTEL VITTORIA BENTO
24. TRI HOTEL XANXERE

A lista `mapeamento-hits-insercao/config/hoteis_rede.yaml` continha 23 unidades e não listava TRI HOTEL GUAIBA. A lista do HITS é a observação mais recente da sessão; reconfirmar inclusão e identidade interna antes de alterar qualquer catálogo/configuração. A grafia acima segue os IDs/cartões mostrados.

Atualização de 2026-12-26: o usuário confirmou o Guaíba na operação, e ele entrou em `integrations/hits/config/hoteis_rede.yaml` como "Tri Hotel Guaiba" (IdProperty 34, sem taxa de estacionamento). Com isso entra no Crédito, no robô B2B e na conferência.
