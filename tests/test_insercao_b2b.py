"""Orquestração da inserção com um robô falso: as garantias de "nunca recriar"."""
from __future__ import annotations

import pytest

from integrations.hits.adaptador_b2b import adaptar
from integrations.hits.erros import ErroDuplicado, ErroSistema, ErroTemporario, ReservaCancelada
from integrations.hits.insercao_b2b import inserir, marcar_email_se_concluida, resumo_simulacao
from integrations.hits.registro import Registro

HOTEIS = [{"nome": "Tri Hotel Smart Chapecó"}]


class RoboFalso:
    """Imita SistemaReservas: registra chamadas e falha quando mandado."""

    def __init__(self, falhas_criar=(), falhas_corrigir=(), disparou_confirmacao=False,
                 conferencia=None, falhas_conferir=()):
        self.conferencia = conferencia if conferencia is not None else {
            "valor": ("585,00", "585,00", "correto"), "arrumacao": ("SINGLE", "SINGLE", "correto")}
        self.falhas_conferir = list(falhas_conferir)
        self.conferidas = []
        self.fechar_aba = []
        self.falhas_criar = list(falhas_criar)
        self.falhas_corrigir = list(falhas_corrigir)
        self._confirmacao_criacao_disparada = disparou_confirmacao
        self.criadas = 0
        self.correcoes = []
        self.usou_fallback_luxo = False
        self.motivo_fallback = None
        self.usou_fallback_twin = False

    def criar_reserva(self, reserva):
        if self.falhas_criar:
            raise self.falhas_criar.pop(0)
        self.criadas += 1
        return "761900"

    def corrigir_reserva(self, voucher, reserva, *_args, fechar_aba=True):
        self.correcoes.append(voucher)
        self.fechar_aba.append(fechar_aba)
        if self.falhas_corrigir:
            raise self.falhas_corrigir.pop(0)

    def conferir_reserva(self, voucher, reserva):
        self.conferidas.append(voucher)
        if self.falhas_conferir:
            raise self.falhas_conferir.pop(0)
        return self.conferencia

    def obter_verificacao(self):
        return {"valor": ("585,00", "585,00", "correto")}


@pytest.fixture
def reserva(voucher_extraido):
    return adaptar(voucher_extraido, HOTEIS).reserva


@pytest.fixture
def registro(tmp_path):
    reg = Registro(tmp_path / "registro.sqlite")
    yield reg
    reg.fechar()


def test_caminho_feliz(reserva, registro):
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0) == "concluida"
    assert robo.criadas == 1 and robo.correcoes == ["761900"]
    assert registro.obter("99887766")["voucher"] == "761900"


def test_correcao_falha_fica_pendente_com_voucher(reserva, registro):
    robo = RoboFalso(falhas_corrigir=[ErroSistema("gestor de canal")])
    with pytest.raises(ErroSistema):
        inserir(reserva, robo, registro, espera_s=0)
    situacao = registro.obter("99887766")
    assert (situacao["status"], situacao["voucher"]) == ("correcao_pendente", "761900")


def test_nova_execucao_retoma_correcao_sem_recriar(reserva, registro):
    registro.registrar("99887766", "correcao_pendente", "x", voucher="761900")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0) == "concluida"
    assert robo.criadas == 0 and robo.correcoes == ["761900"]


def test_retomar_correcao_de_reserva_cancelada_para_e_marca_cancelada(reserva, registro):
    """Pedido de 2026-12-08: reserva cancelada no HITS não é corrigida."""
    registro.registrar("99887766", "correcao_pendente", "x", voucher="761900")
    robo = RoboFalso(falhas_corrigir=[ReservaCancelada("A reserva 761900 está Cancelada no HITS")])
    with pytest.raises(ReservaCancelada):
        inserir(reserva, robo, registro, tentativas=3, espera_s=0)
    assert robo.correcoes == ["761900"] and robo.conferidas == []   # sem nova tentativa nem conferência
    situacao = registro.obter("99887766")
    assert (situacao["status"], situacao["voucher"]) == ("cancelada", "761900")


