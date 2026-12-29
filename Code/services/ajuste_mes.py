import pandas as pd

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


def rotulo(periodo_txt):
    """'2027-01' vira '01/2027'. Vazio se nao for um periodo valido."""
    texto = str(periodo_txt)

    if len(texto) < 7 or texto == "NaT":
        return ""

    return f"{texto[5:7]}/{texto[:4]}"


def indice(texto):
    """Numero de meses desde o ano 0. Aceita '2027-01' e '01/2027'."""
    texto = str(texto)

    if "/" in texto:
        return int(texto[3:7]) * 12 + int(texto[:2]) - 1

    return int(texto[:4]) * 12 + int(texto[5:7]) - 1


def deslocamento(periodo_auto, novo_rotulo):
    """Quantos meses separam o mes automatico do mes escolhido."""
    return indice(novo_rotulo) - indice(periodo_auto)


def aplicar(periodo, chaves, ajustes):
    """Soma o deslocamento salvo a cada periodo.

    periodo: Series de Period mensal. chaves: lista com a chave de cada
    linha, na mesma ordem. ajustes: dicionario de listar().
    """
    deslocamentos = [int(ajustes.get(chave, 0)) for chave in chaves]

    novos = [
        p + d if (pd.notna(p) and d) else p
        for p, d in zip(periodo, deslocamentos)
    ]

    return pd.Series(novos, index=periodo.index, dtype="period[M]")
