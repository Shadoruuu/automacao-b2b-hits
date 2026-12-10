"""Conferência corrige a observação B2B errada (pedido de 2026-12-09)."""
from __future__ import annotations

import pytest

from integrations.hits import config
from integrations.hits.regras import observacao_corrigida
from integrations.hits.reserva import Reserva
from integrations.hits.sistema_reservas import SistemaReservas

CFG = config.SELETORES["observacoes"]

ANTIGA = ("SGL LUXO R$ 269,00\nB2B (25609884)\n"
          "PAGTO DAS DIÁRIAS FATURADO PARA CNPJ DA EMPRESA (B2B)\n"
          "NF CONFORME VOUCHER\nESTACIONAMENTO COM CUSTO")
NOVA = ("FATURAR DIÁRIAS E EXTRAS (EXCETO BEBIDAS ALCOOLICAS)\nSGL LUXO R$ 269,00\n"
        "B2B (25609884)\nNF CONFORME VOUCHER\nESTACIONAMENTO COM CUSTO")


# ------------------------------------------------------------ texto
def test_troca_o_bloco_do_robo_pelo_esperado():
    assert observacao_corrigida(ANTIGA, NOVA, "B2B (25609884)") == NOVA


def test_mantem_o_que_a_equipe_escreveu_depois():
    atual = ANTIGA + "\n\nCARTÃO INVÁLIDO"
    assert observacao_corrigida(atual, NOVA, "B2B (25609884)") == NOVA + "\n\nCARTÃO INVÁLIDO"


def test_mantem_aviso_do_robo_depois_do_bloco():
    atual = ANTIGA + "\nMONTAR CASAL"
    assert observacao_corrigida(atual, NOVA, "B2B (25609884)") == NOVA + "\nMONTAR CASAL"


def test_bloco_antigo_numa_linha_so_e_trocado():
    # Achado ao vivo em 2026-12-10 (25627594): modelo antigo com " - ".
    atual = ("SGL LUXO R$ 269,00 - B2B (25609884) - PAGTO DAS DIÁRIAS VIA CV (B2B) - NF CONFORME VOUCHER"
             " - ESTACIONAMENTO COM CUSTO.\n**NOTA FISCAL EM NOME E CPF DO HOSPEDE**")
    assert observacao_corrigida(atual, NOVA, "B2B (25609884)") == NOVA + "\n**NOTA FISCAL EM NOME E CPF DO HOSPEDE**"


def test_cartao_sem_a_marca_nao_e_do_robo():
    assert observacao_corrigida("LIGAR PARA O HÓSPEDE", NOVA, "B2B (25609884)") is None


# ------------------------------------------------------- robô (página falsa)
class _Primeiro:
    def __init__(self, texto):
        self.first = self
        self._texto = texto

    def inner_text(self):
        return self._texto


class PaginaObservacoes:
    """Seção Observações: cartões, lápis de editar e o modal de texto."""

    def __init__(self, *cartoes):
        self.cartoes = list(cartoes)
        self.editando = None      # índice do cartão aberto no modal; None = novo
        self.campo = ""
        self.keyboard = self

    def press(self, _tecla):
        pass

    def fill(self, seletor, texto):
        assert seletor == CFG["texto"]
        self.campo = texto

    def wait_for_timeout(self, _ms):
        pass

    def click(self, seletor):
        if seletor == CFG["botao_adicionar"]:
            self.editando, self.campo = None, ""
        elif seletor == CFG["botao_confirmar"]:
            if self.editando is None:
                self.cartoes.append(self.campo)
            else:
                self.cartoes[self.editando] = self.campo

    def locator(self, seletor):
        if seletor == f"{CFG['cartao']} {CFG['cartao_texto']}":
            return _Lista(lambda: list(self.cartoes))
        if seletor == CFG["cartao"]:
            return _Cartoes(self)
        if seletor == CFG["texto"]:
            return _Campo(self)
        raise AssertionError(seletor)


class _Lista:
    def __init__(self, textos):
        self._textos = textos

    def all_inner_texts(self):
        return self._textos()


class _Cartoes:
    def __init__(self, pagina):
        self._pagina = pagina

    def count(self):
        return len(self._pagina.cartoes)

    def nth(self, indice):
        return _Cartao(self._pagina, indice)


class _Cartao:
    def __init__(self, pagina, indice):
        self._pagina, self._indice = pagina, indice

    def locator(self, seletor):
        if seletor == CFG["cartao_texto"]:
            return _Primeiro(self._pagina.cartoes[self._indice])
        if seletor == CFG["cartao_botao_editar"]:
            return self
        raise AssertionError(seletor)

    def click(self):
        self._pagina.editando = self._indice
        self._pagina.campo = self._pagina.cartoes[self._indice]


