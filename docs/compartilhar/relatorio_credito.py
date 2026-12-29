"""Relatório do Crédito, portátil: coleta → acompanhamento → marcas → Excel (com aba Gráficos) e PDFs.

Extraído do projeto automacao-b2b (Tri Hotéis) em 23/12/2026 para ser levado a outro projeto
parecido, que já acessa a API do HITS por chave. Este arquivo funciona sozinho: banco SQLite
próprio, sem servidor web e sem navegador. Dependências: openpyxl (Excel); playwright, só para
os PDFs (`playwright install chromium`).

Teste rápido, sem HITS nenhum (gera dados de exemplo):
    python relatorio_credito.py --demo exemplo.xlsx     → o Excel
    python relatorio_credito.py --servir                → as telas em http://127.0.0.1:8770/credito/relatorios
                                                          (precisa de fastapi e uvicorn)


1. O QUE ELE FAZ
================
O "Crédito" acompanha as reservas confirmadas dos canais com cartão virtual (Booking, Expedia,
Decolar, EZ Link, Canal TMC, Kombie, HRS e o motor de reservas) que o HITS mostra SEM crédito ou com
crédito PARCIAL. A equipe cobra o cartão e marca na tela:
  - "Já cobrei"               → marcar(..., "cobrado")
  - "Cobrado pela recepção"    → marcar(..., "cobrado", recepcao=True)
  - "Cartão inválido"          → marcar(..., "cartao_invalido")
  - "Desfazer"                 → desfazer(...)
A recepção também pode lançar só a quantidade que cobrou num dia (lancar_recepcao).

O relatório conta de DUAS formas:
  - pelo CHECK-IN: das reservas que entraram para cobrar com check-in no período, o que aconteceu
    com cada uma até o check-in: Cobrada, Paga no HITS, Cobrada após o check-in, Cartão inválido,
    Não cobrada, ou Saiu da lista (cancelada, faturada, trocou de canal; fica fora da conta);
  - pelo DIA DA COBRANÇA: cada marca conta no dia em que foi feita, seja qual for o check-in
    (no dia 15 cobrei reservas do dia 31: contam como cobradas no dia 15); por membro da equipe;
    e a recepção (marcas "pela recepção" + lançamentos) numa linha própria.

Saídas:
  - planilha_periodo(inicio, fim, dados_periodo(inicio, fim)) → bytes do .xlsx. Abas: Resumo,
    Gráficos, Por check-in, Por dia da cobrança, Equipe, Por hotel, Reservas, Cobranças,
    Recepção. As abas de conta são FÓRMULAS sobre as de dados: corrigir ou digitar linhas em
    Reservas, Cobranças e Recepção refaz totais, percentuais e gráficos.
  - Aba Gráficos: indicadores (entraram para cobrar, % cobradas ou pagas antes do check-in,
    valor garantido, valor ainda sem cobrança, cobranças no período, antecedência média, dia
    com mais cobranças, cartões inválidos, recepção marcada/lançada e valor da recepção) e gráficos de: valor por resultado; cobranças por dia
    (equipe × recepção); equipe × recepção (pizza); dias entre a cobrança e o check-in; por
    canal (entraram × cobradas, com %); % antes do check-in por hotel; por dia da semana.
  - graficos(dados_periodo(inicio, fim)) → os mesmos números da aba Gráficos, em JSON, para
                                          desenhar os gráficos numa tela (no projeto de origem, a tela
                                          Crédito › Gráficos: indicadores e 8 gráficos em SVG).
  - pdf_do_dia(dia)                     → "COBRANÇAS - DD_MM.pdf", no modelo da equipe.
  - pdf_da_situacao(inicio, fim, quais) → cobradas e/ou não cobradas do período
                                          (quais = "todas" | "cobradas" | "nao_cobradas").
  - entregar_se_devido()                → a partir do dia 10, gera e guarda o do mês anterior.
  - criar_rotas(...)                    → as TELAS, prontas (FastAPI): "Relatórios" (período, Excel,
                                          planilha em branco, guardar o mês, PDF de cobradas e não
                                          cobradas, PDF das cobranças do dia, cartões com os totais,
                                          lançamento da recepção, tabelas por membro da equipe, por dia
                                          da cobrança e por dia do check-in, relatórios guardados) e
                                          "Gráficos" (indicadores e 8 gráficos em SVG, nos tons do
                                          laranja, tema claro e escuro, celular). Página única, sem
                                          arquivos à parte: HTML, CSS e JS estão em PAGINA, no fim.


2. COMO ENCAIXAR NO OUTRO PROJETO
=================================
a) Na subida do sistema: criar_tabelas(). O banco é RELATORIO_CREDITO_DB (padrão credito.db);
   pode ser o mesmo SQLite do projeto (as tabelas começam com credito_).

b) A leitura do HITS. A coleta precisa de um objeto com dois métodos:
       reservas_por_checkin(hotel, inicio, fim) -> list[dict]   (itens crus da API)
       resumo_credito(hotel, voucher) -> {"observacao", "empresa", "valor_pago"}
   ApiPorChave (abaixo) já faz os dois: só recebe uma função `get(caminho, codigo_do_hotel)` que
   chama a API com a SUA chave e devolve o JSON. Endpoints (só leitura), como mapeados ao vivo:
       GET api/Reservation?&Status[]=1&Status[]=2&Status[]=3&Status[]=4
           &CheckInStartDate=AAAA-MM-DD&CheckInEndDate=AAAA-MM-DD     (lista; corta em 150)
       GET api/Reservation/<voucher>      (detalhe: NoteTypes[].Note, GroupedRooms[].ResRooms[].Note,
                                           Company.CompanyName, Credits[].Value)
   O hotel vai no cabeçalho x-api-property-code. Lições que custaram caro:
     - SEMPRE mande Accept-Language: pt-BR. Sem isso a API responde em inglês ("None", "Full",
       "Confirmed", "YES") — as regras aceitam os dois, e há uma trava (ErroSistema) que não
       deixa um hotel ser zerado se a situação do crédito vier ilegível.
     - A lista traz uma linha por quarto: a reserva entra uma vez (pelo voucher).
     - Não leia o detalhe de toda reserva: o detalhe fica guardado (credito_detalhes) e só é lido
       de novo se a reserva é nova, virou parcial ou a leitura tem mais de 7 dias.
   Se o seu acesso por chave tiver endpoints com outros nomes, troque só ApiPorChave: o resto
   espera os campos IdReservation, Status/StatusDesc, IsGroup, CreditStateDesc, CheckIn,
   CheckOut, Amount, MainGuest, SalesChannelName, IdReservationChannelManager.

c) Rodar a coleta (quando alguém clicar, ou agendado):
       resultado = coletar_e_registrar(ApiPorChave(get, codigos), hoteis, "2026-12-01", "2026-12-31")
   Ela grava a lista atual (credito_reservas) e o acompanhamento (credito_acompanhamento:
   quando a reserva entrou para cobrar, quando apareceu paga, quando saiu da lista). Só um hotel
   que respondeu tem as linhas trocadas: hotel que falhou fica como estava.

d) Na tela: listar(hoje) devolve as reservas com as marcas e o "cobrar_agora" (check-in de hoje
   a 3 dias, sem crédito ou parcial, sem "Já cobrei"). Botões → marcar / desfazer. A marca fica
   em credito_marcas, presa a (hotel, voucher): uma coleta nova NÃO apaga marca nenhuma.
   marcar() devolve a "linha" ("CRÉDITO COBRADO - 15/12/2026 - Nome", "... PELA RECEPÇÃO ...",
   "CARTÃO INVÁLIDO - ...") caso você queira anotá-la no HITS; este arquivo não escreve no HITS.

e) As telas: app.include_router(criar_rotas(usuario_atual=<sua dependência de login, que devolve
   o nome>, hoteis_da_rede=<função com os nomes dos hotéis>)) e abra /credito/relatorios.
   As rotas ficam em /credito/api/... (relatorio, relatorio/extrair, relatorio/situacao,
   cobrancas/pdf, recepcao, relatorio/gerar, relatorio/arquivo). Sem FastAPI, use as funções
   direto: planilha_periodo, pdf_do_dia, pdf_da_situacao, dados_periodo + graficos (JSON).
   Para o relatório do mês sair sozinho, chame entregar_se_devido() uma vez por dia.


3. REGRAS QUE VALE SABER
========================
- Entra no Crédito: confirmada (Status 1), não é grupo, canal da lista CANAIS_CREDITO (ou motor
  de reservas com o nome de um hotel "TRI HOTEL..." na empresa), não é Central de Reservas,
  Recepção, Balcão nem Walk-in (no canal OU na empresa), e não é faturada (a observação da
  reserva diz FATURAR/FATURADO/FATURADA). Variáveis de ambiente CREDITO_CANAIS,
  CREDITO_CANAIS_FORA e CREDITO_EMPRESAS_MOTOR ajustam as listas.
- "Paga no HITS": uma coleta viu o crédito total até o dia do check-in.
- "Já cobrei" numa reserva que já veio paga entra no acompanhamento como cobrada.
- PARCIAL: reserva com crédito parcial sai com "PARCIAL" na observação (Excel e PDFs).
- O Excel compara textos sem diferenciar maiúsculas: no gráfico por canal, "BOOKING" e
  "Booking" são o mesmo canal.

Daqui para baixo é o código do projeto de origem, copiado como está (regras da coleta, coleta
e relatório), mais o que ele pegava do resto do sistema: banco, log, marcas e leitura do HITS.
"""
from __future__ import annotations

import calendar
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html import escape
from io import BytesIO
from pathlib import Path

log = logging.getLogger("relatorio_credito")

DB_PATH = Path(os.environ.get("RELATORIO_CREDITO_DB", "credito.db"))
PASTA_RELATORIOS = Path(os.environ.get("RELATORIO_CREDITO_PASTA", "relatorios/credito"))


# ====================================================================== banco
@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def registrar_log(tipo: str, detalhe: str, **onde) -> None:
    """No projeto de origem vai para a aba Log; aqui, para o logging. Troque pelo log do seu sistema."""
    log.info("[%s] %s %s", tipo, detalhe, {k: v for k, v in onde.items() if v} or "")


def criar_tabelas() -> None:
    with connect() as conn:
        conn.executescript("""
        -- Lista atual: a coleta de um hotel substitui as linhas dele.
        CREATE TABLE IF NOT EXISTS credito_reservas (
            hotel TEXT NOT NULL, voucher TEXT NOT NULL, localizador TEXT, hospede TEXT, empresa TEXT,
            canal TEXT, check_in TEXT, check_out TEXT, valor REAL, valor_pago REAL,
            situacao TEXT NOT NULL, coletado_em TEXT NOT NULL,
            PRIMARY KEY (hotel, voucher));
        -- Marcas da equipe. A marca guarda o retrato da reserva (relatório de cobranças).
        CREATE TABLE IF NOT EXISTS credito_marcas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hotel TEXT NOT NULL, voucher TEXT NOT NULL,
            tipo TEXT NOT NULL CHECK(tipo IN ('cobrado', 'cartao_invalido')),
            linha TEXT NOT NULL, usuario TEXT NOT NULL, marcada_em TEXT NOT NULL,
            ativa INTEGER NOT NULL DEFAULT 1, desfeita_por TEXT, desfeita_em TEXT,
            hospede TEXT, empresa TEXT, check_in TEXT, valor REAL, situacao TEXT,
            recepcao INTEGER NOT NULL DEFAULT 0);
        -- Detalhe já lido de cada reserva: a coleta só lê de novo quando precisa.
        CREATE TABLE IF NOT EXISTS credito_detalhes (
            hotel TEXT NOT NULL, voucher TEXT NOT NULL, faturada INTEGER NOT NULL, empresa TEXT,
            valor_pago REAL, situacao TEXT, lido_em TEXT NOT NULL,
            PRIMARY KEY (hotel, voucher));
        -- Toda reserva que já entrou para cobrar, mesmo depois de sair da lista.
        CREATE TABLE IF NOT EXISTS credito_acompanhamento (
            hotel TEXT NOT NULL, voucher TEXT NOT NULL, localizador TEXT, hospede TEXT, empresa TEXT,
            canal TEXT, check_in TEXT, valor REAL, identificada_em TEXT NOT NULL,
            situacao_inicial TEXT NOT NULL, situacao TEXT NOT NULL, paga_em TEXT, fora_em TEXT,
            atualizado_em TEXT NOT NULL,
            PRIMARY KEY (hotel, voucher));
        CREATE INDEX IF NOT EXISTS credito_acompanhamento_check_in ON credito_acompanhamento(check_in);
        CREATE TABLE IF NOT EXISTS credito_relatorios (
            mes TEXT PRIMARY KEY, gerado_em TEXT NOT NULL, usuario TEXT, arquivo TEXT NOT NULL,
            totais_json TEXT NOT NULL);
        -- Quantas reservas a recepção cobrou num dia (lançado na tela).
        CREATE TABLE IF NOT EXISTS credito_recepcao (
            id INTEGER PRIMARY KEY AUTOINCREMENT, dia TEXT NOT NULL, hotel TEXT,
            quantidade INTEGER NOT NULL CHECK(quantidade > 0), valor REAL, observacao TEXT,
            usuario TEXT NOT NULL, lancada_em TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS credito_recepcao_dia ON credito_recepcao(dia);
        CREATE INDEX IF NOT EXISTS credito_marcas_reserva ON credito_marcas(hotel, voucher, tipo, ativa);
        """)


