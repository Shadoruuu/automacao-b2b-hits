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
            "Amount": valor, "MainGuest": f"Hóspede {voucher}", "SalesChannelName": "BOOKING",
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
    # Em inglês (HITS sem o idioma pedido, 2026-12-15).
    assert regras.situacao_credito("None") == "sem_credito"
    assert regras.situacao_credito("Partially") == "parcial"
    assert regras.situacao_credito("Full") == "paga"
    assert regras.e_grupo({"IsGroup": "YES"}) and not regras.e_grupo({"IsGroup": "NO"})
    assert regras.confirmada({"StatusDesc": "Confirmed"})


def test_resposta_irreconhecivel_nao_zera_o_hotel():
    from automacao_credito.coletar import coletar

    estranhos = [_item(str(v), "2026-12-15", credito_desc="???") for v in range(1, 6)]
    bons = [_item("10", "2026-12-15")]
    api = ApiFalsa({"Hotel A": estranhos, "Hotel B": bons + estranhos[:1]})
    resultado = coletar(api, ["Hotel A", "Hotel B"], "2026-12-15", "2026-12-18", tentativas=1)
    assert "Hotel A" in resultado.hoteis_falha and "formato que não reconheço" in resultado.hoteis_falha["Hotel A"]
    assert resultado.hoteis_ok == ["Hotel B"]        # 1 ilegível no meio de reservas boas: segue normal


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
    monkeypatch.setenv("CREDITO_ANOTAR_HITS", "true")   # os testes de anotação ligam a gravação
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


def test_ja_cobrei_em_reserva_que_ja_veio_paga_entra_nos_relatorios(cliente, ambiente, monkeypatch):
    # 2026-12-21: a equipe cobrou antes da coleta passar; a reserva já veio com crédito.
    from web import credito_relatorio as rel

    api, _, _ = ambiente
    monkeypatch.delenv("CREDITO_ANOTAR_HITS")
    hoje = HOJE.isoformat()
    api.por_hotel["Hotel A"] = [_item("300", hoje, "Total")]
    credito._coletar("Arthur", ["Hotel A"], hoje, hoje)
    assert rel.dados_periodo(HOJE, HOJE)["reservas"] == []          # paga na coleta: fora dos relatórios
    assert cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "300",
                                                     "tipo": "cobrado"}).status_code == 200
    d = rel.dados_periodo(HOJE, HOJE)
    assert [(r["voucher"], r["resultado"]) for r in d["reservas"]] == [("300", rel.COBRADA)]
    assert d["totais_cobranca"]["cobradas"] == 1
    assert [l["status"] for l in rel.situacao_do_periodo(HOJE, HOJE, "cobradas")] == ["COBRADA"]
    assert [l["voucher"] for l in rel.cobrancas_do_dia(hoje)] == ["300"]
    credito._coletar("Arthur", ["Hotel A"], hoje, hoje)               # a coleta seguinte não muda nada
    assert rel.dados_periodo(HOJE, HOJE)["reservas"][0]["resultado"] == rel.COBRADA
    assert cliente.post("/api/credito/desfazer", json={"hotel": "Hotel A", "voucher": "300",
                                                       "tipo": "cobrado"}).status_code == 200
    assert rel.dados_periodo(HOJE, HOJE)["reservas"] == []           # desfez: sai de novo
    # Marcada quando o servidor ainda não tinha a regra: acerta ao subir.
    assert cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "300",
                                                     "tipo": "cobrado"}).status_code == 200
    with banco.connect() as conn:
        conn.execute("DELETE FROM credito_acompanhamento WHERE voucher='300'")
    banco.init_db()
    assert rel.dados_periodo(HOJE, HOJE)["reservas"][0]["resultado"] == rel.COBRADA


def test_cobrado_pela_recepcao_conta_para_a_recepcao(cliente, ambiente, monkeypatch):
    # 2026-12-21: botão "Cobrado pela recepção" na lista do Crédito.
    from io import BytesIO

    from openpyxl import load_workbook

    from web import credito_relatorio as rel

    api, _, _ = ambiente
    monkeypatch.delenv("CREDITO_ANOTAR_HITS")
    hoje = HOJE.isoformat()
    api.por_hotel["Hotel A"] = [_item("400", hoje, valor=300.0), _item("401", hoje, valor=200.0)]
    credito._coletar("Arthur", ["Hotel A"], hoje, hoje)
    resposta = cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "400", "tipo": "cobrado",
                                                         "recepcao": True})
    assert resposta.json()["linha"] == f"CRÉDITO COBRADO PELA RECEPÇÃO - {HOJE:%d/%m/%Y} - Arthur"
    assert cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "401", "tipo": "cartao_invalido",
                                                     "recepcao": True}).status_code == 400
    credito.marcar("Ana", "Hotel A", "401", "cobrado")
    reserva = _reserva(cliente.get("/api/credito").json(), "400")
    assert reserva["cobrada"]["recepcao"] == 1 and not reserva["cobrar_agora"]
    cliente.post("/api/credito/recepcao", json={"dia": hoje, "quantidade": 2})
    d = rel.dados_periodo(HOJE, HOJE)
    assert d["totais_cobranca"]["cobradas"] == 1 and d["totais_cobranca"]["recepcao"] == 1
    assert [e["usuario"] for e in d["equipe"]] == ["Ana"]                   # quem clicou não vira membro
    assert d["totais_recepcao"] == {"reservas": 3, "marcadas": 1, "valor": 300.0}
    assert d["por_cobranca"][0]["recepcao"] == 3 and d["totais"]["cobradas"] == 2
    assert {r["voucher"]: r["marcado_por"] for r in d["reservas"]} == {"400": "Arthur (recepção)", "401": "Ana"}
    assert {l["voucher"]: l["observacao"] for l in rel.cobrancas_do_dia(hoje)} == {"400": "RECEPÇÃO", "401": ""}
    pessoas = {p["usuario"]: p["quantidade"] for p in credito.cobrancas(hoje)["por_pessoa"]}
    assert pessoas == {"Ana": 1, "Recepção": 1}
    wb = load_workbook(BytesIO(cliente.get("/api/credito/relatorio/extrair", params={"de": hoje, "ate": hoje}).content))
    tipos = {l[5]: l[2] for l in wb["Cobranças"].iter_rows(min_row=2, max_row=3, values_only=True)}
    assert tipos == {"400": rel.TIPO_RECEPCAO, "401": rel.TIPO_COBRADA}
    assert rel.TIPO_RECEPCAO in wb["Por dia da cobrança"]["F5"].value
    assert cliente.post("/api/credito/desfazer", json={"hotel": "Hotel A", "voucher": "400",
                                                       "tipo": "cobrado"}).status_code == 200
    assert rel.dados_periodo(HOJE, HOJE)["totais_recepcao"]["marcadas"] == 0


