"""NO SHOW (automacao_noshow/ e web/noshow.py) com HITS falso."""
from __future__ import annotations

import time
from datetime import date, timedelta
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

import web.app as webapp
import web.banco as banco
import web.credito as credito
import web.robo as robo
from automacao_noshow import regras
from automacao_noshow.coletar import coletar
from integrations.hits.erros import ErroTemporario

HOJE = date.today()
ONTEM = (HOJE - timedelta(days=1)).isoformat()
ANTEONTEM = (HOJE - timedelta(days=2)).isoformat()


def _item(voucher, check_in, status=1, grupo="NÃO", canal="BOOKING", empresa=None, valor=300.0):
    item = {"IdReservation": voucher, "Status": status,
            "StatusDesc": {1: "Confirmada", 2: "Hospedada", 4: "Cancelada"}[status], "IsGroup": grupo,
            "CreditStateDesc": "Nenhum", "CheckIn": f"{check_in}T00:00:00",
            "CheckOut": f"{(date.fromisoformat(check_in) + timedelta(days=1)).isoformat()}T00:00:00",
            "Amount": valor, "MainGuest": f"Hóspede {voucher}", "SalesChannelName": canal,
            "IdReservationChannelManager": f"LOC{voucher}"}
    if empresa:
        item["CompanyName"] = empresa
    return item


class ApiFalsa:
    def __init__(self, por_hotel, empresas=None, falhas=None):
        self.por_hotel = por_hotel
        self.empresas = empresas or {}
        self.falhas = dict(falhas or {})
        self.listas, self.lidas = [], []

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
        return {"observacao": "", "empresa": self.empresas.get(voucher, "AGÊNCIA X"), "valor_pago": 0}


# ------------------------------------------------------------------ regras
def test_periodo_volta_ate_ontem_e_no_maximo_7_dias():
    hoje = date(2026, 12, 29)
    assert regras.periodo(None, hoje) == ("2026-12-22", "2026-12-28")
    assert regras.periodo(1, hoje) == ("2026-12-28", "2026-12-28")
    with pytest.raises(ValueError):
        regras.periodo(8, hoje)


def test_candidata_e_confirmada_sem_grupo_com_check_in_vencido():
    hoje = date(2026, 12, 29)
    assert regras.motivo_fora(_item("1", "2026-12-28"), hoje) is None
    assert regras.motivo_fora(_item("2", "2026-12-29"), hoje) == "check_in_nao_venceu"
    assert regras.motivo_fora(_item("3", "2026-12-28", status=2), hoje) == "nao_confirmada"
    assert regras.motivo_fora(_item("4", "2026-12-28", grupo="SIM"), hoje) == "grupo"


def test_recepcao_e_agencia():
    assert regras.da_recepcao("RECEPÇÃO", "") and regras.da_recepcao("", "Walk in")
    assert regras.da_recepcao("Balcão") and not regras.da_recepcao("BOOKING", "BOOKING.COM")
    assert regras.agencia("", "RECEPCAO") == "Recepção"
    assert regras.agencia("CVC  VIAGENS", "B2B") == "CVC VIAGENS"
    assert regras.agencia("", "EXPEDIA") == "EXPEDIA"
    assert regras.agencia(None, None) == "Sem empresa"


def test_coleta_le_uma_lista_por_hotel_e_o_detalhe_so_sem_empresa_conhecida():
    api = ApiFalsa({"Hotel A": [_item("1", ONTEM), _item("2", ONTEM, empresa="DECOLAR"),
                                _item("3", ONTEM), _item("3", ONTEM),          # dois quartos, uma reserva
                                _item("4", ONTEM, status=2), _item("5", HOJE.isoformat()),
                                _item("6", ONTEM, grupo="SIM")]})
    resultado = coletar(api, ["Hotel A"], ANTEONTEM, ONTEM, conhecidas={("Hotel A", "3"): "CVC"})
    assert len(api.listas) == 1
    assert api.lidas == ["1"]                        # 2 tem empresa na lista; 3 já era conhecida
    assert {r["voucher"]: r["empresa"] for r in resultado.candidatas} == {"1": "AGÊNCIA X", "2": "DECOLAR",
                                                                         "3": "CVC"}
    assert resultado.status["Hotel A"]["4"] == "Hospedada"
    assert resultado.fora == {"nao_confirmada": 1, "check_in_nao_venceu": 1, "grupo": 1}


