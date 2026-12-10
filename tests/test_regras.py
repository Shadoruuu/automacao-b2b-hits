"""Regras puras do robô do HITS (categoria, valores, observação, cards)."""
from __future__ import annotations

import pytest

from integrations.hits import regras
from integrations.hits.erros import ErroTemporario, ErroValidacao

# Blocos como o HITS devolve na busca (código \n nome \n ... preço).
STD_CA = "CASTD\nSTANDARD CA\n2 Max.\n5 Disponível\nA partir de\nBRL 200,00"
STD_TW = "TWSTD\nSTANDARD TWIN\n2 Max.\n3 Disponível\nA partir de\nBRL 200,00"
LUXO_CA = "CALX\nLUXO CA\n2 Max.\n12 Disponível\nA partir de\nBRL 20,00"
LUXO_TW = "TWLX\nLUXO TWIN\n2 Max."
LUXO_CA1 = "CA1LX\nLUXO CA+1\n3 Max."
LUXO_TPL = "TPLLX\nLUXO TPL\n3 Max."
SUPERIOR_CA = "CASUP\nSUPERIOR CA\n2 Max."
PNE = "PNE\nLUXO PNE CA\n2 Max."


class TestEscolherCategoria:
    def test_casal_prefere_standard(self):
        assert regras.escolher_categoria([LUXO_CA, STD_CA], 2) == (1, "CASAL STD", False, None)

    def test_hotel_sem_standard_usa_luxo(self):
        assert regras.escolher_categoria([SUPERIOR_CA, LUXO_CA], 1) == (1, "CASAL LUXO", False, None)

    def test_twin_pedido_pelo_tipo_de_quarto(self):
        indice, rotulo, _, motivo = regras.escolher_categoria([STD_CA, STD_TW], 2, "TWIN")
        assert (indice, rotulo, motivo) == (1, "TWIN STD", None)

    def test_casal_nunca_vai_em_twin(self):
        indice, rotulo, _, motivo = regras.escolher_categoria([LUXO_TW, SUPERIOR_CA], 2)
        assert indice == 1 and rotulo == "CASAL LUXO"
        assert motivo.startswith("CONFERIR CATEGORIA")

    def test_tres_hospedes_casal_mais_um(self):
        assert regras.escolher_categoria([LUXO_TPL, LUXO_CA1], 3)[:2] == (1, "CASAL +1 LUXO")

    def test_nunca_superior_quando_ha_basica(self):
        assert regras.escolher_categoria([SUPERIOR_CA, LUXO_CA], 2)[0] == 1

    def test_so_pne_nao_tem_o_que_escolher(self):
        with pytest.raises(ErroTemporario):
            regras.escolher_categoria([PNE], 2)

    def test_solteiro_no_tipo_pede_twin(self):
        assert regras.escolher_categoria([LUXO_CA, LUXO_TW], 2, "Double Twin (Quarto duplo de solteiro)")[1] == "TWIN LUXO"


class TestOcupacao:
    def test_bebe_nao_conta_como_cama(self):
        assert regras.ocupantes_de_cama({"idades_criancas": "2"}, 3) == 2

    def test_crianca_sem_idade_conta(self):
        assert regras.ocupantes_de_cama({"criancas": 1}, 3) == 3

    def test_sempre_sobra_um_adulto(self):
        assert regras.criancas_da_reserva({"idades_criancas": [3, 4]}, 2) == (1, [3])

    def test_noites(self):
        assert regras.calcular_noites("07/12/2026", "10/12/2026") == 3
        with pytest.raises(ErroValidacao):
            regras.calcular_noites("10/12/2026", "10/12/2026")


class TestValores:
    def test_ida_e_volta_brl(self):
        assert regras.formatar_valor_brl(1850.5) == "1.850,50"
        assert regras.valor_texto_para_float("1.850,50") == 1850.5

    @pytest.mark.parametrize("total,noites,esperado", [
        (585.00, 3, [19500, 19500, 19500]),
        (100.00, 3, [3334, 3333, 3333]),
        (0.05, 2, [3, 2]),
    ])
    def test_centavos_somam_o_total(self, total, noites, esperado):
        partes = regras.distribuir_centavos_por_noite(total, noites)
        assert partes == esperado and sum(partes) == round(total * 100)