def test_graficos_do_relatorio_na_tela(cliente, ambiente):
    # 2026-12-23: os gráficos da aba Gráficos do Excel também na tela (mesmos números).
    from web import credito_relatorio as rel

    api, _, _ = ambiente
    hoje, amanha = HOJE.isoformat(), (HOJE + timedelta(days=1)).isoformat()
    api.por_hotel["Hotel A"] = [_item("500", hoje, valor=300.0), _item("501", amanha, valor=200.0),
                                _item("502", amanha, valor=100.0, SalesChannelName="Booking"),
                                _item("503", amanha, valor=50.0, SalesChannelName="EXPEDIA")]
    credito._coletar("Arthur", ["Hotel A"], hoje, amanha)
    credito.marcar("Ana", "Hotel A", "500", "cobrado")
    credito.marcar("Ana", "Hotel A", "501", "cobrado", recepcao=True)
    credito.marcar("Bia", "Hotel A", "502", "cartao_invalido")
    cliente.post("/api/credito/recepcao", json={"dia": hoje, "quantidade": 2, "valor": 90})
    g = cliente.get("/api/credito/relatorio", params={"de": hoje, "ate": amanha}).json()["graficos"]
    ind = g["indicadores"]
    assert ind["identificadas"] == 4 and ind["taxa"] == 0.5
    assert ind["valor_garantido"] == 500.0 and ind["valor_sem_cobranca"] == 150.0
    assert ind["cobrancas"] == 4 and ind["invalidas"] == 1 and ind["dia_mais_cobrancas"] == hoje
    assert (ind["recepcao_marcadas"], ind["recepcao_lancadas"], ind["valor_recepcao"]) == (1, 2, 290.0)
    assert ind["antecedencia_media"] == 0.0
    assert g["quem"] == {"equipe": 1, "recepcao": 3}
    assert {a["rotulo"]: a["reservas"] for a in g["antecedencia"]}["No dia do check-in"] == 1
    assert {a["rotulo"]: a["reservas"] for a in g["antecedencia"]}["1 dia antes"] == 1
    # "BOOKING" e "Booking" são um canal só (o COUNTIFS do Excel também não separa)
    assert [(c["canal"], c["entraram"], c["antes"]) for c in g["por_canal"]] == [("BOOKING", 3, 2), ("EXPEDIA", 1, 0)]
    semana = g["dia_semana"][HOJE.weekday()]
    assert (semana["equipe"], semana["recepcao"]) == (1, 3)
    assert g["por_hotel"] == [{"hotel": "Hotel A", "curto": "Hotel A", "identificadas": 4, "antes": 2, "taxa": 0.5}]
    assert sum(d["equipe"] + d["recepcao"] for d in g["por_dia"]) == 4
    assert rel.graficos(rel.dados_periodo(HOJE, HOJE + timedelta(days=1)))["indicadores"] == ind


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


def test_com_a_anotacao_desligada_a_marca_fica_so_no_sistema(cliente, ambiente, monkeypatch):
    # 2026-12-15: "não inserir as observações de crédito cobrado e cartão inválido por enquanto".
    _api, hits, _ = ambiente
    monkeypatch.delenv("CREDITO_ANOTAR_HITS")
    cliente.post("/api/credito/coletar", json={})
    _esperar(cliente)
    cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "101", "tipo": "cartao_invalido"})
    cliente.post("/api/credito/marcar", json={"hotel": "Hotel A", "voucher": "101", "tipo": "cobrado"})
    estado = _esperar(cliente)
    reserva = _reserva(estado, "101")
    assert reserva["cobrada"]["hits"] == "descartada" and reserva["cartao_invalido"] is None
    assert estado["anotar_hits"] is False and estado["pendentes_hits"] == 0
    assert hits.chamadas == [] and hits.observacoes == {}            # nada foi ao HITS
    assert cliente.post("/api/credito/desfazer", json={"hotel": "Hotel A", "voucher": "101",
                                                       "tipo": "cobrado"}).status_code == 200
    assert hits.chamadas == [] and credito.pendentes_hits() == []
    assert cliente.post("/api/credito/anotar").status_code == 400
    relatorio = cliente.get("/api/credito/cobrancas", params={"dia": HOJE.isoformat()}).json()
    assert relatorio["total"]["quantidade"] == 0                    # desfeita não conta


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