class ErroTemporario(Exception):
    """HITS lento, fora do ar: vale tentar de novo."""


class ErroSistema(Exception):
    """Resposta que não faz sentido: não adianta repetir."""



# ===================================================== regras da coleta
SITUACOES = ("sem_credito", "parcial", "paga")
A_COBRAR = ("sem_credito", "parcial")
# "Cobrar agora": check-in de hoje até daqui a 3 dias.
DIAS_COBRAR_AGORA = 3
DIAS_PADRAO = 3   # 2026-12-15: o mesmo período de "Cobrar agora" (antes 15)
DIAS_MAXIMO = 60

TIPOS_MARCA_HITS = {"cobrado": "CRÉDITO COBRADO", "cartao_invalido": "CARTÃO INVÁLIDO"}


def sem_acento(texto) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(c))


def situacao_credito(texto) -> str | None:
    """CreditStateDesc do HITS -> 'sem_credito' | 'parcial' | 'paga' (None se desconhecido)."""
    # Também em inglês: sem o idioma pedido, a API responde "None", "Partially",
    # "Full" (achado ao vivo em 2026-12-15).
    t = sem_acento(texto).strip().casefold()
    if t in {"nenhum", "nenhuma", "sem credito", "none"}:
        return "sem_credito"
    if t.startswith("parcial") or t.startswith("partial"):
        return "parcial"
    if t in {"total", "integral", "pago", "paga", "full", "paid"}:
        return "paga"
    return None


def e_grupo(item: dict) -> bool:
    valor = item.get("IsGroup")
    if isinstance(valor, bool):
        return valor
    return sem_acento(valor).strip().casefold() in {"sim", "s", "true", "1", "yes", "y"}


def confirmada(item: dict) -> bool:
    if str(item.get("Status") or "").strip() == "1":
        return True
    return sem_acento(item.get("StatusDesc")).strip().casefold().startswith(("confirmad", "confirmed"))


def faturada(observacao: str) -> bool:
    """A observação da reserva diz que ela é faturada (FATURAR / FATURADO / FATURADA)."""
    return bool(re.search(r"\bFATURA(R|DO|DA)\b", sem_acento(observacao).upper()))


def _data(texto) -> str | None:
    """'2026-12-15T00:00:00' / '15/12/2026' -> '2026-12-15'."""
    t = str(texto or "")
    if re.match(r"\d{4}-\d{2}-\d{2}", t):
        return t[:10]
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", t)
    return f"{m[3]}-{m[2]}-{m[1]}" if m else None


