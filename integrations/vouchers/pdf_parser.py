from __future__ import annotations


def extrair_texto_pdf(conteudo: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF recebido: instale pypdf para habilitar a leitura.") from exc
    import io

    reader = PdfReader(io.BytesIO(conteudo), strict=True)
    if len(reader.pages) > 30:
        raise ValueError("PDF excede o limite de 30 páginas")
    return "\n".join((page.extract_text() or "") for page in reader.pages)

