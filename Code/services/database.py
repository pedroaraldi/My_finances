import sqlite3

DB = "financas.db"


def conectar():
    return sqlite3.connect(DB)


def inicializar():
    with conectar() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS classificacoes (
            transacao_id TEXT PRIMARY KEY,
            categoria TEXT,
            pessoa TEXT DEFAULT 'Sozinho',
            reembolsavel INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS metas (
            categoria TEXT PRIMARY KEY,
            valor REAL NOT NULL
        );
        """)


def salvar_classificacao(
    transacao_id,
    categoria,
    pessoa,
    reembolsavel
):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO classificacoes
            (transacao_id, categoria, pessoa, reembolsavel)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(transacao_id)
            DO UPDATE SET
                categoria = excluded.categoria,
                pessoa = excluded.pessoa,
                reembolsavel = excluded.reembolsavel
        """, (
            transacao_id,
            categoria,
            pessoa,
            int(reembolsavel)
        ))


def buscar_classificacoes():
    with conectar() as conn:
        cursor = conn.execute(
            "SELECT * FROM classificacoes"
        )
        return {
            row[0]: {
                "categoria": row[1],
                "pessoa": row[2],
                "reembolsavel": bool(row[3])
            }
            for row in cursor.fetchall()
        }


def salvar_meta(categoria, valor):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO metas (categoria, valor)
            VALUES (?, ?)
            ON CONFLICT(categoria)
            DO UPDATE SET valor = excluded.valor
        """, (categoria, valor))


def buscar_metas():
    with conectar() as conn:
        return dict(
            conn.execute(
                "SELECT categoria, valor FROM metas"
            ).fetchall()
        )
