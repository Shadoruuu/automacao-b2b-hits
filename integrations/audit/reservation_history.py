from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class Historico:
    def __init__(self, caminho: Path):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(caminho)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS mensagens (
              message_id TEXT PRIMARY KEY, internet_message_id TEXT, assunto TEXT,
              remetente TEXT, recebido_em TEXT, alterado_em TEXT, status TEXT NOT NULL, detalhe TEXT,
              url_voucher_redigida TEXT, dados_json TEXT, atualizado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reservas (
              chave TEXT PRIMARY KEY, message_id TEXT NOT NULL, codigo_reserva TEXT,
              codigo_voucher TEXT, hotel TEXT, status TEXT NOT NULL, dados_json TEXT NOT NULL,
              motivos_json TEXT NOT NULL, criado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS estado (
              chave TEXT PRIMARY KEY, valor TEXT NOT NULL, atualizado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS execucoes (
              id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT NOT NULL,
              fim TEXT, mensagens INTEGER NOT NULL DEFAULT 0, detalhe TEXT
            );
            CREATE TABLE IF NOT EXISTS eventos (
              id INTEGER PRIMARY KEY AUTOINCREMENT, chave_reserva TEXT NOT NULL,
              message_id TEXT NOT NULL, status TEXT NOT NULL, detalhe TEXT NOT NULL,
              criado_em TEXT NOT NULL
            );
        """)
        colunas = {linha[1] for linha in self._db.execute("PRAGMA table_info(mensagens)")}
        if "alterado_em" not in colunas:
            self._db.execute("ALTER TABLE mensagens ADD COLUMN alterado_em TEXT NOT NULL DEFAULT ''")
        self._db.commit()

    @staticmethod
    def agora() -> str:
        return datetime.now(timezone.utc).isoformat()

    def obter_estado(self, chave: str) -> str | None:
        linha = self._db.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
        return linha["valor"] if linha else None

    def salvar_estado(self, chave: str, valor: str) -> None:
        self._db.execute("INSERT INTO estado VALUES (?, ?, ?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor, atualizado_em=excluded.atualizado_em", (chave, valor, self.agora()))
        self._db.commit()

    def processada(self, message_id: str, alterado_em: str) -> bool:
        linha = self._db.execute("SELECT alterado_em FROM mensagens WHERE message_id=?", (message_id,)).fetchone()
        return bool(linha and linha["alterado_em"] == alterado_em)

    def chave_reserva(self, mensagem, reserva) -> str:
        codigo = reserva.codigo_reserva or reserva.codigo_voucher
        if codigo:
            identidade = f"codigo:{codigo.strip().casefold()}"
        elif reserva.hotel and reserva.hospede and reserva.entrada and reserva.saida:
            base = "|".join((reserva.hotel, reserva.hospede, reserva.entrada, reserva.saida))
            identidade = "fingerprint:" + hashlib.sha256(base.casefold().encode("utf-8")).hexdigest()
        else:
            identidade = f"mensagem:{mensagem.id}"
        return f"{(reserva.portal_origem or 'portal?').casefold()}:{identidade}"

    def reserva_existente_em_outra_mensagem(self, chave: str, message_id: str) -> bool:
        linha = self._db.execute("SELECT message_id FROM reservas WHERE chave=?", (chave,)).fetchone()
        return bool(linha and linha["message_id"] != message_id)

    def salvar_resultado(self, mensagem, reserva, validacao, url_redigida: str | None, chave: str) -> None:
        dados = reserva.json_dict()
        now = self.agora()
        with self._db:
            self._db.execute("""INSERT INTO mensagens
                (message_id, internet_message_id, assunto, remetente, recebido_em, alterado_em,
                 status, detalhe, url_voucher_redigida, dados_json, atualizado_em)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET status=excluded.status, detalhe=excluded.detalhe,
                url_voucher_redigida=excluded.url_voucher_redigida, dados_json=excluded.dados_json,
                alterado_em=excluded.alterado_em, atualizado_em=excluded.atualizado_em""",
                (mensagem.id, mensagem.internet_message_id, mensagem.assunto, mensagem.remetente_email,
                 mensagem.recebido_em, mensagem.alterado_em, validacao.status.value, "; ".join(validacao.motivos),
                 url_redigida, json.dumps(dados, ensure_ascii=False), now))
            self._db.execute("""INSERT INTO reservas VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chave) DO UPDATE SET status=excluded.status, dados_json=excluded.dados_json,
                motivos_json=excluded.motivos_json""",
                (chave, mensagem.id, reserva.codigo_reserva, reserva.codigo_voucher, reserva.hotel,
                 validacao.status.value, json.dumps(dados, ensure_ascii=False),
                 json.dumps(validacao.motivos, ensure_ascii=False), now))
            self._db.execute("INSERT INTO eventos(chave_reserva, message_id, status, detalhe, criado_em) VALUES (?, ?, ?, ?, ?)",
                             (chave, mensagem.id, validacao.status.value,
                              "; ".join(validacao.motivos), now))

    def fechar(self) -> None:
        self._db.close()

