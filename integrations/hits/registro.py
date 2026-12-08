"""Registro local (SQLite em data/) do que já foi feito no HITS, por localizador.

Serve para nunca recriar uma reserva: o voucher é gravado aqui assim que a
reserva existe, e uma nova execução do mesmo localizador só retoma a
correção. Estados:
  criada             voucher existe; correção ainda não rodou/terminou
  concluida          criada, corrigida e conferida campo a campo no HITS
  conferir           criada e corrigida, mas a conferência final falhou ou achou
                     divergência que o robô não sabe editar — uma nova execução
                     refaz só a conferência (lê e corrige o que sabe)
  correcao_pendente  criada, mas a correção falhou — retomar pelo voucher
  incerta            a criação foi disparada e o resultado não se confirmou
  duplicada          o HITS já tinha o localizador
  bloqueada          o voucher tinha dúvida; nada foi gravado
  erro               falhou antes de criar; pode tentar de novo
  cancelada          o portal avisou o cancelamento e o robô cancelou no HITS
                     (ou não havia reserva ativa); nunca é inserida de novo
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import config

RETOMAR_CORRECAO = ("criada", "correcao_pendente")
RETOMAR_CONFERENCIA = ("conferir",)
NAO_TOCAR = ("concluida", "incerta", "duplicada", "cancelada")


class Registro:
    def __init__(self, caminho: Path | None = None) -> None:
        caminho = caminho or config.REGISTRO_DB
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(caminho)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS reservas (
              localizador TEXT PRIMARY KEY, hotel TEXT, voucher TEXT,
              status TEXT NOT NULL, detalhe TEXT, dados_json TEXT, atualizado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS eventos (
              id INTEGER PRIMARY KEY AUTOINCREMENT, localizador TEXT NOT NULL,
              status TEXT NOT NULL, detalhe TEXT, voucher TEXT, criado_em TEXT NOT NULL
            );
        """)

    def obter(self, localizador: str) -> dict | None:
        linha = self._db.execute("SELECT * FROM reservas WHERE localizador=?", (localizador,)).fetchone()
        return dict(linha) if linha else None

    def listar(self) -> list[dict]:
        """Todas as reservas do registro, da mais recente à mais antiga."""
        return [dict(linha) for linha in self._db.execute("SELECT * FROM reservas ORDER BY atualizado_em DESC")]

    def registrar(self, localizador: str, status: str, detalhe: str = "", *, hotel: str = "",
                  voucher: str | None = None, dados: dict | None = None) -> None:
        agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        anterior = self.obter(localizador) or {}
        voucher = voucher or anterior.get("voucher")   # nunca perde um voucher já conhecido
        with self._db:
            self._db.execute(
                """INSERT INTO reservas VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(localizador) DO UPDATE SET hotel=excluded.hotel, voucher=excluded.voucher,
                   status=excluded.status, detalhe=excluded.detalhe,
                   dados_json=COALESCE(excluded.dados_json, reservas.dados_json),
                   atualizado_em=excluded.atualizado_em""",
                (localizador, hotel or anterior.get("hotel"), voucher, status, detalhe,
                 json.dumps(dados, ensure_ascii=False, default=str) if dados is not None else None, agora),
            )
            self._db.execute(
                "INSERT INTO eventos(localizador, status, detalhe, voucher, criado_em) VALUES (?, ?, ?, ?, ?)",
                (localizador, status, detalhe, voucher, agora),
            )

    def fechar(self) -> None:
        self._db.close()
