"""Limpeza das capturas de tela de erro."""
from __future__ import annotations

import os
import time

from integrations.hits.limpeza import limpar_capturas_antigas

DIA = 86_400


def _arquivo(pasta, nome, idade_dias, agora):
    caminho = pasta / nome
    caminho.write_bytes(b"x" * 10)
    os.utime(caminho, (agora - idade_dias * DIA, agora - idade_dias * DIA))
    return caminho


def test_apaga_so_png_antigo(tmp_path):
    agora = time.time()
    velho = _arquivo(tmp_path, "20261001_erro.png", 40, agora)
    novo = _arquivo(tmp_path, "20261201_erro.png", 5, agora)
    outro = _arquivo(tmp_path, "notas.txt", 90, agora)
    (tmp_path / "sub").mkdir()
    dentro = _arquivo(tmp_path / "sub", "antigo.png", 90, agora)
    assert limpar_capturas_antigas(dias=30, pasta=tmp_path, agora=agora) == 1
    assert not velho.exists()
    assert novo.exists() and outro.exists() and dentro.exists()


def test_zero_dias_desliga(tmp_path):
    agora = time.time()
    velho = _arquivo(tmp_path, "a.png", 400, agora)
    assert limpar_capturas_antigas(dias=0, pasta=tmp_path, agora=agora) == 0
    assert velho.exists()


def test_pasta_inexistente_nao_falha(tmp_path):
    assert limpar_capturas_antigas(dias=30, pasta=tmp_path / "nao-existe") == 0