class _Campo:
    def __init__(self, pagina):
        self._pagina = pagina

    def wait_for(self, **_kw):
        pass

    def input_value(self):
        return self._pagina.campo

    def fill(self, texto):
        self._pagina.campo = texto


def _sistema(monkeypatch, pagina):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    sistema._observacao_gravada = None
    monkeypatch.setattr(sistema, "_selecionar", lambda *_a: None)
    return sistema


@pytest.fixture
def reserva():
    return Reserva(dados={"portal": "B2B_RESERVAS", "reserva": {"numero_confirmacao": "25609884"},
                          "numero_confirmacao": "25609884", "observacao_hits": NOVA})


def test_observacao_certa_nao_e_editada(monkeypatch, reserva):
    pagina = PaginaObservacoes(NOVA)
    assert _sistema(monkeypatch, pagina)._conferir_observacao(NOVA, reserva)[2] == "correto"
    assert pagina.cartoes == [NOVA]


def test_observacao_errada_e_corrigida_no_mesmo_cartao(monkeypatch, reserva):
    pagina = PaginaObservacoes("OBSERVAÇÃO DO HOTEL", ANTIGA + "\n\nCARTÃO INVÁLIDO")
    resultado = _sistema(monkeypatch, pagina)._conferir_observacao(NOVA, reserva)
    assert resultado[2] == "corrigido"
    assert pagina.cartoes == ["OBSERVAÇÃO DO HOTEL", NOVA + "\n\nCARTÃO INVÁLIDO"]


def test_observacao_antiga_numa_linha_e_alterada_sem_criar_outra(monkeypatch, reserva):
    antiga = "SGL LUXO R$ 269,00 - B2B (25609884) - PAGTO DAS DIÁRIAS VIA CV (B2B).\nCARTÃO INVÁLIDO"
    pagina = PaginaObservacoes(antiga)
    assert _sistema(monkeypatch, pagina)._conferir_observacao(NOVA, reserva)[2] == "corrigido"
    assert pagina.cartoes == [NOVA + "\nCARTÃO INVÁLIDO"]


def test_observacao_existente_sem_a_marca_nao_ganha_outra(monkeypatch, reserva):
    # Pedido de 2026-12-10: alterar a existente, nunca gravar outra ao lado.
    pagina = PaginaObservacoes("OBSERVAÇÃO DO HOTEL")
    assert _sistema(monkeypatch, pagina)._conferir_observacao(NOVA, reserva)[2] == "divergente"
    assert pagina.cartoes == ["OBSERVAÇÃO DO HOTEL"]


def test_reserva_sem_observacao_nenhuma_grava_a_do_robo(monkeypatch, reserva):
    pagina = PaginaObservacoes()
    assert _sistema(monkeypatch, pagina)._conferir_observacao(NOVA, reserva)[2] == "corrigido"
    assert pagina.cartoes == [NOVA]


def test_fora_do_modelo_b2b_so_acusa(monkeypatch):
    reserva = Reserva(dados={"numero_reserva": "123"})
    pagina = PaginaObservacoes("OUTRA COISA")
    assert _sistema(monkeypatch, pagina)._conferir_observacao("RESERVA 123", reserva)[2] == "divergente"
    assert pagina.cartoes == ["OUTRA COISA"]


# ------------------------------------------- releitura do voucher (web)
def test_conferencia_usa_a_observacao_do_modelo_atual(monkeypatch, tmp_path):
    from integrations.vouchers.b2b_reservas import processor
    from web import robo

    reserva = Reserva(dados={"portal": "B2B_RESERVAS", "numero_confirmacao": "25609884",
                             "observacao_hits": ANTIGA})
    monkeypatch.setattr(Reserva, "arquivo_pdf_b2b", lambda self: (tmp_path / "v.pdf", "v.pdf"))
    monkeypatch.setattr(processor, "processar_pdf_local", lambda _c: (None, {
        "reserva": {"numero_confirmacao": "25609884"}, "hits": {"observacao_hits": NOVA}}))
    robo._atualizar_observacao_esperada(reserva)
    assert reserva.dados["observacao_hits"] == NOVA


def test_releitura_de_outro_localizador_mantem_a_guardada(monkeypatch, tmp_path):
    from integrations.vouchers.b2b_reservas import processor
    from web import robo

    reserva = Reserva(dados={"portal": "B2B_RESERVAS", "numero_confirmacao": "25609884",
                             "observacao_hits": ANTIGA})
    monkeypatch.setattr(Reserva, "arquivo_pdf_b2b", lambda self: (tmp_path / "v.pdf", "v.pdf"))
    monkeypatch.setattr(processor, "processar_pdf_local", lambda _c: (None, {
        "reserva": {"numero_confirmacao": "99999999"}, "hits": {"observacao_hits": NOVA}}))
    robo._atualizar_observacao_esperada(reserva)
    assert reserva.dados["observacao_hits"] == ANTIGA
