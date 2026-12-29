"""Relatórios do Crédito (pedidos de 2026-12-15).

Extrator de qualquer período (planilha_periodo) e, todo dia 10, o do mês
anterior, guardado em data/relatorios/credito. Conta de duas formas:
- pelo check-in: das reservas que o Crédito identificou sem crédito ou com
  crédito parcial, quantas foram cobradas pela equipe ("Já cobrei") ou
  apareceram pagas no HITS antes do check-in, quantas ficaram com cartão
  inválido e quantas não foram cobradas;
- pelo dia da cobrança: cada "Já cobrei"/"Cartão inválido" conta no dia em que
  foi feito, seja qual for o check-in; por membro da equipe; e as cobranças da
  recepção, lançadas na tela (credito_recepcao), que já saem na aba Recepção,
  onde também dá para digitar à mão.

- acompanhar(): chamado a cada coleta; guarda em `credito_acompanhamento`
  cada reserva identificada, quando foi vista paga e quando saiu da lista
  (cancelada, faturada, mudou de canal...). Não faz requisição nenhuma ao HITS.
- A planilha tem fórmulas: Resumo, Por check-in, Por dia da cobrança, Equipe e
  Por hotel contam as abas de dados (Reservas, Cobranças, Recepção). Digitar
  ou corrigir linhas nelas refaz os totais, percentuais e gráficos.
"""
from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date, datetime
from html import escape
from io import BytesIO
from pathlib import Path

from automacao_credito import regras

from . import banco
from .banco import connect, now, registrar_log

log = logging.getLogger(__name__)

DIA_ENTREGA = 10

COBRADA = "Cobrada"
PAGA = "Paga no HITS"
TARDE = "Cobrada após o check-in"
INVALIDO = "Cartão inválido"
NAO_COBRADA = "Não cobrada"
SAIU = "Saiu da lista"
RESULTADOS = (COBRADA, PAGA, TARDE, INVALIDO, NAO_COBRADA, SAIU)
# Chave nos totais (JSON da tela) de cada resultado.
CHAVES = {COBRADA: "cobradas", PAGA: "pagas", TARDE: "cobradas_tarde", INVALIDO: "invalidas",
          NAO_COBRADA: "nao_cobradas", SAIU: "sairam"}


# ------------------------------------------------------------ acompanhamento
def acompanhar(conn, hoteis_ok, reservas: list[dict], inicio: str, fim: str, agora: str) -> None:
    """Atualiza o acompanhamento com o resultado de uma coleta (mesma transação)."""
    vistas: dict[str, set[str]] = {hotel: set() for hotel in hoteis_ok}
    for r in reservas:
        if r["hotel"] not in vistas:
            continue
        vistas[r["hotel"]].add(r["voucher"])
        if r["situacao"] in regras.A_COBRAR:
            conn.execute("""
                INSERT INTO credito_acompanhamento(hotel, voucher, localizador, hospede, empresa, canal,
                    check_in, valor, identificada_em, situacao_inicial, situacao, atualizado_em)
                VALUES (:hotel, :voucher, :localizador, :hospede, :empresa, :canal,
                    :check_in, :valor, :agora, :situacao, :situacao, :agora)
                ON CONFLICT(hotel, voucher) DO UPDATE SET
                    localizador=excluded.localizador, hospede=excluded.hospede, empresa=excluded.empresa,
                    canal=excluded.canal, check_in=excluded.check_in, valor=excluded.valor,
                    situacao=excluded.situacao, fora_em=NULL, atualizado_em=excluded.atualizado_em""",
                {**r, "agora": agora})
        elif r["situacao"] == "paga":
            # Só conta como "paga" a que o Crédito já tinha visto sem pagamento.
            conn.execute("""
                UPDATE credito_acompanhamento SET situacao='paga', paga_em=COALESCE(paga_em, ?),
                    fora_em=NULL, check_in=?, valor=?, atualizado_em=?
                WHERE hotel=? AND voucher=?""",
                (agora, r["check_in"], r["valor"], agora, r["hotel"], r["voucher"]))
    # Estava no período coletado e não veio mais: saiu da lista.
    for hotel, vouchers in vistas.items():
        for linha in conn.execute(
                "SELECT voucher FROM credito_acompanhamento WHERE hotel=? AND check_in BETWEEN ? AND ? "
                "AND fora_em IS NULL", (hotel, inicio, fim)).fetchall():
            if linha["voucher"] not in vouchers:
                conn.execute("UPDATE credito_acompanhamento SET fora_em=?, atualizado_em=? "
                             "WHERE hotel=? AND voucher=?", (agora, agora, hotel, linha["voucher"]))


# ------------------------------------------------------------------- contas
def periodo_do_mes(mes: str) -> tuple[date, date]:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes or ""):
        raise ValueError("Mês inválido (use AAAA-MM).")
    ano, numero = int(mes[:4]), int(mes[5:])
    return date(ano, numero, 1), date(ano, numero, calendar.monthrange(ano, numero)[1])


def mes_anterior(hoje: date) -> str:
    ano, numero = (hoje.year - 1, 12) if hoje.month == 1 else (hoje.year, hoje.month - 1)
    return f"{ano:04d}-{numero:02d}"


def resultado(reserva: dict, cobrada: dict | None, invalida: dict | None) -> str:
    """O que aconteceu com a reserva até o check-in."""
    check_in = reserva.get("check_in") or ""
    if cobrada:
        return COBRADA if cobrada["marcada_em"][:10] <= check_in else TARDE
    if reserva.get("paga_em") and reserva["paga_em"][:10] <= check_in:
        return PAGA
    if reserva.get("fora_em"):
        return SAIU
    if invalida:
        return INVALIDO
    return NAO_COBRADA


def _totais(linhas: list[dict]) -> dict:
    t = {chave: sum(1 for l in linhas if l["resultado"] == r) for r, chave in CHAVES.items()}
    t["identificadas"] = len(linhas) - t["sairam"]
    t["antes_do_check_in"] = t["cobradas"] + t["pagas"]
    t["taxa"] = round(t["antes_do_check_in"] / t["identificadas"], 4) if t["identificadas"] else None
    return t


MAX_DIAS = 366
TIPO_COBRADA = "Cobrada"           # marca "Já cobrei" (aba Cobranças)
TIPO_INVALIDO = INVALIDO           # marca "Cartão inválido"
TIPO_RECEPCAO = "Cobrada pela recepção"   # "Cobrado pela recepção" na tela
TIPOS_MARCA = {"cobrado": TIPO_COBRADA, "cartao_invalido": TIPO_INVALIDO}
ANTES = "Antes do check-in"
DEPOIS = "Depois do check-in"
PARCIAL = "PARCIAL"


def periodo(de: str, ate: str) -> tuple[date, date]:
    """'AAAA-MM-DD', 'AAAA-MM-DD' -> (início, fim), no máximo MAX_DIAS dias."""
    try:
        inicio, fim = date.fromisoformat(str(de)), date.fromisoformat(str(ate))
    except ValueError as erro:
        raise ValueError("Data inválida (use AAAA-MM-DD).") from erro
    if fim < inicio:
        raise ValueError("A data final é antes da inicial.")
    if (fim - inicio).days + 1 > MAX_DIAS:
        raise ValueError(f"Período longo demais (no máximo {MAX_DIAS} dias).")
    return inicio, fim


def _dias(inicio: date, fim: date) -> list[str]:
    return [date.fromordinal(n).isoformat() for n in range(inicio.toordinal(), fim.toordinal() + 1)]


def observacao_credito(situacao: str | None) -> str:
    """PARCIAL quando o HITS mostra só parte do crédito (pela última coleta que viu a reserva)."""
    return PARCIAL if situacao == "parcial" else ""


def _momento(dia: str, check_in: str | None) -> str:
    if not check_in:
        return ""
    return ANTES if dia <= check_in else DEPOIS


def _totais_cobranca(linhas: list[dict]) -> dict:
    cobradas = [l for l in linhas if l["tipo"] == TIPO_COBRADA]
    return {"cobradas": len(cobradas),
            "antes": sum(1 for l in cobradas if l["momento"] == ANTES),
            "depois": sum(1 for l in cobradas if l["momento"] == DEPOIS),
            "invalidas": sum(1 for l in linhas if l["tipo"] == TIPO_INVALIDO),
            "recepcao": sum(1 for l in linhas if l["tipo"] == TIPO_RECEPCAO),
            "valor": round(sum(float(l["valor"] or 0) for l in cobradas), 2)}


