"""Conferência do voucher anexado (SistemaReservas com página falsa)."""
from __future__ import annotations

import pytest

from integrations.hits.reserva import Reserva
from integrations.hits.sistema_reservas import SistemaReservas

NOME = "B2B_555_voucher.pdf"


class PaginaFalsa:
    """Janela Anexos: devolve o texto da vez a cada leitura."""

    def __init__(self, *textos):
        self.textos = list(textos)
        self.atual = ""

    def click(self, _seletor):
        if self.textos:
            self.atual = self.textos.pop(0)

    def locator(self, _seletor):
        return self

    def inner_text(self):
        return self.atual

    def wait_for_timeout(self, _ms):
        pass


@pytest.fixture
def reserva():
    return Reserva(dados={"portal": "B2B_RESERVAS", "reserva": {"numero_confirmacao": "555"}})


def _sistema(monkeypatch, pagina, tem_pdf=False):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    sistema.anexados = 0
    monkeypatch.setattr(sistema, "_fechar_janela_anexos", lambda: None)
    monkeypatch.setattr(sistema, "_pdf_b2b_disponivel", lambda _r: tem_pdf)

    def anexar(_reserva):
        sistema.anexados += 1
    monkeypatch.setattr(sistema, "_anexar_pdf_b2b_se_disponivel", anexar)
    return sistema


def test_voucher_anexado_esta_correto(monkeypatch, reserva):
    sistema = _sistema(monkeypatch, PaginaFalsa(f"Anexos {NOME} 07/12/2026"))
    assert sistema._conferir_anexo(reserva) == (NOME, NOME, "correto")
    assert sistema.anexados == 0


def test_sem_anexo_e_com_pdf_guardado_reanexa(monkeypatch, reserva):
    sistema = _sistema(monkeypatch, PaginaFalsa("Anexos Sem dados", f"Anexos {NOME}"), tem_pdf=True)
    assert sistema._conferir_anexo(reserva) == (NOME, NOME, "corrigido")
    assert sistema.anexados == 1


def test_sem_anexo_e_sem_pdf_e_divergente(monkeypatch, reserva):
    sistema = _sistema(monkeypatch, PaginaFalsa("Anexos Sem dados"))
    esperado, gravado, status = sistema._conferir_anexo(reserva)
    assert status == "divergente" and "sem PDF guardado" in gravado
    assert sistema.anexados == 0


def test_pdf_com_outro_nome_e_citado_mas_nao_aceito(monkeypatch, reserva):
    sistema = _sistema(monkeypatch, PaginaFalsa("Anexos voucher_hospede.pdf 07/12/2026"))
    _esperado, gravado, status = sistema._conferir_anexo(reserva)
    assert status == "divergente" and "outro anexo: voucher_hospede.pdf" in gravado


class PaginaAnexosAberta:
    """Janela Anexos aberta: o botão Fechar some ao clicar (ou não, se `teimosa`)."""

    def __init__(self, url, teimosa=False):
        self.url = url
        self.aberta = True
        self.teimosa = teimosa
        self.idas = []
        self.keyboard = self

    def click(self, _seletor, timeout=None):
        if not self.teimosa:
            self.aberta = False

    def press(self, tecla):
        if tecla == "Escape":
            self.aberta = False

    def goto(self, url):
        self.idas.append(url)
        self.url = url

    def wait_for_load_state(self, _estado):
        pass

    def wait_for_timeout(self, _ms):
        pass


def _sistema_fechar(pagina):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    sistema._visivel = lambda _seletor, timeout: pagina.aberta
    return sistema


def test_fechar_anexos_volta_da_rota_attachment_para_a_reserva():
    pagina = PaginaAnexosAberta("https://hits/#/reservations/765423/attachment")
    _sistema_fechar(pagina)._fechar_janela_anexos()
    assert not pagina.aberta
    assert pagina.url == "https://hits/#/reservations/765423/edit"


def test_fechar_anexos_usa_esc_se_o_botao_nao_fecha():
    pagina = PaginaAnexosAberta("https://hits/#/reservations/765423/edit", teimosa=True)
    _sistema_fechar(pagina)._fechar_janela_anexos()
    assert not pagina.aberta and pagina.idas == []
