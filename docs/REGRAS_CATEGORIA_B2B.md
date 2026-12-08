# Regras de categoria e quarto das reservas B2B no HITS

Este documento diz como uma reserva lida do voucher B2B vira uma categoria e uma arrumação no HITS PMS da rede Tri Hotéis. Ele vale **só para o canal B2B**. Outros canais aceitam mais pessoas e precisam de regras próprias. Situação em 08/12/2026.

## O que vem do voucher

| Dado | Uso |
|---|---|
| Hotel | Escolhe a unidade no HITS |
| Categoria vendida | Define o nível de partida (Standard ou Luxo) |
| Quantidade de hóspedes | Define a composição (quantas camas) |
| Composição (por exemplo "TWIN", "SOLTEIRO") | Pede quarto de camas separadas |
| Idade das crianças | Criança de até 5 anos completos não ocupa cama |

## 1. Hotel

- O nome do voucher é comparado com a lista da rede sem diferenciar acento, espaço e maiúsculas. "&" vale "e": "TRI HOTEL E FLAT CAXIAS" é o "Tri Hotel & Flat Caxias".
- Hotel fora da lista: a reserva não é criada.
- O **Tri Hotel Centro Chapecó** não faz mais parte da rede, embora ainda tenha cadastro no HITS. O voucher dele é bloqueado.

## 2. Nível de partida

| Categoria no voucher | Nível |
|---|---|
| contém LUXO | Luxo |
| contém STANDARD ou STD | Standard |
| qualquer outra (Superior, Suíte…) | reserva bloqueada, não é criada |

**Exceção:** o **Tri Hotel Smart Santa Maria** só tem Standard. Voucher de outro nível vai para a Standard, e a observação recebe `CONFERIR CATEGORIA - VOUCHER LUXO, O HOTEL SÓ TEM STANDARD`.

## 3. Quantas pessoas ocupam cama

Para escolher a categoria **e a arrumação**, valem os hóspedes do voucher menos as crianças de até 5 anos completos. Uma criança sem idade informada conta como cama.

**Limitação hoje:** os vouchers B2B recebidos até agora mostram só adultos ("Hóspedes (1 ADT)"), e o leitor do voucher ainda não extrai crianças nem idades. A conta já está pronta e passa a valer quando a idade vier nos dados da reserva (`idades_criancas`).

Exemplo: 2 adultos e um bebê de 2 anos procuram um quarto de casal.

## 4. Como ler as categorias que a busca do HITS devolve

Cada bloco da busca traz um código, um nome e a quantidade disponível. Exemplo: `CALX` / `LUXO CA` / `12 Disponível`.

**Os códigos variam de hotel para hotel** (CALX ou CAS, TWLX ou TWI, CAST ou CASTD, TWST ou TWSTD). Por isso o tipo e o nível são lidos pelo **nome**:

| Tipo | Marca no nome |
|---|---|
| SINGLE | `SGL` ou `SINGLE` |
| CASAL | `CA` ou `CASAL`, sem "+ número" |
| CASAL+1 | `CA+1`, `CASAL + 1` ou `C+1` |
| CASAL+2 | `CA+2`, `CASAL + 2` ou `C+2` |
| TWIN | `TW` ou `TWIN` |
| TRIPLO | `TPL` ou `TRIPL…` |

| Nível | Marca no nome |
|---|---|
| Standard | `STANDARD` ou `STD` |
| Superior | `SUPERIOR` |
| Luxo | nenhuma das duas, e nenhum dos nomes que ficam fora |

**Nunca são escolhidas:** PNE, SLIM (em nenhuma unidade), Suíte, Master, Flat, Executiva, Temática. Também ficam de fora as categorias com "0 Disponível" e as que abriram a lista de apartamentos vazia.

## 5. Ordem dos níveis (upgrade)

1. Procura no nível vendido.
2. Sem quarto que sirva, **sobe** um nível: Standard → Luxo → Superior.
3. **Nunca desce.** Um voucher Luxo nunca vai para a Standard (a única exceção é o Smart Santa Maria, no item 2).
4. Quando sobe, a observação recebe `UPGRADE - SEM DISPONIBILIDADE EM <vendido>, ALOCADO EM <nível> (<categoria>)`.
5. Sem nada até a Superior, a reserva **não é criada** e fica para a equipe.

