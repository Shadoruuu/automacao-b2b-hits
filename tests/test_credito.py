"""Crédito (automacao_credito/ e web/credito.py) com HITS falso."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import web.agenda as agenda_mod
import web.app as webapp
import web.banco as banco
import web.credito as credito
import web.robo as robo
from automacao_credito import regras
from automacao_credito.coletar import coletar
from integrations.hits.erros import ErroSistema, ErroTemporario

HOJE = date.today()


def _item(voucher, check_in, credito_desc="Nenhum", status=1, grupo="NÃO", valor=500.0, **extra):
    return {"IdReservation": voucher, "Status": status, "StatusDesc": "Confirmada" if status == 1 else "Cancelada",
            "IsGroup": grupo, "CreditStateDesc": credito_desc, "CheckIn": f"{check_in}T00:00:00",
            "CheckOut": f"{(date.fromisoformat(check_in) + timedelta(days=2)).isoformat()}T00:00:00",
            "Amount": valor, "MainGuest": f"Hóspede {voucher}", "SalesChannelName": "B2B",
            "IdReservationChannelManager": f"LOC{voucher}", **extra}


class ApiFalsa:
    def __init__(self, por_hotel, detalhes=None, falhas=None):
        self.por_hotel = por_hotel
        self.detalhes = detalhes or {}
        self.falhas = dict(falhas or {})   # hotel -> lista de erros a lançar, em ordem
        self.listas = []
        self.lidas = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def reservas_por_checkin(self, hotel, inicio, fim):
        self.listas.append((hotel, inicio, fim))
        if self.falhas.get(hotel):
            raise self.falhas[hotel].pop(0)
        return list(self.por_hotel.get(hotel, []))

    def resumo_credito(self, hotel, voucher):
        self.lidas.append(voucher)
        return self.detalhes.get(voucher, {"observacao": "", "empresa": "Agência X", "valor_pago": 0})


# ------------------------------------------------------------------ regras
def test_situacao_do_credito_pelo_texto_do_hits():
    assert regras.situacao_credito("Nenhum") == "sem_credito"
    assert regras.situacao_credito("Parcial") == "parcial"
    assert regras.situacao_credito("Total") == "paga"
    assert regras.situacao_credito("???") is None


def test_grupo_confirmada_e_faturada():
    assert regras.e_grupo({"IsGroup": "SIM"}) and not regras.e_grupo({"IsGroup": "NÃO"})
    assert regras.confirmada({"Status": 1}) and not regras.confirmada({"Status": 2, "StatusDesc": "Cancelada"})
    assert regras.faturada("FATURAR DIÁRIAS\nCASAL STD")
    assert regras.faturada("PAGTO DAS DIARIAS FATURADO PARA CNPJ DA EMPRESA (B2B)")
    assert not regras.faturada("PAGTO DAS DIÁRIAS VIA CV (B2B)")


def test_cobrar_agora_so_nos_proximos_3_dias_e_sem_ja_cobrei():
    base = {"situacao": "sem_credito", "check_in": (HOJE + timedelta(days=3)).isoformat()}
    assert regras.cobrar_agora(base, cobrada=False, hoje=HOJE)
    assert not regras.cobrar_agora(base, cobrada=True, hoje=HOJE)
    assert not regras.cobrar_agora({**base, "check_in": (HOJE + timedelta(days=4)).isoformat()}, False, HOJE)
    assert not regras.cobrar_agora({**base, "situacao": "paga"}, False, HOJE)


def test_linha_da_observacao_e_periodo():
    assert regras.linha_observacao("cobrado", date(2026, 12, 15), "Arthur") == "CRÉDITO COBRADO - 15/12/2026 - Arthur"
    assert regras.linha_observacao("cartao_invalido", date(2026, 12, 15), "Ana") == "CARTÃO INVÁLIDO - 15/12/2026 - Ana"
    assert regras.periodo(60, date(2026, 12, 15)) == ("2026-12-15", "2027-02-13")
    with pytest.raises(ValueError):
        regras.periodo(61)


# ------------------------------------------------------------------ coleta
def test_coleta_tira_grupo_faturada_e_cancelada_e_le_so_as_a_cobrar():
    d = HOJE.isoformat()
    api = ApiFalsa({"Hotel A": [
        _item("1", d), _item("1", d),                                  # mesma reserva, dois quartos
        _item("2", d, grupo="SIM"), _item("3", d, status=2),
        _item("4", d, credito_desc="Total"), _item("5", d, credito_desc="Parcial"),
        _item("6", d)]},
        detalhes={"6": {"observacao": "FATURAR DIÁRIAS", "empresa": "E", "valor_pago": 0},
                  "5": {"observacao": "", "empresa": "Empresa 5", "valor_pago": 120.0}})
    res = coletar(api, ["Hotel A"], d, d)
    assert [r["voucher"] for r in res.reservas] == ["1", "4", "5"]
    assert sorted(api.lidas) == ["1", "5", "6"]                         # paga não precisa do detalhe
    parcial = next(r for r in res.reservas if r["voucher"] == "5")
    assert parcial["empresa"] == "Empresa 5" and parcial["valor_pago"] == 120.0
    assert res.fora == {"grupo": 1, "nao_confirmada": 1, "faturada": 1}


def test_hotel_que_falha_tenta_de_novo_e_os_outros_terminam():
    d = HOJE.isoformat()
    api = ApiFalsa({"Hotel A": [_item("1", d)], "Hotel B": [_item("2", d)], "Hotel C": [_item("3", d)]},
                   falhas={"Hotel A": [ErroTemporario("lento")],                       # volta na 2ª
                           "Hotel B": [ErroTemporario("lento")] * 2,                    # não volta
                           "Hotel C": [ErroSistema("Hotel 'Hotel C' não encontrado")]})  # não adianta repetir
    esperas = []
    res = coletar(api, ["Hotel A", "Hotel B", "Hotel C"], d, d, espera_s=60, dormir=esperas.append)
    assert res.hoteis_ok == ["Hotel A"] and [r["voucher"] for r in res.reservas] == ["1"]
    assert set(res.hoteis_falha) == {"Hotel B", "Hotel C"}
    assert [h for h, *_ in api.listas].count("Hotel C") == 1
    assert [h for h, *_ in api.listas].count("Hotel B") == 2          # uma tentativa a mais, só
    assert esperas == [60, 60]


def test_detalhe_guardado_nao_e_lido_de_novo():
    d = HOJE.isoformat()
    api = ApiFalsa({"Hotel A": [_item("1", d), _item("2", d), _item("3", d, credito_desc="Parcial")]},
                   detalhes={"3": {"observacao": "", "empresa": "E3", "valor_pago": 50.0}})
    primeira = coletar(api, ["Hotel A"], d, d)
    assert sorted(api.lidas) == ["1", "2", "3"]
    api.lidas.clear()
    segunda = coletar(api, ["Hotel A"], d, d, conhecidos=primeira.detalhes_lidos)
    assert api.lidas == [] and segunda.detalhes_reaproveitados == 3
    assert next(r for r in segunda.reservas if r["voucher"] == "3")["valor_pago"] == 50.0
    # Reserva que virou parcial (pagaram uma parte): lê de novo só ela.
    api.por_hotel["Hotel A"][0] = _item("1", d, credito_desc="Parcial")
    coletar(api, ["Hotel A"], d, d, conhecidos=primeira.detalhes_lidos)
    assert api.lidas == ["1"]


def test_detalhe_com_mais_de_7_dias_e_lido_de_novo():
    guardado = {"situacao": "sem_credito", "lido_em": "2026-12-01T06:00:00"}
    assert not regras.precisa_ler_detalhe(guardado, "sem_credito", hoje=date(2026, 12, 8))
    assert regras.precisa_ler_detalhe(guardado, "sem_credito", hoje=date(2026, 12, 9))


def test_api_entra_de_novo_uma_vez_so_quando_o_hits_recusa(monkeypatch):
    from integrations.hits import api as api_mod

    monkeypatch.setattr(api_mod, "INTERVALO_MINIMO_S", 0)
    hits = api_mod.ApiHits(reusar_sessao=True)
    logins = []
    monkeypatch.setattr(hits, "_get_http", lambda caminho, cab: (401, None))
    monkeypatch.setattr(hits, "__enter__", lambda: logins.append(1) or hits)
    with pytest.raises(ErroSistema, match="recusou o acesso"):
        hits._get("Reservation/1")
    assert logins == [1]


def test_api_espera_o_intervalo_entre_chamadas(monkeypatch):
    from integrations.hits import api as api_mod

    monkeypatch.setattr(api_mod, "INTERVALO_MINIMO_S", 0.2)
    api_mod._ULTIMA_CHAMADA[0] = 0.0
    inicio = time.monotonic()
    for _ in range(3):
        api_mod._no_ritmo()
    assert time.monotonic() - inicio >= 0.4


# ------------------------------------------------------------------ web
class HitsFalso:
    def __init__(self):
        self.observacoes: dict[str, list[str]] = {}
        self.chamadas = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def anotar_observacao_reserva(self, voucher, hotel, linha):
        self.chamadas.append(("anotar", voucher, hotel, linha))
        linhas = self.observacoes.setdefault(voucher, [])
        if linha in linhas:
            return "ja_existia"
        linhas.append(linha)
        return "editada"

    def remover_linha_observacao_reserva(self, voucher, hotel, linha):
        self.chamadas.append(("remover", voucher, hotel, linha))
        linhas = self.observacoes.get(voucher, [])
        if linha not in linhas:
            return "nao_tinha"
        linhas.remove(linha)
        return "removida"


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "web.db")
    banco.init_db()
    d = HOJE.isoformat()
    longe = (HOJE + timedelta(days=10)).isoformat()
    api = ApiFalsa({"Hotel A": [_item("100", d), _item("101", longe, credito_desc="Parcial"),
                                _item("102", d, credito_desc="Total")],
                    "Hotel B": [_item("200", d)]},
                   falhas={"Hotel B": [ErroTemporario("HITS lento")] * 2})
    hits = HitsFalso()
    avisos = []
    monkeypatch.setattr(credito, "abrir_api", lambda: api)
    monkeypatch.setattr(credito, "hoteis_da_rede", lambda: ["Hotel A", "Hotel B"])
    monkeypatch.setattr(credito, "enviar_aviso", lambda assunto, corpo: avisos.append((assunto, corpo)) or True)
    monkeypatch.setattr("automacao_credito.coletar.ESPERA_S", 0)
    monkeypatch.setattr(robo, "abrir_hits", lambda: hits)
    monkeypatch.setattr(robo, "validar_configuracao", lambda: [])
    monkeypatch.setattr("integrations.hits.config.ESPERA_INICIAL_SEGUNDOS", 0)
    for r in robo.ROBOS.values():
        r.estado = robo._estado_inicial()
    return api, hits, avisos


@pytest.fixture
def cliente(ambiente):
    with TestClient(webapp.app) as cliente:
        cliente.post("/api/auth/setup", json={"username": "admin", "display_name": "Arthur", "password": "senha-forte"})
        cliente.post("/api/auth/login", json={"username": "admin", "password": "senha-forte"})
        yield cliente


def _esperar(cliente):
    for _ in range(200):
        estado = cliente.get("/api/credito").json()
        if not estado["robo"]["rodando"] and not estado["robo_hits"]["rodando"]:
            time.sleep(0.05)   # o robô pode ter redisparado ao terminar
            estado = cliente.get("/api/credito").json()
            if not estado["robo"]["rodando"] and not estado["robo_hits"]["rodando"]:
                return estado
        time.sleep(0.05)
    raise AssertionError("o robô do crédito não terminou")


def _reserva(estado, voucher):
    return next(r for r in estado["reservas"] if r["voucher"] == voucher)


def test_coleta_pela_tela_guarda_lista_e_avisa_hoteis_de_fora(cliente, ambiente):
    api, _hits, avisos = ambiente
    assert cliente.post("/api/credito/coletar", json={"dias": 15}).json()["hoteis"] == 2
    estado = _esperar(cliente)
    assert estado["robo"]["erro"] is None
    assert {r["voucher"] for r in estado["reservas"]} == {"100", "101", "102"}
    assert _reserva(estado, "100")["cobrar_agora"] and not _reserva(estado, "101")["cobrar_agora"]
    assert list(estado["ultima_coleta"]["falhas"]) == ["Hotel B"]
    assert avisos and "Hotel B" in avisos[0][1]
    assert cliente.post("/api/credito/coletar", json={"dias": 61}).status_code == 400
    # A rede acabou de ser coletada: outra coleta inteira só daqui a 15 min.
    recusada = cliente.post("/api/credito/coletar", json={})
    assert recusada.status_code == 400 and "15 min" in recusada.json()["detail"]

    # "Refazer só esses hotéis": o Hotel B volta e entra na lista; o A não é lido de novo.
    api.listas.clear()
    assert cliente.post("/api/credito/refazer").json()["hoteis"] == 1
    estado = _esperar(cliente)
    assert [h for h, *_ in api.listas] == ["Hotel B"]
    assert {r["voucher"] for r in estado["reservas"]} == {"100", "101", "102", "200"}
    assert estado["ultima_coleta"]["falhas"] == {}


def test_ja_cobrei_anota_no_hits_e_desfazer_tira(cliente, ambiente):
    _api, hits, _ = ambiente
    cliente.post("/api/credito/coletar", json={})
    _esperar(cliente)
    resposta = cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "100", "tipo": "cobrado"})
    linha = resposta.json()["linha"]
    assert linha == f"CRÉDITO COBRADO - {HOJE:%d/%m/%Y} - Arthur"
    estado = _esperar(cliente)
    reserva = _reserva(estado, "100")
    assert reserva["cobrada"]["hits"] == "anotado" and not reserva["cobrar_agora"]
    assert hits.observacoes["100"] == [linha]
    assert cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "100",
                                                     "tipo": "cobrado"}).status_code == 400

    relatorio = cliente.get("/api/credito/cobrancas", params={"dia": HOJE.isoformat()}).json()
    assert relatorio["total"]["quantidade"] == 1 and relatorio["por_pessoa"][0]["usuario"] == "Arthur"

    assert cliente.post("/api/credito/desfazer", json={"hotel": "Hotel A", "voucher": "100",
                                                       "tipo": "cobrado"}).status_code == 200
    estado = _esperar(cliente)
    assert hits.observacoes["100"] == [] and _reserva(estado, "100")["cobrada"] is None
    assert _reserva(estado, "100")["cobrar_agora"]
    log = cliente.get("/api/log", params={"tipo": "credito"}).json()
    assert log["totais"]["credito"] >= 3          # coleta, anotação e retirada


def test_ja_cobrei_em_cartao_invalido_tira_a_linha_do_cartao(cliente, ambiente):
    _api, hits, _ = ambiente
    cliente.post("/api/credito/coletar", json={})
    _esperar(cliente)
    cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "101", "tipo": "cartao_invalido"})
    estado = _esperar(cliente)
    assert _reserva(estado, "101")["cartao_invalido"]["hits"] == "anotado"
    assert hits.observacoes["101"] == [f"CARTÃO INVÁLIDO - {HOJE:%d/%m/%Y} - Arthur"]

    cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "101", "tipo": "cobrado"})
    estado = _esperar(cliente)
    reserva = _reserva(estado, "101")
    assert reserva["cartao_invalido"] is None and reserva["cobrada"]["hits"] == "anotado"
    assert hits.observacoes["101"] == [f"CRÉDITO COBRADO - {HOJE:%d/%m/%Y} - Arthur"]
    assert [c[0] for c in hits.chamadas] == ["anotar", "remover", "anotar"]


def test_erro_no_hits_fica_na_linha_e_tenta_de_novo(cliente, ambiente):
    _api, hits, _ = ambiente
    cliente.post("/api/credito/coletar", json={})
    _esperar(cliente)
    original = hits.anotar_observacao_reserva
    hits.anotar_observacao_reserva = lambda *a: (_ for _ in ()).throw(ErroSistema("observação não gravou"))
    cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "100", "tipo": "cobrado"})
    marca = _reserva(_esperar(cliente), "100")["cobrada"]
    assert marca["hits"] == "erro" and "não gravou" in marca["hits_detalhe"]

    hits.anotar_observacao_reserva = original
    assert cliente.post(f"/api/credito/marcas/{marca['id']}/repetir").status_code == 200
    assert _reserva(_esperar(cliente), "100")["cobrada"]["hits"] == "anotado"


def test_credito_so_para_quem_o_admin_liberou(cliente):
    cliente.post("/api/admin/users", json={"username": "ana", "display_name": "Ana", "password": "senha-forte"})
    with TestClient(webapp.app) as outro:
        outro.post("/api/auth/login", json={"username": "ana", "password": "senha-forte"})
        assert outro.get("/api/credito").status_code == 403
        assert outro.get("/api/coleta").status_code == 200
        assert cliente.put("/api/admin/users/ana/credito", json={"liberado": True}).status_code == 200
        assert outro.get("/api/credito").status_code == 200
        assert outro.get("/api/auth/status").json()["user"]["credito"] is True
    assert cliente.put("/api/admin/users/admin/credito", json={"liberado": False}).status_code == 403


# ------------------------------------------------------------------ agenda
def test_coleta_do_credito_roda_todo_dia_as_6h(monkeypatch):
    chamadas = []
    monkeypatch.setattr(credito, "iniciar_coleta", lambda usuario: chamadas.append(usuario) or 1)
    inicio = datetime(2026, 12, 15, 8, 0)
    agenda = agenda_mod.Agenda(0, 0, agora=inicio, cancelamento_min=0, insercao_min=0, credito_hora="06:00")
    assert agenda.estado()["credito"]["proxima"] == "2026-12-16T06:00:00"
    assert agenda.giro(datetime(2026, 12, 16, 5, 59)) == []
    assert agenda.giro(datetime(2026, 12, 16, 6, 0, 20)) == ["credito"]
    assert chamadas == ["Automático"]
    assert agenda.estado()["credito"]["proxima"] == "2026-12-17T06:00:00"
    assert agenda_mod.Agenda(credito_hora="").estado()["credito"]["proxima"] is None


def test_so_credito_pausa_conferencia_e_cancelamento_pelo_arquivo(tmp_path):
    # 2026-12-15: "temporariamente vamos usar apenas a função de crédito".
    arquivo = tmp_path / "agenda.json"
    agenda_mod.Agenda(arquivo=arquivo).pausar(list(agenda_mod.PAUSAVEIS))
    estado = agenda_mod.Agenda(arquivo=arquivo, credito_hora="06:00").estado()
    assert all(estado[n]["pausado"] and estado[n]["proxima"] is None for n in agenda_mod.PAUSAVEIS)
    assert estado["credito"]["proxima"] is not None                 # o Crédito segue


def test_central_de_reservas_e_recepcao_ficam_fora(monkeypatch):
    # 2026-12-15: o Crédito é das reservas cobradas com crédito; Central, recepção, balcão e
    # walk-in não entram, pelo canal ou pela empresa.
    d = HOJE.isoformat()
    api = ApiFalsa({"Hotel A": [_item("1", d), _item("2", d, SalesChannelName="Central de Reservas"),
                                _item("3", d, SalesChannelName="RECEPÇÃO"), _item("4", d, SalesChannelName="Balcão"),
                                _item("5", d, SalesChannelName="Walk In"),
                                _item("6", d, CompanyName="Recepção Hotel A")]})
    res = coletar(api, ["Hotel A"], d, d)
    assert [r["voucher"] for r in res.reservas] == ["1"]
    assert res.fora == {"canal_fora": 5} and sorted(api.lidas) == ["1"]   # nem lê o detalhe
    assert regras.canal_fora("", "WALK-IN") and not regras.canal_fora("B2B RESERVAS", "Empresa X")
    assert not regras.canal_fora("") and not regras.canal_fora("Booking")
    monkeypatch.setenv("CREDITO_CANAIS_FORA", "Booking")
    assert regras.canal_fora("BOOKING.COM")
