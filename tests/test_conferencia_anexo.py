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


# ------------------------------------------- nova tentativa do anexo (2026-12-10)
def _sistema_anexo(monkeypatch, tmp_path, falhas):
    from integrations.hits.erros import ErroSistema

    sistema = object.__new__(SistemaReservas)
    sistema._pagina = PaginaAnexosAberta("https://hits/#/reservations/765423/edit")
    sistema.tentativas = []
    sistema.fechou = 0
    monkeypatch.setattr(Reserva, "arquivo_pdf_b2b", lambda self: (tmp_path / "v.pdf", "v.pdf"))

    def uma_vez(_reserva, _caminho, nova_tentativa=False):
        sistema.tentativas.append(nova_tentativa)
        if len(sistema.tentativas) <= falhas:
            raise ErroSistema("O HITS recebeu o PDF B2B, mas não confirmou sua presença na lista de anexos.")

    def fechar():
        sistema.fechou += 1
    monkeypatch.setattr(sistema, "_anexar_pdf_uma_vez", uma_vez)
    monkeypatch.setattr(sistema, "_fechar_janela_anexos", fechar)
    return sistema


def test_anexo_que_falha_e_tentado_de_novo(monkeypatch, tmp_path, reserva):
    sistema = _sistema_anexo(monkeypatch, tmp_path, falhas=1)
    sistema._anexar_pdf_b2b_se_disponivel(reserva)
    assert sistema.tentativas == [False, True]
    assert sistema.fechou == 1


def test_anexo_desiste_depois_de_tres_tentativas(monkeypatch, tmp_path, reserva):
    from integrations.hits.erros import ErroSistema

    sistema = _sistema_anexo(monkeypatch, tmp_path, falhas=5)
    with pytest.raises(ErroSistema):
        sistema._anexar_pdf_b2b_se_disponivel(reserva)
    assert sistema.tentativas == [False, True, True]


class PaginaAnexoJaEnviado(PaginaFalsa):
    """Nova tentativa: a lista demora, depois mostra o PDF já enviado."""

    def __init__(self):
        super().__init__()
        self.leituras = 0
        self.enviou = False

    def count(self):
        return 1

    def is_visible(self):
        return True

    def click(self, _seletor=None):
        pass

    def inner_text(self):
        self.leituras += 1
        return "Anexos carregando" if self.leituras < 3 else f"Anexos {NOME} 10/12/2026"

    def set_input_files(self, _arquivo):
        self.enviou = True


def test_nova_tentativa_nao_reenvia_pdf_que_ja_entrou(monkeypatch, reserva):
    pagina = PaginaAnexoJaEnviado()
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    monkeypatch.setattr(sistema, "_fechar_janela_anexos", lambda: None)
    monkeypatch.setattr(sistema, "_nome_upload_pdf", lambda _loc: NOME)
    sistema._anexar_pdf_uma_vez(reserva, None, nova_tentativa=True)
    assert not pagina.enviou
