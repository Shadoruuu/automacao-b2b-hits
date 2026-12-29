"""Robôs da interface web: três robôs independentes e a leitura dos e-mails.

- leitura (coleta): lista os não lidos da pasta do Outlook, extrai cada
  voucher e classifica — reserva nova (vai para o robô de inserção) ou aviso
  de cancelamento do portal (vai para o robô de cancelamento). Só lê.
- inserção: insere no HITS e confere o que ficou gravado (mesmo `inserir()`
  da linha de comando, numa única sessão do navegador).
- conferência: só confere reservas já inseridas (registro do robô),
  comparando com os dados do voucher guardados na criação.
- cancelamento: cancela no HITS as reservas dos e-mails de cancelamento
  (acha pelo localizador e confere hotel, check-in e status antes).

Cada robô tem estado, fila de trabalho (uma thread própria: Outlook COM e
Playwright síncrono ficam na thread em que foram abertos) e botão de parar
próprios; a tela consulta o estado de todos. No HITS eles se revezam (um
navegador por vez na mesma conta), a não ser que AUTOMACAO_ROBOS_EM_PARALELO
esteja ligado. O resultado de cada e-mail fica na tabela `fila` e as
operações no HITS em `log_operacoes`.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime

from integrations.hits import config as hits_config
from integrations.hits.adaptador_b2b import adaptar, adaptar_cancelamento, e_cancelamento
from integrations.hits.erros import (ErroDuplicado, ErroSistema, ErroTemporario, ErroValidacao, ReservaCancelada,
                                     ReservaRealizada)
from integrations.hits.insercao_b2b import cancelar, inserir, marcar_email_se_concluida, resumo_simulacao
from integrations.hits.intervencao import InterrupcaoManual
from integrations.hits.registro import Registro
from integrations.hits.regras import categoria_diferente
from integrations.hits.reserva import Reserva
from integrations.hits.retry import com_retry
from integrations.outlook.privacy import redigir_assunto

from .banco import connect, now, registrar_log

log = logging.getLogger(__name__)

# Status que "Inserir pendentes" processa. "conferir" e "incerta" só por botão
# na linha: "incerta" (pedido de 2026-12-08) repete a inserção depois que a
# pessoa conferiu no HITS que a reserva não foi criada.
INSERIVEIS_EM_LOTE = ("pendente", "erro", "criada", "correcao_pendente")
INSERIVEIS = INSERIVEIS_EM_LOTE + ("conferir", "incerta")
# Inserção automática (agenda): novas e as que pararam no meio. Erro e incerta
# ficam para o botão, senão uma reserva com problema voltaria ao HITS a cada giro.
INSERIVEIS_AUTOMATICO = ("pendente", "criada", "correcao_pendente")
ETAPAS = ("leitura", "criacao", "correcao", "conferencia")
# E-mails de cancelamento (fila.tipo = 'cancelamento') que o robô de cancelamento processa.
CANCELAVEIS_EM_LOTE = ("cancelamento",)
CANCELAVEIS = CANCELAVEIS_EM_LOTE + ("erro",)
# Status do registro do robô que a aba Conferência oferece.
CONFERIVEIS = ("concluida", "conferir")

def _estado_inicial() -> dict:
    return {
        "rodando": False, "tipo": None, "usuario": None, "iniciado_em": None, "concluido_em": None,
        "total": 0, "feitos": 0, "atual": None, "etapa": None, "intervencao": None,
        "parar": False, "resultado": None, "erro": None, "mensagens": deque(maxlen=60),
    }


class RoboOcupado(RuntimeError):
    pass


class NavegadorFechado(RuntimeError):
    """O navegador do HITS foi fechado (à mão ou por queda) no meio do lote."""


def navegador_fechado(erro: BaseException) -> bool:
    texto = str(erro)
    while erro.__cause__ is not None:
        erro = erro.__cause__
        texto += " " + str(erro)
    return bool(re.search(r"(?i)target page, context or browser has been closed|browser has been closed"
                          r"|target closed", texto))


class RoboParado(RuntimeError):
    """Parada pedida enquanto o robô esperava a vez no HITS."""


# Linhas da fila marcadas durante o trabalho e para onde voltam se ele parar no meio.
_FILA_EM_ANDAMENTO = {
    "insercao": (("aguardando", "inserindo"), "pendente"),
    "cancelamento": (("cancelando",), "cancelamento"),
}


class Robo:
    """Um robô da tela: estado próprio, um trabalho por vez numa thread própria."""

    def __init__(self, nome: str, titulo: str) -> None:
        self.nome, self.titulo = nome, titulo
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"robo-{nome}")
        self._trava = threading.Lock()
        self.estado = _estado_inicial()
        # Chamado depois que o trabalho terminou e o robô ficou livre (Crédito:
        # pega a anotação pedida no instante em que o robô terminava).
        self.ao_terminar = None

    def instantaneo(self) -> dict:
        with self._trava:
            copia = dict(self.estado)
            copia["mensagens"] = list(self.estado["mensagens"])
        return {**copia, "nome": self.nome, "titulo": self.titulo}

    def atualizar(self, **campos) -> None:
        with self._trava:
            self.estado.update(campos)

    def mensagem(self, texto: str, nivel: str = "info") -> None:
        with self._trava:
            self.estado["mensagens"].append(
                {"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto, "nivel": nivel})

    def disparar(self, tipo: str, usuario: str, total: int, funcao, *args) -> None:
        with self._trava:
            if self.estado["rodando"]:
                raise RoboOcupado(f"O robô de {self.titulo} já está trabalhando.")
            self.estado = _estado_inicial()
            self.estado.update(rodando=True, tipo=tipo, usuario=usuario, iniciado_em=now(), total=total)
        self._executor.submit(self._executar, funcao, *args)

    def _executar(self, funcao, *args) -> None:
        _ATUAL.robo = self
        try:
            with _capturando_log(self):
                resultado = funcao(*args)
            self.atualizar(resultado=resultado)
            self.mensagem(resultado)
        except RoboParado as erro:
            self.atualizar(resultado=str(erro))
            self.mensagem(str(erro), "aviso")
        except Exception as erro:  # noqa: BLE001 — vai para a tela, não derruba o servidor
            log.exception("Trabalho do robô de %s falhou", self.titulo)
            self.atualizar(erro=str(erro) or erro.__class__.__name__)
            self.mensagem(f"Interrompido: {erro}", "erro")
        finally:
            _ATUAL.robo = None
            self.liberar_fila()
            self.atualizar(rodando=False, atual=None, etapa=None, intervencao=None, concluido_em=now())
            if self.ao_terminar:
                try:
                    self.ao_terminar()
                except Exception:  # noqa: BLE001
                    log.exception("Falha depois do trabalho do robô de %s", self.titulo)

    def liberar_fila(self) -> None:
        """Nada fica preso como "na fila" se o trabalho parou no meio."""
        if self.nome not in _FILA_EM_ANDAMENTO:
            return
        presos, volta = _FILA_EM_ANDAMENTO[self.nome]
        with connect() as conn:
            conn.execute(f"UPDATE fila SET status=?, atualizado_em=? WHERE status IN ({','.join('?' * len(presos))})",
                         (volta, now(), *presos))

    def pedir_parada(self) -> None:
        self.atualizar(parar=True)
        self.mensagem("Parada pedida: o robô para depois da reserva atual.", "aviso")


ROBOS: dict[str, Robo] = {
    "leitura": Robo("leitura", "leitura dos e-mails"),
    "insercao": Robo("insercao", "inserção e conferência"),
    "conferencia": Robo("conferencia", "conferência"),
    "cancelamento": Robo("cancelamento", "cancelamento"),
    # Crédito (web/credito.py): coleta pela API e anotações na Observação Recepção.
    "credito": Robo("credito", "coleta do crédito"),
    "credito_hits": Robo("credito_hits", "anotações do crédito"),
    # NO SHOW (web/noshow.py): coleta pela API, só leitura.
    "noshow": Robo("noshow", "coleta do NO SHOW"),
}
_ATUAL = threading.local()


def _robo() -> Robo:
    return getattr(_ATUAL, "robo", None) or ROBOS["insercao"]


@contextmanager
def _no_robo(nome: str):
    """Chamadas diretas (linha de comando, testes) andam no estado do robô certo."""
    anterior = getattr(_ATUAL, "robo", None)
    if anterior is None:
        _ATUAL.robo = ROBOS[nome]
    try:
        yield
    finally:
        _ATUAL.robo = anterior


def instantaneo(nome: str = "insercao") -> dict:
    return ROBOS[nome].instantaneo()


def instantaneos() -> dict[str, dict]:
    return {nome: robo.instantaneo() for nome, robo in ROBOS.items()}


def _atualizar(**campos) -> None:
    _robo().atualizar(**campos)


def _mensagem(texto: str, nivel: str = "info") -> None:
    _robo().mensagem(texto, nivel)


def _parada_pedida() -> bool:
    return bool(_robo().estado["parar"])


class _CapturaLog(logging.Handler):
    """Leva as mensagens do robô para o painel dele: só as da thread dele."""

    def __init__(self, robo: Robo) -> None:
        super().__init__(level=logging.INFO)
        self._robo = robo
        self._thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread:
            return
        try:
            texto = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        if "Intervenção manual pedida" in texto:
            self._robo.atualizar(intervencao=texto)
        elif self._robo.estado.get("intervencao"):
            self._robo.atualizar(intervencao=None)
        self._robo.mensagem(texto, "aviso" if record.levelno >= logging.WARNING else "info")


@contextmanager
def _capturando_log(robo: Robo):
    raiz = logging.getLogger("integrations")
    handler = _CapturaLog(robo)
    raiz.addHandler(handler)
    if raiz.level == logging.NOTSET or raiz.level > logging.INFO:
        raiz.setLevel(logging.INFO)
    try:
        yield
    finally:
        raiz.removeHandler(handler)


# ---------------------------------------------------------- vez no HITS
_HITS = threading.Lock()
_DONO_HITS: dict = {"robo": None}


def _em_paralelo() -> bool:
    return os.environ.get("AUTOMACAO_ROBOS_EM_PARALELO", "").strip().casefold() in {"1", "true", "sim", "s", "on"}


@contextmanager
def _vez_no_hits():
    """Um navegador por vez no HITS (mesma conta): se outro robô está usando,
    espera ele terminar. Parada pedida durante a espera desiste sem abrir."""
    if _em_paralelo():
        yield
        return
    robo = _robo()
    if not _HITS.acquire(blocking=False):
        dono = _DONO_HITS["robo"]
        robo.mensagem(f"Esperando a vez no HITS: o robô de {dono.titulo if dono else 'outro trabalho'} "
                      "está usando.", "aviso")
        robo.atualizar(etapa="aguardando_hits")
        while not _HITS.acquire(timeout=1):
            if robo.estado["parar"]:
                raise RoboParado("Parado a pedido antes de abrir o HITS.")
        robo.atualizar(etapa=None)
    _DONO_HITS["robo"] = robo
    try:
        yield
    finally:
        _DONO_HITS["robo"] = None
        _HITS.release()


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
def iniciar_coleta(usuario: str, automatico: bool = False) -> None:
    ROBOS["leitura"].disparar("coleta", usuario, 0, executar_coleta, usuario, automatico)


def _ids_da_fila(tipo: str, em_lote: tuple, por_botao: tuple, entry_ids: list[str] | None) -> list[str]:
    with connect() as conn:
        if entry_ids is None:
            linhas = conn.execute(
                f"SELECT entry_id FROM fila WHERE tipo=? AND status IN ({','.join('?' * len(em_lote))}) "
                "ORDER BY recebido_em", (tipo, *em_lote)).fetchall()
        else:
            linhas = conn.execute(
                f"SELECT entry_id FROM fila WHERE tipo=? AND status IN ({','.join('?' * len(por_botao))}) "
                f"AND entry_id IN ({','.join('?' * len(entry_ids))}) ORDER BY recebido_em",
                (tipo, *por_botao, *entry_ids)).fetchall()
    return [linha["entry_id"] for linha in linhas]


def iniciar_insercao(usuario: str, entry_ids: list[str] | None) -> int:
    ids = _ids_da_fila("reserva", INSERIVEIS_EM_LOTE, INSERIVEIS, entry_ids)
    if not ids:
        raise ValueError("Nenhuma reserva pendente para inserir.")
    with connect() as conn:   # só chegam aqui pelo botão da linha (não estão no lote)
        repetir = [l["entry_id"] for l in conn.execute(
            f"SELECT entry_id FROM fila WHERE status='incerta' AND entry_id IN ({','.join('?' * len(ids))})", ids)]
    ROBOS["insercao"].disparar("insercao", usuario, len(ids), executar_insercao, usuario, ids, repetir)
    return len(ids)


# Pedido de 2026-12-15 (o mínimo de requisições ao HITS): o que já falhou não
# volta sozinho a cada 5 min. A inserção parada no meio (criada, correção
# pendente) e a conferência que deu erro só voltam no automático depois disto.
# Pelo botão, voltam na hora.
ESPERA_REPETICAO_AUTOMATICA_MIN = 60


def _faz_tempo(quando: str | None, agora: datetime | None = None) -> bool:
    if not quando:
        return True
    try:
        passou = (agora or datetime.now()) - datetime.fromisoformat(quando)
    except ValueError:
        return True
    return passou.total_seconds() >= ESPERA_REPETICAO_AUTOMATICA_MIN * 60


def pendentes_de_insercao(agora: datetime | None = None) -> list[str]:
    ids = _ids_da_fila("reserva", INSERIVEIS_AUTOMATICO, INSERIVEIS, None)
    if not ids:
        return []
    with connect() as conn:
        linhas = {l["entry_id"]: l for l in conn.execute(
            f"SELECT entry_id, status, atualizado_em FROM fila WHERE entry_id IN ({','.join('?' * len(ids))})", ids)}
    return [i for i in ids if linhas[i]["status"] == "pendente" or _faz_tempo(linhas[i]["atualizado_em"], agora)]


def pendentes_de_cancelamento() -> list[str]:
    return _ids_da_fila("cancelamento", CANCELAVEIS_EM_LOTE, CANCELAVEIS, None)


def iniciar_cancelamento(usuario: str, entry_ids: list[str] | None) -> int:
    ids = _ids_da_fila("cancelamento", CANCELAVEIS_EM_LOTE, CANCELAVEIS, entry_ids)
    if not ids:
        raise ValueError("Nenhum cancelamento pendente.")
    ROBOS["cancelamento"].disparar("cancelamento", usuario, len(ids), executar_cancelamento, usuario, ids)
    return len(ids)


def pedir_parada(nome: str = "insercao") -> None:
    ROBOS[nome].pedir_parada()


# ------------------------------------------------------------ coleta
def _linha_da_fila(mensagem, resumo: dict | None, status: str, detalhe: str, voucher: str | None,
                   categoria_alocada: str | None = None) -> dict:
    hits = (resumo or {}).get("hits") or {}
    return {
        "entry_id": mensagem.id,
        "tipo": "reserva",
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


def _linha_de_cancelamento(mensagem, pedido, registro: Registro) -> dict:
    """Linha da fila para um e-mail de cancelamento do portal."""
    anterior = registro.obter(pedido.localizador) if pedido.localizador else None
    if anterior and anterior["status"] == "cancelada":
        status, detalhe = "cancelada", anterior.get("detalhe") or ""
    elif not pedido.pode_cancelar:
        status, detalhe = "bloqueada", "Cancelamento: " + "; ".join(pedido.bloqueios)
    else:
        status = "cancelamento"
        detalhe = "O portal avisou o cancelamento: o robô de cancelamento cancela no HITS depois de conferir hotel e check-in."
        if anterior and anterior.get("voucher"):
            detalhe += f" Reserva inserida pelo robô: voucher {anterior['voucher']}."
    return {
        "entry_id": mensagem.id,
        "tipo": "cancelamento",
        "recebido_em": mensagem.recebido_em.isoformat(timespec="minutes") if mensagem.recebido_em else None,
        "assunto": redigir_assunto(mensagem.assunto),
        "localizador": pedido.localizador or None, "hotel": pedido.hotel or pedido.hotel_voucher or None,
        "check_in": pedido.check_in or None, "check_out": pedido.check_out or None,
        "hospede": None, "composicao": None, "categoria": None, "categoria_alocada": None, "valor": None,
        "status": status, "detalhe": detalhe, "voucher": (anterior or {}).get("voucher"),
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
            INSERT INTO fila(entry_id, tipo, recebido_em, assunto, localizador, hotel, check_in, check_out, hospede,
                             composicao, categoria, categoria_alocada, valor, status, detalhe, voucher,
                             coletado_em, atualizado_em)
            VALUES (:entry_id, :tipo, :recebido_em, :assunto, :localizador, :hotel, :check_in, :check_out, :hospede,
                    :composicao, :categoria, :categoria_alocada, :valor, :status, :detalhe, :voucher, :agora, :agora)
            ON CONFLICT(entry_id) DO UPDATE SET tipo=excluded.tipo, recebido_em=excluded.recebido_em, assunto=excluded.assunto,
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
    with _no_robo("leitura"):
        return _coletar(usuario, automatico)


def _coletar(usuario: str, automatico: bool) -> str:
    contagem = {"pendente": 0, "cancelamento": 0, "bloqueada": 0, "nao_reconhecido": 0, "outros": 0}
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
                    dados = extrair_voucher(reader, cfg, mensagem)
                    if e_cancelamento(dados):
                        linha = _linha_de_cancelamento(mensagem, adaptar_cancelamento(dados), registro)
                        _salvar_na_fila(linha)
                        contagem["cancelamento" if linha["status"] == "cancelamento" else "outros"] += 1
                        _mensagem(f"{linha['localizador'] or linha['assunto']}: {ROTULOS.get(linha['status'], linha['status'])}.")
                        _atualizar(feitos=indice)
                        continue
                    resultado = adaptar(dados)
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
                     + (f", {contagem['cancelamento']} cancelamento(s) pendente(s)" if contagem["cancelamento"] else "")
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
    "cancelamento": "Cancelamento pendente", "cancelada": "Cancelada no HITS", "cancelando": "Cancelando…",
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


def executar_insercao(usuario: str, entry_ids: list[str], repetir_incertas: list[str] = ()) -> str:
    with _no_robo("insercao"):
        return _inserir_lote(usuario, entry_ids, repetir_incertas)


def _inserir_lote(usuario: str, entry_ids: list[str], repetir_incertas: list[str] = ()) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    with connect() as conn:
        conn.executemany("UPDATE fila SET status='aguardando', atualizado_em=? WHERE entry_id=?",
                         [(now(), i) for i in entry_ids])
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        with abrir_outlook() as (reader, cfg), _vez_no_hits():
            _mensagem("Abrindo o HITS…")
            with abrir_hits() as sistema:
                for indice, entry_id in enumerate(entry_ids, start=1):
                    if _parada_pedida():
                        _mensagem("Parado a pedido antes da próxima reserva.", "aviso")
                        break
                    status = _inserir_um(usuario, entry_id, reader, cfg, sistema, registro,
                                         repetir_incerta=entry_id in repetir_incertas)
                    finais[status] = finais.get(status, 0) + 1
                    _atualizar(feitos=indice, etapa=None)
                    if status == "interrompida":
                        _mensagem("Inserção cancelada pelo painel do HITS.", "aviso")
                        break
    finally:
        registro.fechar()
    partes = ", ".join(f"{n} {ROTULOS.get(s, s).lower()}" for s, n in finais.items())
    return f"Inserção: {sum(finais.values())} de {len(entry_ids)} processada(s)" + (f" — {partes}." if partes else ".")


def _inserir_um(usuario: str, entry_id: str, reader, cfg, sistema, registro: Registro,
                repetir_incerta: bool = False) -> str:
    _atualizar(etapa="leitura", atual={"entry_id": entry_id})
    _atualizar_fila(entry_id, status="inserindo", detalhe="Lendo o voucher…")
    try:
        mensagem = reader.obter_mensagem(entry_id)
        dados = extrair_voucher(reader, cfg, mensagem)
        if e_cancelamento(dados):
            # Aviso de cancelamento: não é com este robô. Passa para o de cancelamento.
            linha = _linha_de_cancelamento(mensagem, adaptar_cancelamento(dados), registro)
            _salvar_na_fila(linha)
            _mensagem(f"{linha['localizador'] or entry_id}: é um cancelamento — fica com o robô de cancelamento.",
                      "aviso")
            return "cancelamento"
        resultado = adaptar(dados)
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
        if repetir_incerta:
            registrar_log("ocorrencia", "Repetindo a inserção de uma reserva incerta, a pedido (conferida no HITS "
                          "pela equipe).", localizador=localizador, hotel=hotel, usuario=usuario)
        status = inserir(reserva, progresso, registro, repetir_incerta=repetir_incerta)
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


ROTULOS_CANCELAMENTO = {"cancelada": "cancelada(s)", "bloqueada": "bloqueada(s)", "erro": "com erro",
                        "incerta": "incerta(s)", "nao_reconhecido": "não reconhecido(s)", "interrompida": "interrompida(s)"}


def executar_cancelamento(usuario: str, entry_ids: list[str]) -> str:
    with _no_robo("cancelamento"):
        return _cancelar_lote(usuario, entry_ids)


def _cancelar_lote(usuario: str, entry_ids: list[str]) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    with connect() as conn:
        conn.executemany("UPDATE fila SET status='cancelando', atualizado_em=? WHERE entry_id=?",
                         [(now(), i) for i in entry_ids])
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        with abrir_outlook() as (reader, cfg), _vez_no_hits():
            _mensagem("Abrindo o HITS…")
            with abrir_hits() as sistema:
                for indice, entry_id in enumerate(entry_ids, start=1):
                    if _parada_pedida():
                        _mensagem("Parado a pedido antes do próximo cancelamento.", "aviso")
                        break
                    status = _cancelar_da_fila(usuario, entry_id, reader, cfg, sistema, registro)
                    finais[status] = finais.get(status, 0) + 1
                    _atualizar(feitos=indice, etapa=None)
                    if status == "interrompida":
                        _mensagem("Cancelamento interrompido pelo painel do HITS.", "aviso")
                        break
    finally:
        registro.fechar()
    partes = ", ".join(f"{n} {ROTULOS_CANCELAMENTO.get(s, s)}" for s, n in finais.items())
    return (f"Cancelamento: {sum(finais.values())} de {len(entry_ids)} e-mail(s)"
            + (f" — {partes}." if partes else "."))


def _cancelar_da_fila(usuario: str, entry_id: str, reader, cfg, sistema, registro: Registro) -> str:
    _atualizar(etapa="leitura", atual={"entry_id": entry_id})
    try:
        mensagem = reader.obter_mensagem(entry_id)
        dados = extrair_voucher(reader, cfg, mensagem)
    except Exception as erro:  # noqa: BLE001
        detalhe = str(erro) or erro.__class__.__name__
        _atualizar_fila(entry_id, status="nao_reconhecido", detalhe=detalhe)
        registrar_log("ocorrencia", f"E-mail de cancelamento não reconhecido: {detalhe}", usuario=usuario)
        return "nao_reconhecido"
    if not e_cancelamento(dados):
        _atualizar_fila(entry_id, status="nao_reconhecido",
                        detalhe="Ao reler, o e-mail não indica mais cancelamento: nada foi feito no HITS.")
        return "nao_reconhecido"
    return _cancelar_um(usuario, entry_id, adaptar_cancelamento(dados), reader, sistema, registro)


def _cancelar_um(usuario: str, entry_id: str, pedido, reader, sistema, registro: Registro) -> str:
    """E-mail de cancelamento do portal: cancela no HITS e marca o e-mail como lido."""
    localizador, hotel = pedido.localizador, pedido.hotel
    _atualizar(etapa="cancelamento", atual={"entry_id": entry_id, "localizador": localizador, "hotel": hotel})
    _mensagem(f"Cancelamento {localizador or '(sem localizador)'} — {hotel or 'hotel não resolvido'}.")
    if not pedido.pode_cancelar:
        detalhe = "Cancelamento: " + "; ".join(pedido.bloqueios)
        _atualizar_fila(entry_id, status="bloqueada", detalhe=detalhe)
        registrar_log("ocorrencia", f"Bloqueada: {detalhe}", localizador=localizador or None, hotel=hotel,
                      usuario=usuario)
        return "bloqueada"
    _atualizar_fila(entry_id, detalhe="Procurando a reserva no HITS para cancelar…")
    try:
        resultado = cancelar(pedido, sistema, registro)
    except InterrupcaoManual as erro:
        _atualizar_fila(entry_id, status="cancelamento", detalhe=f"Cancelamento interrompido: {erro}")
        registrar_log("ocorrencia", f"Cancelamento interrompido: {erro}", localizador=localizador, hotel=hotel,
                      usuario=usuario)
        return "interrompida"
    except Exception as erro:  # noqa: BLE001 — registra e segue para a próxima
        final = registro.obter(localizador) or {}
        status = "incerta" if final.get("status") == "incerta" else "erro"
        detalhe = f"Cancelamento não concluído: {erro}"
        _atualizar_fila(entry_id, status=status, detalhe=detalhe, voucher=final.get("voucher"))
        registrar_log("ocorrencia", detalhe, localizador=localizador, voucher=final.get("voucher"), hotel=hotel,
                      usuario=usuario)
        _mensagem(f"{localizador}: {detalhe}", "erro")
        return status
    voucher, detalhe = resultado.get("voucher"), resultado["detalhe"]
    _atualizar_fila(entry_id, status="cancelada", detalhe=detalhe, voucher=voucher)
    if resultado["trabalhou"]:
        registrar_log("cancelamento", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
    _mensagem(f"{localizador}: {detalhe}" + (f" Voucher {voucher}." if voucher else ""))
    marcar_email_se_concluida("concluida", entry_id, marcar=reader.marcar_como_lido)
    return "cancelada"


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
        check_in = _data_iso(dados.get("data_entrada"))
        saida.append({**{k: v for k, v in linha.items() if k != "dados_json"},
                      "tem_dados": bool(linha.get("dados_json")),
                      "categoria": vendida, "categoria_alocada": alocada,
                      "categoria_diferente": categoria_diferente(vendida, alocada),
                      "check_in": check_in,
                      "check_in_passado": check_in_passado(check_in, linha.get("detalhe"))})
    return saida


def _data_iso(texto: str | None) -> str | None:
    """'07/12/2026' (data do voucher) -> '2026-12-07'; None se não der."""
    try:
        return datetime.strptime(str(texto or "").strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


def check_in_passado(check_in: str | None, detalhe: str | None, hoje: date | None = None) -> bool:
    """Pedido de 2026-12-10: reserva com o check-in já passado (data antes de
    hoje, ou o HITS já a deu como Realizada) vai para a aba à parte da
    conferência e não polui a lista principal."""
    if "Realizada" in (detalhe or ""):
        return True
    return bool(check_in) and check_in < (hoje or date.today()).isoformat()


def nunca_conferidas(agora: datetime | None = None) -> list[str]:
    """Reservas conferíveis que nenhuma conferência concluiu ainda (pedido de
    2026-12-07: "se já foi conferida em algum momento, não precisa repassar").
    Conferência que parou com erro (HITS fora, navegador caiu) não conta, mas
    só volta depois de ESPERA_REPETICAO_AUTOMATICA_MIN (2026-12-15)."""
    with connect() as conn:
        conferidas = {linha["localizador"] for linha in conn.execute(
            "SELECT DISTINCT localizador FROM conferencias WHERE resultado IN ('ok', 'corrigido', 'divergente')")}
        ultimo_erro = {linha["localizador"]: linha["quando"] for linha in conn.execute(
            "SELECT localizador, MAX(conferido_em) AS quando FROM conferencias WHERE resultado='erro' "
            "GROUP BY localizador")}
    return [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"] and r["localizador"] not in conferidas
            and _faz_tempo(ultimo_erro.get(r["localizador"]), agora)]


def iniciar_conferencia(usuario: str, localizadores: list[str] | None) -> int:
    alvo = [r["localizador"] for r in reservas_inseridas()
            if r["status"] in CONFERIVEIS and r["tem_dados"]
            and (localizadores is None or r["localizador"] in localizadores)]
    if not alvo:
        raise ValueError("Nenhuma reserva inserida para conferir.")
    ROBOS["conferencia"].disparar("conferencia", usuario, len(alvo), executar_conferencia, usuario, alvo)
    return len(alvo)


ROTULOS_CONFERENCIA = {"ok": "sem divergência", "corrigido": "corrigida", "divergente": "com divergência",
                       "erro": "não conferida", "cancelada": "cancelada no HITS"}


def executar_conferencia(usuario: str, localizadores: list[str]) -> str:
    with _no_robo("conferencia"):
        return _conferir_lote(usuario, localizadores)


def _conferir_lote(usuario: str, localizadores: list[str]) -> str:
    problemas = validar_configuracao()
    if problemas:
        raise RuntimeError("Configuração do HITS: " + "; ".join(problemas))
    finais: dict[str, int] = {}
    registro = abrir_registro()
    try:
        with _vez_no_hits():
            _mensagem("Abrindo o HITS…")
            with abrir_hits() as sistema:
                for indice, localizador in enumerate(localizadores, start=1):
                    if _parada_pedida():
                        _mensagem("Parado a pedido antes da próxima reserva.", "aviso")
                        break
                    try:
                        resultado, interrompida = _conferir_um(usuario, localizador, sistema, registro)
                    except NavegadorFechado:
                        # Sem navegador, as demais dariam o mesmo erro (30 s cada).
                        # Ficam como nunca conferidas: a próxima rodada abre outro.
                        finais["erro"] = finais.get("erro", 0) + 1
                        _mensagem("O navegador do HITS foi fechado: conferência interrompida. As reservas "
                                  "que faltaram voltam na próxima rodada.", "aviso")
                        break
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


def _atualizar_observacao_esperada(reserva: Reserva) -> None:
    """Relê o PDF guardado do voucher e põe na reserva a observação do modelo
    ATUAL (pedido de 2026-12-09: a conferência corrige a observação; sem
    isso, reservas inseridas antes de uma mudança no modelo seriam conferidas
    contra o texto antigo do dados_json). Sem PDF ou se a releitura falhar ou
    trouxer outro localizador, fica a observação guardada."""
    try:
        arquivo = reserva.arquivo_pdf_b2b()
    except (OSError, ValueError):
        arquivo = None
    if arquivo is None or not reserva.dados.get("observacao_hits"):
        return
    try:
        from integrations.vouchers.b2b_reservas.processor import processar_pdf_local
        _, lido = processar_pdf_local(str(arquivo[0]))
    except Exception as erro:  # noqa: BLE001 — conferir com o texto guardado
        log.warning("Não reli o voucher de %s (%s); confiro com a observação guardada.",
                    reserva.localizador_canal(), erro)
        return
    confirmacao = (lido.get("reserva") or {}).get("numero_confirmacao") or ""
    nova = (lido.get("hits") or {}).get("observacao_hits") or ""
    if nova and confirmacao == reserva.localizador_canal():
        reserva.dados["observacao_hits"] = nova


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
    _atualizar_observacao_esperada(reserva)
    try:
        campos = com_retry(hits_config.TENTATIVAS, hits_config.ESPERA_INICIAL_SEGUNDOS)(sistema.conferir_reserva)(
            voucher, reserva, observacao_esperada=reserva.dados.get("observacao_hits") or None)
    except ReservaRealizada as erro:
        # Pedido de 2026-12-09: check-in já efetuado, nada a conferir. Conta
        # como conferida ("ok") para a agenda não voltar a ela.
        detalhe = str(erro)
        _salvar_conferencia(usuario, localizador, voucher, hotel, "ok", None, detalhe)
        registro.registrar(localizador, "concluida", f"Conferência avulsa: {detalhe}", voucher=voucher)
        registrar_log("conferencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        with connect() as conn:
            conn.execute("UPDATE fila SET status='concluida', detalhe=?, atualizado_em=? "
                         "WHERE localizador=? AND voucher=?", (detalhe, now(), localizador, voucher))
        _mensagem(f"{localizador}: {detalhe}", "info")
        return "ok", False
    except ReservaCancelada as erro:
        # Pedido de 2026-12-08: reserva cancelada no HITS não é corrigida; avisa e segue.
        detalhe = str(erro)
        _salvar_conferencia(usuario, localizador, voucher, hotel, "cancelada", None, detalhe)
        registro.registrar(localizador, "cancelada", detalhe, voucher=voucher)
        registrar_log("ocorrencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        with connect() as conn:
            conn.execute("UPDATE fila SET status='cancelada', detalhe=?, atualizado_em=? "
                         "WHERE localizador=? AND voucher=?", (detalhe, now(), localizador, voucher))
        _mensagem(f"{localizador}: {detalhe}", "aviso")
        return "cancelada", False
    except Exception as erro:  # noqa: BLE001 — registra e segue para a próxima
        detalhe = f"Conferência não concluída: {erro}"
        _salvar_conferencia(usuario, localizador, voucher, hotel, "erro", None, detalhe)
        registrar_log("ocorrencia", detalhe, localizador=localizador, voucher=voucher, hotel=hotel, usuario=usuario)
        _mensagem(f"{localizador}: {detalhe}", "erro")
        if navegador_fechado(erro):
            raise NavegadorFechado(str(erro)) from erro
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