def test_reserva_com_um_quarto_cancelado_e_outro_confirmado_entra():
    # Voucher 775202 (2026-12-29): o primeiro quarto da lista veio Cancelado.
    api = ApiFalsa({"Hotel A": [_item("775202", ONTEM, status=4), _item("775202", ONTEM),
                                _item("9", ONTEM), _item("9", ONTEM, status=4)]}, empresas={"775202": "MOTOR"})
    resultado = coletar(api, ["Hotel A"], ANTEONTEM, ONTEM)
    assert sorted(r["voucher"] for r in resultado.candidatas) == ["775202", "9"]
    assert resultado.status["Hotel A"] == {"775202": "Confirmada", "9": "Confirmada"}
    r = next(r for r in resultado.candidatas if r["voucher"] == "775202")
    assert (r["quartos"], r["quartos_noshow"], r["outros_quartos"]) == (2, 1, "1 Cancelada")


def test_reserva_de_um_quarto_nao_tem_aviso():
    api = ApiFalsa({"Hotel A": [_item("1", ONTEM, empresa="X")]})
    r = coletar(api, ["Hotel A"], ANTEONTEM, ONTEM).candidatas[0]
    assert (r["quartos"], r["quartos_noshow"], r["outros_quartos"]) == (1, 1, None)


def test_hotel_que_falha_tenta_de_novo_uma_vez():
    api = ApiFalsa({"Hotel A": [_item("1", ONTEM)]}, falhas={"Hotel A": [ErroTemporario("lento")] * 2})
    resultado = coletar(api, ["Hotel A"], ANTEONTEM, ONTEM, espera_s=0)
    assert resultado.hoteis_falha == {"Hotel A": "lento"} and len(api.listas) == 2


# ------------------------------------------------------------------ tela
@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "web.db")
    banco.init_db()
    api = ApiFalsa({"Hotel A": [_item("100", ONTEM), _item("101", ANTEONTEM, canal="RECEPÇÃO"),
                                _item("102", ONTEM, empresa="CVC")],
                    "Hotel B": [_item("200", ONTEM, empresa="CVC")]})
    monkeypatch.setattr(credito, "abrir_api", lambda: api)
    monkeypatch.setattr(credito, "hoteis_da_rede", lambda: ["Hotel A", "Hotel B"])
    for r in robo.ROBOS.values():
        r.estado = robo._estado_inicial()
    return api


@pytest.fixture
def cliente(ambiente):
    with TestClient(webapp.app) as cliente:
        cliente.post("/api/auth/setup", json={"username": "admin", "display_name": "Arthur", "password": "senha-forte"})
        cliente.post("/api/auth/login", json={"username": "admin", "password": "senha-forte"})
        yield cliente


def _esperar(cliente):
    for _ in range(200):
        estado = cliente.get("/api/noshow").json()
        if not estado["robo"]["rodando"]:
            return estado
        time.sleep(0.05)
    raise AssertionError("o robô do NO SHOW não terminou")


def _reserva(estado, voucher):
    return next(r for r in estado["reservas"] if r["voucher"] == voucher)


