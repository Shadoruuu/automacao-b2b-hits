"""Coleta do NO SHOW: percorre a rede pela API do HITS (só leitura).

Pedido de 2026-12-29: o menor número de requisições possível ao HITS.
- UMA lista por hotel (ApiHits.reservas_por_checkin), com os dias da busca de
  uma vez (a API só divide se passar de 150 reservas);
- o detalhe da reserva (empresa) só é lido quando a lista não traz a empresa
  e ninguém leu antes — nem o NO SHOW nem o Crédito (`conhecidas`);
- hotel que falha é tentado UMA vez mais, depois de 1 min (como o Crédito).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date

from automacao_credito.regras import item_da_lista
from integrations.hits.erros import ErroTemporario

from .regras import da_recepcao, motivo_fora

log = logging.getLogger(__name__)
TENTATIVAS = 2
ESPERA_S = 60


@dataclass
class ResultadoNoShow:
    candidatas: list[dict] = field(default_factory=list)
    # hotel -> voucher -> StatusDesc de TODAS as reservas da lista (para saber
    # em que estado ficou a que deixou de ser candidata: hospedada, cancelada...)
    status: dict[str, dict[str, str]] = field(default_factory=dict)
    hoteis_ok: list[str] = field(default_factory=list)
    hoteis_falha: dict[str, str] = field(default_factory=dict)
    fora: dict[str, int] = field(default_factory=dict)
    interrompida: bool = False
    detalhes_lidos: int = 0
    empresas_lidas: dict[tuple, str] = field(default_factory=dict)


def _status(item: dict) -> str:
    return " ".join(str(item.get("StatusDesc") or item.get("Status") or "").split())


def _coletar_hotel(api, hotel: str, inicio: str, fim: str, conhecidas: dict, hoje: date,
                   resultado: ResultadoNoShow) -> tuple[list[dict], dict[str, str], dict[str, int]]:
    candidatas, status, fora = [], {}, {}
    # A lista traz uma linha por quarto, cada uma com o seu status (achado em
    # 2026-12-29, voucher 775202: um quarto Cancelado e o outro Confirmado).
    # A reserva vale pelo quarto que ainda conta: o que é candidato, se houver.
    # Pedido de 2026-12-29: avisar na tela quando só parte dos quartos ficou para
    # NO SHOW (os outros cancelados, hospedados...).
    quartos: dict[str, list[dict]] = {}
    for item in api.reservas_por_checkin(hotel, inicio, fim):
        voucher = item_da_lista(item, hotel)["voucher"]
        if voucher:
            quartos.setdefault(voucher, []).append(item)
    for voucher, itens in quartos.items():
        candidatos = [i for i in itens if not motivo_fora(i, hoje)]
        item = (candidatos or itens)[0]
        reserva = item_da_lista(item, hotel)
        status[voucher] = _status(item)
        motivo = motivo_fora(item, hoje)
        if motivo:
            fora[motivo] = fora.get(motivo, 0) + 1
            continue
        outros: dict[str, int] = {}
        for i in itens:
            if motivo_fora(i, hoje):
                outros[_status(i) or "?"] = outros.get(_status(i) or "?", 0) + 1
        reserva["quartos"] = len(itens)
        reserva["quartos_noshow"] = len(candidatos)
        reserva["outros_quartos"] = ", ".join(f"{n} {s}" for s, n in sorted(outros.items())) or None
        chave = (hotel, voucher)
        if not reserva["empresa"]:
            if chave in conhecidas:
                reserva["empresa"] = conhecidas[chave]
            else:
                lida = api.resumo_credito(hotel, voucher).get("empresa") or ""
                conhecidas[chave] = lida              # nova tentativa do hotel não lê de novo
                resultado.empresas_lidas[chave] = lida
                resultado.detalhes_lidos += 1
                reserva["empresa"] = lida
        reserva["recepcao"] = da_recepcao(reserva["canal"], reserva["empresa"])
        candidatas.append(reserva)
    return candidatas, status, fora


def coletar(api, hoteis: list[str], inicio: str, fim: str, *, conhecidas: dict | None = None,
            hoje: date | None = None, tentativas: int | None = None, espera_s: float | None = None,
            parar=lambda: False, aviso=lambda texto: None, progresso=lambda feitos: None,
            dormir=time.sleep) -> ResultadoNoShow:
    """Candidatas a NO SHOW nos `hoteis`, check-in entre `inicio` e `fim` (AAAA-MM-DD).
    `conhecidas`: empresa já lida de cada reserva, (hotel, voucher) -> empresa."""
    tentativas = TENTATIVAS if tentativas is None else tentativas
    espera_s = ESPERA_S if espera_s is None else espera_s
    conhecidas = {} if conhecidas is None else dict(conhecidas)
    hoje = hoje or date.today()
    resultado = ResultadoNoShow()
    for indice, hotel in enumerate(hoteis, start=1):
        if parar():
            resultado.interrompida = True
            break
        aviso(f"{indice}/{len(hoteis)} {hotel}: lendo as reservas…")
        for tentativa in range(1, tentativas + 1):
            try:
                candidatas, status, fora = _coletar_hotel(api, hotel, inicio, fim, conhecidas, hoje, resultado)
            except ErroTemporario as erro:
                if tentativa < tentativas:
                    log.warning("NO SHOW: %s falhou (%s); tento de novo em %.0f s.", hotel, erro, espera_s * tentativa)
                    dormir(espera_s * tentativa)
                    continue
                resultado.hoteis_falha[hotel] = str(erro)
            except Exception as erro:  # noqa: BLE001 — hotel fora do cadastro, resposta estranha: não adianta repetir
                resultado.hoteis_falha[hotel] = str(erro) or erro.__class__.__name__
            else:
                resultado.candidatas.extend(candidatas)
                resultado.status[hotel] = status
                resultado.hoteis_ok.append(hotel)
                for motivo, n in fora.items():
                    resultado.fora[motivo] = resultado.fora.get(motivo, 0) + n
                aviso(f"{hotel}: {len(candidatas)} reserva(s) com check-in vencido ainda confirmada(s).")
            break
        if hotel in resultado.hoteis_falha:
            log.warning("NO SHOW: %s ficou de fora: %s", hotel, resultado.hoteis_falha[hotel])
        progresso(indice)
    return resultado
