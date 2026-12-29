"""Coleta e inserção da interface web com Outlook e HITS falsos."""
from __future__ import annotations

import copy
import time
from contextlib import contextmanager
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import web.app as webapp
import web.banco as banco
import web.robo as robo
from integrations.hits.adaptador_b2b import adaptar
from integrations.hits.erros import ReservaCancelada, ReservaRealizada, ErroSistema
from integrations.hits.registro import Registro
from integrations.outlook.message import MensagemEmail
from integrations.outlook.outlook_classic import OutlookClassicError

HOTEIS = [{"nome": "Tri Hotel Smart Chapecó"}]


def _mensagem(entry_id: str, assunto: str) -> MensagemEmail:
    return MensagemEmail(id=entry_id, remetente_nome="B2B", remetente_email="reservas@trihotel.com.br",
                         assunto=assunto, recebido_em=datetime(2026, 12, 7, 9, 30), tem_anexos=False)


class OutlookFalso:
    def __init__(self, mensagens):
        self.mensagens = {m.id: m for m in mensagens}
        self.lidas = []

    def listar_emails(self, cfg, *, somente_nao_lidos, exigir_unico):
        assert somente_nao_lidos and not exigir_unico
        return [m for m in self.mensagens.values() if m.id not in self.lidas]

    def obter_mensagem(self, entry_id):
        return self.mensagens[entry_id]

    def marcar_como_lido(self, entry_id):
        self.lidas.append(entry_id)
        return True


class HitsFalso:
    def __init__(self, falhar_correcao=False, conferencia=None):
        self.falhar_correcao = falhar_correcao
        self.conferencia = conferencia or {"valor": ("585,00", "585,00", "correto")}
        self.criadas = 0
        self.conferidas = []
        self._confirmacao_criacao_disparada = False
        self.usou_fallback_luxo = False
        self.motivo_fallback = None
        self.usou_fallback_twin = False
        self.categoria_hits = "LUXO CA"      # o voucher de teste vendeu LUXO
        self.categoria_codigo = "CALX"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def criar_reserva(self, reserva):
        self.criadas += 1
        return "761900"

    def corrigir_reserva(self, *args, **kwargs):
        if self.falhar_correcao:
            raise ErroSistema("modal travado")

    def conferir_reserva(self, voucher, reserva, observacao_esperada=None):
        self.conferidas.append((voucher, observacao_esperada))
        if isinstance(self.conferencia, Exception):
            raise self.conferencia
        return self.conferencia

    def obter_verificacao(self):
        return {}


@pytest.fixture
def ambiente(tmp_path, monkeypatch, voucher_extraido):
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "web.db")
    banco.init_db()
    outlook = OutlookFalso([_mensagem("email-bom", "Reserva B2B 123"), _mensagem("email-ruim", "Promoção")])
    hits = HitsFalso()

    @contextmanager
    def abrir_outlook():
        yield outlook, object()

    def extrair(reader, cfg, mensagem):
        if mensagem.id == "email-ruim":
            raise OutlookClassicError("O e-mail não tem link de b2b nem anexo.")
        return copy.deepcopy(voucher_extraido)

    monkeypatch.setattr(robo, "abrir_outlook", abrir_outlook)
    monkeypatch.setattr(robo, "extrair_voucher", extrair)
    monkeypatch.setattr(robo, "adaptar", lambda dados: adaptar(dados, HOTEIS))
    monkeypatch.setattr(robo, "abrir_hits", lambda: hits)
    monkeypatch.setattr(robo, "abrir_registro", lambda: Registro(tmp_path / "registro.sqlite"))
    monkeypatch.setattr(robo, "validar_configuracao", lambda: [])
    for r in robo.ROBOS.values():
        r.estado = robo._estado_inicial()
    return outlook, hits


def _fila():
    with banco.connect() as conn:
        return {linha["entry_id"]: dict(linha) for linha in conn.execute("SELECT * FROM fila")}


def _log():
    with banco.connect() as conn:
        return [dict(linha) for linha in conn.execute("SELECT * FROM log_operacoes ORDER BY id")]


def test_coleta_lista_pendentes_e_nao_reconhecidos(ambiente):
    resumo = robo.executar_coleta("Arthur")
    fila = _fila()
    assert fila["email-bom"]["status"] == "pendente"
    assert fila["email-bom"]["localizador"]
    assert fila["email-ruim"]["status"] == "nao_reconhecido"
    assert "1 pendente(s)" in resumo
    assert [(l["tipo"], l["usuario"]) for l in _log()] == [("coleta", "Arthur")]


def test_insercao_conclui_marca_lido_e_registra_log(ambiente):
    outlook, hits = ambiente
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    linha = _fila()["email-bom"]
    assert (linha["status"], linha["voucher"]) == ("concluida", "761900")
    assert outlook.lidas == ["email-bom"]
    insercoes = [l for l in _log() if l["tipo"] == "insercao"]
    assert len(insercoes) == 1 and insercoes[0]["voucher"] == "761900" and insercoes[0]["usuario"] == "Maria"

    # Nova coleta: o e-mail já lido sai da lista.
    robo.executar_coleta("Arthur")
    assert set(_fila()) == {"email-ruim"}


