# Categorias de quarto por hotel (levantamento de 08/12/2026)

> **Escopo:** as regras de composição e as exceções por hotel descritas aqui (SINGLE, casal/twin pelo que tem mais quartos, CASAL+2 para 4 pessoas, LUXO do Canela, Smart Santa Maria só Standard) valem **só para o canal B2B** (`canal: "B2B"` nos dados da reserva). Os outros canais, que aceitam mais pessoas, entrarão pela integração com o código-mãe e terão a regra deles. O levantamento em si (que categorias cada hotel tem) serve para todos.

Levantado ao vivo, só leitura: em cada hotel, Nova reserva → busca de 1 adulto por 1 noite em 20/01/2027, sem escolher categoria. A busca esconde categorias sem vaga, então um hotel pode ter outras que não apareceram. Os números de disponíveis são daquela data e servem só de referência.

O robô identifica o tipo pelo nome (CA, TW, SGL, CA+1, TPL…), não só pelo código: os códigos variam (CALX/CAS, TWLX/TWI, CAST/CASTD, TWST/TWSTD).

- **SGL (single):** Smart Caxias, Lajeado, Florianópolis, Xanxerê, Executive Brusque (exceção: não usada). Premium Criciúma só tem SGL PNE.
- **SLIM (nunca usar):** Canela (SLIM CASAL), Lajeado (SLIM SGL, SLIM TW).
- **Arrumação SINGLE:** presente nas categorias SGL, CA e TW olhadas (Smart Caxias, Lajeado, Centro Chapecó).
- **Canela, categoria "LUXO":** tem sempre 4 camas e todas as arrumações (CASAL, CASAL+1, CASAL+2, QUADRUPLO SOLTEIRO, SINGLE, TRIPLO SOLTEIRO, TWIN); serve para qualquer composição (`CATEGORIAS_TODAS_COMPOSICOES`).
- **Smart Santa Maria:** só tem Standard; voucher de outro nível vai para a Standard com "CONFERIR CATEGORIA" na observação (`HOTEIS_SO_STANDARD`).
- **Centro Chapecó:** saiu da rede em 08/12/2026 (só tem o cadastro no HITS); fora de `hoteis_rede.yaml`, o voucher fica bloqueado.