# ---------------------------------------------------------- relatório mensal
def _resultados(meses):
    from web import credito_relatorio

    return {r["voucher"]: r["resultado"] for mes in sorted(meses) for r in credito_relatorio.dados(mes)["reservas"]}


def test_relatorio_mensal_conta_cobradas_pagas_invalidas_e_as_que_sairam(ambiente, monkeypatch):
    # 2026-12-15: relatório do dia 10 — cobradas/pagas antes do check-in sobre as identificadas.
    from web import credito_relatorio

    api, hits, _ = ambiente
    monkeypatch.delenv("CREDITO_ANOTAR_HITS")
    d1, d2 = HOJE.isoformat(), (HOJE + timedelta(days=1)).isoformat()
    meses = {d1[:7], d2[:7]}
    api.por_hotel["Hotel A"] = [_item("100", d1), _item("101", d2, credito_desc="Parcial"), _item("103", d1),
                                _item("104", d1), _item("102", d1, credito_desc="Total")]
    credito._coletar("Arthur", ["Hotel A"], d1, d2)
    credito.marcar("Arthur", "Hotel A", "100", "cobrado")
    credito.marcar("Ana", "Hotel A", "101", "cartao_invalido")
    credito.marcar("Ana", "Hotel A", "104", "cartao_invalido")
    assert hits.chamadas == []                                       # nada foi ao HITS
    # Segunda coleta: a 101 aparece paga e a 103 sumiu (cancelada, faturada...).
    api.por_hotel["Hotel A"] = [_item("100", d1), _item("101", d2, credito_desc="Total"), _item("104", d1),
                                _item("102", d1, credito_desc="Total")]
    credito._coletar("Arthur", ["Hotel A"], d1, d2)
    assert _resultados(meses) == {"100": credito_relatorio.COBRADA, "101": credito_relatorio.PAGA,
                                  "103": credito_relatorio.SAIU, "104": credito_relatorio.INVALIDO}
    # A 102 já estava paga na primeira coleta: não era para cobrar, não entra.
    if len(meses) == 1:
        t = credito_relatorio.dados(d1[:7])["totais"]
        assert (t["identificadas"], t["antes_do_check_in"], t["invalidas"], t["sairam"]) == (3, 2, 1, 1)
        assert t["taxa"] == round(2 / 3, 4)
        dia = next(x for x in credito_relatorio.dados(d1[:7])["dias"] if x["dia"] == d1)
        assert (dia["identificadas"], dia["cobradas"], dia["invalidas"]) == (2, 1, 1)


def test_resultado_da_reserva_ate_o_check_in():
    from web import credito_relatorio as rel

    r = {"check_in": "2026-12-20", "paga_em": None, "fora_em": None}
    assert rel.resultado(r, {"marcada_em": "2026-12-20T09:00:00"}, None) == rel.COBRADA
    assert rel.resultado(r, {"marcada_em": "2026-12-21T09:00:00"}, None) == rel.TARDE
    assert rel.resultado({**r, "paga_em": "2026-12-19T06:00:00"}, None, {"marcada_em": "x"}) == rel.PAGA
    assert rel.resultado({**r, "paga_em": "2026-12-22T06:00:00"}, None, None) == rel.NAO_COBRADA
    assert rel.resultado({**r, "fora_em": "2026-12-18T06:00:00"}, None, None) == rel.SAIU
    assert rel.resultado(r, None, {"marcada_em": "2026-12-18T06:00:00"}) == rel.INVALIDO
    assert rel.mes_anterior(date(2027, 1, 10)) == "2026-12" and rel.mes_anterior(date(2026, 12, 10)) == "2026-11"
    with pytest.raises(ValueError):
        rel.periodo_do_mes("2026-13")


