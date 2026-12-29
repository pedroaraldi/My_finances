from services.database import conectar


def inicializar():
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ajuste_mes (
                chave TEXT PRIMARY KEY,
                meses INTEGER NOT NULL
            )
        """)


def listar():
    """{chave: deslocamento em meses} em relação ao mês automático."""
    with conectar() as conn:
        linhas = conn.execute(
            "SELECT chave, meses FROM ajuste_mes"
        ).fetchall()

    return {linha[0]: int(linha[1]) for linha in linhas}


def remover(chave):
    with conectar() as conn:
        conn.execute("DELETE FROM ajuste_mes WHERE chave = ?", (chave,))


def salvar(chave, meses):
    if not meses:
        remover(chave)
        return

    with conectar() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ajuste_mes (chave, meses) "
            "VALUES (?, ?)",
            (chave, int(meses))
        )
