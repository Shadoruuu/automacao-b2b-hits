from __future__ import annotations

from html.parser import HTMLParser


class _Texto(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self._ignorar = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._ignorar += 1
        elif tag.lower() in {"br", "p", "div", "tr", "li", "h1", "h2", "h3"}:
            self.partes.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"} and self._ignorar:
            self._ignorar -= 1
        elif tag.lower() in {"p", "div", "tr", "li", "h1", "h2", "h3"}:
            self.partes.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignorar:
            self.partes.append(data.strip())


def extrair_texto_html(html: str) -> str:
    parser = _Texto()
    parser.feed(html)
    return "\n".join(linha.strip() for linha in " ".join(parser.partes).splitlines() if linha.strip())

