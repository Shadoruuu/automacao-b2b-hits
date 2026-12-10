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
    """Quando roda cada trabalho.

    Primeira execução depois de subir o servidor:
    - a leitura dos e-mails começa logo (1 min);
    - inserção e cancelamento vêm depois dela (2 e 3 min), já com a fila atualizada;
    - a conferência vem por último (4 min).
    """

    def __init__(self, coleta_min: int | None = None, conferencia_min: int | None = None,
                 agora: datetime | None = None, cancelamento_min: int | None = None,
                 insercao_min: int | None = None) -> None:
        agora = agora or datetime.now()

        def intervalo(valor, nome, padrao):
            return _minutos(nome, padrao) if valor is None else valor

        def trabalho(minutos: int, primeira_min: int | None = None) -> dict:
            primeira = minutos if primeira_min is None else primeira_min
            return {"intervalo_min": minutos, "ultima": None, "resultado": None,
                    "proxima": agora + timedelta(minutes=primeira) if minutos else None}

        self._trava = threading.Lock()
        self.trabalhos = {
            "coleta": trabalho(intervalo(coleta_min, "AUTOMACAO_COLETA_MIN", 5), 1),
            "insercao": trabalho(intervalo(insercao_min, "AUTOMACAO_INSERCAO_MIN", 5), 2),
            "cancelamento": trabalho(intervalo(cancelamento_min, "AUTOMACAO_CANCELAMENTO_MIN", 5), 3),
            "conferencia": trabalho(intervalo(conferencia_min, "AUTOMACAO_CONFERENCIA_MIN", 5), 4),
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
