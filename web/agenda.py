"""Trabalhos automáticos dos robôs (pedido de 2026-12-07): leitura dos
e-mails a cada 10 min e conferência a cada 1 h das reservas nunca
conferidas; cancelamento dos avisos do portal (2026-12-08), desligado por
padrão.

Cada trabalho só dispara quando o robô dele está livre; se estiver ocupado,
tenta de novo no próximo giro (a cada 30 s). Inserir no HITS continua sendo
só pelo botão. Intervalos em minutos no .env: AUTOMACAO_COLETA_MIN (padrão
10), AUTOMACAO_CONFERENCIA_MIN (padrão 60) e AUTOMACAO_CANCELAMENTO_MIN
(padrão 0); 0 desliga o respectivo trabalho.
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
                 agora: datetime | None = None, cancelamento_min: int | None = None) -> None:
        agora = agora or datetime.now()
        coleta_min = _minutos("AUTOMACAO_COLETA_MIN", 10) if coleta_min is None else coleta_min
        conferencia_min = _minutos("AUTOMACAO_CONFERENCIA_MIN", 60) if conferencia_min is None else conferencia_min
        cancelamento_min = (_minutos("AUTOMACAO_CANCELAMENTO_MIN", 0) if cancelamento_min is None
                            else cancelamento_min)
        self._trava = threading.Lock()
        self.trabalhos = {
            "coleta": {"intervalo_min": coleta_min, "ultima": None, "resultado": None,
                       "proxima": agora + timedelta(minutes=1) if coleta_min else None},
            "conferencia": {"intervalo_min": conferencia_min, "ultima": None, "resultado": None,
                            "proxima": agora + timedelta(minutes=conferencia_min) if conferencia_min else None},
            # Depois da leitura (que acha os e-mails de cancelamento).
            "cancelamento": {"intervalo_min": cancelamento_min, "ultima": None, "resultado": None,
                             "proxima": agora + timedelta(minutes=2) if cancelamento_min else None},
        }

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
                t.update(ultima=agora, resultado=resultado,
                         proxima=agora + timedelta(minutes=t["intervalo_min"]))
            if resultado == "disparado":
                disparados.append(nome)
        return disparados

    @staticmethod
    def _disparar(nome: str) -> str:
        try:
            if nome == "coleta":
                robo.iniciar_coleta(USUARIO, automatico=True)
                return "disparado"
            if nome == "cancelamento":
                if not robo.pendentes_de_cancelamento():
                    return "nada a cancelar"
                robo.iniciar_cancelamento(USUARIO, None)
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
