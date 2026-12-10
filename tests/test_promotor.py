"""Promotor "PILOTO TESTE" em toda reserva inserida (SistemaReservas com página falsa).

Mapeado ao vivo em 2026-12-07 (voucher 765423): escolher a sugestão grava na hora.
"""
from __future__ import annotations

import pytest

from integrations.hits import config
from integrations.hits.erros import ErroSistema
from integrations.hits.sistema_reservas import SistemaReservas

CFG = config.SELETORES["promotores"]


class Localizador:
    def __init__(self, pagina, seletor):
        self.pagina, self.seletor = pagina, seletor

    # campo de busca
    def scroll_into_view_if_needed(self):
        pass

    def click(self):
        if self.seletor == CFG["sugestao"]:
            if self.pagina.sugestao_existe:
                self.pagina.gravados.append(self.pagina.sugestao_existe)
        self.pagina.cliques.append(self.seletor)

    def fill(self, texto):
        self.pagina.digitado = texto

    def type(self, texto, delay=0):
        self.pagina.digitado += texto

    # sugestões
    def filter(self, has_text):
        self.pagina.filtro = has_text
        return self

    @property
    def first(self):
        return self

    def wait_for(self, state, timeout):
        alvo = self.pagina.sugestao_existe
        if not alvo or not self.pagina.filtro.search(alvo + "0%"):
            raise TimeoutError("sem sugestão")

    # cartões gravados
    def all_inner_texts(self):
        return list(self.pagina.gravados)


class PaginaFalsa:
    def __init__(self, gravados=(), sugestao_existe="PILOTO TESTE"):
        self.gravados = list(gravados)
        self.sugestao_existe = sugestao_existe
        self.cliques, self.digitado, self.filtro = [], "", None
        self.url, self.visitas = "https://trihoteis.hitspms.net/#/reservations/767341/edit", []

    def locator(self, seletor):
        return Localizador(self, seletor)

    def goto(self, url):
        self.visitas.append((url, self.digitado))
        self.url = url

    def wait_for_load_state(self, _estado):
        pass

    def wait_for_timeout(self, _ms):
        pass


def _sistema(pagina):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    return sistema


def test_padrao_e_piloto_teste():
    assert config.PROMOTOR == "PILOTO TESTE"


def test_adiciona_o_promotor_pela_sugestao():
    pagina = PaginaFalsa()
    _sistema(pagina)._adicionar_promotor()
    assert pagina.digitado == "PILOTO TESTE"
    assert pagina.gravados == ["PILOTO TESTE"]


def test_promotor_ja_gravado_nao_repete():
    pagina = PaginaFalsa(gravados=["PILOTO TESTE"])
    _sistema(pagina)._adicionar_promotor()
    assert pagina.cliques == [] and pagina.gravados == ["PILOTO TESTE"]


def test_sugestao_de_nome_parecido_nao_serve():
    pagina = PaginaFalsa(sugestao_existe="PILOTO TESTEX")
    with pytest.raises(ErroSistema, match="não apareceu na busca"):
        _sistema(pagina)._adicionar_promotor()
    assert pagina.gravados == []


def test_conferencia_promotor_presente():
    assert _sistema(PaginaFalsa(gravados=["PILOTO TESTE"]))._conferir_promotor() == (
        "PILOTO TESTE", "PILOTO TESTE", "correto")


def test_conferencia_poe_o_promotor_que_falta():
    pagina = PaginaFalsa()
    assert _sistema(pagina)._conferir_promotor()[2] == "corrigido"
    assert pagina.gravados == ["PILOTO TESTE"]


def test_conferencia_sem_conseguir_por_e_divergente():
    pagina = PaginaFalsa(sugestao_existe=None)
    assert _sistema(pagina)._conferir_promotor() == ("PILOTO TESTE", "(sem promotor)", "divergente")


def test_outro_promotor_ja_gravado_vale_e_nao_poe_outro():
    # Pedido de 2026-12-09: já havendo promotor, não precisa colocar de novo.
    pagina = PaginaFalsa(gravados=["OUTRO PROMOTOR"])
    assert _sistema(pagina)._conferir_promotor() == ("PILOTO TESTE", "OUTRO PROMOTOR", "correto")
    _sistema(pagina)._adicionar_promotor()
    assert pagina.cliques == [] and pagina.gravados == ["OUTRO PROMOTOR"]


def test_sai_da_tela_de_anexos_antes_de_por_o_promotor():
    # 2026-12-10, reserva 767341: o anexo pediu intervenção, a pessoa clicou em
    # Seguir e a tela de Anexos ficou na frente do campo Promotores.
    pagina = PaginaFalsa()
    pagina.url = "https://trihoteis.hitspms.net/#/reservations/767341/attachment"
    _sistema(pagina)._adicionar_promotor()
    assert pagina.visitas == [("https://trihoteis.hitspms.net/#/reservations/767341/edit", "")]
    assert pagina.gravados == ["PILOTO TESTE"]


class PaginaPromotorAtrasado(PaginaFalsa):
    """Os cartões dos promotores só aparecem depois de duas esperas."""

    def __init__(self):
        super().__init__()
        self.esperas = 0

    def wait_for_timeout(self, _ms):
        self.esperas += 1
        if self.esperas == 2:
            self.gravados.append("PILOTO TESTE")


def test_espera_os_promotores_carregarem_antes_de_por():
    pagina = PaginaPromotorAtrasado()
    assert _sistema(pagina)._conferir_promotor()[2] == "correto"
    assert pagina.cliques == [] and pagina.gravados == ["PILOTO TESTE"]
