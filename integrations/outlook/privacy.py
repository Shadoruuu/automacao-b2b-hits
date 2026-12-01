from __future__ import annotations

import re


_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)")
_LONG_NUMBER = re.compile(r"\b\d{6,}\b")
_UPPER_NAME = re.compile(r"\b[A-ZÀ-ÖØ-Þ]{2,}(?:\s+[A-ZÀ-ÖØ-Þ]{2,})+\b")
_TITLE_NAME = re.compile(r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:\s+[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+)+\b")
_LABELED_NAME = re.compile(r"(?i)\b(hóspede|hospede|guest|passageiro)\s*[:=-]\s*[^,;|]+")
_SINGLE_TITLE_WORD = re.compile(r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]{2,}\b")
_SUBJECT_TERMS = {
    "enc", "fw", "fwd", "re", "confirmacao", "confirmação", "reserva", "reservas",
    "booking", "confirmation", "voucher", "hotel", "check", "in", "out", "entrada",
    "saida", "saída", "alteracao", "alteração", "cancelamento", "tri", "hoteis", "hotéis",
}


def mascarar_nome(nome: str) -> str:
    tokens = re.findall(r"[\wÀ-ÿ]+", nome)
    if not tokens:
        return "[remetente omitido]"
    return " ".join(f"{token[0]}***" for token in tokens)


def mascarar_email(endereco: str) -> str:
    if "@" not in endereco:
        return "[endereço omitido]" if endereco else ""
    local, dominio = endereco.rsplit("@", 1)
    return f"{local[:1]}***@{dominio.casefold()}"


def redigir_assunto(assunto: str) -> str:
    texto = _EMAIL.sub("[e-mail omitido]", assunto)
    texto = _PHONE.sub("[telefone omitido]", texto)
    texto = _LABELED_NAME.sub(lambda m: f"{m.group(1)}: [nome omitido]", texto)
    texto = re.sub(r"\([^)]*\)", "([dados omitidos])", texto)
    texto = _UPPER_NAME.sub("[nome omitido]", texto)
    texto = _TITLE_NAME.sub("[nome omitido]", texto)
    texto = _SINGLE_TITLE_WORD.sub(
        lambda m: m.group(0) if m.group(0).casefold() in _SUBJECT_TERMS else "[nome omitido]", texto
    )
    return _LONG_NUMBER.sub("[número omitido]", texto)

