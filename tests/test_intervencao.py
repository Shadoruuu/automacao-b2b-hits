"""Modo acompanhado de ponta a ponta num Chromium headless (sem HITS).

Os "cliques da pessoa" são simulados com setTimeout na página, agendados
antes da pausa começar.
"""
from __future__ import annotations

import json

import pytest

from integrations.hits.intervencao import Acompanhamento, InterrupcaoManual

sync_api = pytest.importorskip("playwright.sync_api")

PAGINA = """
<html><body>
  <button id="alvo" ng-click="salvar()">Salvar contato</button>
  <input id="senha" type="password">
  <select id="tipo"><option>A</option><option>Observação Recepção</option></select>
</body></html>
"""


@pytest.fixture(scope="module")
def navegador():
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as erro:  # noqa: BLE001
            pytest.skip(f"Chromium do Playwright indisponível: {erro}")
        yield browser
        browser.close()


@pytest.fixture
def pagina_acompanhada(navegador, tmp_path):
    contexto = navegador.new_context()
    acompanhamento = Acompanhamento(ativo=True, pasta=tmp_path, espera_maxima_s=20)
    acompanhamento.instalar(contexto)
    pagina = contexto.new_page()
    pagina.set_content(PAGINA)
    yield pagina, acompanhamento, tmp_path
    contexto.close()


def _agendar(pagina, passos: list[tuple[int, str]]) -> None:
    for atraso, js in passos:
        pagina.evaluate(f"setTimeout(() => {{ {js} }}, {atraso})")


def _ler(arquivo):
    linhas = [json.loads(l) for l in arquivo.read_text(encoding="utf-8").splitlines()]
    return linhas[0], linhas[1:]


def test_grava_o_que_a_pessoa_fez_e_segue(pagina_acompanhada):
    pagina, acompanhamento, pasta = pagina_acompanhada
    pagina.click("#alvo")   # clique do robô ANTES da pausa: não deve ser gravado
    _agendar(pagina, [
        (300, "document.querySelector('#alvo').click()"),
        (400, "const s = document.querySelector('#senha'); s.value = 'segredo'; "
              "s.dispatchEvent(new Event('change', {bubbles: true}))"),
        (500, "const t = document.querySelector('#tipo'); t.selectedIndex = 1; "
              "t.dispatchEvent(new Event('change', {bubbles: true}))"),
        (900, "document.querySelector('#__hits_seguir').click()"),
    ])
    assert acompanhamento.pedir(pagina, "contato", "Empresa não encontrada") == "seguir"

    cabecalho, eventos = _ler(next(pasta.glob("*_contato.jsonl")))
    assert cabecalho["decisao"] == "seguir" and cabecalho["motivo"] == "Empresa não encontrada"
    assert [e["tipo"] for e in eventos] == ["clique", "alteracao", "alteracao"]
    assert eventos[0]["alvo"]["id"] == "alvo" and eventos[0]["alvo"]["ng_click"] == "salvar()"
    assert eventos[1]["valor"] == "[senha]"                 # senha nunca é gravada
    assert eventos[1]["alvo"]["texto"] == "[senha]"         # nem pelo texto do alvo (vazou em 2026-12-03)
    assert "segredo" not in next(pasta.glob("*_contato.jsonl")).read_text(encoding="utf-8")
    assert eventos[2]["valor"] == "Observação Recepção"
    assert pagina.locator("#__hits_painel").count() == 0    # painel some depois


def test_repetir(pagina_acompanhada):
    pagina, acompanhamento, _ = pagina_acompanhada
    _agendar(pagina, [(300, "document.querySelector('#__hits_repetir').click()")])
    assert acompanhamento.pedir(pagina, "lista", "menu não abriu") == "repetir"


def test_etapa_que_nao_pode_ser_pulada_nao_mostra_seguir(pagina_acompanhada):
    pagina, acompanhamento, _ = pagina_acompanhada
    _agendar(pagina, [
        (300, "window.__semSeguir = !document.querySelector('#__hits_seguir'); "
              "document.querySelector('#__hits_repetir').click()"),
    ])
    assert acompanhamento.pedir(pagina, "duplicidade", "x", pode_pular=False) == "repetir"
    assert pagina.evaluate("window.__semSeguir") is True


def test_cancelar_interrompe(pagina_acompanhada):
    pagina, acompanhamento, pasta = pagina_acompanhada
    _agendar(pagina, [(300, "document.querySelector('#__hits_cancelar').click()")])
    with pytest.raises(InterrupcaoManual):
        acompanhamento.pedir(pagina, "apartamento", "incerto", pode_repetir=False)
    assert next(pasta.glob("*_apartamento.jsonl"))


def test_painel_volta_depois_de_navegar(pagina_acompanhada):
    pagina, acompanhamento, _ = pagina_acompanhada
    _agendar(pagina, [
        (300, "document.body.innerHTML = '<p>outra tela</p>'"),   # SPA trocando a tela
        (1500, "window.__painelVoltou = !!document.querySelector('#__hits_painel'); "
               "document.querySelector('#__hits_seguir').click()"),
    ])
    acompanhamento.pedir(pagina, "x", "y")
    assert pagina.evaluate("window.__painelVoltou") is True


def test_mascarar_senha_e_segunda_barreira():
    from integrations.hits.intervencao import mascarar_senha

    evento = {"tipo": "tecla", "alvo": {"id": "Password", "type": "password", "texto": "abc123"}}
    assert mascarar_senha(evento)["alvo"]["texto"] == "[senha]"
    evento = {"tipo": "alteracao", "valor": "abc", "alvo": {"id": "Password", "type": None, "texto": "abc"}}
    assert mascarar_senha(evento)["valor"] == "[senha]"
    comum = {"tipo": "clique", "alvo": {"id": "Email", "type": "text", "texto": "x"}}
    assert mascarar_senha(comum)["alvo"]["texto"] == "x"


def test_desligado_nao_pausa(tmp_path):
    from integrations.hits.erros import ErroSistema

    with pytest.raises(ErroSistema):
        Acompanhamento(ativo=False, pasta=tmp_path).pedir(None, "x", "y")


def test_etapa_do_robo_pausa_e_repete(navegador, tmp_path, monkeypatch):
    """SistemaReservas._etapa: falha → painel → 'repetir' → roda de novo."""
    from integrations.hits import config
    from integrations.hits.erros import ErroTemporario
    from integrations.hits.sistema_reservas import SistemaReservas

    monkeypatch.setattr(config, "SCREENSHOTS_DIR", tmp_path / "shots")
    monkeypatch.setattr(config, "HEADLESS", False)
    robo = SistemaReservas(acompanhado=True)
    robo._acompanhamento._pasta = tmp_path
    contexto = navegador.new_context()
    robo._acompanhamento.instalar(contexto)
    robo._contexto, robo._pagina = contexto, contexto.new_page()
    robo._pagina.set_content(PAGINA)

    chamadas = []

    def passo():
        chamadas.append(1)
        if len(chamadas) == 1:
            _agendar(robo._pagina, [(300, "document.querySelector('#__hits_repetir').click()")])
            raise ErroTemporario("Não encontrei 'Reservas' visível no submenu.")
        return "ok"

    try:
        # Sem recarregar: aqui o teste é o painel (a recarga tem teste próprio).
        assert robo._etapa("lista_reservas", passo, orientacao="Abra a lista", recarregar=False) == "ok"
        assert len(chamadas) == 2
        cabecalho, _ = _ler(next(tmp_path.glob("*_lista_reservas.jsonl")))
        assert "O que fazer: Abra a lista" in cabecalho["motivo"]
    finally:
        contexto.close()
