"""Repetição automática com espera exponencial para falhas temporárias."""
from __future__ import annotations

import time
from functools import wraps

from nucleo.utils.erros import ErroTemporario
from nucleo.utils.logger import obter_logger

log = obter_logger(__name__)


def com_retry(tentativas: int = 3, espera_inicial: float = 10, fator: float = 2):
    """Repete a função quando ela lança ErroTemporario; demais erros sobem direto."""

    def decorador(funcao):
        @wraps(funcao)
        def interno(*args, **kwargs):
            espera = espera_inicial
            for tentativa in range(1, tentativas + 1):
                try:
                    return funcao(*args, **kwargs)
                except ErroTemporario as erro:
                    if tentativa == tentativas:
                        raise
                    log.warning(
                        "Tentativa %d/%d falhou (%s). Nova tentativa em %.0fs.",
                        tentativa, tentativas, erro, espera,
                    )
                    time.sleep(espera)
                    espera *= fator

        return interno

    return decorador