def test_correcao_feita_na_conferencia_vira_alteracao(ambiente):
    _outlook, hits = ambiente
    hits.conferencia = {"valor": ("585,00", "585,00", "corrigido")}
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    tipos = [l["tipo"] for l in _log()]
    assert tipos.count("insercao") == 1 and tipos.count("alteracao") == 1


def test_falha_na_correcao_vira_ocorrencia_e_pode_retomar(ambiente):
    outlook, hits = ambiente
    hits.falhar_correcao = True
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    assert _fila()["email-bom"]["status"] == "correcao_pendente"
    assert outlook.lidas == []
    assert any(l["tipo"] == "ocorrencia" and "Correção pendente" in l["detalhe"] for l in _log())

    # A retomada não recria: só corrige e confere o voucher já existente.
    hits.falhar_correcao = False
    robo.executar_insercao("Maria", ["email-bom"])
    assert hits.criadas == 1
    assert _fila()["email-bom"]["status"] == "concluida"
    assert any(l["tipo"] == "alteracao" for l in _log())


def test_coleta_mostra_onde_o_robo_parou(ambiente, tmp_path):
    robo.executar_coleta("Arthur")
    localizador = _fila()["email-bom"]["localizador"]
    registro = Registro(tmp_path / "registro.sqlite")
    registro.registrar(localizador, "conferir", "divergente em ['valor']", voucher="761900")
    registro.fechar()
    robo.executar_coleta("Arthur")
    linha = _fila()["email-bom"]
    assert (linha["status"], linha["voucher"]) == ("conferir", "761900")


@pytest.fixture
def cliente(ambiente):
    with TestClient(webapp.app) as cliente:
        cliente.post("/api/auth/setup", json={"username": "admin", "display_name": "Arthur", "password": "senha-forte"})
        cliente.post("/api/auth/login", json={"username": "admin", "password": "senha-forte"})
        yield cliente


def _esperar_robo(cliente, rota="/api/coleta"):
    for _ in range(100):
        estado = cliente.get(rota).json()
        if not any(r["rodando"] for r in estado["robos"].values()):
            # A rota lê a fila e o estado dos robôs em momentos diferentes: se o
            # robô terminou entre as duas leituras, a fila veio de antes. Relê.
            return cliente.get(rota).json()
        time.sleep(0.05)
    raise AssertionError("o robô não terminou")


def test_api_coleta_insercao_e_log(cliente):
    assert cliente.post("/api/coleta/inserir", json={}).status_code == 400   # nada coletado ainda
    assert cliente.post("/api/coleta/iniciar").status_code == 202
    estado = _esperar_robo(cliente)
    assert {r["status"] for r in estado["reservas"]} == {"pendente", "nao_reconhecido"}
    assert estado["ultima_coleta"]["usuario"] == "Arthur"

    resposta = cliente.post("/api/coleta/inserir", json={"entry_ids": None})
    assert resposta.json()["quantidade"] == 1
    estado = _esperar_robo(cliente)
    assert estado["robo"]["erro"] is None
    assert "Inserção: 1 de 1" in estado["robo"]["resultado"]

    log = cliente.get("/api/log", params={"tipo": "insercao"}).json()
    assert log["totais"]["insercao"] == 1 and log["totais"]["cancelamento"] == 0
    assert log["registros"][0]["voucher"] == "761900"
    assert cliente.get("/api/log", params={"busca": "761900"}).json()["registros"]
    assert cliente.get("/api/log", params={"tipo": "xyz"}).status_code == 400


def test_api_recusa_segundo_trabalho_simultaneo(cliente):
    robo.ROBOS["leitura"].estado["rodando"] = True
    try:
        assert cliente.post("/api/coleta/iniciar").status_code == 409
    finally:
        robo.ROBOS["leitura"].estado["rodando"] = False


def test_rotas_do_robo_exigem_login(ambiente):
    with TestClient(webapp.app) as cliente:
        assert cliente.get("/api/coleta").status_code == 401
        assert cliente.post("/api/coleta/iniciar").status_code == 401
        assert cliente.get("/api/log").status_code == 401


def test_localizador_ja_concluido_nao_vira_alteracao(ambiente):
    """Dois e-mails com o mesmo localizador: o segundo não toca o HITS."""
    outlook, hits = ambiente
    outlook.mensagens["email-repetido"] = _mensagem("email-repetido", "Reserva B2B 123 (reenvio)")
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom", "email-repetido"])
    assert hits.criadas == 1
    tipos = [l["tipo"] for l in _log()]
    assert tipos.count("insercao") == 1 and "alteracao" not in tipos
    assert any(l["tipo"] == "ocorrencia" and l["detalhe"].startswith("Nada feito") for l in _log())


def test_incerta_so_repete_pelo_botao_da_linha(ambiente, tmp_path):
    """Pedido de 2026-12-08: a linha "Incerta" pode repetir a inserção pelo botão."""
    _outlook, hits = ambiente
    robo.executar_coleta("Arthur")
    localizador = _fila()["email-bom"]["localizador"]
    registro = Registro(tmp_path / "registro.sqlite")
    registro.registrar(localizador, "incerta", "Teste cancelado na etapa 'apartamento'")
    registro.fechar()
    with banco.connect() as conn:
        conn.execute("UPDATE fila SET status='incerta' WHERE entry_id='email-bom'")
    # "Inserir pendentes" não pega a incerta; o botão da linha pega.
    assert robo._ids_da_fila("reserva", robo.INSERIVEIS_EM_LOTE, robo.INSERIVEIS, None) == []
    assert robo._ids_da_fila("reserva", robo.INSERIVEIS_EM_LOTE, robo.INSERIVEIS, ["email-bom"]) == ["email-bom"]
    robo.executar_insercao("Maria", ["email-bom"], ["email-bom"])
    assert hits.criadas == 1 and _fila()["email-bom"]["status"] == "concluida"
    assert any(l["tipo"] == "ocorrencia" and "Repetindo a inserção" in l["detalhe"] for l in _log())