def test_incerta_nao_e_repetida_sem_pedido(reserva, registro):
    registro.registrar("99887766", "incerta", "navegador fechou depois de confirmar")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0) == "incerta"
    assert robo.criadas == 0 and robo.correcoes == []


def test_repetir_incerta_sem_voucher_cria_de_novo(reserva, registro):
    """Pedido de 2026-12-08: depois de a equipe conferir no HITS, o botão repete."""
    registro.registrar("99887766", "incerta", "navegador fechou depois de confirmar")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0, repetir_incerta=True) == "concluida"
    assert robo.criadas == 1 and registro.obter("99887766")["voucher"] == "761900"


def test_repetir_incerta_com_voucher_so_retoma_a_correcao(reserva, registro):
    registro.registrar("99887766", "incerta", "x", voucher="761900")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0, repetir_incerta=True) == "concluida"
    assert robo.criadas == 0 and robo.correcoes == ["761900"]


def test_repetir_incerta_nao_libera_outros_status(reserva, registro):
    registro.registrar("99887766", "duplicada", "x")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0, repetir_incerta=True) == "duplicada"
    assert robo.criadas == 0


def test_temporario_na_criacao_tenta_de_novo(reserva, registro):
    robo = RoboFalso(falhas_criar=[ErroTemporario("menu lento")])
    assert inserir(reserva, robo, registro, tentativas=2, espera_s=0) == "concluida"
    assert robo.criadas == 1


def test_erro_depois_da_confirmacao_fica_incerta_e_nao_e_retomado(reserva, registro):
    robo = RoboFalso(falhas_criar=[ErroSistema("resultado incerto")], disparou_confirmacao=True)
    with pytest.raises(ErroSistema):
        inserir(reserva, robo, registro, espera_s=0)
    assert registro.obter("99887766")["status"] == "incerta"
    outro = RoboFalso()
    assert inserir(reserva, outro, registro, espera_s=0) == "incerta"
    assert outro.criadas == 0 and outro.correcoes == []


def test_duplicada_no_hits(reserva, registro):
    with pytest.raises(ErroDuplicado):
        inserir(reserva, RoboFalso(falhas_criar=[ErroDuplicado("já existe")]), registro, espera_s=0)
    assert registro.obter("99887766")["status"] == "duplicada"


def test_concluida_nao_e_tocada(reserva, registro):
    registro.registrar("99887766", "concluida", "ok", voucher="761900")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0) == "concluida"
    assert robo.criadas == 0 and robo.correcoes == []


def test_simulacao_mascara_dados_pessoais(voucher_extraido):
    resumo = resumo_simulacao(adaptar(voucher_extraido, HOTEIS))
    assert resumo["pode_gravar"] is True
    assert "MARIA" not in str(resumo) and "reservas@" not in str(resumo)
    assert resumo["hits"]["observacao"].startswith("SGL LUXO R$ 195,00\nB2B (99887766)")


def test_refazer_sobre_cancelada_recria_e_passa_a_lista_ao_robo(reserva, registro):
    # Reserva de teste criada em categoria errada, cancelada pelo usuário e refeita.
    registro.registrar("99887766", "concluida", "ok", voucher="700001")
    robo = RoboFalso()
    assert inserir(reserva, robo, registro, espera_s=0, refazer_sobre=("700001",)) == "concluida"
    assert robo.criadas == 1
    assert reserva.dados["refazer_sobre_canceladas"] == ["700001"]
    assert registro.obter("99887766")["voucher"] == "761900"


def test_refazer_sobre_outro_voucher_nao_recria(reserva, registro):
    registro.registrar("99887766", "concluida", "ok", voucher="700001")
    robo = RoboFalso()
    with pytest.raises(ErroDuplicado):
        inserir(reserva, robo, registro, espera_s=0, refazer_sobre=("111111",))
    assert robo.criadas == 0