def _numero(valor) -> float:
    try:
        return round(float(valor or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _primeiro(item: dict, *chaves) -> str:
    for chave in chaves:
        valor = item.get(chave)
        if isinstance(valor, dict):
            valor = valor.get("CompanyName") or valor.get("Name")
        if valor not in (None, ""):
            return " ".join(str(valor).split())
    return ""


def item_da_lista(item: dict, hotel: str) -> dict:
    """Uma linha da lista do HITS no formato do Crédito."""
    return {
        "hotel": hotel,
        "voucher": str(item.get("IdReservation") or item.get("Voucher") or "").strip(),
        "localizador": _primeiro(item, "IdReservationChannelManager"),
        "hospede": _primeiro(item, "MainGuest"),
        # O nome da empresa na lista não foi mapeado ao vivo: tenta os nomes
        # prováveis e, para as reservas a cobrar, a coleta completa com o
        # detalhe da reserva (Company.CompanyName).
        "empresa": _primeiro(item, "CompanyName", "Company", "CompanyTradeName", "EntityName"),
        "canal": _primeiro(item, "SalesChannelName"),
        "check_in": _data(item.get("CheckIn")),
        "check_out": _data(item.get("CheckOut")),
        "valor": _numero(item.get("Amount")),
        "situacao": situacao_credito(item.get("CreditStateDesc")),
    }


# Pedidos de 2026-12-15: o Crédito é das reservas cobradas com crédito (cartão
# virtual dos canais). Não entram as da CENTRAL DE RESERVAS nem as da
# RECEPÇÃO, BALCÃO ou WALK-IN — no canal (SalesChannelName) OU na empresa da
# reserva. Compara sem acento, maiúscula, espaço nem hífen ("Walk in" = "WALK-IN"),
# por trecho. CREDITO_CANAIS_FORA no .env acrescenta outros, separados por vírgula.
CANAIS_FORA = ("CENTRAL DE RESERVA", "RECEPCAO", "BALCAO", "WALK-IN")


def _compacto(texto) -> str:
    return re.sub(r"[^A-Z0-9]", "", sem_acento(texto).upper())


def canais_fora() -> tuple[str, ...]:
    extras = os.environ.get("CREDITO_CANAIS_FORA", "").split(",")
    return tuple(c for c in (_compacto(t) for t in (*CANAIS_FORA, *extras)) if c)


def canal_fora(*textos) -> bool:
    """Algum dos textos (canal, empresa) é da Central, recepção, balcão ou walk-in?"""
    trechos = canais_fora()
    return any(t and any(trecho in t for trecho in trechos) for t in (_compacto(x) for x in textos))


# Pedido de 2026-12-15: o Crédito SÓ considera estes canais de venda
# (SalesChannelName, comparado como em canal_fora: sem acento, espaço nem
# hífen, por trecho). CREDITO_CANAIS no .env, separado por vírgula, troca a lista.
CANAIS_CREDITO = ("BOOKING", "EXPEDIA", "DECOLAR", "EZ LINK", "CANAL TMC", "KOMBIE", "HRS")
# Motor de reservas: o HITS traz canal "MOTOR DE RESERVAS" e o nome do hotel na
# empresa ("TRI HOTEL CANELA", "TRI HOTEL E FLAT CAXIAS"...). Só entram as que
# têm o nome de um hotel; no mesmo canal aparecem "WHATSAPP CENTRAL",
# "TRANSFÊRENCIA ENTRE UNIDADES" etc., que ficam de fora. A empresa vale se
# começa com um destes trechos; CREDITO_EMPRESAS_MOTOR acrescenta outras grafias.
CANAL_MOTOR = "MOTOR DE RESERVA"
EMPRESAS_MOTOR = ("TRI HOTEL",)


def _lista_env(nome: str, padrao: tuple[str, ...], substitui: bool) -> tuple[str, ...]:
    extras = [t for t in os.environ.get(nome, "").split(",") if t.strip()]
    textos = extras if (substitui and extras) else [*padrao, *extras]
    return tuple(c for c in (_compacto(t) for t in textos) if c)


def tipo_do_canal(canal) -> str | None:
    """'canal' (da lista), 'motor' (motor de reservas) ou None (não entra)."""
    texto = _compacto(canal)
    if not texto:
        return None
    if _compacto(CANAL_MOTOR) in texto:
        return "motor"
    return "canal" if any(c in texto for c in _lista_env("CREDITO_CANAIS", CANAIS_CREDITO, True)) else None


def empresa_do_motor(empresa) -> bool:
    """A empresa é o nome de um hotel da rede (reserva feita no motor)?"""
    texto = _compacto(empresa)
    return bool(texto) and any(texto.startswith(p) for p in _lista_env("CREDITO_EMPRESAS_MOTOR", EMPRESAS_MOTOR, False))


def canal_considerado(canal, empresa=None) -> bool:
    """Canal da lista, ou motor de reservas com o nome do hotel na empresa.
    Do motor sem empresa conhecida (reserva paga, cujo detalhe não é lido) entra."""
    tipo = tipo_do_canal(canal)
    if tipo == "motor":
        return not _compacto(empresa) or empresa_do_motor(empresa)
    return tipo == "canal"


def considerada(canal, empresa) -> bool:
    """Uma reserva já guardada entra no Crédito? (tela e relatório: a regra vale
    na hora, sem esperar a próxima coleta.)"""
    return not canal_fora(canal, empresa) and canal_considerado(canal, empresa)


def entra_no_credito(item: dict) -> str | None:
    """Motivo para a reserva NÃO entrar no Crédito, ou None se entra
    (a faturada só se sabe depois, pela observação)."""
    if not confirmada(item):
        return "nao_confirmada"
    if e_grupo(item):
        return "grupo"
    if canal_fora(item.get("SalesChannelName"), _primeiro(item, "CompanyName", "Company", "CompanyTradeName",
                                                          "EntityName")):
        return "canal_fora"
    if not tipo_do_canal(item.get("SalesChannelName")):
        return "canal_nao_considerado"
    if situacao_credito(item.get("CreditStateDesc")) is None:
        return "credito_desconhecido"
    return None


# O detalhe da reserva (faturada? empresa? quanto foi pago?) fica guardado e só
# é lido de novo depois disto (pedido de 2026-12-15: o mínimo de requisições).
DIAS_DETALHE_VALIDO = 7


def precisa_ler_detalhe(guardado: dict | None, situacao: str, hoje: date | None = None) -> bool:
    """Ler a reserva no HITS? Só se nunca foi lida, se virou parcial desde a
    última leitura (o valor pago mudou) ou se a leitura tem mais de 7 dias."""
    if not guardado:
        return True
    if situacao == "parcial" and guardado.get("situacao") != "parcial":
        return True
    lido = str(guardado.get("lido_em") or "")[:10]
    limite = ((hoje or date.today()) - timedelta(days=DIAS_DETALHE_VALIDO)).isoformat()
    return not lido or lido < limite


def periodo_da_coleta(dias: int | None, hoje: date | None = None) -> tuple[str, str]:
    """Check-in de hoje até hoje + `dias` (1 a 60)."""
    hoje = hoje or date.today()
    dias = DIAS_PADRAO if dias is None else dias
    if not 1 <= dias <= DIAS_MAXIMO:
        raise ValueError(f"O período de check-in vai de 1 a {DIAS_MAXIMO} dias.")
    return hoje.isoformat(), (hoje + timedelta(days=dias)).isoformat()


def cobrar_agora(reserva: dict, cobrada: bool, hoje: date | None = None) -> bool:
    """Check-in nos próximos 3 dias, sem crédito ou parcial, e ninguém marcou "Já cobrei"."""
    hoje = hoje or date.today()
    if cobrada or reserva.get("situacao") not in A_COBRAR or not reserva.get("check_in"):
        return False
    return hoje.isoformat() <= reserva["check_in"] <= (hoje + timedelta(days=DIAS_COBRAR_AGORA)).isoformat()


def linha_observacao(tipo: str, quando: date, nome: str, recepcao: bool = False) -> str:
    """Linha que vai na Observação Recepção: 'CRÉDITO COBRADO - 15/12/2026 - Nome'
    ('CRÉDITO COBRADO PELA RECEPÇÃO - ...' quando foi a recepção que cobrou)."""
    if tipo not in TIPOS_MARCA_HITS:
        raise ValueError(f"Marca desconhecida: {tipo}")
    nome = " ".join(str(nome or "").split())
    if not nome:
        raise ValueError("Falta o nome de quem marcou.")
    rotulo = TIPOS_MARCA_HITS[tipo] + (" PELA RECEPÇÃO" if recepcao and tipo == "cobrado" else "")
    return f"{rotulo} - {quando.strftime('%d/%m/%Y')} - {nome}"


# ================================================================ coleta
TENTATIVAS = 2
ESPERA_S = 60


@dataclass
class ResultadoColeta:
    reservas: list[dict] = field(default_factory=list)
    hoteis_ok: list[str] = field(default_factory=list)
    hoteis_falha: dict[str, str] = field(default_factory=dict)
    fora: dict[str, int] = field(default_factory=dict)   # motivo -> quantas não entraram
    interrompida: bool = False
    detalhes_lidos: dict[tuple, dict] = field(default_factory=dict)   # (hotel, voucher) -> detalhe lido agora
    detalhes_reaproveitados: int = 0


def _coletar_hotel(api, hotel: str, inicio: str, fim: str, conhecidos: dict,
                   resultado: ResultadoColeta) -> tuple[list[dict], dict[str, int]]:
    reservas, fora, vistos = [], {}, set()
    for item in api.reservas_por_checkin(hotel, inicio, fim):
        motivo = entra_no_credito(item)
        if motivo:
            fora[motivo] = fora.get(motivo, 0) + 1
            continue
        reserva = item_da_lista(item, hotel)
        if not reserva["voucher"]:
            fora["sem_voucher"] = fora.get("sem_voucher", 0) + 1
            continue
        if reserva["voucher"] in vistos:     # a lista traz uma linha por quarto: a reserva entra uma vez
            continue
        vistos.add(reserva["voucher"])
        reserva["valor_pago"] = reserva["valor"] if reserva["situacao"] == "paga" else 0.0
        if reserva["situacao"] in A_COBRAR:
            chave = (hotel, reserva["voucher"])
            detalhe = conhecidos.get(chave)
            if precisa_ler_detalhe(detalhe, reserva["situacao"]):
                lido = api.resumo_credito(hotel, reserva["voucher"])
                detalhe = {"faturada": faturada(lido.get("observacao") or ""), "empresa": lido.get("empresa") or "",
                           "valor_pago": float(lido.get("valor_pago") or 0), "situacao": reserva["situacao"],
                           "lido_em": datetime.now().isoformat(timespec="seconds")}
                conhecidos[chave] = detalhe          # uma nova tentativa do hotel não lê de novo
                resultado.detalhes_lidos[chave] = detalhe
            else:
                resultado.detalhes_reaproveitados += 1
            if detalhe["faturada"]:
                fora["faturada"] = fora.get("faturada", 0) + 1
                continue
            reserva["empresa"] = detalhe.get("empresa") or reserva["empresa"]
            if canal_fora(reserva["empresa"]):     # empresa RECEPÇÃO, BALCÃO, WALK-IN… só aparece no detalhe
                fora["canal_fora"] = fora.get("canal_fora", 0) + 1
                continue
            if not canal_considerado(reserva["canal"], reserva["empresa"]):   # motor sem o nome do hotel
                fora["canal_nao_considerado"] = fora.get("canal_nao_considerado", 0) + 1
                continue
            reserva["valor_pago"] = float(detalhe.get("valor_pago") or 0) if reserva["situacao"] == "parcial" else 0.0
        reservas.append(reserva)
    # Trava (2026-12-15: o HITS passou a responder em inglês e a coleta zerou
    # tudo, marcando as reservas como "saíram da lista"): se a maioria das
    # confirmadas vier com a situação do crédito que não reconheço, a resposta
    # mudou de formato. O hotel fica como falha e os dados dele não são trocados.
    desconhecidas = fora.get("credito_desconhecido", 0)
    if desconhecidas >= 3 and desconhecidas > len(reservas) + fora.get("faturada", 0):
        raise ErroSistema(f"o HITS respondeu num formato que não reconheço ({desconhecidas} reserva(s) "
                          "com a situação do crédito ilegível); nada deste hotel foi alterado.")
    return reservas, fora


def coletar(api, hoteis: list[str], inicio: str, fim: str, *, conhecidos: dict | None = None,
            tentativas: int | None = None, espera_s: float | None = None, parar=lambda: False,
            aviso=lambda texto: None, progresso=lambda feitos: None, dormir=time.sleep) -> ResultadoColeta:
    """Coleta os `hoteis` (nomes como no HITS), check-in entre `inicio` e `fim` (AAAA-MM-DD).
    `conhecidos`: detalhes guardados de coletas anteriores, (hotel, voucher) -> detalhe."""
    tentativas = TENTATIVAS if tentativas is None else tentativas
    espera_s = ESPERA_S if espera_s is None else espera_s
    conhecidos = {} if conhecidos is None else dict(conhecidos)
    resultado = ResultadoColeta()
    for indice, hotel in enumerate(hoteis, start=1):
        if parar():
            resultado.interrompida = True
            break
        aviso(f"{indice}/{len(hoteis)} {hotel}: lendo as reservas…")
        for tentativa in range(1, tentativas + 1):
            try:
                reservas, fora = _coletar_hotel(api, hotel, inicio, fim, conhecidos, resultado)
            except ErroTemporario as erro:
                if tentativa < tentativas:
                    log.warning("Crédito: %s falhou (%s); tento de novo em %.0f s (%d de %d).", hotel, erro,
                                espera_s * tentativa, tentativa + 1, tentativas)
                    dormir(espera_s * tentativa)
                    continue
                resultado.hoteis_falha[hotel] = str(erro)
            except Exception as erro:  # noqa: BLE001 — hotel fora do cadastro, resposta estranha: não adianta repetir
                resultado.hoteis_falha[hotel] = str(erro) or erro.__class__.__name__
            else:
                resultado.reservas.extend(reservas)
                resultado.hoteis_ok.append(hotel)
                for motivo, n in fora.items():
                    resultado.fora[motivo] = resultado.fora.get(motivo, 0) + n
                aviso(f"{hotel}: {len(reservas)} reserva(s) no Crédito.")
            break
        if hotel in resultado.hoteis_falha:
            log.warning("Crédito: %s ficou de fora: %s", hotel, resultado.hoteis_falha[hotel])
        progresso(indice)
    return resultado


# ============================================================ leitura do HITS
_STATUS = "Status[]=1&Status[]=2&Status[]=3&Status[]=4"


def _digitos(texto) -> str:
    return re.sub(r"\D", "", str(texto or ""))


class ApiPorChave:
    """O que a coleta precisa do HITS, sobre a SUA chamada à API.
    `get(caminho, codigo_do_hotel)`: GET em <endereço>/api/<caminho>, com a sua chave, o cabeçalho
    x-api-property-code = codigo_do_hotel e Accept-Language: pt-BR; devolve o JSON (dict/list).
    Para erro passageiro (timeout, 5xx, 429), levante ErroTemporario: a coleta tenta o hotel de novo.
    `codigos`: nome do hotel (como sai no relatório) -> código do hotel no HITS."""

    def __init__(self, get, codigos: dict[str, int | str]):
        self._get, self._codigos = get, codigos

    def id_hotel(self, hotel: str):
        if hotel not in self._codigos:
            raise ErroSistema(f"Hotel sem código no HITS: {hotel}")
        return self._codigos[hotel]

    def reservas_por_checkin(self, hotel: str, inicio: str, fim: str) -> list[dict]:
        """Reservas (status 1..4) com check-in entre `inicio` e `fim`. A API corta em 150
        resultados: o período é dividido ao meio até caber."""
        id_hotel = self.id_hotel(hotel)

        def buscar(de: date, ate: date) -> list[dict]:
            bruto = self._get(f"Reservation?&{_STATUS}&CheckInStartDate={de}&CheckInEndDate={ate}", id_hotel) or {}
            itens = (bruto.get("data") if isinstance(bruto, dict) else bruto) or []
            if len(itens) >= 150 and de < ate:
                meio = de + (ate - de) // 2
                return buscar(de, meio) + buscar(meio + timedelta(days=1), ate)
            if len(itens) >= 150:
                log.warning("HITS: %s, %s tem 150+ reservas num dia só; pode faltar alguma.", hotel, de)
            return itens

        vistos, saida = set(), []
        for item in buscar(date.fromisoformat(inicio), date.fromisoformat(fim)):
            chave = item.get("ReservationRoomGuid") or (item.get("IdReservation"), item.get("IdReservationRoom"))
            if chave not in vistos:
                vistos.add(chave)
                saida.append(item)
        return saida

    def resumo_credito(self, hotel: str, voucher) -> dict:
        """Numa leitura só: as observações (faturada?), a empresa e quanto já foi pago."""
        det = self._get(f"Reservation/{_digitos(voucher)}", self.id_hotel(hotel)) or {}
        textos = [str(n.get("Note") or "") for n in det.get("NoteTypes") or []]
        for grupo in det.get("GroupedRooms") or []:
            textos += [str(r.get("Note") or "") for r in grupo.get("ResRooms") or []]
        empresa = det.get("Company") or {}
        return {
            "observacao": "\n".join(t for t in textos if t.strip()),
            "empresa": " ".join(str(empresa.get("CompanyName")
                                    or (empresa.get("EntityCompany") or {}).get("Name") or "").split()),
            "valor_pago": round(sum(float(c.get("Value") or 0) for c in det.get("Credits") or []), 2),
        }


# ==================================================== coleta → banco, marcas
def coletar_e_registrar(api, hoteis: list[str], inicio: str, fim: str, **opcoes) -> "ResultadoColeta":
    """Coleta (check-in de `inicio` a `fim`, AAAA-MM-DD) e grava lista, detalhes e acompanhamento.
    `opcoes` vão para coletar() (aviso=, progresso=, parar=...)."""
    with connect() as conn:
        conhecidos = {(l["hotel"], l["voucher"]): {**dict(l), "faturada": bool(l["faturada"])}
                      for l in conn.execute("SELECT * FROM credito_detalhes")}
    resultado = coletar(api, hoteis, inicio, fim, conhecidos=conhecidos, **opcoes)
    agora = now()
    with connect() as conn:
        conn.executemany("""
            INSERT OR REPLACE INTO credito_detalhes(hotel, voucher, faturada, empresa, valor_pago, situacao, lido_em)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [(h, v, int(d["faturada"]), d["empresa"], d["valor_pago"], d["situacao"], d["lido_em"])
             for (h, v), d in resultado.detalhes_lidos.items()])
        for hotel in resultado.hoteis_ok:
            conn.execute("DELETE FROM credito_reservas WHERE hotel=?", (hotel,))
        conn.executemany("""
            INSERT OR REPLACE INTO credito_reservas(hotel, voucher, localizador, hospede, empresa, canal,
                check_in, check_out, valor, valor_pago, situacao, coletado_em)
            VALUES (:hotel, :voucher, :localizador, :hospede, :empresa, :canal,
                :check_in, :check_out, :valor, :valor_pago, :situacao, :coletado_em)
        """, [{**r, "coletado_em": agora} for r in resultado.reservas])
        acompanhar(conn, resultado.hoteis_ok, resultado.reservas, inicio, fim, agora)
    registrar_log("credito", f"Coleta: {len(resultado.reservas)} reserva(s) em {len(resultado.hoteis_ok)} hotel(is); "
                             f"falharam {len(resultado.hoteis_falha)}.")
    return resultado


def listar(hoje: date | None = None) -> list[dict]:
    """Reservas da lista atual com as marcas ativas e o "cobrar_agora" (para a tela)."""
    with connect() as conn:
        reservas = [dict(l) for l in conn.execute("SELECT * FROM credito_reservas ORDER BY check_in, hotel, hospede")
                    if considerada(l["canal"], l["empresa"])]
        marcas = {(l["hotel"], l["voucher"], l["tipo"]): dict(l)
                  for l in conn.execute("SELECT * FROM credito_marcas WHERE ativa=1 ORDER BY id")}
    for r in reservas:
        r["cobrada"] = marcas.get((r["hotel"], r["voucher"], "cobrado"))
        r["cartao_invalido"] = marcas.get((r["hotel"], r["voucher"], "cartao_invalido"))
        r["cobrar_agora"] = cobrar_agora(r, bool(r["cobrada"]), hoje)
        r["observacao"] = observacao_credito(r["situacao"])
    return reservas


def _ativa(conn, hotel: str, voucher: str, tipo: str):
    return conn.execute("SELECT * FROM credito_marcas WHERE hotel=? AND voucher=? AND tipo=? AND ativa=1 "
                        "ORDER BY id DESC LIMIT 1", (hotel, voucher, tipo)).fetchone()


def _desfazer(conn, marca, usuario: str) -> None:
    conn.execute("UPDATE credito_marcas SET ativa=0, desfeita_por=?, desfeita_em=? WHERE id=?",
                 (usuario, now(), marca["id"]))


def marcar(usuario: str, hotel: str, voucher: str, tipo: str, hoje: date | None = None,
           recepcao: bool = False) -> dict:
    """"Já cobrei" (tipo "cobrado"; `recepcao=True`: "Cobrado pela recepção") ou "Cartão inválido"
    ("cartao_invalido"). "Já cobrei" numa reserva com cartão inválido desfaz o cartão inválido.
    Devolve {"id", "linha"}: a linha é o texto para anotar no HITS, se quiser."""
    if tipo not in TIPOS_MARCA_HITS:
        raise ValueError("Marca desconhecida.")
    if recepcao and tipo != "cobrado":
        raise ValueError("Só a cobrança pode ser marcada como feita pela recepção.")
    linha = linha_observacao(tipo, hoje or date.today(), usuario, recepcao)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        reserva = conn.execute("SELECT * FROM credito_reservas WHERE hotel=? AND voucher=?",
                               (hotel, voucher)).fetchone()
        if reserva is None:
            raise LookupError("Essa reserva não está na lista do Crédito.")
        if _ativa(conn, hotel, voucher, tipo):
            raise ValueError("Essa reserva já tem essa marca.")
        if tipo == "cobrado":
            invalido = _ativa(conn, hotel, voucher, "cartao_invalido")
            if invalido:
                _desfazer(conn, invalido, usuario)
            if reserva["situacao"] not in A_COBRAR:
                # "Já cobrei" numa reserva que a coleta já trouxe paga: entra como cobrada.
                agora = now()
                conn.execute("""
                    INSERT OR IGNORE INTO credito_acompanhamento(hotel, voucher, localizador, hospede, empresa,
                        canal, check_in, valor, identificada_em, situacao_inicial, situacao, paga_em, atualizado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'paga', 'paga', ?, ?)""",
                    (hotel, voucher, reserva["localizador"], reserva["hospede"], reserva["empresa"],
                     reserva["canal"], reserva["check_in"], reserva["valor"], agora, reserva["coletado_em"], agora))
        marca_id = conn.execute("""
            INSERT INTO credito_marcas(hotel, voucher, tipo, linha, usuario, marcada_em,
                hospede, empresa, check_in, valor, situacao, recepcao)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (hotel, voucher, tipo, linha, usuario, now(), reserva["hospede"], reserva["empresa"],
             reserva["check_in"], reserva["valor"], reserva["situacao"], int(recepcao))).lastrowid
    return {"id": marca_id, "linha": linha}


def desfazer(usuario: str, hotel: str, voucher: str, tipo: str) -> None:
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        marca = _ativa(conn, hotel, voucher, tipo)
        if marca is None:
            raise LookupError("Essa reserva não tem essa marca.")
        _desfazer(conn, marca, usuario)
        if tipo == "cobrado" and not _ativa(conn, hotel, voucher, "cartao_invalido"):
            conn.execute("DELETE FROM credito_acompanhamento WHERE hotel=? AND voucher=? "
                         "AND situacao_inicial='paga'", (hotel, voucher))


# ============================================================= relatório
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
        if r["situacao"] in A_COBRAR:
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
        if not considerada(r["canal"], r["empresa"]):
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
        "por_hotel": [{"hotel": h["hotel"], "identificadas": h["identificadas"],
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
               "Tri Hotel Xanxere": "Xanxerê"}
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
    if tipo_do_canal(texto) == "motor":
        return "MOTOR", ""
    for nome in CANAIS_PROPRIOS:
        if nome in texto:
            return nome, ""
    return "OPERADORA", next((nome for nome in OPERADORAS if nome in texto), texto)


def _canal_e_observacao(canal: str | None, situacao: str | None, recepcao: bool = False) -> tuple[str, str]:
    nome, operadora = _canal_do_modelo(canal)
    return nome, " - ".join(t for t in (operadora, observacao_credito(situacao), "RECEPÇÃO" if recepcao else "") if t)


def _ordem_do_modelo(linha: dict) -> tuple:
    return sem_acento(linha["hotel"]).upper(), linha["check_in"] or ""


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
    return PASTA_RELATORIOS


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


# ========================================================== telas (FastAPI)
def criar_rotas(usuario_atual=None, hoteis_da_rede=lambda: [], prefixo: str = "/credito"):
    """APIRouter com as telas Relatórios e Gráficos e as rotas que elas usam.

        app.include_router(relatorio_credito.criar_rotas(usuario_atual=minha_dependencia,
                                                         hoteis_da_rede=lambda: [...]))
        → abre em <servidor>/credito/relatorios  (e /credito/relatorios#graficos)

    `usuario_atual`: dependência do FastAPI do seu sistema que exige login e devolve o NOME de
    quem está usando (vai nos lançamentos da recepção e no relatório guardado). Sem ela, as
    rotas ficam abertas e o nome é "Equipe": não deixe assim em produção.
    `hoteis_da_rede`: nomes dos hotéis (lista de hotéis do lançamento da recepção e do Excel)."""
    from fastapi import APIRouter, Body, Depends, HTTPException, Response
    from fastapi.responses import HTMLResponse
    from urllib.parse import quote

    quem = usuario_atual or (lambda: "Equipe")
    rotas = APIRouter(prefix=prefixo)
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    def erro(e: Exception) -> HTTPException:
        return HTTPException(status_code=404 if isinstance(e, LookupError) else 400, detail=str(e))

    def anexo(conteudo: bytes, tipo: str, nome: str) -> Response:
        simples = re.sub(r"[^A-Za-z0-9._-]+", "-", sem_acento(nome))
        return Response(conteudo, media_type=tipo, headers={
            "Content-Disposition": f"attachment; filename=\"{simples}\"; filename*=UTF-8''{quote(nome)}"})

    # Corpo como dict: com `from __future__ import annotations`, um modelo pydantic criado aqui dentro
    # não seria achado pelo FastAPI (viraria parâmetro de URL e daria 422).
    def numero(valor, tipo):
        if valor in (None, ""):
            return None
        try:
            return tipo(valor)
        except (TypeError, ValueError) as e:
            raise ValueError("Número inválido.") from e

    @rotas.get("/relatorios", response_class=HTMLResponse)
    def pagina(usuario=Depends(quem)):
        return PAGINA.replace("__BASE__", f"{prefixo}/api")

    @rotas.get("/api/relatorio")
    def relatorio(mes: str | None = None, de: str | None = None, ate: str | None = None, usuario=Depends(quem)):
        try:
            if de or ate:
                inicio, fim = periodo(de or ate, ate or de)
            else:
                inicio, fim = periodo_do_mes(mes or mes_anterior(date.today()))
            conteudo = dados_periodo(inicio, fim)
        except ValueError as e:
            raise erro(e) from e
        mes_inteiro = f"{inicio:%Y-%m}" if inicio.day == 1 and periodo_do_mes(f"{inicio:%Y-%m}")[1] == fim else None
        conteudo["graficos"] = graficos(conteudo)
        conteudo.pop("reservas")
        conteudo.pop("cobrancas")
        return {**conteudo, "mes": mes_inteiro, "guardado": guardado(mes_inteiro) if mes_inteiro else None,
                "guardados": guardados(), "dia_entrega": DIA_ENTREGA, "hoteis_rede": hoteis_da_rede()}

    @rotas.get("/api/relatorio/extrair")
    def extrair(de: str, ate: str, modelo: bool = False, usuario=Depends(quem)):
        try:
            inicio, fim = periodo(de, ate)
            arquivo = planilha_periodo(inicio, fim, None if modelo else dados_periodo(inicio, fim), hoteis_da_rede())
        except ValueError as e:
            raise erro(e) from e
        nome = nome_extrato(inicio, fim)
        return anexo(arquivo, xlsx, nome.replace(".xlsx", "-em-branco.xlsx") if modelo else nome)

    @rotas.get("/api/relatorio/situacao")
    def pdf_situacao(de: str, ate: str, quais: str = "todas", usuario=Depends(quem)):
        try:
            inicio, fim = periodo(de, ate)
            return anexo(pdf_da_situacao(inicio, fim, quais), "application/pdf", nome_pdf_da_situacao(inicio, fim, quais))
        except (ValueError, LookupError) as e:
            raise erro(e) from e

    @rotas.get("/api/cobrancas/pdf")
    def pdf_dia(dia: str, usuario=Depends(quem)):
        try:
            return anexo(pdf_do_dia(dia), "application/pdf", nome_pdf_do_dia(dia))
        except (ValueError, LookupError) as e:
            raise erro(e) from e

    @rotas.post("/api/recepcao")
    def lancar(dados: dict = Body(...), usuario=Depends(quem)):
        try:
            quantidade = numero(dados.get("quantidade"), int)
            return lancar_recepcao(str(dados.get("dia") or ""), dados.get("hotel"), quantidade if quantidade is not None else 0,
                                   numero(dados.get("valor"), float), dados.get("observacao"), str(usuario))
        except ValueError as e:
            raise erro(e) from e

    @rotas.delete("/api/recepcao/{id_}")
    def apagar(id_: int, usuario=Depends(quem)):
        try:
            apagar_recepcao(id_, str(usuario))
        except ValueError as e:
            raise erro(e) from e
        return {"ok": True}

    @rotas.post("/api/relatorio/gerar")
    def guardar_mes(dados: dict = Body(...), usuario=Depends(quem)):
        try:
            return gerar(str(dados.get("mes") or ""), str(usuario), hoteis_da_rede())
        except ValueError as e:
            raise erro(e) from e

    @rotas.get("/api/relatorio/arquivo")
    def arquivo_do_mes(mes: str, usuario=Depends(quem)):
        try:
            caminho = arquivo_guardado(mes)
            conteudo = caminho.read_bytes() if caminho else planilha(mes, dados(mes), hoteis_da_rede())
        except ValueError as e:
            raise erro(e) from e
        return anexo(conteudo, xlsx, nome_arquivo(mes))

    return rotas


# Página das telas (HTML, CSS e JS num arquivo só; __BASE__ vira o endereço das rotas).
# Copiada da aplicação de origem (web/static: index.html, app.js, style.css).
PAGINA = r'''<!DOCTYPE html>
<html lang="pt-BR" data-tema="claro">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Relatórios do crédito</title>
<style>
/* Cores e medidas da aplicação de origem (Tri Hotéis): laranja da marca, claro e escuro. */
:root {
  --laranja: #FF7733; --laranja-botao: #DC561B; --laranja-hover: #C44A14; --laranja-texto: #B8430D; --laranja-suave: #FFE9DC;
  --fundo: #FAF7F4; --fundo-card: #FFFFFF; --fundo-card-solido: #FFFFFF; --fundo-cabecalho-tabela: #FCF8F5;
  --texto: #2B2018; --texto-suave: #6E6157; --borda: #E3D8CE;
  --ok-texto: #0F7B3D; --falha-texto: #B91C1C; --falha-fundo: #FEE2E2; --falha-linha: #FCA5A5;
  --fonte-titulo: "Montserrat", "Segoe UI", Arial, sans-serif; --fonte-texto: "Montserrat", "Segoe UI", Arial, sans-serif;
  color-scheme: light;
}
html[data-tema="escuro"] {
  --laranja: #FF7733; --laranja-botao: #E8621F; --laranja-hover: #F06A22; --laranja-texto: #FF9C66; --laranja-suave: #3A1E10;
  --fundo: #16110E; --fundo-card: #1E1814; --fundo-card-solido: #1E1814; --fundo-cabecalho-tabela: #241D18;
  --texto: #EDE6E0; --texto-suave: #A89A8F; --borda: #3D3129;
  --ok-texto: #4ADE80; --falha-texto: #F87171; --falha-fundo: #3B1515; --falha-linha: #7F1D1D;
  color-scheme: dark;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: var(--fonte-texto); background: var(--fundo); color: var(--texto); font-size: 15px; }
.hidden { display: none !important; }
.topo { display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding: 0.8rem 1.6rem;
  border-bottom: 1px solid var(--borda); background: var(--fundo-card); position: sticky; top: 0; z-index: 5; }
.subnav { display: flex; gap: 1.4rem; }
.subnav .tab { color: var(--texto-suave); text-decoration: none; font-weight: 600; padding: 0.3rem 0; border-bottom: 2px solid transparent; }
.subnav .tab.active, .subnav .tab:hover { color: var(--laranja-texto); border-bottom-color: var(--laranja); }
.conteudo-pagina { max-width: 1200px; margin: 0 auto; padding: 1.4rem 1.6rem 3rem; }
.cabecalho-pagina { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 1rem; margin-bottom: 0.8rem; }
.cabecalho-pagina > div:first-child { flex: 1 1 26rem; }
.cabecalho-pagina h1 { margin: 0 0 0.3rem; font-family: var(--fonte-titulo); font-size: 1.6rem; border-left: 5px solid var(--laranja); padding-left: 0.6rem; }
.resumo { margin: 0; color: var(--texto-suave); line-height: 1.5; }
.peq { color: var(--texto-suave); font-size: 0.82rem; }
.acoes-cabecalho { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.6rem; }
.barra-filtros { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.75rem; padding: 1rem; background: var(--fundo-card);
  border: 1px solid var(--borda); border-radius: 14px; }
.campo { display: flex; flex-direction: column; gap: 0.3rem; flex: 0 1 190px; min-width: 130px; }
.campo.estreito { flex: 0 0 160px; min-width: 0; }
.campo > label { font-size: 0.75rem; font-weight: 700; color: var(--texto-suave); }
input, select, button { font: inherit; }
.campo input, .campo select { width: 100%; padding: 0.55rem 0.7rem; border: 1px solid var(--borda); border-radius: 10px;
  background: var(--fundo-card-solido); color: var(--texto); }
button { cursor: pointer; padding: 0.6rem 1.1rem; border-radius: 10px; border: 1px solid var(--laranja-botao);
  background: var(--laranja-botao); color: #fff; font-weight: 700; }
button:hover { background: var(--laranja-hover); }
button:disabled { opacity: 0.6; cursor: wait; }
button.btn-secundario, button.secondary { background: var(--fundo-card-solido); color: var(--texto); border-color: var(--borda); }
button.btn-secundario:hover, button.secondary:hover { border-color: var(--laranja); color: var(--laranja-texto); }
button.mini { padding: 0.3rem 0.75rem; font-size: 0.8rem; }
button.btn-perigo { background: var(--falha-texto); border-color: var(--falha-texto); }
#relatorioCredito .subtitulo { font-size: 1rem; margin: 1.6rem 0 0.5rem; }
#relatorioCredito .subtitulo small { font-weight: normal; }
#relatorioCredito .campo-situacao { flex: 0 1 17rem; }
.campo-mes { flex-basis: 12rem !important; }
.cartoes { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 0.75rem; margin: 1rem 0 1.4rem; }
.cartao { padding: 0.8rem 1rem; background: var(--fundo-card); border: 1px solid var(--borda); border-radius: 14px; }
.cartao .rotulo { font-size: 0.7rem; color: var(--texto-suave); text-transform: uppercase; letter-spacing: 0.08em; font-weight: 700; }
.cartao .valor { font-size: 1.5rem; font-weight: 700; margin-top: 0.2rem; }
.cartao .detalhe { font-size: 0.78rem; color: var(--texto-suave); margin-top: 0.15rem; }
.cartao.ok .valor { color: var(--ok-texto); } .cartao.falha .valor { color: var(--falha-texto); }
.tabela-scroll { overflow-x: auto; margin-top: 1rem; }
table { width: 100%; border-collapse: collapse; background: var(--fundo-card); border: 1px solid var(--borda); border-radius: 14px; overflow: hidden; }
th { text-align: left; font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--texto-suave);
  background: var(--fundo-cabecalho-tabela); padding: 0.6rem 0.7rem; }
td { padding: 0.55rem 0.7rem; border-top: 1px solid var(--borda); font-size: 0.88rem; }
td small { display: block; color: var(--texto-suave); font-size: 0.76rem; }
td.acao { text-align: right; white-space: nowrap; }
#relatorioDias tr.sem-reserva td, #relatorioCobrancaDias tr.sem-reserva td { color: var(--texto-suave); }
.lista-simples { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.4rem; }
.lista-simples li { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: baseline; }
.lista-simples a { color: var(--laranja-texto); font-weight: 700; }
.toast { position: fixed; left: 50%; bottom: 1.5rem; transform: translateX(-50%) translateY(150%); background: var(--texto); color: var(--fundo);
  padding: 0.7rem 1.1rem; border-radius: 12px; transition: transform 0.25s; z-index: 20; max-width: 90vw; }
.toast.show { transform: translateX(-50%) translateY(0); }
dialog.dialogo { border: 1px solid var(--borda); border-radius: 16px; background: var(--fundo-card); color: var(--texto); max-width: 28rem; }
dialog.dialogo h2 { margin: 0 0 0.5rem; font-size: 1.1rem; }
.acoes-dialogo { display: flex; justify-content: flex-end; gap: 0.6rem; margin-top: 1rem; }
@media (max-width: 640px) {
  .conteudo-pagina { padding: 1rem 0.8rem 2rem; } .topo { padding: 0.7rem 0.8rem; }
  .campo, .campo.estreito, .campo-mes { flex: 1 1 140px !important; min-width: 0 !important; }
  .cartoes { grid-template-columns: repeat(2, 1fr); }
}

/* Tela Gráficos do crédito: tons do laranja da aplicação */
:root {
  --g-forte: #C2410C; --g-claro: #FFD2B5;
  --p-1: #9A3412; --p-2: #DC561B; --p-3: #FF8A4C; --p-4: #FFB98F; --p-5: #FFD6BD;
}
html[data-tema="escuro"] {
  --g-forte: #FF7733; --g-claro: #6B2E12;
  --p-1: #FFC4A0; --p-2: #FF7733; --p-3: #D9561A; --p-4: #9A3A10; --p-5: #5A2309;
}
.painel-graficos { background: var(--fundo-card); border: 1px solid var(--borda); border-radius: 18px; padding: 1.4rem 1.6rem 1.8rem; }
.g2-periodo { margin: 0 0 1rem; text-align: center; color: var(--texto-suave); font-size: 0.85rem; }
.g2-tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.9rem; padding-bottom: 1.4rem; border-bottom: 1px solid var(--borda); }
.g2-tile { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0.2rem; text-align: center;
  padding: 0.9rem 0.8rem; background: var(--fundo-card-solido); border: 1px solid var(--borda); border-radius: 12px;
  box-shadow: 0 6px 18px -14px rgba(64, 32, 8, 0.35); }
.g2-tile-rotulo { font-style: italic; font-size: 0.8rem; color: var(--texto-suave); }
.g2-tile strong { font-size: 1.35rem; font-weight: 700; color: var(--laranja-texto); font-variant-numeric: tabular-nums; }
.g2-tile small { font-size: 0.74rem; color: var(--texto-suave); }
.g2-grade-blocos { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1.6rem 2.2rem; margin-top: 1.4rem; }
.g2-bloco { min-width: 0; }
.g2-bloco.largo { grid-column: 1 / -1; padding-top: 1.4rem; border-top: 1px solid var(--borda); }
.g2-bloco h3 { margin: 0; text-align: center; font-family: var(--fonte-titulo); font-size: 1.05rem; font-weight: 700; color: var(--laranja-texto); }
.g2-nota { margin: 0.2rem 0 0; text-align: center; font-size: 0.76rem; color: var(--texto-suave); }
.g2-area { margin-top: 0.8rem; display: flex; flex-direction: column; align-items: center; }
.g2-indicadores { display: grid; gap: 0.7rem; margin: 0.8rem auto 0; max-width: 20rem; }
.g2-svg { display: block; max-width: 100%; height: auto; overflow: visible; }
.g2-svg text { font-family: var(--fonte-texto); }
.g2-grade { stroke: var(--borda); stroke-width: 1; }
.g2-base { stroke: var(--texto-suave); stroke-width: 1; }
.g2-eixo { fill: var(--texto-suave); font-size: 11px; }
.g2-rotulo { fill: var(--texto-suave); font-size: 12px; font-style: italic; }
.g2-valor { fill: var(--laranja-texto); font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums; }
.g2-rotulo-p { fill: var(--texto-suave); font-size: 11px; }
.g2-forte { fill: var(--g-forte); background: var(--g-forte); }
.g2-claro { fill: var(--g-claro); background: var(--g-claro); }
.g2-p1 { fill: var(--p-1); background: var(--p-1); } .g2-p2 { fill: var(--p-2); background: var(--p-2); }
.g2-p3 { fill: var(--p-3); background: var(--p-3); } .g2-p4 { fill: var(--p-4); background: var(--p-4); }
.g2-p5 { fill: var(--p-5); background: var(--p-5); }
.g2-svg path, .g2-svg circle { stroke: var(--fundo-card); stroke-width: 2; }
.g2-svg g:hover .g2-forte, .g2-svg g:hover path { filter: brightness(1.12); }
.g2-legenda { display: flex; flex-wrap: wrap; justify-content: center; gap: 0.3rem 1rem; font-size: 0.78rem; color: var(--texto-suave); margin: 0.3rem 0 0.4rem; }
.g2-legenda span { display: inline-flex; align-items: center; gap: 0.35rem; }
.g2-legenda i { display: inline-block; width: 0.75rem; height: 0.75rem; border-radius: 3px; }
.g2-legenda strong { color: var(--texto); }
.g2-vazio { text-align: center; }
@media (max-width: 900px) { .g2-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } .g2-grade-blocos { grid-template-columns: 1fr; } .g2-bloco { padding-top: 1.2rem; border-top: 1px solid var(--borda); } }
@media (max-width: 640px) { .painel-graficos { padding: 1rem 0.8rem 1.2rem; } }

</style>
</head>
<body data-base="__BASE__">
<header class="topo">
  <nav class="subnav" aria-label="Telas">
    <a href="#relatorios" class="tab" data-tab="relatorioCredito" onclick="showTab('relatorioCredito');return false;">Relat&oacute;rios</a>
    <a href="#graficos" class="tab" data-tab="graficosCredito" onclick="showTab('graficosCredito');return false;">Gr&aacute;ficos</a>
  </nav>
  <button id="alterna-tema" class="btn-secundario" type="button" onclick="toggleTheme()" title="Alternar claro/escuro" aria-label="Alternar claro/escuro">&#127763;</button>
</header>
<main class="conteudo-pagina">
<section id="relatorioCredito" class="panel" aria-labelledby="relatorioCreditoTitulo">
        <div class="cabecalho-pagina">
          <div>
            <h1 id="relatorioCreditoTitulo">Relat&oacute;rios do cr&eacute;dito</h1>
            <p class="resumo">Extraia o relat&oacute;rio completo de qualquer per&iacute;odo, em Excel com gr&aacute;ficos: reservas que entraram para cobrar, cobradas, cart&otilde;es inv&aacute;lidos, quanto cada membro da equipe cobrou, e o que a recep&ccedil;&atilde;o cobrou (lan&ccedil;ado aqui embaixo). O do m&ecirc;s anterior &eacute; gerado e guardado sozinho todo dia 10.</p>
          </div>
          <div class="acoes-cabecalho nao-imprimir">
            <div class="campo estreito campo-mes">
              <label for="relatorioMes">M&ecirc;s</label>
              <input id="relatorioMes" type="month">
            </div>
            <div class="campo estreito">
              <label for="relatorioDe">De</label>
              <input id="relatorioDe" type="date">
            </div>
            <div class="campo estreito">
              <label for="relatorioAte">At&eacute;</label>
              <input id="relatorioAte" type="date">
            </div>
            <button type="button" onclick="baixarRelatorioCredito(false)">Extrair relat&oacute;rio</button>
            <button class="btn-secundario" type="button" onclick="baixarRelatorioCredito(true)">Planilha em branco</button>
            <button class="btn-secundario" type="button" onclick="gerarRelatorioCredito()">Guardar o m&ecirc;s</button>
          </div>
        </div>
        <p id="relatorioGuardado" class="peq"></p>
        <h2 class="subtitulo">Reservas cobradas e n&atilde;o cobradas <small class="peq">(em PDF, com check-in no per&iacute;odo De / At&eacute; acima)</small></h2>
        <div class="barra-filtros nao-imprimir">
          <div class="campo campo-situacao">
            <label for="situacaoQuais">Quais reservas</label>
            <select id="situacaoQuais">
              <option value="todas">Cobradas e n&atilde;o cobradas</option>
              <option value="cobradas">Cobradas</option>
              <option value="nao_cobradas">N&atilde;o cobradas</option>
            </select>
          </div>
          <button id="btnPdfSituacao" type="button" onclick="baixarPdfSituacao()">Baixar PDF</button>
          <div class="campo estreito">
            <label for="cobrancasDia">Cobran&ccedil;as do dia</label>
            <input id="cobrancasDia" type="date">
          </div>
          <button id="btnPdfDia" class="btn-secundario" type="button" onclick="baixarPdfDia()">PDF do dia</button>
        </div>
        <h2 class="subtitulo">Reservas com check-in no per&iacute;odo</h2>
        <div id="relatorioCartoes" class="cartoes"></div>
        <h2 class="subtitulo">Cobran&ccedil;as feitas no per&iacute;odo <small class="peq">(pelo dia em que foram feitas, seja qual for o check-in)</small></h2>
        <div id="relatorioCartoesCobranca" class="cartoes"></div>
        <h2 class="subtitulo" id="recepcaoTitulo">Cobran&ccedil;as da recep&ccedil;&atilde;o <small class="peq">(as marcadas com &ldquo;Cobrado pela recep&ccedil;&atilde;o&rdquo; na lista j&aacute; contam; lance aqui as que a recep&ccedil;&atilde;o cobrou fora da lista)</small></h2>
        <form id="recepcaoForm" class="barra-filtros nao-imprimir" aria-labelledby="recepcaoTitulo">
          <div class="campo estreito">
            <label for="recepcaoDia">Dia da cobran&ccedil;a</label>
            <input id="recepcaoDia" type="date" required>
          </div>
          <div class="campo">
            <label for="recepcaoHotel">Hotel (opcional)</label>
            <select id="recepcaoHotel"><option value="">&mdash;</option></select>
          </div>
          <div class="campo estreito">
            <label for="recepcaoQtd">Reservas cobradas</label>
            <input id="recepcaoQtd" type="number" min="1" max="1000" step="1" inputmode="numeric" required>
          </div>
          <div class="campo estreito">
            <label for="recepcaoValor">Valor (opcional)</label>
            <input id="recepcaoValor" type="number" min="0" step="0.01" inputmode="decimal" placeholder="R$">
          </div>
          <div class="campo">
            <label for="recepcaoObs">Observa&ccedil;&atilde;o</label>
            <input id="recepcaoObs" type="text" maxlength="300">
          </div>
          <button type="submit">Lan&ccedil;ar</button>
        </form>
        <div class="tabela-scroll">
          <table class="tabela-movel tabela-texto tabela-reservas">
            <thead><tr><th>Dia</th><th>Hotel</th><th>Reservas</th><th>Valor</th><th>Observa&ccedil;&atilde;o</th><th>Lan&ccedil;ado por</th><th></th></tr></thead>
            <tbody id="recepcaoLista"></tbody>
          </table>
        </div>
        <h2 class="subtitulo">Por membro da equipe</h2>
        <div class="tabela-scroll">
          <table class="tabela-movel tabela-texto tabela-reservas">
            <thead><tr><th>Membro</th><th>Cobradas</th><th>Antes do check-in</th><th>Depois do check-in</th><th>Cart&atilde;o inv&aacute;lido</th><th>Valor das reservas cobradas</th></tr></thead>
            <tbody id="relatorioEquipe"></tbody>
          </table>
        </div>
        <h2 class="subtitulo">Por dia da cobran&ccedil;a</h2>
        <div class="tabela-scroll">
          <table class="tabela-movel tabela-texto tabela-reservas">
            <thead><tr><th>Dia</th><th>Cobradas pela equipe</th><th>Antes do check-in</th><th>Depois do check-in</th><th>Recep&ccedil;&atilde;o</th><th>Cart&atilde;o inv&aacute;lido</th><th>Valor (equipe)</th></tr></thead>
            <tbody id="relatorioCobrancaDias"></tbody>
          </table>
        </div>
        <h2 class="subtitulo">Por dia do check-in</h2>
        <div class="tabela-scroll">
          <table class="tabela-movel tabela-texto tabela-reservas">
            <thead><tr><th>Check-in</th><th>Identificadas</th><th>Cobradas</th><th>Pagas no HITS</th><th>Cobradas ap&oacute;s o check-in</th><th>Cart&atilde;o inv&aacute;lido</th><th>N&atilde;o cobradas</th><th>% antes do check-in</th></tr></thead>
            <tbody id="relatorioDias"></tbody>
          </table>
        </div>
        <h2 class="subtitulo">Relat&oacute;rios guardados</h2>
        <ul id="relatorioLista" class="lista-simples"></ul>
      </section>
<section id="graficosCredito" class="panel hidden" aria-labelledby="graficosCreditoTitulo">
        <div class="cabecalho-pagina">
          <div>
            <h1 id="graficosCreditoTitulo">Gr&aacute;ficos do cr&eacute;dito</h1>
            <p class="resumo">Os n&uacute;meros do per&iacute;odo em gr&aacute;ficos: os mesmos da aba Gr&aacute;ficos do relat&oacute;rio em Excel. Passe o mouse sobre uma barra ou fatia para ver o n&uacute;mero.</p>
          </div>
          <div class="acoes-cabecalho nao-imprimir">
            <div class="campo estreito campo-mes">
              <label for="graficosMes">M&ecirc;s</label>
              <input id="graficosMes" type="month">
            </div>
            <div class="campo estreito">
              <label for="graficosDe">De</label>
              <input id="graficosDe" type="date">
            </div>
            <div class="campo estreito">
              <label for="graficosAte">At&eacute;</label>
              <input id="graficosAte" type="date">
            </div>
          </div>
        </div>
        <div id="painelGraficos" class="painel-graficos"><p class="peq">Carregando&hellip;</p></div>
      </section>
</main>
<div id="toast" class="toast" role="status" aria-live="polite"></div>
<script>
const BASE=document.body.dataset.base;
function esc(v){return String(v ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function dataCurta(v){if(!v)return "—";const m=String(v).match(/^(\d{4})-(\d{2})-(\d{2})/);return m?`${m[3]}/${m[2]}`:esc(v);}
function dataHora(v){return v?new Date(v).toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"}):"—";}
function brl(v){return Number(v||0).toLocaleString("pt-BR",{style:"currency",currency:"BRL"});}
async function api(url,options={}){
  const r=await fetch(url,{headers:{"Content-Type":"application/json"},...options});
  const dados=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(dados.detail||"Não foi possível realizar a operação.");
  return dados;
}
function toast(texto){const el=document.getElementById("toast");el.textContent=texto;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),3000);}
function confirmar({titulo,texto="",ok="Confirmar",cancelar="Cancelar",perigo=false}){
  return new Promise(resolve=>{
    const d=document.createElement("dialog");d.className="dialogo dlg-confirmar";
    d.innerHTML=`<h2></h2><p class="dlg-confirmar-texto"></p><div class="acoes-dialogo"><button type="button" class="btn-secundario" data-r="0"></button><button type="button" data-r="1"></button></div>`;
    d.querySelector("h2").textContent=titulo;d.querySelector("p").textContent=texto;
    const [bNao,bSim]=d.querySelectorAll("button");bNao.textContent=cancelar;bSim.textContent=ok;
    if(perigo)bSim.classList.add("btn-perigo");
    let resposta=false;
    d.addEventListener("click",e=>{const b=e.target.closest("[data-r]");if(b){resposta=b.dataset.r==="1";d.close();}else if(e.target===d)d.close();});
    d.addEventListener("close",()=>{d.remove();resolve(resposta);});
    document.body.appendChild(d);d.showModal();bSim.focus();
  });
}
function baixar(nome,tipo,conteudo){
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([conteudo],{type:tipo}));a.download=nome;
  document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove();},1000);
}
async function baixarPdf(url,nome,botao){
  botao.disabled=true;
  try{
    const r=await fetch(url);
        if(!r.ok)throw new Error((await r.json().catch(()=>({}))).detail||"Não foi possível gerar o PDF.");
    baixar(nome,"application/pdf",await r.blob());
  }catch(e){toast(e.message);}
  finally{botao.disabled=false;}
}
function diaArquivo(dia){return `${dia.slice(8,10)}_${dia.slice(5,7)}`;}
// PDF no modelo da equipe: cobradas (VALIDO) e cartões inválidos do dia.
function baixarPdfDia(){
  const dia=document.getElementById("cobrancasDia").value||hojeIso();
  return baixarPdf(`${BASE}/cobrancas/pdf?dia=${encodeURIComponent(dia)}`,`COBRANÇAS - ${diaArquivo(dia)}.pdf`,document.getElementById("btnPdfDia"));
}
// Reservas com check-in no período: todas, cobradas ou não cobradas.
function baixarPdfSituacao(){
  const {de,ate}=periodoRelatorio(),quais=document.getElementById("situacaoQuais");
  if(!de||!ate){toast("Escolha o período (de/até).");return;}
  if(ate<de){toast("A data final é antes da inicial.");return;}
  const nome=`CRÉDITO - ${quais.selectedOptions[0].textContent.toUpperCase()} - ${diaArquivo(de)} a ${diaArquivo(ate)}.pdf`;
  return baixarPdf(`${BASE}/relatorio/situacao?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}&quais=${quais.value}`,nome,document.getElementById("btnPdfSituacao"));
}
function showTab(id){
  document.querySelectorAll(".panel").forEach(p=>p.classList.toggle("hidden",p.id!==id));
  document.querySelectorAll(".tab").forEach(t=>t.classList.toggle("active",t.dataset.tab===id));
  if(id==="relatorioCredito")carregarRelatorioCredito().catch(e=>toast(e.message));
  if(id==="graficosCredito")carregarGraficosCredito().catch(e=>toast(e.message));
}
function applyTheme(tema){document.documentElement.setAttribute("data-tema",tema==="escuro"?"escuro":"claro");}
function toggleTheme(){const novo=document.documentElement.getAttribute("data-tema")==="escuro"?"claro":"escuro";localStorage.setItem("tema",novo);applyTheme(novo);
  if(!document.getElementById("graficosCredito").classList.contains("hidden"))desenharGraficosCredito();}
applyTheme(localStorage.getItem("tema")||(matchMedia("(prefers-color-scheme: dark)").matches?"escuro":"claro"));
// ------------------------------------------------- relatório mensal do crédito
let relatorioGuardados=[];
function mesBr(mes){return `${mes.slice(5,7)}/${mes.slice(0,4)}`;}
function pct(v){return v==null?"—":`${(v*100).toFixed(1).replace(".",",")}%`;}
function periodoRelatorio(){
  return {de:document.getElementById("relatorioDe").value,ate:document.getElementById("relatorioAte").value};
}
async function carregarRelatorioCredito(){
  const p=periodoRelatorio();
  const r=await api(`${BASE}/relatorio${p.de&&p.ate?`?de=${encodeURIComponent(p.de)}&ate=${encodeURIComponent(p.ate)}`:""}`);
  document.getElementById("relatorioDe").value=r.inicio;
  document.getElementById("relatorioAte").value=r.fim;
  document.getElementById("relatorioMes").value=r.mes||"";
  relatorioGuardados=r.guardados;
  const t=r.totais;
  const cartao=(rotulo,valor,detalhe,classe="")=>`<div class="cartao ${classe}"><div class="rotulo">${rotulo}</div><div class="valor">${valor}</div>${detalhe?`<div class="detalhe">${detalhe}</div>`:""}</div>`;
  const de=n=>t.identificadas?pct(n/t.identificadas)+" das identificadas":"";
  document.getElementById("relatorioCartoes").innerHTML=
    cartao("Identificadas",t.identificadas,"sem crédito ou parcial")
    +cartao("Cobradas ou pagas antes do check-in",t.antes_do_check_in,de(t.antes_do_check_in),"ok")
    +cartao("Cobradas (equipe ou recepção)",t.cobradas,de(t.cobradas))
    +cartao("Pagas no HITS",t.pagas,de(t.pagas))
    +cartao("Cartão inválido",t.invalidas,de(t.invalidas),t.invalidas?"falha":"")
    +cartao("Não cobradas",t.nao_cobradas,de(t.nao_cobradas))
    +(t.cobradas_tarde?cartao("Cobradas após o check-in",t.cobradas_tarde,""):"")
    +(t.sairam?cartao("Saíram da lista",t.sairam,"canceladas, faturadas…; fora da conta"):"");
  const c=r.totais_cobranca;
  const doTotal=n=>c.cobradas?pct(n/c.cobradas)+" das cobradas":"";
  document.getElementById("relatorioCartoesCobranca").innerHTML=
    cartao("Cobradas pela equipe",c.cobradas,brl(c.valor)+" em reservas","ok")
    +cartao("Antes do check-in",c.antes,doTotal(c.antes))
    +cartao("Depois do check-in",c.depois,doTotal(c.depois))
    +cartao("Cobradas pela recepção",r.totais_recepcao.reservas,[r.totais_recepcao.marcadas?`${r.totais_recepcao.marcadas} marcada(s) na lista`:"",r.totais_recepcao.valor?brl(r.totais_recepcao.valor):""].filter(Boolean).join(" · ")||"marcadas na lista ou lançadas aqui embaixo")
    +cartao("Total cobradas",c.cobradas+r.totais_recepcao.reservas,"equipe + recepção","ok")
    +cartao("Cartões inválidos marcados",c.invalidas,"",c.invalidas?"falha":"");
  const selHotel=document.getElementById("recepcaoHotel"),escolhido=selHotel.value;
  selHotel.innerHTML=`<option value="">—</option>`+r.hoteis_rede.map(h=>`<option>${esc(h)}</option>`).join("");
  selHotel.value=escolhido;
  const dia=document.getElementById("recepcaoDia");
  dia.max=hojeIso();
  if(!dia.value)dia.value=hojeIso();
  document.getElementById("recepcaoLista").innerHTML=r.recepcao.map(x=>`<tr>
    <td data-rotulo="Dia">${dataCurta(x.dia)}</td>
    <td data-rotulo="Hotel">${esc(x.hotel||"—")}</td>
    <td data-rotulo="Reservas">${x.quantidade}</td>
    <td data-rotulo="Valor">${x.valor==null?"—":brl(x.valor)}</td>
    <td data-rotulo="Observação">${esc(x.observacao||"")}</td>
    <td data-rotulo="Lançado por">${esc(x.usuario)} <small class="peq">${dataHora(x.lancada_em)}</small></td>
    <td class="acao"><button class="secondary mini" type="button" data-apagar-recepcao="${x.id}">Apagar</button></td></tr>`).join("")
    ||`<tr><td colspan="7" class="peq">Nenhuma cobrança da recepção lançada no período.</td></tr>`;
  document.getElementById("relatorioEquipe").innerHTML=r.equipe.map(e=>`<tr>
    <td data-rotulo="Membro">${esc(e.usuario)}</td>
    <td data-rotulo="Cobradas">${e.cobradas}</td>
    <td data-rotulo="Antes do check-in">${e.antes}</td>
    <td data-rotulo="Depois do check-in">${e.depois}</td>
    <td data-rotulo="Cartão inválido">${e.invalidas}</td>
    <td data-rotulo="Valor das reservas cobradas">${brl(e.valor)}</td></tr>`).join("")
    ||`<tr><td colspan="6" class="peq">Ninguém marcou cobrança no período.</td></tr>`;
  document.getElementById("relatorioCobrancaDias").innerHTML=r.por_cobranca.map(d=>`<tr class="${d.cobradas||d.invalidas||d.recepcao?"":"sem-reserva"}">
    <td data-rotulo="Dia">${dataCurta(d.dia)}</td>
    <td data-rotulo="Cobradas pela equipe">${d.cobradas}</td>
    <td data-rotulo="Antes do check-in">${d.antes}</td>
    <td data-rotulo="Depois do check-in">${d.depois}</td>
    <td data-rotulo="Recepção">${d.recepcao}</td>
    <td data-rotulo="Cartão inválido">${d.invalidas}</td>
    <td data-rotulo="Valor (equipe)">${brl(d.valor)}</td></tr>`).join("");
  const g=r.guardado;
  const periodo=r.mes?mesBr(r.mes):`${dataCurta(r.inicio)}/${r.inicio.slice(0,4)} a ${dataCurta(r.fim)}/${r.fim.slice(0,4)}`;
  document.getElementById("relatorioGuardado").textContent=!r.mes
    ?`Período ${periodo}. "Extrair relatório" baixa o Excel com os números de agora.`
    :g?`Relatório de ${periodo} guardado em ${dataHora(g.gerado_em)} por ${g.usuario||"—"} (lista abaixo). "Extrair relatório" baixa com os números de agora.`
    :`O relatório de ${periodo} ainda não foi guardado: sai sozinho no dia ${r.dia_entrega} do mês seguinte, ou pelo botão "Guardar o mês". "Extrair relatório" baixa com os números de agora.`;
  document.getElementById("relatorioDias").innerHTML=r.dias.map(d=>`<tr class="${d.identificadas||d.sairam?"":"sem-reserva"}">
    <td data-rotulo="Check-in">${dataCurta(d.dia)}</td>
    <td data-rotulo="Identificadas">${d.identificadas}</td>
    <td data-rotulo="Cobradas">${d.cobradas}</td>
    <td data-rotulo="Pagas no HITS">${d.pagas}</td>
    <td data-rotulo="Cobradas após o check-in">${d.cobradas_tarde}</td>
    <td data-rotulo="Cartão inválido">${d.invalidas}</td>
    <td data-rotulo="Não cobradas">${d.nao_cobradas}</td>
    <td data-rotulo="% antes do check-in">${pct(d.taxa)}</td></tr>`).join("");
  document.getElementById("relatorioLista").innerHTML=r.guardados.map(x=>`<li><a href="${BASE}/relatorio/arquivo?mes=${encodeURIComponent(x.mes)}">Crédito ${mesBr(x.mes)}</a>
    <small>gerado em ${dataHora(x.gerado_em)} por ${esc(x.usuario||"—")} · ${x.totais.antes_do_check_in} de ${x.totais.identificadas} antes do check-in (${pct(x.totais.taxa)}) · ${x.totais.invalidas} cartão(ões) inválido(s)</small></li>`).join("")
    ||`<li class="peq">Nenhum relatório guardado ainda.</li>`;
}
// ------------------------------------------------------------ tela Gráficos do crédito
// Desenho em SVG na largura real da tela (o texto não encolhe), em tons do laranja da
// aplicação (--g-forte, --g-claro, --p-1..5 em style.css, claro e escuro). Cada barra,
// coluna e fatia tem <title>: passar o mouse mostra o número.
let graficosResposta=null;
function gNice(m){const p=Math.pow(10,Math.floor(Math.log10(Math.max(1,m))));return [1,1.2,1.5,2,2.5,3,4,5,6,8,10].map(f=>f*p).find(v=>v>=m)||m;}
function gTicks(max,passos){passos=passos||(Number.isInteger(max)&&max<=5?max:5);return Array.from({length:passos+1},(_,i)=>max*i/passos);}
function gNum(v){return Number(v).toLocaleString("pt-BR",{maximumFractionDigits:1});}
const gRegua=document.createElement("canvas").getContext("2d");
function gMedir(texto,fonte="12px Montserrat"){gRegua.font=fonte;return gRegua.measureText(String(texto)).width;}
// Corta o texto (com …) até caber em `largura` pixels.
function gCaber(texto,largura,fonte){texto=String(texto);if(gMedir(texto,fonte)<=largura)return texto;
  while(texto.length>1&&gMedir(texto+"…",fonte)>largura)texto=texto.slice(0,-1);return texto+"…";}
// Barras deitadas. dados=[{rotulo, valor, fundo?, dica}]: "fundo" desenha uma barra clara atrás
// (o total) e o valor fica por cima, escuro (a parte).
function gBarrasH(dados,{largura,max,fmt=gNum,fmtEixo=gNum}){
  // Espaço do rótulo (esquerda) e do número (direita) pelo tamanho do texto, cabendo na largura.
  const FONTE="italic 12px Montserrat";
  const rot=Math.min(largura*0.36,Math.max(...dados.map(d=>gMedir(d.rotulo,FONTE)))+12);
  const dir=Math.min(largura*0.3,Math.max(...dados.map(d=>gMedir(fmt(d.valor,d),"11px Montserrat")))+10),linha=dados.length>14?20:28,barra=dados.length>14?11:15,topo=6,base=24;
  const L=largura,A=topo+dados.length*linha+base,w=L-rot-dir;
  const teto=gNice(max??Math.max(1,...dados.map(d=>Math.max(d.valor,d.fundo||0))));
  const x=v=>rot+(v/teto)*w;
  const passos=w<200?2:w<330?4:(Number.isInteger(teto)&&teto<=5&&teto>1?teto:5);
  const grade=gTicks(teto,passos).map(v=>`<line class="g2-grade" x1="${x(v)}" x2="${x(v)}" y1="${topo}" y2="${A-base}"/><text class="g2-eixo" x="${x(v)}" y="${A-6}" text-anchor="middle">${fmtEixo(v)}</text>`).join("");
  const barras=dados.map((d,i)=>{const y=topo+i*linha+(linha-barra)/2;
    return `<g><title>${esc(d.dica||`${d.rotulo}: ${fmt(d.valor)}`)}</title>`
      +`<text class="g2-rotulo" x="${rot-8}" y="${y+barra/2+4}" text-anchor="end">${esc(gCaber(d.rotulo,rot-12,FONTE))}</text>`
      +(d.fundo!=null?`<rect class="g2-claro" x="${rot}" y="${y}" width="${Math.max(0,x(d.fundo)-rot)}" height="${barra}" rx="2"/>`:"")
      +`<rect class="g2-forte" x="${rot}" y="${y+(d.fundo!=null?barra*0.2:0)}" width="${Math.max(d.valor?2:0,x(d.valor)-rot)}" height="${d.fundo!=null?barra*0.6:barra}" rx="2"/>`
      +`<text class="g2-valor" x="${x(Math.max(d.valor,d.fundo||0))+5}" y="${y+barra/2+4}">${fmt(d.valor,d)}</text>`
      +`<rect x="0" y="${topo+i*linha}" width="${L}" height="${linha}" fill="transparent"/></g>`;}).join("");
  return `<svg class="g2-svg" viewBox="0 0 ${L} ${A}" width="${L}" height="${A}" role="img">${grade}<line class="g2-base" x1="${rot}" x2="${rot}" y1="${topo}" y2="${A-base}"/>${barras}</svg>`;
}
// Colunas (empilhadas quando há duas séries). dados=[{rotulo, valores:[...], dica}]
function gColunas(dados,{largura,altura=250,series=[]}){
  const esq=40,dir=8,topo=18,n=dados.length,banda=(largura-esq-dir)/Math.max(1,n),deitar=banda<44;
  const base=deitar?52:24,A=altura,h=A-topo-base;
  const teto=gNice(Math.max(1,...dados.map(d=>d.valores.reduce((a,b)=>a+b,0))));
  const y=v=>topo+h-(v/teto)*h,lc=Math.max(3,Math.min(46,banda*0.62));
  const grade=gTicks(teto).map(v=>`<line class="g2-grade" x1="${esq}" x2="${largura-dir}" y1="${y(v)}" y2="${y(v)}"/><text class="g2-eixo" x="${esq-6}" y="${y(v)+4}" text-anchor="end">${gNum(v)}</text>`).join("");
  const cada=deitar?Math.max(1,Math.ceil(16/banda)):1;
  const cols=dados.map((d,i)=>{const cx=esq+banda*i+banda/2;let acc=0;
    const total=d.valores.reduce((a,b)=>a+b,0);
    const partes=d.valores.map((v,s)=>{const y0=y(acc),y1=y(acc+v);acc+=v;return v?`<rect class="${s?"g2-claro":"g2-forte"}" x="${cx-lc/2}" y="${y1}" width="${lc}" height="${Math.max(0,y0-y1)}" rx="${s===d.valores.length-1||!d.valores[s+1]?2:0}"/>`:"";}).join("");
    const rotulo=i%cada?"":deitar?`<text class="g2-eixo" transform="translate(${cx+3},${A-base+10}) rotate(-45)" text-anchor="end">${esc(d.rotulo)}</text>`:`<text class="g2-eixo" x="${cx}" y="${A-6}" text-anchor="middle">${esc(d.rotulo)}</text>`;
    const num=!deitar&&total?`<text class="g2-valor" x="${cx}" y="${y(total)-5}" text-anchor="middle">${gNum(total)}</text>`:"";
    return `<g><title>${esc(d.dica||`${d.rotulo}: ${series.length>1?d.valores.map((v,s)=>`${series[s]} ${v}`).join(", "):total}`)}</title>${partes}${num}${rotulo}<rect x="${cx-banda/2}" y="${topo}" width="${banda}" height="${h}" fill="transparent"/></g>`;}).join("");
  return `<svg class="g2-svg" viewBox="0 0 ${largura} ${A}" width="${largura}" height="${A}" role="img">${grade}<line class="g2-base" x1="${esq}" x2="${largura-dir}" y1="${y(0)}" y2="${y(0)}"/>${cols}</svg>`;
}
// Pizza com rótulo (nome e %) fora de cada fatia de 3% ou mais; a legenda embaixo traz todas.
function gPizza(dados,{largura}){
  const total=dados.reduce((a,d)=>a+d.valor,0);
  if(!total)return `<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  const L=Math.min(largura,460),A=Math.min(300,Math.max(220,L*0.62)),r=Math.min(A*0.36,L*0.24),cx=L/2,cy=A/2;
  let ang=-Math.PI/2;
  const fatias=dados.map((d,i)=>{if(!d.valor)return "";const a=d.valor/total*Math.PI*2,a0=ang,a1=ang+a;ang=a1;
    const p=(t,rr=r)=>[cx+rr*Math.cos(t),cy+rr*Math.sin(t)];
    const [x0,y0]=p(a0),[x1,y1]=p(a1),meio=(a0+a1)/2;
    const forma=a>=Math.PI*2-1e-6?`<circle class="g2-p${i+1}" cx="${cx}" cy="${cy}" r="${r}"/>`:`<path class="g2-p${i+1}" d="M${cx},${cy} L${x0},${y0} A${r},${r} 0 ${a>Math.PI?1:0} 1 ${x1},${y1} Z"/>`;
    const [lx,ly]=p(meio,r+16),lado=Math.cos(meio)>=0?"start":"end",pc=d.valor/total;
    const rotulo=pc>=0.03?`<text class="g2-rotulo-p" x="${lx}" y="${ly}" text-anchor="${lado}">${esc(d.rotulo)}<tspan x="${lx}" dy="13">${pct(pc)}</tspan></text>`:"";
    return `<g><title>${esc(d.rotulo)}: ${gNum(d.valor)} (${pct(pc)})</title>${forma}${rotulo}</g>`;}).join("");
  const legenda=`<div class="g2-legenda">${dados.map((d,i)=>`<span><i class="g2-p${i+1}"></i>${esc(d.rotulo)} <strong>${gNum(d.valor)}</strong></span>`).join("")}</div>`;
  return `<svg class="g2-svg" viewBox="0 0 ${L} ${A}" width="${L}" height="${A}" role="img">${fatias}</svg>${legenda}`;
}
// Cores também dentro do SVG (atributo style lido das variáveis), para nunca sair preto.
function gCoresSvg(raiz){
  const escuro=document.documentElement.getAttribute("data-tema")==="escuro";
  const reserva=escuro?{"--g-forte":"#FF7733","--g-claro":"#6B2E12","--p-1":"#FFC4A0","--p-2":"#FF7733","--p-3":"#D9561A","--p-4":"#9A3A10","--p-5":"#5A2309","--texto-suave":"#A89A8F","--laranja-texto":"#FF9C66","--borda":"#3D3129"}
    :{"--g-forte":"#C2410C","--g-claro":"#FFD2B5","--p-1":"#9A3412","--p-2":"#DC561B","--p-3":"#FF8A4C","--p-4":"#FFB98F","--p-5":"#FFD6BD","--texto-suave":"#6E6157","--laranja-texto":"#B8430D","--borda":"#E3D8CE"};
  const css=getComputedStyle(document.documentElement),v=n=>css.getPropertyValue(n).trim()||reserva[n];
  const mapa={".g2-forte":v("--g-forte"),".g2-claro":v("--g-claro"),".g2-eixo":v("--texto-suave"),".g2-rotulo":v("--texto-suave"),
    ".g2-rotulo-p":v("--texto-suave"),".g2-valor":v("--laranja-texto"),".g2-p1":v("--p-1"),".g2-p2":v("--p-2"),".g2-p3":v("--p-3"),".g2-p4":v("--p-4"),".g2-p5":v("--p-5")};
  for(const [sel,cor] of Object.entries(mapa))if(cor)raiz.querySelectorAll(`svg ${sel}`).forEach(el=>el.setAttribute("fill",cor));
  const borda=v("--borda");if(borda)raiz.querySelectorAll("svg .g2-grade").forEach(el=>el.setAttribute("stroke",borda));
}
function gLegenda(series){return `<div class="g2-legenda">${series.map((s,i)=>`<span><i class="${i?"g2-claro":"g2-forte"}"></i>${esc(s)}</span>`).join("")}</div>`;}
function gBloco(id,titulo,nota,largo=false){return `<section class="g2-bloco${largo?" largo":""}"><h3>${titulo}</h3>${nota?`<p class="g2-nota">${nota}</p>`:""}<div class="g2-area" id="${id}"></div></section>`;}
function periodoGraficos(){return {de:document.getElementById("graficosDe").value,ate:document.getElementById("graficosAte").value};}
function mesGraficos(mes){
  const [a,m]=mes.split("-").map(Number),fim=new Date(a,m,0).getDate();
  document.getElementById("graficosDe").value=`${mes}-01`;
  document.getElementById("graficosAte").value=`${mes}-${String(fim).padStart(2,"0")}`;
}
async function carregarGraficosCredito(){
  if(!document.getElementById("graficosDe").value){const mes=hojeIso().slice(0,7);document.getElementById("graficosMes").value=mes;mesGraficos(mes);}
  const {de,ate}=periodoGraficos();
  if(!de||!ate||ate<de){toast("Escolha o período (de/até).");return;}
  graficosResposta=await api(`${BASE}/relatorio?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}`);
  desenharGraficosCredito();
}
function desenharGraficosCredito(){
  const r=graficosResposta,painel=document.getElementById("painelGraficos");
  if(!r)return;
  if(!r.graficos){painel.innerHTML=`<p class="peq">Os gráficos aparecem depois que o servidor for reiniciado.</p>`;return;}
  const g=r.graficos,ind=g.indicadores,t=r.totais;
  const tile=(rotulo,valor,detalhe="")=>`<div class="g2-tile"><span class="g2-tile-rotulo">${rotulo}</span><strong>${valor}</strong>${detalhe?`<small>${detalhe}</small>`:""}</div>`;
  const periodo=`${dataCurta(r.inicio)}/${r.inicio.slice(0,4)} a ${dataCurta(r.fim)}/${r.fim.slice(0,4)}`;
  painel.innerHTML=`<p class="g2-periodo">Check-in e cobranças de ${periodo}</p>
    <div class="g2-tiles">${tile("Entraram para cobrar",gNum(ind.identificadas),"sem crédito ou parcial")}${tile("Cobradas ou pagas antes do check-in",pct(ind.taxa))}${tile("Cobranças feitas",gNum(ind.cobrancas),"equipe + recepção")}${tile("Valor garantido",brl(ind.valor_garantido))}</div>
    <div class="g2-grade-blocos">
      ${gBloco("g2Canal","Por canal de venda","cobradas ou pagas antes do check-in, sobre as que entraram para cobrar")}
      ${gBloco("g2Semana","Cobranças por dia da semana","")}
      ${gBloco("g2Pizza","O que aconteceu com as reservas","reservas com check-in no período")}
      <section class="g2-bloco"><h3>Indicadores</h3><div class="g2-indicadores">
        ${tile("Valor ainda sem cobrança",brl(ind.valor_sem_cobranca),"não cobradas e cartão inválido")}
        ${tile("Antecedência média",ind.antecedencia_media==null?"—":`${gNum(ind.antecedencia_media)} dia(s)`,"da cobrança da equipe ao check-in")}
        ${tile("Dia com mais cobranças",ind.dia_mais_cobrancas?dataCurta(ind.dia_mais_cobrancas):"—")}
        ${tile("Cobradas pela recepção",gNum(ind.recepcao_marcadas+ind.recepcao_lancadas),`${ind.recepcao_marcadas} marcada(s) · ${ind.recepcao_lancadas} lançada(s) · ${brl(ind.valor_recepcao)}`)}
        ${tile("Cartões inválidos marcados",gNum(ind.invalidas))}
      </div></section>
      ${gBloco("g2Dia","Cobranças por dia","pelo dia em que a cobrança foi feita",true)}
      ${gBloco("g2Hotel","Por hotel","% cobradas ou pagas antes do check-in, do maior para o menor")}
      ${gBloco("g2Antecedencia","Dias entre a cobrança e o check-in","cobranças da equipe e da recepção")}
      ${gBloco("g2Valor","Valor das reservas, pelo resultado","",true)}
    </div>`;
  const larg=id=>document.getElementById(id).clientWidth||320;
  const SERIES=["Equipe","Recepção"];
  const canal=g.por_canal;
  document.getElementById("g2Canal").innerHTML=canal.length?gLegenda(["Cobradas ou pagas antes do check-in","Entraram para cobrar"])
    +gBarrasH(canal.map(c=>({rotulo:c.canal,valor:c.antes,fundo:c.entraram,dica:`${c.canal}: ${c.antes} de ${c.entraram} (${pct(c.taxa)})`})),{largura:larg("g2Canal"),fmt:(v,d)=>`${v} de ${d.fundo}`}):`<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  document.getElementById("g2Semana").innerHTML=gLegenda(SERIES)+gColunas(g.dia_semana.map(d=>({rotulo:d.dia.slice(0,3),valores:[d.equipe,d.recepcao]})),{largura:larg("g2Semana"),series:SERIES});
  document.getElementById("g2Pizza").innerHTML=gPizza([
    {rotulo:"Cobradas",valor:t.cobradas},{rotulo:"Pagas no HITS",valor:t.pagas},{rotulo:"Cobradas após o check-in",valor:t.cobradas_tarde},
    {rotulo:"Cartão inválido",valor:t.invalidas},{rotulo:"Não cobradas",valor:t.nao_cobradas}],{largura:larg("g2Pizza")});
  document.getElementById("g2Dia").innerHTML=gLegenda(SERIES)+gColunas(g.por_dia.map(d=>({rotulo:dataCurta(d.dia),valores:[d.equipe,d.recepcao]})),{largura:larg("g2Dia"),altura:260,series:SERIES});
  const hoteis=[...g.por_hotel].filter(h=>h.identificadas).sort((a,b)=>(b.taxa??-1)-(a.taxa??-1)||a.hotel.localeCompare(b.hotel));
  document.getElementById("g2Hotel").innerHTML=hoteis.length?gBarrasH(hoteis.map(h=>({rotulo:h.hotel.replace(/^Tri Hotel (& )?/,""),valor:h.taxa||0,dica:`${h.hotel}: ${h.antes} de ${h.identificadas} (${pct(h.taxa)})`})),
    {largura:larg("g2Hotel"),max:1,fmt:v=>pct(v).replace(",0%","%"),fmtEixo:v=>`${Math.round(v*100)}%`}):`<p class="peq g2-vazio">Nenhuma reserva no período.</p>`;
  document.getElementById("g2Antecedencia").innerHTML=gColunas(g.antecedencia.map(a=>({rotulo:a.rotulo.replace(" do check-in","").replace(" antes","").replace(" ou mais","+").replace("No dia","No dia"),valores:[a.reservas],dica:`${a.rotulo}: ${a.reservas}`})),{largura:larg("g2Antecedencia")});
  document.getElementById("g2Valor").innerHTML=gBarrasH(g.valor_por_resultado.map(v=>({rotulo:v.rotulo,valor:v.valor})),
    {largura:larg("g2Valor"),fmt:v=>brl(v),fmtEixo:v=>v>=1e6?`${gNum(v/1e6)} mi`:v>=1e3?`${gNum(v/1e3)} mil`:gNum(v)});
  gCoresSvg(painel);
}
document.getElementById("graficosMes").addEventListener("change",e=>{if(!e.target.value)return;mesGraficos(e.target.value);carregarGraficosCredito().catch(err=>toast(err.message));});
["graficosDe","graficosAte"].forEach(id=>document.getElementById(id).addEventListener("change",()=>{document.getElementById("graficosMes").value="";carregarGraficosCredito().catch(err=>toast(err.message));}));
let graficosRedesenho=0;
window.addEventListener("resize",()=>{clearTimeout(graficosRedesenho);graficosRedesenho=setTimeout(()=>{if(!document.getElementById("graficosCredito").classList.contains("hidden"))desenharGraficosCredito();},150);});
function baixarRelatorioCredito(modelo){
  const {de,ate}=periodoRelatorio();
  if(!de||!ate){toast("Escolha o período (de/até).");return;}
  if(ate<de){toast("A data final é antes da inicial.");return;}
  window.location.href=`${BASE}/relatorio/extrair?de=${encodeURIComponent(de)}&ate=${encodeURIComponent(ate)}${modelo?"&modelo=true":""}`;
}
async function gerarRelatorioCredito(){
  const mes=document.getElementById("relatorioMes").value;
  if(!mes){toast("Para guardar, escolha um mês inteiro no campo Mês.");return;}
  const ja=relatorioGuardados.find(x=>x.mes===mes);
  if(ja&&!await confirmar({titulo:`Substituir o relatório de ${mesBr(mes)}?`,texto:`O guardado em ${dataHora(ja.gerado_em)} por ${ja.usuario||"—"} dá lugar a um novo, com os números de agora.`,ok:"Substituir"}))return;
  try{
    await api(`${BASE}/relatorio/gerar`,{method:"POST",body:JSON.stringify({mes})});
    toast(`Relatório de ${mesBr(mes)} gerado e guardado.`);
    await carregarRelatorioCredito();
  }catch(e){toast(e.message);}
}
function hojeIso(){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;}
document.getElementById("recepcaoForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const campo=id=>document.getElementById(id);
  const quantidade=Number(campo("recepcaoQtd").value);
  if(!Number.isInteger(quantidade)||quantidade<1){toast("Informe quantas reservas a recepção cobrou.");return;}
  const valor=campo("recepcaoValor").value;
  const corpo={dia:campo("recepcaoDia").value,hotel:campo("recepcaoHotel").value||null,quantidade,
    valor:valor===""?null:Number(valor),observacao:campo("recepcaoObs").value||null};
  const botao=e.submitter||e.target.querySelector("button[type=submit]");
  botao.disabled=true;
  try{
    await api(`${BASE}/recepcao`,{method:"POST",body:JSON.stringify(corpo)});
    toast(`Lançado: ${quantidade} reserva(s) cobradas pela recepção em ${dataCurta(corpo.dia)}.`);
    campo("recepcaoQtd").value="";campo("recepcaoValor").value="";campo("recepcaoObs").value="";
    const {de,ate}=periodoRelatorio();
    if(de&&ate&&(corpo.dia<de||corpo.dia>ate))toast(`Lançado em ${dataCurta(corpo.dia)}, fora do período mostrado.`);
    await carregarRelatorioCredito();
  }catch(err){toast(err.message);}
  finally{botao.disabled=false;}
});
document.getElementById("recepcaoLista").addEventListener("click",async e=>{
  const b=e.target.closest("[data-apagar-recepcao]");if(!b)return;
  const linha=b.closest("tr");
  if(!await confirmar({titulo:"Apagar este lançamento da recepção?",texto:`${linha.cells[2].textContent} reserva(s) em ${linha.cells[0].textContent}${linha.cells[1].textContent!=="—"?" — "+linha.cells[1].textContent:""}. Sai dos relatórios extraídos daqui em diante.`,ok:"Apagar",perigo:true}))return;
  try{
    await api(`${BASE}/recepcao/${encodeURIComponent(b.dataset.apagarRecepcao)}`,{method:"DELETE"});
    toast("Lançamento apagado.");
    await carregarRelatorioCredito();
  }catch(err){toast(err.message);}
});
document.getElementById("relatorioMes").addEventListener("change",e=>{
  const mes=e.target.value;if(!mes)return;
  const [a,m]=mes.split("-").map(Number);
  document.getElementById("relatorioDe").value=`${mes}-01`;
  document.getElementById("relatorioAte").value=`${mes}-${String(new Date(a,m,0).getDate()).padStart(2,"0")}`;
  carregarRelatorioCredito().catch(e=>toast(e.message));
});
for(const id of ["relatorioDe","relatorioAte"])document.getElementById(id).addEventListener("change",()=>{
  const {de,ate}=periodoRelatorio();
  if(de&&ate&&ate>=de)carregarRelatorioCredito().catch(e=>toast(e.message));
});

document.getElementById("cobrancasDia").value=hojeIso();
showTab(location.hash==="#graficos"?"graficosCredito":"relatorioCredito");

</script>
</body>
</html>
'''


# ======================================================================= demo
def _demo(saida: str) -> None:
    """Banco de exemplo (arquivo temporário), coleta falsa, marcas e o Excel."""
    import random
    import tempfile

    global DB_PATH
    DB_PATH = Path(tempfile.mkdtemp()) / "demo.db"
    criar_tabelas()
    random.seed(7)
    hoje = date.today()
    inicio, fim = hoje - timedelta(days=14), hoje + timedelta(days=14)
    hoteis = {"Tri Hotel Canela": 1, "Tri Hotel Lajeado": 2, "Tri Hotel Xanxere": 3}
    canais = ("BOOKING", "BOOKING", "EXPEDIA", "DECOLAR", "MOTOR DE RESERVAS")
    itens = {h: [] for h in hoteis}
    for n in range(1, 121):
        hotel = random.choice(list(hoteis))
        check_in = inicio + timedelta(days=random.randrange((fim - inicio).days + 1))
        itens[hotel].append({"IdReservation": 1000 + n, "Status": 1, "IsGroup": "NÃO",
                             "CreditStateDesc": random.choice(("Nenhum", "Nenhum", "Parcial", "Total")),
                             "CheckIn": f"{check_in}T00:00:00", "CheckOut": f"{check_in + timedelta(days=2)}T00:00:00",
                             "Amount": random.randrange(300, 1500), "MainGuest": f"Hóspede {n}",
                             "SalesChannelName": random.choice(canais), "IdReservationChannelManager": f"L{n}"})

    def get(caminho, codigo):
        if caminho.startswith("Reservation?"):
            hotel = next(h for h, c in hoteis.items() if c == codigo)
            de, ate = re.search(r"CheckInStartDate=([\d-]+)&CheckInEndDate=([\d-]+)", caminho).groups()
            return {"data": [i for i in itens[hotel] if de <= i["CheckIn"][:10] <= ate]}
        return {"NoteTypes": [], "Company": {"CompanyName": "TRI HOTEL"}, "Credits": [{"Value": 100}]}

    coletar_e_registrar(ApiPorChave(get, hoteis), list(hoteis), inicio.isoformat(), fim.isoformat())
    for r in listar(hoje):
        sorteio = random.random()
        if sorteio < 0.45:
            marcar(random.choice(("Ana", "Bruno", "Carla")), r["hotel"], r["voucher"], "cobrado")
        elif sorteio < 0.55:
            marcar("Ana", r["hotel"], r["voucher"], "cobrado", recepcao=True)
        elif sorteio < 0.62:
            marcar("Bruno", r["hotel"], r["voucher"], "cartao_invalido")
    # Espalha as marcas pelos dias antes do check-in (no exemplo, todas seriam de hoje).
    with connect() as conn:
        for m in conn.execute("SELECT id, check_in FROM credito_marcas").fetchall():
            ultimo = min(date.fromisoformat(m["check_in"]), hoje)
            dia = ultimo - timedelta(days=random.choice((0, 0, 0, 1, 1, 2, 3, 5, 9)))
            dia = max(dia, inicio)
            conn.execute("UPDATE credito_marcas SET marcada_em=? WHERE id=?",
                         (f"{dia}T{random.randrange(8, 18):02d}:{random.randrange(60):02d}:00", m["id"]))
    lancar_recepcao(hoje.isoformat(), "Tri Hotel Canela", 4, 1800.0, "exemplo", "Ana")
    Path(saida).write_bytes(planilha_periodo(inicio, fim, dados_periodo(inicio, fim), list(hoteis)))
    print(f"Excel de exemplo: {saida}")


def _servir(porta: int = 8770) -> None:
    """Dados de exemplo e as telas em http://127.0.0.1:<porta>/credito/relatorios (sem login)."""
    import tempfile

    import uvicorn
    from fastapi import FastAPI

    _demo(str(Path(tempfile.mkdtemp()) / "exemplo.xlsx"))
    app = FastAPI()
    app.include_router(criar_rotas(hoteis_da_rede=lambda: ["Tri Hotel Canela", "Tri Hotel Lajeado", "Tri Hotel Xanxere"]))
    print(f"Abra http://127.0.0.1:{porta}/credito/relatorios")
    uvicorn.run(app, host="127.0.0.1", port=porta, log_level="warning")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--demo":
        logging.basicConfig(level=logging.INFO)
        _demo(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "--servir":
        _servir(int(sys.argv[2]) if len(sys.argv) > 2 else 8770)
    else:
        print(__doc__.split("\n\n")[0])
        print("Uso: python relatorio_credito.py --demo exemplo.xlsx  |  --servir [porta]")
