"""Reserva SINGLE no B2B (pedido de 2026-12-08).

Em cada nível: SGL do hotel (menos no Executive Brusque) → CASAL ou TWIN, o
que tiver mais quartos disponíveis → CASAL+1 e afins. SLIM nunca. Blocos
copiados do levantamento ao vivo dos 23 hotéis no mesmo dia.
"""
from __future__ import annotations

import pytest

from integrations.hits import regras
from integrations.hits.erros import ErroTemporario


def bloco(codigo: str, nome: str, disponiveis: int) -> str:
    return f"{codigo}\n{nome}\n2 Max.\n{disponiveis} Disponível\nA partir de\nBRL 200,00"


def escolher(blocos, nivel="STANDARD", hotel="Tri Hotel Lajeado", qtd=1, canal="B2B", **kw):
    indice, rotulo, _, motivo = regras.escolher_categoria(blocos, qtd, "", nivel_obrigatorio=nivel,
                                                          hotel=hotel, canal=canal, **kw)
    return blocos[indice].split("\n")[0], rotulo, motivo


# Tri Hotel Lajeado (tem SGL Standard e SLIM)
LAJEADO = [bloco("SGST", "STANDARD SGL", 4), bloco("CAST", "STANDARD CA", 3), bloco("C+1S", "STANDARD CA+1", 25),
           bloco("TPLS", "STANDARD TPL", 4), bloco("CALX", "LUXO CA", 9), bloco("TWLX", "LUXO TW", 9),
           bloco("C+1L", "LUXO CA+1", 24), bloco("SUP", "SUPERIOR CASAL", 15), bloco("SGSL", "SLIM SGL", 1),
           bloco("TWSL", "SLIM TW", 12), bloco("TWPN", "TWIN PNE", 1)]


def test_single_vai_para_a_sgl_do_nivel():
    assert escolher(LAJEADO)[:2] == ("SGST", "SINGLE STD")


def test_sem_sgl_compara_casal_e_twin_pelo_que_tem_mais_quartos():
    # STANDARD CA 28 × STANDARD TW 15 → casal
    centro = [bloco("CAST", "STANDARD CA", 28), bloco("TWST", "STANDARD TW", 15), bloco("CA+2", "STANDARD CA+2", 2)]
    assert escolher(centro, hotel="Tri Hotel Executive Criciuma")[:2] == ("CAST", "CASAL STD")
    # Smart Chapecó: LUXO CA 29 × LUXO TW 31 → twin
    smart = [bloco("CALX", "LUXO CA", 29), bloco("TWLX", "LUXO TW", 31), bloco("CA+1", "LUXO CA+1", 2)]
    assert escolher(smart, nivel="LUXO", hotel="Tri Hotel Smart Chapecó")[:2] == ("TWLX", "TWIN LUXO")


def test_empate_fica_com_casal():
    blocos = [bloco("TWLX", "LUXO TW", 5), bloco("CALX", "LUXO CA", 5)]
    assert escolher(blocos, nivel="LUXO", hotel="Tri Hotel Antonio Prado")[0] == "CALX"


def test_codigos_cas_twi_sao_lidos_pelo_nome():
    # Osório/Chapecó/Itapema/São João Batista: CAS "LUXO CA", TWI "LUXO TW"
    blocos = [bloco("CAS", "LUXO CA", 10), bloco("TWI", "LUXO TW", 20), bloco("CA+1", "LUXO CA+1", 10)]
    assert escolher(blocos, nivel="LUXO", hotel="Tri Hotel Chapecó")[:2] == ("TWI", "TWIN LUXO")


def test_brusque_nunca_usa_sgl():
    brusque = [bloco("CALX", "LUXO CA", 57), bloco("SGL", "LUXO SGL", 1), bloco("TWLX", "LUXO TW", 8)]
    assert escolher(brusque, nivel="LUXO", hotel="TRI HOTEL EXECUTIVE BRUSQUE")[0] == "CALX"
    assert escolher(brusque, nivel="LUXO", hotel="Tri Hotel Smart Caxias")[0] == "SGL"


def test_sem_casal_nem_twin_segue_para_casal_mais_um():
    blocos = [bloco("C+1S", "STANDARD CA+1", 113), bloco("C+2S", "STANDARD CA+2", 22), bloco("SLIM", "SLIM CASAL", 2)]
    assert escolher(blocos, hotel="Tri Hotel Canela")[:2] == ("C+1S", "CASAL +1 STD")


def test_slim_nunca_mesmo_sendo_a_unica_sgl_ou_twin():
    blocos = [bloco("SGSL", "SLIM SGL", 1), bloco("TWSL", "SLIM TW", 12), bloco("CALX", "LUXO CA", 9)]
    codigo, _, motivo = escolher(blocos)
    assert codigo == "CALX" and "ALOCADO EM LUXO" in motivo   # Standard só tinha SLIM: sobe para Luxo