def test_incerta_sem_o_pedido_de_repetir_nao_e_criada(ambiente, tmp_path):
    _outlook, hits = ambiente
    robo.executar_coleta("Arthur")
    localizador = _fila()["email-bom"]["localizador"]
    registro = Registro(tmp_path / "registro.sqlite")
    registro.registrar(localizador, "incerta", "x")
    registro.fechar()
    robo.executar_insercao("Maria", ["email-bom"])
    assert hits.criadas == 0 and _fila()["email-bom"]["status"] == "incerta"


# ------------------------------------------------------------ conferência
def _inserir_uma(hits):
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    hits.conferidas.clear()
    return _fila()["email-bom"]["localizador"]


def _conferencias():
    with banco.connect() as conn:
        return [dict(linha) for linha in conn.execute("SELECT * FROM conferencias ORDER BY id")]


def test_lista_reservas_inseridas_para_conferir(ambiente):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    [reserva] = robo.reservas_inseridas()
    assert (reserva["localizador"], reserva["voucher"], reserva["status"]) == (localizador, "761900", "concluida")
    assert reserva["tem_dados"] and "dados_json" not in reserva


def test_conferencia_sem_divergencia(ambiente, tmp_path, voucher_extraido):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    resumo = robo.executar_conferencia("Joana", [localizador])
    assert "1 sem divergência" in resumo
    # A observação esperada vem dos dados guardados na criação.
    assert hits.conferidas == [("761900", adaptar(voucher_extraido, HOTEIS).reserva.dados["observacao_hits"] or None)]
    [conf] = _conferencias()
    assert (conf["resultado"], conf["usuario"]) == ("ok", "Joana")
    assert any(l["tipo"] == "conferencia" and l["usuario"] == "Joana" for l in _log())
    registro = Registro(tmp_path / "registro.sqlite")
    assert registro.obter(localizador)["status"] == "concluida"
    registro.fechar()


def test_conferencia_divergente_marca_para_conferir(ambiente, tmp_path):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = {"valor": ("585,00", "600,00", "divergente"), "status": ("Confirmada", "Confirmada", "correto")}
    robo.executar_conferencia("Joana", [localizador])
    [conf] = _conferencias()
    assert conf["resultado"] == "divergente" and "valor" in conf["detalhe"]
    registro = Registro(tmp_path / "registro.sqlite")
    assert registro.obter(localizador)["status"] == "conferir"
    registro.fechar()
    assert _fila()["email-bom"]["status"] == "conferir"


def test_conferencia_que_corrige_vira_alteracao(ambiente):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = {"anexo_pdf": ("x.pdf", "x.pdf", "corrigido")}
    robo.executar_conferencia("Joana", [localizador])
    assert _conferencias()[0]["resultado"] == "corrigido"
    assert [l["detalhe"] for l in _log() if l["tipo"] == "alteracao"][-1] == "Corrigido na conferência: anexo_pdf."


def test_falha_na_conferencia_vira_ocorrencia_e_segue(ambiente, tmp_path):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = ErroSistema("lista não carregou")
    resumo = robo.executar_conferencia("Joana", [localizador])
    assert "1 não conferida" in resumo
    assert _conferencias()[0]["resultado"] == "erro"
    assert any(l["tipo"] == "ocorrencia" and "lista não carregou" in l["detalhe"] for l in _log())
    registro = Registro(tmp_path / "registro.sqlite")
    assert registro.obter(localizador)["status"] == "concluida"   # erro de leitura não muda o status
    registro.fechar()


def test_reserva_cancelada_no_hits_para_e_avisa(ambiente, tmp_path):
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = ReservaCancelada("A reserva 761900 está Cancelada no HITS: o robô parou e não corrigiu nada.")
    resumo = robo.executar_conferencia("Joana", [localizador])
    assert "1 cancelada no HITS" in resumo
    [conf] = _conferencias()
    assert conf["resultado"] == "cancelada" and "Cancelada no HITS" in conf["detalhe"]
    assert any(l["tipo"] == "ocorrencia" and "Cancelada" in l["detalhe"] for l in _log())
    registro = Registro(tmp_path / "registro.sqlite")
    assert registro.obter(localizador)["status"] == "cancelada"   # não volta para a conferência nem é reinserida
    registro.fechar()
    assert _fila()["email-bom"]["status"] == "cancelada"
    assert localizador not in [r["localizador"] for r in robo.reservas_inseridas() if r["status"] in robo.CONFERIVEIS]