def test_planilha_tem_formulas_para_preencher_a_mao(ambiente):
    from io import BytesIO

    from openpyxl import load_workbook

    from web import credito_relatorio as rel

    conteudo = {"reservas": [{"check_in": "2026-12-05", "hotel": "Hotel A", "voucher": "100", "localizador": "L",
                              "hospede": "Fulano", "empresa": "Agência", "valor": 500.0, "resultado": rel.COBRADA,
                              "marcado_por": "Ana", "marcado_em": "2026-12-04T10:00:00",
                              "identificada_em": "2026-12-01T06:00:00"}]}
    conteudo["cobrancas"] = [{"dia": "2026-12-04", "hora": "10:00", "tipo": rel.TIPO_COBRADA, "usuario": "Ana",
                              "hotel": "Hotel A", "voucher": "100", "hospede": "Fulano", "check_in": "2026-12-05",
                              "valor": 500.0, "momento": rel.ANTES}]
    conteudo["equipe"] = [{"usuario": "Ana"}]
    wb = load_workbook(BytesIO(rel.planilha("2026-12", conteudo, ["Hotel A", "Hotel B"])))
    assert wb.sheetnames == ["Resumo", "Gráficos", "Por check-in", "Por dia da cobrança", "Equipe", "Por hotel", "Reservas",
                             "Cobranças", "Recepção", "Listas"]
    assert wb["Listas"].sheet_state == "hidden"
    assert wb["Reservas"]["I2"].value == rel.COBRADA and wb["Reservas"]["A2"].value.date() == date(2026, 12, 5)
    assert any("I2:I" in str(v.sqref) for v in wb["Reservas"].data_validations.dataValidation)
    pc = wb["Por check-in"]
    assert pc["A5"].value.date() == date(2026, 12, 1) and pc["A35"].value.date() == date(2026, 12, 31)
    assert pc["C5"].value.startswith("=IF($A5") and "COUNTIFS(Reservas!$A:$A" in pc["C5"].value
    assert pc["A36"].value == "Total" and pc["B36"].value == "=SUM(B5:B35)"
    cob = wb["Cobranças"]
    assert cob["A2"].value.date() == date(2026, 12, 4) and cob["D2"].value == "Ana"
    assert cob["K2"].value.startswith('=IF(OR($A2="",$H2=""),"",IF($A2<=$H2')       # antes/depois do check-in
    pd_ = wb["Por dia da cobrança"]
    assert "'Cobranças'!$A:$A,$A5" in pd_["B5"].value and "SUMIFS('Recepção'!$D:$D,'Recepção'!$A:$A,$A5)" in pd_["F5"].value
    assert pd_["G5"].value == "=B5+F5"
    eq = wb["Equipe"]
    assert eq["A5"].value == "Ana" and "'Cobranças'!$D:$D,$A5" in eq["B5"].value
    rec_linha = 5 + 1 + rel.LINHAS_EQUIPE_EM_BRANCO
    assert eq.cell(rec_linha, 1).value.startswith("Recepção") and "SUM('Recepção'!$D$5:" in eq.cell(rec_linha, 2).value
    assert wb["Recepção"]["A5"].value.date() == date(2026, 12, 1)                     # um dia por linha
    assert [wb["Por hotel"].cell(i, 1).value for i in (5, 6)] == ["Hotel A", "Hotel B"]
    assert wb["Resumo"]["B6"].value == "='Por check-in'!B36"
    assert wb["Resumo"]["B16"].value == "='Por dia da cobrança'!B36"
    assert len(wb["Resumo"]._charts) == 2 and all(len(wb[a]._charts) == 1 for a in
                                                  ("Por check-in", "Por dia da cobrança", "Equipe", "Por hotel"))
    em_branco = load_workbook(BytesIO(rel.planilha("2026-02", None, ["Hotel A"])))
    assert em_branco["Por check-in"]["A33"].value == "Total"   # 28 dias: linhas 5 a 32
    assert em_branco["Cobranças"]["A2"].value is None and em_branco["Equipe"]["A5"].value is None


def test_extrator_conta_pelo_dia_da_cobranca_e_por_membro(cliente, ambiente, monkeypatch):
    # 2026-12-15: "no dia 15 cobrei reservas do dia 31 — entram como cobradas dia 15".
    from io import BytesIO

    from openpyxl import load_workbook

    from web import credito_relatorio as rel

    api, _, _ = ambiente
    monkeypatch.delenv("CREDITO_ANOTAR_HITS")
    perto, longe = HOJE.isoformat(), (HOJE + timedelta(days=16)).isoformat()
    api.por_hotel["Hotel A"] = [_item("200", perto), _item("201", longe), _item("202", longe)]
    credito._coletar("Arthur", ["Hotel A"], perto, longe)
    credito.marcar("Ana", "Hotel A", "200", "cobrado")
    credito.marcar("Ana", "Hotel A", "201", "cobrado")
    credito.marcar("Bia", "Hotel A", "202", "cartao_invalido")
    d = rel.dados_periodo(HOJE, HOJE)                       # só o dia de hoje
    assert d["totais"]["identificadas"] == 1                # check-in hoje: só a 200
    assert d["totais_cobranca"]["cobradas"] == 2 and d["totais_cobranca"]["antes"] == 2   # a 201 conta hoje
    assert d["totais_cobranca"]["invalidas"] == 1
    assert [(e["usuario"], e["cobradas"], e["invalidas"]) for e in d["equipe"]] == [("Ana", 2, 0), ("Bia", 0, 1)]
    assert d["por_cobranca"][0]["cobradas"] == 2
    resposta = cliente.get("/api/credito/relatorio/extrair", params={"de": perto, "ate": perto})
    assert resposta.status_code == 200 and f"credito-{perto}-a-{perto}.xlsx" in resposta.headers["content-disposition"]
    wb = load_workbook(BytesIO(resposta.content))
    assert sorted(wb["Cobranças"].cell(i, 6).value for i in (2, 3, 4)) == ["200", "201", "202"]
    assert wb["Reservas"]["C2"].value == "200" and wb["Reservas"]["C3"].value is None
    previa = cliente.get("/api/credito/relatorio", params={"de": perto, "ate": perto}).json()
    assert previa["totais_cobranca"]["cobradas"] == 2 and previa["mes"] is None and "cobrancas" not in previa
    assert cliente.get("/api/credito/relatorio/extrair", params={"de": longe, "ate": perto}).status_code == 400
    branco = cliente.get("/api/credito/relatorio/extrair", params={"de": perto, "ate": perto, "modelo": "true"})
    assert "em-branco" in branco.headers["content-disposition"]
    assert cliente.get("/api/credito/relatorio", params={"de": "2026-12-01", "ate": "2026-12-31"}).json()["mes"] == "2026-12"