class TestObservacao:
    def test_acrescentar_e_nao_repetir(self):
        assert regras.acrescentar_linha("A", "B") == "A\n\nB"
        assert regras.acrescentar_linha("A\n\nB", "B") is None
        assert regras.acrescentar_linha("", "B") == "B"

    def test_remover_so_linha_identica(self):
        assert regras.remover_linha("A\nCARTAO INVALIDO\n", "CARTAO INVALIDO") == "A"
        assert regras.remover_linha("A\nCARTAO INVALIDO X", "CARTAO INVALIDO") is None

    def test_modelo_coobrastur_sem_valor(self):
        texto = regras.montar_texto_observacao_coobrastur("4502", "CASAL STD", "")
        assert texto.split("\n")[:3] == ["CASAL STD", "VALOR A DEFINIR - CONFERIR VOUCHER", "COOBRASTUR 4502"]
        assert texto.endswith("\n\nPILOTO")

    def test_b2b_usa_texto_do_voucher_e_acrescenta_avisos(self):
        class R:
            dados = {"observacao_hits": "SGL LUXO R$ 195,00\nB2B (123)\nNF CONFORME VOUCHER"}

            def localizador_canal(self):
                return "123"

        texto = regras.texto_observacao(R(), categoria_usada="CASAL LUXO", valor_diaria="195,00",
                                        avisos="CONFERIR CATEGORIA - X")
        assert texto == "SGL LUXO R$ 195,00\nB2B (123)\nNF CONFORME VOUCHER\nCONFERIR CATEGORIA - X"
        assert "COOBRASTUR" not in texto

    def test_sem_texto_b2b_cai_no_modelo_coobrastur(self):
        class R:
            dados = {}

            def localizador_canal(self):
                return "777"

        texto = regras.texto_observacao(R(), categoria_usada="CASAL STD", valor_diaria="210,00")
        assert texto.startswith("CASAL STD R$210,00\nCOOBRASTUR 777")


class TestCardEHotel:
    def test_card_apartamento(self):
        texto = ("hotel CALX ,Apartamento 0201 BRL 585,00 date_range In 20/01/27 14:00 qua | "
                 "Out 23/01/27 12:00 sáb person 2 Ad. / 0 Cr. Confirmada")
        assert regras.parsear_card_apartamento(texto) == {
            "categoria": "CALX", "numero_apartamento": "0201", "check_in": "20/01/27",
            "check_in_hora": "14:00", "check_out": "23/01/27", "check_out_hora": "12:00",
            "adultos": "2", "criancas": "0", "valor": "585,00", "status": "Confirmada",
        }

    def test_status_check_in_realizado(self):
        assert regras.parsear_card_apartamento("BRL 10,00 Check-in realizado")["status"] == "Check-in realizado"

    def test_hotel_ignora_acento_e_caixa(self):
        hoteis = [{"nome": "Tri Hotel Smart Chapecó"}, {"nome": "Tri Hotel Chapecó"}]
        assert regras.resolver_hotel("TRI HOTEL SMART  CHAPECO", hoteis) == "Tri Hotel Smart Chapecó"
        with pytest.raises(ErroValidacao):
            regras.resolver_hotel("TRI HOTEL GUAIBA", hoteis)

    def test_hotel_sem_a_palavra_hotel(self):
        # Voucher 25634309 (2026-12-10): "TRI SMART SANTA MARIA".
        hoteis = [{"nome": "Tri Hotel Smart Santa Maria"}, {"nome": "Tri Hotel Executive Santa Maria"}]
        assert regras.resolver_hotel("TRI SMART SANTA MARIA", hoteis) == "Tri Hotel Smart Santa Maria"
        with pytest.raises(ErroValidacao):
            regras.resolver_hotel("TRI SANTA MARIA", hoteis)

    def test_hotel_e_comercial_vale_e(self):
        """O voucher B2B escreve "TRI HOTEL E FLAT CAXIAS" (2026-12-08)."""
        hoteis = [{"nome": "Tri Hotel & Flat Caxias"}, {"nome": "Tri Hotel Caxias"}]
        assert regras.resolver_hotel("TRI HOTEL E FLAT CAXIAS", hoteis) == "Tri Hotel & Flat Caxias"
        assert regras.resolver_hotel("TRI HOTEL&FLAT CAXIAS", hoteis) == "Tri Hotel & Flat Caxias"
        assert regras.normalizar_nome_hotel("TRI HOTEL & FLAT CAXIAS") == regras.normalizar_nome_hotel(
            "Tri Hotel E Flat Caxias")

    def test_todos_os_hoteis_da_rede_continuam_distintos(self):
        from integrations.hits import config
        nomes = [regras.normalizar_nome_hotel(h["nome"]) for h in config.HOTEIS_REDE]
        assert len(nomes) == len(set(nomes))

    def test_pontuacao_empresa(self):
        assert regras.pontuacao_empresa("Empresa Ficticia S/A", "EMPRESA FICTICIA S A") == 1.0
        assert regras.pontuacao_empresa("Empresa Ficticia", "EMPRESA FICTICIA S/A - 44.555.666/0001-77") == 0.96
        assert regras.pontuacao_empresa("Empresa Ficticia", "Outra Coisa Ltda") < 0.45


