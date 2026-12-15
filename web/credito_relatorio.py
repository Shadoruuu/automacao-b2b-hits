"""Relatório mensal do Crédito (pedido de 2026-12-15).

Todo dia 10 sai o relatório do mês anterior (pela data de check-in): de todas
as reservas que o Crédito identificou sem crédito ou com crédito parcial,
quantas foram cobradas pela equipe ("Já cobrei") ou apareceram pagas no HITS
antes do check-in, quantas ficaram com cartão inválido e quantas não foram
cobradas. O arquivo fica guardado (data/relatorios/credito) e é baixado pela tela.

- acompanhar(): chamado a cada coleta; guarda em `credito_acompanhamento`
  cada reserva identificada, quando foi vista paga e quando saiu da lista
  (cancelada, faturada, mudou de canal...). Não faz requisição nenhuma ao HITS.
- A planilha tem fórmulas: o "Diário", o "Por hotel" e o "Resumo" contam a
  aba "Reservas". Se precisar preencher à mão, basta digitar as reservas na
  aba "Reservas" (o Resultado tem lista), ou digitar os números direto no
  "Diário"; os totais e percentuais se refazem sozinhos.
"""
from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date, datetime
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


def dados(mes: str) -> dict:
    """Reservas do mês (check-in) com o resultado de cada uma, por dia e por hotel."""
    inicio, fim = periodo_do_mes(mes)
    with connect() as conn:
        reservas = [dict(l) for l in conn.execute(
            "SELECT * FROM credito_acompanhamento WHERE check_in BETWEEN ? AND ? "
            "ORDER BY check_in, hotel, hospede", (inicio.isoformat(), fim.isoformat()))]
        marcas: dict[tuple, dict] = {}
        for l in conn.execute("SELECT * FROM credito_marcas WHERE ativa=1 ORDER BY id"):
            marcas[(l["hotel"], l["voucher"], l["tipo"])] = dict(l)
    linhas = []
    for r in reservas:
        if not regras.considerada(r["canal"], r["empresa"]):
            continue
        cobrada = marcas.get((r["hotel"], r["voucher"], "cobrado"))
        invalida = marcas.get((r["hotel"], r["voucher"], "cartao_invalido"))
        marca = cobrada or invalida
        linhas.append({**r, "resultado": resultado(r, cobrada, invalida),
                       "marcado_por": marca["usuario"] if marca else None,
                       "marcado_em": marca["marcada_em"] if marca else None})
    dias = []
    for numero in range(1, fim.day + 1):
        dia = date(inicio.year, inicio.month, numero).isoformat()
        dias.append({"dia": dia, **_totais([l for l in linhas if l["check_in"] == dia])})
    hoteis = sorted({l["hotel"] for l in linhas})
    return {"mes": mes, "inicio": inicio.isoformat(), "fim": fim.isoformat(), "reservas": linhas,
            "dias": dias, "hoteis": [{"hotel": h, **_totais([l for l in linhas if l["hotel"] == h])}
                                     for h in hoteis],
            "totais": _totais(linhas)}


# ------------------------------------------------------------------ planilha
COLUNAS_CONTA = ("Identificadas", COBRADA, PAGA, TARDE, INVALIDO, NAO_COBRADA,
                 "Cobradas ou pagas antes do check-in", "% antes do check-in")
LINHAS_RESERVAS = 2000   # linhas com a lista de Resultado na aba Reservas (preenchimento à mão)