def test_reserva_realizada_no_hits_nao_e_conferida(ambiente, tmp_path):
    # Pedido de 2026-12-09: check-in já efetuado, nada a conferir.
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = ReservaRealizada("A reserva 761900 já está Realizada no HITS (check-in efetuado): "
                                        "não foi conferida.")
    robo.executar_conferencia("Joana", [localizador])
    [conf] = _conferencias()
    assert conf["resultado"] == "ok" and "Realizada" in conf["detalhe"]
    registro = Registro(tmp_path / "registro.sqlite")
    assert registro.obter(localizador)["status"] == "concluida"
    registro.fechar()


def test_navegador_fechado_interrompe_a_conferencia(ambiente):
    # 2026-12-10: o navegador fechou e as 4 reservas do lote deram o mesmo erro.
    _outlook, hits = ambiente
    localizador = _inserir_uma(hits)
    hits.conferencia = RuntimeError("Falha ao trocar de unidade pra 'X': Page.goto: "
                                    "Target page, context or browser has been closed")
    resumo = robo.executar_conferencia("Automático", [localizador, localizador, localizador])
    assert len(hits.conferidas) == 1                       # não insiste nas demais
    assert [c["resultado"] for c in _conferencias()] == ["erro"]
    # 2026-12-15: volta no automático, mas só depois de 1 h (não martela o HITS a cada 5 min).
    assert localizador not in robo.nunca_conferidas()
    assert localizador in robo.nunca_conferidas(agora=datetime.now() + _td(minutes=61))
    assert "1 de 3" in resumo


def test_api_conferencia(cliente, ambiente):
    _outlook, hits = ambiente
    assert cliente.post("/api/conferencia/iniciar", json={}).status_code == 400
    localizador = _inserir_uma(hits)
    resposta = cliente.get("/api/conferencia").json()
    assert resposta["reservas"][0]["conferivel"] and resposta["reservas"][0]["ultima_conferencia"] is None
    assert cliente.post("/api/conferencia/iniciar", json={"localizadores": [localizador]}).json()["quantidade"] == 1
    for _ in range(100):
        resposta = cliente.get("/api/conferencia").json()
        if not resposta["robo"]["rodando"]:
            break
        time.sleep(0.05)
    ultima = resposta["reservas"][0]["ultima_conferencia"]
    assert ultima["resultado"] == "ok" and ultima["campos"]["valor"][2] == "correto"
    assert cliente.get("/api/log", params={"tipo": "conferencia"}).json()["totais"]["conferencia"] == 1


def test_migracao_do_log_preserva_registros(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "antigo.db")
    antigo = sqlite3.connect(banco.DB_PATH)
    antigo.executescript("""
        CREATE TABLE log_operacoes (id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT NOT NULL,
            tipo TEXT NOT NULL CHECK(tipo IN ('coleta', 'insercao', 'alteracao', 'cancelamento', 'ocorrencia')),
            localizador TEXT, voucher TEXT, hotel TEXT, detalhe TEXT NOT NULL, usuario TEXT);
        CREATE INDEX log_operacoes_tipo ON log_operacoes(tipo, id);
        INSERT INTO log_operacoes(criado_em, tipo, detalhe, usuario) VALUES ('2026-12-07T09:00:00', 'coleta', 'antiga', 'Arthur');
    """)
    antigo.commit()
    antigo.close()
    banco.init_db()
    banco.init_db()   # rodar de novo não migra outra vez
    banco.registrar_log("conferencia", "nova")
    assert [(l["tipo"], l["detalhe"]) for l in _log()] == [("coleta", "antiga"), ("conferencia", "nova")]


def test_migracao_das_conferencias_aceita_cancelada(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "antigo.db")
    antigo = sqlite3.connect(banco.DB_PATH)
    antigo.executescript("""
        CREATE TABLE conferencias (id INTEGER PRIMARY KEY AUTOINCREMENT, localizador TEXT NOT NULL,
            voucher TEXT, hotel TEXT, conferido_em TEXT NOT NULL,
            resultado TEXT NOT NULL CHECK(resultado IN ('ok', 'corrigido', 'divergente', 'erro')),
            campos_json TEXT, detalhe TEXT, usuario TEXT);
        INSERT INTO conferencias(localizador, conferido_em, resultado) VALUES ('111', '2026-12-07T09:00:00', 'ok');
    """)
    antigo.commit()
    antigo.close()
    banco.init_db()
    banco.init_db()
    robo._salvar_conferencia("Joana", "222", "765423", "", "cancelada", None, "cancelada no HITS")
    assert [(c["localizador"], c["resultado"]) for c in _conferencias()] == [("111", "ok"), ("222", "cancelada")]


def test_categoria_igual_a_vendida_nao_e_destacada(ambiente):
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    linha = _fila()["email-bom"]
    assert (linha["categoria"], linha["categoria_alocada"]) == ("LUXO", "LUXO CA")
    assert not any("diferente da categoria" in l["detalhe"] for l in _log())
    assert robo.reservas_inseridas()[0]["categoria_diferente"] is False


def test_upgrade_de_categoria_aparece_na_fila_no_log_e_na_conferencia(ambiente):
    _outlook, hits = ambiente
    hits.categoria_hits, hits.categoria_codigo = "SUPERIOR CA", "CASP"
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    linha = _fila()["email-bom"]
    assert (linha["categoria"], linha["categoria_alocada"]) == ("LUXO", "SUPERIOR CA")
    insercao = next(l for l in _log() if l["tipo"] == "insercao")
    assert "Alocada em SUPERIOR CA, diferente da categoria do voucher (LUXO)." in insercao["detalhe"]
    reserva = robo.reservas_inseridas()[0]
    assert (reserva["categoria"], reserva["categoria_alocada"], reserva["categoria_diferente"]) == (
        "LUXO", "SUPERIOR CA", True)


