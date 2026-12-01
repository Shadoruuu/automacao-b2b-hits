from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.parse import urljoin

import requests

from .url_validator import validar_url


@dataclass(frozen=True)
class Documento:
    url_final: str
    dominio_final: str
    content_type: str
    conteudo: bytes
    charset: str | None = None
    status_http: int | None = 200


class ErroHttpVoucher(RuntimeError):
    def __init__(self, status_http: int):
        self.status_http = status_http
        super().__init__(f"Portal respondeu HTTP {status_http}")


def baixar_voucher(url: str, dominios: tuple[str, ...], limite_bytes: int = 8_000_000) -> Documento:
    """Busca documento sem cookies/sessão, seguindo poucos redirects validados."""
    session = requests.Session()
    session.trust_env = False
    atual = url
    try:
        for _ in range(5):
            dominio = validar_url(atual, dominios)
            if dominio not in dominios:
                raise ValueError("Redirecionamento para host fora da allowlist exata")
            resposta = session.get(
                atual,
                allow_redirects=False,
                timeout=(5, 20),
                stream=True,
                headers={"Accept": "text/html,application/pdf,image/*,text/plain,application/octet-stream"},
            )
            if resposta.is_redirect or resposta.is_permanent_redirect:
                destino = resposta.headers.get("Location")
                resposta.close()
                if not destino:
                    raise ValueError("Redirecionamento sem destino")
                atual = urljoin(atual, destino)
                continue
            if not 200 <= resposta.status_code < 300:
                status = resposta.status_code
                resposta.close()
                raise ErroHttpVoucher(status)
            charset = resposta.encoding
            tipo = resposta.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
            partes: list[bytes] = []
            total = 0
            for bloco in resposta.iter_content(65536):
                total += len(bloco)
                if total > limite_bytes:
                    raise ValueError("Documento excede o limite de tamanho")
                partes.append(bloco)
            return Documento(atual, dominio, tipo, b"".join(partes), charset, resposta.status_code)
        raise ValueError("Quantidade máxima de redirecionamentos excedida")
    finally:
        session.close()


def registrar_conteudo(documento: Documento, formato: str) -> str:
    """Preserva a resposta recebida localmente; a pasta data/ já é ignorada pelo Git."""
    extensoes = {"PDF": ".pdf", "HTML": ".html", "TEXTO": ".txt", "IMAGEM": ".bin", "OUTRO": ".bin"}
    digest = sha256(documento.conteudo).hexdigest()
    raiz = Path(__file__).resolve().parents[2] / "data" / "vouchers"
    raiz.mkdir(parents=True, exist_ok=True)
    destino = raiz / f"{digest[:24]}{extensoes.get(formato, '.bin')}"
    if not destino.exists():
        destino.write_bytes(documento.conteudo)
    return str(destino)

