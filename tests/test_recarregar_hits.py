"""HITS travado: recarrega a página e continua de onde parou (pedido de 2026-12-10)."""
from __future__ import annotations

import pytest

from integrations.hits import sistema_reservas as sr
from integrations.hits.erros import ErroSistema, ErroTemporario, ErroValidacao
from integrations.hits.sistema_reservas import SistemaReservas


class _Acompanhamento:
    ativo = False


def _sistema(monkeypatch, recarga_ok=True):
    sistema = object.__new__(SistemaReservas)
    sistema._acompanhamento = _Acompanhamento()
    sistema.recargas = []

    def recarregar(etapa, erro):
        sistema.recargas.append(etapa)
        return recarga_ok
    monkeypatch.setattr(sistema, "_recarregar_pagina", recarregar)
    return sistema


def _passo(falhas, erro=ErroTemporario("Não encontrei 'Reservas' visível no submenu.")):
    chamadas = []

    def passo():
        chamadas.append(1)
        if len(chamadas) <= falhas:
            raise erro
        return "ok"
    return passo, chamadas


def test_menu_que_nao_abre_recarrega_e_continua(monkeypatch):
    sistema = _sistema(monkeypatch)
    passo, chamadas = _passo(falhas=1)
    assert sistema._etapa("lista_reservas", passo) == "ok"
    assert sistema.recargas == ["lista_reservas"] and len(chamadas) == 2


def test_desiste_depois_de_duas_recargas(monkeypatch):
    sistema = _sistema(monkeypatch)
    passo, chamadas = _passo(falhas=5, erro=ErroSistema("A janela Anexos não fechou."))
    with pytest.raises(ErroSistema):
        sistema._etapa("anexo_pdf", passo)
    assert len(sistema.recargas) == sr.RECARGAS_POR_ETAPA and len(chamadas) == sr.RECARGAS_POR_ETAPA + 1


def test_etapa_que_nunca_se_repete_nao_recarrega(monkeypatch):
    sistema = _sistema(monkeypatch)
    passo, chamadas = _passo(falhas=1)
    with pytest.raises(ErroTemporario):
        sistema._etapa("apartamento", passo, pode_repetir=False)
    assert sistema.recargas == [] and len(chamadas) == 1


def test_erro_de_validacao_nao_recarrega(monkeypatch):
    sistema = _sistema(monkeypatch)
    passo, _ = _passo(falhas=1, erro=ErroValidacao("dado errado"))
    with pytest.raises(ErroValidacao):
        sistema._etapa("contato", passo)
    assert sistema.recargas == []


def test_sem_conseguir_recarregar_vale_o_erro_original(monkeypatch):
    sistema = _sistema(monkeypatch, recarga_ok=False)
    passo, chamadas = _passo(falhas=1)
    with pytest.raises(ErroTemporario):
        sistema._etapa("lista_reservas", passo)
    assert len(chamadas) == 1


def test_navegador_fechado_nao_tenta_recarregar():
    sistema = object.__new__(SistemaReservas)
    erro = RuntimeError("Page.goto: Target page, context or browser has been closed")
    assert sistema._recarregar_pagina("abrir_voucher", erro) is False


def test_formulario_travado_recomeca_do_zero(monkeypatch):
    sistema = _sistema(monkeypatch)
    sistema._confirmacao_criacao_disparada = False
    sistema._pagina = type("P", (), {"click": lambda *_a: None})()
    feitos = []
    falhou = []

    def etapa(nome, funcao, *args, **kwargs):
        feitos.append(nome)
        if nome == "busca_apartamento" and not falhou:
            falhou.append(1)
            raise ErroTemporario("A busca não respondeu.")
    monkeypatch.setattr(sistema, "_etapa", etapa)
    sistema._preencher_formulario_nova_reserva(reserva=None)
    assert sistema.recargas == ["formulário de nova reserva"]
    assert feitos == ["nova_reserva", "contato", "segmento_canal", "busca_apartamento", "lista_reservas",
                      "nova_reserva", "contato", "segmento_canal", "busca_apartamento", "categoria"]
