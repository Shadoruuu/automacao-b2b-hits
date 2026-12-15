"""Coleta do Crédito: percorre a rede pela API do HITS (só leitura).

Para cada hotel, lista as reservas pelo período de check-in
(ApiHits.reservas_por_checkin, que divide o período quando o HITS corta a
lista em 150) e fica com as confirmadas que não são de grupo. Das que ainda
não estão pagas, lê a reserva (ApiHits.resumo_credito) para tirar as
faturadas e saber a empresa e quanto já foi pago.

Hotel que falha (HITS lento, conexão caiu) é tentado de novo; se continuar
falhando, a coleta termina com os outros e devolve quais ficaram de fora.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from integrations.hits.erros import ErroTemporario

from .regras import A_COBRAR, entra_no_credito, faturada, item_da_lista

log = logging.getLogger(__name__)
TENTATIVAS = 3
ESPERA_S = 10


@dataclass
class ResultadoColeta:
    reservas: list[dict] = field(default_factory=list)
    hoteis_ok: list[str] = field(default_factory=list)
    hoteis_falha: dict[str, str] = field(default_factory=dict)
    fora: dict[str, int] = field(default_factory=dict)   # motivo -> quantas não entraram
    interrompida: bool = False

    def contar_fora(self, motivo: str) -> None:
        self.fora[motivo] = self.fora.get(motivo, 0) + 1


def _coletar_hotel(api, hotel: str, inicio: str, fim: str) -> tuple[list[dict], dict[str, int]]:
    reservas, fora, vistos = [], {}, set()
    for item in api.reservas_por_checkin(hotel, inicio, fim):
        motivo = entra_no_credito(item)
        if motivo:
            fora[motivo] = fora.get(motivo, 0) + 1
            continue
        reserva = item_da_lista(item, hotel)
        if not reserva["voucher"]:
            fora["sem_voucher"] = fora.get("sem_voucher", 0) + 1
            continue
        if reserva["voucher"] in vistos:     # a lista traz uma linha por quarto: a reserva entra uma vez
            continue
        vistos.add(reserva["voucher"])
        reserva["valor_pago"] = reserva["valor"] if reserva["situacao"] == "paga" else 0.0
        if reserva["situacao"] in A_COBRAR:
            detalhe = api.resumo_credito(hotel, reserva["voucher"])
            if faturada(detalhe.get("observacao") or ""):
                fora["faturada"] = fora.get("faturada", 0) + 1
                continue
            reserva["empresa"] = detalhe.get("empresa") or reserva["empresa"]
            reserva["valor_pago"] = float(detalhe.get("valor_pago") or 0)
        reservas.append(reserva)
    return reservas, fora


def coletar(api, hoteis: list[str], inicio: str, fim: str, *, tentativas: int = TENTATIVAS,
            espera_s: float | None = None, parar=lambda: False, aviso=lambda texto: None,
            progresso=lambda feitos: None, dormir=time.sleep) -> ResultadoColeta:
    """Coleta os `hoteis` (nomes como no HITS), check-in entre `inicio` e `fim` (AAAA-MM-DD)."""
    espera_s = ESPERA_S if espera_s is None else espera_s
    resultado = ResultadoColeta()
    for indice, hotel in enumerate(hoteis, start=1):
        if parar():
            resultado.interrompida = True
            break
        aviso(f"{indice}/{len(hoteis)} {hotel}: lendo as reservas…")
        for tentativa in range(1, tentativas + 1):
            try:
                reservas, fora = _coletar_hotel(api, hotel, inicio, fim)
            except ErroTemporario as erro:
                if tentativa < tentativas:
                    log.warning("Crédito: %s falhou (%s); tento de novo (%d de %d).", hotel, erro, tentativa + 1,
                                tentativas)
                    dormir(espera_s * tentativa)
                    continue
                resultado.hoteis_falha[hotel] = str(erro)
            except Exception as erro:  # noqa: BLE001 — hotel fora do cadastro, resposta estranha: não adianta repetir
                resultado.hoteis_falha[hotel] = str(erro) or erro.__class__.__name__
            else:
                resultado.reservas.extend(reservas)
                resultado.hoteis_ok.append(hotel)
                for motivo, n in fora.items():
                    resultado.fora[motivo] = resultado.fora.get(motivo, 0) + n
                aviso(f"{hotel}: {len(reservas)} reserva(s) no Crédito.")
            break
        if hotel in resultado.hoteis_falha:
            log.warning("Crédito: %s ficou de fora: %s", hotel, resultado.hoteis_falha[hotel])
        progresso(indice)
    return resultado