| Hotel | Categorias (código: nome — disponíveis) |
|---|---|
| Tri Hotel Antonio Prado | CALX: LUXO CA — 44; TWLX: LUXO TW — 25; CA+1: LUXO CA+1 — 31; TPL: LUXO TPL — 15; CA+2: LUXO CA+2 — 5; TWPN: TWIN PNE — 4; CAPN: CASAL PNE — 1 |
| Tri Hotel Bento Gonçalves | CAST: CASAL STANDARD — 18; TPLS: TRIPLO SOLTEIRO SUPERIOR — 1; TWPN: TWIN PNE STD — 1; TWLX: TWIN LUXO — 11; TSLX: TRIPLO SOLTEIRO LUXO — 5; TWST: TWIN STANDARD — 3; CASP: CASAL SUPERIOR — 24; C+1P: CASAL + 1 SUPERIOR — 14; CAPN: CASAL PNE STD — 1; CALX: CASAL LUXO — 34; C+1S: CASAL + 1 STANDARD — 3 |
| Tri Hotel Vittoria Bento | PNE: CASAL PNE — 1; TWLX: TWIN LUXO — 19; C+2L: CASAL + 2 LUXO — 3; CALX: CASAL LUXO — 84 |
| Tri Hotel Canela | SLIM: SLIM CASAL — 2; C+1S: STANDARD CA+1 — 113; LUXO: LUXO — 15; C+2S: STANDARD CA+2 — 22; CAST: STANDARD CA — 1; MAST: SUITE MASTER — 3 |
| Tri Hotel Executive Caxias | EXEC: SUITE EXECUTIVA — 1; TWLX: LUXO TW — 2; CASP: SUPERIOR CA — 21; CAST: STANDARD CA — 52; TWST: STANDARD TW — 8; CALX: LUXO CA — 18; CA+2: SUPERIOR CA+2 — 10; SUIT: SUITE TEMATICA — 2; TWSP: SUPERIOR TW — 22; PNE: LUXO CA PNE — 1 |
| Tri Hotel & Flat Caxias | CALX: LUXO CA — 21; TWLX: LUXO TW — 6; SUP: SUPERIOR CA — 14; CA+1: SUPERIOR CA+1 — 3; PNE: CASAL PNE + 1 — 1; CA+2: CASAL SUPERIOR + 2 — 2; CAL+: LUXO CASAL + 1 — 4 |
| Tri Hotel Smart Caxias | CALX: LUXO CA — 17; TWLX: LUXO TW — 20; CA+1: LUXO CA+1 — 11; TPL: LUXO TPL — 3; PNE: TWIN PNE — 1; SGL: LUXO SGL — 1 |
| Tri Hotel Executive Lajeado | CALX: LUXO CA — 76; TWLX: LUXO TW — 6; PNE: CASAL PNE — 2 |
| Tri Hotel Lajeado | SGST: STANDARD SGL — 4; CAST: STANDARD CA — 3; C+1S: STANDARD CA+1 — 25; TPLS: STANDARD TPL — 4; CALX: LUXO CA — 9; TWLX: LUXO TW — 9; C+1L: LUXO CA+1 — 24; SUP: SUPERIOR CASAL — 15; SU+1: SUPERIOR CA+1 — 5; SGSL: SLIM SGL — 1; TWSL: SLIM TW — 12; TPL: LUXO TPL — 6; TWPN: TWIN PNE — 1 |
| Tri Hotel Executive Osorio | CAS: LUXO CA — 55; TWI: LUXO TW — 20; CA+1: LUXO CA+1 — 10; TPL: TRIPLO SOLT — 4; PNE: PNE CA — 10 |
| Tri Hotel Executive Santa Maria | C+1L: CASAL + 1 — 4; CALX: CASAL LUXO — 72; TPLS: TRIPLO SOLTEIRO — 1; PNE: CASAL PNE — 2; TWLX: TWIN LUXO — 11 |
| Tri Hotel Smart Santa Maria | CAST: CASAL STANDARD — 53; PNE: CASAL PNE — 4; TWST: TWIN STANDARD — 38 |
| Tri Hotel Executive Brusque | PNE: SUPERIOR CASAL PNE — 2; CALX: LUXO CA — 57; SGL: LUXO SGL — 1; CSUP: SUPERIOR — 6; C+1L: LUXO CA+1 — 2; SUIT: SUITE MASTER — 1; TWLX: LUXO TW — 8 |
| Tri Hotel Chapecó | CAS: LUXO CA — 88; TWI: LUXO TW — 14; PNE: PNE CA — 4; TPL: TRIPLO SOLT — 9; CA+1: LUXO CA+1 — 28; SUIT: SUITE — 4; FL+2: FLAT CA+2 — 1; FLAT: FLAT CA — 15; FL+1: FLAT CA+1 — 3 |
| ~~Tri Hotel Centro Chapeco~~ (fora da rede) | CAST: STANDARD CA — 28; TWST: STANDARD TW — 15; CA+2: STANDARD CA+2 — 2; QDP: STANDARD QDP — 1; PNE: PNE TWIN — 2 |
| Tri Hotel Smart Chapecó | CALX: LUXO CA — 29; TWLX: LUXO TW — 31; TPL: LUXO TPL — 3; CA+1: LUXO CA+1 — 2; CA+3: LUXO CA+3 — 1; QDP: LUXO QDP — 1; PNE: CASAL PNE — 2 |
| Tri Hotel Executive Criciuma | CAST: STANDARD CA — 4; TWST: STANDARD TW — 4; CALX: LUXO CA — 44; TWLX: LUXO TW — 5; TPL: LUXO TPL — 4; CA+1: LUXO CA+1 — 11; SUP: SUPERIOR CA — 1; PNE: SUPERIOR PNE CASAL — 1; SULX: SUITE LUXO CASAL — 2; SUEX: SUITE EXECUTIVE CASAL — 1 |
| Tri Hotel Premium Criciuma | PNE1: STANDARD SGL PNE — 4; CAST: STANDARD CA — 18; TWLX: LUXO TW — 13; CALX: LUXO CA — 61; SUP: SUPERIOR CA — 14; SUIT: SUITE CA — 1; PNE: LUXO CA PNE — 3 |
| Tri Hotel Florianopolis | C+1S: STANDARD CA+1 — 12; SGST: STANDARD SGL — 4; TWST: STANDARD TW — 3; TPST: STANDARD TPL — 4; C+2S: STANDARD CA+2 — 1; CAST: STANDARD CA — 2; PNE: LUXO TW PNE — 1; C+1L: LUXO CA+1 — 20; TPLX: LUXO TPL — 5; TWLX: LUXO TW — 7; CALX: LUXO CA — 4 |
| Tri Hotel Premium Itapema | CAS: LUXO CA — 87; PNE: PNE DOUBLE — 8; SUP: SUPERIOR — 5; MAST: SUITE MASTER — 1; TWI: LUXO TW — 22 |
| Tri Hotel São João Batista | CAS: LUXO CA — 44; TWI: LUXO TW — 14; CA+1: LUXO CA+1 — 3; TPL: TRIPLO SOLT — 2; PNE: PNE CA+1 — 1 |
| Tri Hotel Xanxere | SGST: STANDARD SGL — 10; CAST: STANDARD CA — 7; TWST: STANDARD TW — 14; CALX: LUXO CA — 17; TWLX: LUXO TW — 15; TPL: STANDARD TPL — 1; CA+2: SUPERIOR CA+2 — 1; SUP: SUPERIOR CASAL — 2 |
| Tri Hotel Praia Grande | SU+2: CASAL + 2 SUPERIOR — 2; C+1S: CASAL + 1 STANDARD — 24; C+3S: CASAL + 3 STANDARD — 2; SU+3: CASAL + 3 SUPERIOR — 2; C+2S: CASAL + 2 STANDARD — 2; CALX: CASAL LUXO — 23; SU+1: CASAL + 1 SUPERIOR — 9; TWST: TWIN STANDARD — 3; TPST: TRIPLO SOLTEIRO — 2; C+3L: CASAL + 3 LUXO — 1; CSUP: CASAL SUPERIOR — 1; C+1L: CASAL + 1 LUXO — 25; CAST: CASAL STANDARD — 14; CAPN: CASAL STANDARD PNE — 3; C+2L: CASAL + 2 LUXO — 2 |
