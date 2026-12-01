from __future__ import annotations

from dataclasses import dataclass

from .message import MensagemEmail


@dataclass(frozen=True)
class ResultadoFiltro:
    autorizado: bool
    motivo: str


def validar_remetente(mensagem: MensagemEmail, emails: tuple[str, ...], dominios: tuple[str, ...]) -> ResultadoFiltro:
    email = mensagem.remetente_email.strip().casefold()
    dominio = email.rpartition("@")[2]
    if email in emails:
        return ResultadoFiltro(True, "endereço autorizado")
    if dominio and any(dominio == item or dominio.endswith("." + item) for item in dominios):
        return ResultadoFiltro(True, "domínio autorizado")
    return ResultadoFiltro(False, "remetente fora da lista autorizada")