CAST = "CAST" + chr(10) + "CASAL STANDARD" + chr(10) + "2 Max." + chr(10) + "BRL 259,00"


class TestCategoriaVendida:
    def test_luxo_vendido_nao_vira_standard(self):
        # 2026-12-03, Xanxerê: o B2B vendeu LUXO e o robô criou em CAST.
        assert regras.escolher_categoria([CAST, LUXO_CA], 1, "CASAL", nivel_obrigatorio="LUXO")[:2] == (1, "CASAL LUXO")

    def test_sem_luxo_sobe_para_superior_e_avisa(self):
        indice, rotulo, _, motivo = regras.escolher_categoria(
            [CAST, SUPERIOR_CA], 1, "CASAL", nivel_obrigatorio="LUXO")
        assert (indice, rotulo) == (1, "CASAL SUP")
        assert motivo.startswith("UPGRADE - SEM DISPONIBILIDADE EM LUXO, ALOCADO EM SUPERIOR")

    def test_standard_fora_da_tela_sobe_para_luxo(self):
        # 2026-12-07: a tela de seleção às vezes não mostra a Standard.
        indice, rotulo, _, motivo = regras.escolher_categoria(
            [SUPERIOR_CA, LUXO_CA], 1, "CASAL", nivel_obrigatorio="STANDARD")
        assert (indice, rotulo) == (1, "CASAL LUXO")
        assert "SEM DISPONIBILIDADE EM STANDARD, ALOCADO EM LUXO" in motivo

    def test_standard_esgotada_com_zero_disponivel_sobe(self):
        cast_esgotada = CAST + chr(10) + "0 Disponível"
        assert regras.escolher_categoria(
            [cast_esgotada, LUXO_CA], 1, "CASAL", nivel_obrigatorio="STANDARD")[:2] == (1, "CASAL LUXO")

    def test_standard_vendida_e_disponivel_fica_em_standard(self):
        assert regras.escolher_categoria(
            [LUXO_CA, CAST], 1, "CASAL", nivel_obrigatorio="STANDARD") == (1, "CASAL STD", False, None)

    def test_superior_esgotada_nao_desce_nem_usa_qualquer(self):
        with pytest.raises(ErroTemporario, match="vendeu LUXO.*LUXO nem SUPERIOR"):
            regras.escolher_categoria([CAST], 1, "CASAL", nivel_obrigatorio="LUXO")

    def test_sem_nivel_obrigatorio_mantem_regra_coobrastur(self):
        assert regras.escolher_categoria([LUXO_CA, CAST], 1)[:2] == (1, "CASAL STD")

    @pytest.mark.parametrize("texto, nivel", [
        ("LUXO", "LUXO"), ("Luxo Casal", "LUXO"), ("STANDARD", "STANDARD"), ("STD", "STANDARD"),
        ("SUPERIOR LUXO", None), ("SUITE", None), ("", None), (None, None),
    ])
    def test_nivel_da_categoria_vendida(self, texto, nivel):
        assert regras.nivel_da_categoria_vendida(texto) == nivel


class TestArrumacao:
    # Opções vistas ao vivo no Xanxerê em 2026-12-03.
    CALX = ["", "CASAL", "CASAL+1", "SINGLE"]
    CA2 = ["", "casal", "CASAL+1", "CASAL+2", "SINGLE", "TRIPLO SOLTEIRO", "TWIN"]
    TWLX = ["", "SINGLE", "TWIN"]

    @pytest.mark.parametrize("qtd, composicao, esperado", [
        (1, "CASAL", ["SINGLE"]),
        (2, "CASAL", ["CASAL"]),
        (2, "TWIN", ["TWIN"]),
        (3, "CASAL", ["CASAL+1", "TRIPLO SOLTEIRO"]),
        (3, "TWIN", ["TRIPLO SOLTEIRO"]),
        (4, "", ["CASAL+2"]),
    ])
    def test_composicao_vira_arrumacao(self, qtd, composicao, esperado):
        assert regras.arrumacoes_da_composicao(qtd, composicao) == esperado

    def test_um_hospede_em_casal_luxo_fica_single(self):
        assert self.CALX[regras.escolher_opcao_arrumacao(self.CALX, ["SINGLE"])] == "SINGLE"

    def test_grafia_e_espacos_nao_importam(self):
        assert regras.escolher_opcao_arrumacao(self.CA2, ["CASAL"]) == 1
        assert regras.escolher_opcao_arrumacao(self.CA2, ["CASAL +1"]) == 2

    def test_preferencia_na_ordem(self):
        assert self.CA2[regras.escolher_opcao_arrumacao(self.CA2, ["CASAL+1", "TRIPLO SOLTEIRO"])] == "CASAL+1"

    def test_sem_opcao_para_antes_de_gravar(self):
        with pytest.raises(ErroTemporario, match="CASAL"):
            regras.escolher_opcao_arrumacao(self.TWLX, ["CASAL"])