def test_api_coleta_traz_a_categoria_diferente(cliente, ambiente):
    _outlook, hits = ambiente
    hits.categoria_hits = "SUPERIOR CA"
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    robo.executar_coleta("Arthur")   # e-mail já lido sai; a linha some
    with banco.connect() as conn:    # simula o e-mail ainda na lista
        conn.execute("UPDATE fila SET categoria='STANDARD', categoria_alocada='LUXO CA' WHERE entry_id='email-ruim'")
    linhas = {x["entry_id"]: x for x in cliente.get("/api/coleta").json()["reservas"]}
    assert linhas["email-ruim"]["categoria_diferente"] is True


# ------------------------------------------------- trabalhos automáticos
from datetime import datetime as _dt, timedelta as _td

from web import agenda as agenda_mod


def test_leitura_automatica_nao_repete_coleta_igual_no_log(ambiente):
    robo.executar_coleta("Arthur")
    robo.executar_coleta(agenda_mod.USUARIO, automatico=True)
    assert [l["tipo"] for l in _log()].count("coleta") == 1
    robo.executar_coleta("Arthur")            # manual sempre registra
    assert [l["tipo"] for l in _log()].count("coleta") == 2


def test_nunca_conferidas_ignora_as_ja_conferidas(ambiente):
    _outlook, hits = ambiente
    robo.executar_coleta("Arthur")
    robo.executar_insercao("Maria", ["email-bom"])
    localizador = robo.reservas_inseridas()[0]["localizador"]
    assert robo.nunca_conferidas() == [localizador]
    robo._salvar_conferencia("Maria", localizador, "761900", "", "erro", None, "HITS fora")
    assert robo.nunca_conferidas() == []                 # erro recente: espera 1 h
    depois = datetime.now() + _td(minutes=61)
    assert robo.nunca_conferidas(agora=depois) == [localizador]      # erro não conta como conferida
    robo._salvar_conferencia("Maria", localizador, "761900", "", "divergente", {}, "status")
    assert robo.nunca_conferidas() == []


def _agenda(monkeypatch, ocupado=False, pendentes=("123",)):
    chamadas = []

    def coleta(usuario, automatico=False):
        if ocupado:
            raise robo.RoboOcupado("ocupado")
        chamadas.append(("coleta", usuario, automatico))

    def conferencia(usuario, localizadores):
        chamadas.append(("conferencia", usuario, list(localizadores)))
        return len(localizadores)

    monkeypatch.setattr(robo, "iniciar_coleta", coleta)
    monkeypatch.setattr(robo, "iniciar_conferencia", conferencia)
    monkeypatch.setattr(robo, "nunca_conferidas", lambda: list(pendentes))
    inicio = _dt(2026, 12, 7, 8, 0)
    return agenda_mod.Agenda(10, 60, agora=inicio, cancelamento_min=0, insercao_min=0), inicio, chamadas


def test_agenda_le_emails_a_cada_10_min_e_confere_a_cada_hora(monkeypatch):
    agenda, inicio, chamadas = _agenda(monkeypatch)
    assert agenda.giro(inicio) == []                                  # nada vencido ao subir
    assert agenda.giro(inicio + _td(minutes=1)) == ["coleta"]
    assert agenda.giro(inicio + _td(minutes=4)) == ["conferencia"]    # 1ª conferência depois da leitura
    assert agenda.giro(inicio + _td(minutes=5)) == []
    assert agenda.giro(inicio + _td(minutes=11)) == ["coleta"]
    # As duas venceram: robôs independentes, disparam no mesmo giro.
    assert agenda.giro(inicio + _td(minutes=64)) == ["coleta", "conferencia"]
    assert ("coleta", "Automático", True) in chamadas
    assert ("conferencia", "Automático", ["123"]) in chamadas


def test_agenda_com_robo_ocupado_tenta_no_proximo_giro(monkeypatch):
    agenda, inicio, _chamadas = _agenda(monkeypatch, ocupado=True)
    assert agenda.giro(inicio + _td(minutes=1)) == []
    assert agenda.estado()["coleta"]["ultima"] is None               # continua vencida


def test_conferencia_automatica_sem_pendentes_nao_abre_o_hits(monkeypatch):
    agenda, inicio, chamadas = _agenda(monkeypatch, pendentes=())
    agenda.trabalhos["coleta"]["proxima"] = None
    assert agenda.giro(inicio + _td(minutes=60)) == []
    assert chamadas == [] and agenda.estado()["conferencia"]["resultado"] == "nada a conferir"


def test_intervalo_zero_desliga(monkeypatch):
    monkeypatch.setenv("AUTOMACAO_COLETA_MIN", "0")
    agenda = agenda_mod.Agenda(conferencia_min=60)
    assert agenda.estado()["coleta"]["proxima"] is None


def test_api_traz_a_agenda(cliente, monkeypatch):
    monkeypatch.setattr(agenda_mod, "AGENDA", agenda_mod.Agenda(10, 60))
    assert cliente.get("/api/coleta").json()["agenda"]["coleta"]["intervalo_min"] == 10
    assert cliente.get("/api/conferencia").json()["agenda"]["conferencia"]["intervalo_min"] == 60


