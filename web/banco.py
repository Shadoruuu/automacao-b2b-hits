"""Banco SQLite da interface web: usuários, sessões, fila de reservas e log."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("AUTOMACAO_WEB_DB", WEB_DIR.parent / "automacao.db"))
ROLES = {"admin": "ADMIN", "operador": "OPERADOR"}
# Tipos do log de operações (aba Log).
TIPOS_LOG = ("coleta", "insercao", "alteracao", "cancelamento", "conferencia", "ocorrencia", "credito", "noshow")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def init_db() -> None:
    with connect() as conn:
        conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY COLLATE NOCASE,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ({", ".join(repr(r) for r in ROLES)})),
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            username TEXT NOT NULL COLLATE NOCASE REFERENCES users(username) ON DELETE CASCADE,
            expires_at TEXT NOT NULL
        );
        -- Uma linha por e-mail não lido encontrado na última coleta.
        CREATE TABLE IF NOT EXISTS fila (
            entry_id TEXT PRIMARY KEY,
            tipo TEXT NOT NULL DEFAULT 'reserva',   -- 'reserva' ou 'cancelamento' (aviso do portal)
            recebido_em TEXT,
            assunto TEXT,
            localizador TEXT,
            hotel TEXT,
            check_in TEXT,
            check_out TEXT,
            hospede TEXT,
            composicao TEXT,
            valor TEXT,
            status TEXT NOT NULL,
            detalhe TEXT,
            voucher TEXT,
            categoria TEXT,
            categoria_alocada TEXT,
            coletado_em TEXT NOT NULL,
            atualizado_em TEXT NOT NULL
        );
        """)
        _criar_ou_migrar_conferencias(conn)
        _criar_ou_migrar_log(conn)
        _criar_credito(conn)
        _criar_noshow(conn)
        usuarios = {linha[1] for linha in conn.execute("PRAGMA table_info(users)")}
        if "credito" not in usuarios:   # 2026-12-15: acesso ao Crédito (escreve no HITS) por pessoa
            conn.execute("ALTER TABLE users ADD COLUMN credito INTEGER NOT NULL DEFAULT 0")
        existentes = {linha[1] for linha in conn.execute("PRAGMA table_info(fila)")}
        for coluna in ("categoria", "categoria_alocada"):   # filas criadas antes de 2026-12-07
            if coluna not in existentes:
                conn.execute(f"ALTER TABLE fila ADD COLUMN {coluna} TEXT")
        if "tipo" not in existentes:   # filas criadas antes de 2026-12-08
            conn.execute("ALTER TABLE fila ADD COLUMN tipo TEXT NOT NULL DEFAULT 'reserva'")
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now(),))


# Resultado de cada conferência (a tela mostra a última por localizador).
# "cancelada" desde 2026-12-08: a reserva estava Cancelada no HITS e o robô parou.
RESULTADOS_CONFERENCIA = ("ok", "corrigido", "divergente", "erro", "cancelada")


def _sql_conferencias() -> str:
    return f"""CREATE TABLE conferencias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            localizador TEXT NOT NULL,
            voucher TEXT,
            hotel TEXT,
            conferido_em TEXT NOT NULL,
            resultado TEXT NOT NULL CHECK(resultado IN ({", ".join(repr(r) for r in RESULTADOS_CONFERENCIA)})),
            campos_json TEXT,
            detalhe TEXT,
            usuario TEXT
        )"""


def _criar_ou_migrar_conferencias(conn) -> None:
    """Mesmo caminho do log: o CHECK de uma versão com menos resultados
    obriga a recriar a tabela, mantendo os registros."""
    linha = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='conferencias'").fetchone()
    if linha is None:
        conn.execute(_sql_conferencias())
    elif any(repr(r) not in linha[0] for r in RESULTADOS_CONFERENCIA):
        conn.execute("DROP INDEX IF EXISTS conferencias_localizador")
        conn.execute("ALTER TABLE conferencias RENAME TO conferencias_antigo")
        conn.execute(_sql_conferencias())
        conn.execute("INSERT INTO conferencias SELECT * FROM conferencias_antigo")
        conn.execute("DROP TABLE conferencias_antigo")
    conn.execute("CREATE INDEX IF NOT EXISTS conferencias_localizador ON conferencias(localizador, id)")


