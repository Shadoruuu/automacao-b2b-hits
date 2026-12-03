"""Leitura de links do e-mail, allowlist de download e mascaramento."""
from __future__ import annotations

import socket

import pytest

from integrations.outlook.link_extractor import extrair_links
from integrations.outlook.privacy import mascarar_email, mascarar_nome, redigir_assunto
from integrations.vouchers.url_validator import URLNaoPermitida, validar_url

PORTAL = ("portal.b2breservas.com.br",)


def test_extrai_link_do_html_e_marca_voucher():
    html = '<a href="https://portal.b2breservas.com.br/voucher/abc">Ver</a> <a href="mailto:x@y.com">m</a>'
    links = {link.dominio: link for link in extrair_links("", html)}
    voucher = links["portal.b2breservas.com.br"]
    assert voucher.possivel_voucher and voucher.estado == "válido"


def test_token_longo_no_caminho_e_redigido_na_exibicao():
    token = "A" * 40
    link = extrair_links(f"https://portal.b2breservas.com.br/voucher/{token}?k=1", "")[0]
    assert token not in link.url_exibicao and "?k=1" not in link.url_exibicao


@pytest.fixture
def dns_publico(monkeypatch):
    def falso(host, porta, type=None):  # noqa: A002 — mesma assinatura do socket
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("200.160.2.3", porta))]
    monkeypatch.setattr(socket, "getaddrinfo", falso)


def test_aceita_https_do_portal(dns_publico):
    assert validar_url("https://portal.b2breservas.com.br/v/1", PORTAL) == "portal.b2breservas.com.br"


@pytest.mark.parametrize("url", [
    "http://portal.b2breservas.com.br/v/1",              # sem TLS
    "https://portal.b2breservas.com.br:8443/v/1",        # porta fora
    "https://user:senha@portal.b2breservas.com.br/v/1",  # credencial embutida
    "https://b2breservas.com.br.evil.com/v/1",           # domínio parecido
])
def test_recusa_urls_fora_da_regra(dns_publico, url):
    with pytest.raises(URLNaoPermitida):
        validar_url(url, PORTAL)


def test_recusa_dominio_que_resolve_para_rede_interna(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, porta, type=None: [(socket.AF_INET, 1, 6, "", ("10.0.0.5", porta))])
    with pytest.raises(URLNaoPermitida, match="não público"):
        validar_url("https://portal.b2breservas.com.br/v/1", PORTAL)


def test_mascaramento():
    assert mascarar_nome("Maria de Teste") == "M*** d*** T***"
    assert mascarar_email("Maria@Exemplo.com.br") == "M***@exemplo.com.br"
    assunto = redigir_assunto("Confirmação reserva 99887766 - MARIA TESTE - maria@x.com")
    assert "99887766" not in assunto and "MARIA" not in assunto and "maria@x.com" not in assunto