# ------------------------------------------------------------ cancelamento
def _cancelamento_no_outlook(ambiente, monkeypatch):
    """Troca as mensagens por um único e-mail de cancelamento do portal."""
    from integrations.hits.adaptador_b2b import adaptar_cancelamento

    outlook, hits = ambiente
    outlook.mensagens = {"email-cancel": _mensagem("email-cancel", "Cancelamento da Reserva")}
    voucher = {"portal": "B2B_RESERVAS",
               "reserva": {"numero_confirmacao": "25565785", "status_portal": "CANCELADA"},
               "hotel": {"nome": "TRI HOTEL SMART CHAPECO"},
               "periodo": {"checkin": "2026-12-10", "checkout": "2026-12-12"}}
    monkeypatch.setattr(robo, "extrair_voucher", lambda *_: copy.deepcopy(voucher))
    monkeypatch.setattr(robo, "adaptar_cancelamento", lambda dados: adaptar_cancelamento(dados, HOTEIS))
    hits.canceladas = []

    def cancelar_reserva(localizador, hotel, check_in, motivo=None):
        hits.canceladas.append((localizador, hotel, check_in))
        return {"resultado": "cancelada", "voucher": "765111", "status": "Cancelada"}

    hits.cancelar_reserva = cancelar_reserva
    return outlook, hits


def test_coleta_mostra_cancelamento_pendente(ambiente, monkeypatch):
    _cancelamento_no_outlook(ambiente, monkeypatch)
    resumo = robo.executar_coleta("Arthur")
    linha = _fila()["email-cancel"]
    assert (linha["status"], linha["localizador"], linha["check_in"]) == ("cancelamento", "25565785", "10/12/2026")
    assert "1 cancelamento(s) pendente(s)" in resumo


def test_robo_de_cancelamento_cancela_loga_e_marca_lido(ambiente, monkeypatch):
    outlook, hits = _cancelamento_no_outlook(ambiente, monkeypatch)
    robo.executar_coleta("Arthur")
    assert robo.pendentes_de_cancelamento() == ["email-cancel"]
    resumo = robo.executar_cancelamento("Arthur", ["email-cancel"])
    assert resumo.startswith("Cancelamento: 1 de 1") and "1 cancelada(s)" in resumo
    assert hits.canceladas == [("25565785", "Tri Hotel Smart Chapecó", "10/12/2026")]
    assert hits.criadas == 0
    linha = _fila()["email-cancel"]
    assert (linha["status"], linha["voucher"]) == ("cancelada", "765111")
    assert [l["tipo"] for l in _log()][-1] == "cancelamento"
    assert outlook.lidas == ["email-cancel"]


def test_robo_de_insercao_nao_cancela_e_passa_o_aviso_adiante(ambiente, monkeypatch):
    _outlook, hits = _cancelamento_no_outlook(ambiente, monkeypatch)
    robo.executar_coleta("Arthur")
    with pytest.raises(ValueError):                  # o aviso não é inserível
        robo.iniciar_insercao("Arthur", None)
    robo.executar_insercao("Arthur", ["email-cancel"])   # nem pelo botão da linha
    assert hits.canceladas == [] and hits.criadas == 0
    assert _fila()["email-cancel"]["tipo"] == "cancelamento"


def test_api_cancelamento(cliente, ambiente, monkeypatch):
    _outlook, hits = _cancelamento_no_outlook(ambiente, monkeypatch)
    assert cliente.post("/api/cancelamento/iniciar", json={}).status_code == 400   # nada coletado
    cliente.post("/api/coleta/iniciar")
    estado = _esperar_robo(cliente, "/api/cancelamento")
    assert [c["status"] for c in estado["cancelamentos"]] == ["cancelamento"]
    assert cliente.get("/api/coleta").json()["reservas"] == []            # não aparece na inserção
    assert cliente.post("/api/cancelamento/iniciar", json={"entry_ids": None}).json()["quantidade"] == 1
    estado = _esperar_robo(cliente, "/api/cancelamento")
    assert estado["robo"]["erro"] is None and estado["cancelamentos"][0]["status"] == "cancelada"
    assert hits.canceladas
    assert cliente.get("/api/log", params={"tipo": "cancelamento"}).json()["totais"]["cancelamento"] == 1


def test_api_parar_por_robo(cliente):
    assert cliente.post("/api/robos/xyz/parar").status_code == 404
    assert cliente.post("/api/robos/conferencia/parar").status_code == 409
    robo.ROBOS["conferencia"].estado["rodando"] = True
    try:
        assert cliente.post("/api/robos/conferencia/parar").status_code == 200
        assert robo.ROBOS["conferencia"].estado["parar"] and not robo.ROBOS["insercao"].estado["parar"]
    finally:
        robo.ROBOS["conferencia"].estado.update(rodando=False, parar=False)
    assert set(cliente.get("/api/robos").json()["robos"]) == {"leitura", "insercao", "conferencia", "cancelamento",
                                                              "credito", "credito_hits", "noshow"}


