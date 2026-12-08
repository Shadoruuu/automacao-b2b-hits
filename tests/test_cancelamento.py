"""Cancelamento vindo do e-mail do portal (2026-12-08): pedido, conferência
antes de cancelar e orquestração com um robô falso."""
from __future__ import annotations

import pytest

from integrations.hits.adaptador_b2b import adaptar, adaptar_cancelamento, e_cancelamento
from integrations.hits.erros import ErroSistema, ErroValidacao
from integrations.hits.insercao_b2b import cancelar, inserir
from integrations.hits.registro import Registro
from integrations.hits.regras import conferir_antes_de_cancelar, escolher_motivo_cancelamento
from integrations.vouchers.b2b_reservas.extractor import extrair

HOTEIS = [{"nome": "Tri Hotel Chapecó"}]


def _voucher(**reserva):
    return {
        "portal": "B2B_RESERVAS",
        "reserva": {"numero_confirmacao": "25565785", "status_portal": "CANCELADA", **reserva},
        "hotel": {"nome": "TRI HOTEL CHAPECO"},
        "periodo": {"checkin": "2026-12-10", "checkout": "2026-12-12"},
    }


# ------------------------------------------------------------------ pedido
def test_extrator_le_o_numero_do_voucher_cancelado():
    dados = extrair("Confirmação de Reserva\n   Reserva: 25565785 Cancelada  Emissão: 03/12/2026 00:23\n")
    assert dados["reserva"]["numero_confirmacao"] == "25565785"


def test_pedido_de_cancelamento_completo():
    pedido = adaptar_cancelamento(_voucher(), HOTEIS)
    assert pedido.pode_cancelar
    assert (pedido.localizador, pedido.hotel, pedido.check_in, pedido.check_out) == (
        "25565785", "Tri Hotel Chapecó", "10/12/2026", "12/12/2026")


@pytest.mark.parametrize("alterar, trecho", [
    (lambda v: v["reserva"].update(numero_confirmacao=None), "Sem número da reserva"),
    (lambda v: v["hotel"].update(nome="HOTEL DE FORA"), "não está em hoteis_rede.yaml"),
    (lambda v: v["periodo"].update(checkin=None), "Check-in não identificado"),
    (lambda v: v["reserva"].update(status_portal=None), "não indica cancelamento"),
])
def test_pedido_bloqueia_quando_falta_algo(alterar, trecho):
    voucher = _voucher()
    alterar(voucher)
    pedido = adaptar_cancelamento(voucher, HOTEIS)
    assert not pedido.pode_cancelar
    assert any(trecho in b for b in pedido.bloqueios)


def test_cancelamento_continua_bloqueando_a_insercao():
    assert e_cancelamento(_voucher())
    assert "O voucher indica reserva CANCELADA." in adaptar(_voucher(), HOTEIS).bloqueios


# ------------------------------------------------------------------ regras
def test_confere_check_in_e_status_antes_de_cancelar():
    linha = {"Check-in": "10/12/26 14:00", "Status": "Confirmada"}
    assert conferir_antes_de_cancelar(linha, "10/12/2026") == []
    assert "difere do e-mail" in conferir_antes_de_cancelar({**linha, "Check-in": "11/12/26"}, "10/12/2026")[0]
    assert "só cancela reserva Confirmada" in conferir_antes_de_cancelar({**linha, "Status": "Check-in"}, "10/12/2026")[0]
    assert conferir_antes_de_cancelar({"Status": "Confirmada"}, "10/12/2026") == ["a coluna Check-in não foi lida"]


def test_motivo_sem_diferenciar_acento():
    opcoes = ["", "ALTERAÇÃO", "CANCELOU A RESERVA", "TESTE/TREINAMENTO"]
    assert escolher_motivo_cancelamento(opcoes, "cancelou a reserva") == 2
    assert escolher_motivo_cancelamento(opcoes, "ALTERACAO") == 1
    assert escolher_motivo_cancelamento(opcoes, "OVER") is None


# ---------------------------------------------------------- orquestração
class RoboFalso:
    def __init__(self, resultado=None, erro=None, disparou=False):
        self.resultado = resultado or {"resultado": "cancelada", "voucher": "765000", "status": "Cancelada"}
        self.erro = erro
        self._cancelamento_disparado = disparou
        self.chamadas = []

    def cancelar_reserva(self, localizador, hotel, check_in, motivo=None):
        self.chamadas.append((localizador, hotel, check_in, motivo))
        if self.erro:
            raise self.erro
        return self.resultado


@pytest.fixture
def registro(tmp_path):
    reg = Registro(tmp_path / "registro.sqlite")
    yield reg
    reg.fechar()


def test_cancela_e_anota_no_registro(registro):
    robo = RoboFalso()
    saida = cancelar(adaptar_cancelamento(_voucher(), HOTEIS), robo, registro, "CANCELOU A RESERVA")
    assert saida["resultado"] == "cancelada" and saida["trabalhou"]
    assert robo.chamadas == [("25565785", "Tri Hotel Chapecó", "10/12/2026", "CANCELOU A RESERVA")]
    final = registro.obter("25565785")
    assert (final["status"], final["voucher"]) == ("cancelada", "765000")


def test_nao_volta_ao_hits_se_ja_cancelou(registro):
    registro.registrar("25565785", "cancelada", "antes", voucher="765000")
    robo = RoboFalso()
    saida = cancelar(adaptar_cancelamento(_voucher(), HOTEIS), robo, registro)
    assert saida["resultado"] == "ja_cancelada" and not saida["trabalhou"]
    assert robo.chamadas == []


def test_sem_reserva_ativa_tambem_fica_cancelada(registro):
    robo = RoboFalso({"resultado": "nao_encontrada", "voucher": None, "status": ""})
    cancelar(adaptar_cancelamento(_voucher(), HOTEIS), robo, registro)
    assert registro.obter("25565785")["status"] == "cancelada"


def test_falha_depois_de_confirmar_vira_incerta(registro):
    registro.registrar("25565785", "concluida", "inserida", voucher="765000")
    robo = RoboFalso(erro=ErroSistema("lista não atualizou"), disparou=True)
    with pytest.raises(ErroSistema):
        cancelar(adaptar_cancelamento(_voucher(), HOTEIS), robo, registro)
    assert registro.obter("25565785")["status"] == "incerta"


def test_falha_antes_de_confirmar_nao_mexe_em_reserva_conhecida(registro):
    registro.registrar("25565785", "concluida", "inserida", voucher="765000")
    robo = RoboFalso(erro=ErroValidacao("check-in difere"))
    with pytest.raises(ErroValidacao):
        cancelar(adaptar_cancelamento(_voucher(), HOTEIS), robo, registro)
    assert registro.obter("25565785")["status"] == "concluida"


def test_inserir_pula_localizador_cancelado(registro, voucher_extraido):
    resultado = adaptar(voucher_extraido, [{"nome": "Tri Hotel Smart Chapecó"}])
    reserva = resultado.reserva
    registro.registrar(reserva.localizador_canal(), "cancelada", "e-mail de cancelamento")

    class NuncaChamado:
        def __getattr__(self, nome):
            raise AssertionError(f"não devia chamar {nome}")

    assert inserir(reserva, NuncaChamado(), registro) == "cancelada"
