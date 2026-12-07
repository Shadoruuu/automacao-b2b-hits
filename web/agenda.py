"""Trabalhos automáticos do robô (pedido de 2026-12-07): leitura dos e-mails
a cada 10 min e conferência a cada 1 h das reservas nunca conferidas.

Só dispara quando o robô está livre; se estiver ocupado na hora, tenta de
novo no próximo giro (a cada 30 s) e roda assim que liberar. Inserir no HITS
continua sendo só pelo botão. Intervalos em minutos no .env:
AUTOMACAO_COLETA_MIN (padrão 10) e AUTOMACAO_CONFERENCIA_MIN (padrão 60);
0 desliga o respectivo trabalho.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta

from . import robo

log = logging.getLogger(__name__)
USUARIO = "Automático"
GIRO_S = 30


def _minutos(nome: str, padrao: int) -> int:
    try:
        return max(0, int(os.environ.get(nome, padrao)))
    except ValueError:
        return padrao


class Agenda:
    """Quando roda cada trabalho. `primeira`: minutos até a 1ª execução depois
    de subir o servidor (a conferência abre o HITS, então espera o intervalo
    inteiro; a leitura dos e-mails começa logo)."""

    def __init__(self, coleta_min: int | None = None, conferencia_min: int | None = None,
                 agora: datetime | None = None) -> None:
        agora = agora or datetime.now()
        coleta_min = _minutos("AUTOMACAO_COLETA_MIN", 10) if coleta_min is None else coleta_min
        conferencia_min = _minutos("AUTOMACAO_CONFERENCIA_MIN", 60) if conferencia_min is None else conferencia_min
        self._trava = threading.Lock()
        self.trabalhos = {
            "coleta": {"intervalo_min": coleta_min, "ultima": None, "resultado": None,
                       "proxima": agora + timedelta(minutes=1) if coleta_min else None},
            "conferencia": {"intervalo_min": conferencia_min, "ultima": None, "resultado": None,
                            "proxima": agora + timedelta(minutes=conferencia_min) if conferencia_min else None},
        }

    def giro(self, agora: datetime | None = None) -> list[str]:
        """Dispara o primeiro trabalho vencido (o outro espera o próximo giro).
        Devolve o que de fato disparou."""
        agora = agora or datetime.now()
        disparados = []
        for nome, t in self.trabalhos.items():
            if not t["proxima"] or agora < t["proxima"]:
                continue
            resultado = self._disparar(nome)
            if resultado == "ocupado":
                continue                      # tenta de novo no próximo giro
            with self._trava:
                t.update(ultima=agora, resultado=resultado,
                         proxima=agora + timedelta(minutes=t["intervalo_min"]))
            if resultado == "disparado":
                disparados.append(nome)
                break                         # um trabalho por giro: o robô roda um de cada vez
        return disparados

    @staticmethod
    def _disparar(nome: str) -> str:
        try:
            if nome == "coleta":
                robo.iniciar_coleta(USUARIO, automatico=True)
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
                           "ultima": t["ultima"].isoformat(timespec="seconds") if t["ultima"] else None,
                           "proxima": t["proxima"].isoformat(timespec="seconds") if t["proxima"] else None}
                    for nome, t in self.trabalhos.items()}


AGENDA: Agenda | None = None