def test_coleta_marca_e_relatorio(cliente, ambiente):
    assert cliente.post("/api/noshow/coletar", json={"dias": 7}).json()["hoteis"] == 2
    estado = _esperar(cliente)
    assert estado["robo"]["erro"] is None
    assert {r["voucher"] for r in estado["reservas"]} == {"100", "101", "102", "200"}
    assert _reserva(estado, "101")["recepcao"] and _reserva(estado, "101")["agencia"] == "Recepção"
    assert all(r["situacao"] == "pendente" for r in estado["reservas"])
    assert "4 reserva(s)" in estado["ultima_coleta"]["resumo"]
    # A rede acabou de ser coletada: outra coleta inteira só daqui a 15 min.
    recusada = cliente.post("/api/noshow/coletar", json={})
    assert recusada.status_code == 400 and "15 min" in recusada.json()["detail"]
    assert cliente.post("/api/noshow/coletar", json={"dias": 8}).status_code == 400

    r = cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "100", "situacao": "cobrada"})
    assert r.json()["situacao"] == "cobrada" and r.json()["marcada_por"] == "Arthur"
    cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "101", "situacao": "aguardando",
                                             "observacao": "  esperando   o hóspede "})
    cliente.post("/api/noshow/marcar", json={"hotel": "Hotel B", "voucher": "200", "situacao": "cancelada"})
    assert cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "999",
                                                    "situacao": "cobrada"}).status_code == 404
    assert cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "100",
                                                    "situacao": "xx"}).status_code == 400
    estado = cliente.get("/api/noshow").json()
    assert _reserva(estado, "101")["observacao"] == "esperando o hóspede"

    rel = cliente.get(f"/api/noshow/relatorio?de={ANTEONTEM}&ate={ONTEM}").json()
    t = rel["totais"]
    assert (t["total"], t["cobrada"], t["aguardando"], t["cancelada"], t["pendente"]) == (4, 1, 1, 1, 1)
    assert t["recepcao"] == 1 and t["recepcao_pct"] == 0.25 and t["valor_cobrado"] == 300.0
    assert [(g["nome"], g["total"]) for g in rel["por_agencia"]] == [("CVC", 2), ("AGÊNCIA X", 1)]
    assert [(g["nome"], g["total"], g["aguardando"]) for g in rel["por_recepcao"]] == [("Hotel A", 1, 1)]
    assert [(g["nome"], g["total"]) for g in rel["por_hotel"]] == [("Hotel A", 3), ("Hotel B", 1)]
    g = rel["graficos"]
    assert g["indicadores"]["total"] == 4 and g["indicadores"]["taxa_cobrada"] == 0.25
    assert {s["situacao"]: s["reservas"] for s in g["situacoes"]} == {"cobrada": 1, "cancelada": 1,
                                                                    "aguardando": 1, "pendente": 1}
    assert g["por_hotel"][0] == {"hotel": "Hotel A", "agencias": 2, "recepcao": 1, "total": 3}
    assert sum(d["agencias"] + d["recepcao"] for d in g["por_dia"]) == 4
    assert sum(d["agencias"] + d["recepcao"] for d in g["dia_semana"]) == 4
    assert g["agencias"][0] == {"nome": "CVC", "total": 2, "cobrada": 0}

    excel = cliente.get(f"/api/noshow/relatorio/excel?de={ANTEONTEM}&ate={ONTEM}")
    assert excel.status_code == 200
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(excel.content))
    assert wb.sheetnames == ["Resumo", "Gráficos", "Agências", "Recepções", "Por hotel", "Reservas"]
    assert len(wb["Gráficos"]._charts) == 7
    assert wb["Agências"]["A4"].value == "CVC" and wb["Agências"]["B4"].value == 2

    # Desfazer volta para "Para marcar"; fica no log.
    cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "100", "situacao": "pendente"})
    assert _reserva(cliente.get("/api/noshow").json(), "100")["marcada_por"] is None
    log = cliente.get("/api/log?tipo=noshow").json()
    assert any("desfeita" in (l["detalhe"] or "") for l in (log if isinstance(log, list) else log["registros"]))


def test_tela_avisa_reserva_com_so_parte_dos_quartos(cliente, ambiente):
    ambiente.por_hotel["Hotel A"] = [_item("300", ONTEM, status=4), _item("300", ONTEM, empresa="CVC")]
    cliente.post("/api/noshow/coletar", json={"dias": 7})
    estado = _esperar(cliente)
    r = _reserva(estado, "300")
    assert r["parcial"] and (r["quartos"], r["quartos_noshow"], r["outros_quartos"]) == (2, 1, "1 Cancelada")
    assert not _reserva(estado, "200")["parcial"]
    assert cliente.get(f"/api/noshow/relatorio?de={ANTEONTEM}&ate={ONTEM}").json()["totais"]["parciais"] == 1


