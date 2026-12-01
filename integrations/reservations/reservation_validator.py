from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from integrations.vouchers.voucher_normalizer import ReservaVoucher


class StatusReserva(str, Enum):
    APROVADA = "APROVADA"
    REVISAO = "REVISÃO"
    REJEITADA = "REJEITADA"


@dataclass(frozen=True)
class ResultadoValidacao:
    status: StatusReserva
    motivos: tuple[str, ...]


def validar(reserva: ReservaVoucher, *, remetente_autorizado: bool, voucher_lido: bool) -> ResultadoValidacao:
    impeditivos: list[str] = []
    revisao: list[str] = []
    if not remetente_autorizado:
        revisao.append("remetente não autorizado; requer conferência humana")
    if not voucher_lido:
        revisao.append("voucher não foi lido")
    obrigatorios = {"hotel": reserva.hotel, "código da reserva": reserva.codigo_reserva, "hóspede": reserva.hospede}
    revisao.extend(f"{nome} não identificado" for nome, valor in obrigatorios.items() if not valor)
    if not reserva.entrada or not reserva.saida:
        revisao.append("datas de entrada/saída ausentes ou inválidas")
    else:
        try:
            entrada, saida = date.fromisoformat(reserva.entrada), date.fromisoformat(reserva.saida)
            if saida <= entrada:
                impeditivos.append("saída deve ser posterior à entrada")
            else:
                reserva.diarias = (saida - entrada).days
        except ValueError:
            revisao.append("datas inválidas")
    if reserva.adultos is None and reserva.criancas is None:
        revisao.append("quantidade de hóspedes não identificada")
    if ((reserva.adultos is not None and reserva.adultos < 0)
            or (reserva.criancas is not None and reserva.criancas < 0)):
        impeditivos.append("quantidade de hóspedes negativa")
    if impeditivos:
        return ResultadoValidacao(StatusReserva.REJEITADA, tuple(impeditivos + revisao))
    if revisao:
        return ResultadoValidacao(StatusReserva.REVISAO, tuple(revisao))
    return ResultadoValidacao(StatusReserva.APROVADA, ())