def test_sgl_esgotada_ou_sem_quarto_passa_para_casal_twin():
    blocos = [bloco("SGST", "STANDARD SGL", 0), bloco("CAST", "STANDARD CA", 7), bloco("TWST", "STANDARD TW", 14)]
    assert escolher(blocos, hotel="Tri Hotel Xanxere")[0] == "TWST"
    blocos[0] = bloco("SGST", "STANDARD SGL", 10)
    assert escolher(blocos, hotel="Tri Hotel Xanxere", indisponiveis={0})[0] == "TWST"


def test_nivel_vendido_sem_nada_sobe_e_avisa():
    blocos = [bloco("CALX", "LUXO CA", 17), bloco("SGL", "LUXO SGL", 1)]
    codigo, rotulo, motivo = escolher(blocos, nivel="STANDARD", hotel="Tri Hotel Smart Caxias")
    assert (codigo, rotulo) == ("SGL", "SINGLE LUXO") and "SEM DISPONIBILIDADE EM STANDARD" in motivo


def test_pne_nunca():
    with pytest.raises(ErroTemporario):
        escolher([bloco("PNE1", "STANDARD SGL PNE", 4)], hotel="Tri Hotel Premium Criciuma", nivel="SUPERIOR")


def test_duas_pessoas_nao_mudam():
    assert escolher(LAJEADO, qtd=2)[:2] == ("CAST", "CASAL STD")


def test_fluxo_sem_nivel_vendido_tambem_nao_usa_slim():
    indice, *_ = regras.escolher_categoria([bloco("SLIM", "SLIM CASAL", 2), bloco("MAST", "SUITE MASTER", 3)], 2)
    assert indice == 1


# ----------------------------------------------- pedidos de 2026-12-08 (2)
CANELA = [bloco("SLIM", "SLIM CASAL", 2), bloco("C+1S", "STANDARD CA+1", 113), bloco("LUXO", "LUXO", 15),
          bloco("C+2S", "STANDARD CA+2", 22), bloco("CAST", "STANDARD CA", 1), bloco("MAST", "SUITE MASTER", 3)]


@pytest.mark.parametrize("qtd, esperado", [(1, "LUXO"), (2, "LUXO"), (3, "LUXO"), (4, "LUXO")])
def test_luxo_do_canela_serve_para_qualquer_composicao(qtd, esperado):
    """A LUXO do Canela tem sempre 4 camas: o robô só escolhe a arrumação."""
    codigo, _, motivo = escolher(CANELA, nivel="LUXO", hotel="Tri Hotel Canela", qtd=qtd)
    assert codigo == esperado and motivo is None


def test_luxo_sem_tipo_de_outro_hotel_continua_sem_servir():
    with pytest.raises(ErroTemporario):
        escolher([bloco("LUXO", "LUXO", 15)], nivel="LUXO", hotel="Tri Hotel Antonio Prado", qtd=2)


def test_canela_standard_continua_pela_composicao():
    assert escolher(CANELA, nivel="STANDARD", hotel="Tri Hotel Canela", qtd=2)[0] == "CAST"
    assert escolher(CANELA, nivel="STANDARD", hotel="Tri Hotel Canela", qtd=4)[0] == "C+2S"


def test_smart_santa_maria_so_tem_standard():
    blocos = [bloco("CAST", "CASAL STANDARD", 53), bloco("PNE", "CASAL PNE", 4), bloco("TWST", "TWIN STANDARD", 38)]
    codigo, rotulo, motivo = escolher(blocos, nivel="LUXO", hotel="Tri Hotel Smart Santa Maria", qtd=2)
    assert (codigo, rotulo) == ("CAST", "CASAL STD")
    assert motivo == "CONFERIR CATEGORIA - VOUCHER LUXO, O HOTEL SÓ TEM STANDARD"
    assert escolher(blocos, nivel="STANDARD", hotel="Tri Hotel Smart Santa Maria", qtd=2)[2] is None
    # Outro hotel com o mesmo cenário não desce para Standard.
    with pytest.raises(ErroTemporario):
        escolher(blocos, nivel="LUXO", hotel="Tri Hotel Antonio Prado", qtd=2)


def test_quatro_hospedes_vao_para_casal_mais_dois():
    blocos = [bloco("CALX", "LUXO CA", 9), bloco("C+2L", "CASAL + 2 LUXO", 3)]
    assert escolher(blocos, nivel="LUXO", hotel="Tri Hotel Vittoria Bento", qtd=4)[:2] == ("C+2L", "CASAL +2 LUXO")


def test_centro_chapeco_saiu_da_rede():
    from integrations.hits import config
    from integrations.hits.erros import ErroValidacao
    with pytest.raises(ErroValidacao):
        regras.resolver_hotel("TRI HOTEL CENTRO CHAPECO", config.HOTEIS_REDE)
    assert regras.resolver_hotel("TRI HOTEL CHAPECO", config.HOTEIS_REDE) == "Tri Hotel Chapecó"


