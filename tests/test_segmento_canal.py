"""Segmento e Canal de origem na conferência (pedido de 2026-12-08).

Quadro da Empresa mapeado ao vivo em 2026-12-08 (voucher 765423): as duas
listas ficam travadas até o lápis; Salvar grava, Cancelar sai sem gravar.
"""
from __future__ import annotations

import pytest

from integrations.hits import config
from integrations.hits.regras import (
    escolher_opcao_rm,
    nome_empresa_hits,
    opcao_rm_confere,
    segmento_esperado,
)
from integrations.hits.sistema_reservas import SistemaReservas

CFG = config.SELETORES["segmento_canal"]

SEGMENTOS = ["Não definido", "Particular (Segmentação de Mercado)", "Operadoras (Segmentação de Mercado)",
             "Empresas (Segmentação de Mercado)", "Agência de Viagens (Segmentação de Mercado)"]
CANAIS = ["Não definido ", "Omnibees (Canal de Origem)", "B2B (Canal de Origem)", "Walk-in (Canal de Origem)"]


# ------------------------------------------------------------------ regras
@pytest.mark.parametrize("empresa, esperado", [
    ("ORINTER VIAGENS E TURISMO S/A", "Agência de Viagens"),
    ("XYZ OPERADORA DE TURISMO LTDA", "Operadoras"),
    ("Operadoras Reunidas", "Operadoras"),
    ("COOPERADORA SUL", "Agência de Viagens"),   # palavra inteira, não pedaço
    ("", "Agência de Viagens"),
])
def test_segmento_pelo_nome_da_empresa(empresa, esperado):
    assert segmento_esperado(empresa) == esperado


def test_nome_da_empresa_sem_o_cnpj():
    assert nome_empresa_hits("ORINTER VIAGENS E TURISMO S/A - CNPJ: 82170291000120") == "ORINTER VIAGENS E TURISMO S/A"
    assert nome_empresa_hits("") == ""


def test_opcoes_ignoram_o_grupo_e_o_acento():
    assert opcao_rm_confere("Agência de Viagens (Segmentação de Mercado)", "agencia de viagens")
    assert opcao_rm_confere("B2B (Canal de Origem)", "B2B")
    assert not opcao_rm_confere("Operadoras (Segmentação de Mercado)", "Agência de Viagens")
    assert not opcao_rm_confere("", "B2B")
    assert escolher_opcao_rm(SEGMENTOS, "Agência de Viagens") == 4
    assert escolher_opcao_rm(CANAIS, "B2B") == 2
    assert escolher_opcao_rm(CANAIS, "Email") is None


# ------------------------------------------------------------- página falsa
class Item:
    def __init__(self, pagina, campo, texto):
        self.pagina, self.campo, self.texto = pagina, campo, texto

    def click(self):
        if not self.pagina.editando:
            raise AssertionError("lista travada: clicou sem o lápis")
        self.pagina.rascunho[self.campo] = self.texto


class Lista:
    def __init__(self, pagina, campo, opcoes):
        self.pagina, self.campo, self.opcoes = pagina, campo, opcoes

    @property
    def first(self):
        return self

    def all_inner_texts(self):
        return list(self.opcoes)

    def nth(self, i):
        return Item(self.pagina, self.campo, self.opcoes[i])


class Caixa:
    def __init__(self, pagina, campo):
        self.pagina, self.campo = pagina, campo

    def locator(self, seletor):
        if seletor == CFG["valor"]:
            return Valor(self.pagina, self.campo)
        if seletor == CFG["abrir"]:
            return Botao(self.pagina, None)
        if seletor == CFG["opcoes"]:
            return Lista(self.pagina, self.campo, self.pagina.opcoes[self.campo])
        raise AssertionError(seletor)


