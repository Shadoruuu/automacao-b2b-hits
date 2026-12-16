"""Coleta do Crédito: percorre a rede pela API do HITS (só leitura).

Para cada hotel, lista as reservas pelo período de check-in
(ApiHits.reservas_por_checkin, que divide o período quando o HITS corta a
lista em 150) e fica com as confirmadas que não são de grupo. Das que ainda
não estão pagas, precisa saber se são faturadas, a empresa e quanto já foi
pago (ApiHits.resumo_credito).

Pedido de 2026-12-15: o menor número de requisições possível. Esse detalhe
quase não muda, então fica guardado (`conhecidos`) e só é lido de novo quando
regras.precisa_ler_detalhe manda: reserva nova, que virou parcial, ou leitura
com mais de 7 dias. Hotel que falha é tentado UMA vez mais, depois de 1 min;
os detalhes já lidos na primeira tentativa não são lidos de novo.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from integrations.hits.erros import ErroSistema, ErroTemporario

from .regras import A_COBRAR, canal_considerado, canal_fora, entra_no_credito, faturada, item_da_lista, precisa_ler_detalhe

log = logging.getLogger(__name__)
TENTATIVAS = 2
ESPERA_S = 60


@dataclass
class ResultadoColeta:
    reservas: list[dict] = field(default_factory=list)
    hoteis_ok: list[str] = field(default_factory=list)
    hoteis_falha: dict[str, str] = field(default_factory=dict)
    fora: dict[str, int] = field(default_factory=dict)   # motivo -> quantas não entraram
    interrompida: bool = False
    detalhes_lidos: dict[tuple, dict] = field(default_factory=dict)   # (hotel, voucher) -> detalhe lido agora
    detalhes_reaproveitados: int = 0


def _coletar_hotel(api, hotel: str, inicio: str, fim: str, conhecidos: dict,
                   resultado: ResultadoColeta) -> tuple[list[dict], dict[str, int]]:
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
            chave = (hotel, reserva["voucher"])
            detalhe = conhecidos.get(chave)
            if precisa_ler_detalhe(detalhe, reserva["situacao"]):
                lido = api.resumo_credito(hotel, reserva["voucher"])
                detalhe = {"faturada": faturada(lido.get("observacao") or ""), "empresa": lido.get("empresa") or "",
                           "valor_pago": float(lido.get("valor_pago") or 0), "situacao": reserva["situacao"],
                           "lido_em": datetime.now().isoformat(timespec="seconds")}
                conhecidos[chave] = detalhe          # uma nova tentativa do hotel não lê de novo
                resultado.detalhes_lidos[chave] = detalhe
            else:
                resultado.detalhes_reaproveitados += 1
            if detalhe["faturada"]:
                fora["faturada"] = fora.get("faturada", 0) + 1
                continue
            reserva["empresa"] = detalhe.get("empresa") or reserva["empresa"]
            if canal_fora(reserva["empresa"]):     # empresa RECEPÇÃO, BALCÃO, WALK-IN… só aparece no detalhe
                fora["canal_fora"] = fora.get("canal_fora", 0) + 1
                continue
            if not canal_considerado(reserva["canal"], reserva["empresa"]):   # motor sem o nome do hotel
                fora["canal_nao_considerado"] = fora.get("canal_nao_considerado", 0) + 1
                continue
            reserva["valor_pago"] = float(detalhe.get("valor_pago") or 0) if reserva["situacao"] == "parcial" else 0.0
        reservas.append(reserva)
    # Trava (2026-12-15: o HITS passou a responder em inglês e a coleta zerou
    # tudo, marcando as reservas como "saíram da lista"): se a maioria das
    # confirmadas vier com a situação do crédito que não reconheço, a resposta
    # mudou de formato. O hotel fica como falha e os dados dele não são trocados.
    desconhecidas = fora.get("credito_desconhecido", 0)
    if desconhecidas >= 3 and desconhecidas > len(reservas) + fora.get("faturada", 0):
        raise ErroSistema(f"o HITS respondeu num formato que não reconheço ({desconhecidas} reserva(s) "
                          "com a situação do crédito ilegível); nada deste hotel foi alterado.")
    return reservas, fora


def coletar(api, hoteis: list[str], inicio: str, fim: str, *, conhecidos: dict | None = None,
            tentativas: int | None = None, espera_s: float | None = None, parar=lambda: False,
            aviso=lambda texto: None, progresso=lambda feitos: None, dormir=time.sleep) -> ResultadoColeta:
    """Coleta os `hoteis` (nomes como no HITS), check-in entre `inicio` e `fim` (AAAA-MM-DD).
    `conhecidos`: detalhes guardados de coletas anteriores, (hotel, voucher) -> detalhe."""
    tentativas = TENTATIVAS if tentativas is None else tentativas
    espera_s = ESPERA_S if espera_s is None else espera_s
    conhecidos = {} if conhecidos is None else dict(conhecidos)
    resultado = ResultadoColeta()
    for indice, hotel in enumerate(hoteis, start=1):
        if parar():
            resultado.interrompida = True
            break
        aviso(f"{indice}/{len(hoteis)} {hotel}: lendo as reservas…")
        for tentativa in range(1, tentativas + 1):
            try:
                reservas, fora = _coletar_hotel(api, hotel, inicio, fim, conhecidos, resultado)
            except ErroTemporario as erro:
                if tentativa < tentativas:
                    log.warning("Crédito: %s falhou (%s); tento de novo em %.0f s (%d de %d).", hotel, erro,
                                espera_s * tentativa, tentativa + 1, tentativas)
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