def dados_periodo(inicio: date, fim: date) -> dict:
    """Tudo do período, pelas duas datas:
    - pelo check-in (`reservas`, `dias`, `hoteis`, `totais`): as reservas que o
      Crédito identificou com check-in no período e o que aconteceu com cada uma;
    - pelo dia da cobrança (`cobrancas`, `por_cobranca`, `equipe`,
      `totais_cobranca`): as marcas "Já cobrei" e "Cartão inválido" feitas no
      período, seja qual for o check-in (no dia 15 cobrei reservas do dia 31:
      contam como cobradas no dia 15); e as cobranças da recepção lançadas na
      tela (`recepcao`, `totais_recepcao`)."""
    de, ate = inicio.isoformat(), fim.isoformat()
    with connect() as conn:
        reservas = [dict(l) for l in conn.execute(
            "SELECT * FROM credito_acompanhamento WHERE check_in BETWEEN ? AND ? "
            "ORDER BY check_in, hotel, hospede", (de, ate))]
        marcas: dict[tuple, dict] = {}
        for l in conn.execute("SELECT * FROM credito_marcas WHERE ativa=1 ORDER BY id"):
            marcas[(l["hotel"], l["voucher"], l["tipo"])] = dict(l)
        feitas = [dict(l) for l in conn.execute(
            "SELECT m.*, a.localizador AS localizador, a.canal AS canal, a.situacao AS situacao_atual FROM credito_marcas m "
            "LEFT JOIN credito_acompanhamento a ON a.hotel=m.hotel AND a.voucher=m.voucher "
            "WHERE m.ativa=1 AND substr(m.marcada_em, 1, 10) BETWEEN ? AND ? ORDER BY m.marcada_em, m.id",
            (de, ate))]
    linhas = []
    for r in reservas:
        if not regras.considerada(r["canal"], r["empresa"]):
            continue
        cobrada = marcas.get((r["hotel"], r["voucher"], "cobrado"))
        invalida = marcas.get((r["hotel"], r["voucher"], "cartao_invalido"))
        marca = cobrada or invalida
        linhas.append({**r, "resultado": resultado(r, cobrada, invalida),
                       "marcado_por": _quem_marcou(marca),
                       "marcado_em": marca["marcada_em"] if marca else None,
                       "observacao": observacao_credito(r["situacao"])})
    dias = _dias(inicio, fim)
    hoteis = sorted({l["hotel"] for l in linhas})
    rec = recepcao(inicio, fim)
    # Todas as cobranças feitas no período (a marca guarda o retrato da reserva).
    cobrancas = []
    for m in feitas:
        dia = m["marcada_em"][:10]
        tipo = TIPO_RECEPCAO if m["tipo"] == "cobrado" and m.get("recepcao") else TIPOS_MARCA.get(m["tipo"], m["tipo"])
        cobrancas.append({"dia": dia, "hora": m["marcada_em"][11:16], "tipo": tipo,
                          "usuario": m["usuario"], "hotel": m["hotel"], "voucher": m["voucher"],
                          "localizador": m.get("localizador") or "", "hospede": m.get("hospede") or "",
                          "empresa": m.get("empresa") or "", "check_in": m.get("check_in"),
                          "valor": m.get("valor"), "momento": _momento(dia, m.get("check_in")),
                          "observacao": observacao_credito(m.get("situacao_atual") or m.get("situacao"))})
    equipe = []
    for usuario in sorted({c["usuario"] for c in cobrancas if c["tipo"] != TIPO_RECEPCAO}):
        equipe.append({"usuario": usuario, **_totais_cobranca([c for c in cobrancas if c["usuario"] == usuario])})
    equipe.sort(key=lambda e: (-e["cobradas"], -e["invalidas"], e["usuario"]))
    return {"inicio": de, "fim": ate, "reservas": linhas,
            "dias": [{"dia": d, **_totais([l for l in linhas if l["check_in"] == d])} for d in dias],
            "hoteis": [{"hotel": h, **_totais([l for l in linhas if l["hotel"] == h])} for h in hoteis],
            "totais": _totais(linhas),
            "cobrancas": cobrancas,
            "por_cobranca": [_dia_da_cobranca(d, cobrancas, rec) for d in dias],
            "equipe": equipe,
            "totais_cobranca": _totais_cobranca(cobrancas),
            "recepcao": rec,
            "totais_recepcao": _totais_recepcao(rec, cobrancas)}


# --------------------------------------------- cobranças da recepção (tela)
MAX_RECEPCAO = 1000   # reservas num só lançamento


def recepcao(inicio: date, fim: date) -> list[dict]:
    """Lançamentos da recepção com dia da cobrança no período."""
    with connect() as conn:
        return [dict(l) for l in conn.execute(
            "SELECT id, dia, hotel, quantidade, valor, observacao, usuario, lancada_em FROM credito_recepcao "
            "WHERE dia BETWEEN ? AND ? ORDER BY dia, hotel, id", (inicio.isoformat(), fim.isoformat()))]


def lancar_recepcao(dia: str, hotel: str | None, quantidade: int, valor: float | None,
                    observacao: str | None, usuario: str) -> dict:
    """Guarda quantas reservas a recepção cobrou num dia (e hotel, se informado)."""
    try:
        quando = date.fromisoformat(str(dia))
    except ValueError as erro:
        raise ValueError("Dia inválido (use AAAA-MM-DD).") from erro
    if quando > date.today():
        raise ValueError("O dia da cobrança não pode ser no futuro.")
    if not isinstance(quantidade, int) or quantidade < 1 or quantidade > MAX_RECEPCAO:
        raise ValueError(f"Informe quantas reservas a recepção cobrou (de 1 a {MAX_RECEPCAO}).")
    if valor is not None and valor < 0:
        raise ValueError("O valor não pode ser negativo.")
    hotel = (hotel or "").strip() or None
    observacao = (observacao or "").strip()[:300] or None
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO credito_recepcao(dia, hotel, quantidade, valor, observacao, usuario, lancada_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (quando.isoformat(), hotel, quantidade, round(valor, 2) if valor is not None else None,
             observacao, usuario, now()))
        novo = dict(conn.execute("SELECT * FROM credito_recepcao WHERE id=?", (cur.lastrowid,)).fetchone())
    registrar_log("credito", f"Cobranças da recepção lançadas: {quantidade} reserva(s) em {quando:%d/%m/%Y}"
                             f"{' — ' + hotel if hotel else ''}.", hotel=hotel, usuario=usuario)
    return novo


def apagar_recepcao(id_: int, usuario: str) -> None:
    with connect() as conn:
        linha = conn.execute("SELECT * FROM credito_recepcao WHERE id=?", (id_,)).fetchone()
        if not linha:
            raise ValueError("Lançamento não encontrado (já foi apagado?).")
        conn.execute("DELETE FROM credito_recepcao WHERE id=?", (id_,))
    registrar_log("credito", f"Lançamento da recepção apagado: {linha['quantidade']} reserva(s) em "
                             f"{date.fromisoformat(linha['dia']):%d/%m/%Y}"
                             f"{' — ' + linha['hotel'] if linha['hotel'] else ''} "
                             f"(lançado por {linha['usuario']}).", hotel=linha["hotel"], usuario=usuario)


def _totais_recepcao(linhas: list[dict], cobrancas: list[dict] = ()) -> dict:
    """Lançadas na tela (quantidade) + reservas marcadas "Cobrado pela recepção"."""
    marcadas = [c for c in cobrancas if c["tipo"] == TIPO_RECEPCAO]
    return {"reservas": sum(l["quantidade"] for l in linhas) + len(marcadas), "marcadas": len(marcadas),
            "valor": round(sum(float(l["valor"] or 0) for l in [*linhas, *marcadas]), 2)}


def _dia_da_cobranca(dia: str, cobrancas: list[dict], rec: list[dict]) -> dict:
    do_dia = [c for c in cobrancas if c["dia"] == dia]
    return {"dia": dia, **_totais_cobranca(do_dia),
            "recepcao": _totais_recepcao([r for r in rec if r["dia"] == dia], do_dia)["reservas"]}


def _quem_marcou(marca: dict | None) -> str | None:
    if not marca:
        return None
    return f"{marca['usuario']} (recepção)" if marca.get("recepcao") else marca["usuario"]


def dados(mes: str) -> dict:
    """O mês (check-in e cobranças feitas no mês)."""
    return {**dados_periodo(*periodo_do_mes(mes)), "mes": mes}


# ------------------------------------------------------------------ planilha
COLUNAS_CONTA = ("Identificadas", "Cobradas (equipe ou recepção)", PAGA, TARDE, INVALIDO, NAO_COBRADA,
                 "Cobradas ou pagas antes do check-in", "% antes do check-in")
LINHAS_RESERVAS = 2000   # linhas com fórmulas/listas nas abas de dados (preenchimento à mão)
LINHAS_EQUIPE_EM_BRANCO = 8
R, C, P = "Reservas!", "'Cobranças'!", "'Recepção'!"


def planilha(mes: str, conteudo: dict | None = None, hoteis_rede: list[str] | None = None) -> bytes:
    """Excel do mês. Sem `conteudo`, sai em branco (para preencher à mão)."""
    inicio, fim = periodo_do_mes(mes)
    return planilha_periodo(inicio, fim, conteudo, hoteis_rede, f"{inicio:%m/%Y}")