class Valor:
    def __init__(self, pagina, campo):
        self.pagina, self.campo = pagina, campo

    @property
    def first(self):
        return self

    def inner_text(self):
        fonte = self.pagina.rascunho if self.pagina.editando else self.pagina.gravado
        return fonte[self.campo]

    def input_value(self):
        return self.pagina.empresa


class Botao:
    def __init__(self, pagina, seletor):
        self.pagina, self.seletor = pagina, seletor

    @property
    def first(self):
        return self

    def scroll_into_view_if_needed(self):
        pass

    def click(self):
        self.pagina.click(self.seletor)

    def wait_for(self, state, timeout):
        pass


class PaginaFalsa:
    def __init__(self, empresa, segmento, canal, opcoes_segmento=SEGMENTOS):
        self.empresa = empresa
        self.gravado = {"segmento": segmento, "canal_origem": canal}
        self.rascunho = dict(self.gravado)
        self.opcoes = {"segmento": opcoes_segmento, "canal_origem": CANAIS}
        self.editando = False
        self.cliques: list[str] = []

    def locator(self, seletor):
        if seletor == CFG["empresa"]:
            return Valor(self, None)
        if seletor in (CFG["segmento"], CFG["canal_origem"]):
            return Caixa(self, "segmento" if seletor == CFG["segmento"] else "canal_origem")
        return Botao(self, seletor)

    def click(self, seletor):
        self.cliques.append(seletor)
        if seletor == CFG["editar"]:
            self.editando, self.rascunho = True, dict(self.gravado)
        elif seletor == CFG["salvar"]:
            self.editando, self.gravado = False, dict(self.rascunho)
        elif seletor == CFG["cancelar"]:
            self.editando = False

    def wait_for_timeout(self, _ms):
        pass


def _conferir(pagina):
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    return sistema._conferir_segmento_canal()


ORINTER = "ORINTER VIAGENS E TURISMO S/A - CNPJ: 82170291000120"


# ------------------------------------------------------------- conferência
def test_tudo_certo_nao_edita():
    pagina = PaginaFalsa(ORINTER, "Agência de Viagens (Segmentação de Mercado)", "B2B (Canal de Origem)")
    resultado = _conferir(pagina)
    assert {c: r[2] for c, r in resultado.items()} == {"segmento": "correto", "canal_origem": "correto"}
    assert CFG["editar"] not in pagina.cliques


def test_operadoras_sem_operadora_no_nome_vira_agencia():
    """O caso da 765423: empresa Orinter Viagens gravada como Operadoras."""
    pagina = PaginaFalsa(ORINTER, "Operadoras (Segmentação de Mercado)", "B2B (Canal de Origem)")
    resultado = _conferir(pagina)
    assert resultado["segmento"] == ("Agência de Viagens", "Agência de Viagens (Segmentação de Mercado)", "corrigido")
    assert resultado["canal_origem"][2] == "correto"
    assert pagina.cliques[-1] == CFG["salvar"]


def test_operadora_no_nome_vira_operadoras_e_canal_vira_b2b():
    pagina = PaginaFalsa("ABC OPERADORA LTDA - CNPJ: 1", "Agência de Viagens (Segmentação de Mercado)",
                         "Omnibees (Canal de Origem)")
    resultado = _conferir(pagina)
    assert pagina.gravado == {"segmento": "Operadoras (Segmentação de Mercado)",
                              "canal_origem": "B2B (Canal de Origem)"}
    assert {c: r[2] for c, r in resultado.items()} == {"segmento": "corrigido", "canal_origem": "corrigido"}


def test_opcao_inexistente_sai_sem_gravar():
    pagina = PaginaFalsa(ORINTER, "Operadoras (Segmentação de Mercado)", "Omnibees (Canal de Origem)",
                         opcoes_segmento=["Operadoras (Segmentação de Mercado)"])
    resultado = _conferir(pagina)
    assert CFG["salvar"] not in pagina.cliques and pagina.cliques[-1] == CFG["cancelar"]
    assert pagina.gravado["canal_origem"] == "Omnibees (Canal de Origem)"   # nada foi salvo
    assert resultado["segmento"][2] == resultado["canal_origem"][2] == "divergente"