# Crédito (automacao_credito/, 2026-12-15).
# Estado da anotação no HITS de cada marca ("Já cobrei" / "Cartão inválido"):
# anotar -> anotando -> anotado; ao desfazer, remover -> removendo -> removido.
# "descartada" = desfeita antes de chegar ao HITS; "erro" = o robô não conseguiu.
ESTADOS_HITS_CREDITO = ("anotar", "anotando", "anotado", "remover", "removendo", "removido", "descartada", "erro")


def _criar_credito(conn) -> None:
    conn.executescript(f"""
    -- Última coleta de cada hotel (a coleta de um hotel substitui as linhas dele).
    CREATE TABLE IF NOT EXISTS credito_reservas (
        hotel TEXT NOT NULL,
        voucher TEXT NOT NULL,
        localizador TEXT,
        hospede TEXT,
        empresa TEXT,
        canal TEXT,
        check_in TEXT,
        check_out TEXT,
        valor REAL,
        valor_pago REAL,
        situacao TEXT NOT NULL,
        coletado_em TEXT NOT NULL,
        PRIMARY KEY (hotel, voucher)
    );
    CREATE TABLE IF NOT EXISTS credito_coletas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        iniciada_em TEXT NOT NULL,
        concluida_em TEXT,
        inicio TEXT NOT NULL,
        fim TEXT NOT NULL,
        usuario TEXT,
        hoteis_json TEXT,
        falhas_json TEXT,
        resumo TEXT
    );
    CREATE TABLE IF NOT EXISTS credito_marcas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        hotel TEXT NOT NULL,
        voucher TEXT NOT NULL,
        tipo TEXT NOT NULL CHECK(tipo IN ('cobrado', 'cartao_invalido')),
        linha TEXT NOT NULL,
        usuario TEXT NOT NULL,
        marcada_em TEXT NOT NULL,
        ativa INTEGER NOT NULL DEFAULT 1,
        desfeita_por TEXT,
        desfeita_em TEXT,
        hits TEXT NOT NULL CHECK(hits IN ({", ".join(repr(e) for e in ESTADOS_HITS_CREDITO)})),
        hits_detalhe TEXT,
        hits_em TEXT,
        -- retrato da reserva no momento da marca (relatório de cobranças)
        hospede TEXT,
        empresa TEXT,
        check_in TEXT,
        valor REAL,
        situacao TEXT
    );
    -- Detalhe já lido de cada reserva (faturada, empresa, valor pago): a coleta
    -- só lê de novo quando precisa (automacao_credito.regras.precisa_ler_detalhe).
    CREATE TABLE IF NOT EXISTS credito_detalhes (
        hotel TEXT NOT NULL,
        voucher TEXT NOT NULL,
        faturada INTEGER NOT NULL,
        empresa TEXT,
        valor_pago REAL,
        situacao TEXT,
        lido_em TEXT NOT NULL,
        PRIMARY KEY (hotel, voucher)
    );
    -- Relatório mensal (pedido de 2026-12-15): toda reserva que a coleta já viu
    -- sem crédito ou parcial fica aqui, mesmo depois de sair da lista, com
    -- quando foi vista paga e quando saiu (cancelada, faturada...).
    CREATE TABLE IF NOT EXISTS credito_acompanhamento (
        hotel TEXT NOT NULL,
        voucher TEXT NOT NULL,
        localizador TEXT,
        hospede TEXT,
        empresa TEXT,
        canal TEXT,
        check_in TEXT,
        valor REAL,
        identificada_em TEXT NOT NULL,
        situacao_inicial TEXT NOT NULL,
        situacao TEXT NOT NULL,
        paga_em TEXT,
        fora_em TEXT,
        atualizado_em TEXT NOT NULL,
        PRIMARY KEY (hotel, voucher)
    );
    CREATE INDEX IF NOT EXISTS credito_acompanhamento_check_in ON credito_acompanhamento(check_in);
    -- Relatório de cada mês, guardado quando é gerado (sozinho no dia 10 ou pela tela).
    CREATE TABLE IF NOT EXISTS credito_relatorios (
        mes TEXT PRIMARY KEY,
        gerado_em TEXT NOT NULL,
        usuario TEXT,
        arquivo TEXT NOT NULL,
        totais_json TEXT NOT NULL
    );
    -- Cobranças feitas pela recepção, lançadas na tela de Relatórios (pedido de
    -- 2026-12-16): entram nos relatórios pelo dia da cobrança.
    CREATE TABLE IF NOT EXISTS credito_recepcao (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dia TEXT NOT NULL,
        hotel TEXT,
        quantidade INTEGER NOT NULL CHECK(quantidade > 0),
        valor REAL,
        observacao TEXT,
        usuario TEXT NOT NULL,
        lancada_em TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS credito_recepcao_dia ON credito_recepcao(dia);
    CREATE INDEX IF NOT EXISTS credito_marcas_reserva ON credito_marcas(hotel, voucher, tipo, ativa);
    CREATE INDEX IF NOT EXISTS credito_marcas_hits ON credito_marcas(hits, id);
    """)
    # "Cobrado pela recepção" (pedido de 2026-12-21): "Já cobrei" feito pela recepção.
    if "recepcao" not in {c["name"] for c in conn.execute("PRAGMA table_info(credito_marcas)")}:
        conn.execute("ALTER TABLE credito_marcas ADD COLUMN recepcao INTEGER NOT NULL DEFAULT 0")
    # Gravação que estava no meio quando o servidor caiu: volta para a fila.
    # Anotar é seguro de repetir (o robô vê que a linha já está lá) e remover também.
    conn.execute("UPDATE credito_marcas SET hits='anotar' WHERE hits='anotando'")
    conn.execute("UPDATE credito_marcas SET hits='remover' WHERE hits='removendo'")
    # O acompanhamento começa com o que as coletas anteriores já tinham achado.
    conn.execute("""
        INSERT OR IGNORE INTO credito_acompanhamento(hotel, voucher, localizador, hospede, empresa, canal,
            check_in, valor, identificada_em, situacao_inicial, situacao, atualizado_em)
        SELECT hotel, voucher, localizador, hospede, empresa, canal, check_in, valor,
            coletado_em, situacao, situacao, coletado_em
        FROM credito_reservas WHERE situacao IN ('sem_credito', 'parcial')""")
    # "Já cobrei" em reserva que a coleta trouxe paga (web.credito._acompanhar_paga),
    # inclusive a marcada antes de o servidor ter essa regra: entra como cobrada.
    conn.execute("""
        INSERT OR IGNORE INTO credito_acompanhamento(hotel, voucher, localizador, hospede, empresa, canal,
            check_in, valor, identificada_em, situacao_inicial, situacao, paga_em, atualizado_em)
        SELECT r.hotel, r.voucher, r.localizador, r.hospede, r.empresa, r.canal, r.check_in, r.valor,
            m.marcada_em, 'paga', 'paga', r.coletado_em, m.marcada_em
        FROM credito_marcas m JOIN credito_reservas r ON r.hotel=m.hotel AND r.voucher=m.voucher
        WHERE m.tipo='cobrado' AND m.ativa=1 AND r.situacao='paga'""")