def test_pdf_do_dia_no_modelo_da_equipe(cliente, monkeypatch):
    import re
    from urllib.parse import unquote

    from web import credito_relatorio as rel

    url, hoje = "/api/credito/cobrancas/pdf", HOJE.isoformat()
    assert cliente.get(url, params={"dia": hoje}).status_code == 404       # nada marcado
    assert cliente.get(url, params={"dia": "hoje"}).status_code == 400
    marcas = [  # hotel, voucher, tipo, canal, localizador, ativa
        ("Tri Hotel Smart Santa Maria", "5", "cobrado", "EXPEDIA", "0123", 1),
        ("Tri Hotel São João Batista", "4", "cobrado", "EZ LINK", "RES4-1", 1),
        ("Tri Hotel Executive Lajeado", "2", "cartao_invalido", "MOTOR DE RESERVAS", "RES2-1", 1),
        ("Tri Hotel Executive Lajeado", "1", "cobrado", "Booking", "5672520414", 1),
        ("Tri Hotel Executive Lajeado", "1", "cartao_invalido", "Booking", "5672520414", 1),   # vale a cobrança
        ("Tri Hotel Canela", "9", "cobrado", "BOOKING", "9", 0)]                                # desfeita
    with banco.connect() as conn:
        for hotel, voucher, tipo, canal, loc, ativa in marcas:
            conn.execute("INSERT INTO credito_marcas(hotel, voucher, tipo, linha, usuario, marcada_em, ativa, hits, "
                         "check_in) VALUES (?, ?, ?, '', 'Ana', ?, ?, 'descartada', ?)",
                         (hotel, voucher, tipo, f"{hoje}T10:00:00", ativa, hoje))
            conn.execute("INSERT OR IGNORE INTO credito_acompanhamento(hotel, voucher, localizador, canal, check_in, "
                         "identificada_em, situacao_inicial, situacao, atualizado_em) "
                         "VALUES (?, ?, ?, ?, ?, '', 'sem_credito', 'sem_credito', '')",
                         (hotel, voucher, loc, canal, hoje))
    with banco.connect() as conn:   # parte do crédito lançada no HITS: PARCIAL na observação
        conn.execute("UPDATE credito_acompanhamento SET situacao='parcial' WHERE voucher IN ('1', '4')")
    assert {l["voucher"]: l["observacao"] for l in rel.cobrancas_do_dia(hoje)} == {
        "1": "PARCIAL", "2": "", "4": "EZ LINK - PARCIAL", "5": ""}
    assert {c["situacao"] for c in credito.cobrancas(hoje)["cobrancas"] if c["voucher"] in ("1", "4")} == {"parcial"}
    with banco.connect() as conn:   # quitada depois: o aviso sai
        conn.execute("UPDATE credito_acompanhamento SET situacao='paga' WHERE voucher IN ('1', '4')")
    html = rel.html_do_dia(hoje)
    linhas = [re.findall(r"<td[^>]*>(.*?)</td>", l) for l in re.findall(r"<tr[^>]*>(.*?)</tr>", html)[1:]]
    d = f"{HOJE:%d/%m}"
    assert sorted(linhas[:2], key=lambda l: l[4]) == [
        [d, "Ex Lajeado", "BOOKING", "5672520414", "1", "VALIDO", ""],
        [d, "Ex Lajeado", "MOTOR", "RES2-1", "2", "INVALIDO", ""]]
    assert linhas[2:] == [[""], [d, "São João Batista", "OPERADORA", "RES4-1", "4", "VALIDO", "EZ LINK"],
                          [""], [d, "Smart Santa Maria", "EXPEDIA", "0123", "5", "VALIDO", ""]]
    monkeypatch.setattr(rel, "pdf_do_dia", lambda dia: b"%PDF-teste")   # sem abrir o navegador no teste
    resposta = cliente.get(url, params={"dia": hoje})
    assert resposta.headers["content-type"] == "application/pdf" and resposta.content == b"%PDF-teste"
    assert f"COBRANÇAS - {HOJE:%d_%m}.pdf" in unquote(resposta.headers["content-disposition"])


