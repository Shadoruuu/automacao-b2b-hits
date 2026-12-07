"""Extração do voucher de uma mensagem escolhida (coleta da interface web)."""
from __future__ import annotations

import pytest

import integrations.outlook.selecao as selecao
from integrations.outlook.message import AnexoPDF, MensagemEmail
from integrations.outlook.outlook_classic import OutlookClassicError


def _mensagem(texto="", tem_anexos=False, anexos=()):
    return MensagemEmail(id="m1", remetente_nome="", remetente_email="", assunto="Reserva", recebido_em=None,
                         tem_anexos=tem_anexos, corpo_texto=texto, anexos_pdf=tuple(anexos))


class LeitorFalso:
    def __init__(self, anexos=()):
        self.anexos = tuple(anexos)

    def ler_anexos_pdf_da_mensagem(self, mensagem, config, folder_override=None):
        return MensagemEmail(**{**mensagem.__dict__, "anexos_pdf": self.anexos})


@pytest.fixture
def processadores(monkeypatch):
    chamadas = []
    monkeypatch.setattr(selecao, "processar", lambda m, link: chamadas.append(("link", link.dominio)) or {"auditoria": {}})
    monkeypatch.setattr(selecao, "processar_anexo_pdf",
                        lambda m, anexo: chamadas.append(("pdf", anexo.nome)) or {"auditoria": {}})
    return chamadas


def test_usa_o_unico_link_do_portal(processadores):
    dados = selecao.extrair_voucher_da_mensagem(
        LeitorFalso(), None, _mensagem("Veja https://portal.b2breservas.com.br/voucher/abc"))
    assert processadores == [("link", "portal.b2breservas.com.br")]
    assert dados["auditoria"]["links_email"][0]["possivel_voucher"]


def test_recusa_mais_de_um_link_sem_abrir_nenhum(processadores):
    texto = "https://portal.b2breservas.com.br/voucher/a https://portal.b2breservas.com.br/voucher/b"
    with pytest.raises(OutlookClassicError, match="mais de um link"):
        selecao.extrair_voucher_da_mensagem(LeitorFalso(), None, _mensagem(texto))
    assert processadores == []


def test_sem_link_usa_o_unico_pdf_anexado(processadores):
    leitor = LeitorFalso([AnexoPDF("voucher.pdf", b"%PDF")])
    selecao.extrair_voucher_da_mensagem(leitor, None, _mensagem(tem_anexos=True))
    assert processadores == [("pdf", "voucher.pdf")]


@pytest.mark.parametrize("anexos", [(), (AnexoPDF("a.pdf", b"%PDF"), AnexoPDF("b.pdf", b"%PDF"))])
def test_recusa_zero_ou_varios_pdfs(processadores, anexos):
    with pytest.raises(OutlookClassicError, match="exatamente 1 anexo PDF"):
        selecao.extrair_voucher_da_mensagem(LeitorFalso(anexos), None, _mensagem(tem_anexos=True))
    assert processadores == []


def test_recusa_email_sem_link_nem_anexo(processadores):
    with pytest.raises(OutlookClassicError, match="nem anexo"):
        selecao.extrair_voucher_da_mensagem(LeitorFalso(), None, _mensagem("Olá"))
