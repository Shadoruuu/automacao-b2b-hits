"""Interface web da automação B2B.

Login no mesmo modelo da aplicação de governança da TRI Hotéis (o primeiro
acesso cria a conta ADMIN, que cadastra os operadores), uma tela para cada
robô — inserção e conferência, só conferência, cancelamento (ver robo.py) —
e log das operações feitas no HITS.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from hashlib import pbkdf2_hmac, sha256

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from integrations.hits.limpeza import limpar_capturas_antigas

from . import agenda, banco, credito, credito_relatorio, noshow, robo
from .banco import TIPOS_LOG, WEB_DIR, connect, init_db, now, registrar_log

STATIC_DIR = WEB_DIR / "static"
SESSION_COOKIE = "tri_b2b_session"
SESSION_HOURS = 8
PASSWORD_ITERATIONS = 260_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def public_user(row) -> dict:
    # Crédito escreve no HITS: só para quem o ADMIN liberou (o ADMIN sempre tem).
    credito_liberado = row["role"] == "admin" or bool(row["credito"])
    return {"username": row["username"], "display_name": row["display_name"], "role": row["role"],
            "credito": credito_liberado}


log = logging.getLogger(__name__)


async def _limpeza_diaria() -> None:
    """Apaga capturas de erro antigas ao subir e depois a cada 24 h."""
    while True:
        try:
            await asyncio.to_thread(limpar_capturas_antigas)
        except Exception:  # noqa: BLE001 — limpeza nunca derruba o servidor
            log.exception("Falha na limpeza das capturas de tela")
        await asyncio.sleep(24 * 60 * 60)


async def _trabalhos_automaticos() -> None:
    """Leitura dos e-mails e conferência automáticas (web/agenda.py)."""
    # Junto do banco: nos testes o banco (e a agenda) ficam numa pasta temporária.
    agenda.AGENDA = agenda.Agenda(arquivo=banco.DB_PATH.parent / "data" / "agenda.json")
    while True:
        await asyncio.sleep(agenda.GIRO_S)
        try:
            await asyncio.to_thread(agenda.AGENDA.giro)
        except Exception:  # noqa: BLE001
            log.exception("Falha na agenda automática")
        try:   # Crédito: relatório do mês anterior, todo dia 10 (sem requisição ao HITS)
            await asyncio.to_thread(credito_relatorio.entregar_se_devido, None, credito.hoteis_da_rede())
        except Exception:  # noqa: BLE001
            log.exception("Falha ao gerar o relatório mensal do Crédito")


def _estado_agenda() -> dict | None:
    return agenda.AGENDA.estado() if agenda.AGENDA else None


class PedidoAgenda(BaseModel):
    trabalhos: list[str] | None = None   # None = leitura e inserção
    minutos: int | None = None           # só ao retomar; None = o intervalo de antes


def _agenda_ou_503() -> agenda.Agenda:
    if not agenda.AGENDA:
        raise HTTPException(503, "A agenda automática ainda está subindo. Tente em 1 minuto.")
    return agenda.AGENDA


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:   # anotações do Crédito que ficaram na fila quando o servidor parou
        credito.disparar_escrita("Automático")
    except Exception:  # noqa: BLE001 — nunca impede o servidor de subir
        log.exception("Falha ao retomar as anotações do Crédito")
    tarefas = [asyncio.create_task(_limpeza_diaria()), asyncio.create_task(_trabalhos_automaticos())]
    yield
    for tarefa in tarefas:
        tarefa.cancel()


app = FastAPI(title="Automação B2B - TRI Hotéis", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class Credentials(BaseModel):
    username: str
    password: str


class NewAccount(BaseModel):
    username: str
    display_name: str
    password: str


def validate_account(username: str, display_name: str, password: str) -> tuple[str, str]:
    username = username.strip()
    display_name = display_name.strip()
    if len(username) < 3 or len(username) > 40 or any(char.isspace() for char in username):
        raise HTTPException(400, "O usuário deve ter de 3 a 40 caracteres e não pode conter espaços.")
    if not display_name or len(display_name) > 100:
        raise HTTPException(400, "Informe um nome de exibição válido.")
    if len(password) < 8:
        raise HTTPException(400, "A senha deve ter pelo menos 8 caracteres.")
    return username, display_name


def require_user(request: Request) -> dict:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Faça login para continuar.")
    with connect() as conn:
        row = conn.execute("""
            SELECT u.username, u.display_name, u.role, u.credito
            FROM sessions s JOIN users u ON u.username = s.username
            WHERE s.token_hash = ? AND s.expires_at > ?
        """, (token_hash(token), now())).fetchone()
    if row is None:
        raise HTTPException(401, "Sua sessão expirou. Entre novamente.")
    return public_user(row)


def require_admin(user=Depends(require_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Acesso exclusivo ao ADMIN.")
    return user


def require_credito(user=Depends(require_user)) -> dict:
    if not user["credito"]:
        raise HTTPException(403, "Seu acesso não inclui o Crédito. Peça ao ADMIN para liberar.")
    return user


@app.get("/", response_class=HTMLResponse)
def home():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/auth/status")
def auth_status(request: Request):
    with connect() as conn:
        configured = conn.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone() is not None
    try:
        user = require_user(request)
    except HTTPException:
        user = None
    return {"configured": configured, "user": user}


@app.post("/api/auth/setup")
def setup_admin(data: NewAccount):
    username, display_name = validate_account(data.username, data.display_name, data.password)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
            raise HTTPException(409, "O ADMIN inicial já foi criado.")
        conn.execute(
            "INSERT INTO users(username, display_name, role, password_hash, created_at) VALUES (?, ?, 'admin', ?, ?)",
            (username, display_name, hash_password(data.password), now()))
    return {"ok": True}


@app.post("/api/auth/login")
def login(data: Credentials, response: Response):
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (data.username.strip(),)).fetchone()
    if row is None or not verify_password(data.password, row["password_hash"]):
        raise HTTPException(401, "Usuário ou senha incorretos.")
    token = secrets.token_urlsafe(32)
    expires = datetime.now() + timedelta(hours=SESSION_HOURS)
    with connect() as conn:
        conn.execute("INSERT INTO sessions(token_hash, username, expires_at) VALUES (?, ?, ?)",
                     (token_hash(token), row["username"], expires.isoformat(timespec="seconds")))
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", secure=False,
                        max_age=SESSION_HOURS * 60 * 60, path="/")
    return {"ok": True, "user": public_user(row)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/admin/users")
def list_users(user=Depends(require_admin)):
    with connect() as conn:
        rows = conn.execute(
            "SELECT username, display_name, role, credito, created_at FROM users "
            "ORDER BY role, display_name COLLATE NOCASE"
        ).fetchall()
    return [{**dict(row), "credito": row["role"] == "admin" or bool(row["credito"])} for row in rows]


class AcessoCredito(BaseModel):
    liberado: bool


@app.put("/api/admin/users/{username}/credito")
def liberar_credito(username: str, data: AcessoCredito, user=Depends(require_admin)):
    with connect() as conn:
        target = conn.execute("SELECT username, role FROM users WHERE username = ? COLLATE NOCASE",
                              (username,)).fetchone()
        if target is None:
            raise HTTPException(404, "Usuário não encontrado.")
        if target["role"] != "operador":
            raise HTTPException(403, "O ADMIN sempre tem acesso ao Crédito.")
        conn.execute("UPDATE users SET credito = ? WHERE username = ?", (int(data.liberado), target["username"]))
    return {"ok": True}


@app.post("/api/admin/users", status_code=201)
def create_operator(data: NewAccount, user=Depends(require_admin)):
    username, display_name = validate_account(data.username, data.display_name, data.password)
    with connect() as conn:
        if conn.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone():
            raise HTTPException(409, "Este usuário já existe.")
        conn.execute(
            "INSERT INTO users(username, display_name, role, password_hash, created_at) VALUES (?, ?, 'operador', ?, ?)",
            (username, display_name, hash_password(data.password), now()))
    return {"ok": True}


@app.delete("/api/admin/users/{username}")
def delete_user(username: str, user=Depends(require_admin)):
    with connect() as conn:
        target = conn.execute("SELECT username, role FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if target is None:
            raise HTTPException(404, "Usuário não encontrado.")
        if target["role"] != "operador":
            raise HTTPException(403, "Esta ação só pode excluir contas de operador.")
        conn.execute("DELETE FROM users WHERE username = ? COLLATE NOCASE", (target["username"],))
    return {"ok": True}


# ------------------------------------------------------------- coleta
class PedidoInsercao(BaseModel):
    entry_ids: list[str] | None = None   # None = todas as pendentes


@app.get("/api/coleta")
def estado_coleta(user=Depends(require_user)):
    reservas, ultima = _fila("reserva")
    for reserva in reservas:
        reserva["categoria_diferente"] = robo.categoria_diferente(reserva["categoria"], reserva["categoria_alocada"])
    return {"robo": robo.instantaneo("insercao"), "robos": robo.instantaneos(), "agenda": _estado_agenda(),
            "reservas": reservas, "ultima_coleta": ultima,
            "inseriveis": list(robo.INSERIVEIS), "inseriveis_em_lote": list(robo.INSERIVEIS_EM_LOTE)}


def _fila(tipo: str) -> tuple[list[dict], dict | None]:
    """Linhas da fila de um tipo ('reserva' ou 'cancelamento') e a última coleta."""
    with connect() as conn:
        linhas = [dict(linha) for linha in conn.execute("""
            SELECT entry_id, recebido_em, assunto, localizador, hotel, check_in, check_out, hospede,
                   composicao, categoria, categoria_alocada, valor, status, detalhe, voucher, atualizado_em
            FROM fila WHERE tipo = ? ORDER BY recebido_em
        """, (tipo,)).fetchall()]
        ultima = conn.execute(
            "SELECT criado_em, detalhe, usuario FROM log_operacoes WHERE tipo='coleta' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return linhas, dict(ultima) if ultima else None


@app.post("/api/coleta/iniciar", status_code=202)
def iniciar_coleta(user=Depends(require_user)):
    try:
        robo.iniciar_coleta(user["display_name"])
    except robo.RoboOcupado as erro:
        raise HTTPException(409, str(erro))
    return {"ok": True}


@app.post("/api/coleta/inserir", status_code=202)
def iniciar_insercao(data: PedidoInsercao, user=Depends(require_user)):
    try:
        quantidade = robo.iniciar_insercao(user["display_name"], data.entry_ids)
    except robo.RoboOcupado as erro:
        raise HTTPException(409, str(erro))
    except ValueError as erro:
        raise HTTPException(400, str(erro))
    return {"ok": True, "quantidade": quantidade}


@app.get("/api/robos")
def estado_robos(user=Depends(require_user)):
    return {"robos": robo.instantaneos(), "agenda": _estado_agenda()}


@app.post("/api/agenda/pausar")
def pausar_agenda(data: PedidoAgenda, user=Depends(require_user)):
    """Pausa a leitura e a inserção automáticas (pedido de 2026-12-10)."""
    alvo = _agenda_ou_503()
    try:
        alvo.pausar(data.trabalhos)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from erro
    nomes = ", ".join(data.trabalhos or agenda.CONTROLAVEIS)
    registrar_log("ocorrencia", f"Automático pausado ({nomes}).", usuario=user["display_name"])
    return {"agenda": alvo.estado()}


@app.post("/api/agenda/retomar")
def retomar_agenda(data: PedidoAgenda, user=Depends(require_user)):
    """Retoma a leitura e a inserção automáticas, no intervalo escolhido."""
    alvo = _agenda_ou_503()
    try:
        alvo.retomar(data.trabalhos, data.minutos)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from erro
    estado = alvo.estado()
    nomes = data.trabalhos or list(agenda.CONTROLAVEIS)
    cada = ", ".join(f"{n} a cada {estado[n]['intervalo_min']} min" for n in nomes)
    registrar_log("ocorrencia", f"Automático retomado ({cada}).", usuario=user["display_name"])
    return {"agenda": estado}


@app.post("/api/robos/{nome}/parar")
def parar(nome: str, user=Depends(require_user)):
    if nome not in robo.ROBOS:
        raise HTTPException(404, "Robô desconhecido.")
    if not robo.instantaneo(nome)["rodando"]:
        raise HTTPException(409, "Nada em andamento neste robô.")
    robo.pedir_parada(nome)
    return {"ok": True}


# ------------------------------------------------------------- cancelamento
class PedidoCancelamento(BaseModel):
    entry_ids: list[str] | None = None   # None = todos os pendentes


@app.get("/api/cancelamento")
def estado_cancelamento(user=Depends(require_user)):
    cancelamentos, ultima = _fila("cancelamento")
    return {"robo": robo.instantaneo("cancelamento"), "robos": robo.instantaneos(), "agenda": _estado_agenda(),
            "cancelamentos": cancelamentos, "ultima_coleta": ultima,
            "cancelaveis": list(robo.CANCELAVEIS), "cancelaveis_em_lote": list(robo.CANCELAVEIS_EM_LOTE)}


@app.post("/api/cancelamento/iniciar", status_code=202)
def iniciar_cancelamento(data: PedidoCancelamento, user=Depends(require_user)):
    try:
        quantidade = robo.iniciar_cancelamento(user["display_name"], data.entry_ids)
    except robo.RoboOcupado as erro:
        raise HTTPException(409, str(erro))
    except ValueError as erro:
        raise HTTPException(400, str(erro))
    return {"ok": True, "quantidade": quantidade}


# ------------------------------------------------------------- log
@app.get("/api/log")
def listar_log(tipo: str | None = None, busca: str | None = None, limite: int = 300,
               user=Depends(require_user)):
    if tipo and tipo not in TIPOS_LOG:
        raise HTTPException(400, "Tipo de registro desconhecido.")
    filtros, parametros = [], []
    if tipo:
        filtros.append("tipo = ?")
        parametros.append(tipo)
    if busca and busca.strip():
        termo = f"%{busca.strip()}%"
        filtros.append("(localizador LIKE ? OR voucher LIKE ? OR hotel LIKE ? OR detalhe LIKE ? OR usuario LIKE ?)")
        parametros += [termo] * 5
    where = f"WHERE {' AND '.join(filtros)}" if filtros else ""
    with connect() as conn:
        linhas = conn.execute(
            f"SELECT id, criado_em, tipo, localizador, voucher, hotel, detalhe, usuario FROM log_operacoes "
            f"{where} ORDER BY id DESC LIMIT ?", (*parametros, max(1, min(limite, 1000)))).fetchall()
        totais = dict(conn.execute("SELECT tipo, COUNT(*) FROM log_operacoes GROUP BY tipo").fetchall())
    registros = [dict(linha) for linha in linhas]
    # NO SHOW: a remoção que ainda vale ganha o botão "Restaurar" no Log.
    if any(r["tipo"] == "noshow" and r["detalhe"].startswith(noshow.REMOVIDA_LOG) for r in registros):
        ainda = noshow.removidas()
        for r in registros:
            r["restauravel"] = (r["tipo"] == "noshow" and r["detalhe"].startswith(noshow.REMOVIDA_LOG)
                                and (r["hotel"], r["voucher"]) in ainda)
    return {"registros": registros, "totais": {t: totais.get(t, 0) for t in TIPOS_LOG}}


# ------------------------------------------------------------- conferência
class PedidoConferencia(BaseModel):
    localizadores: list[str] | None = None   # None = todas as conferíveis


@app.get("/api/conferencia")
def estado_conferencia(user=Depends(require_user)):
    reservas = robo.reservas_inseridas()
    with connect() as conn:
        ultimas = {linha["localizador"]: dict(linha) for linha in conn.execute("""
            SELECT c.localizador, c.voucher, c.conferido_em, c.resultado, c.campos_json, c.detalhe, c.usuario
            FROM conferencias c
            JOIN (SELECT localizador, MAX(id) AS id FROM conferencias GROUP BY localizador) u ON u.id = c.id
        """).fetchall()}
    for reserva in reservas:
        ultima = ultimas.get(reserva["localizador"])
        if ultima:
            ultima["campos"] = json.loads(ultima.pop("campos_json") or "null")
        reserva["ultima_conferencia"] = ultima
        reserva["conferivel"] = reserva["status"] in robo.CONFERIVEIS and reserva["tem_dados"]
    return {"robo": robo.instantaneo("conferencia"), "robos": robo.instantaneos(), "agenda": _estado_agenda(),
            "reservas": reservas}


@app.post("/api/conferencia/iniciar", status_code=202)
def iniciar_conferencia(data: PedidoConferencia, user=Depends(require_user)):
    try:
        quantidade = robo.iniciar_conferencia(user["display_name"], data.localizadores)
    except robo.RoboOcupado as erro:
        raise HTTPException(409, str(erro))
    except ValueError as erro:
        raise HTTPException(400, str(erro))
    return {"ok": True, "quantidade": quantidade}


# ------------------------------------------------------------- crédito
class PedidoColetaCredito(BaseModel):
    dias: int | None = None   # período de check-in a partir de hoje (1 a 60); None = padrão


class PedidoMarcaCredito(BaseModel):
    hotel: str
    voucher: str
    tipo: str   # 'cobrado' (Já cobrei) ou 'cartao_invalido'
    recepcao: bool = False   # 'cobrado' feito pela recepção


def _erro_credito(erro: Exception) -> HTTPException:
    if isinstance(erro, robo.RoboOcupado):
        return HTTPException(409, str(erro))
    if isinstance(erro, credito.MarcaOcupada):
        return HTTPException(409, str(erro))
    if isinstance(erro, LookupError):
        return HTTPException(404, str(erro))
    return HTTPException(400, str(erro))


@app.get("/api/credito")
def estado_credito(user=Depends(require_credito)):
    from automacao_credito.regras import DIAS_COBRAR_AGORA, DIAS_MAXIMO, DIAS_PADRAO

    return {"robo": robo.instantaneo("credito"), "robo_hits": robo.instantaneo("credito_hits"),
            "robos": robo.instantaneos(), "agenda": _estado_agenda(), "reservas": credito.listar(),
            "ultima_coleta": credito.ultima_coleta(), "pendentes_hits": len(credito.pendentes_hits()),
            "anotar_hits": credito.anotar_no_hits(),
            "dias": {"padrao": DIAS_PADRAO, "maximo": DIAS_MAXIMO, "cobrar_agora": DIAS_COBRAR_AGORA}}


@app.post("/api/credito/coletar", status_code=202)
def coletar_credito(data: PedidoColetaCredito, user=Depends(require_credito)):
    try:
        return {"ok": True, "hoteis": credito.iniciar_coleta(user["display_name"], data.dias)}
    except (robo.RoboOcupado, ValueError) as erro:
        raise _erro_credito(erro) from erro


@app.post("/api/credito/refazer", status_code=202)
def refazer_credito(user=Depends(require_credito)):
    try:
        return {"ok": True, "hoteis": credito.refazer_falhas(user["display_name"])}
    except (robo.RoboOcupado, ValueError) as erro:
        raise _erro_credito(erro) from erro


@app.post("/api/credito/marcar")
def marcar_credito(data: PedidoMarcaCredito, user=Depends(require_credito)):
    try:
        return credito.marcar(user["display_name"], data.hotel, data.voucher, data.tipo, recepcao=data.recepcao)
    except (LookupError, ValueError, credito.MarcaOcupada) as erro:
        raise _erro_credito(erro) from erro


@app.post("/api/credito/desfazer")
def desfazer_credito(data: PedidoMarcaCredito, user=Depends(require_credito)):
    try:
        credito.desfazer(user["display_name"], data.hotel, data.voucher, data.tipo)
    except (LookupError, ValueError, credito.MarcaOcupada) as erro:
        raise _erro_credito(erro) from erro
    return {"ok": True}


@app.post("/api/credito/marcas/{marca_id}/repetir")
def repetir_marca_credito(marca_id: int, user=Depends(require_credito)):
    try:
        credito.repetir(user["display_name"], marca_id)
    except (LookupError, ValueError) as erro:
        raise _erro_credito(erro) from erro
    return {"ok": True}


@app.post("/api/credito/anotar")
def anotar_pendentes_credito(user=Depends(require_credito)):
    """Retoma as anotações que ficaram na fila (o robô parou com erro)."""
    if not credito.anotar_no_hits():
        raise HTTPException(400, "A anotação no HITS está desligada (CREDITO_ANOTAR_HITS).")
    if not credito.pendentes_hits():
        raise HTTPException(400, "Nenhuma anotação esperando para ir ao HITS.")
    if not credito.disparar_escrita(user["display_name"]):
        raise HTTPException(409, "O robô das anotações já está trabalhando.")
    return {"ok": True}


@app.get("/api/credito/cobrancas")
def cobrancas_credito(dia: str, user=Depends(require_credito)):
    try:
        return credito.cobrancas(dia)
    except ValueError as erro:
        raise _erro_credito(erro) from erro


# ------------------------------------------------- relatório mensal do Crédito
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _resposta_pdf(arquivo: bytes, nome_simples: str, nome: str) -> Response:
    """Download do PDF; `nome_simples` (sem acento) é para navegador que não lê filename*."""
    from urllib.parse import quote

    return Response(arquivo, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{nome_simples}\"; filename*=UTF-8''{quote(nome)}"})


@app.get("/api/credito/cobrancas/pdf")
def pdf_cobrancas_credito(dia: str, user=Depends(require_credito)):
    """PDF das cobranças do dia no modelo da equipe (COBRANÇAS - DD_MM)."""
    try:
        arquivo = credito_relatorio.pdf_do_dia(dia)
    except (ValueError, LookupError) as erro:
        raise _erro_credito(erro) from erro
    return _resposta_pdf(arquivo, f"cobrancas-{dia}.pdf", credito_relatorio.nome_pdf_do_dia(dia))


@app.get("/api/credito/relatorio/situacao")
def pdf_situacao_credito(de: str, ate: str, quais: str = "todas", user=Depends(require_credito)):
    """PDF das reservas do período (check-in): todas, só as cobradas ou só as não cobradas."""
    try:
        inicio, fim = credito_relatorio.periodo(de, ate)
        arquivo = credito_relatorio.pdf_da_situacao(inicio, fim, quais)
    except (ValueError, LookupError) as erro:
        raise _erro_credito(erro) from erro
    return _resposta_pdf(arquivo, f"credito-{quais}-{inicio}-a-{fim}.pdf",
                         credito_relatorio.nome_pdf_da_situacao(inicio, fim, quais))


class PedidoRelatorioCredito(BaseModel):
    mes: str   # AAAA-MM (check-in)


def _periodo_relatorio(mes: str | None, de: str | None, ate: str | None):
    """(início, fim, mês ou None): de/até, senão o mês (padrão: o anterior)."""
    from datetime import date

    if de or ate:
        inicio, fim = credito_relatorio.periodo(de or ate, ate or de)
    else:
        inicio, fim = credito_relatorio.periodo_do_mes(mes or credito_relatorio.mes_anterior(date.today()))
    mes_inteiro = None
    if inicio.day == 1 and (inicio.year, inicio.month) == (fim.year, fim.month):
        candidato = f"{inicio:%Y-%m}"
        if credito_relatorio.periodo_do_mes(candidato)[1] == fim:
            mes_inteiro = candidato
    return inicio, fim, mes_inteiro


@app.get("/api/credito/relatorio")
def relatorio_credito(mes: str | None = None, de: str | None = None, ate: str | None = None,
                      user=Depends(require_credito)):
    """Prévia do período (por check-in, por dia da cobrança, equipe) e os relatórios guardados."""
    try:
        inicio, fim, mes_inteiro = _periodo_relatorio(mes, de, ate)
        conteudo = credito_relatorio.dados_periodo(inicio, fim)
    except ValueError as erro:
        raise _erro_credito(erro) from erro
    conteudo["graficos"] = credito_relatorio.graficos(conteudo)
    conteudo.pop("reservas")
    conteudo.pop("cobrancas")
    return {**conteudo, "mes": mes_inteiro,
            "guardado": credito_relatorio.guardado(mes_inteiro) if mes_inteiro else None,
            "guardados": credito_relatorio.guardados(), "dia_entrega": credito_relatorio.DIA_ENTREGA,
            "hoteis_rede": credito.hoteis_da_rede()}


@app.get("/api/credito/relatorio/extrair")
def extrair_relatorio_credito(de: str, ate: str, modelo: bool = False, user=Depends(require_credito)):
    """Relatório completo do período, com os números de agora (modelo=1: em branco)."""
    try:
        inicio, fim = credito_relatorio.periodo(de, ate)
        conteudo = None if modelo else credito_relatorio.dados_periodo(inicio, fim)
        arquivo = credito_relatorio.planilha_periodo(inicio, fim, conteudo, credito.hoteis_da_rede())
    except ValueError as erro:
        raise _erro_credito(erro) from erro
    nome = credito_relatorio.nome_extrato(inicio, fim)
    if modelo:
        nome = nome.replace(".xlsx", "-em-branco.xlsx")
    registrar_log("credito", f"Relatório do Crédito extraído: {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"
                             f"{' (em branco)' if modelo else ''}.", usuario=user["display_name"])
    return Response(arquivo, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


class LancamentoRecepcao(BaseModel):
    dia: str            # AAAA-MM-DD, dia em que a recepção cobrou
    hotel: str | None = None
    quantidade: int
    valor: float | None = None
    observacao: str | None = None


@app.post("/api/credito/recepcao")
def lancar_recepcao_credito(data: LancamentoRecepcao, user=Depends(require_credito)):
    """Quantas reservas a recepção cobrou num dia: entra nos relatórios pelo dia da cobrança."""
    try:
        return credito_relatorio.lancar_recepcao(data.dia, data.hotel, data.quantidade, data.valor,
                                                 data.observacao, user["display_name"])
    except ValueError as erro:
        raise _erro_credito(erro) from erro


@app.delete("/api/credito/recepcao/{id_}")
def apagar_recepcao_credito(id_: int, user=Depends(require_credito)):
    try:
        credito_relatorio.apagar_recepcao(id_, user["display_name"])
    except ValueError as erro:
        raise _erro_credito(erro) from erro
    return {"ok": True}


@app.post("/api/credito/relatorio/gerar")
def gerar_relatorio_credito(data: PedidoRelatorioCredito, user=Depends(require_credito)):
    try:
        return credito_relatorio.gerar(data.mes, user["display_name"], credito.hoteis_da_rede())
    except ValueError as erro:
        raise _erro_credito(erro) from erro


@app.get("/api/credito/relatorio/arquivo")
def arquivo_relatorio_credito(mes: str, modelo: bool = False, user=Depends(require_credito)):
    """O Excel do mês: o guardado (se houver), senão gerado na hora; modelo=1 sai em branco."""
    try:
        if modelo:
            conteudo, nome = credito_relatorio.planilha(mes, None, credito.hoteis_da_rede()), \
                f"credito-{mes}-em-branco.xlsx"
        else:
            caminho = credito_relatorio.arquivo_guardado(mes)
            conteudo = caminho.read_bytes() if caminho else credito_relatorio.planilha(
                mes, credito_relatorio.dados(mes), credito.hoteis_da_rede())
            nome = credito_relatorio.nome_arquivo(mes)
    except ValueError as erro:
        raise _erro_credito(erro) from erro
    return Response(conteudo, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


# ------------------------------------------------------------- NO SHOW
# Pedido de 2026-12-29 (docs/noshow.md): para todos os usuários; nada é gravado no HITS.
class PedidoColetaNoShow(BaseModel):
    dias: int | None = None


class PedidoMarcaNoShow(BaseModel):
    hotel: str
    voucher: str
    situacao: str   # cobrada, cancelada, aguardando; pendente desfaz
    observacao: str | None = None


def _erro_noshow(erro: Exception) -> HTTPException:
    if isinstance(erro, robo.RoboOcupado):
        return HTTPException(409, str(erro))
    if isinstance(erro, LookupError):
        return HTTPException(404, str(erro))
    return HTTPException(400, str(erro))


@app.get("/api/noshow")
def estado_noshow(user=Depends(require_user)):
    from automacao_noshow.regras import DIAS_MAXIMO, DIAS_PADRAO

    return {"robo": robo.instantaneo("noshow"), "robos": robo.instantaneos(), "reservas": noshow.listar(),
            "ultima_coleta": noshow.ultima_coleta(), "dias": {"padrao": DIAS_PADRAO, "maximo": DIAS_MAXIMO}}


@app.post("/api/noshow/coletar", status_code=202)
def coletar_noshow(data: PedidoColetaNoShow, user=Depends(require_user)):
    try:
        return {"ok": True, "hoteis": noshow.iniciar_coleta(user["display_name"], data.dias)}
    except (ValueError, robo.RoboOcupado) as erro:
        raise _erro_noshow(erro) from erro


@app.post("/api/noshow/refazer", status_code=202)
def refazer_noshow(user=Depends(require_user)):
    try:
        return {"ok": True, "hoteis": noshow.refazer_falhas(user["display_name"])}
    except (ValueError, robo.RoboOcupado) as erro:
        raise _erro_noshow(erro) from erro


@app.post("/api/noshow/marcar")
def marcar_noshow(data: PedidoMarcaNoShow, user=Depends(require_user)):
    try:
        return noshow.marcar(user["display_name"], data.hotel, data.voucher, data.situacao, data.observacao)
    except (LookupError, ValueError) as erro:
        raise _erro_noshow(erro) from erro


class PedidoRemocaoNoShow(BaseModel):
    hotel: str
    voucher: str
    motivo: str | None = None


@app.post("/api/noshow/remover")
def remover_noshow(data: PedidoRemocaoNoShow, user=Depends(require_user)):
    try:
        noshow.remover(user["display_name"], data.hotel, data.voucher, data.motivo)
    except (LookupError, ValueError) as erro:
        raise _erro_noshow(erro) from erro
    return {"ok": True}


@app.post("/api/noshow/restaurar")
def restaurar_noshow(data: PedidoRemocaoNoShow, user=Depends(require_user)):
    try:
        noshow.restaurar(user["display_name"], data.hotel, data.voucher)
    except (LookupError, ValueError) as erro:
        raise _erro_noshow(erro) from erro
    return {"ok": True}


@app.get("/api/noshow/relatorio")
def relatorio_noshow(de: str | None = None, ate: str | None = None, user=Depends(require_user)):
    try:
        dados = noshow.relatorio(*noshow.periodo_relatorio(de, ate))
    except ValueError as erro:
        raise _erro_noshow(erro) from erro
    dados["graficos"] = noshow.graficos(dados)
    return dados


@app.get("/api/noshow/relatorio/excel")
def excel_noshow(de: str | None = None, ate: str | None = None, user=Depends(require_user)):
    try:
        inicio, fim = noshow.periodo_relatorio(de, ate)
        arquivo = noshow.planilha(noshow.relatorio(inicio, fim))
    except ValueError as erro:
        raise _erro_noshow(erro) from erro
    return Response(arquivo, media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{noshow.nome_planilha(inicio, fim)}"'})