def test_pdf_de_cobradas_e_nao_cobradas_do_periodo(cliente, monkeypatch):
    from io import BytesIO
    from urllib.parse import unquote

    from openpyxl import load_workbook

    from web import credito_relatorio as rel

    d, depois = HOJE.isoformat(), (HOJE + timedelta(days=5)).isoformat()
    tarde = f"{depois}T10:00:00"
    reservas = [  # voucher, canal, check-in, situação, paga_em, fora_em, marca
        ("1", "BOOKING", d, "parcial", None, None, "cobrado"),
        ("2", "BOOKING", d, "sem_credito", None, None, None),
        ("3", "EZ LINK", d, "parcial", None, None, None),
        ("4", "BOOKING", d, "sem_credito", None, None, "cartao_invalido"),
        ("5", "BOOKING", d, "paga", tarde, None, None),                    # paga só depois do check-in
        ("6", "BOOKING", d, "sem_credito", None, tarde, None),             # cancelada sem cobrança
        ("7", "BOOKING", depois, "sem_credito", None, None, None)]         # fora do período
    with banco.connect() as conn:
        for v, canal, check_in, situacao, paga, fora, marca in reservas:
            conn.execute("INSERT INTO credito_acompanhamento(hotel, voucher, canal, check_in, identificada_em, "
                         "situacao_inicial, situacao, paga_em, fora_em, atualizado_em) "
                         "VALUES ('Hotel A', ?, ?, ?, ?, 'sem_credito', ?, ?, ?, '')",
                         (v, canal, check_in, f"{d}T08:00:00", situacao, paga, fora))
            if marca:
                conn.execute("INSERT INTO credito_marcas(hotel, voucher, tipo, linha, usuario, marcada_em, hits, "
                             "check_in) VALUES ('Hotel A', ?, ?, '', 'Ana', ?, 'descartada', ?)",
                             (v, marca, f"{d}T09:00:00", check_in))

    def status(quais):
        return {l["voucher"]: l["status"] for l in rel.situacao_do_periodo(HOJE, HOJE, quais)}
    assert status("todas") == {"1": "COBRADA", "2": "NÃO COBRADA", "3": "NÃO COBRADA", "4": "INVALIDO",
                               "5": "PAGA NO HITS"}
    assert set(status("cobradas")) == {"1"} and set(status("nao_cobradas")) == {"2", "3", "4"}
    linhas = {l["voucher"]: l for l in rel.situacao_do_periodo(HOJE, HOJE)}
    assert linhas["1"]["observacao"] == "PARCIAL" and linhas["1"]["por"] == f"Ana {HOJE:%d/%m}"
    assert linhas["3"]["observacao"] == "EZ LINK - PARCIAL" and linhas["2"]["por"] == ""
    assert "5 reserva(s): 1 cobrada(s), 2 não cobrada(s)" in rel.html_da_situacao(HOJE, HOJE)
    url = "/api/credito/relatorio/situacao"
    assert cliente.get(url, params={"de": d, "ate": d, "quais": "x"}).status_code == 400
    assert cliente.get(url, params={"de": "2026-01-01", "ate": "2026-01-02"}).status_code == 404
    monkeypatch.setattr(rel, "pdf_da_situacao", lambda *a: b"%PDF-teste")
    resposta = cliente.get(url, params={"de": d, "ate": d, "quais": "nao_cobradas"})
    assert f"CRÉDITO - NÃO COBRADAS - {HOJE:%d_%m} a {HOJE:%d_%m}.pdf" in unquote(resposta.headers["content-disposition"])
    # No Excel completo, PARCIAL também vai na coluna Observação.
    wb = load_workbook(BytesIO(cliente.get("/api/credito/relatorio/extrair", params={"de": d, "ate": d}).content))
    parciais = [l[2] for l in wb["Reservas"].iter_rows(min_row=2, max_row=9, values_only=True) if l[12] == "PARCIAL"]
    assert sorted(parciais) == ["1", "3"]
    assert [l[5] for l in wb["Cobranças"].iter_rows(min_row=2, max_row=9, values_only=True) if l[11] == "PARCIAL"] == ["1"]


def test_cobrancas_da_recepcao_lancadas_na_tela_entram_no_relatorio(cliente):
    # 2026-12-16: "faça o campo da tela" para as reservas que a recepção cobrou.
    from io import BytesIO

    from openpyxl import load_workbook

    hoje, ontem = HOJE.isoformat(), (HOJE - timedelta(days=1)).isoformat()
    novo = cliente.post("/api/credito/recepcao", json={"dia": hoje, "hotel": "Hotel A", "quantidade": 3,
                                                       "valor": 450.5, "observacao": "  balcão  "})
    assert novo.status_code == 200 and novo.json()["observacao"] == "balcão"
    assert cliente.post("/api/credito/recepcao", json={"dia": ontem, "quantidade": 2}).status_code == 200
    amanha = (HOJE + timedelta(days=1)).isoformat()
    assert cliente.post("/api/credito/recepcao", json={"dia": amanha, "quantidade": 1}).status_code == 400
    assert cliente.post("/api/credito/recepcao", json={"dia": hoje, "quantidade": 0}).status_code == 400
    assert cliente.post("/api/credito/recepcao", json={"dia": "ontem", "quantidade": 1}).status_code == 400
    assert cliente.post("/api/credito/recepcao", json={"dia": hoje, "quantidade": 1, "valor": -1}).status_code == 400
    previa = cliente.get("/api/credito/relatorio", params={"de": ontem, "ate": hoje}).json()
    assert previa["totais_recepcao"] == {"reservas": 5, "marcadas": 0, "valor": 450.5}
    assert [d["recepcao"] for d in previa["por_cobranca"]] == [2, 3]
    assert [x["quantidade"] for x in previa["recepcao"]] == [2, 3]
    assert cliente.get("/api/credito/relatorio", params={"de": hoje, "ate": hoje}).json()["totais_recepcao"]["reservas"] == 3
    # Sai preenchido na aba Recepção do Excel (que as outras abas somam).
    wb = load_workbook(BytesIO(cliente.get("/api/credito/relatorio/extrair", params={"de": ontem, "ate": hoje}).content))
    aba = wb["Recepção"]
    linhas = [(aba.cell(i, 2).value, aba.cell(i, 4).value, aba.cell(i, 5).value) for i in (5, 6)]
    assert linhas == [(None, 2, None), ("Hotel A", 3, 450.5)]
    assert "balcão" in aba["F6"].value and aba["A7"].value is None
    # Apagar tira dos relatórios.
    assert cliente.delete(f"/api/credito/recepcao/{novo.json()['id']}").status_code == 200
    assert cliente.delete(f"/api/credito/recepcao/{novo.json()['id']}").status_code == 400
    assert cliente.get("/api/credito/relatorio", params={"de": ontem, "ate": hoje}).json()["totais_recepcao"]["reservas"] == 2


def test_relatorio_sai_sozinho_no_dia_10_e_uma_vez_so(ambiente):
    from web import credito_relatorio as rel

    assert rel.entregar_se_devido(date(2027, 1, 10)) is None            # nada registrado ainda
    with banco.connect() as conn:
        conn.execute("INSERT INTO credito_acompanhamento(hotel, voucher, canal, check_in, identificada_em, "
                     "situacao_inicial, situacao, atualizado_em) VALUES ('Hotel A', '1', 'EXPEDIA', '2026-12-20', "
                     "'2026-12-18T10:00:00', 'sem_credito', 'sem_credito', '2026-12-18T10:00:00')")
    assert rel.entregar_se_devido(date(2026, 12, 10)) is None           # novembro: antes de registrar
    assert rel.entregar_se_devido(date(2027, 1, 9)) is None
    assert rel.entregar_se_devido(date(2027, 1, 10), ["Hotel A"]) == "2026-12"
    assert rel.guardado("2026-12")["totais"]["nao_cobradas"] == 1
    assert rel.arquivo_guardado("2026-12").exists()
    assert rel.guardado("2026-12")["usuario"] == "Automático"
    assert rel.entregar_se_devido(date(2027, 1, 11)) is None           # já guardado


