"""Extrator do voucher B2B Reservas (sem rede, sem Outlook)."""
from __future__ import annotations

import re

from integrations.vouchers.b2b_reservas.extractor import extrair


def test_campos_principais_do_pdf(voucher_extraido):
    d = voucher_extraido
    assert d["hospede"]["nome_principal"] == "MARIA DE TESTE"
    assert d["hospede"]["quantidade_hospedes"] == 1
    assert d["reserva"]["numero_confirmacao"] == "99887766"
    assert d["reserva"]["localizador"] is None
    assert d["acomodacao"]["categoria"] == "LUXO"
    assert d["financeiro"]["valor_diaria"] == "195.00"
    assert d["financeiro"]["moeda"] == "BRL"
    assert d["agencia"]["email_contato"] == "reservas@agenciaexemplo.com.br"
    assert d["agencia"]["cnpj"] == "11222333000181"
    assert d["pagamento"]["empresa_cnpj"] == "44555666000177"


def test_datas_vem_da_faixa_de_diarias(voucher_extraido):
    periodo = voucher_extraido["periodo"]
    assert (periodo["checkin"], periodo["checkout"]) == ("2026-12-07", "2026-12-10")
    assert periodo["quantidade_diarias"] == 3
    assert voucher_extraido["auditoria"]["fontes"]["periodo.checkin"]["rotulo"].startswith("Diárias")


def test_hotel_em_varias_linhas_ate_cidade_uf(voucher_extraido):
    assert voucher_extraido["hotel"] == {"nome": "TRI HOTEL SMART CHAPECO", "cidade_uf": "CHAPECO, SC"}


def test_voucher_completo_nao_tem_pendencias(voucher_extraido):
    assert voucher_extraido["validacao"]["campos_ausentes"] == []
    assert voucher_extraido["validacao"]["campos_ambiguos"] == []


def test_pagamento_cartao_vira_cv_e_token_e_omitido(voucher_extraido):
    pagamento = voucher_extraido["pagamento"]
    assert pagamento["modalidade"] == "CV"
    assert all("ZZ99TOK" not in instrucao for instrucao in pagamento["instrucoes_cobranca"])
    # A continuação "TAXA TURISMO" da linha anterior é juntada à instrução.
    assert any(i.endswith("EXCETO TAXA TURISMO") for i in pagamento["instrucoes_cobranca"])


def test_um_hospede_prepara_casal_com_observacao_sgl(voucher_extraido):
    assert voucher_extraido["hits"]["composicao_quarto"] == "CASAL"
    assert voucher_extraido["hits"]["observacao_hits"] == (
        "SGL LUXO R$ 195,00\nB2B (99887766)\nPAGTO DAS DIÁRIAS VIA CV (B2B)\nNF CONFORME VOUCHER"
        "\nESTACIONAMENTO COM CUSTO"
    )


