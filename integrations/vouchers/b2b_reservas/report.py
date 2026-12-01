from __future__ import annotations

import copy
import json
import re
from typing import Any

from integrations.outlook.message import MensagemEmail
from integrations.outlook.privacy import mascarar_email, mascarar_nome, redigir_assunto


def _ocultar_cnpj(valor: str | None) -> str | None:
    if not valor:
        return valor
    compacto = re.sub(r"[^A-Za-z0-9]", "", valor)
    return f"{'*' * max(0, len(compacto) - 4)}{compacto[-4:]}" if compacto else "[omitido]"


def _dados_para_saida(dados: dict[str, Any], revelar: bool) -> dict[str, Any]:
    saida = copy.deepcopy(dados)
    if revelar:
        return saida
    hospede = saida["hospede"]
    if hospede.get("nome_principal"):
        hospede["nome_principal"] = mascarar_nome(hospede["nome_principal"])
    hospede["demais_hospedes"] = [mascarar_nome(nome) for nome in hospede.get("demais_hospedes", [])]
    agencia = saida["agencia"]
    if agencia.get("nome"):
        agencia["nome"] = mascarar_nome(agencia["nome"])
    if agencia.get("nome_faturamento"):
        agencia["nome_faturamento"] = mascarar_nome(agencia["nome_faturamento"])
    if agencia.get("email_contato"):
        agencia["email_contato"] = mascarar_email(agencia["email_contato"])
    agencia["cnpj"] = _ocultar_cnpj(agencia.get("cnpj"))
    agencia["cnpj_original"] = _ocultar_cnpj(agencia.get("cnpj_original"))
    pagamento = saida.get("pagamento", {})
    if pagamento.get("empresa_nome"):
        pagamento["empresa_nome"] = mascarar_nome(pagamento["empresa_nome"])
    pagamento["empresa_cnpj"] = _ocultar_cnpj(pagamento.get("empresa_cnpj"))
    pagamento["empresa_cnpj_original"] = _ocultar_cnpj(pagamento.get("empresa_cnpj_original"))
    saida["hits"]["email_contato_hospede"] = agencia.get("email_contato")
    saida["hits"]["empresa_cnpj"] = _ocultar_cnpj(saida["hits"].get("empresa_cnpj"))
    observacao = saida["hits"].get("observacao_hits")
    if observacao:
        for chave in ("localizador", "numero_confirmacao", "identificador_portal"):
            identificador = saida["reserva"].get(chave)
            if identificador and len(str(identificador)) > 4:
                oculto = f"{'*' * (len(str(identificador)) - 4)}{str(identificador)[-4:]}"
                observacao = observacao.replace(str(identificador), oculto)
        saida["hits"]["observacao_hits"] = observacao
    for chave in ("localizador", "numero_confirmacao", "identificador_portal"):
        valor = saida["reserva"].get(chave)
        if valor and len(str(valor)) > 4:
            saida["reserva"][chave] = f"{'*' * (len(str(valor)) - 4)}{str(valor)[-4:]}"
    auditoria = saida.get("auditoria", {})
    auditoria.pop("valores_originais", None)
    opcoes = auditoria.get("opcoes_candidatas", {})
    for campo, valores in list(opcoes.items()):
        if any(chave in campo for chave in ("hospede", "nome", "faturamento")):
            opcoes[campo] = [mascarar_nome(v) for v in valores]
        elif "email" in campo:
            opcoes[campo] = [
                ", ".join(mascarar_email(email) for email in re.findall(
                    r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", v
                )) or "[endereço omitido]"
                for v in valores
            ]
        elif "cnpj" in campo:
            opcoes[campo] = [_ocultar_cnpj(v) for v in valores]
        elif any(chave in campo for chave in ("localizador", "confirmacao", "identificador")):
            opcoes[campo] = [f"{'*' * max(0, len(str(v)) - 4)}{str(v)[-4:]}" for v in valores]
    return saida


def imprimir_relatorio(mensagem: MensagemEmail, links_count: int, dados: dict[str, Any], *, revelar: bool = False) -> None:
    saida = _dados_para_saida(dados, revelar)
    origem = {
        "remetente": mensagem.remetente_nome if revelar else mascarar_nome(mensagem.remetente_nome),
        "email": mensagem.remetente_email if revelar else mascarar_email(mensagem.remetente_email),
        "assunto": mensagem.assunto if revelar else redigir_assunto(mensagem.assunto),
        "recebido_em": mensagem.recebido_em.isoformat() if mensagem.recebido_em else None,
        "id": mensagem.id,
        "quantidade_links_email": links_count,
        "possui_anexos": mensagem.tem_anexos,
    }
    print("\n=== VOUCHER B2B RESERVAS ===")
    if saida["reserva"].get("status_portal") == "CANCELADA":
        print("*** RESERVA CANCELADA — dados extraídos para conferência ***")
    elif saida["reserva"].get("status_portal"):
        print(f"Status no portal: {saida['reserva']['status_portal']}")
    print("Mensagem de origem:")
    for rotulo, valor in origem.items():
        print(f"  {rotulo}: {valor}")
    print("\nHóspede:")
    print(f"  principal: {saida['hospede']['nome_principal']}")
    print(f"  demais: {saida['hospede']['demais_hospedes']}")
    print(f"  quantidade: {saida['hospede']['quantidade_hospedes']}")
    print("Agência:")
    for campo, valor in saida["agencia"].items():
        print(f"  {campo}: {valor}")
    for titulo, chave in (("Acomodação", "acomodacao"), ("Pagamento e cobranças", "pagamento"), ("Período", "periodo"),
                          ("Financeiro", "financeiro"), ("Identificação da reserva", "reserva"),
                          ("Preparação HITS", "hits")):
        print(f"{titulo}:")
        for campo, valor in saida[chave].items():
            print(f"  {campo}: {valor}")
    documento = saida.get("auditoria", {}).get("documento", {})
    if documento:
        print("Origem e leitura do documento:")
        for campo in ("origem", "status_http", "resultado_leitura", "formato", "content_type", "tamanho_bytes", "sha256", "conteudo_registrado_em"):
            if campo in documento:
                print(f"  {campo}: {documento[campo]}")
    print("Conferência humana:")
    for campo in ("campos_encontrados", "campos_ausentes", "campos_ambiguos", "status"):
        print(f"  {campo}: {saida['validacao'][campo]}")
    print("\nJSON estruturado:")
    print(json.dumps(saida, ensure_ascii=False, indent=2))

