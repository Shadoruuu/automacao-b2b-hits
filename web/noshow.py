"""NO SHOW na interface web (pedido de 2026-12-29, docs/noshow.md).

- coleta (robô "noshow", só pelo botão): lê no HITS, pela API e SÓ LENDO, as
  reservas com check-in dos últimos 7 dias que continuam Confirmadas (sem grupo)
  e guarda em `noshow_reservas`. Menor número de requisições: uma lista por
  hotel; o detalhe só para a empresa que a lista não traz e ninguém leu antes.
- marcas: a pessoa responsável registra "Cobrada NO SHOW", "Cancelada" ou
  "Aguardando retorno". Fica só no sistema: nada é gravado no HITS.
- relatórios: agências que mais geram NO SHOW, quantas reservas da recepção
  ficam para NO SHOW e quais recepções (hotéis) mais têm.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from io import BytesIO

from automacao_noshow import regras
from automacao_noshow.coletar import coletar

from . import credito, robo
from .banco import connect, now, registrar_log

log = logging.getLogger(__name__)

ROTULOS_FORA = {"nao_confirmada": "já não confirmada(s) (hospedadas, canceladas...)", "grupo": "de grupo",
                "check_in_nao_venceu": "com check-in de hoje em diante"}
INTERVALO_COLETAS_MIN = 15
NAO_CONCLUIDA = "NO SHOW: coleta não concluída"
FORA_DA_LISTA = "não veio mais na lista do HITS"
# A tela mostra as pendentes de qualquer data e as já resolvidas destes últimos dias.
DIAS_NA_TELA = 60


def _br(iso: str | None) -> str:
    return f"{iso[8:10]}/{iso[5:7]}" if iso else "—"


# ------------------------------------------------------------------ coleta
def iniciar_coleta(usuario: str, dias: int | None = None, hoteis: list[str] | None = None,
                   periodo: tuple[str, str] | None = None) -> int:
    inicio, fim = periodo or regras.periodo(dias)
    rede = credito.hoteis_da_rede()
    if hoteis is None:
        _respeitar_intervalo(rede)
    alvo = rede if hoteis is None else [h for h in rede if h in set(hoteis)]
    if not alvo:
        raise ValueError("Nenhum hotel da rede para coletar.")
    robo.ROBOS["noshow"].disparar("noshow", usuario, len(alvo), executar_coleta, usuario, alvo, inicio, fim)
    return len(alvo)


def _respeitar_intervalo(rede: list[str], agora: datetime | None = None) -> None:
    """A rede inteira no máximo a cada 15 min (o mínimo de requisições ao HITS)."""
    with connect() as conn:
        linha = conn.execute("SELECT iniciada_em FROM noshow_coletas WHERE hoteis_json = ? "
                             "AND (resumo IS NULL OR resumo NOT LIKE ?) ORDER BY id DESC LIMIT 1",
                             (json.dumps(rede, ensure_ascii=False), NAO_CONCLUIDA + "%")).fetchone()
    if not linha:
        return
    liberada = datetime.fromisoformat(linha["iniciada_em"]) + timedelta(minutes=INTERVALO_COLETAS_MIN)
    if (agora or datetime.now()) < liberada:
        raise ValueError(f"A rede foi coletada há menos de {INTERVALO_COLETAS_MIN} min. Para não sobrecarregar "
                         f"o HITS, a próxima coleta pode sair a partir das {liberada:%H:%M}.")


def refazer_falhas(usuario: str) -> int:
    ultima = ultima_coleta()
    if not ultima or not ultima["falhas"]:
        raise ValueError("A última coleta não deixou nenhum hotel de fora.")
    return iniciar_coleta(usuario, hoteis=list(ultima["falhas"]), periodo=(ultima["inicio"], ultima["fim"]))


def executar_coleta(usuario: str, hoteis: list[str], inicio: str, fim: str) -> str:
    with robo._no_robo("noshow"):
        return _coletar(usuario, hoteis, inicio, fim)


def _empresas_conhecidas(hoteis: list[str]) -> dict[tuple, str]:
    """Empresa já lida de cada reserva: pelo NO SHOW ou pelo Crédito (não lê de novo)."""
    marcas = ",".join("?" * len(hoteis))
    with connect() as conn:
        conhecidas = {(l["hotel"], l["voucher"]): l["empresa"] or "" for l in conn.execute(
            f"SELECT hotel, voucher, empresa FROM credito_detalhes WHERE hotel IN ({marcas})", hoteis)}
        conhecidas.update({(l["hotel"], l["voucher"]): l["empresa"] for l in conn.execute(
            f"SELECT hotel, voucher, empresa FROM credito_reservas WHERE hotel IN ({marcas}) "
            "AND COALESCE(empresa, '') <> ''", hoteis)})
        conhecidas.update({(l["hotel"], l["voucher"]): l["empresa"] or "" for l in conn.execute(
            f"SELECT hotel, voucher, empresa FROM noshow_reservas WHERE hotel IN ({marcas})", hoteis)})
    return conhecidas


def _coletar(usuario: str, hoteis: list[str], inicio: str, fim: str) -> str:
    with connect() as conn:
        coleta_id = conn.execute(
            "INSERT INTO noshow_coletas(iniciada_em, inicio, fim, usuario, hoteis_json) VALUES (?, ?, ?, ?, ?)",
            (now(), inicio, fim, usuario, json.dumps(hoteis, ensure_ascii=False))).lastrowid
    requisicoes = 0
    try:
        with robo._vez_no_hits():
            robo._mensagem(f"Entrando no HITS (conta da rede): check-in de {_br(inicio)} a {_br(fim)}…")
            api = credito._entrar_no_hits()
            try:
                resultado = coletar(api, hoteis, inicio, fim, conhecidas=_empresas_conhecidas(hoteis),
                                    parar=robo._parada_pedida, aviso=robo._mensagem,
                                    progresso=lambda feitos: robo._atualizar(feitos=feitos))
            finally:
                requisicoes = getattr(api, "requisicoes", 0)
                api.__exit__(None, None, None)
    except Exception as erro:  # noqa: BLE001 — login caiu: a rede toda fica de fora
        resumo = f"{NAO_CONCLUIDA} — {erro}"
        _concluir(coleta_id, {h: str(erro) or erro.__class__.__name__ for h in hoteis}, resumo)
        registrar_log("ocorrencia", resumo, usuario=usuario)
        raise
    novas, sairam = _guardar(resultado, inicio, fim)
    resumo = (f"NO SHOW: {len(resultado.candidatas)} reserva(s) com check-in vencido ainda confirmada(s) em "
              f"{len(resultado.hoteis_ok)} hotel(is), check-in de {_br(inicio)} a {_br(fim)}; {novas} nova(s)")
    resumo += f", {sairam} saíram da lista do HITS sem marcação." if sairam else "."
    fora = ", ".join(f"{n} {ROTULOS_FORA.get(m, m)}" for m, n in resultado.fora.items() if n)
    if fora:
        resumo += f" Fora: {fora}."
    if resultado.hoteis_falha:
        resumo += (f" Ficaram de fora {len(resultado.hoteis_falha)} hotel(is): "
                   f"{', '.join(resultado.hoteis_falha)}.")
    if resultado.interrompida:
        resumo += " Parada a pedido antes do fim."
    if requisicoes:
        resumo += f" {requisicoes} requisição(ões) ao HITS ({resultado.detalhes_lidos} para ler a empresa)."
    _concluir(coleta_id, resultado.hoteis_falha, resumo)
    registrar_log("noshow", resumo, usuario=usuario)
    if resultado.hoteis_falha:
        robo._mensagem(f"{len(resultado.hoteis_falha)} hotel(is) ficaram de fora: "
                       f"{', '.join(resultado.hoteis_falha)}.", "aviso")
    return resumo


def _guardar(resultado, inicio: str, fim: str) -> tuple[int, int]:
    """Grava as candidatas (a marca de quem já registrou fica) e anota as que
    deixaram de estar Confirmadas no HITS. Devolve (novas, saíram sem marca)."""
    agora = now()
    novas = sairam = 0
    with connect() as conn:
        for hotel in resultado.hoteis_ok:
            achadas = {r["voucher"]: r for r in resultado.candidatas if r["hotel"] == hotel}
            existentes = {l["voucher"]: l for l in conn.execute(
                "SELECT voucher, situacao, saiu_em FROM noshow_reservas WHERE hotel=? AND check_in BETWEEN ? AND ?",
                (hotel, inicio, fim))}
            for voucher, r in achadas.items():
                if voucher not in existentes:
                    novas += 1
                conn.execute("""
                    INSERT INTO noshow_reservas(hotel, voucher, localizador, hospede, empresa, canal, check_in,
                        check_out, valor, recepcao, identificada_em, visto_em, quartos, quartos_noshow, outros_quartos)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(hotel, voucher) DO UPDATE SET localizador=excluded.localizador,
                        hospede=excluded.hospede, empresa=excluded.empresa, canal=excluded.canal,
                        check_in=excluded.check_in, check_out=excluded.check_out, valor=excluded.valor,
                        recepcao=excluded.recepcao, visto_em=excluded.visto_em, saiu_em=NULL, status_hits=NULL,
                        quartos=excluded.quartos, quartos_noshow=excluded.quartos_noshow,
                        outros_quartos=excluded.outros_quartos""",
                    (hotel, voucher, r["localizador"], r["hospede"], r["empresa"], r["canal"], r["check_in"],
                     r["check_out"], r["valor"], int(r["recepcao"]), agora, agora, r.get("quartos"),
                     r.get("quartos_noshow"), r.get("outros_quartos")))
            status = resultado.status.get(hotel, {})
            for voucher, linha in existentes.items():
                if voucher in achadas or linha["saiu_em"]:
                    continue
                if linha["situacao"] == "pendente":
                    sairam += 1
                conn.execute("UPDATE noshow_reservas SET saiu_em=?, status_hits=? WHERE hotel=? AND voucher=?",
                             (agora, status.get(voucher) or FORA_DA_LISTA, hotel, voucher))
    return novas, sairam


def _concluir(coleta_id: int, falhas: dict, resumo: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE noshow_coletas SET concluida_em=?, falhas_json=?, resumo=? WHERE id=?",
                     (now(), json.dumps(falhas, ensure_ascii=False), resumo, coleta_id))


def ultima_coleta() -> dict | None:
    with connect() as conn:
        linha = conn.execute("SELECT * FROM noshow_coletas WHERE concluida_em IS NOT NULL "
                             "ORDER BY id DESC LIMIT 1").fetchone()
    if not linha:
        return None
    dados = dict(linha)
    dados["falhas"] = json.loads(dados.pop("falhas_json") or "{}")
    dados["hoteis"] = json.loads(dados.pop("hoteis_json") or "[]")
    return dados


# ------------------------------------------------------------------ lista
def _publica(linha) -> dict:
    r = dict(linha)
    r["recepcao"] = bool(r["recepcao"])
    r["agencia"] = regras.agencia(r["empresa"], r["canal"])
    # Só parte dos quartos ficou para NO SHOW (os outros cancelados, hospedados...).
    r["removida"] = bool(r.get("removida_em"))
    r["parcial"] = bool(r.get("quartos") and r.get("quartos_noshow") and r["quartos_noshow"] < r["quartos"])
    return r


def listar(hoje: date | None = None) -> list[dict]:
    """As pendentes e as aguardando de qualquer data; as resolvidas e as
    removidas dos últimos 60 dias (as removidas só na lista "Removidas")."""
    desde = ((hoje or date.today()) - timedelta(days=DIAS_NA_TELA)).isoformat()
    with connect() as conn:
        return [_publica(l) for l in conn.execute(
            "SELECT * FROM noshow_reservas WHERE (removida_em IS NULL AND situacao IN ('pendente', 'aguardando')) "
            "OR check_in >= ? OR removida_em >= ? ORDER BY check_in DESC, hotel, hospede", (desde, desde))]


def marcar(usuario: str, hotel: str, voucher: str, situacao: str, observacao: str | None = None) -> dict:
    """Registra o que aconteceu com a reserva; situacao 'pendente' desfaz."""
    if situacao not in regras.SITUACOES:
        raise ValueError("Situação desconhecida.")
    observacao = " ".join(str(observacao or "").split())[:300] or None
    with connect() as conn:
        linha = conn.execute("SELECT * FROM noshow_reservas WHERE hotel=? AND voucher=?", (hotel, voucher)).fetchone()
        if linha is None:
            raise LookupError("Essa reserva não está na lista do NO SHOW.")
        if linha["removida_em"]:
            raise ValueError("Essa reserva foi removida da lista: restaure antes de marcar.")
        if situacao == "pendente":
            conn.execute("UPDATE noshow_reservas SET situacao='pendente', observacao=NULL, marcada_por=NULL, "
                         "marcada_em=NULL WHERE hotel=? AND voucher=?", (hotel, voucher))
        else:
            conn.execute("UPDATE noshow_reservas SET situacao=?, observacao=?, marcada_por=?, marcada_em=? "
                         "WHERE hotel=? AND voucher=?", (situacao, observacao, usuario, now(), hotel, voucher))
        nova = conn.execute("SELECT * FROM noshow_reservas WHERE hotel=? AND voucher=?", (hotel, voucher)).fetchone()
    texto = (f"NO SHOW: marcação desfeita (era \"{regras.ROTULOS[linha['situacao']]}\")." if situacao == "pendente"
             else f"NO SHOW: \"{regras.ROTULOS[situacao]}\"" + (f" — {observacao}" if observacao else "") + ".")
    registrar_log("noshow", texto, voucher=voucher, hotel=hotel, usuario=usuario)
    return _publica(nova)


# Pedido de 2026-12-29: lixeira na lista. A reserva não é apagada: fica com
# removida_em (some da tela e dos relatórios, a coleta não traz de volta) e o
# Log guarda quem removeu, com o botão "Restaurar".
REMOVIDA_LOG = "NO SHOW: reserva removida da lista"


def remover(usuario: str, hotel: str, voucher: str, motivo: str | None = None) -> None:
    motivo = " ".join(str(motivo or "").split())[:300] or None
    with connect() as conn:
        linha = conn.execute("SELECT * FROM noshow_reservas WHERE hotel=? AND voucher=?", (hotel, voucher)).fetchone()
        if linha is None:
            raise LookupError("Essa reserva não está na lista do NO SHOW.")
        if linha["removida_em"]:
            raise ValueError("Essa reserva já foi removida.")
        conn.execute("UPDATE noshow_reservas SET removida_em=?, removida_por=?, motivo_remocao=? "
                     "WHERE hotel=? AND voucher=?", (now(), usuario, motivo, hotel, voucher))
    situacao = regras.ROTULOS[linha["situacao"]]
    registrar_log("noshow", f"{REMOVIDA_LOG} (hóspede {linha['hospede'] or '—'}, check-in {_br(linha['check_in'])}, "
                            f"estava \"{situacao}\")" + (f" — motivo: {motivo}" if motivo else "") + ".",
                  voucher=voucher, hotel=hotel, usuario=usuario)


def restaurar(usuario: str, hotel: str, voucher: str) -> None:
    """Desfaz a remoção: a reserva volta para a lista com a marcação que tinha."""
    with connect() as conn:
        linha = conn.execute("SELECT * FROM noshow_reservas WHERE hotel=? AND voucher=?", (hotel, voucher)).fetchone()
        if linha is None:
            raise LookupError("Essa reserva não está mais guardada no NO SHOW.")
        if not linha["removida_em"]:
            raise ValueError("Essa reserva já está na lista.")
        conn.execute("UPDATE noshow_reservas SET removida_em=NULL, removida_por=NULL, motivo_remocao=NULL "
                     "WHERE hotel=? AND voucher=?", (hotel, voucher))
    registrar_log("noshow", f"NO SHOW: reserva restaurada na lista (tinha sido removida por "
                            f"{linha['removida_por'] or '—'} em {datetime.fromisoformat(linha['removida_em']):%d/%m %H:%M}).",
                  voucher=voucher, hotel=hotel, usuario=usuario)


def removidas() -> set[tuple[str, str]]:
    with connect() as conn:
        return {(l["hotel"], l["voucher"]) for l in conn.execute(
            "SELECT hotel, voucher FROM noshow_reservas WHERE removida_em IS NOT NULL")}


# --------------------------------------------------------------- relatórios
def periodo_relatorio(de: str | None, ate: str | None, hoje: date | None = None) -> tuple[str, str]:
    """Padrão: do dia 1 do mês até ontem (no dia 1, o mês anterior inteiro)."""
    ontem = (hoje or date.today()) - timedelta(days=1)
    try:
        inicio = date.fromisoformat(de) if de else ontem.replace(day=1)
        fim = date.fromisoformat(ate) if ate else ontem
    except ValueError as erro:
        raise ValueError("Data inválida.") from erro
    if fim < inicio:
        raise ValueError("A data final vem antes da inicial.")
    return inicio.isoformat(), fim.isoformat()


def _vazio(nome: str) -> dict:
    return {"nome": nome, "total": 0, "cobrada": 0, "cancelada": 0, "aguardando": 0, "pendente": 0,
            "valor": 0.0, "valor_cobrado": 0.0}


def _somar(grupo: dict, r: dict) -> None:
    grupo["total"] += 1
    grupo[r["situacao"]] += 1
    grupo["valor"] = round(grupo["valor"] + float(r["valor"] or 0), 2)
    if r["situacao"] == "cobrada":
        grupo["valor_cobrado"] = round(grupo["valor_cobrado"] + float(r["valor"] or 0), 2)


def _ranking(linhas: list[dict], chave) -> list[dict]:
    grupos: dict[str, dict] = {}
    for r in linhas:
        nome = chave(r)
        _somar(grupos.setdefault(nome, _vazio(nome)), r)
    return sorted(grupos.values(), key=lambda g: (-g["total"], -g["valor"], g["nome"]))


def relatorio(inicio: str, fim: str) -> dict:
    """Números do período de check-in. Conta como NO SHOW a reserva marcada ou
    que continua Confirmada no HITS; a que saiu da lista sem ninguém marcar
    (deram entrada, cancelaram no HITS) fica de fora e só aparece no total à parte."""
    with connect() as conn:
        todas = [_publica(l) for l in conn.execute(
            "SELECT * FROM noshow_reservas WHERE check_in BETWEEN ? AND ? AND removida_em IS NULL "
            "ORDER BY check_in, hotel, hospede",
            (inicio, fim))]
    linhas = [r for r in todas if r["situacao"] != "pendente" or not r["saiu_em"]]
    totais = _vazio("Total")
    for r in linhas:
        _somar(totais, r)
    da_recepcao = [r for r in linhas if r["recepcao"]]
    totais["recepcao"] = len(da_recepcao)
    totais["recepcao_pct"] = round(len(da_recepcao) / len(linhas), 4) if linhas else 0.0
    totais["sairam_sem_marca"] = len(todas) - len(linhas)
    totais["parciais"] = sum(1 for r in linhas if r["parcial"])
    return {"inicio": inicio, "fim": fim, "totais": totais,
            "por_agencia": _ranking([r for r in linhas if not r["recepcao"]], lambda r: r["agencia"]),
            "por_recepcao": _ranking(da_recepcao, lambda r: r["hotel"]),
            "por_hotel": _ranking(linhas, lambda r: r["hotel"]),
            "reservas": linhas}


DIAS_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")
ORIGENS = ("Agências e canais", "Recepção")


def graficos(dados: dict) -> dict:
    """Os números dos gráficos (tela e aba Gráficos do Excel)."""
    linhas, t = dados["reservas"], dados["totais"]
    inicio, fim = date.fromisoformat(dados["inicio"]), date.fromisoformat(dados["fim"])
    por_dia = {(inicio + timedelta(days=i)).isoformat(): [0, 0] for i in range((fim - inicio).days + 1)}
    semana = [[0, 0] for _ in DIAS_SEMANA]
    for r in linhas:
        lado = 1 if r["recepcao"] else 0
        if r["check_in"] in por_dia:
            por_dia[r["check_in"]][lado] += 1
        semana[date.fromisoformat(r["check_in"]).weekday()][lado] += 1
    hoteis = {}
    for r in linhas:
        h = hoteis.setdefault(r["hotel"], [0, 0])
        h[1 if r["recepcao"] else 0] += 1
    valor = {s: round(sum(float(r["valor"] or 0) for r in linhas if r["situacao"] == s), 2) for s in regras.SITUACOES}
    return {
        "indicadores": {"total": t["total"], "taxa_cobrada": round(t["cobrada"] / t["total"], 4) if t["total"] else None,
                        "valor": t["valor"], "valor_cobrado": t["valor_cobrado"], "recepcao": t["recepcao"],
                        "recepcao_pct": t["recepcao_pct"], "agencias": len(dados["por_agencia"]),
                        "parciais": t.get("parciais", 0)},
        "situacoes": [{"situacao": s, "rotulo": regras.ROTULOS[s], "reservas": t[s]} for s in
                      ("cobrada", "cancelada", "aguardando", "pendente")],
        "valor_por_situacao": [{"situacao": s, "rotulo": regras.ROTULOS[s], "valor": valor[s]} for s in
                               ("cobrada", "cancelada", "aguardando", "pendente")],
        "por_dia": [{"dia": d, "agencias": v[0], "recepcao": v[1]} for d, v in por_dia.items()],
        "dia_semana": [{"dia": n, "agencias": v[0], "recepcao": v[1]} for n, v in zip(DIAS_SEMANA, semana)],
        "por_hotel": sorted(({"hotel": h, "agencias": v[0], "recepcao": v[1], "total": v[0] + v[1]}
                             for h, v in hoteis.items()), key=lambda x: (-x["total"], x["hotel"])),
        "agencias": [{"nome": g["nome"], "total": g["total"], "cobrada": g["cobrada"]}
                     for g in dados["por_agencia"][:10]],
        "recepcoes": [{"nome": g["nome"], "total": g["total"], "cobrada": g["cobrada"]}
                      for g in dados["por_recepcao"][:10]],
    }


def nome_planilha(inicio: str, fim: str) -> str:
    return f"no-show-{inicio}-a-{fim}.xlsx"


def planilha(dados: dict) -> bytes:
    """Excel do relatório: Resumo, Agências, Recepções, Por hotel e Reservas."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    negrito, fundo = Font(bold=True), PatternFill("solid", fgColor="DDE7F0")
    moeda, pct = '"R$" #,##0.00', "0.0%"
    inicio, fim = date.fromisoformat(dados["inicio"]), date.fromisoformat(dados["fim"])
    periodo = f"check-in de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"

    def tabela(ws, linha: int, cabecalhos, larguras) -> None:
        for col, texto in enumerate(cabecalhos, 1):
            c = ws.cell(linha, col, texto)
            c.font, c.fill = negrito, fundo
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(col)].width = larguras[col - 1]

    def ranking(ws, titulo: str, rotulo: str, grupos: list[dict]) -> None:
        ws["A1"], ws["A1"].font = f"{titulo} — {periodo}", Font(bold=True, size=13)
        tabela(ws, 3, (rotulo, "NO SHOW", "Cobradas", "Canceladas", "Aguardando retorno", "Pendentes",
                       "Valor das reservas", "Valor cobrado"), (36, 11, 11, 12, 13, 11, 17, 15))
        for i, g in enumerate(grupos, 4):
            for col, chave in enumerate(("nome", "total", "cobrada", "cancelada", "aguardando", "pendente",
                                         "valor", "valor_cobrado"), 1):
                ws.cell(i, col, g[chave])
            ws.cell(i, 7).number_format = ws.cell(i, 8).number_format = moeda
        if not grupos:
            ws.cell(4, 1, "Nenhuma reserva no período.")
        ws.freeze_panes = "A4"

    wb = Workbook()
    resumo = wb.active
    resumo.title = "Resumo"
    t = dados["totais"]
    resumo["A1"], resumo["A1"].font = f"NO SHOW — {periodo}", Font(bold=True, size=13)
    linhas = (("Reservas NO SHOW", t["total"], None), ("Cobradas NO SHOW", t["cobrada"], None),
              ("Canceladas", t["cancelada"], None), ("Aguardando retorno", t["aguardando"], None),
              ("Pendentes (ninguém marcou)", t["pendente"], None), ("Valor das reservas", t["valor"], moeda),
              ("Valor cobrado", t["valor_cobrado"], moeda), ("Reservas da recepção", t["recepcao"], None),
              ("Recepção no total de NO SHOW", t["recepcao_pct"], pct),
              ("Saíram do HITS sem marcação (não contam)", t["sairam_sem_marca"], None))
    for i, (rotulo, valor, formato) in enumerate(linhas, 3):
        resumo.cell(i, 1, rotulo).font = negrito
        c = resumo.cell(i, 2, valor)
        if formato:
            c.number_format = formato
    resumo.column_dimensions["A"].width, resumo.column_dimensions["B"].width = 42, 16
    if dados["por_agencia"]:
        resumo.cell(15, 1, "Agência que mais gerou NO SHOW").font = negrito
        resumo.cell(15, 2, f"{dados['por_agencia'][0]['nome']} ({dados['por_agencia'][0]['total']})")
    if dados["por_recepcao"]:
        resumo.cell(16, 1, "Recepção com mais NO SHOW").font = negrito
        resumo.cell(16, 2, f"{dados['por_recepcao'][0]['nome']} ({dados['por_recepcao'][0]['total']})")

    _aba_graficos(wb, graficos(dados), periodo)
    ranking(wb.create_sheet("Agências"), "Agências que mais geram NO SHOW", "Agência / empresa", dados["por_agencia"])
    ranking(wb.create_sheet("Recepções"), "NO SHOW de reservas da recepção, por hotel", "Hotel",
            dados["por_recepcao"])
    ranking(wb.create_sheet("Por hotel"), "NO SHOW por hotel", "Hotel", dados["por_hotel"])

    ws = wb.create_sheet("Reservas")
    tabela(ws, 1, ("Check-in", "Check-out", "Hotel", "Voucher", "Localizador", "Hóspede", "Agência / empresa",
                   "Canal", "Recepção", "Valor", "Situação", "Observação", "Marcada por", "Marcada em",
                   "Quartos no show"), (12, 12, 30, 11, 16, 30, 30, 18, 10, 13, 20, 34, 18, 17, 30))
    for i, r in enumerate(dados["reservas"], 2):
        valores = (date.fromisoformat(r["check_in"]),
                   date.fromisoformat(r["check_out"]) if r.get("check_out") else None, r["hotel"], r["voucher"],
                   r.get("localizador") or "", r.get("hospede") or "", r["agencia"], r.get("canal") or "",
                   "Sim" if r["recepcao"] else "Não", float(r["valor"] or 0), regras.ROTULOS[r["situacao"]],
                   r.get("observacao") or "", r.get("marcada_por") or "",
                   datetime.fromisoformat(r["marcada_em"]) if r.get("marcada_em") else None,
                   f"{r['quartos_noshow']} de {r['quartos']} (outros: {r.get('outros_quartos') or '—'})"
                   if r["parcial"] else "")
        for col, valor in enumerate(valores, 1):
            ws.cell(i, col, valor)
        ws.cell(i, 1).number_format = ws.cell(i, 2).number_format = "DD/MM/YYYY"
        ws.cell(i, 10).number_format = moeda
        ws.cell(i, 14).number_format = "DD/MM/YYYY HH:MM"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:O{max(len(dados['reservas']) + 1, 2)}"
    saida = BytesIO()
    wb.save(saida)
    return saida.getvalue()