def planilha_periodo(inicio: date, fim: date, conteudo: dict | None = None,
                     hoteis_rede: list[str] | None = None, nome: str | None = None) -> bytes:
    """Relatório completo do período. As abas de conta são fórmulas sobre as
    abas de dados (Reservas, Cobranças, Recepção): digitar ou corrigir ali
    refaz tudo, gráficos inclusive. Sem `conteudo`, sai em branco."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, PieChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    conteudo = conteudo or {}
    reservas, cobrancas = conteudo.get("reservas", []), conteudo.get("cobrancas", [])
    lancamentos = conteudo.get("recepcao", [])
    nome = nome or f"{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"
    titulo = f"Crédito — {nome}"
    dias = _dias(inicio, fim)
    negrito, cabecalho = Font(bold=True), PatternFill("solid", fgColor="DDE7F0")
    manual = PatternFill("solid", fgColor="FFF4D6")
    data_fmt, moeda, pct_fmt = "DD/MM/YYYY", '"R$" #,##0.00', "0.0%"

    def cabecalhos(ws, linha: int, nomes) -> None:
        for col, texto in enumerate(nomes, 1):
            c = ws.cell(linha, col, texto)
            c.font, c.fill = negrito, cabecalho
            c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[linha].height = 32

    def larguras(ws, valores) -> None:
        for col, largura in enumerate(valores, 1):
            ws.column_dimensions[get_column_letter(col)].width = largura

    def titulo_aba(ws, texto: str, nota: str = "") -> None:
        ws["A1"], ws["A1"].font = texto, Font(bold=True, size=13)
        if nota:
            ws["A2"] = nota
            ws["A2"].alignment = Alignment(wrap_text=False)

    def total(ws, linha: int, primeira: int, ultima: int, colunas) -> None:
        ws.cell(linha, 1, "Total").font = negrito
        for col in colunas:
            letra = get_column_letter(col)
            ws.cell(linha, col, f"=SUM({letra}{primeira}:{letra}{ultima})").font = negrito

    def lista(ws, opcoes: str, faixa: str, titulo_erro: str) -> None:
        dv = DataValidation(type="list", formula1=opcoes, allow_blank=True, showErrorMessage=True,
                            errorTitle=titulo_erro, error="Escolha um valor da lista.")
        ws.add_data_validation(dv)
        dv.add(faixa)

    wb = Workbook()
    resumo = wb.active
    resumo.title = "Resumo"
    graficos = wb.create_sheet("Gráficos")
    por_checkin = wb.create_sheet("Por check-in")
    por_cobranca = wb.create_sheet("Por dia da cobrança")
    equipe = wb.create_sheet("Equipe")
    por_hotel = wb.create_sheet("Por hotel")
    aba_res = wb.create_sheet("Reservas")
    aba_cob = wb.create_sheet("Cobranças")
    aba_rec = wb.create_sheet("Recepção")
    listas = wb.create_sheet("Listas")
    listas.sheet_state = "hidden"

    hoteis = list(dict.fromkeys([*(hoteis_rede or []),
                                 *sorted({r["hotel"] for r in reservas} | {c["hotel"] for c in cobrancas})]))
    for i, hotel in enumerate(hoteis, 1):
        listas.cell(i, 1, hotel)
    faixa_hoteis = f"=Listas!$A$1:$A${max(len(hoteis), 1)}"

    # ---- Reservas: as identificadas com check-in no período (base do "Por check-in").
    cabecalhos(aba_res, 1, ("Check-in", "Hotel", "Voucher", "Localizador", "Hóspede", "Empresa", "Canal", "Valor",
                            "Resultado", "Marcado por", "Marcado em", "Identificada em", "Observação"))
    for i, r in enumerate(reservas, 2):
        aba_res.cell(i, 1, date.fromisoformat(r["check_in"]))
        for col, chave in enumerate(("hotel", "voucher", "localizador", "hospede", "empresa", "canal"), 2):
            aba_res.cell(i, col, r.get(chave) or "")
        aba_res.cell(i, 8, float(r["valor"]) if r.get("valor") is not None else None)
        aba_res.cell(i, 9, r["resultado"])
        aba_res.cell(i, 10, r.get("marcado_por") or "")
        aba_res.cell(i, 11, datetime.fromisoformat(r["marcado_em"]) if r.get("marcado_em") else None)
        aba_res.cell(i, 12, datetime.fromisoformat(r["identificada_em"]) if r.get("identificada_em") else None)
        aba_res.cell(i, 13, r.get("observacao") or None)
    ultima_res = max(LINHAS_RESERVAS, len(reservas) + 200)
    for linha in range(2, ultima_res + 1):
        aba_res.cell(linha, 1).number_format = data_fmt
        aba_res.cell(linha, 8).number_format = moeda
        aba_res.cell(linha, 11).number_format = "DD/MM/YYYY HH:MM"
        aba_res.cell(linha, 12).number_format = "DD/MM/YYYY HH:MM"
    lista(aba_res, '"' + ",".join(RESULTADOS) + '"', f"I2:I{ultima_res}", "Resultado")
    lista(aba_res, faixa_hoteis, f"B2:B{ultima_res}", "Hotel")
    larguras(aba_res, (12, 30, 12, 16, 30, 30, 18, 12, 24, 16, 17, 17, 14))
    aba_res.freeze_panes = "A2"
    aba_res.auto_filter.ref = f"A1:M{max(len(reservas) + 1, 2)}"

    # ---- Cobranças: cada "Já cobrei" e "Cartão inválido" feito no período, pelo dia em que foi feito.
    cabecalhos(aba_cob, 1, ("Dia da cobrança", "Hora", "Tipo", "Membro da equipe", "Hotel", "Voucher", "Hóspede",
                            "Check-in", "Valor da reserva", "Dias até o check-in", "Momento", "Observação"))
    for i, c in enumerate(cobrancas, 2):
        aba_cob.cell(i, 1, date.fromisoformat(c["dia"]))
        aba_cob.cell(i, 2, c.get("hora") or "")
        aba_cob.cell(i, 3, c["tipo"])
        for col, chave in enumerate(("usuario", "hotel", "voucher", "hospede"), 4):
            aba_cob.cell(i, col, c.get(chave) or "")
        aba_cob.cell(i, 8, date.fromisoformat(c["check_in"]) if c.get("check_in") else None)
        aba_cob.cell(i, 9, float(c["valor"]) if c.get("valor") is not None else None)
        aba_cob.cell(i, 12, c.get("observacao") or None)
    ultima_cob = max(LINHAS_RESERVAS, len(cobrancas) + 200)
    for linha in range(2, ultima_cob + 1):
        aba_cob.cell(linha, 1).number_format = data_fmt
        aba_cob.cell(linha, 8).number_format = data_fmt
        aba_cob.cell(linha, 9).number_format = moeda
        aba_cob.cell(linha, 10, f'=IF(OR($A{linha}="",$H{linha}=""),"",$H{linha}-$A{linha})').number_format = "0"
        aba_cob.cell(linha, 11, f'=IF(OR($A{linha}="",$H{linha}=""),"",'
                                f'IF($A{linha}<=$H{linha},"{ANTES}","{DEPOIS}"))')
    lista(aba_cob, f'"{TIPO_COBRADA},{TIPO_RECEPCAO},{TIPO_INVALIDO}"', f"C2:C{ultima_cob}", "Tipo")
    lista(aba_cob, faixa_hoteis, f"E2:E{ultima_cob}", "Hotel")
    larguras(aba_cob, (14, 8, 16, 20, 30, 12, 30, 12, 15, 12, 19, 14))
    aba_cob.freeze_panes = "A2"
    aba_cob.auto_filter.ref = f"A1:L{max(len(cobrancas) + 1, 2)}"

    # ---- Recepção: à mão (quantas reservas a recepção cobrou, por dia).
    aba_rec["A1"], aba_rec["A1"].font = "Cobranças feitas pela recepção (preencher à mão)", Font(bold=True, size=13)
    aba_rec["A2"] = ("Já vem com o que foi lançado na tela (Crédito › Relatórios). Uma linha por dia (e por hotel, "
                     "se quiser separar). Só \"Reservas cobradas\" é obrigatório; o resto da planilha soma esta aba sozinho.")
    cabecalhos(aba_rec, 4, ("Dia da cobrança", "Hotel", "Check-in (opcional)", "Reservas cobradas",
                            "Valor cobrado (opcional)", "Observação"))
    primeira_rec = 5
    # Um dia por linha; o dia com lançamentos da tela sai com uma linha para cada um.
    linha_rec = primeira_rec
    for dia in dias:
        do_dia = [r for r in lancamentos if r["dia"] == dia] or [None]
        for r in do_dia:
            aba_rec.cell(linha_rec, 1, date.fromisoformat(dia))
            if r:
                aba_rec.cell(linha_rec, 2, r.get("hotel"))
                aba_rec.cell(linha_rec, 4, r["quantidade"])
                aba_rec.cell(linha_rec, 5, r.get("valor"))
                nota = f"Lançado na tela por {r['usuario']}"
                aba_rec.cell(linha_rec, 6, f"{r['observacao']} ({nota})" if r.get("observacao") else nota)
            linha_rec += 1
    ultima_rec = linha_rec + 300
    for linha in range(primeira_rec, ultima_rec + 1):
        aba_rec.cell(linha, 1).number_format = data_fmt
        aba_rec.cell(linha, 3).number_format = data_fmt
        aba_rec.cell(linha, 5).number_format = moeda
        for col in (2, 3, 4, 5, 6):
            aba_rec.cell(linha, col).fill = manual
    numero = DataValidation(type="whole", operator="greaterThanOrEqual", formula1="0", allow_blank=True,
                            showErrorMessage=True, errorTitle="Reservas cobradas", error="Digite um número inteiro.")
    aba_rec.add_data_validation(numero)
    numero.add(f"D{primeira_rec}:D{ultima_rec}")
    lista(aba_rec, faixa_hoteis, f"B{primeira_rec}:B{ultima_rec}", "Hotel")
    larguras(aba_rec, (15, 30, 15, 14, 16, 40))
    aba_rec.freeze_panes = f"A{primeira_rec}"
    rec_total = f"SUM({P}$D${primeira_rec}:$D${ultima_rec})"

    def contas(ws, linha: int, criterio: str) -> None:
        """B..I da linha: contam a aba Reservas pelo critério (check-in ou hotel)."""
        def conta(resultado_txt: str | None = None) -> str:
            extra = f',{R}$I:$I,"{resultado_txt}"' if resultado_txt else f',{R}$I:$I,"<>"'
            return f"COUNTIFS({criterio}{extra})"

        def se_tem(formula: str) -> str:   # linha sem dia/hotel (preenchimento à mão) conta zero
            return f'=IF($A{linha}="",0,{formula})'
        ws.cell(linha, 2, se_tem(f"{conta()}-{conta(SAIU)}"))
        for col, nome_r in enumerate((COBRADA, PAGA, TARDE, INVALIDO), 3):
            ws.cell(linha, col, se_tem(conta(nome_r)))
        ws.cell(linha, 7, f"=MAX(0,B{linha}-C{linha}-D{linha}-E{linha}-F{linha})")
        ws.cell(linha, 8, f"=C{linha}+D{linha}")
        ws.cell(linha, 9, f'=IF(B{linha}>0,H{linha}/B{linha},"")').number_format = pct_fmt

    def _rotulos(percentual: bool = False):
        """Rótulo só com o número (ou só o %); zero não aparece."""
        r = DataLabelList()
        r.showVal, r.showPercent = not percentual, percentual
        r.showSerName = r.showCatName = r.showLegendKey = r.showLeaderLines = False
        r.numFmt = "0%;-0%;;@" if percentual else "0;-0;;@"
        return r

    def _arrumar(g):
        """Barras de uma cor só por série e eixos com os nomes/dias visíveis
        (no openpyxl 3.1 os eixos saem ocultos)."""
        g.varyColors = False
        g.x_axis.delete = g.y_axis.delete = False
        if g.title is not None:
            g.title.overlay = False       # sem isto, título e legenda se sobrepõem
        return g

    def grafico_barras(ws, titulo_g: str, colunas, linha_cab: int, primeira: int, ultima: int, onde: str,
                       empilhado: bool = True, largura: float = 26) -> None:
        g = BarChart()
        g.type = "col"
        if empilhado:
            g.grouping, g.overlap = "stacked", 100
        g.title = titulo_g
        g.legend.position, g.legend.overlay = "t", False
        for col in colunas:
            g.add_data(Reference(ws, min_col=col, min_row=linha_cab, max_row=ultima), titles_from_data=True)
        g.set_categories(Reference(ws, min_col=1, min_row=primeira, max_row=ultima))
        g.width, g.height = largura, 10
        ws.add_chart(_arrumar(g), onde)

    # ---- Por check-in: um dia por linha.
    titulo_aba(por_checkin, f"{titulo}: pelo dia do check-in",
               "Das reservas identificadas com check-in em cada dia, o que aconteceu com elas (conta a aba Reservas).")
    cabecalhos(por_checkin, 4, ("Check-in", *COLUNAS_CONTA))
    p1 = 5
    for i, dia in enumerate(dias):
        por_checkin.cell(p1 + i, 1, date.fromisoformat(dia)).number_format = data_fmt
        contas(por_checkin, p1 + i, f"{R}$A:$A,$A{p1 + i}")
    p_ult = p1 + len(dias) - 1
    p_tot = p_ult + 1
    total(por_checkin, p_tot, p1, p_ult, range(2, 9))
    por_checkin.cell(p_tot, 9, f'=IF(B{p_tot}>0,H{p_tot}/B{p_tot},"")').number_format = pct_fmt
    larguras(por_checkin, (12, 13, 13, 13, 13, 13, 13, 16, 13))
    por_checkin.freeze_panes = "B5"
    grafico_barras(por_checkin, "Reservas identificadas, pelo dia do check-in", (3, 4, 5, 6, 7), 4, p1, p_ult, "K4")

    # ---- Por dia da cobrança: o que a equipe e a recepção cobraram em cada dia.
    titulo_aba(por_cobranca, f"{titulo}: pelo dia em que a cobrança foi feita",
               "Cobrou no dia 15 uma reserva do dia 31: conta no dia 15. Conta as abas Cobranças e Recepção.")
    cabecalhos(por_cobranca, 4, ("Dia da cobrança", "Cobradas pela equipe", "Equipe: antes do check-in",
                                 "Equipe: depois do check-in", "Cartão inválido marcado", "Cobradas pela recepção",
                                 "Total cobradas (equipe + recepção)", "Valor das reservas cobradas pela equipe"))
    c1 = 5
    for i, dia in enumerate(dias):
        l = c1 + i
        por_cobranca.cell(l, 1, date.fromisoformat(dia)).number_format = data_fmt
        se = f'=IF($A{l}="",0,'
        base = f'{C}$A:$A,$A{l},{C}$C:$C,"{TIPO_COBRADA}"'
        por_cobranca.cell(l, 2, f"{se}COUNTIFS({base}))")
        por_cobranca.cell(l, 3, f'{se}COUNTIFS({base},{C}$K:$K,"{ANTES}"))')
        por_cobranca.cell(l, 4, f"=B{l}-C{l}")
        por_cobranca.cell(l, 5, f'{se}COUNTIFS({C}$A:$A,$A{l},{C}$C:$C,"{TIPO_INVALIDO}"))')
        por_cobranca.cell(l, 6, f'{se}SUMIFS({P}$D:$D,{P}$A:$A,$A{l})'
                                f'+COUNTIFS({C}$A:$A,$A{l},{C}$C:$C,"{TIPO_RECEPCAO}"))')
        por_cobranca.cell(l, 7, f"=B{l}+F{l}")
        por_cobranca.cell(l, 8, f"{se}SUMIFS({C}$I:$I,{base}))").number_format = moeda
    c_ult = c1 + len(dias) - 1
    c_tot = c_ult + 1
    total(por_cobranca, c_tot, c1, c_ult, range(2, 9))
    por_cobranca.cell(c_tot, 8).number_format = moeda
    larguras(por_cobranca, (14, 13, 13, 13, 13, 13, 16, 18))
    por_cobranca.freeze_panes = "B5"
    grafico_barras(por_cobranca, "Reservas cobradas, pelo dia da cobrança", (3, 4, 6), 4, c1, c_ult, "J4")

    # ---- Equipe: quantas cada membro cobrou (e a recepção, da aba manual).
    titulo_aba(equipe, f"{titulo}: por membro da equipe",
               "Cobranças feitas no período (aba Cobranças). Para incluir alguém à mão, digite o nome numa linha vazia.")
    cabecalhos(equipe, 4, ("Membro da equipe", "Cobradas", "Antes do check-in", "Depois do check-in",
                           "Cartão inválido", "Valor das reservas cobradas", "% das cobranças"))
    membros = [e["usuario"] for e in conteudo.get("equipe", [])]
    e1 = 5
    linhas_equipe = len(membros) + LINHAS_EQUIPE_EM_BRANCO
    e_rec = e1 + linhas_equipe            # linha da recepção
    e_tot = e_rec + 1
    for i in range(linhas_equipe):
        l = e1 + i
        if i < len(membros):
            equipe.cell(l, 1, membros[i])
        se = f'=IF($A{l}="",0,'
        base = f'{C}$D:$D,$A{l},{C}$C:$C,"{TIPO_COBRADA}"'
        equipe.cell(l, 2, f"{se}COUNTIFS({base}))")
        equipe.cell(l, 3, f'{se}COUNTIFS({base},{C}$K:$K,"{ANTES}"))')
        equipe.cell(l, 4, f"=B{l}-C{l}")
        equipe.cell(l, 5, f'{se}COUNTIFS({C}$D:$D,$A{l},{C}$C:$C,"{TIPO_INVALIDO}"))')
        equipe.cell(l, 6, f"{se}SUMIFS({C}$I:$I,{base}))").number_format = moeda
        equipe.cell(l, 7, f'=IF($B${e_tot}>0,B{l}/$B${e_tot},"")').number_format = pct_fmt
    equipe.cell(e_rec, 1, "Recepção")
    equipe.cell(e_rec, 2, f'={rec_total}+COUNTIFS({C}$C:$C,"{TIPO_RECEPCAO}")')
    equipe.cell(e_rec, 3, f'=COUNTIFS({C}$C:$C,"{TIPO_RECEPCAO}",{C}$K:$K,"{ANTES}")')
    equipe.cell(e_rec, 4, f'=COUNTIFS({C}$C:$C,"{TIPO_RECEPCAO}",{C}$K:$K,"{DEPOIS}")')
    equipe.cell(e_rec, 6, f'=SUM({P}$E${primeira_rec}:$E${ultima_rec})'
                          f'+SUMIFS({C}$I:$I,{C}$C:$C,"{TIPO_RECEPCAO}")').number_format = moeda
    equipe.cell(e_rec, 7, f'=IF($B${e_tot}>0,B{e_rec}/$B${e_tot},"")').number_format = pct_fmt
    total(equipe, e_tot, e1, e_rec, range(2, 7))
    equipe.cell(e_tot, 6).number_format = moeda
    larguras(equipe, (28, 12, 14, 14, 13, 18, 14))
    g = BarChart()
    g.type, g.title = "bar", "Reservas cobradas por membro da equipe"
    g.add_data(Reference(equipe, min_col=2, min_row=4, max_row=e_rec), titles_from_data=True)
    g.set_categories(Reference(equipe, min_col=1, min_row=e1, max_row=e_rec))
    g.legend = None
    g.dataLabels = _rotulos()
    g.width, g.height = 18, max(8, 0.7 * (linhas_equipe + 1))
    equipe.add_chart(_arrumar(g), "I4")

    # ---- Por hotel.
    titulo_aba(por_hotel, f"{titulo}: por hotel",
               "B a I: reservas com check-in no período. J e K: cobranças feitas no período.")
    cabecalhos(por_hotel, 4, ("Hotel", *COLUNAS_CONTA, "Cobradas pela equipe no período",
                              "Cobradas pela recepção no período"))
    h1 = 5
    linhas_hotel = hoteis or [""] * 25
    for i, hotel in enumerate(linhas_hotel):
        l = h1 + i
        por_hotel.cell(l, 1, hotel or None)
        contas(por_hotel, l, f"{R}$B:$B,$A{l}")
        por_hotel.cell(l, 10, f'=IF($A{l}="",0,COUNTIFS({C}$E:$E,$A{l},{C}$C:$C,"{TIPO_COBRADA}"))')
        por_hotel.cell(l, 11, f'=IF($A{l}="",0,SUMIFS({P}$D:$D,{P}$B:$B,$A{l})'
                              f'+COUNTIFS({C}$E:$E,$A{l},{C}$C:$C,"{TIPO_RECEPCAO}"))')
    h_ult = h1 + len(linhas_hotel) - 1
    h_tot = h_ult + 1
    total(por_hotel, h_tot, h1, h_ult, (*range(2, 9), 10, 11))
    por_hotel.cell(h_tot, 9, f'=IF(B{h_tot}>0,H{h_tot}/B{h_tot},"")').number_format = pct_fmt
    larguras(por_hotel, (34, 13, 13, 13, 13, 13, 13, 16, 13, 16, 16))
    por_hotel.freeze_panes = "B5"
    grafico_barras(por_hotel, "Identificadas × cobradas ou pagas antes do check-in, por hotel", (2, 8), 4, h1, h_ult,
                   "M4", empilhado=False, largura=30)

    # ---- Resumo.
    resumo["A1"], resumo["A1"].font = f"Relatório do {titulo}", Font(bold=True, size=14)
    resumo["A2"] = f"Período: {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}."
    resumo["A3"] = (f"Gerado em {datetime.now():%d/%m/%Y %H:%M}." if conteudo
                    else "Planilha em branco para preencher à mão.")
    pc = "'Por check-in'!"
    pd = "'Por dia da cobrança'!"
    cabecalhos(resumo, 5, ("Reservas com check-in no período", "Reservas", "% das identificadas"))
    bloco1 = (("Entraram para cobrar (identificadas sem crédito ou parcial)", f"={pc}B{p_tot}"),
              ("Cobradas pela equipe ou pela recepção antes do check-in", f"={pc}C{p_tot}"),
              ("Pagas no HITS antes do check-in", f"={pc}D{p_tot}"),
              ("Cobradas depois do check-in", f"={pc}E{p_tot}"),
              ("Cartão inválido", f"={pc}F{p_tot}"),
              ("Não cobradas", f"={pc}G{p_tot}"),
              ("Cobradas ou pagas antes do check-in", f"={pc}H{p_tot}"))
    for i, (rotulo, formula) in enumerate(bloco1, 6):
        resumo.cell(i, 1, rotulo)
        resumo.cell(i, 2, formula)
        if i > 6:
            resumo.cell(i, 3, f'=IF($B$6>0,B{i}/$B$6,"")').number_format = pct_fmt
    for col in (1, 2, 3):
        resumo.cell(6, col).font = negrito
        resumo.cell(12, col).font = negrito
    resumo.cell(13, 1, "Saíram da lista antes do check-in (canceladas, faturadas…), fora da conta")
    resumo.cell(13, 2, f'=COUNTIFS({R}$I:$I,"{SAIU}")')

    cabecalhos(resumo, 15, ("Cobranças feitas no período (pelo dia da cobrança)", "Reservas", "% do total cobrado"))
    bloco2 = (("Cobradas pela equipe", f"={pd}B{c_tot}"),
              ("   antes do check-in", f"={pd}C{c_tot}"),
              ("   depois do check-in", f"={pd}D{c_tot}"),
              ("Cobradas pela recepção (marcadas e aba Recepção)", f"={pd}F{c_tot}"),
              ("Total cobradas (equipe + recepção)", f"={pd}G{c_tot}"),
              ("Cartões inválidos marcados", f"={pd}E{c_tot}"),
              ("Valor das reservas cobradas pela equipe", f"={pd}H{c_tot}"))
    for i, (rotulo, formula) in enumerate(bloco2, 16):
        resumo.cell(i, 1, rotulo)
        resumo.cell(i, 2, formula)
        if i in (16, 19):
            resumo.cell(i, 3, f'=IF($B$20>0,B{i}/$B$20,"")').number_format = pct_fmt
    resumo.cell(22, 2).number_format = moeda
    for col in (1, 2, 3):
        resumo.cell(20, col).font = negrito
    notas = (
        "Duas formas de contar: \"Reservas com check-in no período\" acompanha cada reserva identificada até o "
        "check-in; \"Cobranças feitas no período\" conta pelo dia em que a cobrança foi marcada (no dia 15 cobrei "
        "reservas do dia 31: contam como cobradas no dia 15).",
        "Identificadas: reservas confirmadas que o Crédito achou sem crédito ou com crédito parcial, dos canais do "
        "Crédito. \"Pagas no HITS\": uma coleta viu o crédito total lançado até o check-in.",
        "Recepção: o que foi lançado na tela (Crédito › Relatórios) já vem na aba Recepção (fundo amarelo), onde "
        "também dá para digitar à mão; nas abas Reservas e Cobranças "
        "dá para acrescentar ou corrigir linhas (Resultado e Tipo pela lista). Todo o resto, gráficos inclusive, "
        "se refaz sozinho.",
    )
    for i, nota in enumerate(notas, 24):
        resumo.cell(i, 1, nota).alignment = Alignment(wrap_text=True, vertical="top")
        resumo.merge_cells(start_row=i, start_column=1, end_row=i, end_column=3)
        resumo.row_dimensions[i].height = 48
    larguras(resumo, (58, 12, 20))
    pizza = PieChart()
    pizza.title = "O que aconteceu com as identificadas"
    pizza.add_data(Reference(resumo, min_col=2, min_row=7, max_row=11))
    pizza.set_categories(Reference(resumo, min_col=1, min_row=7, max_row=11))
    pizza.dataLabels = _rotulos(percentual=True)
    pizza.width, pizza.height = 16, 9
    resumo.add_chart(pizza, "E5")
    barras = BarChart()
    barras.type, barras.title = "bar", "Cobranças feitas no período"
    barras.add_data(Reference(resumo, min_col=2, min_row=16, max_row=21))
    barras.set_categories(Reference(resumo, min_col=1, min_row=16, max_row=21))
    barras.legend = None
    barras.dataLabels = _rotulos()
    barras.width, barras.height = 16, 8
    resumo.add_chart(_arrumar(barras), "E24")

    # ---- Gráficos (pedido de 2026-12-23): os números que mais dizem, num lugar só.
    # Tudo fórmula sobre as outras abas: corrigir os dados refaz os gráficos.
    _aba_graficos(graficos, titulo, reservas, p_tot=p_tot, c1=c1, c_ult=c_ult, c_tot=c_tot, h1=h1, h_ult=h_ult,
                  ultima_cob=ultima_cob, primeira_rec=primeira_rec, ultima_rec=ultima_rec,
                  cabecalhos=cabecalhos, larguras=larguras, rotulos=_rotulos, arrumar=_arrumar,
                  BarChart=BarChart, LineChart=LineChart, PieChart=PieChart, Reference=Reference, Font=Font)

    saida = BytesIO()
    wb.save(saida)
    return _formato_dos_rotulos(saida.getvalue())


MAX_CANAIS_GRAFICO = 12
ANTECEDENCIA = (("Depois do check-in", None, -1), ("No dia do check-in", 0, 0), ("1 dia antes", 1, 1),
                ("2 dias antes", 2, 2), ("3 dias antes", 3, 3), ("4 a 7 dias antes", 4, 7),
                ("8 dias antes ou mais", 8, None))
DIAS_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")


def _por_canal(reservas: list[dict]) -> list[dict]:
    """Entraram × cobradas ou pagas antes do check-in, por canal (os MAX_CANAIS_GRAFICO maiores).
    Como o COUNTIFS do Excel, não diferencia maiúsculas ("BOOKING" = "Booking"): fica a grafia mais usada."""
    grupos: dict[str, list[dict]] = {}
    for r in reservas:
        if r.get("canal") and r.get("resultado") != SAIU:
            grupos.setdefault(r["canal"].casefold(), []).append(r)
    saida = []
    for linhas in grupos.values():
        grafias: dict[str, int] = {}
        for r in linhas:
            grafias[r["canal"]] = grafias.get(r["canal"], 0) + 1
        antes = sum(1 for r in linhas if r["resultado"] in (COBRADA, PAGA))
        saida.append({"canal": max(grafias, key=grafias.get), "entraram": len(linhas), "antes": antes,
                      "taxa": round(antes / len(linhas), 4)})
    saida.sort(key=lambda c: (-c["entraram"], c["canal"]))
    return saida[:MAX_CANAIS_GRAFICO]


def _dias_antes(cobranca: dict) -> int | None:
    if not cobranca.get("check_in"):
        return None
    return (date.fromisoformat(cobranca["check_in"][:10]) - date.fromisoformat(cobranca["dia"])).days


def graficos(d: dict) -> dict:
    """Os números da aba Gráficos do Excel, para a tela (mesmas regras das fórmulas)."""
    reservas, cobrancas, rec = d["reservas"], d["cobrancas"], d["recepcao"]
    valor = lambda linhas: round(sum(float(l.get("valor") or 0) for l in linhas), 2)  # noqa: E731
    por_resultado = {r: [l for l in reservas if l["resultado"] == r] for r in RESULTADOS}
    cobradas = [c for c in cobrancas if c["tipo"] in (TIPO_COBRADA, TIPO_RECEPCAO)]
    antes_equipe = [n for c in cobrancas if c["tipo"] == TIPO_COBRADA and c["momento"] == ANTES
                    if (n := _dias_antes(c)) is not None]
    por_dia = [{"dia": x["dia"], "equipe": x["cobradas"], "recepcao": x["recepcao"]} for x in d["por_cobranca"]]
    mais = max(por_dia, key=lambda x: x["equipe"] + x["recepcao"], default=None)
    antecedencia = []
    for rotulo, de, ate in ANTECEDENCIA:
        n = sum(1 for c in cobradas if (dias := _dias_antes(c)) is not None
                and (de is None or dias >= de) and (ate is None or dias <= ate))
        antecedencia.append({"rotulo": rotulo, "reservas": n})
    semana = [{"dia": nome, "equipe": 0, "recepcao": 0} for nome in DIAS_SEMANA]
    for c in cobradas:
        semana[date.fromisoformat(c["dia"]).weekday()]["equipe" if c["tipo"] == TIPO_COBRADA else "recepcao"] += 1
    for l in rec:
        semana[date.fromisoformat(l["dia"]).weekday()]["recepcao"] += l["quantidade"]
    t, tr = d["totais"], d["totais_recepcao"]
    return {
        "indicadores": {
            "identificadas": t["identificadas"], "taxa": t["taxa"],
            "valor_garantido": valor(por_resultado[COBRADA] + por_resultado[PAGA]),
            "valor_sem_cobranca": valor(por_resultado[NAO_COBRADA] + por_resultado[INVALIDO]),
            "cobrancas": d["totais_cobranca"]["cobradas"] + tr["reservas"],
            "antecedencia_media": round(sum(antes_equipe) / len(antes_equipe), 1) if antes_equipe else None,
            "dia_mais_cobrancas": mais["dia"] if mais and mais["equipe"] + mais["recepcao"] else None,
            "invalidas": d["totais_cobranca"]["invalidas"],
            "recepcao_marcadas": tr["marcadas"], "recepcao_lancadas": tr["reservas"] - tr["marcadas"],
            "valor_recepcao": tr["valor"]},
        "valor_por_resultado": [{"rotulo": r, "valor": valor(por_resultado[r])}
                                for r in (COBRADA, PAGA, TARDE, INVALIDO, NAO_COBRADA)],
        "por_dia": por_dia,
        "quem": {"equipe": d["totais_cobranca"]["cobradas"], "recepcao": tr["reservas"]},
        "antecedencia": antecedencia,
        "por_canal": _por_canal(reservas),
        "por_hotel": [{"hotel": h["hotel"], "curto": _hotel_curto(h["hotel"]), "identificadas": h["identificadas"],
                       "antes": h["antes_do_check_in"], "taxa": h["taxa"]} for h in d["hoteis"]],
        "dia_semana": semana,
    }


def _aba_graficos(ws, titulo: str, reservas: list[dict], *, p_tot, c1, c_ult, c_tot, h1, h_ult, ultima_cob,
                  primeira_rec, ultima_rec, cabecalhos, larguras, rotulos, arrumar,
                  BarChart, LineChart, PieChart, Reference, Font) -> None:
    """Indicadores no alto e, em cada bloco, a tabelinha (fórmulas) e o gráfico ao lado."""
    moeda, pct_fmt = '"R$" #,##0.00', "0.0%"
    pc, pd = "'Por check-in'!", "'Por dia da cobrança'!"
    ws["A1"], ws["A1"].font = f"{titulo}: gráficos", Font(bold=True, size=14)
    ws["A2"] = "Cada gráfico conta as outras abas; a tabela ao lado dele mostra os números."

    # Indicadores.
    cabecalhos(ws, 4, ("Indicador", "Valor"))
    indicadores = (
        ("Reservas que entraram para cobrar (check-in no período)", f"={pc}B{p_tot}", "0"),
        ("Cobradas ou pagas antes do check-in", f"={pc}I{p_tot}", pct_fmt),
        ("Valor garantido (cobradas ou pagas antes do check-in)",
         f'=SUMIFS({R}$H:$H,{R}$I:$I,"{COBRADA}")+SUMIFS({R}$H:$H,{R}$I:$I,"{PAGA}")', moeda),
        ("Valor ainda sem cobrança (não cobradas e cartão inválido)",
         f'=SUMIFS({R}$H:$H,{R}$I:$I,"{NAO_COBRADA}")+SUMIFS({R}$H:$H,{R}$I:$I,"{INVALIDO}")', moeda),
        ("Cobranças feitas no período (equipe + recepção)", f"={pd}G{c_tot}", "0"),
        ("Antecedência média das cobranças (dias antes do check-in)",
         f'=IFERROR(AVERAGEIFS({C}$J:$J,{C}$C:$C,"{TIPO_COBRADA}",{C}$K:$K,"{ANTES}"),"")', "0.0"),
        ("Dia com mais cobranças",
         f'=IF(MAX({pd}$G${c1}:$G${c_ult})=0,"",INDEX({pd}$A${c1}:$A${c_ult},'
         f'MATCH(MAX({pd}$G${c1}:$G${c_ult}),{pd}$G${c1}:$G${c_ult},0)))', "DD/MM/YYYY"),
        ("Cartões inválidos marcados no período", f"={pd}E{c_tot}", "0"),
        ("Recepção: reservas marcadas na lista", f'=COUNTIFS({C}$C:$C,"{TIPO_RECEPCAO}")', "0"),
        ("Recepção: reservas lançadas (aba Recepção)", f"=SUM({P}$D${primeira_rec}:$D${ultima_rec})", "0"),
        ("Valor cobrado pela recepção", f'=SUM({P}$E${primeira_rec}:$E${ultima_rec})'
                                       f'+SUMIFS({C}$I:$I,{C}$C:$C,"{TIPO_RECEPCAO}")', moeda),
    )
    for i, (rotulo, formula, fmt) in enumerate(indicadores, 5):
        ws.cell(i, 1, rotulo)
        ws.cell(i, 2, formula).number_format = fmt
        ws.cell(i, 2).font = Font(bold=True)
    larguras(ws, (52, 16, 14))

    def bloco(linha: int, titulo_b: str, cab, linhas, fmt: str = "0") -> tuple[int, int]:
        """Tabela do bloco a partir de `linha`; devolve (primeira, última) linha de dados."""
        ws.cell(linha, 1, titulo_b).font = Font(bold=True, size=12)
        cabecalhos(ws, linha + 1, cab)
        for i, valores in enumerate(linhas, linha + 2):
            for col, valor in enumerate(valores, 1):
                c = ws.cell(i, col, valor)
                if col > 1:
                    c.number_format = fmt
        return linha + 2, linha + 1 + len(linhas)

    def barras(titulo_g, colunas, linha_cab, primeira, ultima, onde, *, deitado=False, legenda=True,
               fmt_rotulo=None, folha=None, cat_col=1, altura=7.5, largura=17):
        g = BarChart()
        g.type, g.title = ("bar" if deitado else "col"), titulo_g
        folha = folha or ws
        for col in colunas:
            g.add_data(Reference(folha, min_col=col, min_row=linha_cab, max_row=ultima), titles_from_data=True)
        g.set_categories(Reference(folha, min_col=cat_col, min_row=primeira, max_row=ultima))
        if legenda:
            g.legend.position, g.legend.overlay = "t", False
        else:
            g.legend = None
        g.dataLabels = rotulos()
        if fmt_rotulo:
            g.dataLabels.numFmt = fmt_rotulo
        g.width, g.height = largura, altura
        ws.add_chart(arrumar(g), onde)
        return g

    # Valor por resultado.
    linha = 19
    a, b = bloco(linha, "Valor das reservas, pelo que aconteceu com elas", ("Resultado", "Valor (R$)"),
                 [(r, f'=SUMIFS({R}$H:$H,{R}$I:$I,$A{linha + 2 + i})')
                  for i, r in enumerate((COBRADA, PAGA, TARDE, INVALIDO, NAO_COBRADA))], moeda)
    barras("Valor das reservas que entraram para cobrar (R$)", (2,), linha + 1, a, b, f"D{linha}",
           legenda=False, fmt_rotulo='"R$" #,##0;;;')

    # Cobranças por dia (linha do tempo), direto da aba Por dia da cobrança.
    linha = 36
    ws.cell(linha, 1, "Cobranças feitas em cada dia").font = Font(bold=True, size=12)
    ws.cell(linha + 1, 1, "Equipe e recepção, pelo dia em que a cobrança foi feita (aba Por dia da cobrança).")
    g = LineChart()
    g.title = "Cobranças por dia: equipe × recepção"
    folha_dia = ws.parent["Por dia da cobrança"]
    for col in (2, 6):
        g.add_data(Reference(folha_dia, min_col=col, min_row=4, max_row=c_ult), titles_from_data=True)
    g.set_categories(Reference(folha_dia, min_col=1, min_row=c1, max_row=c_ult))
    for serie in g.series:
        serie.smooth = False          # a linha suavizada descia abaixo de zero
    g.y_axis.scaling.min = 0
    g.x_axis.number_format = "dd/mm"
    g.legend.position, g.legend.overlay = "t", False
    g.width, g.height = 26, 8
    ws.add_chart(arrumar(g), f"D{linha}")

    # Quem cobrou: equipe × recepção.
    linha = 54
    a, b = bloco(linha, "Quem fez as cobranças", ("Quem", "Reservas"),
                 [("Equipe", f"={pd}B{c_tot}"), ("Recepção", f"={pd}F{c_tot}")])
    pizza = PieChart()
    pizza.title = "Cobranças: equipe × recepção"
    pizza.add_data(Reference(ws, min_col=2, min_row=a, max_row=b))
    pizza.set_categories(Reference(ws, min_col=1, min_row=a, max_row=b))
    pizza.dataLabels = rotulos(percentual=True)
    pizza.width, pizza.height = 12, 7.5
    ws.add_chart(pizza, f"D{linha}")

    # Antecedência: quantos dias antes do check-in a cobrança foi feita.
    linha = 71
    linhas_ant = []
    for i, (rotulo, de, ate) in enumerate(ANTECEDENCIA):
        criterios = "".join(f',{C}$J:$J,"{op}{n}"' for op, n in ((">=", de), ("<=", ate)) if n is not None)
        linhas_ant.append((rotulo, f'=SUM(COUNTIFS({C}$C:$C,{{"{TIPO_COBRADA}","{TIPO_RECEPCAO}"}}{criterios}))'))
    a, b = bloco(linha, "Com quanta antecedência as reservas foram cobradas", ("Quando", "Reservas"), linhas_ant)
    barras("Dias entre a cobrança e o check-in", (2,), linha + 1, a, b, f"D{linha}", legenda=False)

    # Por canal: entraram × cobradas ou pagas antes do check-in, e a taxa.
    linha = 88
    canais = [c["canal"] for c in _por_canal(reservas)] or [""] * 6
    linhas_canal = []
    for i, canal in enumerate(canais):
        l = linha + 2 + i
        criterio = f"{R}$G:$G,$A{l}"
        linhas_canal.append((
            canal or None,
            f'=IF($A{l}="",0,COUNTIFS({criterio})-COUNTIFS({criterio},{R}$I:$I,"{SAIU}"))',
            f'=IF($A{l}="",0,COUNTIFS({criterio},{R}$I:$I,"{COBRADA}")+COUNTIFS({criterio},{R}$I:$I,"{PAGA}"))',
            f'=IF(B{l}>0,C{l}/B{l},"")'))
    a, b = bloco(linha, "Por canal de venda", ("Canal", "Entraram para cobrar",
                                                "Cobradas ou pagas antes do check-in", "% antes do check-in"),
                 linhas_canal)
    for l in range(a, b + 1):
        ws.cell(l, 4).number_format = pct_fmt
    barras("Por canal: entraram × cobradas ou pagas antes do check-in", (2, 3), linha + 1, a, b, f"F{linha}",
           deitado=True, largura=20, altura=max(7.5, 0.9 * len(canais)))

    # % antes do check-in por hotel, direto da aba Por hotel.
    linha = 108
    ws.cell(linha, 1, "Por hotel").font = Font(bold=True, size=12)
    ws.cell(linha + 1, 1, "% das reservas cobradas ou pagas antes do check-in (aba Por hotel, coluna I).")
    barras("% cobradas ou pagas antes do check-in, por hotel", (9,), 4, h1, h_ult, f"D{linha}", deitado=True,
           legenda=False, fmt_rotulo="0%;;;", folha=ws.parent["Por hotel"], largura=20,
           altura=max(9, 0.55 * (h_ult - h1 + 1)))

    # Dia da semana: em que dias da semana a equipe e a recepção mais cobram.
    linha = 128
    dias_cob = f"{C}$A$2:$A${ultima_cob}"
    tipos_cob = f"{C}$C$2:$C${ultima_cob}"
    dias_rec = f"{P}$A${primeira_rec}:$A${ultima_rec}"
    qtd_rec = f"{P}$D${primeira_rec}:$D${ultima_rec}"
    linhas_sem = []
    for n, dia_sem in enumerate(DIAS_SEMANA, 1):
        linhas_sem.append((dia_sem,
                           f'=SUMPRODUCT(({dias_cob}<>"")*(WEEKDAY({dias_cob},2)={n})*({tipos_cob}="{TIPO_COBRADA}"))',
                           f'=SUMPRODUCT(({dias_cob}<>"")*(WEEKDAY({dias_cob},2)={n})*({tipos_cob}="{TIPO_RECEPCAO}"))'
                           f'+SUMPRODUCT(({dias_rec}<>"")*(WEEKDAY({dias_rec},2)={n}),{qtd_rec})'))
    a, b = bloco(linha, "Cobranças por dia da semana", ("Dia", "Equipe", "Recepção"), linhas_sem)
    barras("Cobranças por dia da semana", (2, 3), linha + 1, a, b, f"E{linha}")


def _formato_dos_rotulos(xlsx: bytes) -> bytes:
    """O openpyxl grava o formato dos rótulos dos gráficos sem sourceLinked,
    e o Excel então ignora o formato (os zeros apareciam). Acrescenta."""
    import zipfile

    entrada, saida = zipfile.ZipFile(BytesIO(xlsx)), BytesIO()
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
        for item in entrada.infolist():
            dados_item = entrada.read(item.filename)
            if item.filename.startswith("xl/charts/chart"):
                dados_item = re.sub(rb'(<numFmt formatCode="[^"]*")\s*/>', rb'\1 sourceLinked="0"/>', dados_item)
            novo.writestr(item, dados_item)
    return saida.getvalue()


# ------------------------------------------------ PDF de cobranças do dia
# Modelo da equipe ("COBRANÇAS - 15_12"): como cada hotel e canal aparece nela.
HOTEL_CURTO = {"Tri Hotel & Flat Caxias": "Flat Caxias", "Tri Hotel Executive Criciuma": "Ex Criciúma",
               "Tri Hotel Executive Osorio": "Osório", "Tri Hotel Florianopolis": "Florianópolis",
               "Tri Hotel Premium Criciuma": "Premium Criciúma", "Tri Hotel Premium Itapema": "Itapema",
               "Tri Hotel Xanxere": "Xanxerê", "Tri Hotel Guaiba": "Guaíba"}
CANAIS_PROPRIOS = ("BOOKING", "EXPEDIA", "DECOLAR", "HRS")   # os outros são OPERADORA, com o nome na observação
OPERADORAS = ("CANAL TMC", "KOMBIE", "EZ LINK", "PAYTRACK", "BEFLY")
VALIDO, CARTAO_INVALIDO = "VALIDO", "INVALIDO"


def _hotel_curto(hotel: str) -> str:
    return HOTEL_CURTO.get(hotel) or re.sub(r"^Tri Hotel ", "", hotel).replace("Executive ", "Ex ")


def _canal_do_modelo(canal: str | None) -> tuple[str, str]:
    """(CANAL, OBSERVAÇÃO) do modelo."""
    texto = " ".join((canal or "").upper().split())
    if not texto:
        return "", ""
    if regras.tipo_do_canal(texto) == "motor":
        return "MOTOR", ""
    for nome in CANAIS_PROPRIOS:
        if nome in texto:
            return nome, ""
    return "OPERADORA", next((nome for nome in OPERADORAS if nome in texto), texto)


def _canal_e_observacao(canal: str | None, situacao: str | None, recepcao: bool = False) -> tuple[str, str]:
    nome, operadora = _canal_do_modelo(canal)
    return nome, " - ".join(t for t in (operadora, observacao_credito(situacao), "RECEPÇÃO" if recepcao else "") if t)


def _ordem_do_modelo(linha: dict) -> tuple:
    return regras.sem_acento(linha["hotel"]).upper(), linha["check_in"] or ""


def cobrancas_do_dia(dia: str) -> list[dict]:
    """Uma linha por reserva marcada no dia: "Já cobrei" = VALIDO, "Cartão inválido" =
    INVALIDO (com as duas marcas, vale a cobrança). Por hotel e check-in."""
    quando, _ = periodo(dia, dia)
    with connect() as conn:
        marcas = [dict(l) for l in conn.execute("""
            SELECT m.hotel, m.voucher, m.tipo, m.recepcao, m.check_in, COALESCE(a.situacao, m.situacao) AS situacao,
                COALESCE(NULLIF(a.canal, ''), r.canal) AS canal,
                COALESCE(NULLIF(a.localizador, ''), r.localizador) AS localizador
            FROM credito_marcas m
            LEFT JOIN credito_acompanhamento a ON a.hotel=m.hotel AND a.voucher=m.voucher
            LEFT JOIN credito_reservas r ON r.hotel=m.hotel AND r.voucher=m.voucher
            WHERE m.ativa=1 AND substr(m.marcada_em, 1, 10)=? ORDER BY m.marcada_em, m.id""",
            (quando.isoformat(),))]
    linhas: dict[tuple, dict] = {}
    for m in marcas:
        chave = (m["hotel"], m["voucher"])
        if chave in linhas and m["tipo"] != "cobrado":
            continue
        canal, observacao = _canal_e_observacao(m["canal"], m["situacao"], m["tipo"] == "cobrado" and m["recepcao"])
        linhas[chave] = {"check_in": m["check_in"], "hotel": m["hotel"], "canal": canal,
                         "localizador": m["localizador"] or "", "voucher": m["voucher"],
                         "validade": VALIDO if m["tipo"] == "cobrado" else CARTAO_INVALIDO,
                         "observacao": observacao}
    return sorted(linhas.values(), key=_ordem_do_modelo)


def nome_pdf_do_dia(dia: str) -> str:
    return f"COBRANÇAS - {date.fromisoformat(dia):%d_%m}.pdf"


ESTILO_MODELO = """
table { width: 100%; border-collapse: collapse; font: 8.5pt Merriweather, Cambria, Georgia, serif; }
th, td { border: 1px solid #000; padding: 1.5px 4px; height: 12px; text-align: center; font-weight: normal; }
tr { break-inside: avoid; }
td.obs { text-align: left; }
.cinza { background: #b7b7b7; }
tr.faixa td { border-left: none; border-right: none; }
.azul { color: #1155cc; } .verde { color: #188048; } .vermelho { color: #cc0000; }
h1 { font: bold 13pt Merriweather, Cambria, Georgia, serif; margin: 0 0 4px; }
p { font: 9pt Merriweather, Cambria, Georgia, serif; margin: 0 0 8px; }
"""


COBRADA_PDF, NAO_COBRADA_PDF, PAGA_PDF = "COBRADA", "NÃO COBRADA", "PAGA NO HITS"
CORES_MODELO = {"BOOKING": "azul", VALIDO: "verde", CARTAO_INVALIDO: "vermelho", COBRADA_PDF: "verde",
                NAO_COBRADA_PDF: "vermelho", PAGA_PDF: "azul"}


def _html_do_modelo(titulo: str, linhas: list[dict], colunas, cabecalho: str = "") -> str:
    """Tabela no modelo da equipe, com uma faixa cinza entre os hotéis. `colunas`: (título, chave)."""
    corpo, anterior = [], None
    for l in linhas:
        if anterior and l["hotel"] != anterior:
            corpo.append(f'<tr class="faixa"><td class="cinza" colspan="{len(colunas)}"></td></tr>')
        anterior = l["hotel"]
        celulas = []
        for _, chave in colunas:
            valor = str(l[chave] or "")
            if chave == "check_in" and valor:
                valor = f"{date.fromisoformat(valor[:10]):%d/%m}"
            elif chave == "hotel":
                valor = _hotel_curto(valor)
            classe = CORES_MODELO.get(valor, "")
            if chave == "observacao":
                classe = "obs" if valor else "obs cinza"
            celulas.append(f'<td class="{classe}">{escape(valor)}</td>')
        corpo.append(f"<tr>{''.join(celulas)}</tr>")
    return (f'<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>{escape(titulo)}</title>'
            f"<style>{ESTILO_MODELO}</style></head><body>{cabecalho}<table><thead><tr>"
            f"{''.join(f'<th>{t}</th>' for t, _ in colunas)}</tr></thead><tbody>{''.join(corpo)}</tbody></table></body></html>")


COLUNAS_MODELO = (("CHECK-IN", "check_in"), ("HOTEIS", "hotel"), ("CANAL", "canal"),
                  ("LOCALIZADOR", "localizador"), ("VOUCHER", "voucher"))


def html_do_dia(dia: str) -> str:
    linhas = cobrancas_do_dia(dia)
    if not linhas:
        raise LookupError("Nenhuma cobrança nem cartão inválido marcado neste dia.")
    return _html_do_modelo(nome_pdf_do_dia(dia)[:-4], linhas, (
        *COLUNAS_MODELO, ("VALIDO OU INVALIDO?", "validade"), ("OBSERVAÇÃO", "observacao")))


def _pdf(html: str) -> bytes:
    """PDF A4 pelo Chromium dos robôs, sem abrir janela nem acessar a rede."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        navegador = p.chromium.launch(headless=True)
        try:
            pagina = navegador.new_page()
            pagina.set_content(html)
            return pagina.pdf(format="A4", print_background=True, display_header_footer=True,
                              header_template="<span></span>",
                              footer_template='<div style="width:100%;text-align:center;font-size:7px">'
                                              '<span class="pageNumber"></span>/<span class="totalPages"></span></div>',
                              margin={"top": "15mm", "bottom": "15mm", "left": "13mm", "right": "13mm"})
        finally:
            navegador.close()


def pdf_do_dia(dia: str) -> bytes:
    return _pdf(html_do_dia(dia))


# ------------------------------------ PDF de cobradas e não cobradas do período
QUAIS = {"todas": "COBRADAS E NÃO COBRADAS", "cobradas": "COBRADAS", "nao_cobradas": "NÃO COBRADAS"}


def situacao_do_periodo(inicio: date, fim: date, quais: str = "todas") -> list[dict]:
    """Reservas que entraram para cobrar com check-in no período e se já foram cobradas.
    Canceladas e outras que saíram da lista sem cobrança não entram. "nao_cobradas"
    inclui as de cartão inválido, que seguem sem cobrança; as pagas no HITS sem
    "Já cobrei" só aparecem em "todas"."""
    if quais not in QUAIS:
        raise ValueError("Escolha todas, cobradas ou não cobradas.")
    linhas = []
    for r in dados_periodo(inicio, fim)["reservas"]:
        if r["resultado"] in (COBRADA, TARDE):
            status = COBRADA_PDF
        elif r["resultado"] == PAGA or r["situacao"] == "paga":   # inclusive a paga depois do check-in
            status = PAGA_PDF
        elif r["resultado"] == SAIU:
            continue
        else:
            status = CARTAO_INVALIDO if r["resultado"] == INVALIDO else NAO_COBRADA_PDF
        if (quais == "cobradas" and status != COBRADA_PDF) or \
                (quais == "nao_cobradas" and status not in (NAO_COBRADA_PDF, CARTAO_INVALIDO)):
            continue
        canal, observacao = _canal_e_observacao(r["canal"], r["situacao"])
        por = f"{r['marcado_por']} {date.fromisoformat(r['marcado_em'][:10]):%d/%m}" \
            if status in (COBRADA_PDF, CARTAO_INVALIDO) else ""
        linhas.append({"check_in": r["check_in"], "hotel": r["hotel"], "canal": canal,
                       "localizador": r["localizador"] or "", "voucher": r["voucher"], "status": status,
                       "por": por, "observacao": observacao})
    return sorted(linhas, key=_ordem_do_modelo)


def nome_pdf_da_situacao(inicio: date, fim: date, quais: str) -> str:
    return f"CRÉDITO - {QUAIS[quais]} - {inicio:%d_%m} a {fim:%d_%m}.pdf"


def html_da_situacao(inicio: date, fim: date, quais: str = "todas") -> str:
    linhas = situacao_do_periodo(inicio, fim, quais)
    if not linhas:
        raise LookupError("Nenhuma reserva para este relatório com check-in no período.")
    contas = [f"{n} {rotulo}" for status, rotulo in (
        (COBRADA_PDF, "cobrada(s)"), (NAO_COBRADA_PDF, "não cobrada(s)"), (CARTAO_INVALIDO, "com cartão inválido"),
        (PAGA_PDF, "paga(s) no HITS sem marca de cobrança")) if (n := sum(l["status"] == status for l in linhas))]
    parciais = sum(PARCIAL in l["observacao"] for l in linhas)
    if parciais:
        contas.append(f"{parciais} com crédito parcial")
    cabecalho = (f"<h1>Crédito: reservas {QUAIS[quais].lower()}</h1>"
                 f"<p>Check-in de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}. {len(linhas)} reserva(s): {', '.join(contas)}. "
                 f"Gerado em {datetime.now():%d/%m/%Y %H:%M}.</p>")
    return _html_do_modelo(nome_pdf_da_situacao(inicio, fim, quais)[:-4], linhas, (
        *COLUNAS_MODELO, ("COBRADA?", "status"), ("MARCADO POR", "por"), ("OBSERVAÇÃO", "observacao")), cabecalho)


def pdf_da_situacao(inicio: date, fim: date, quais: str = "todas") -> bytes:
    return _pdf(html_da_situacao(inicio, fim, quais))


def nome_extrato(inicio: date, fim: date) -> str:
    return f"credito-{inicio.isoformat()}-a-{fim.isoformat()}.xlsx"


# ----------------------------------------------------------- guardar e entregar
def pasta() -> Path:
    return banco.DB_PATH.parent / "data" / "relatorios" / "credito"


def nome_arquivo(mes: str) -> str:
    return f"credito-{mes}.xlsx"


def gerar(mes: str, usuario: str, hoteis_rede: list[str] | None = None) -> dict:
    """Gera o relatório do mês e guarda (substitui o que já havia)."""
    conteudo = dados(mes)
    arquivo = pasta() / nome_arquivo(mes)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_bytes(planilha(mes, conteudo, hoteis_rede))
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO credito_relatorios(mes, gerado_em, usuario, arquivo, totais_json) "
                     "VALUES (?, ?, ?, ?, ?)",
                     (mes, now(), usuario, arquivo.name, json.dumps(conteudo["totais"])))
    t = conteudo["totais"]
    taxa = f"{t['taxa']:.0%}" if t["taxa"] is not None else "—"
    registrar_log("credito", f"Relatório do Crédito de {mes[5:]}/{mes[:4]} gerado: {t['antes_do_check_in']} de "
                             f"{t['identificadas']} reserva(s) cobradas ou pagas antes do check-in ({taxa}), "
                             f"{t['invalidas']} com cartão inválido.", usuario=usuario)
    return guardado(mes)


def guardado(mes: str) -> dict | None:
    with connect() as conn:
        linha = conn.execute("SELECT * FROM credito_relatorios WHERE mes=?", (mes,)).fetchone()
    return _publico(linha) if linha else None


def guardados() -> list[dict]:
    with connect() as conn:
        return [_publico(l) for l in conn.execute("SELECT * FROM credito_relatorios ORDER BY mes DESC")]


def _publico(linha) -> dict:
    return {"mes": linha["mes"], "gerado_em": linha["gerado_em"], "usuario": linha["usuario"],
            "arquivo": linha["arquivo"], "totais": json.loads(linha["totais_json"])}


def arquivo_guardado(mes: str) -> Path | None:
    info = guardado(mes)
    caminho = pasta() / info["arquivo"] if info else None
    return caminho if caminho and caminho.exists() else None


def entregar_se_devido(hoje: date | None = None, hoteis_rede: list[str] | None = None) -> str | None:
    """A partir do dia 10, gera (uma vez) o relatório do mês anterior. Devolve o mês gerado."""
    hoje = hoje or date.today()
    if hoje.day < DIA_ENTREGA:
        return None
    mes = mes_anterior(hoje)
    if guardado(mes):
        return None
    # Mês que terminou antes de o Crédito começar a registrar: não há o que entregar.
    with connect() as conn:
        registrava = conn.execute("SELECT 1 FROM credito_acompanhamento WHERE identificada_em <= ? LIMIT 1",
                                  (periodo_do_mes(mes)[1].isoformat() + "T23:59:59",)).fetchone()
    if not registrava:
        return None
    gerar(mes, "Automático", hoteis_rede)
    return mes
