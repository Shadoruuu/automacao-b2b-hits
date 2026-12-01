from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse


@dataclass(frozen=True)
class LinkVoucher:
    url: str
    rotulo: str
    candidato: bool


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href = ""
        self._texto: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href") or ""
            self._texto = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._texto.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href:
            self.links.append((self._href.strip(), " ".join(self._texto).strip()))
            self._href, self._texto = "", []


def extrair_links(html: str, texto: str = "") -> list[LinkVoucher]:
    parser = _Links()
    if html:
        parser.feed(html)
    achados = list(parser.links)
    para_busca = (texto + "\n" + re.sub(r"<[^>]+>", " ", html or ""))
    for url in re.findall(r"https?://[^\s<>\"']+", para_busca, flags=re.I):
        achados.append((url.rstrip(".,);]"), ""))
    unicos: dict[str, LinkVoucher] = {}
    for url, rotulo in achados:
        if not url.lower().startswith(("https://", "http://")):
            continue
        termos = f"{rotulo} {urlparse(url).path}".casefold()
        candidato = any(t in termos for t in ("voucher", "comprovante", "reserva", "booking", "confirmation"))
        unicos.setdefault(url, LinkVoucher(url=url, rotulo=rotulo, candidato=candidato))
    return list(unicos.values())