def test_guaiba_e_os_santa_maria_estao_na_rede():
    """Pedido de 2026-12-26: o Crédito percorre a lista da rede; o Guaíba faltava."""
    from integrations.hits import config
    for lido, nome in (("TRI HOTEL GUAIBA", "Tri Hotel Guaiba"), ("Tri Hotel Guaíba", "Tri Hotel Guaiba"),
                       ("TRI HOTEL EXECUTIVE SANTA MARIA", "Tri Hotel Executive Santa Maria"),
                       ("TRI HOTEL SMART SANTA MARIA", "Tri Hotel Smart Santa Maria")):
        assert regras.resolver_hotel(lido, config.HOTEIS_REDE) == nome


# ------------------------------- só o canal B2B (pedido de 2026-12-08)
def test_outro_canal_nao_herda_a_regra_single_do_b2b():
    """As regras de composição são do B2B; outros canais virão pelo código-mãe."""
    assert escolher(LAJEADO, canal="")[:2] == ("CAST", "CASAL STD")       # regra antiga: casal
    assert escolher(LAJEADO, canal="OMNIBEES")[0] == "CAST"


def test_outro_canal_nao_herda_as_excecoes_de_hotel():
    with pytest.raises(ErroTemporario):
        escolher(CANELA, nivel="LUXO", hotel="Tri Hotel Canela", qtd=2, canal="")
    blocos = [bloco("CAST", "CASAL STANDARD", 53), bloco("TWST", "TWIN STANDARD", 38)]
    with pytest.raises(ErroTemporario):
        escolher(blocos, nivel="LUXO", hotel="Tri Hotel Smart Santa Maria", qtd=2, canal="")


def test_fora_do_b2b_nao_ha_limite_de_pessoas_na_escolha():
    """Sem canal B2B e sem nível vendido, 5 pessoas não param: usa a 1ª categoria
    utilizável e avisa para conferir (o código-mãe trará a regra de cada canal)."""
    blocos = [bloco("SLIM", "SLIM CASAL", 2), bloco("C+3S", "CASAL + 3 STANDARD", 2)]
    indice, _, _, motivo = regras.escolher_categoria(blocos, 5)
    assert indice == 1 and "CONFERIR CATEGORIA" in motivo


def test_adaptador_marca_o_canal_b2b(voucher_extraido):
    from integrations.hits.adaptador_b2b import adaptar
    assert adaptar(voucher_extraido, [{"nome": "Tri Hotel Smart Chapecó"}]).reserva.dados["canal"] == "B2B"



# ------------------------------ bebê não conta na arrumação (2026-12-08)
@pytest.mark.parametrize("qtd, idades, composicao, esperado", [
    ("3", [2], "CASAL", ["CASAL"]),                 # 2 adultos + bebê de 2 anos: casal, não casal+1
    ("2", [0], "", ["SINGLE"]),                     # 1 adulto + bebê
    ("3", [7], "CASAL", ["CASAL+1", "TRIPLO SOLTEIRO"]),   # criança de 7 ocupa cama
    ("3", [], "CASAL", ["CASAL+1", "TRIPLO SOLTEIRO"]),    # sem idade: na dúvida, cama
    ("4", [1, 3], "TWIN", ["TWIN"]),
])
def test_arrumacao_desconta_o_bebe(qtd, idades, composicao, esperado):
    dados = {"qtd_hospedes": qtd, "idades_criancas": idades, "tipo_quarto": composicao}
    assert regras.arrumacoes_da_reserva(dados) == esperado


def test_categoria_e_arrumacao_usam_a_mesma_conta():
    dados = {"qtd_hospedes": "3", "idades_criancas": [2], "tipo_quarto": "CASAL"}
    camas = regras.ocupantes_de_cama(dados, 3)
    assert camas == 2 and regras.arrumacoes_da_reserva(dados) == regras.arrumacoes_da_composicao(camas, "CASAL")


def test_adaptador_leva_as_idades_e_monta_a_arrumacao(voucher_extraido):
    from integrations.hits.adaptador_b2b import adaptar
    voucher = dict(voucher_extraido)
    voucher["hospede"] = {**voucher["hospede"], "quantidade_hospedes": 2, "idades_criancas": [1]}
    dados = adaptar(voucher, [{"nome": "Tri Hotel Smart Chapecó"}]).reserva.dados
    assert dados["idades_criancas"] == [1] and dados["arrumacao"] == ["SINGLE"]


@pytest.mark.parametrize("idade, camas", [(0, 2), (4, 2), (5, 2), (6, 3)])
def test_ate_5_anos_completos_nao_conta_como_cama(idade, camas):
    """Pedido de 2026-12-08: até 5 anos completos não conta; 6 conta."""
    assert regras.ocupantes_de_cama({"idades_criancas": [idade]}, 3) == camas
