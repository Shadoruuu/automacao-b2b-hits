from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class AnexoPDF:
    nome: str
    conteudo: bytes


@dataclass(frozen=True)
class MensagemEmail:
    id: str
    remetente_nome: str
    remetente_email: str
    assunto: str
    recebido_em: datetime | None
    tem_anexos: bool
    corpo_texto: str = ""
    corpo_html: str = ""
    anexos_pdf: tuple[AnexoPDF, ...] = ()

