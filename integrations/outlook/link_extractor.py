from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit


_URL_PATTERN = re.compile(r"(?i)(?:https?://|www\.)[^\s<>\"']+")
_TRAILING = ".,;:!?)]}»”'"


@dataclass(frozen=True)
class LinkEncontrado:
    url_original: str
    dominio: str | None
    estado: str
    url_exibicao: str
    possivel_voucher: bool = False

    def como_dict(self) -> dict[str, str | bool | None]:
        return {
            "url": self.url_exibicao,
            "domain": self.dominio,
            "status": self.estado,
            "possible_voucher": self.possivel_voucher,
        }


class _HTMLLinks(HTMLParser):
    """Coleta alvos de links, inclusive hrefs em botões e elementos VML do Outlook."""

    _ATRIBUTOS_LINK = {"href", "data-href", "formaction", "action", "onclick"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.alvos: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for nome, valor in attrs:
            if not valor:
                continue
            if nome.casefold() in self._ATRIBUTOS_LINK:
                if nome.casefold() == "onclick":
                    self.alvos.extend(_URL_PATTERN.findall(valor))
                else:
                    self.alvos.append(valor.strip())

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        self.alvos.extend(_URL_PATTERN.findall(data))


def _limpar_candidato(valor: str) -> str:
    return valor.strip().rstrip(_TRAILING)


def _interpretar(url: str) -> LinkEncontrado:
    try:
        parsed = urlsplit(url)
        esquema = parsed.scheme.casefold()
        if esquema in {"http", "https"}:
            dominio = parsed.hostname
            if not dominio:
                raise ValueError("URL HTTP sem domínio")
            porta = parsed.port  # valida o formato da porta
            if any(ord(c) < 32 for c in url):
                raise ValueError("caractere de controle na URL")
            host = dominio.encode("idna").decode("ascii").casefold()
            netloc = host + (f":{porta}" if porta and porta != (443 if esquema == "https" else 80) else "")
            caminho = parsed.path
            # URLs de voucher podem trazer tokens no caminho. Ocultamos segmentos longos.
            caminho = re.sub(r"(?<![^/])[^/]{32,}(?=/|$)", "[segmento-redigido]", caminho)
            exibicao = f"{esquema}://{netloc}{caminho}"
            possivel_voucher = bool(re.search(
                r"(?i)(?:voucher|comprovante|confirmation|booking|conf[_-]?(?:reserva|voucher)|reserva)",
                parsed.path,
            ))
            return LinkEncontrado(url, host, "válido", exibicao, possivel_voucher)
        if not esquema and parsed.netloc:
            return _interpretar("https:" + url)
        if not esquema and url.casefold().startswith("www."):
            return _interpretar("https://" + url)
        if not esquema and parsed.path:
            exibicao = re.sub(r"\?.*$|#.*$", "", parsed.path)
            return LinkEncontrado(url, None, "relativo", exibicao or "[link relativo]")
        if esquema == "mailto":
            return LinkEncontrado(url, None, "válido", "mailto:[endereço omitido]")
        if esquema == "tel":
            return LinkEncontrado(url, None, "válido", "tel:[número omitido]")
        return LinkEncontrado(url, None, "esquema não web", "[link não web omitido]")
    except (ValueError, UnicodeError):
        return LinkEncontrado(url, None, "malformado", "[link malformado omitido]")


def extrair_links(corpo_texto: str, corpo_html: str) -> list[LinkEncontrado]:
    candidatos: list[str] = []
    candidatos.extend(_URL_PATTERN.findall(corpo_texto or ""))
    if corpo_html:
        parser = _HTMLLinks()
        try:
            parser.feed(corpo_html)
            parser.close()
            candidatos.extend(parser.alvos)
        except Exception:
            # Conteúdo HTML malformado não impede a leitura de links do texto simples.
            pass

    unicos: dict[str, LinkEncontrado] = {}
    for valor in candidatos:
        url = _limpar_candidato(valor)
        if not url:
            continue
        unicos.setdefault(url, _interpretar(url))
    return list(unicos.values())