def test_dois_hospedes_sem_composicao_explicita_usa_twin(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("Hóspede 1\n Nome: MARIA DE TESTE",
                                      "Hóspede 1\n Nome: MARIA DE TESTE\nHóspede 2\n Nome: JOSE DE TESTE")
    d = extrair(texto)
    assert d["hospede"]["quantidade_hospedes"] == 2
    assert d["hospede"]["demais_hospedes"] == ["JOSE DE TESTE"]
    assert d["hits"]["composicao_quarto"] == "TWIN"
    assert d["hits"]["observacao_hits"].startswith("TWIN LUXO R$ 195,00")


def test_dois_hospedes_com_casal_explicito(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("Hóspede 1\n Nome: MARIA DE TESTE",
                                      "Hóspede 1\n Nome: MARIA DE TESTE\nHóspede 2\n Nome: JOSE DE TESTE")
    texto = texto.replace("LUXO\n  Pensão", "LUXO\nTipo Apto: CASAL\n  Pensão")
    d = extrair(texto)
    assert d["hits"]["composicao_quarto"] == "CASAL"


def test_forma_de_pagamento_cartao_basta_para_cv(texto_voucher_pdf):
    # Vouchers reais de 2026-12-03 vieram sem a linha "Itens de Faturamento: DEBITAR NO CARTAO".
    texto = re.sub(r"\s*Itens de Faturamento:.*\nTAXA TURISMO\n", "\n", texto_voucher_pdf)
    texto = texto.replace("DEBITAR SOMENTE DIARIAS E CAFE DA MANHA", "DEBITAR SOMENTE DIARIAS")
    d = extrair(texto)
    assert d["pagamento"]["modalidade"] == "CV"
    assert "PAGTO DAS DIÁRIAS VIA CV (B2B)" in d["hits"]["observacao_hits"]


def test_cartao_e_faturado_no_mesmo_voucher_fica_para_conferencia(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("DEBITAR SOMENTE DIARIAS E CAFE DA MANHA", "FATURADO SOMENTE DIARIAS")
    d = extrair(texto)
    assert d["pagamento"]["modalidade"] is None
    assert set(d["auditoria"]["opcoes_candidatas"]["pagamento.modalidade"]) == {"CV", "FATURADO"}


def test_agencia_no_fim_da_linha_do_emissor(texto_voucher_pdf):
    # Layout da VOLL (voucher 25629183): "Agência:" no fim da linha do Emissor e
    # o CNPJ da agência na linha "Ponto de venda", igual ao da empresa.
    texto = texto_voucher_pdf.replace(
        "    Emissor: AGENCIA EXEMPLO  Email: reservas@agenciaexemplo.com.br  Telefone: 4130000000\n"
        "   Agência: FILIAL EXEMPLO - CENTRO  Ponto de venda: PVTESTE  CNPJ: 11222333000181\n"
        "  Empresa: EMPRESA FICTICIA S/A  CNPJ: 44555666000177\n",
        "     Emissor: WEBEXEMPLO  Email: ajuda@agenciaexemplo.com.br  Telefone: 3135557830  Agência: AGENCIA X S.A\n"
        "  Ponto de venda: CLIENTE Y  CNPJ: 09306896000106\n"
        "  Empresa: AGENCIA X S.A.  CNPJ: 09306896000106\n")
    d = extrair(texto)
    assert d["agencia"]["nome"] == "AGENCIA X S.A"
    assert d["agencia"]["cnpj"] == d["hits"]["empresa_cnpj"] == "09306896000106"
    assert "agencia.cnpj" not in d["validacao"]["campos_ausentes"]


def test_faturado_usa_cnpj_da_agencia(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("Forma de pagamento: Cartão de Crédito  Token: ZZ99TOK",
                                      "Forma de pagamento: FATURADO")
    texto = texto.replace("Despesas autorizadas: DEBITAR SOMENTE DIARIAS E CAFE DA MANHA",
                          "Despesas autorizadas: DIARIAS")
    texto = re.sub(r"Itens de Faturamento:.*\nTAXA TURISMO\n", "Itens de Faturamento: DIARIAS\n", texto)
    d = extrair(texto)
    assert d["pagamento"]["modalidade"] == "FATURADO"
    assert d["hits"]["empresa_cnpj"] == "11222333000181"         # "Reservado por" (agência)
    assert d["pagamento"]["empresa_cnpj"] == "44555666000177"    # "Reservado para" fica só registrado
    obs = d["hits"]["observacao_hits"].splitlines()
    assert obs[0] == "FATURAR DIÁRIAS"
    assert not any(linha.startswith("PAGTO") for linha in obs)
    assert obs[-2:] == ["NF CONFORME VOUCHER", "ESTACIONAMENTO COM CUSTO"]


def test_faturar_extras_abre_a_observacao(texto_voucher_pdf):
    # Como no voucher 25609884 (2026-12-09).
    texto = texto_voucher_pdf.replace("Forma de pagamento: Cartão de Crédito  Token: ZZ99TOK",
                                      "Forma de pagamento: Faturado")
    texto = texto.replace("Despesas autorizadas: DEBITAR SOMENTE DIARIAS E CAFE DA MANHA",
                          "Despesas autorizadas: FATURAR DIARIAS E EXTRAS (EXCETO BEBIDAS ALCOOLICAS)")
    texto = re.sub(r"Itens de Faturamento:.*\nTAXA TURISMO\n", "Itens de Faturamento: DIARIAS\n", texto)
    d = extrair(texto)
    assert d["pagamento"]["despesas_extras"] == "EXTRAS (EXCETO BEBIDAS ALCOOLICAS)"
    obs = d["hits"]["observacao_hits"].splitlines()
    assert obs[0] == "FATURAR DIÁRIAS E EXTRAS (EXCETO BEBIDAS ALCOOLICAS)"
    assert not any(linha.startswith("PAGTO") for linha in obs)


def test_debitar_extras_no_cartao_entra_na_linha_do_pagamento(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("Despesas autorizadas: DEBITAR SOMENTE DIARIAS E CAFE DA MANHA",
                                      "Despesas autorizadas: DEBITAR DIARIAS E EXTRAS")
    d = extrair(texto)
    assert "PAGTO DAS DIÁRIAS E EXTRAS VIA CV (B2B)" in d["hits"]["observacao_hits"].splitlines()


def test_somente_diarias_nao_cita_extras(voucher_extraido):
    assert voucher_extraido["pagamento"]["despesas_extras"] is None
    assert "PAGTO DAS DIÁRIAS VIA CV (B2B)" in voucher_extraido["hits"]["observacao_hits"].splitlines()


def test_estacionamento_com_custo_entra_na_observacao(texto_voucher_pdf):
    d = extrair(texto_voucher_pdf + "\nEstacionamento: cobrado à parte\n")
    assert d["pagamento"]["estacionamento_com_custo"] is True
    assert d["hits"]["observacao_hits"].endswith("ESTACIONAMENTO COM CUSTO")


def test_estacionamento_com_custo_entra_mesmo_sem_mencao_no_voucher(voucher_extraido):
    assert voucher_extraido["pagamento"]["estacionamento_com_custo"] is False
    assert voucher_extraido["hits"]["observacao_hits"].endswith(
        "NF CONFORME VOUCHER\nESTACIONAMENTO COM CUSTO"
    )


def test_faixas_de_diarias_nao_contiguas_ficam_para_conferencia(texto_voucher_pdf):
    texto = texto_voucher_pdf.replace("07/12/2026 à 10/12/2026 195.00",
                                      "07/12/2026 à 08/12/2026 195.00\n09/12/2026 à 10/12/2026 195.00")
    d = extrair(texto)
    assert d["periodo"]["checkin"] is None
    assert "periodo.diarias" in d["auditoria"]["opcoes_candidatas"]
    assert "periodo.checkin" in d["validacao"]["campos_ausentes"]


def test_nome_com_agencia_no_valor_nao_muda_contexto(voucher_extraido):
    # Regressão: "Nome: AGENCIA EXEMPLO VIAGENS LTDA" na seção de documentação
    # fazia o CNPJ da empresa virar um segundo CNPJ da agência (ambíguo).
    assert "agencia.cnpj" not in voucher_extraido["auditoria"]["opcoes_candidatas"]


def test_hotel_rotulado_tem_prioridade():
    d = extrair("Hotel: Tri Hotel Canela\nHóspede: Fulano\n")
    assert d["hotel"]["nome"] == "Tri Hotel Canela"


def test_sem_hotel_fica_ausente():
    d = extrair("Hóspede: Fulano\nCheck-in: 01/02/2027\nCheck-out: 03/02/2027\n")
    assert d["hotel"]["nome"] is None
    assert "hotel.nome" in d["validacao"]["campos_ausentes"]


def test_categoria_standard_sem_rotulo_no_bloco_do_hotel(texto_voucher_pdf):
    # Reserva 25597312: o PDF trazia "STANDARD" sozinho abaixo da cidade do hotel.
    texto = texto_voucher_pdf.replace("\nLUXO\n", "\nSTANDARD\n", 1)
    assert "\nSTANDARD\n" in texto
    d = extrair(texto, email_remetente="reservas@trihotel.com.br")
    assert d["acomodacao"]["categoria"] == "STANDARD"
    assert "acomodacao.categoria" not in d["validacao"]["campos_ausentes"]


def test_palavra_qualquer_no_bloco_do_hotel_nao_vira_categoria(texto_voucher_pdf):
    d = extrair(texto_voucher_pdf.replace("\nLUXO\n", "\nSUPERIOR\n", 1), email_remetente="reservas@trihotel.com.br")
    assert d["acomodacao"]["categoria"] is None


def test_hotel_sem_a_palavra_hotel_e_categoria_standard(texto_voucher_pdf):
    # Voucher 25634309 (2026-12-10): "TRI SMART SANTA / MARIA" e "Standard".
    texto = texto_voucher_pdf.replace("TRI HOTEL SMART\nCHAPECO\nCHAPECO, SC\nLUXO\n",
                                      "TRI SMART SANTA \nMARIA\nSANTA MARIA, RS\nStandard\n")
    assert texto != texto_voucher_pdf
    d = extrair(texto)
    assert d["hotel"] == {"nome": "TRI SMART SANTA MARIA", "cidade_uf": "SANTA MARIA, RS"}
    assert d["acomodacao"]["categoria"] == "Standard"
    assert d["validacao"]["campos_ausentes"] == []


def test_faturado_sem_cnpj_da_empresa_nao_bloqueia(texto_voucher_pdf):
    # Voucher 25642997 (2026-12-11): "Empresa: ATENDIMENTO - ..." sem CNPJ. O HITS
    # usa o CNPJ da agência, então o da empresa não é obrigatório.
    texto = texto_voucher_pdf.replace("Forma de pagamento: Cartão de Crédito  Token: ZZ99TOK",
                                      "Forma de pagamento: FATURADO")
    texto = texto.replace("Despesas autorizadas: DEBITAR SOMENTE DIARIAS E CAFE DA MANHA",
                          "Despesas autorizadas: DIARIAS")
    texto = re.sub(r"Itens de Faturamento:.*\nTAXA TURISMO\n", "Itens de Faturamento: DIARIAS\n", texto)
    texto = texto.replace("  Empresa: EMPRESA FICTICIA S/A  CNPJ: 44555666000177\n",
                          "  Empresa: ATENDIMENTO - AGENCIA EXEMPLO\n")
    assert "ATENDIMENTO - AGENCIA EXEMPLO" in texto
    d = extrair(texto)
    assert d["pagamento"]["modalidade"] == "FATURADO"
    assert d["pagamento"]["empresa_cnpj"] is None
    assert d["hits"]["empresa_cnpj"] == "11222333000181"
    assert "pagamento.empresa_cnpj" not in d["validacao"]["campos_ausentes"]
