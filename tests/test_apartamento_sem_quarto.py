"""Janela de apartamentos vazia: fecha e passa para a próxima categoria.

Achado ao vivo em 2026-12-07 (Executive Caxias): a busca listou a STANDARD,
mas a janela de apartamentos veio vazia e o robô travou no clique.
"""
from __future__ import annotations

import pytest

from integrations.hits import config, regras
from integrations.hits.erros import ErroTemporario
from integrations.hits.reserva import Reserva
from integrations.hits.sistema_reservas import SistemaReservas

CAST = "CAST\nCASAL STANDARD\n2 Max.\n3 Disponível"
CALX = "CALX\nLUXO CA\n2 Max.\n5 Disponível"
CASP = "CASP\nSUPERIOR CA\n4 Max.\n7 Disponível"


class PaginaFalsa:
    def __init__(self):
        self.cliques = []
        self.url = ""

    def locator(self, seletor):
        pagina = self

        class _Loc:
            first = None

            def click(self_inner):
                pagina.cliques.append(seletor)

        loc = _Loc()
        loc.first = loc
        return loc

    def click(self, seletor):
        self.cliques.append(seletor)

    def wait_for_timeout(self, _ms):
        pass

    def wait_for_url(self, *_a, **_k):
        pass


def _sistema(monkeypatch, janelas_com_apto, categorias):
    """`janelas_com_apto`: para cada janela aberta, se há apartamento.
    `categorias`: códigos que _selecionar_categoria escolhe a cada chamada."""
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = PaginaFalsa()
    sistema._codigos_sem_quarto = set()
    sistema._confirmacao_criacao_disparada = False
    sistema.categoria_codigo = categorias.pop(0)
    janelas = list(janelas_com_apto)
    monkeypatch.setattr(sistema, "_visivel", lambda _s, timeout: janelas.pop(0))

    def selecionar(_reserva):
        if not categorias:
            raise ErroTemporario("sem categoria")
        sistema.categoria_codigo = categorias.pop(0)
    monkeypatch.setattr(sistema, "_selecionar_categoria", selecionar)
    return sistema


RESERVA = Reserva(dados={"portal": "B2B_RESERVAS"})
CFG = config.SELETORES["modal_apartamento"]


def test_janela_vazia_fecha_e_usa_a_proxima_categoria(monkeypatch):
    sistema = _sistema(monkeypatch, [False, True], ["CAST", "CALX"])
    sistema._selecionar_apartamento(RESERVA)
    assert sistema._codigos_sem_quarto == {"CAST"}
    assert sistema.categoria_codigo == "CALX"
    cliques = sistema._pagina.cliques
    assert cliques.index(CFG["botao_cancelar"]) < cliques.index(CFG["botao_selecionar_apto_qualquer"])
    assert CFG["botao_confirmar"] in cliques and sistema._confirmacao_criacao_disparada


def test_janela_com_apartamento_nao_fecha_nada(monkeypatch):
    sistema = _sistema(monkeypatch, [True], ["CAST"])
    sistema._selecionar_apartamento(RESERVA)
    assert CFG["botao_cancelar"] not in sistema._pagina.cliques
    assert sistema._codigos_sem_quarto == set()


def test_sem_categoria_restante_para_sem_gravar(monkeypatch):
    sistema = _sistema(monkeypatch, [False, False], ["CAST", "CALX"])
    with pytest.raises(ErroTemporario):
        sistema._selecionar_apartamento(RESERVA)
    assert sistema._codigos_sem_quarto == {"CAST", "CALX"}
    assert CFG["botao_confirmar"] not in sistema._pagina.cliques
    assert not sistema._confirmacao_criacao_disparada


def test_regra_pula_a_standard_sem_quarto_e_sobe_para_luxo():
    indice, rotulo, _, motivo = regras.escolher_categoria(
        [CAST, CASP, CALX], 1, "CASAL", nivel_obrigatorio="STANDARD", indisponiveis={0})
    assert (indice, rotulo) == (2, "CASAL LUXO")
    assert "SEM DISPONIBILIDADE EM STANDARD, ALOCADO EM LUXO" in motivo


def test_regra_sem_nivel_obrigatorio_tambem_respeita_indisponiveis():
    assert regras.escolher_categoria([CAST, CALX], 1, indisponiveis={0})[:2] == (1, "CASAL LUXO")
