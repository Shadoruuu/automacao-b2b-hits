"""Limpeza das capturas de tela de erro (data/screenshots).

Cada falha do robô grava um PNG de 150-500 KB e nada os apagava. Aqui saem
os mais velhos que `config.DIAS_CAPTURAS` dias (HITS_DIAS_CAPTURAS no .env;
0 desliga). Só arquivos .png soltos na pasta: subpastas e outros arquivos
ficam como estão.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from . import config

log = logging.getLogger(__name__)


def limpar_capturas_antigas(dias: int | None = None, pasta: Path | None = None,
                            agora: float | None = None) -> int:
    """Apaga as capturas mais velhas que `dias`. Devolve quantas apagou."""
    dias = config.DIAS_CAPTURAS if dias is None else dias
    pasta = config.SCREENSHOTS_DIR if pasta is None else pasta
    if dias <= 0 or not pasta.is_dir():
        return 0
    limite = (time.time() if agora is None else agora) - dias * 86_400
    apagadas = liberados = 0
    for arquivo in pasta.glob("*.png"):
        try:
            if not arquivo.is_file() or arquivo.stat().st_mtime >= limite:
                continue
            tamanho = arquivo.stat().st_size
            arquivo.unlink()
        except OSError as erro:  # arquivo aberto em outro programa: tenta na próxima
            log.warning("Não consegui apagar a captura %s: %s", arquivo.name, erro)
            continue
        apagadas += 1
        liberados += tamanho
    if apagadas:
        log.info("Limpeza: %d captura(s) com mais de %d dias apagada(s) (%.1f MB).",
                 apagadas, dias, liberados / 1_048_576)
    return apagadas