class TestMarcarEmailLido:
    def test_concluida_marca(self):
        marcados = []
        assert marcar_email_se_concluida("concluida", "ID1", marcados.append) is True
        assert marcados == ["ID1"]

    @pytest.mark.parametrize("status", ["duplicada", "bloqueada", "erro", "incerta", "correcao_pendente"])
    def test_outros_status_ficam_nao_lidos(self, status):
        marcados = []
        assert marcar_email_se_concluida(status, "ID1", marcados.append) is False
        assert marcados == []

    def test_sem_email_de_origem_nao_marca(self):
        marcados = []
        assert marcar_email_se_concluida("concluida", None, marcados.append) is False
        assert marcados == []

    def test_falha_no_outlook_so_avisa(self):
        def quebra(_id):
            raise RuntimeError("Outlook fechado")
        assert marcar_email_se_concluida("concluida", "ID1", quebra) is False


class TestConferenciaFinal:
    def test_confere_na_mesma_reserva_aberta(self, reserva, registro):
        robo = RoboFalso()
        assert inserir(reserva, robo, registro, espera_s=0) == "concluida"
        assert robo.conferidas == ["761900"] and robo.fechar_aba == [False]
        assert "conferida" in registro.obter("99887766")["detalhe"]

    def test_corrigido_na_conferencia_conclui_e_registra(self, reserva, registro):
        robo = RoboFalso(conferencia={"arrumacao": ("SINGLE", "SINGLE", "corrigido")})
        assert inserir(reserva, robo, registro, espera_s=0) == "concluida"
        assert "arrumacao" in registro.obter("99887766")["detalhe"]

    def test_divergencia_sem_edicao_fica_para_conferir(self, reserva, registro):
        robo = RoboFalso(conferencia={"check_in": ("08/12/2026", "09/12/26", "divergente")})
        assert inserir(reserva, robo, registro, espera_s=0) == "conferir"
        situacao = registro.obter("99887766")
        assert situacao["status"] == "conferir" and "check_in" in situacao["detalhe"]

    def test_conferencia_vale_mais_que_a_verificacao_do_preenchimento(self, reserva, registro):
        robo = RoboFalso(conferencia={"valor": ("585,00", "585,00", "correto")})
        robo.obter_verificacao = lambda: {"valor": ("585,00", "0,00", "divergente")}
        assert inserir(reserva, robo, registro, espera_s=0) == "concluida"

    def test_falha_na_conferencia_nao_recria_nem_retoma(self, reserva, registro):
        robo = RoboFalso(falhas_conferir=[ErroSistema("lista mudou")])
        with pytest.raises(ErroSistema):
            inserir(reserva, robo, registro, tentativas=1, espera_s=0)
        assert registro.obter("99887766")["status"] == "conferir"
        outro = RoboFalso()
        assert inserir(reserva, outro, registro, espera_s=0) == "concluida"
        # A nova execução só confere: não recria nem refaz a correção.
        assert outro.criadas == 0 and outro.correcoes == [] and outro.conferidas == ["761900"]


def test_registro_guarda_so_o_documento_da_auditoria(reserva, tmp_path):
    """A conferência avulsa precisa do caminho do PDF; o resto da auditoria não vai para o registro."""
    reserva.dados["auditoria"] = {"documento": {"origem": "ANEXO_PDF_OUTLOOK", "conteudo_registrado_em": "x.pdf"},
                                  "links_email": [{"dominio": "portal.b2breservas.com.br"}]}
    registro = Registro(tmp_path / "r.sqlite")
    inserir(reserva, RoboFalso(), registro, tentativas=1, espera_s=0)
    import json
    dados = json.loads(registro.obter(reserva.localizador_canal())["dados_json"])
    assert dados["auditoria"] == {"documento": {"origem": "ANEXO_PDF_OUTLOOK", "conteudo_registrado_em": "x.pdf"}}
    registro.fechar()