class TestConferenciaLinhaLista:
    # Linha real lida ao vivo em 2026-12-03 (nomes trocados).
    LINHA = {"Ações": "mode_edit", "Check-in": "08/12/26 14:00", "Check-out": "11/12/26 12:00",
             "Voucher": "700001", "Status": "Confirmada", "Hóspede": "FULANO", "Adt./Cr.": r"1\0",
             "Apartamento": "0312", "Categoria de apartamento": "CALX", "Valor": "$675,00"}
    DADOS = {"data_entrada": "08/12/2026", "data_saida": "11/12/2026", "qtd_hospedes": "1", "valor": "675,00"}

    def test_tudo_certo(self):
        r = regras.conferir_linha_lista(self.LINHA, self.DADOS, "CALX")
        assert {c: st for c, (_, _, st) in r.items()} == {
            "check_in": "correto", "check_out": "correto", "status": "correto",
            "hospedes": "correto", "valor": "correto", "categoria": "correto"}

    def test_divergencias(self):
        linha = {**self.LINHA, "Check-out": "12/12/26 12:00", "Valor": "$705,00", "Adt./Cr.": r"2\0",
                 "Status": "Cancelada"}
        r = regras.conferir_linha_lista(linha, self.DADOS)
        assert [c for c, (_, _, st) in r.items() if st == "divergente"] == [
            "check_out", "status", "hospedes", "valor"]
        assert "categoria" not in r   # sem código da categoria, não compara

    def test_realizada_e_check_in_efetuado(self):
        r = regras.conferir_linha_lista({**self.LINHA, "Status": "Realizada"}, self.DADOS)
        assert r["status"] == ("Confirmada", "Check-in efetuado (Realizada)", "correto")

    def test_criancas_contam_no_total(self):
        r = regras.conferir_linha_lista({**self.LINHA, "Adt./Cr.": r"2\1"}, {**self.DADOS, "qtd_hospedes": "3"})
        assert r["hospedes"][2] == "correto"

    def test_coluna_ausente_e_divergente(self):
        linha = {k: v for k, v in self.LINHA.items() if k != "Valor"}
        assert regras.conferir_linha_lista(linha, self.DADOS)["valor"][2] == "divergente"


class TestArrumacaoConfere:
    def test_ignora_maiuscula_e_espaco(self):
        assert regras.arrumacao_confere("casal + 1", ["CASAL+1", "TRIPLO SOLTEIRO"])

    def test_diferente_ou_vazia(self):
        assert not regras.arrumacao_confere("CASAL", ["SINGLE"])
        assert not regras.arrumacao_confere("", ["SINGLE"])


@pytest.mark.parametrize("nome, nivel", [
    ("LUXO CA", "LUXO"), ("CASAL STANDARD", "STANDARD"), ("STD TWIN", "STANDARD"),
    ("SUPERIOR CA", "SUPERIOR"), ("SUITE MASTER", None), ("LUXO PNE", None), ("", None),
])
def test_nivel_da_categoria_hits(nome, nivel):
    assert regras.nivel_da_categoria_hits(nome) == nivel


@pytest.mark.parametrize("vendida, alocada, diferente", [
    ("STANDARD", "CASAL STANDARD", False), ("STANDARD", "LUXO CA", True), ("LUXO", "SUPERIOR CA", True),
    ("LUXO", "LUXO CA", False), ("LUXO", "CASAL STANDARD", True), ("LUXO", None, None), (None, "LUXO CA", None),
])
def test_categoria_diferente(vendida, alocada, diferente):
    assert regras.categoria_diferente(vendida, alocada) is diferente


class TestLinhaAtiva:
    # 765423 em 2026-12-07: troca de apto deixou o 0308 cancelado e o 0322 confirmado.
    CANCELADA = {"Status": "Cancelada", "Apartamento": "0308"}
    CONFIRMADA = {"Status": "Confirmada", "Apartamento": "0322"}

    def test_prefere_a_linha_nao_cancelada(self):
        assert regras.escolher_linha_ativa([self.CANCELADA, self.CONFIRMADA]) is self.CONFIRMADA

    def test_linha_unica_vale_como_esta(self):
        assert regras.escolher_linha_ativa([self.CONFIRMADA]) is self.CONFIRMADA

    def test_todas_canceladas_mostra_cancelada(self):
        outra = {"Status": "Cancelada", "Apartamento": "0322"}
        assert regras.escolher_linha_ativa([self.CANCELADA, outra]) is self.CANCELADA

    def test_sem_linhas_e_erro(self):
        with pytest.raises(ValueError):
            regras.escolher_linha_ativa([])
