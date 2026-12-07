"""Coleta de e-mails e inserção no HITS acionadas pela interface web.

Um trabalho por vez, numa thread própria (Outlook COM e Playwright síncrono
precisam ficar na mesma thread em que foram abertos). O andamento fica em
`ESTADO`, que a tela consulta a cada poucos segundos; o resultado de cada
e-mail fica na tabela `fila` e as operações no HITS em `log_operacoes`.

A coleta só lê: lista os não lidos, extrai cada voucher e diz se ele pode ser
gravado. A inserção relê o e-mail, extrai de novo e chama o mesmo
`inserir()` da linha de comando, numa única sessão do navegador. A
conferência reabre no HITS reservas já inseridas (registro do robô) e
compara com os dados do voucher guardados na criação.
"""
from __future__ import annotations

import json
import logging
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime

from integrations.hits import config as hits_config
from integrations.hits.adaptador_b2b import adaptar
from integrations.hits.erros import ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao
from integrations.hits.insercao_b2b import inserir, marcar_email_se_concluida, resumo_simulacao
from integrations.hits.intervencao import InterrupcaoManual
from integrations.hits.registro import Registro
from integrations.hits.regras import categoria_diferente
from integrations.hits.reserva import Reserva
from integrations.hits.retry import com_retry
from integrations.outlook.privacy import redigir_assunto

from .banco import connect, now, registrar_log

log = logging.getLogger(__name__)

# Status que "Inserir pendentes" processa. "conferir" só por botão na linha.
INSERIVEIS_EM_LOTE = ("pendente", "erro", "criada", "correcao_pendente")
INSERIVEIS = INSERIVEIS_EM_LOTE + ("conferir",)
ETAPAS = ("leitura", "criacao", "correcao", "conferencia")
# Status do registro do robô que a aba Conferência oferece.
CONFERIVEIS = ("concluida", "conferir")

_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="robo-b2b")
_LOCK = threading.Lock()
ESTADO: dict = {}


def _estado_inicial() -> dict:
    return {
        "rodando": False, "tipo": None, "usuario": None, "iniciado_em": None, "concluido_em": None,
        "total": 0, "feitos": 0, "atual": None, "etapa": None, "intervencao": None,
        "parar": False, "resultado": None, "erro": None, "mensagens": deque(maxlen=60),
    }


ESTADO.update(_estado_inicial())


def instantaneo() -> dict:
    with _LOCK:
        copia = dict(ESTADO)
        copia["mensagens"] = list(ESTADO["mensagens"])
    return copia


def _atualizar(**campos) -> None:
    with _LOCK:
        ESTADO.update(campos)


def _mensagem(texto: str, nivel: str = "info") -> None:
    with _LOCK:
        ESTADO["mensagens"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto, "nivel": nivel})


