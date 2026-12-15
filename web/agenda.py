"""Trabalhos automáticos dos robôs.

Histórico:
- 2026-12-07: leitura dos e-mails e conferência das reservas nunca conferidas.
- 2026-12-08: cancelamento dos avisos do portal.
- 2026-12-10: leitura, inserção no HITS, cancelamento e conferência passam a rodar a cada 5 min.

A inserção automática só pega as reservas novas (pendente) e as que pararam
no meio (criada, correção pendente): `robo.pendentes_de_insercao`. As que deram
erro ou ficaram incertas continuam só pelo botão, para o robô não repetir no
HITS, a cada giro, uma reserva com problema. Os botões manuais seguem valendo.

Cada trabalho só dispara quando o robô dele está livre. Se estiver ocupado,
tenta de novo no próximo giro (a cada 30 s).

Intervalos em minutos no .env (0 desliga o trabalho):
- AUTOMACAO_COLETA_MIN, padrão 5;
- AUTOMACAO_INSERCAO_MIN, padrão 5;
- AUTOMACAO_CANCELAMENTO_MIN, padrão 5;
- AUTOMACAO_CONFERENCIA_MIN, padrão 5.

Crédito (2026-12-15): a coleta só roda quando alguém clica em "Coletar agora".
AUTOMACAO_CREDITO_HORA=06:00 no .env a faz rodar sozinha uma vez por dia nessa hora.

Pedido de 2026-12-10: a leitura e a inserção automáticas podem ser pausadas
pela tela (botão "Pausar automático") e retomadas escolhendo o intervalo. A
escolha fica em data/agenda.json e vale também depois de reiniciar o servidor
(o .env só dá o intervalo inicial).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import robo

log = logging.getLogger(__name__)
USUARIO = "Automático"
GIRO_S = 30
# Trabalhos que a tela pausa e retoma, e os intervalos oferecidos ao retomar.
CONTROLAVEIS = ("coleta", "insercao")
# Trabalhos B2B que podem ficar pausados em data/agenda.json (2026-12-15: "temporariamente
# vamos usar apenas a função de crédito"). O botão da tela continua mexendo só nos CONTROLAVEIS.
PAUSAVEIS = ("coleta", "insercao", "cancelamento", "conferencia")
OPCOES_MIN = (5, 10, 15, 30, 60)


def _minutos(nome: str, padrao: int) -> int:
    try:
        return max(0, int(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


def _hora(texto: str | None) -> tuple[int, int] | None:
    """'06:00' -> (6, 0); vazio ou inválido -> None (desligado)."""
    try:
        horas, minutos = (int(p) for p in str(texto or "").strip().split(":"))
    except ValueError:
        return None
    return (horas, minutos) if 0 <= horas < 24 and 0 <= minutos < 60 else None


def proxima_na_hora(agora: datetime, hora: tuple[int, int]) -> datetime:
    """Próxima vez em que o relógio marca `hora`, depois de `agora`."""
    alvo = agora.replace(hour=hora[0], minute=hora[1], second=0, microsecond=0)
    return alvo if alvo > agora else alvo + timedelta(days=1)


class Agenda:
    """Quando roda cada trabalho.

    Primeira execução depois de subir o servidor:
    - a leitura dos e-mails começa logo (1 min);
    - inserção e cancelamento vêm depois dela (2 e 3 min), já com a fila atualizada;
    - a conferência vem por último (4 min).
    """

    def __init__(self, coleta_min: int | None = None, conferencia_min: int | None = None,
                 agora: datetime | None = None, cancelamento_min: int | None = None,
                 insercao_min: int | None = None, arquivo: Path | None = None,
                 credito_hora: str | None = None) -> None:
        agora = agora or datetime.now()
        self._arquivo = arquivo

        def intervalo(valor, nome, padrao):
            return _minutos(nome, padrao) if valor is None else valor

        def trabalho(minutos: int, primeira_min: int | None = None) -> dict:
            primeira = minutos if primeira_min is None else primeira_min
            return {"intervalo_min": minutos, "ultima": None, "resultado": None, "pausado": False,
                    "proxima": agora + timedelta(minutes=primeira) if minutos else None}

        self._trava = threading.Lock()
        self.trabalhos = {
            "coleta": trabalho(intervalo(coleta_min, "AUTOMACAO_COLETA_MIN", 5), 1),
            "insercao": trabalho(intervalo(insercao_min, "AUTOMACAO_INSERCAO_MIN", 5), 2),
            "cancelamento": trabalho(intervalo(cancelamento_min, "AUTOMACAO_CANCELAMENTO_MIN", 5), 3),
            "conferencia": trabalho(intervalo(conferencia_min, "AUTOMACAO_CONFERENCIA_MIN", 5), 4),
        }
        # 2026-12-15: o Crédito só coleta quando alguém clica em "Coletar agora" (padrão sem hora).
        hora = _hora(os.environ.get("AUTOMACAO_CREDITO_HORA", "") if credito_hora is None else credito_hora)
        self.trabalhos["credito"] = {
            "intervalo_min": 24 * 60 if hora else 0, "hora": hora, "ultima": None, "resultado": None,
            "pausado": False, "proxima": proxima_na_hora(agora, hora) if hora else None}
        # O que foi escolhido na tela vale sobre o .env.
        for nome, salvo in self._ler().items():
            t = self.trabalhos.get(nome)
            if t is None or nome not in PAUSAVEIS:
                continue
            minutos = salvo.get("intervalo_min")
            if isinstance(minutos, int) and minutos > 0:
                if t["proxima"] is None:
                    t["proxima"] = agora + timedelta(minutes=minutos)
                t["intervalo_min"] = minutos
            if salvo.get("pausado"):
                t.update(pausado=True, proxima=None)

    def _ler(self) -> dict:
        if not self._arquivo or not self._arquivo.exists():
            return {}
        try:
            dados = json.loads(self._arquivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("Não li %s; a agenda segue o .env.", self._arquivo)
            return {}
        return dados if isinstance(dados, dict) else {}

    def _salvar(self) -> None:
        if not self._arquivo:
            return
        dados = {nome: {"pausado": self.trabalhos[nome]["pausado"],
                        "intervalo_min": self.trabalhos[nome]["intervalo_min"]} for nome in PAUSAVEIS}
        try:
            self._arquivo.parent.mkdir(parents=True, exist_ok=True)
            self._arquivo.write_text(json.dumps(dados, indent=2), encoding="utf-8")
        except OSError:
            log.exception("Não gravei a agenda em %s", self._arquivo)

    @staticmethod
    def _validar(nomes) -> list[str]:
        nomes = list(nomes or CONTROLAVEIS)
        fora = [n for n in nomes if n not in PAUSAVEIS]
        if fora:
            raise ValueError(f"Trabalho que não se pausa pela tela: {', '.join(fora)}.")
        return nomes

    def pausar(self, nomes=None) -> None:
        """Para de disparar os trabalhos (o que já está rodando termina)."""
        nomes = self._validar(nomes)
        with self._trava:
            for nome in nomes:
                self.trabalhos[nome].update(pausado=True, proxima=None)
            self._salvar()

    def retomar(self, nomes=None, minutos: int | None = None, agora: datetime | None = None) -> None:
        """Volta a disparar, a cada `minutos` (sem eles, o intervalo de antes).
        A primeira rodada sai no próximo giro."""
        nomes = self._validar(nomes)
        if minutos is not None and not 1 <= minutos <= 24 * 60:
            raise ValueError("O intervalo vai de 1 min a 24 h.")
        agora = agora or datetime.now()
        with self._trava:
            for nome in nomes:
                t = self.trabalhos[nome]
                t["intervalo_min"] = minutos or t["intervalo_min"] or OPCOES_MIN[0]
                t.update(pausado=False, proxima=agora)
            self._salvar()

    def giro(self, agora: datetime | None = None) -> list[str]:
        """Dispara os trabalhos vencidos cujo robô está livre (cada robô é
        independente). Devolve o que de fato disparou."""
        agora = agora or datetime.now()
        disparados = []
        for nome, t in self.trabalhos.items():
            if not t["proxima"] or agora < t["proxima"]:
                continue
            resultado = self._disparar(nome)
            if resultado == "ocupado":
                continue                      # tenta de novo no próximo giro
            with self._trava:
                if t["pausado"]:
                    proxima = None
                elif t.get("hora"):
                    proxima = proxima_na_hora(agora, t["hora"])
                else:
                    proxima = agora + timedelta(minutes=t["intervalo_min"])
                t.update(ultima=agora, resultado=resultado, proxima=proxima)
            if resultado == "disparado":
                disparados.append(nome)
        return disparados

    @staticmethod
    def _disparar(nome: str) -> str:
        try:
            if nome == "coleta":
                robo.iniciar_coleta(USUARIO, automatico=True)
                return "disparado"
            if nome == "insercao":
                pendentes = robo.pendentes_de_insercao()
                if not pendentes:
                    return "nada a inserir"
                robo.iniciar_insercao(USUARIO, pendentes)
                return "disparado"
            if nome == "cancelamento":
                if not robo.pendentes_de_cancelamento():
                    return "nada a cancelar"
                robo.iniciar_cancelamento(USUARIO, None)
                return "disparado"
            if nome == "credito":
                from . import credito

                credito.iniciar_coleta(USUARIO)
                return "disparado"
            pendentes = robo.nunca_conferidas()
            if not pendentes:
                return "nada a conferir"
            robo.iniciar_conferencia(USUARIO, pendentes)
            return "disparado"
        except robo.RoboOcupado:
            return "ocupado"
        except Exception as erro:  # noqa: BLE001 — agenda nunca derruba o servidor
            log.exception("Trabalho automático %s falhou ao disparar", nome)
            return f"erro: {erro}"

    def estado(self) -> dict:
        with self._trava:
            return {nome: {"intervalo_min": t["intervalo_min"], "resultado": t["resultado"],
                           "pausado": t["pausado"],
                           "hora": "%02d:%02d" % t["hora"] if t.get("hora") else None,
                           "ultima": t["ultima"].isoformat(timespec="seconds") if t["ultima"] else None,
                           "proxima": t["proxima"].isoformat(timespec="seconds") if t["proxima"] else None}
                    for nome, t in self.trabalhos.items()}


AGENDA: Agenda | None = None