def test_robos_se_revezam_no_hits(monkeypatch):
    monkeypatch.delenv("AUTOMACAO_ROBOS_EM_PARALELO", raising=False)
    for r in robo.ROBOS.values():
        r.estado = robo._estado_inicial()
    ordem, liberar = [], __import__("threading").Event()

    def usar(nome):
        with robo._no_robo(nome), robo._vez_no_hits():
            ordem.append(f"{nome}:entrou")
            if nome == "insercao":
                liberar.wait(2)
            ordem.append(f"{nome}:saiu")

    import threading
    primeiro = threading.Thread(target=usar, args=("insercao",))
    primeiro.start()
    time.sleep(0.1)
    segundo = threading.Thread(target=usar, args=("conferencia",))
    segundo.start()
    time.sleep(0.2)
    assert robo.ROBOS["conferencia"].estado["etapa"] == "aguardando_hits"
    liberar.set()
    primeiro.join(3)
    segundo.join(3)
    assert ordem == ["insercao:entrou", "insercao:saiu", "conferencia:entrou", "conferencia:saiu"]


def test_parada_pedida_na_espera_nao_abre_o_hits(monkeypatch):
    monkeypatch.delenv("AUTOMACAO_ROBOS_EM_PARALELO", raising=False)
    robo.ROBOS["cancelamento"].estado = robo._estado_inicial()
    assert robo._HITS.acquire(timeout=1)
    try:
        robo.ROBOS["cancelamento"].estado["parar"] = True
        with pytest.raises(robo.RoboParado):
            with robo._no_robo("cancelamento"), robo._vez_no_hits():
                raise AssertionError("não devia entrar")
    finally:
        robo._HITS.release()
        robo.ROBOS["cancelamento"].estado = robo._estado_inicial()


def test_agenda_padrao_le_insere_e_cancela_a_cada_5_min(monkeypatch):
    for nome in ("AUTOMACAO_COLETA_MIN", "AUTOMACAO_INSERCAO_MIN", "AUTOMACAO_CANCELAMENTO_MIN",
                 "AUTOMACAO_CONFERENCIA_MIN", "AUTOMACAO_CREDITO_HORA"):
        monkeypatch.delenv(nome, raising=False)
    estado = agenda_mod.Agenda().estado()
    assert {nome: t["intervalo_min"] for nome, t in estado.items()} == {
        "coleta": 5, "insercao": 5, "cancelamento": 5, "conferencia": 5, "credito": 0}
    assert estado["credito"]["hora"] is None              # Crédito: só quando alguém clica em "Coletar agora"
    assert estado["credito"]["proxima"] is None


def test_insercao_automatica_pega_so_novas_e_paradas_no_meio(ambiente, monkeypatch):
    chamadas = []
    monkeypatch.setattr(robo, "iniciar_insercao", lambda usuario, ids: chamadas.append((usuario, ids)))
    with banco.connect() as conn:
        conn.execute("DELETE FROM fila")
    vazia = dict.fromkeys(("localizador", "hotel", "check_in", "check_out", "hospede", "composicao",
                           "categoria", "categoria_alocada", "valor", "detalhe", "voucher"))
    for minuto, status in enumerate(("pendente", "criada", "correcao_pendente", "erro", "incerta",
                                     "bloqueada", "concluida")):
        robo._salvar_na_fila({**vazia, "entry_id": f"email-{status}", "tipo": "reserva", "assunto": status,
                              "recebido_em": f"2026-12-10T08:{minuto:02d}:00", "status": status})
    # 2026-12-15: a parada no meio só volta sozinha 1 h depois da última tentativa; a nova vai na hora.
    assert robo.pendentes_de_insercao() == ["email-pendente"]
    with banco.connect() as conn:
        conn.execute("UPDATE fila SET atualizado_em='2026-12-10T06:00:00'")
    inicio = _dt(2026, 12, 10, 8, 0)
    agenda = agenda_mod.Agenda(0, 0, agora=inicio, cancelamento_min=0, insercao_min=5)
    assert agenda.giro(inicio + _td(minutes=1)) == []
    assert agenda.giro(inicio + _td(minutes=2)) == ["insercao"]
    assert chamadas == [("Automático", ["email-pendente", "email-criada", "email-correcao_pendente"])]
    assert agenda.giro(inicio + _td(minutes=5)) == []
    assert agenda.giro(inicio + _td(minutes=7)) == ["insercao"]          # 5 min depois


def test_insercao_automatica_sem_pendentes_nao_abre_o_hits(monkeypatch):
    chamadas = []
    monkeypatch.setattr(robo, "pendentes_de_insercao", lambda: [])
    monkeypatch.setattr(robo, "iniciar_insercao", lambda usuario, ids: chamadas.append(ids))
    inicio = _dt(2026, 12, 10, 8, 0)
    agenda = agenda_mod.Agenda(0, 0, agora=inicio, cancelamento_min=0, insercao_min=5)
    assert agenda.giro(inicio + _td(minutes=2)) == []
    assert chamadas == [] and agenda.estado()["insercao"]["resultado"] == "nada a inserir"


