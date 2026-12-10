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

from . import agenda, banco, robo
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
    return {"username": row["username"], "display_name": row["display_name"], "role": row["role"]}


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
            SELECT u.username, u.display_name, u.role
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
            "SELECT username, display_name, role, created_at FROM users ORDER BY role, display_name COLLATE NOCASE"
        ).fetchall()
    return [dict(row) for row in rows]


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
    return {"registros": [dict(linha) for linha in linhas], "totais": {t: totais.get(t, 0) for t in TIPOS_LOG}}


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
