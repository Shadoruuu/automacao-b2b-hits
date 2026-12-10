"""Entrada hoje: o HITS pergunta se faz o check-in agora (pedido de 2026-12-10)."""
from __future__ import annotations

import pytest
from playwright.sync_api import TimeoutError as TimeoutPlaywright

from integrations.hits import config
from integrations.hits.sistema_reservas import SistemaReservas

CFG = config.SELETORES["pergunta_check_in"]


class _Pergunta:
    def __init__(self, pagina):
        self._pagina = pagina
        self.first = self

    def filter(self, has_text):
        assert has_text == CFG["texto"]
        return self

    def is_visible(self):
        return self._pagina.pergunta_aberta

    def locator(self, seletor):
        assert seletor == CFG["botao_nao"]
        return self

    def click(self):
        self._pagina.cliques.append("Não")
        self._pagina.pergunta_aberta = False
        self._pagina.url = "https://x.hitspms.net/#/reservations/767999/edit"


class PaginaCriacao:
    def __init__(self, pergunta_aberta):
        self.url = "https://x.hitspms.net/#/reservations/create"
        self.pergunta_aberta = pergunta_aberta
        self.cliques = []

    def locator(self, seletor):
        assert seletor == CFG["dialogo"]
        return _Pergunta(self)

    def wait_for_url(self, padrao, timeout):
        if not padrao.search(self.url):
            raise TimeoutPlaywright("ainda em create")


def _sistema(pagina):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    return sistema


def test_responde_nao_ao_check_in_e_segue():
    pagina = PaginaCriacao(pergunta_aberta=True)
    _sistema(pagina)._esperar_reserva_criada(timeout_ms=3000)
    assert pagina.cliques == ["Não"]
    assert pagina.url.endswith("/reservations/767999/edit")


def test_sem_pergunta_nao_clica_nada():
    pagina = PaginaCriacao(pergunta_aberta=False)
    pagina.url = "https://x.hitspms.net/#/reservations/767998/edit"
    _sistema(pagina)._esperar_reserva_criada(timeout_ms=3000)
    assert pagina.cliques == []


def test_sem_abrir_a_reserva_estoura_o_tempo():
    pagina = PaginaCriacao(pergunta_aberta=False)
    with pytest.raises(TimeoutPlaywright):
        _sistema(pagina)._esperar_reserva_criada(timeout_ms=50)
