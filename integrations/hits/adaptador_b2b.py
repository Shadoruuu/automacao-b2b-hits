"""Converte o voucher B2B extraído (dict aninhado de integrations.vouchers)
na Reserva plana que o robô do HITS grava.

Também decide o que BLOQUEIA a gravação: qualquer dúvida no voucher vira
bloqueio para conferência humana, nunca palpite gravado no HITS.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from . import config
from .erros import ErroValidacao
from .regras import arrumacoes_da_reserva, formatar_valor_brl, nivel_da_categoria_vendida, resolver_hotel
from .reserva import Reserva


@dataclass
class ResultadoAdaptacao:
    reserva: Reserva | None
    bloqueios: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    @property
    def pode_gravar(self) -> bool:
        return self.reserva is not None and not self.bloqueios


def _decimal(valor) -> Decimal | None:
    """'195.00', '1.850,00', '1,850.00', 'R$ 195,00' -> Decimal."""
    if valor is None:
        return None
    texto = "".join(c for c in str(valor) if c.isdigit() or c in ",.")
    if not texto:
        return None
    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            texto = texto.replace(".", "").replace(",", ".")
        else:
            texto = texto.replace(",", "")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return Decimal(texto)
    except InvalidOperation:
        return None


def _data_br(iso: str | None) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""


def adaptar(voucher: dict, hoteis: list[dict] | None = None) -> ResultadoAdaptacao:
    hoteis = config.HOTEIS_REDE if hoteis is None else hoteis
    bloqueios: list[str] = []
    avisos: list[str] = []

    if voucher.get("portal") != "B2B_RESERVAS":
        return ResultadoAdaptacao(None, [f"Portal não suportado: {voucher.get('portal')!r}."])
    reserva_portal = voucher.get("reserva") or {}
    hospede = voucher.get("hospede") or {}
    acomodacao = voucher.get("acomodacao") or {}
    periodo = voucher.get("periodo") or {}
    financeiro = voucher.get("financeiro") or {}
    pagamento = voucher.get("pagamento") or {}
    agencia = voucher.get("agencia") or {}
    hits = voucher.get("hits") or {}
    validacao = voucher.get("validacao") or {}

    if reserva_portal.get("status_portal") == "CANCELADA":
        bloqueios.append("O voucher indica reserva CANCELADA.")
    bloqueios += [f"Campo ausente no voucher: {c}" for c in validacao.get("campos_ausentes", [])]
    bloqueios += [f"Campo a conferir no voucher: {c}" for c in validacao.get("campos_ambiguos", [])]

    localizador = reserva_portal.get("numero_confirmacao") or reserva_portal.get("localizador")
    if not localizador:
        bloqueios.append("Sem número de confirmação/localizador: não há como checar duplicidade no HITS.")

    hotel_lido = (voucher.get("hotel") or {}).get("nome") or ""
    hotel = ""
    if hotel_lido:
        try:
            hotel = resolver_hotel(hotel_lido, hoteis)
        except ErroValidacao:
            bloqueios.append(f"Hotel '{hotel_lido}' não está em hoteis_rede.yaml.")

    quantidade = hospede.get("quantidade_hospedes")
    if not quantidade:
        bloqueios.append("Quantidade de hóspedes não identificada.")
    composicao = hits.get("composicao_quarto")
    if not composicao:
        bloqueios.append("Composição do quarto (CASAL/TWIN) não definida.")
    unidades = acomodacao.get("quantidade_unidades")
    if unidades and int(unidades) > 1:
        bloqueios.append(f"Voucher com {unidades} quartos: o robô grava 1 apartamento por reserva.")

    moeda = financeiro.get("moeda")
    if moeda and moeda != "BRL":
        bloqueios.append(f"Moeda {moeda}: o HITS recebe valores em BRL.")
    categoria = acomodacao.get("categoria")
    if not categoria:
        bloqueios.append("Categoria não informada no voucher: o robô não escolhe categoria às cegas.")
    elif not nivel_da_categoria_vendida(categoria):
        bloqueios.append(f"Categoria {categoria!r} do voucher não é Luxo nem Standard: escolha manual.")
    elif not moeda:
        avisos.append("Moeda não informada no voucher; assumido BRL.")

    noites = periodo.get("quantidade_diarias")
    diaria = _decimal(financeiro.get("valor_diaria"))
    total_informado = _decimal(financeiro.get("valor_total"))
    total = None
    if total_informado is not None:
        total = total_informado
        if diaria is not None and noites and abs(diaria * noites - total_informado) >= Decimal("0.01"):
            avisos.append(f"Total do voucher ({total_informado}) difere de diária × noites ({diaria * noites}).")
    elif diaria is not None and noites:
        total = diaria * noites
        avisos.append(f"Total calculado: diária {diaria} × {noites} noite(s) = {total}.")
    if total is None:
        bloqueios.append("Valor total da hospedagem não pôde ser determinado.")

    email = hits.get("email_contato_hospede") or ""
    if not email:
        bloqueios.append("Sem e-mail de contato: o HITS exige ao menos um contato.")

    if pagamento.get("modalidade") == "FATURADO":
        empresa = pagamento.get("empresa_nome") or ""
    else:
        empresa = agencia.get("nome_faturamento") or agencia.get("nome") or ""

    dados = {
        "portal": "B2B_RESERVAS",
        "numero_confirmacao": localizador or "",
        # Canal da reserva: as regras de composição/categoria do B2B só valem
        # para ele (2026-12-08; outros canais virão pelo código-mãe).
        "canal": "B2B",
        "numero_reserva": localizador or "",
        "reserva": dict(reserva_portal),
        "nome_hospede": hospede.get("nome_principal") or "",
        "email_hospede": email,
        "celular_hospede": "",
        "hotel": hotel,
        "hotel_voucher": hotel_lido,
        "data_entrada": _data_br(periodo.get("checkin")),
        "data_saida": _data_br(periodo.get("checkout")),
        "qtd_hospedes": str(quantidade or ""),
        "tipo_quarto": composicao or "",
        # Idades das crianças, quando o voucher trouxer (o leitor B2B ainda não
        # as extrai): criança de até 5 anos completos não ocupa cama na categoria
        # nem na arrumação (2026-12-08).
        "idades_criancas": list(hospede.get("idades_criancas") or []),
        "categoria_voucher": acomodacao.get("categoria") or "",
        "categoria_obrigatoria": nivel_da_categoria_vendida(acomodacao.get("categoria")) or "",
        "valor": formatar_valor_brl(float(total)) if total is not None else "",
        "agencia": agencia.get("nome") or "",
        "empresa": empresa,
        "empresa_cnpj": hits.get("empresa_cnpj") or "",
        "forma_pagamento": pagamento.get("modalidade") or "",
        "observacoes": "",
        "observacao_hits": hits.get("observacao_hits") or "",
        "auditoria": voucher.get("auditoria") or {},
    }
    # Arrumação segue a composição do voucher (2026-12-03), sem o bebê (2026-12-08).
    dados["arrumacao"] = arrumacoes_da_reserva(dados)
    reserva = Reserva(dados=dados)
    faltantes = reserva.campos_faltantes()
    if faltantes:
        bloqueios.append(f"Campos obrigatórios do HITS vazios: {', '.join(faltantes)}.")
    return ResultadoAdaptacao(reserva, list(dict.fromkeys(bloqueios)), avisos)


# ------------------------------------------------------------ cancelamento
@dataclass
class PedidoCancelamento:
    """E-mail do portal avisando que a reserva foi cancelada (2026-12-08).
    O robô acha a reserva no HITS pelo Localizador do Canal e confere hotel
    e check-in antes de cancelar."""
    localizador: str
    hotel: str
    hotel_voucher: str
    check_in: str           # dd/mm/aaaa
    check_out: str
    bloqueios: list[str] = field(default_factory=list)

    @property
    def pode_cancelar(self) -> bool:
        return not self.bloqueios


def e_cancelamento(voucher: dict) -> bool:
    return (voucher.get("reserva") or {}).get("status_portal") == "CANCELADA"


def adaptar_cancelamento(voucher: dict, hoteis: list[dict] | None = None) -> PedidoCancelamento:
    """Só o que o cancelamento precisa: localizador, hotel e período. Sem
    qualquer um deles, bloqueia: cancelar a reserva errada não tem volta."""
    hoteis = config.HOTEIS_REDE if hoteis is None else hoteis
    bloqueios: list[str] = []
    if voucher.get("portal") != "B2B_RESERVAS":
        bloqueios.append(f"Portal não suportado: {voucher.get('portal')!r}.")
    if not e_cancelamento(voucher):
        bloqueios.append("O e-mail não indica cancelamento.")
    reserva_portal = voucher.get("reserva") or {}
    localizador = str(reserva_portal.get("numero_confirmacao") or reserva_portal.get("localizador") or "").strip()
    if not localizador:
        bloqueios.append("Sem número da reserva no e-mail de cancelamento: não há como achá-la no HITS.")
    hotel_lido = (voucher.get("hotel") or {}).get("nome") or ""
    hotel = ""
    if not hotel_lido:
        bloqueios.append("Hotel não identificado no e-mail de cancelamento.")
    else:
        try:
            hotel = resolver_hotel(hotel_lido, hoteis)
        except ErroValidacao:
            bloqueios.append(f"Hotel '{hotel_lido}' não está em hoteis_rede.yaml.")
    periodo = voucher.get("periodo") or {}
    check_in, check_out = _data_br(periodo.get("checkin")), _data_br(periodo.get("checkout"))
    if not check_in:
        bloqueios.append("Check-in não identificado: o robô confere a data antes de cancelar.")
    return PedidoCancelamento(localizador, hotel, hotel_lido, check_in, check_out, list(dict.fromkeys(bloqueios)))