def test_relatorio_pela_tela(cliente):
    resposta = cliente.get("/api/credito/relatorio", params={"mes": "2026-12"})
    assert resposta.status_code == 200 and len(resposta.json()["dias"]) == 31
    assert resposta.json()["guardado"] is None
    assert cliente.get("/api/credito/relatorio", params={"mes": "dez"}).status_code == 400
    arquivo = cliente.get("/api/credito/relatorio/arquivo", params={"mes": "2026-12"})
    assert arquivo.status_code == 200 and arquivo.content[:2] == b"PK"
    assert "credito-2026-12.xlsx" in arquivo.headers["content-disposition"]
    modelo = cliente.get("/api/credito/relatorio/arquivo", params={"mes": "2026-12", "modelo": "true"})
    assert "em-branco" in modelo.headers["content-disposition"]
    assert cliente.post("/api/credito/relatorio/gerar", json={"mes": "2026-12"}).json()["mes"] == "2026-12"
    assert [g["mes"] for g in cliente.get("/api/credito/relatorio").json()["guardados"]] == ["2026-12"]


def test_so_entram_os_canais_do_credito_e_o_motor_com_o_nome_do_hotel(monkeypatch):
    # 2026-12-15: Booking, motor de reservas (empresa = nome do hotel), Expedia, Decolar,
    # EZ Link, Canal TMC, Kombie e HRS. O resto (B2B, BestBuy, Coobrastur...) fica de fora.
    d = HOJE.isoformat()
    canais = {"1": "BOOKING", "2": "Booking", "3": "EXPEDIA", "4": "DECOLAR", "5": "EZ LINK", "6": "CANAL TMC",
              "7": "KOMBIE OPERADORA", "8": "HRS", "9": "B2B", "10": "BESTBUY TRAVEL", "11": "COOBRASTUR",
              "12": "", "13": "PAYTRACK OPERADORA"}
    motor = {"20": "TRI HOTEL CANELA", "21": "TRI HOTEL E FLAT CAXIAS", "22": "Tri Hotel & Flat Caxias",
             "23": "TRI HOTEL SÃO JOÃO BATISTA", "24": "WHATSAPP CENTRAL", "25": "TRANSFÊRENCIA ENTRE UNIDADES"}
    itens = [_item(v, d, SalesChannelName=c) for v, c in canais.items()]
    itens += [_item(v, d, SalesChannelName="MOTOR DE RESERVAS") for v in motor]
    api = ApiFalsa({"Hotel A": itens},
                   detalhes={v: {"observacao": "", "empresa": e, "valor_pago": 0} for v, e in motor.items()})
    res = coletar(api, ["Hotel A"], d, d)
    assert sorted(int(r["voucher"]) for r in res.reservas) == [1, 2, 3, 4, 5, 6, 7, 8, 20, 21, 22, 23]
    assert res.fora == {"canal_nao_considerado": 7}            # 5 canais + 2 do motor sem nome de hotel
    assert not any(v in api.lidas for v in canais if int(v) >= 9)   # canal de fora nem lê o detalhe
    assert regras.considerada("MOTOR DE RESERVAS", "")             # paga do motor: empresa não lida
    assert not regras.considerada("BOOKING", "WHATSAPP RECEPÇÃO")  # recepção continua fora
    monkeypatch.setenv("CREDITO_EMPRESAS_MOTOR", "HOTEL CANELA")
    assert regras.considerada("MOTOR DE RESERVAS", "Hotel Canela")
    monkeypatch.setenv("CREDITO_CANAIS", "B2B")
    assert regras.considerada("B2B", "") and not regras.considerada("BOOKING", "")


# ------------------------------------------- entrada no HITS (2026-12-15, 12:11)
class _PaginaFalsa:
    """Página do HITS: a entrada traz o acesso; a lista de hotéis só vem se
    `lista_na_escolha` e a tela de escolha de hotel (#/login) for RECARREGADA
    (ir para #/login só troca a âncora: achado ao vivo em 2026-12-15).
    `no_navegador`: lista que o HITS guardou no sessionStorage."""

    def __init__(self, lista_na_escolha=True, acesso=True, no_navegador=None):
        self.ouvintes = {}
        self.url = "https://hits.exemplo/#/home"
        self.lista_na_escolha, self.acesso = lista_na_escolha, acesso
        self.no_navegador = no_navegador or []
        self.visitas = []

    def on(self, evento, funcao):
        self.ouvintes[evento] = funcao

    def wait_for_timeout(self, _ms):
        pass

    def entrar(self):
        if self.acesso:
            pedido = type("P", (), {"url": "https://hits.exemplo/api/Home", "headers": {"authorization": "x"}})
            self.ouvintes["request"](pedido)

    def goto(self, url, **_):
        self.visitas.append(url)
        self.url = url

    def reload(self, **_):
        self.visitas.append("recarregar")
        if self.url.endswith("#/login") and self.lista_na_escolha:
            # Como o HITS responde hoje: marcas, cada uma com os hotéis em "Properties".
            marcas = [{"IdBrand": 1, "Name": "TRI Hoteis",
                       "Properties": [{"IdProperty": 7, "Name": "Hotel A", "City": "X"}]}]
            resposta = type("R", (), {"url": "https://hits.exemplo/api/User/GetUserBrands/314/",
                                      "json": lambda s: marcas})
            self.ouvintes["response"](resposta())

    def evaluate(self, _js):
        return self.no_navegador


