from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class URLNaoPermitida(ValueError):
    pass


def validar_url(url: str, dominios_autorizados: tuple[str, ...]) -> str:
    """Valida HTTPS, host allowlisted e DNS público antes de cada requisição."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").rstrip(".").casefold()
        porta = parsed.port
    except ValueError as exc:
        raise URLNaoPermitida("URL malformada") from exc
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise URLNaoPermitida("Somente links HTTPS sem credenciais embutidas são aceitos")
    if porta not in (None, 443):
        raise URLNaoPermitida("Porta fora da allowlist")
    if not any(host == d or host.endswith("." + d) for d in dominios_autorizados):
        raise URLNaoPermitida("Domínio do voucher fora da allowlist")
    try:
        enderecos = {item[4][0] for item in socket.getaddrinfo(host, porta or 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise URLNaoPermitida("Não foi possível resolver o domínio do voucher") from exc
    if not enderecos:
        raise URLNaoPermitida("Domínio sem endereço resolvido")
    for endereco in enderecos:
        ip = ipaddress.ip_address(endereco.split("%", 1)[0])
        if not ip.is_global:
            raise URLNaoPermitida("Domínio resolve para endereço não público")
    return host

