from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime


def _sem_acentos(valor: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", valor.casefold()) if not unicodedata.combining(c))


LABELS = {
    "codigo_reserva": ("codigo da reserva", "localizador", "booking reference", "reservation number"),
    "codigo_voucher": ("codigo do voucher", "voucher number", "voucher"),
    "hotel": ("hotel", "propriedade", "property"),
    "hospede": ("hospede", "hospede principal", "guest name", "nome do hospede"),
    "entrada": ("check-in", "check in", "data de entrada", "arrival"),
    "saida": ("check-out", "check out", "data de saida", "departure"),
    "adultos": ("adultos", "adults"),
    "criancas": ("criancas", "children"),
    "quartos": ("quartos", "rooms"),
    "moeda": ("moeda", "currency"),
    "valor_total_original": ("valor total", "total price", "total amount"),
    "politica_cancelamento": ("politica de cancelamento", "cancellation policy"),
}


@dataclass
class ReservaVoucher:
    portal_origem: str | None = None
    codigo_reserva: str | None = None
    codigo_voucher: str | None = None
    data_confirmacao: str | None = None
    hotel: str | None = None
    hospede: str | None = None
    documento_hospede: str | None = None
    telefone: str | None = None
    email: str | None = None
    nacionalidade: str | None = None
    entrada: str | None = None
    saida: str | None = None
    diarias: int | None = None
    adultos: int | None = None
    criancas: int | None = None
    idades_criancas: list[int] | None = None
    quartos: int | None = None
    categoria: str | None = None
    alimentacao: str | None = None
    moeda: str | None = None
    valores_originais: dict[str, str] = field(default_factory=dict)
    forma_pagamento: str | None = None
    responsavel_pagamento: str | None = None
    faturamento: str | None = None
    comissao_original: str | None = None
    politica_cancelamento: str | None = None
    solicitacoes_especiais: str | None = None
    observacoes: str | None = None
    campos_fonte: dict[str, str] = field(default_factory=dict)

    def json_dict(self) -> dict:
        return asdict(self)


def normalizar(texto: str, portal_origem: str | None = None) -> ReservaVoucher:
    reserva = ReservaVoucher(portal_origem=portal_origem)
    linhas = [linha.strip() for linha in texto.splitlines() if linha.strip()]
    labels_por_nome = {
        _sem_acentos(rotulo): campo
        for campo, rotulos in LABELS.items()
        for rotulo in rotulos
    }
    encontrados: set[str] = set()
    for original in linhas:
        divisao = re.match(r"^\s*(.*?)\s*[:#-]\s*(.+?)\s*$", original)
        if not divisao:
            continue
        campo = labels_por_nome.get(_sem_acentos(divisao.group(1)))
        valor = divisao.group(2).strip()
        if not campo or campo in encontrados or not valor:
            continue
        encontrados.add(campo)
        destino = campo
        if campo == "valor_total_original":
            reserva.valores_originais[campo] = valor
        elif campo in {"entrada", "saida"}:
            setattr(reserva, campo, _data_iso(valor))
        elif campo in {"adultos", "criancas", "quartos"}:
            numero = re.search(r"\d+", valor)
            setattr(reserva, campo, int(numero.group()) if numero else None)
        else:
            setattr(reserva, destino, valor)
        reserva.campos_fonte[destino] = original
    return reserva


def _data_iso(valor: str) -> str | None:
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(valor[:10], formato).date().isoformat()
        except ValueError:
            pass
    return None

