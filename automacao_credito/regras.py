"""Regras do Crédito, sem navegador nem banco (dá para testar isoladas).

Campos da lista de reservas da API do HITS (GET api/Reservation?Status[]=1..4
&CheckInStartDate=&CheckInEndDate=), mapeados no projeto de origem
(mapeamento-hits-insercao/LEIA-ME.md): IdReservation (voucher), Status
(1 = Confirmada) / StatusDesc, IsGroup (texto "SIM"/"NÃO"), CreditStateDesc
(crédito Nenhum/Parcial/Total), CheckIn, CheckOut, Amount, MainGuest,
SalesChannelName e IdReservationChannelManager (localizador do canal).

A lista não traz se a reserva é faturada: isso sai da observação da reserva
(modelo da equipe, docs/HITS/historico_aprendizado.md: a observação da
faturada abre com "FATURAR DIÁRIAS..."; as antigas têm "FATURADO PARA CNPJ").
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import date, timedelta

SITUACOES = ("sem_credito", "parcial", "paga")
A_COBRAR = ("sem_credito", "parcial")
# "Cobrar agora": check-in de hoje até daqui a 3 dias.
DIAS_COBRAR_AGORA = 3
DIAS_PADRAO = 3   # 2026-12-15: o mesmo período de "Cobrar agora" (antes 15)
DIAS_MAXIMO = 60

TIPOS_MARCA = {"cobrado": "CRÉDITO COBRADO", "cartao_invalido": "CARTÃO INVÁLIDO"}


def sem_acento(texto) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(c))


def situacao_credito(texto) -> str | None:
    """CreditStateDesc do HITS -> 'sem_credito' | 'parcial' | 'paga' (None se desconhecido)."""
    # Também em inglês: sem o idioma pedido, a API responde "None", "Partially",
    # "Full" (achado ao vivo em 2026-12-15).
    t = sem_acento(texto).strip().casefold()
    if t in {"nenhum", "nenhuma", "sem credito", "none"}:
        return "sem_credito"
    if t.startswith("parcial") or t.startswith("partial"):
        return "parcial"
    if t in {"total", "integral", "pago", "paga", "full", "paid"}:
        return "paga"
    return None


def e_grupo(item: dict) -> bool:
    valor = item.get("IsGroup")
    if isinstance(valor, bool):
        return valor
    return sem_acento(valor).strip().casefold() in {"sim", "s", "true", "1", "yes", "y"}


def confirmada(item: dict) -> bool:
    if str(item.get("Status") or "").strip() == "1":
        return True
    return sem_acento(item.get("StatusDesc")).strip().casefold().startswith(("confirmad", "confirmed"))


def faturada(observacao: str) -> bool:
    """A observação da reserva diz que ela é faturada (FATURAR / FATURADO / FATURADA)."""
    return bool(re.search(r"\bFATURA(R|DO|DA)\b", sem_acento(observacao).upper()))


def _data(texto) -> str | None:
    """'2026-12-15T00:00:00' / '15/12/2026' -> '2026-12-15'."""
    t = str(texto or "")
    if re.match(r"\d{4}-\d{2}-\d{2}", t):
        return t[:10]
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", t)
    return f"{m[3]}-{m[2]}-{m[1]}" if m else None


def _numero(valor) -> float:
    try:
        return round(float(valor or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _primeiro(item: dict, *chaves) -> str:
    for chave in chaves:
        valor = item.get(chave)
        if isinstance(valor, dict):
            valor = valor.get("CompanyName") or valor.get("Name")
        if valor not in (None, ""):
            return " ".join(str(valor).split())
    return ""


def item_da_lista(item: dict, hotel: str) -> dict:
    """Uma linha da lista do HITS no formato do Crédito."""
    return {
        "hotel": hotel,
        "voucher": str(item.get("IdReservation") or item.get("Voucher") or "").strip(),
        "localizador": _primeiro(item, "IdReservationChannelManager"),
        "hospede": _primeiro(item, "MainGuest"),
        # O nome da empresa na lista não foi mapeado ao vivo: tenta os nomes
        # prováveis e, para as reservas a cobrar, a coleta completa com o
        # detalhe da reserva (Company.CompanyName).
        "empresa": _primeiro(item, "CompanyName", "Company", "CompanyTradeName", "EntityName"),
        "canal": _primeiro(item, "SalesChannelName"),
        "check_in": _data(item.get("CheckIn")),
        "check_out": _data(item.get("CheckOut")),
        "valor": _numero(item.get("Amount")),
        "situacao": situacao_credito(item.get("CreditStateDesc")),
    }


# Pedidos de 2026-12-15: o Crédito é das reservas cobradas com crédito (cartão
# virtual dos canais). Não entram as da CENTRAL DE RESERVAS nem as da
# RECEPÇÃO, BALCÃO ou WALK-IN — no canal (SalesChannelName) OU na empresa da
# reserva. Compara sem acento, maiúscula, espaço nem hífen ("Walk in" = "WALK-IN"),
# por trecho. CREDITO_CANAIS_FORA no .env acrescenta outros, separados por vírgula.
CANAIS_FORA = ("CENTRAL DE RESERVA", "RECEPCAO", "BALCAO", "WALK-IN")


def _compacto(texto) -> str:
    return re.sub(r"[^A-Z0-9]", "", sem_acento(texto).upper())


def canais_fora() -> tuple[str, ...]:
    extras = os.environ.get("CREDITO_CANAIS_FORA", "").split(",")
    return tuple(c for c in (_compacto(t) for t in (*CANAIS_FORA, *extras)) if c)


def canal_fora(*textos) -> bool:
    """Algum dos textos (canal, empresa) é da Central, recepção, balcão ou walk-in?"""
    trechos = canais_fora()
    return any(t and any(trecho in t for trecho in trechos) for t in (_compacto(x) for x in textos))


# Pedido de 2026-12-15: o Crédito SÓ considera estes canais de venda
# (SalesChannelName, comparado como em canal_fora: sem acento, espaço nem
# hífen, por trecho). CREDITO_CANAIS no .env, separado por vírgula, troca a lista.
CANAIS_CREDITO = ("BOOKING", "EXPEDIA", "DECOLAR", "EZ LINK", "CANAL TMC", "KOMBIE", "HRS")
# Motor de reservas: o HITS traz canal "MOTOR DE RESERVAS" e o nome do hotel na
# empresa ("TRI HOTEL CANELA", "TRI HOTEL E FLAT CAXIAS"...). Só entram as que
# têm o nome de um hotel; no mesmo canal aparecem "WHATSAPP CENTRAL",
# "TRANSFÊRENCIA ENTRE UNIDADES" etc., que ficam de fora. A empresa vale se
# começa com um destes trechos; CREDITO_EMPRESAS_MOTOR acrescenta outras grafias.
CANAL_MOTOR = "MOTOR DE RESERVA"
EMPRESAS_MOTOR = ("TRI HOTEL",)


def _lista_env(nome: str, padrao: tuple[str, ...], substitui: bool) -> tuple[str, ...]:
    extras = [t for t in os.environ.get(nome, "").split(",") if t.strip()]
    textos = extras if (substitui and extras) else [*padrao, *extras]
    return tuple(c for c in (_compacto(t) for t in textos) if c)


def tipo_do_canal(canal) -> str | None:
    """'canal' (da lista), 'motor' (motor de reservas) ou None (não entra)."""
    texto = _compacto(canal)
    if not texto:
        return None
    if _compacto(CANAL_MOTOR) in texto:
        return "motor"
    return "canal" if any(c in texto for c in _lista_env("CREDITO_CANAIS", CANAIS_CREDITO, True)) else None


def empresa_do_motor(empresa) -> bool:
    """A empresa é o nome de um hotel da rede (reserva feita no motor)?"""
    texto = _compacto(empresa)
    return bool(texto) and any(texto.startswith(p) for p in _lista_env("CREDITO_EMPRESAS_MOTOR", EMPRESAS_MOTOR, False))


def canal_considerado(canal, empresa=None) -> bool:
    """Canal da lista, ou motor de reservas com o nome do hotel na empresa.
    Do motor sem empresa conhecida (reserva paga, cujo detalhe não é lido) entra."""
    tipo = tipo_do_canal(canal)
    if tipo == "motor":
        return not _compacto(empresa) or empresa_do_motor(empresa)
    return tipo == "canal"


def considerada(canal, empresa) -> bool:
    """Uma reserva já guardada entra no Crédito? (tela e relatório: a regra vale
    na hora, sem esperar a próxima coleta.)"""
    return not canal_fora(canal, empresa) and canal_considerado(canal, empresa)


def entra_no_credito(item: dict) -> str | None:
    """Motivo para a reserva NÃO entrar no Crédito, ou None se entra
    (a faturada só se sabe depois, pela observação)."""
    if not confirmada(item):
        return "nao_confirmada"
    if e_grupo(item):
        return "grupo"
    if canal_fora(item.get("SalesChannelName"), _primeiro(item, "CompanyName", "Company", "CompanyTradeName",
                                                          "EntityName")):
        return "canal_fora"
    if not tipo_do_canal(item.get("SalesChannelName")):
        return "canal_nao_considerado"
    if situacao_credito(item.get("CreditStateDesc")) is None:
        return "credito_desconhecido"
    return None


# O detalhe da reserva (faturada? empresa? quanto foi pago?) fica guardado e só
# é lido de novo depois disto (pedido de 2026-12-15: o mínimo de requisições).
DIAS_DETALHE_VALIDO = 7


def precisa_ler_detalhe(guardado: dict | None, situacao: str, hoje: date | None = None) -> bool:
    """Ler a reserva no HITS? Só se nunca foi lida, se virou parcial desde a
    última leitura (o valor pago mudou) ou se a leitura tem mais de 7 dias."""
    if not guardado:
        return True
    if situacao == "parcial" and guardado.get("situacao") != "parcial":
        return True
    lido = str(guardado.get("lido_em") or "")[:10]
    limite = ((hoje or date.today()) - timedelta(days=DIAS_DETALHE_VALIDO)).isoformat()
    return not lido or lido < limite


def periodo(dias: int | None, hoje: date | None = None) -> tuple[str, str]:
    """Check-in de hoje até hoje + `dias` (1 a 60)."""
    hoje = hoje or date.today()
    dias = DIAS_PADRAO if dias is None else dias
    if not 1 <= dias <= DIAS_MAXIMO:
        raise ValueError(f"O período de check-in vai de 1 a {DIAS_MAXIMO} dias.")
    return hoje.isoformat(), (hoje + timedelta(days=dias)).isoformat()


def cobrar_agora(reserva: dict, cobrada: bool, hoje: date | None = None) -> bool:
    """Check-in nos próximos 3 dias, sem crédito ou parcial, e ninguém marcou "Já cobrei"."""
    hoje = hoje or date.today()
    if cobrada or reserva.get("situacao") not in A_COBRAR or not reserva.get("check_in"):
        return False
    return hoje.isoformat() <= reserva["check_in"] <= (hoje + timedelta(days=DIAS_COBRAR_AGORA)).isoformat()


def linha_observacao(tipo: str, quando: date, nome: str, recepcao: bool = False) -> str:
    """Linha que vai na Observação Recepção: 'CRÉDITO COBRADO - 15/12/2026 - Nome'
    ('CRÉDITO COBRADO PELA RECEPÇÃO - ...' quando foi a recepção que cobrou)."""
    if tipo not in TIPOS_MARCA:
        raise ValueError(f"Marca desconhecida: {tipo}")
    nome = " ".join(str(nome or "").split())
    if not nome:
        raise ValueError("Falta o nome de quem marcou.")
    rotulo = TIPOS_MARCA[tipo] + (" PELA RECEPÇÃO" if recepcao and tipo == "cobrado" else "")
    return f"{rotulo} - {quando.strftime('%d/%m/%Y')} - {nome}"