class _CapturaLog(logging.Handler):
    """Leva as mensagens do robô para o painel de progresso."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            texto = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        if "Intervenção manual pedida" in texto:
            _atualizar(intervencao=texto)
        elif ESTADO.get("intervencao"):
            _atualizar(intervencao=None)
        _mensagem(texto, "aviso" if record.levelno >= logging.WARNING else "info")


@contextmanager
def _capturando_log():
    raiz = logging.getLogger("integrations")
    handler = _CapturaLog(level=logging.INFO)
    nivel_anterior = raiz.level
    raiz.addHandler(handler)
    if raiz.level == logging.NOTSET or raiz.level > logging.INFO:
        raiz.setLevel(logging.INFO)
    try:
        yield
    finally:
        raiz.removeHandler(handler)
        raiz.setLevel(nivel_anterior)


# ----------------------------------------------------- acesso a Outlook/HITS
# Funções separadas para os testes trocarem por versões falsas.
@contextmanager
def abrir_outlook():
    from integrations.outlook.config import OutlookConfig
    from integrations.outlook.outlook_classic import OutlookClassicReader

    cfg = OutlookConfig.from_env()
    reader = OutlookClassicReader(cfg.mailbox_name)
    try:
        yield reader, cfg
    finally:
        reader.fechar()


def extrair_voucher(reader, cfg, mensagem) -> dict:
    from integrations.outlook.selecao import extrair_voucher_da_mensagem

    return extrair_voucher_da_mensagem(reader, cfg, mensagem)


def abrir_hits():
    from integrations.hits.sistema_reservas import SistemaReservas

    return SistemaReservas()


def abrir_registro() -> Registro:
    return Registro()


def validar_configuracao() -> list[str]:
    return hits_config.validar_configuracao()


# ------------------------------------------------------------ disparo
class RoboOcupado(RuntimeError):
    pass


def _disparar(tipo: str, usuario: str, total: int, funcao, *args) -> None:
    with _LOCK:
        if ESTADO["rodando"]:
            raise RoboOcupado("Já existe uma coleta ou inserção em andamento.")
        ESTADO.update(_estado_inicial())
        ESTADO.update(rodando=True, tipo=tipo, usuario=usuario, iniciado_em=now(), total=total)
    _EXECUTOR.submit(_executar, funcao, *args)


def _executar(funcao, *args) -> None:
    try:
        with _capturando_log():
            resultado = funcao(*args)
        _atualizar(resultado=resultado)
        _mensagem(resultado)
    except Exception as erro:  # noqa: BLE001 — vai para a tela, não derruba o servidor
        log.exception("Trabalho do robô falhou")
        _atualizar(erro=str(erro) or erro.__class__.__name__)
        _mensagem(f"Interrompido: {erro}", "erro")
    finally:
        with connect() as conn:   # nada fica preso como "na fila" se o trabalho parou no meio
            conn.execute("UPDATE fila SET status='pendente', atualizado_em=? WHERE status IN ('aguardando', 'inserindo')",
                         (now(),))
        _atualizar(rodando=False, atual=None, etapa=None, intervencao=None, concluido_em=now())


def iniciar_coleta(usuario: str, automatico: bool = False) -> None:
    _disparar("coleta", usuario, 0, executar_coleta, usuario, automatico)


def iniciar_insercao(usuario: str, entry_ids: list[str] | None) -> int:
    with connect() as conn:
        if entry_ids is None:
            linhas = conn.execute(
                f"SELECT entry_id FROM fila WHERE status IN ({','.join('?' * len(INSERIVEIS_EM_LOTE))}) "
                "ORDER BY recebido_em", INSERIVEIS_EM_LOTE).fetchall()
        else:
            linhas = conn.execute(
                f"SELECT entry_id FROM fila WHERE status IN ({','.join('?' * len(INSERIVEIS))}) "
                f"AND entry_id IN ({','.join('?' * len(entry_ids))}) ORDER BY recebido_em",
                (*INSERIVEIS, *entry_ids)).fetchall()
    ids = [linha["entry_id"] for linha in linhas]
    if not ids:
        raise ValueError("Nenhuma reserva pendente para inserir.")
    _disparar("insercao", usuario, len(ids), executar_insercao, usuario, ids)
    return len(ids)


def pedir_parada() -> None:
    _atualizar(parar=True)
    _mensagem("Parada pedida: o robô para depois da reserva atual.", "aviso")


# ------------------------------------------------------------ coleta
def _linha_da_fila(mensagem, resumo: dict | None, status: str, detalhe: str, voucher: str | None,
                   categoria_alocada: str | None = None) -> dict:
    hits = (resumo or {}).get("hits") or {}
    return {
        "entry_id": mensagem.id,
        "recebido_em": mensagem.recebido_em.isoformat(timespec="minutes") if mensagem.recebido_em else None,
        "assunto": redigir_assunto(mensagem.assunto),
        "localizador": hits.get("localizador_canal"),
        "hotel": hits.get("hotel"),
        "check_in": hits.get("check_in"),
        "check_out": hits.get("check_out"),
        "hospede": hits.get("contato_nome"),
        "composicao": hits.get("composicao"),
        "categoria": hits.get("categoria"),
        "categoria_alocada": categoria_alocada,
        "valor": str(hits["valor_total"]) if hits.get("valor_total") is not None else None,
        "status": status,
        "detalhe": detalhe,
        "voucher": voucher,
    }


def categoria_alocada(linha_registro: dict | None) -> str | None:
    """Categoria em que a reserva ficou no HITS, guardada pelo robô na criação."""
    try:
        return json.loads((linha_registro or {}).get("dados_json") or "{}").get("categoria_alocada") or None
    except ValueError:
        return None


def descrever_categoria(vendida: str | None, alocada: str | None) -> str:
    """Texto para o log quando a reserva ficou noutra categoria; vazio se igual."""
    if not categoria_diferente(vendida, alocada):
        return ""
    return f"Alocada em {alocada}, diferente da categoria do voucher ({vendida})."


def _salvar_na_fila(linha: dict) -> None:
    agora = now()
    with connect() as conn:
        conn.execute("""
            INSERT INTO fila(entry_id, recebido_em, assunto, localizador, hotel, check_in, check_out, hospede,
                             composicao, categoria, categoria_alocada, valor, status, detalhe, voucher,
                             coletado_em, atualizado_em)
            VALUES (:entry_id, :recebido_em, :assunto, :localizador, :hotel, :check_in, :check_out, :hospede,
                    :composicao, :categoria, :categoria_alocada, :valor, :status, :detalhe, :voucher, :agora, :agora)
            ON CONFLICT(entry_id) DO UPDATE SET recebido_em=excluded.recebido_em, assunto=excluded.assunto,
                localizador=excluded.localizador, hotel=excluded.hotel, check_in=excluded.check_in,
                check_out=excluded.check_out, hospede=excluded.hospede, composicao=excluded.composicao,
                categoria=excluded.categoria, categoria_alocada=excluded.categoria_alocada,
                valor=excluded.valor, status=excluded.status, detalhe=excluded.detalhe, voucher=excluded.voucher,
                coletado_em=excluded.coletado_em, atualizado_em=excluded.atualizado_em
        """, {**linha, "agora": agora})


def _atualizar_fila(entry_id: str, **campos) -> None:
    campos["atualizado_em"] = now()
    with connect() as conn:
        conn.execute(f"UPDATE fila SET {', '.join(f'{c}=?' for c in campos)} WHERE entry_id=?",
                     (*campos.values(), entry_id))


def executar_coleta(usuario: str, automatico: bool = False) -> str:
    contagem = {"pendente": 0, "bloqueada": 0, "nao_reconhecido": 0, "outros": 0}
    registro = abrir_registro()
    try:
        with abrir_outlook() as (reader, cfg):
            _mensagem("Lendo os e-mails não lidos da pasta do Outlook…")
            mensagens = reader.listar_emails(cfg, somente_nao_lidos=True, exigir_unico=False)
            _atualizar(total=len(mensagens))
            _mensagem(f"{len(mensagens)} e-mail(s) não lido(s) encontrado(s).")
            for indice, mensagem in enumerate(mensagens, start=1):
                _atualizar(atual={"assunto": redigir_assunto(mensagem.assunto)}, etapa="leitura")
                resumo, voucher, alocada = None, None, None
                try:
                    resultado = adaptar(extrair_voucher(reader, cfg, mensagem))
                    resumo = resumo_simulacao(resultado)
                    localizador = (resumo.get("hits") or {}).get("localizador_canal")
                    anterior = registro.obter(localizador) if localizador else None
                    if anterior and anterior["status"] != "bloqueada":
                        # O robô já passou por este localizador: mostra onde parou.
                        status, detalhe, voucher = anterior["status"], anterior.get("detalhe") or "", anterior.get("voucher")
                        alocada = categoria_alocada(anterior)
                    elif not resultado.pode_gravar:
                        status, detalhe = "bloqueada", "; ".join(resultado.bloqueios)
                    else:
                        status, detalhe = "pendente", "; ".join(resultado.avisos)
                except Exception as erro:  # noqa: BLE001 — um e-mail ruim não para a coleta
                    status, detalhe = "nao_reconhecido", str(erro) or erro.__class__.__name__
                linha = _linha_da_fila(mensagem, resumo, status, detalhe, voucher, alocada)
                _salvar_na_fila(linha)
                contagem[status if status in contagem else "outros"] += 1
                _mensagem(f"{linha['localizador'] or linha['assunto']}: {status.replace('_', ' ')}.")
                _atualizar(feitos=indice)
            ids = [m.id for m in mensagens]
    finally:
        registro.fechar()
    with connect() as conn:
        # E-mails que deixaram de estar não lidos já foram tratados: saem da lista.
        if ids:
            conn.execute(f"DELETE FROM fila WHERE entry_id NOT IN ({','.join('?' * len(ids))})", ids)
        else:
            conn.execute("DELETE FROM fila")
    resumo_coleta = (f"Coleta: {len(ids)} e-mail(s) não lido(s) — {contagem['pendente']} pendente(s), "
                     f"{contagem['bloqueada']} bloqueada(s), {contagem['nao_reconhecido']} não reconhecido(s)"
                     + (f", {contagem['outros']} já processada(s) pelo robô" if contagem["outros"] else "") + ".")
    # A leitura automática (a cada 10 min) só entra no log quando muda algo:
    # sem isso o log ganhava 144 linhas iguais por dia.
    if not (automatico and resumo_coleta == _ultima_coleta_no_log()):
        registrar_log("coleta", resumo_coleta, usuario=usuario)
    return resumo_coleta


def _ultima_coleta_no_log() -> str | None:
    with connect() as conn:
        linha = conn.execute("SELECT detalhe FROM log_operacoes WHERE tipo='coleta' ORDER BY id DESC LIMIT 1").fetchone()
    return linha["detalhe"] if linha else None


# ------------------------------------------------------------ inserção
class _SistemaComProgresso:
    """Repassa tudo ao SistemaReservas, avisa a tela de cada etapa e anota
    o que de fato rodou (o `inserir` pula tudo se o localizador já foi tratado)."""

    def __init__(self, sistema, entry_id: str) -> None:
        self._sistema = sistema
        self._entry_id = entry_id
        self.voucher_criado: str | None = None
        self.trabalhou = False

    def __getattr__(self, nome):
        return getattr(self._sistema, nome)

    def _etapa(self, etapa: str, texto: str) -> None:
        self.trabalhou = True
        _atualizar(etapa=etapa)
        _mensagem(texto)
        _atualizar_fila(self._entry_id, detalhe=texto)

    def criar_reserva(self, reserva):
        self._etapa("criacao", "Verificando duplicidade e criando a reserva no HITS…")
        self.voucher_criado = self._sistema.criar_reserva(reserva)
        return self.voucher_criado

    def corrigir_reserva(self, *args, **kwargs):
        self._etapa("correcao", "Corrigindo a reserva (diária, observação, anexo, canal)…")
        return self._sistema.corrigir_reserva(*args, **kwargs)

    def conferir_reserva(self, *args, **kwargs):
        self._etapa("conferencia", "Conferindo o que ficou gravado no HITS…")
        return self._sistema.conferir_reserva(*args, **kwargs)


ROTULOS = {
    "concluida": "Concluída", "conferir": "Conferir no HITS", "correcao_pendente": "Correção pendente",
    "criada": "Criada sem correção", "incerta": "Incerta — verificar no HITS", "duplicada": "Já existe no HITS",
    "bloqueada": "Bloqueada", "erro": "Erro", "nao_reconhecido": "Voucher não reconhecido",
}


def _registrar_resultado(usuario: str, localizador: str, hotel: str, criado: str | None, trabalhou: bool,
                         status: str, detalhe: str, voucher: str | None, nota_categoria: str = "") -> None:
    if not trabalhou:
        # O registro do robô já tinha este localizador como concluído/incerto/duplicado: nada foi tocado no HITS.
        registrar_log("ocorrencia", f"Nada feito no HITS: localizador já estava como {ROTULOS.get(status, status)} "
                      f"no registro do robô. {detalhe}".strip(),
                      localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        return
    corrigido = "Corrigido na conferência" in detalhe
    if criado:
        texto = "Reserva criada no HITS e conferida." if status == "concluida" else "Reserva criada no HITS."
        texto = f"{texto} {nota_categoria}".strip()
        registrar_log("insercao", texto, localizador=localizador, voucher=criado, hotel=hotel, usuario=usuario)
    if status == "concluida" and (corrigido or not criado):
        texto = detalhe if corrigido else f"Correção e conferência concluídas em reserva já existente. {detalhe}".strip()
        registrar_log("alteracao", texto, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    if status != "concluida":
        registrar_log("ocorrencia", f"{ROTULOS.get(status, status)}: {detalhe}".strip().rstrip(":"),
                      localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)


def executar_insercao(usuario: str, entry_ids: list[str]) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    with connect() as conn:
        conn.executemany("UPDATE fila SET status='aguardando', atualizado_em=? WHERE entry_id=?",
                         [(now(), i) for i in entry_ids])
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        with abrir_outlook() as (reader, cfg):
            _mensagem("Abrindo o HITS…")
            with abrir_hits() as sistema:
                for indice, entry_id in enumerate(entry_ids, start=1):
                    if ESTADO["parar"]:
                        _mensagem("Parado a pedido antes da próxima reserva.", "aviso")
                        break
                    status = _inserir_um(usuario, entry_id, reader, cfg, sistema, registro)
                    finais[status] = finais.get(status, 0) + 1
                    _atualizar(feitos=indice, etapa=None)
                    if status == "interrompida":
                        _mensagem("Inserção cancelada pelo painel do HITS.", "aviso")
                        break
    finally:
        registro.fechar()
    partes = ", ".join(f"{n} {ROTULOS.get(s, s).lower()}" for s, n in finais.items())
    return f"Inserção: {sum(finais.values())} de {len(entry_ids)} processada(s)" + (f" — {partes}." if partes else ".")


def _inserir_um(usuario: str, entry_id: str, reader, cfg, sistema, registro: Registro) -> str:
    _atualizar(etapa="leitura", atual={"entry_id": entry_id})
    _atualizar_fila(entry_id, status="inserindo", detalhe="Lendo o voucher…")
    try:
        mensagem = reader.obter_mensagem(entry_id)
        resultado = adaptar(extrair_voucher(reader, cfg, mensagem))
    except Exception as erro:  # noqa: BLE001
        detalhe = str(erro) or erro.__class__.__name__
        _atualizar_fila(entry_id, status="nao_reconhecido", detalhe=detalhe)
        registrar_log("ocorrencia", f"Voucher não reconhecido: {detalhe}", usuario=usuario)
        return "nao_reconhecido"

    reserva = resultado.reserva
    localizador = reserva.localizador_canal() if reserva else ""
    hotel = reserva.dados.get("hotel", "") if reserva else ""
    _atualizar(atual={"entry_id": entry_id, "localizador": localizador, "hotel": hotel})
    _mensagem(f"Reserva {localizador or '(sem localizador)'} — {hotel or 'hotel não resolvido'}.")
    if not resultado.pode_gravar:
        detalhe = "; ".join(resultado.bloqueios)
        if localizador:
            registro.registrar(localizador, "bloqueada", detalhe, hotel=hotel)
        _atualizar_fila(entry_id, status="bloqueada", detalhe=detalhe)
        registrar_log("ocorrencia", f"Bloqueada: {detalhe}", localizador=localizador, hotel=hotel, usuario=usuario)
        return "bloqueada"

    progresso = _SistemaComProgresso(sistema, entry_id)
    interrompida = False
    try:
        status = inserir(reserva, progresso, registro)
        erro = None
    except InterrupcaoManual as exc:
        erro, interrompida = exc, True
    except (ErroDuplicado, ErroTemporario, ErroSistema, ErroValidacao) as exc:
        erro = exc
    except Exception as exc:  # noqa: BLE001 — registra e segue para a próxima
        erro = exc
        registro.registrar(localizador, "erro", f"Falha inesperada: {exc}", hotel=hotel)
    final = registro.obter(localizador) or {}
    status = final.get("status") or ("erro" if erro else status)
    detalhe = final.get("detalhe") or (str(erro) if erro else "")
    voucher = final.get("voucher") or progresso.voucher_criado
    alocada = categoria_alocada(final)
    _atualizar_fila(entry_id, status=status, detalhe=detalhe, voucher=voucher, categoria_alocada=alocada)
    _registrar_resultado(usuario, localizador, hotel, progresso.voucher_criado, progresso.trabalhou,
                         status, detalhe, voucher,
                         nota_categoria=descrever_categoria(reserva.dados.get("categoria_voucher"), alocada))
    _mensagem(f"{localizador}: {ROTULOS.get(status, status)}" + (f" — voucher {voucher}." if voucher else "."),
              "info" if status == "concluida" else "aviso")
    marcar_email_se_concluida(status, entry_id, marcar=reader.marcar_como_lido)   # já loga o resultado
    return "interrompida" if interrompida else status


# ------------------------------------------------------------ conferência
def reservas_inseridas() -> list[dict]:
    """Reservas do registro do robô com voucher (sem os dados do voucher)."""
    registro = abrir_registro()
    try:
        linhas = registro.listar()
    finally:
        registro.fechar()
    saida = []
    for linha in linhas:
        if not linha.get("voucher"):
            continue
        try:
            dados = json.loads(linha.get("dados_json") or "{}")
        except ValueError:
            dados = {}
        vendida, alocada = dados.get("categoria_voucher") or None, dados.get("categoria_alocada") or None
        saida.append({**{k: v for k, v in linha.items() if k != "dados_json"},
                      "tem_dados": bool(linha.get("dados_json")),
                      "categoria": vendida, "categoria_alocada": alocada,
                      "categoria_diferente": categoria_diferente(vendida, alocada)})
    return saida


def nunca_conferidas() -> list[str]:
    """Reservas conferíveis que nenhuma conferência concluiu ainda (pedido de
    2026-12-07: "se já foi conferida em algum momento, não precisa repassar").
    Conferência que parou com erro (HITS fora, navegador caiu) não conta."""
    with connect() as conn:
        conferidas = {linha["localizador"] for linha in conn.execute(
            "SELECT DISTINCT localizador FROM conferencias WHERE resultado IN ('ok', 'corrigido', 'divergente')")}
    return [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"] and r["localizador"] not in conferidas]


def iniciar_conferencia(usuario: str, localizadores: list[str] | None) -> int:
    alvo = [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"]
            and (localizadores is None or r["localizador"] in localizadores)]
    if not alvo:
        raise ValueError("Nenhuma reserva inserida para conferir.")
    _disparar("conferencia", usuario, len(alvo), executar_conferencia, usuario, alvo)
    return len(alvo)


ROTULOS_CONFERENCIA = {"ok": "sem divergência", "corrigido": "corrigida", "divergente": "com divergência",
                       "erro": "não conferida"}


def executar_conferencia(usuario: str, localizadores: list[str]) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        _mensagem("Abrindo o HITS…")
        with abrir_hits() as sistema:
            for indice, localizador in enumerate(localizadores, start=1):
                if ESTADO["parar"]:
                    _mensagem("Parado a pedido antes da próxima reserva.", "aviso")
                    break
                resultado, interrompida = _conferir_um(usuario, localizador, sistema, registro)
                finais[resultado] = finais.get(resultado, 0) + 1
                _atualizar(feitos=indice)
                if interrompida:
                    _mensagem("Conferência cancelada pelo painel do HITS.", "aviso")
                    break
    finally:
        registro.fechar()
    partes = ", ".join(f"{n} {ROTULOS_CONFERENCIA[r]}" for r, n in finais.items())
    return (f"Conferência: {sum(finais.values())} de {len(localizadores)} reserva(s)"
            + (f" — {partes}." if partes else "."))


def _salvar_conferencia(usuario: str, localizador: str, voucher: str | None, hotel: str, resultado: str,
                        campos: dict | None, detalhe: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO conferencias(localizador, voucher, hotel, conferido_em, resultado, campos_json, detalhe, usuario) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (localizador, voucher, hotel, now(), resultado,
             json.dumps(campos, ensure_ascii=False) if campos is not None else None, detalhe, usuario))


def _conferir_um(usuario: str, localizador: str, sistema, registro: Registro) -> tuple[str, bool]:
    anterior = registro.obter(localizador) or {}
    voucher, hotel = anterior.get("voucher"), anterior.get("hotel") or ""
    _atualizar(atual={"localizador": localizador, "hotel": hotel, "voucher": voucher}, etapa="conferencia")
    _mensagem(f"Conferindo {localizador} (voucher {voucher}) — {hotel or 'hotel ?'}…")
    if not voucher or not anterior.get("dados_json"):
        detalhe = "Sem voucher ou sem os dados do voucher no registro do robô."
        _salvar_conferencia(usuario, localizador, voucher, hotel, "erro", None, detalhe)
        return "erro", False

    reserva = Reserva(dados=json.loads(anterior["dados_json"]))
    try:
        campos = com_retry(hits_config.TENTATIVAS, hits_config.ESPERA_INICIAL_SEGUNDOS)(sistema.conferir_reserva)(
            voucher, reserva, observacao_esperada=reserva.dados.get("observacao_hits") or None)
    except Exception as erro:  # noqa: BLE001 — registra e segue para a próxima
        detalhe = f"Conferência não concluída: {erro}"
        _salvar_conferencia(usuario, localizador, voucher, hotel, "erro", None, detalhe)
        registrar_log("ocorrencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        _mensagem(f"{localizador}: {detalhe}", "erro")
        return "erro", isinstance(erro, InterrupcaoManual)

    campos = {campo: list(valores) for campo, valores in campos.items()}
    divergentes = sorted(c for c, (_, _, st) in campos.items() if st == "divergente")
    corrigidos = sorted(c for c, (_, _, st) in campos.items() if st == "corrigido")
    extra = f" Corrigido na conferência: {', '.join(corrigidos)}." if corrigidos else ""
    if divergentes:
        resultado = "divergente"
        detalhe = f"Divergente em {', '.join(divergentes)} — editar no HITS.{extra}"
        registro.registrar(localizador, "conferir", f"Conferência avulsa: {detalhe}", voucher=voucher)
    else:
        resultado = "corrigido" if corrigidos else "ok"
        detalhe = f"Sem divergências ({len(campos)} campos).{extra}"
        registro.registrar(localizador, "concluida", f"Conferência avulsa: {detalhe}", voucher=voucher)
    _salvar_conferencia(usuario, localizador, voucher, hotel, resultado, campos, detalhe)
    registrar_log("conferencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    if corrigidos:
        registrar_log("alteracao", f"Corrigido na conferência: {', '.join(corrigidos)}.",
                      localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    with connect() as conn:   # a mesma reserva pode estar na lista da coleta
        conn.execute("UPDATE fila SET status=?, detalhe=?, atualizado_em=? WHERE localizador=? AND voucher=?",
                     ("conferir" if divergentes else "concluida", detalhe, now(), localizador, voucher))
    _mensagem(f"{localizador}: {detalhe}", "aviso" if divergentes else "info")
    return resultado, False