def test_agenda_de_cancelamento_desligavel_e_dispara(monkeypatch):
    monkeypatch.setenv("AUTOMACAO_CANCELAMENTO_MIN", "0")
    assert agenda_mod.Agenda(10, 60).estado()["cancelamento"]["proxima"] is None
    chamadas = []
    monkeypatch.setattr(robo, "pendentes_de_cancelamento", lambda: ["email-cancel"])
    monkeypatch.setattr(robo, "iniciar_cancelamento", lambda usuario, ids: chamadas.append((usuario, ids)))
    inicio = _dt(2026, 12, 8, 8, 0)
    agenda = agenda_mod.Agenda(0, 0, agora=inicio, cancelamento_min=10, insercao_min=0)
    assert agenda.giro(inicio + _td(minutes=3)) == ["cancelamento"]
    assert chamadas == [("Automático", None)]


def test_check_in_passado_vai_para_a_aba_a_parte():
    # Pedido de 2026-12-10: check-in antes de hoje ou reserva Realizada no HITS.
    from datetime import date

    from web.robo import _data_iso, check_in_passado

    hoje = date(2026, 12, 10)
    assert _data_iso("07/12/2026") == "2026-12-07"
    assert _data_iso("") is None and _data_iso(None) is None
    assert check_in_passado("2026-12-09", None, hoje)
    assert not check_in_passado("2026-12-10", None, hoje)
    assert not check_in_passado("2026-12-20", "Conferência avulsa: sem divergências.", hoje)
    assert check_in_passado("2026-12-20", "A reserva 1 já está Realizada no HITS (check-in efetuado)", hoje)
    assert not check_in_passado(None, None, hoje)


# ------------------------------------- pausar / retomar o automático (2026-12-10)
def test_pausar_para_leitura_e_insercao_e_retomar_define_o_intervalo(monkeypatch, tmp_path):
    agenda, inicio, chamadas = _agenda(monkeypatch)
    agenda = agenda_mod.Agenda(10, 60, agora=inicio, cancelamento_min=0, insercao_min=5,
                               arquivo=tmp_path / "agenda.json")
    monkeypatch.setattr(robo, "pendentes_de_insercao", lambda: [])
    agenda.pausar()
    estado = agenda.estado()
    assert estado["coleta"]["pausado"] and estado["insercao"]["pausado"]
    assert not estado["conferencia"]["pausado"]                       # só leitura e inserção
    assert "coleta" not in agenda.giro(inicio + _td(minutes=30))       # pausada; a conferência segue
    assert not any(c[0] == "coleta" for c in chamadas)

    agenda.retomar(minutos=15, agora=inicio + _td(minutes=31))
    assert agenda.estado()["coleta"]["intervalo_min"] == 15
    assert "coleta" in agenda.giro(inicio + _td(minutes=31))           # volta já no próximo giro
    assert "coleta" not in agenda.giro(inicio + _td(minutes=40))
    assert "coleta" in agenda.giro(inicio + _td(minutes=46))           # a cada 15 min


def test_pausa_e_intervalo_valem_depois_de_reiniciar(monkeypatch, tmp_path):
    arquivo = tmp_path / "agenda.json"
    agenda_mod.Agenda(5, 5, cancelamento_min=0, insercao_min=5, arquivo=arquivo).retomar(minutos=30)
    nova = agenda_mod.Agenda(5, 5, cancelamento_min=0, insercao_min=5, arquivo=arquivo)
    assert nova.estado()["coleta"]["intervalo_min"] == 30 and nova.estado()["insercao"]["intervalo_min"] == 30
    nova.pausar()
    terceira = agenda_mod.Agenda(5, 5, cancelamento_min=0, insercao_min=5, arquivo=arquivo)
    assert terceira.estado()["coleta"]["pausado"] and terceira.estado()["coleta"]["proxima"] is None


def test_pausa_no_meio_do_disparo_nao_marca_a_proxima(monkeypatch):
    agenda, inicio, _ = _agenda(monkeypatch)
    monkeypatch.setattr(agenda, "_disparar", lambda nome: (agenda.pausar(["coleta"]), "disparado")[1])
    agenda.giro(inicio + _td(minutes=1))
    assert agenda.estado()["coleta"]["proxima"] is None


def test_agenda_recusa_pausar_trabalho_fora_da_tela_e_intervalo_invalido(tmp_path):
    agenda = agenda_mod.Agenda(5, 5, cancelamento_min=0, insercao_min=5)
    with pytest.raises(ValueError):
        agenda.pausar(["credito"])            # desde 2026-12-15 a conferência pode ser pausada
    with pytest.raises(ValueError):
        agenda.retomar(minutos=0)


def test_api_pausa_e_retoma_o_automatico(cliente):
    pausado = cliente.post("/api/agenda/pausar", json={}).json()["agenda"]
    assert pausado["coleta"]["pausado"] and pausado["insercao"]["pausado"]
    assert cliente.get("/api/coleta").json()["agenda"]["coleta"]["pausado"]
    retomado = cliente.post("/api/agenda/retomar", json={"minutos": 10}).json()["agenda"]
    assert not retomado["coleta"]["pausado"] and retomado["insercao"]["intervalo_min"] == 10
    assert cliente.post("/api/agenda/retomar", json={"minutos": 0}).status_code == 400
    assert cliente.post("/api/agenda/pausar", json={"trabalhos": ["credito"]}).status_code == 400
    with banco.connect() as conn:
        detalhes = [l["detalhe"] for l in conn.execute("SELECT detalhe FROM log_operacoes ORDER BY id")]
    assert "Automático pausado (coleta, insercao)." in detalhes
    assert any(d.startswith("Automático retomado (coleta a cada 10 min") for d in detalhes)