def test_sem_empresa_segmento_fica_divergente_mas_canal_e_corrigido():
    pagina = PaginaFalsa("", "Particular (Segmentação de Mercado)", "Walk-in (Canal de Origem)")
    resultado = _conferir(pagina)
    assert resultado["segmento"][2] == "divergente" and "sem empresa" in resultado["segmento"][1]
    assert resultado["canal_origem"][2] == "corrigido"
    assert pagina.gravado["segmento"] == "Particular (Segmentação de Mercado)"


# --------------------------------------------- reserva cancelada no HITS
from integrations.hits.erros import ReservaCancelada  # noqa: E402


def _sistema_com_linhas(linhas):
    sistema = object.__new__(SistemaReservas)

    def ler(_voucher, timeout=15000):
        if isinstance(linhas, Exception):
            raise linhas
        return linhas
    sistema._linhas_da_lista = ler
    return sistema


def test_todas_as_linhas_canceladas_para_antes_de_abrir():
    sistema = _sistema_com_linhas([{"Status": "Cancelada"}, {"Status": " Cancelada "}])
    with pytest.raises(ReservaCancelada, match="765423 está Cancelada"):
        sistema._parar_se_cancelada("765423")


@pytest.mark.parametrize("linhas", [
    [{"Status": "Cancelada"}, {"Status": "Confirmada"}],   # troca de apartamento: a ativa segue
    [{"Status": "Confirmada"}],
    TimeoutError("lista não carregou"),                    # sem leitura, segue como antes
])
def test_reserva_ativa_ou_lista_ilegivel_segue(linhas):
    _sistema_com_linhas(linhas)._parar_se_cancelada("765423")


def test_guarda_o_status_da_linha_ativa():
    sistema = _sistema_com_linhas([{"Status": "Cancelada"}, {"Status": "Realizada"}])
    sistema._parar_se_cancelada("765496")
    assert sistema._status_ativo == "Realizada"


# ------------------------------------- formulário de nova reserva (criação)
def _criacao(pagina):
    pagina.editando = True   # na nova reserva as listas já estão liberadas, sem lápis
    sistema = object.__new__(SistemaReservas)
    sistema._pagina = pagina
    sistema._preencher_segmento_canal()
    return pagina


def test_criacao_escolhe_agencia_e_b2b_antes_do_quarto():
    pagina = _criacao(PaginaFalsa(ORINTER, "Operadoras (Segmentação de Mercado)", ""))
    assert pagina.rascunho == {"segmento": "Agência de Viagens (Segmentação de Mercado)",
                               "canal_origem": "B2B (Canal de Origem)"}
    assert CFG["editar"] not in pagina.cliques and CFG["salvar"] not in pagina.cliques


def test_criacao_operadora_e_o_que_ja_esta_certo_fica():
    pagina = _criacao(PaginaFalsa("ABC OPERADORA LTDA - CNPJ: 1", "Operadoras (Segmentação de Mercado)",
                                  "B2B (Canal de Origem)"))
    assert pagina.rascunho["segmento"] == "Operadoras (Segmentação de Mercado)"


def test_criacao_com_particular_so_poe_o_canal():
    pagina = _criacao(PaginaFalsa("Particular - Sem documento", "Particular (Segmentação de Mercado)", ""))
    assert pagina.rascunho == {"segmento": "Particular (Segmentação de Mercado)",
                               "canal_origem": "B2B (Canal de Origem)"}


def test_criacao_sem_a_opcao_para_com_erro():
    from integrations.hits.erros import ErroSistema
    with pytest.raises(ErroSistema, match="não está entre as opções"):
        _criacao(PaginaFalsa(ORINTER, "Particular (Segmentação de Mercado)", "",
                             opcoes_segmento=["Particular (Segmentação de Mercado)"]))
