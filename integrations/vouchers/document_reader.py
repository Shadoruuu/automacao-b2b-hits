from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser

from integrations.vouchers.pdf_parser import extrair_texto_pdf
from integrations.vouchers.voucher_access import Documento


@dataclass(frozen=True)
class DocumentoLido:
    formato: str
    texto: str
    content_type: str


class _HTMLVoucher(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.linhas: list[str] = []
        self.atual: list[str] = []
        self.ignorar = 0

    def _flush(self) -> None:
        linha = " ".join(" ".join(self.atual).split())
        if linha:
            self.linhas.append(linha)
        self.atual.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.casefold()
        if tag in {"script", "style", "noscript", "svg"}:
            self.ignorar += 1
        elif tag in {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "table", "section"}:
            self._flush()
        elif tag in {"td", "th"} and self.atual:
            self.atual.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.casefold()
        if tag in {"script", "style", "noscript", "svg"} and self.ignorar:
            self.ignorar -= 1
        elif tag in {"td", "th"}:
            self.atual.append(" | ")
        elif tag in {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "table", "section"}:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self.ignorar and data.strip():
            self.atual.append(data.strip())


def _eh_pdf(conteudo: bytes, tipo: str) -> bool:
    return conteudo.lstrip().startswith(b"%PDF-") or tipo == "application/pdf"


def _eh_html(conteudo: bytes, tipo: str) -> bool:
    prefixo = conteudo[:1024].lstrip().lower()
    return tipo in {"text/html", "application/xhtml+xml"} or prefixo.startswith(
        (b"<!doctype html", b"<html", b"<head", b"<body")
    )


def _eh_imagem(conteudo: bytes, tipo: str) -> bool:
    assinaturas = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM", b"II*\x00", b"MM\x00*")
    return tipo.startswith("image/") or conteudo.startswith(assinaturas) or (
        len(conteudo) > 12 and conteudo[:4] == b"RIFF" and conteudo[8:12] == b"WEBP"
    )


def ler_documento(documento: Documento) -> DocumentoLido:
    conteudo = documento.conteudo
    tipo = documento.content_type.casefold()
    if _eh_pdf(conteudo, tipo):
        return DocumentoLido("PDF", extrair_texto_pdf(conteudo), tipo)
    if _eh_html(conteudo, tipo):
        parser = _HTMLVoucher()
        parser.feed(conteudo.decode(documento.charset or "utf-8", errors="replace"))
        parser.close()
        parser._flush()
        return DocumentoLido("HTML", "\n".join(parser.linhas), tipo)
    if _eh_imagem(conteudo, tipo):
        return DocumentoLido("IMAGEM", "", tipo)
    if tipo.startswith("text/"):
        return DocumentoLido("TEXTO", conteudo.decode(documento.charset or "utf-8", errors="replace"), tipo)
    return DocumentoLido("OUTRO", "", tipo or "desconhecido")

