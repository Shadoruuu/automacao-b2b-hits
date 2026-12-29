"""Voucher B2B extraído → Reserva do HITS, e o que bloqueia a gravação."""
from __future__ import annotations

import copy

import pytest

from integrations.hits.adaptador_b2b import adaptar
from integrations.hits import config
from integrations.hits.reserva import Reserva

HOTEIS = [{"nome": "Tri Hotel Smart Chapecó"}, {"nome": "Tri Hotel Canela"}]


def test_voucher_completo_vira_reserva_gravavel(voucher_extraido):
    resultado = adaptar(voucher_extraido, HOTEIS)
    assert resultado.bloqueios == []
    assert resultado.pode_gravar
    dados = resultado.reserva.dados
    assert dados["hotel"] == "Tri Hotel Smart Chapecó"
    assert (dados["data_entrada"], dados["data_saida"]) == ("07/12/2026", "10/12/2026")
    assert dados["qtd_hospedes"] == "1"
    assert dados["tipo_quarto"] == "CASAL"
    assert dados["arrumacao"] == ["SINGLE"]  # 1 hóspede: arrumação SINGLE
    assert dados["valor"] == "585,00"
    assert dados["email_hospede"] == "reservas@agenciaexemplo.com.br"
    assert dados["empresa_cnpj"] == "11222333000181"       # CV: CNPJ da agência
    assert resultado.reserva.localizador_canal() == "99887766"
    assert resultado.reserva.canal_vendas() == "B2B"
    assert any("Total calculado" in a for a in resultado.avisos)


def test_total_informado_tem_prioridade(voucher_extraido):
    voucher_extraido["financeiro"]["valor_total"] = "600,00"
    resultado = adaptar(voucher_extraido, HOTEIS)
    assert resultado.reserva.dados["valor"] == "600,00"
    assert any("difere" in a for a in resultado.avisos)


@pytest.mark.parametrize("mexer,trecho", [
    (lambda v: v["reserva"].__setitem__("status_portal", "CANCELADA"), "CANCELADA"),
    (lambda v: v["hotel"].__setitem__("nome", "TRI HOTEL CENTRO CHAPECO"), "hoteis_rede.yaml"),
    (lambda v: v["acomodacao"].__setitem__("quantidade_unidades", 2), "2 quartos"),
    (lambda v: v["financeiro"].__setitem__("moeda", "USD"), "Moeda USD"),
    (lambda v: v["hits"].__setitem__("email_contato_hospede", None), "contato"),
    (lambda v: v["hits"].__setitem__("composicao_quarto", None), "CASAL/TWIN"),
    (lambda v: v["validacao"]["campos_ambiguos"].append("agencia.cnpj"), "agencia.cnpj"),
    (lambda v: v["reserva"].__setitem__("numero_confirmacao", None), "duplicidade"),
])
def test_bloqueios(voucher_extraido, mexer, trecho):
    voucher = copy.deepcopy(voucher_extraido)
    mexer(voucher)
    resultado = adaptar(voucher, HOTEIS)
    assert not resultado.pode_gravar
    assert any(trecho in b for b in resultado.bloqueios), resultado.bloqueios


def test_faturado_usa_nome_e_cnpj_da_agencia(voucher_extraido):
    voucher_extraido["pagamento"]["modalidade"] = "FATURADO"
    dados = adaptar(voucher_extraido, HOTEIS).reserva.dados
    assert dados["empresa"] != "EMPRESA FICTICIA S/A"
    assert dados["empresa"] == (voucher_extraido["agencia"].get("nome_faturamento")
                                or voucher_extraido["agencia"]["nome"])
    assert dados["empresa_cnpj"] == "11222333000181"


def test_portal_desconhecido():
    assert adaptar({"portal": "OUTRO"}, HOTEIS).reserva is None


class TestReserva:
    def test_campos_faltantes_aceita_numero(self):
        # Regressão: .strip() em int quebrava com AttributeError.
        reserva = Reserva(dados={"qtd_hospedes": 2, "nome_hospede": "X"})
        assert "qtd_hospedes" not in reserva.campos_faltantes()
        assert "hotel" in reserva.campos_faltantes()

    def test_localizador_b2b_e_o_numero_de_confirmacao(self):
        reserva = Reserva(dados={"portal": "B2B_RESERVAS", "localizador_canal": "OUTRO",
                                 "reserva": {"numero_confirmacao": "555"}})
        assert reserva.localizador_canal() == "555"
        assert Reserva(dados={"numero_reserva": "9"}).localizador_canal() == "9"
        assert Reserva(dados={}).canal_vendas() == "COOBRASTUR"

    def test_pdf_fora_da_pasta_autorizada_e_recusado(self, tmp_path):
        arquivo = tmp_path / "x.pdf"
        arquivo.write_bytes(b"%PDF-1.4")
        reserva = Reserva(dados={"auditoria": {"documento": {
            "origem": "ANEXO_PDF_OUTLOOK", "conteudo_registrado_em": str(arquivo)}}})
        with pytest.raises(ValueError, match="fora da pasta"):
            reserva.arquivo_pdf_b2b()

    def test_pdf_baixado_pelo_link_e_anexado(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config, "PASTA_VOUCHERS", tmp_path)
        arquivo = tmp_path / "abc123.pdf"
        arquivo.write_bytes(b"%PDF-1.4")
        reserva = Reserva(dados={"auditoria": {"documento": {
            "origem": "LINK_HTTP", "formato": "PDF", "conteudo_registrado_em": str(arquivo)}}})
        assert reserva.arquivo_pdf_b2b() == (arquivo.resolve(), "abc123.pdf")

    def test_link_que_devolveu_pagina_nao_tem_pdf(self):
        reserva = Reserva(dados={"auditoria": {"documento": {"origem": "LINK_HTTP", "formato": "HTML"}}})
        assert reserva.arquivo_pdf_b2b() is None