def planilha(mes: str, conteudo: dict | None = None, hoteis_rede: list[str] | None = None) -> bytes:
    """Excel do mês. Sem `conteudo`, sai em branco (para preencher à mão)."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    inicio, fim = periodo_do_mes(mes)
    reservas = (conteudo or {}).get("reservas", [])
    titulo = f"Crédito — {inicio:%m/%Y}"
    negrito, cabecalho = Font(bold=True), PatternFill("solid", fgColor="DDE7F0")

    def cabecalhos(ws, linha: int, nomes) -> None:
        for col, nome in enumerate(nomes, 1):
            c = ws.cell(linha, col, nome)
            c.font, c.fill = negrito, cabecalho
            c.alignment = Alignment(wrap_text=True, vertical="center")

    wb = Workbook()
    resumo = wb.active
    resumo.title = "Resumo"
    diario = wb.create_sheet("Diário")
    por_hotel = wb.create_sheet("Por hotel")
    aba = wb.create_sheet("Reservas")

    # ---- Reservas: uma linha por reserva; é daqui que as outras abas contam.
    cabecalhos(aba, 1, ("Check-in", "Hotel", "Voucher", "Localizador", "Hóspede", "Empresa", "Valor",
                        "Resultado", "Marcado por", "Marcado em", "Identificada em"))
    for i, r in enumerate(reservas, 2):
        aba.cell(i, 1, date.fromisoformat(r["check_in"]))
        for col, chave in enumerate(("hotel", "voucher", "localizador", "hospede", "empresa"), 2):
            aba.cell(i, col, r.get(chave) or "")
        aba.cell(i, 7, float(r["valor"]) if r.get("valor") is not None else None)
        aba.cell(i, 8, r["resultado"])
        aba.cell(i, 9, r.get("marcado_por") or "")
        aba.cell(i, 10, datetime.fromisoformat(r["marcado_em"]) if r.get("marcado_em") else None)
        aba.cell(i, 11, datetime.fromisoformat(r["identificada_em"]) if r.get("identificada_em") else None)
    ultima = max(LINHAS_RESERVAS, len(reservas) + 200)
    for linha in range(2, ultima + 1):
        aba.cell(linha, 1).number_format = "DD/MM/YYYY"
        aba.cell(linha, 7).number_format = '"R$" #,##0.00'
        aba.cell(linha, 10).number_format = "DD/MM/YYYY HH:MM"
        aba.cell(linha, 11).number_format = "DD/MM/YYYY HH:MM"
    lista = DataValidation(type="list", formula1='"' + ",".join(RESULTADOS) + '"', allow_blank=True,
                           showErrorMessage=True, errorTitle="Resultado",
                           error="Escolha um resultado da lista.")
    aba.add_data_validation(lista)
    lista.add(f"H2:H{ultima}")
    for col, largura in enumerate((12, 30, 12, 16, 30, 30, 12, 24, 16, 17, 17), 1):
        aba.column_dimensions[get_column_letter(col)].width = largura
    aba.freeze_panes = "A2"

    def contas(ws, linha: int, criterio: str) -> None:
        """B..I da linha: contam a aba Reservas pelo critério (data ou hotel)."""
        def conta(resultado_txt: str | None = None) -> str:
            extra = f',Reservas!$H:$H,"{resultado_txt}"' if resultado_txt else ',Reservas!$H:$H,"<>"'
            return f"COUNTIFS({criterio}{extra})"
        # Linha sem dia/hotel na coluna A (preenchimento à mão) conta zero.
        def se_tem(formula: str) -> str:
            return f'=IF($A{linha}="",0,{formula})'
        ws.cell(linha, 2, se_tem(f"{conta()}-{conta(SAIU)}"))
        for col, nome in enumerate((COBRADA, PAGA, TARDE, INVALIDO), 3):
            ws.cell(linha, col, se_tem(conta(nome)))
        ws.cell(linha, 7, f"=MAX(0,B{linha}-C{linha}-D{linha}-E{linha}-F{linha})")
        ws.cell(linha, 8, f"=C{linha}+D{linha}")
        ws.cell(linha, 9, f'=IF(B{linha}>0,H{linha}/B{linha},"")').number_format = "0.0%"

    # ---- Diário: um dia por linha (o mês inteiro, mesmo sem reservas).
    diario["A1"], diario["A1"].font = f"{titulo}: por dia de check-in", Font(bold=True, size=13)
    diario["A2"] = ("Conta a aba Reservas. Para preencher à mão sem a lista de reservas, digite os números "
                    "por cima das colunas B a F; \"Não cobradas\" e o percentual se refazem.")
    cabecalhos(diario, 4, ("Dia", *COLUNAS_CONTA))
    primeira_dia = 5
    for i in range(fim.day):
        linha = primeira_dia + i
        diario.cell(linha, 1, date(inicio.year, inicio.month, i + 1)).number_format = "DD/MM/YYYY"
        contas(diario, linha, f"Reservas!$A:$A,$A{linha}")
    ultima_dia = primeira_dia + fim.day - 1
    total_dia = ultima_dia + 1
    diario.cell(total_dia, 1, "Total").font = negrito
    for col in range(2, 9):
        letra = get_column_letter(col)
        diario.cell(total_dia, col, f"=SUM({letra}{primeira_dia}:{letra}{ultima_dia})").font = negrito
    diario.cell(total_dia, 9, f'=IF(B{total_dia}>0,H{total_dia}/B{total_dia},"")').number_format = "0.0%"
    for col, largura in enumerate((12, 13, 11, 13, 13, 13, 13, 16, 13), 1):
        diario.column_dimensions[get_column_letter(col)].width = largura
    diario.freeze_panes = "B5"
    grafico = BarChart()
    grafico.type, grafico.grouping, grafico.overlap = "col", "stacked", 100
    grafico.title = "Reservas identificadas por dia de check-in"
    grafico.y_axis.title, grafico.x_axis.title = "Reservas", "Dia"
    for col in (3, 4, 5, 6, 7):
        grafico.add_data(Reference(diario, min_col=col, min_row=4, max_row=ultima_dia), titles_from_data=True)
    grafico.set_categories(Reference(diario, min_col=1, min_row=primeira_dia, max_row=ultima_dia))
    grafico.width, grafico.height = 26, 10
    diario.add_chart(grafico, "K4")

    # ---- Por hotel: os hotéis da rede (e qualquer outro com reserva no mês).
    hoteis = list(dict.fromkeys([*(hoteis_rede or []), *sorted({r["hotel"] for r in reservas})]))
    por_hotel["A1"], por_hotel["A1"].font = f"{titulo}: por hotel", Font(bold=True, size=13)
    cabecalhos(por_hotel, 3, ("Hotel", *COLUNAS_CONTA))
    for i, hotel in enumerate(hoteis or [""] * 25):
        linha = 4 + i
        por_hotel.cell(linha, 1, hotel)
        contas(por_hotel, linha, f"Reservas!$B:$B,$A{linha}")
    total_hotel = 4 + max(len(hoteis), 25 if not hoteis else 0)
    por_hotel.cell(total_hotel, 1, "Total").font = negrito
    for col in range(2, 9):
        letra = get_column_letter(col)
        por_hotel.cell(total_hotel, col, f"=SUM({letra}4:{letra}{total_hotel - 1})").font = negrito
    por_hotel.cell(total_hotel, 9, f'=IF(B{total_hotel}>0,H{total_hotel}/B{total_hotel},"")').number_format = "0.0%"
    por_hotel.column_dimensions["A"].width = 34
    for col in range(2, 10):
        por_hotel.column_dimensions[get_column_letter(col)].width = 14
    por_hotel.freeze_panes = "B4"

    # ---- Resumo: o fluxo do mês, tirado dos totais do Diário.
    resumo["A1"], resumo["A1"].font = f"Relatório do {titulo}", Font(bold=True, size=14)
    resumo["A2"] = f"Reservas com check-in de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}."
    resumo["A3"] = (f"Gerado em {datetime.now():%d/%m/%Y %H:%M}." if conteudo is not None
                    else "Planilha em branco para preencher à mão.")
    cabecalhos(resumo, 5, ("Fluxo", "Reservas", "% das identificadas"))
    d = "'Diário'!"
    fluxo = (("Identificadas pelo Crédito (sem crédito ou parcial)", "B"),
             ("Cobradas pela equipe antes do check-in", "C"),
             ("Pagas no HITS antes do check-in", "D"),
             ("Cobradas ou pagas antes do check-in", "H"),
             ("Cobradas depois do check-in", "E"),
             ("Cartão inválido", "F"),
             ("Não cobradas", "G"))
    for i, (rotulo, letra) in enumerate(fluxo, 6):
        resumo.cell(i, 1, rotulo)
        resumo.cell(i, 2, f"={d}{letra}{total_dia}")
        if letra != "B":
            resumo.cell(i, 3, f'=IF($B$6>0,B{i}/$B$6,"")').number_format = "0.0%"
    for celula in ("A9", "B9", "C9"):
        resumo[celula].font = negrito
    linha_saiu = 6 + len(fluxo) + 1
    resumo.cell(linha_saiu, 1, "Saíram da lista antes do check-in (canceladas, faturadas…), fora da conta")
    resumo.cell(linha_saiu, 2, f'=COUNTIFS(Reservas!$H:$H,"{SAIU}")')
    notas = (
        "Como ler: \"Identificadas\" são as reservas confirmadas que o Crédito achou sem crédito ou com crédito "
        "parcial; não entram grupo, faturadas, Central de Reservas, recepção, balcão e walk-in.",
        "\"Cobrada\" = alguém marcou \"Já cobrei\" até o dia do check-in. \"Paga no HITS\" = uma coleta viu o "
        "crédito total lançado até o dia do check-in (só aparece se alguém coletou nesse intervalo).",
        "Preencher à mão: digite as reservas na aba Reservas (Resultado pela lista) ou os números no Diário; "
        "o Resumo e o Por hotel se refazem sozinhos.",
    )
    for i, nota in enumerate(notas, linha_saiu + 2):
        resumo.cell(i, 1, nota).alignment = Alignment(wrap_text=True, vertical="top")
        resumo.merge_cells(start_row=i, start_column=1, end_row=i, end_column=3)
        resumo.row_dimensions[i].height = 45
    resumo.column_dimensions["A"].width = 62
    resumo.column_dimensions["B"].width = 12
    resumo.column_dimensions["C"].width = 20

    saida = BytesIO()
    wb.save(saida)
    return saida.getvalue()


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