def test_reserva_que_sai_do_hits_sem_marca_nao_conta_e_a_marcada_continua(cliente, ambiente, monkeypatch):
    cliente.post("/api/noshow/coletar", json={"dias": 7})
    _esperar(cliente)
    cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "102", "situacao": "cancelada"})
    # Na próxima coleta: deram entrada na 100 e cancelaram a 102 no HITS.
    ambiente.por_hotel["Hotel A"] = [_item("100", ONTEM, status=2), _item("101", ANTEONTEM, canal="RECEPÇÃO"),
                                     _item("102", ONTEM, status=4)]
    ambiente.lidas.clear()
    monkeypatch.setattr("web.noshow.INTERVALO_COLETAS_MIN", 0)
    cliente.post("/api/noshow/coletar", json={"dias": 7})
    estado = _esperar(cliente)
    assert ambiente.lidas == []                      # empresa de todas já conhecida: nenhum detalhe lido
    saiu = _reserva(estado, "100")
    assert saiu["saiu_em"] and saiu["status_hits"] == "Hospedada" and saiu["situacao"] == "pendente"
    assert _reserva(estado, "102")["situacao"] == "cancelada" and _reserva(estado, "102")["status_hits"] == "Cancelada"
    rel = cliente.get(f"/api/noshow/relatorio?de={ANTEONTEM}&ate={ONTEM}").json()
    assert rel["totais"]["total"] == 3 and rel["totais"]["sairam_sem_marca"] == 1
    assert "1 saíram da lista" in estado["ultima_coleta"]["resumo"]


def test_no_show_e_para_todos_os_usuarios(cliente):
    cliente.post("/api/admin/users", json={"username": "ana", "display_name": "Ana", "password": "senha-forte"})
    with TestClient(webapp.app) as outro:
        outro.post("/api/auth/login", json={"username": "ana", "password": "senha-forte"})
        assert outro.get("/api/noshow").status_code == 200
        assert outro.get("/api/noshow/relatorio").status_code == 200


def test_remover_some_da_lista_e_dos_relatorios_e_restaurar_pelo_log(cliente, ambiente, monkeypatch):
    cliente.post("/api/noshow/coletar", json={"dias": 7})
    _esperar(cliente)
    cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "100", "situacao": "cobrada"})
    r = cliente.post("/api/noshow/remover", json={"hotel": "Hotel A", "voucher": "100", "motivo": " duplicada "})
    assert r.status_code == 200
    assert cliente.post("/api/noshow/remover", json={"hotel": "Hotel A", "voucher": "100"}).status_code == 400
    assert cliente.post("/api/noshow/remover", json={"hotel": "Hotel A", "voucher": "999"}).status_code == 404
    removida = _reserva(cliente.get("/api/noshow").json(), "100")
    assert removida["removida"] and removida["removida_por"] == "Arthur" and removida["motivo_remocao"] == "duplicada"
    assert cliente.post("/api/noshow/marcar", json={"hotel": "Hotel A", "voucher": "100",
                                                    "situacao": "cancelada"}).status_code == 400
    rel = cliente.get(f"/api/noshow/relatorio?de={ANTEONTEM}&ate={ONTEM}").json()
    assert rel["totais"]["total"] == 3 and rel["totais"]["cobrada"] == 0

    # A coleta seguinte não traz a removida de volta.
    monkeypatch.setattr("web.noshow.INTERVALO_COLETAS_MIN", 0)
    cliente.post("/api/noshow/coletar", json={"dias": 7})
    assert _reserva(_esperar(cliente), "100")["removida"]

    log = cliente.get("/api/log?tipo=noshow").json()["registros"]
    remocao = next(l for l in log if l["detalhe"].startswith("NO SHOW: reserva removida da lista"))
    assert remocao["restauravel"] and "motivo: duplicada" in remocao["detalhe"] and remocao["voucher"] == "100"

    assert cliente.post("/api/noshow/restaurar", json={"hotel": "Hotel A", "voucher": "100"}).status_code == 200
    assert cliente.post("/api/noshow/restaurar", json={"hotel": "Hotel A", "voucher": "100"}).status_code == 400
    volta = _reserva(cliente.get("/api/noshow").json(), "100")
    assert not volta["removida"] and volta["situacao"] == "cobrada"      # a marcação que tinha volta junto
    log = cliente.get("/api/log?tipo=noshow").json()["registros"]
    assert not next(l for l in log if l["detalhe"].startswith("NO SHOW: reserva removida"))["restauravel"]
    assert any("restaurada" in l["detalhe"] for l in log)