def _aba_graficos(wb, g: dict, periodo: str) -> None:
    """Aba Gráficos do Excel: tabelas com os números e os gráficos ao lado."""
    from openpyxl.chart import BarChart, PieChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.styles import Font, PatternFill

    ws = wb.create_sheet("Gráficos", 1)
    negrito, fundo = Font(bold=True), PatternFill("solid", fgColor="DDE7F0")
    ws["A1"], ws["A1"].font = f"Gráficos do NO SHOW — {periodo}", Font(bold=True, size=13)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 30, 14, 14
    linha = 3
    ancora = 3

    def tabela(titulo: str, cabecalhos, linhas) -> tuple[int, int]:
        nonlocal linha
        ws.cell(linha, 1, titulo).font = negrito
        linha += 1
        for col, texto in enumerate(cabecalhos, 1):
            c = ws.cell(linha, col, texto)
            c.font, c.fill = negrito, fundo
        primeira = linha
        for valores in linhas:
            linha += 1
            for col, v in enumerate(valores, 1):
                ws.cell(linha, col, v)
        fim = max(linha, primeira + 1)
        if not linhas:
            ws.cell(primeira + 1, 1, "—")
            linha += 1
        linha += 2
        return primeira, fim

    def grafico(chart, titulo: str, altura: float = 7.5) -> None:
        nonlocal ancora
        chart.title, chart.height, chart.width = titulo, altura, 17
        ws.add_chart(chart, f"E{ancora}")
        ancora += int(altura * 2) + 2

    def barras(primeira: int, fim: int, colunas: int, titulo: str, deitado: bool = True, empilhado: bool = False):
        c = BarChart()
        c.type = "bar" if deitado else "col"
        if empilhado:
            c.grouping, c.overlap = "stacked", 100
        c.add_data(Reference(ws, min_col=2, max_col=1 + colunas, min_row=primeira, max_row=fim), titles_from_data=True)
        c.set_categories(Reference(ws, min_col=1, min_row=primeira + 1, max_row=fim))
        c.dataLabels = DataLabelList()
        c.dataLabels.showVal = True
        if deitado:
            c.y_axis.majorGridlines = None
            c.x_axis.scaling.orientation = "maxMin"
        c.legend = c.legend if colunas > 1 else None
        n = fim - primeira
        grafico(c, titulo, max(7.5, 0.55 * n + 2) if deitado else 7.5)

    p, f = tabela("O que aconteceu com as reservas", ("Situação", "Reservas"),
                  [(s["rotulo"], s["reservas"]) for s in g["situacoes"]])
    pizza = PieChart()
    pizza.add_data(Reference(ws, min_col=2, min_row=p, max_row=f), titles_from_data=True)
    pizza.set_categories(Reference(ws, min_col=1, min_row=p + 1, max_row=f))
    pizza.dataLabels = DataLabelList()
    pizza.dataLabels.showPercent = True
    grafico(pizza, "O que aconteceu com as reservas")
    p, f = tabela("Agências que mais geram NO SHOW (10 primeiras)", ("Agência", "NO SHOW", "Cobradas"),
                  [(a["nome"], a["total"], a["cobrada"]) for a in g["agencias"]])
    barras(p, f, 2, "Agências que mais geram NO SHOW")
    p, f = tabela("Recepções que mais fazem NO SHOW", ("Hotel", "NO SHOW", "Cobradas"),
                  [(a["nome"], a["total"], a["cobrada"]) for a in g["recepcoes"]])
    barras(p, f, 2, "Recepções que mais fazem NO SHOW")
    p, f = tabela("Por hotel, pela origem", ("Hotel", *ORIGENS),
                  [(h["hotel"], h["agencias"], h["recepcao"]) for h in g["por_hotel"]])
    barras(p, f, 2, "NO SHOW por hotel", empilhado=True)
    p, f = tabela("Por dia do check-in", ("Dia", *ORIGENS),
                  [(date.fromisoformat(d["dia"]).strftime("%d/%m"), d["agencias"], d["recepcao"]) for d in g["por_dia"]])
    barras(p, f, 2, "NO SHOW por dia do check-in", deitado=False, empilhado=True)
    p, f = tabela("Por dia da semana do check-in", ("Dia", *ORIGENS),
                  [(d["dia"], d["agencias"], d["recepcao"]) for d in g["dia_semana"]])
    barras(p, f, 2, "NO SHOW por dia da semana", deitado=False, empilhado=True)
    p, f = tabela("Valor das reservas, pela situação", ("Situação", "Valor"),
                  [(v["rotulo"], v["valor"]) for v in g["valor_por_situacao"]])
    for i in range(p + 1, f + 1):
        ws.cell(i, 2).number_format = '"R$" #,##0.00'
    barras(p, f, 1, "Valor das reservas, pela situação")