def _criar_noshow(conn) -> None:
    """NO SHOW (pedido de 2026-12-29, web/noshow.py): cada reserva confirmada com
    check-in vencido que a coleta achou fica guardada, com o que a equipe
    registrou nela; a coleta seguinte só atualiza (a marca nunca se perde)."""
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS noshow_reservas (
        hotel TEXT NOT NULL,
        voucher TEXT NOT NULL,
        localizador TEXT,
        hospede TEXT,
        empresa TEXT,
        canal TEXT,
        check_in TEXT NOT NULL,
        check_out TEXT,
        valor REAL,
        recepcao INTEGER NOT NULL DEFAULT 0,
        identificada_em TEXT NOT NULL,
        visto_em TEXT NOT NULL,
        -- deixou de estar Confirmada no HITS (deram entrada, cancelaram...) sem
        -- ninguém marcar: status_hits diz como ficou
        saiu_em TEXT,
        status_hits TEXT,
        situacao TEXT NOT NULL DEFAULT 'pendente'
            CHECK(situacao IN ('pendente', 'cobrada', 'cancelada', 'aguardando')),
        observacao TEXT,
        marcada_por TEXT,
        marcada_em TEXT,
        -- reserva de vários quartos em que só parte ficou para NO SHOW
        quartos INTEGER,
        quartos_noshow INTEGER,
        outros_quartos TEXT,
        -- removida da lista pela equipe (2026-12-29): some da tela e dos
        -- relatórios, a coleta não traz de volta; "Restaurar" desfaz
        removida_em TEXT,
        removida_por TEXT,
        motivo_remocao TEXT,
        PRIMARY KEY (hotel, voucher)
    );
    CREATE INDEX IF NOT EXISTS noshow_reservas_check_in ON noshow_reservas(check_in);
    CREATE TABLE IF NOT EXISTS noshow_coletas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        iniciada_em TEXT NOT NULL,
        concluida_em TEXT,
        inicio TEXT NOT NULL,
        fim TEXT NOT NULL,
        usuario TEXT,
        hoteis_json TEXT,
        falhas_json TEXT,
        resumo TEXT
    );
    """)
    # Quartos (2026-12-29): tabelas criadas antes ganham as colunas.
    colunas = {c["name"] for c in conn.execute("PRAGMA table_info(noshow_reservas)")}
    for coluna, tipo in (("quartos", "INTEGER"), ("quartos_noshow", "INTEGER"), ("outros_quartos", "TEXT"),
                         ("removida_em", "TEXT"), ("removida_por", "TEXT"), ("motivo_remocao", "TEXT")):
        if coluna not in colunas:
            conn.execute(f"ALTER TABLE noshow_reservas ADD COLUMN {coluna} {tipo}")


def _sql_log() -> str:
    return f"""CREATE TABLE log_operacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            criado_em TEXT NOT NULL,
            tipo TEXT NOT NULL CHECK(tipo IN ({", ".join(repr(t) for t in TIPOS_LOG)})),
            localizador TEXT,
            voucher TEXT,
            hotel TEXT,
            detalhe TEXT NOT NULL,
            usuario TEXT
        )"""


def _criar_ou_migrar_log(conn) -> None:
    """Cria o log ou, se a tabela é de uma versão com menos tipos (o CHECK do
    SQLite não muda com ALTER), recria-a mantendo todos os registros."""
    linha = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='log_operacoes'").fetchone()
    if linha is None:
        conn.execute(_sql_log())
    elif any(repr(tipo) not in linha[0] for tipo in TIPOS_LOG):
        conn.execute("DROP INDEX IF EXISTS log_operacoes_tipo")
        conn.execute("ALTER TABLE log_operacoes RENAME TO log_operacoes_antigo")
        conn.execute(_sql_log())
        conn.execute("INSERT INTO log_operacoes SELECT * FROM log_operacoes_antigo")
        conn.execute("DROP TABLE log_operacoes_antigo")
    conn.execute("CREATE INDEX IF NOT EXISTS log_operacoes_tipo ON log_operacoes(tipo, id)")


def registrar_log(tipo: str, detalhe: str, *, localizador: str | None = None, voucher: str | None = None,
                  hotel: str | None = None, usuario: str | None = None) -> None:
    if tipo not in TIPOS_LOG:
        raise ValueError(f"Tipo de log desconhecido: {tipo}")
    with connect() as conn:
        conn.execute(
            "INSERT INTO log_operacoes(criado_em, tipo, localizador, voucher, hotel, detalhe, usuario) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (now(), tipo, localizador, voucher, hotel, detalhe, usuario))