def _api_com_pagina(monkeypatch, tmp_path, pagina):
    import integrations.hits.api as api_mod
    import integrations.hits.sistema_reservas as sr

    class SistemaFalso:
        def __init__(self, **_):
            self._pagina = pagina

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def _garantir_login(self):
            pagina.entrar()

    monkeypatch.setattr(sr, "SistemaReservas", SistemaFalso)
    monkeypatch.setattr(api_mod.config, "SISTEMA_URL", "https://hits.exemplo/#/home")
    monkeypatch.setattr(api_mod, "_ARQUIVO_HOTEIS", tmp_path / "storage_state_rede_hoteis.json")
    return api_mod


def test_sessao_salva_sem_lista_de_hoteis_abre_a_escolha_de_hotel(monkeypatch, tmp_path):
    pagina = _PaginaFalsa()
    api_mod = _api_com_pagina(monkeypatch, tmp_path, pagina)
    with api_mod.ApiHits() as api:
        assert api.id_hotel("Hotel A") == 7
    assert pagina.visitas == ["https://hits.exemplo/#/login", "recarregar"]
    assert api_mod._ler_hoteis_guardados() == [{"IdProperty": 7, "Name": "Hotel A"}]   # guardada


def test_lista_de_hoteis_nas_duas_respostas_do_hits():
    from integrations.hits.api import _hoteis_da_resposta

    antiga = [{"IdProperty": 7, "Name": "Hotel A"}, {"IdProperty": None, "Name": "?"}]
    assert _hoteis_da_resposta("https://h/api/GetUserProperties", antiga) == antiga[:1]
    marcas = [{"Name": "Marca", "Properties": [{"IdProperty": 7, "Name": "Hotel A"}]},
              {"Name": "Outra", "Properties": [{"IdProperty": 8, "Name": "Hotel B"}]}]
    assert [p["IdProperty"] for p in _hoteis_da_resposta("https://h/api/User/GetUserBrands/1/", marcas)] == [7, 8]
    assert _hoteis_da_resposta("https://h/api/User/GetUserBrands/1/", {"erro": 1}) == []


def test_lista_de_hoteis_guardada_pelo_proprio_hits_no_navegador(monkeypatch, tmp_path):
    pagina = _PaginaFalsa(lista_na_escolha=False, no_navegador=[{"IdProperty": 9, "Name": "Hotel B"}])
    api_mod = _api_com_pagina(monkeypatch, tmp_path, pagina)
    with api_mod.ApiHits() as api:
        assert api.id_hotel("Hotel B") == 9
    assert api_mod._ler_hoteis_guardados() == [{"IdProperty": 9, "Name": "Hotel B"}]


def test_sem_lista_usa_a_guardada_e_sem_nada_diz_o_que_faltou(monkeypatch, tmp_path):
    api_mod = _api_com_pagina(monkeypatch, tmp_path, _PaginaFalsa(lista_na_escolha=False))
    with pytest.raises(ErroTemporario, match=r"a lista de hotéis da conta de rede \(tela: https://hits.exemplo/#/login\)"):
        api_mod.ApiHits().__enter__()
    api_mod._guardar_hoteis([{"IdProperty": 7, "Name": "Hotel A", "Outro": 1}])
    with api_mod.ApiHits() as api:
        assert api.id_hotel("Hotel A") == 7
    api_mod = _api_com_pagina(monkeypatch, tmp_path, _PaginaFalsa(acesso=False))
    with pytest.raises(ErroTemporario, match="o acesso"):
        api_mod.ApiHits().__enter__()


def test_entrada_que_falha_tenta_de_novo_e_nao_trava_a_proxima_coleta(cliente, ambiente, monkeypatch):
    api, _hits, _ = ambiente
    tentativas = []

    class Entrada:
        def __enter__(self):
            tentativas.append(1)
            if len(tentativas) == 1:
                raise ErroTemporario("HITS abriu, mas não consegui ler a lista de hotéis")
            return api

    monkeypatch.setattr(credito, "abrir_api", lambda: Entrada())
    monkeypatch.setattr(credito, "hoteis_da_rede", lambda: ["Hotel A"])
    cliente.post("/api/credito/coletar", json={})
    estado = _esperar(cliente)
    assert len(tentativas) == 2 and estado["robo"]["erro"] is None
    assert {r["voucher"] for r in estado["reservas"]} == {"100", "101", "102"}

    # Coleta que nem entrou no HITS não segura a próxima por 15 min.
    tentativas.clear()
    monkeypatch.setattr(credito, "abrir_api", lambda: type("X", (), {"__enter__": lambda s: (_ for _ in ()).throw(
        ErroTemporario("fora do ar"))})())
    with banco.connect() as conn:
        conn.execute("DELETE FROM credito_coletas")
    cliente.post("/api/credito/coletar", json={})
    _esperar(cliente)
    assert credito.ultima_coleta()["resumo"].startswith(credito.NAO_CONCLUIDA) and len(tentativas) == 0
    assert cliente.post("/api/credito/coletar", json={}).status_code == 202
    _esperar(cliente)
