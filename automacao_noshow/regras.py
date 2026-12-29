"""Regras do NO SHOW, sem navegador nem banco (dá para testar isoladas).

Usa a mesma lista de reservas da API do HITS que o Crédito
(automacao_credito/regras.py): Status 1 = Confirmada, IsGroup, CheckIn,
SalesChannelName, empresa... Uma reserva é candidata a NO SHOW quando continua
Confirmada no HITS com o check-in de ontem para trás: o hóspede não chegou e
ninguém deu entrada nem cancelou.
"""
from __future__ import annotations

from datetime import date, timedelta

from automacao_credito.regras import _compacto, confirmada, e_grupo, item_da_lista

# Pedido de 2026-12-29: a busca volta 7 dias (check-in de 7 dias atrás até ontem).
DIAS_PADRAO = 7
DIAS_MAXIMO = 7

# O que a pessoa responsável registra em cada reserva.
SITUACOES = ("pendente", "cobrada", "cancelada", "aguardando")
MARCAS = ("cobrada", "cancelada", "aguardando")
ROTULOS = {"pendente": "Pendente", "cobrada": "Cobrada NO SHOW", "cancelada": "Cancelada",
           "aguardando": "Aguardando retorno"}

# Reserva "da recepção": RECEPÇÃO, BALCÃO ou WALK-IN no canal ou na empresa
# (pedido de 2026-12-29; mesma comparação do Crédito, sem acento, espaço nem hífen).
CANAIS_RECEPCAO = ("RECEPCAO", "BALCAO", "WALK-IN")
RECEPCAO = "Recepção"
SEM_EMPRESA = "Sem empresa"


def periodo(dias: int | None = None, hoje: date | None = None) -> tuple[str, str]:
    """Check-in de `dias` atrás até ontem (hoje ainda pode chegar)."""
    hoje = hoje or date.today()
    dias = DIAS_PADRAO if dias is None else dias
    if not 1 <= dias <= DIAS_MAXIMO:
        raise ValueError(f"A busca do NO SHOW volta de 1 a {DIAS_MAXIMO} dias.")
    return (hoje - timedelta(days=dias)).isoformat(), (hoje - timedelta(days=1)).isoformat()


def motivo_fora(item: dict, hoje: date | None = None) -> str | None:
    """Por que a reserva NÃO é candidata a NO SHOW (None = é candidata)."""
    if not confirmada(item):
        return "nao_confirmada"
    if e_grupo(item):
        return "grupo"
    check_in = item_da_lista(item, "")["check_in"]
    if not check_in or check_in >= (hoje or date.today()).isoformat():
        return "check_in_nao_venceu"
    return None


def da_recepcao(*textos) -> bool:
    """Canal ou empresa da recepção, balcão ou walk-in?"""
    trechos = tuple(_compacto(t) for t in CANAIS_RECEPCAO)
    return any(t and any(trecho in t for trecho in trechos) for t in (_compacto(x) for x in textos))


def agencia(empresa, canal) -> str:
    """Quem trouxe a reserva, para o ranking: a empresa (agência) ou, sem ela, o canal."""
    if da_recepcao(canal, empresa):
        return RECEPCAO
    return " ".join(str(empresa or "").split()) or " ".join(str(canal or "").split()) or SEM_EMPRESA
