"""Configuração do robô do HITS: variáveis do .env + YAMLs versionados em ./config/.

Substitui o `nucleo.config.settings` do projeto de origem. Os nomes antigos
(SISTEMA_URL, SISTEMA_USUARIO...) continuam aceitos, mas os nomes deste
projeto (HITS_BASE_URL, HITS_USERNAME, HITS_PASSWORD) têm prioridade.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

RAIZ_PROJETO = Path(__file__).resolve().parents[2]
PASTA_CONFIG = Path(__file__).resolve().parent / "config"
PASTA_DADOS = RAIZ_PROJETO / "data"


def _carregar_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # dotenv é opcional para os testes
        return
    load_dotenv(RAIZ_PROJETO / ".env")


def _env(*nomes: str, padrao: str = "") -> str:
    for nome in nomes:
        valor = os.getenv(nome)
        if valor is not None and valor.strip():
            return valor.strip()
    return padrao


def _env_bool(nome: str, padrao: bool) -> bool:
    valor = os.getenv(nome)
    if valor is None or not valor.strip():
        return padrao
    return valor.strip().casefold() in {"1", "true", "sim", "s", "yes", "on"}


def _env_int(nome: str, padrao: int) -> int:
    try:
        return int(_env(nome, padrao=str(padrao)))
    except ValueError:
        return padrao


def _yaml(nome: str) -> dict:
    with open(PASTA_CONFIG / nome, encoding="utf-8") as arquivo:
        return yaml.safe_load(arquivo) or {}


_carregar_env()

# --- acesso ---------------------------------------------------------------
SISTEMA_URL = _env("HITS_BASE_URL", "SISTEMA_URL")
SISTEMA_USUARIO = _env("HITS_USERNAME", "SISTEMA_USUARIO")
SISTEMA_SENHA = _env("HITS_PASSWORD", "SISTEMA_SENHA")
# A conta do .env é de rede (cai em "Select brand", observado em 2026-11-30).
REDE_SISTEMA_USUARIO = _env("REDE_SISTEMA_USUARIO", "HITS_USERNAME")
REDE_SISTEMA_SENHA = _env("REDE_SISTEMA_SENHA", "HITS_PASSWORD")
SISTEMA_MULTI_PROPRIEDADE = _env_bool("HITS_MULTI_PROPRIEDADE", True)
STORAGE_STATE_PATH = Path(_env("HITS_STORAGE_STATE", "STORAGE_STATE_PATH",
                               padrao=str(RAIZ_PROJETO / "storage_state_rede.json")))
STORAGE_STATE_REDE_PATH = Path(_env("STORAGE_STATE_REDE_PATH", padrao=str(STORAGE_STATE_PATH)))

# --- navegador --------------------------------------------------------------
# Padrão: janela visível e modo acompanhado (pausa para intervenção manual e
# grava o que a pessoa fez). Para rodar sem ninguém olhando, ligar
# HITS_HEADLESS=true e HITS_MODO_ACOMPANHADO=false.
HEADLESS = _env_bool("HITS_HEADLESS", False)
MODO_ACOMPANHADO = _env_bool("HITS_MODO_ACOMPANHADO", True)
SLOW_MO_MS = _env_int("HITS_SLOW_MO_MS", 0)
TIMEOUT_PADRAO_MS = _env_int("TIMEOUT_PADRAO_MS", 15000)
FORMATO_DATA_SISTEMA = _env("FORMATO_DATA_SISTEMA", padrao="%d/%m/%Y")

# --- execução ---------------------------------------------------------------
TENTATIVAS = _env_int("HITS_TENTATIVAS", 3)
ESPERA_INICIAL_SEGUNDOS = _env_int("HITS_ESPERA_INICIAL_SEGUNDOS", 10)
ESTRATEGIA_DEDUP = _env("ESTRATEGIA_DEDUP", padrao="numero_reserva")
SCREENSHOTS_DIR = PASTA_DADOS / "screenshots"
# Capturas de tela de erro mais velhas que isso são apagadas (0 = nunca apagar).
DIAS_CAPTURAS = _env_int("HITS_DIAS_CAPTURAS", 30)
INTERVENCOES_DIR = PASTA_DADOS / "intervencoes"
REGISTRO_DB = PASTA_DADOS / "registro_hits.sqlite"
PASTA_VOUCHERS = PASTA_DADOS / "vouchers"
# Promotor de Vendas que o robô põe em toda reserva que insere (pedido de
# 2026-12-07); vazio desliga.
PROMOTOR = _env("HITS_PROMOTOR", padrao="PILOTO TESTE").strip()
# Motivo escolhido no HITS ao cancelar pelo e-mail de cancelamento do portal.
MOTIVO_CANCELAMENTO = _env("HITS_MOTIVO_CANCELAMENTO", padrao="CANCELOU A RESERVA").strip()

# --- YAMLs ------------------------------------------------------------------
SELETORES: dict = _yaml("selectors.yaml")
CAMPOS: dict = _yaml("campos.yaml").get("campos", {})
HOTEIS_REDE: list[dict] = _yaml("hoteis_rede.yaml").get("hoteis", [])


def validar_configuracao() -> list[str]:
    """Problemas que impedem abrir o HITS (lista vazia = ok)."""
    problemas = []
    if not SISTEMA_URL:
        problemas.append("HITS_BASE_URL não definido no .env")
    if not SISTEMA_USUARIO or not SISTEMA_SENHA:
        problemas.append("HITS_USERNAME/HITS_PASSWORD não definidos no .env")
    if HEADLESS and MODO_ACOMPANHADO:
        problemas.append("HITS_MODO_ACOMPANHADO exige janela visível (HITS_HEADLESS=false)")
    return problemas