## 6. Ordem dos tipos de quarto em cada nível

Em cada nível, o robô tenta os tipos na ordem abaixo e para no primeiro que tiver quarto. Se nenhum servir, passa para o nível seguinte (item 5).

### 1 pessoa (SINGLE)

1. **Categoria SGL** do hotel. Exceção: no **Tri Hotel Executive Brusque** a SGL não é usada.
2. Sem SGL: **CASAL ou TWIN, o que tiver mais quartos disponíveis** no nível. No empate, CASAL.
3. Sem casal nem twin: CASAL+1, depois TRIPLO, depois CASAL+2.

Havendo mais de uma categoria do mesmo tipo, vale a que tiver mais quartos disponíveis.

### 2 pessoas

- Composição twin (o voucher diz TWIN ou SOLTEIRO): só TWIN.
- Senão: CASAL, depois CASAL+1.
- **Casal nunca vai para quarto twin.**

### 3 pessoas

CASAL+1, depois TRIPLO.

### 4 pessoas

CASAL+2.

### 5 pessoas ou mais

Não há regra no B2B. A reserva não é criada.

### Exceção: Tri Hotel Canela, categoria "LUXO"

A categoria chamada só "LUXO" tem sempre 4 camas e serve para **qualquer composição**, de 1 a 4 pessoas. Só a arrumação muda (item 7). As outras categorias do Canela seguem a regra normal.

## 7. Arrumação

Depois de escolher a categoria, a arrumação segue a composição do voucher, contando só quem ocupa cama (item 3): a criança de até 5 anos completos não entra.

| Pessoas que ocupam cama | Arrumação |
|---|---|
| 1 | SINGLE |
| 2 | CASAL; TWIN se a composição for twin |
| 3 | CASAL+1 (ou TRIPLO SOLTEIRO); só TRIPLO SOLTEIRO se a composição for twin |
| 4 | CASAL+2 |

- Na conferência ao vivo, as categorias SGL, CASAL e TWIN olhadas tinham a arrumação SINGLE.
- A LUXO do Canela tem CASAL, CASAL+1, CASAL+2, QUADRUPLO SOLTEIRO, SINGLE, TRIPLO SOLTEIRO e TWIN.
- Se a categoria escolhida não tiver a arrumação pedida, a reserva **não é criada**. O robô para antes de confirmar a tarifa.

## 8. Resumo por hotel

Levantamento de 08/12/2026: uma busca de 1 adulto por 1 noite em cada hotel. A busca esconde categorias sem vaga, então um hotel pode ter outras categorias.

| Hotel | O que muda na regra |
|---|---|
| Smart Caxias, Lajeado, Florianópolis, Xanxerê | Têm SGL: 1 pessoa vai para a SGL do nível |
| Executive Brusque | Tem SGL, mas ela não é usada |
| Premium Criciúma | A única SGL é PNE, que nunca é usada |
| Canela | SLIM nunca; a "LUXO" serve para qualquer composição |
| Lajeado | SLIM SGL e SLIM TW nunca |
| Smart Santa Maria | Só Standard; voucher Luxo vai para a Standard, com aviso |
| Centro Chapecó | Fora da rede; voucher bloqueado |
| Os demais | Regra geral |

## 9. Exemplos

| Voucher | Hotel | Resultado |
|---|---|---|
| Standard, 1 pessoa | Lajeado | SGST (STANDARD SGL), arrumação SINGLE |
| Luxo, 1 pessoa | Smart Chapecó (29 casal, 31 twin) | TWLX (LUXO TW), arrumação SINGLE |
| Luxo, 1 pessoa | Executive Brusque | CALX (LUXO CA); a SGL é ignorada |
| Standard, 1 pessoa | Smart Caxias (sem Standard) | SGL (LUXO SGL), com aviso de UPGRADE |
| Luxo, 3 pessoas | Canela | LUXO, arrumação CASAL+1 |
| Luxo, 2 pessoas | Smart Santa Maria | CAST (CASAL STANDARD), com aviso CONFERIR CATEGORIA |
| Standard, 2 pessoas, twin | hotel sem TWIN Standard nem Luxo com vaga | sobe para a Superior; sem twin lá, a reserva não é criada |
