from __future__ import annotations

import re
from datetime import date
from typing import Any


_OBRIGATORIOS = {
    "hospede.nome_principal": ("hospede", "nome_principal"),
    "hotel.nome": ("hotel", "nome"),
    "agencia.email_contato": ("agencia", "email_contato"),
    "agencia.cnpj": ("agencia", "cnpj"),
    "acomodacao.categoria": ("acomodacao", "categoria"),
    "acomodacao.tipo_apartamento_ou_composicao": ("acomodacao", "tipo_apartamento"),
    "periodo.checkin": ("periodo", "checkin"),
    "periodo.checkout": ("periodo", "checkout"),
    "financeiro.valor_diaria": ("financeiro", "valor_diaria"),
    "reserva.localizador_ou_numero_confirmacao": ("reserva", "localizador"),
}


def validar(dados: dict[str, Any]) -> dict[str, Any]:
    encontrados: list[str] = []
    ausentes: list[str] = []
    ambiguos: list[str] = []
    for nome, (grupo, campo) in _OBRIGATORIOS.items():
        valor = dados.get(grupo, {}).get(campo)
        if nome.endswith("tipo_apartamento_ou_composicao"):
            valor = valor or dados[grupo].get("composicao") or dados.get("hits", {}).get("composicao_quarto")
        if nome.endswith("localizador_ou_numero_confirmacao"):
            valor = valor or dados[grupo].get("numero_confirmacao")
        if valor is None or valor == "":
            ausentes.append(nome)
        else:
            encontrados.append(nome)

    cnpj = dados["agencia"].get("cnpj")
    if cnpj and (len(re.sub(r"[^A-Za-z0-9]", "", cnpj)) != 14
                 or not re.sub(r"[^A-Za-z0-9]", "", cnpj)[-2:].isdigit()):
        ambiguos.append("agencia.cnpj (formato inválido; conferência necessária)")
    email = dados["agencia"].get("email_contato")
    if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        ambiguos.append("agencia.email_contato (formato inválido; conferência necessária)")

    pagamento = dados.get("pagamento", {})
    if pagamento.get("instrucoes_cobranca") and not pagamento.get("modalidade"):
        ambiguos.append("pagamento.modalidade (instrucoes de cobranca requerem conferencia)")
    if pagamento.get("modalidade") == "FATURADO":
        # Desde 2026-12-10 a empresa e o CNPJ do HITS são sempre os da agência
        # ("Reservado por"); o CNPJ do bloco Empresa só fica registrado. Achado
        # em 2026-12-11 (25642997, Multicidades): voucher faturado sem CNPJ na
        # linha "Empresa:" ficava bloqueado à toa. Ausente não bloqueia mais.
        cnpj_empresa = pagamento.get("empresa_cnpj")
        if cnpj_empresa and (len(re.sub(r"[^A-Za-z0-9]", "", cnpj_empresa)) != 14
              or not re.sub(r"[^A-Za-z0-9]", "", cnpj_empresa)[-2:].isdigit()):
            ambiguos.append("pagamento.empresa_cnpj (formato invalido; conferencia necessaria)")

    checkin, checkout = dados["periodo"].get("checkin"), dados["periodo"].get("checkout")
    if checkin and checkout:
        try:
            entrada = date.fromisoformat(checkin)
            saida = date.fromisoformat(checkout)
            if saida <= entrada:
                ambiguos.append("periodo (checkout não é posterior ao checkin)")
            else:
                dados["periodo"]["quantidade_diarias"] = (saida - entrada).days
        except ValueError:
            ambiguos.append("periodo (data inválida)")

    ambiguos.extend(dados.get("auditoria", {}).get("opcoes_candidatas", {}).keys())
    dados["validacao"] = {
        "campos_encontrados": encontrados,
        "campos_ausentes": ausentes,
        "campos_ambiguos": sorted(set(ambiguos)),
        "status": "AGUARDANDO_VALIDACAO",
    }
    return dados

