from __future__ import annotations

from typing import Any


def novo_voucher(portal: str) -> dict[str, Any]:
    """Cria a estrutura comum, sem preencher campos que não foram observados."""
    return {
        "portal": portal,
        "hospede": {"nome_principal": None, "demais_hospedes": [], "quantidade_hospedes": None},
        "hotel": {"nome": None, "cidade_uf": None},
        "agencia": {
            "nome": None, "email_contato": None, "cnpj": None,
            "cnpj_original": None, "nome_faturamento": None,
        },
        "acomodacao": {
            "categoria": None, "descricao_categoria": None, "tipo_apartamento": None,
            "composicao": None, "quantidade_unidades": None,
        },
        "periodo": {
            "checkin": None, "checkout": None, "quantidade_diarias": None,
            "checkin_original": None, "checkout_original": None,
        },
        "financeiro": {
            "valor_diaria": None, "valor_diaria_original": None, "moeda": None,
            "valor_total": None, "valor_total_original": None, "taxas_adicionais": [],
        },
        "pagamento": {
            "modalidade": None,
            "empresa_nome": None,
            "empresa_cnpj": None,
            "empresa_cnpj_original": None,
            "instrucoes_cobranca": [],
            "meio_pagamento_informado": None,
            "estacionamento_com_custo": False,
            # "EXTRAS (EXCETO ...)" quando "Despesas autorizadas" cobre extras.
            "despesas_extras": None,
        },
        "reserva": {"localizador": None, "numero_confirmacao": None, "identificador_portal": None, "status_portal": None},
        "hits": {
            "email_contato_hospede": None,
            "empresa_cnpj": None,
            "composicao_quarto": None,
            "observacao_hits": None,
        },
        "validacao": {
            "campos_encontrados": [], "campos_ausentes": [], "campos_ambiguos": [],
            "status": "AGUARDANDO_VALIDACAO",
        },
        "auditoria": {"fontes": {}, "valores_originais": {}, "opcoes_candidatas": {}},
    }

