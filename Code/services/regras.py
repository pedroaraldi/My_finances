import re
import unicodedata
from datetime import date

from services.database import conectar


def normalizar_texto(texto):
    base = unicodedata.normalize("NFKD", str(texto or ""))
    base = "".join(c for c in base if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", base.lower()).strip()


def sugerir_texto(descricao):
    d = re.sub(r"\(parcela[^)]*\)", "", str(descricao or ""), flags=re.I)
    d = normalizar_texto(d)

    if "*" in d:
        antes = d.split("*")[0].strip()
        if len(antes) >= 3:
            return antes

    palavras = re.findall(r"[a-z0-9]+", d)
    return " ".join(palavras[:2])


def inicializar():
    with conectar() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS regras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                texto TEXT NOT NULL,
                categoria TEXT NOT NULL,
                subcategoria TEXT,
                criada TEXT NOT NULL
            )
        """)


def listar():
    with conectar() as conn:
        regras = [
            dict(r)
            for r in conn.execute(
                "SELECT id, texto, categoria, subcategoria "
                "FROM regras ORDER BY id"
            ).fetchall()
        ]

    for r in regras:
        r["alvo"] = normalizar_texto(r["texto"])

    return regras


def _texto_existe(conn, alvo, ignorar_id=None):
    for r in conn.execute("SELECT id, texto FROM regras").fetchall():
        if r["id"] == ignorar_id:
            continue
        if normalizar_texto(r["texto"]) == alvo:
            return True
    return False


def criar(texto, categoria, subcategoria):
    texto = (texto or "").strip()
    alvo = normalizar_texto(texto)

    if not alvo or not categoria:
        return False

    with conectar() as conn:
        if _texto_existe(conn, alvo):
            return False

        conn.execute(
            "INSERT INTO regras (texto, categoria, subcategoria, criada) "
            "VALUES (?, ?, ?, ?)",
            (
                texto,
                categoria,
                subcategoria or None,
                date.today().isoformat()
            )
        )

    return True


def atualizar(regra_id, texto, categoria, subcategoria):
    texto = (texto or "").strip()
    alvo = normalizar_texto(texto)

    if not alvo or not categoria:
        return False

    with conectar() as conn:
        if _texto_existe(conn, alvo, ignorar_id=regra_id):
            return False

        conn.execute(
            "UPDATE regras SET texto = ?, categoria = ?, subcategoria = ? "
            "WHERE id = ?",
            (texto, categoria, subcategoria or None, regra_id)
        )

    return True


def excluir(regra_id):
    with conectar() as conn:
        conn.execute("DELETE FROM regras WHERE id = ?", (regra_id,))


def encontrar(regras, descricao_norm):
    """Id da regra que vale para a descrição (0 se nenhuma).

    Havendo mais de uma, vale a de texto mais longo (mais específica).
    """
    melhor_id = 0
    melhor_chave = (-1, -1)

    for r in regras:
        alvo = r.get("alvo") or normalizar_texto(r["texto"])

        if alvo and alvo in descricao_norm:
            chave = (len(alvo), r["id"])

            if chave > melhor_chave:
                melhor_chave = chave
                melhor_id = r["id"]

    return melhor_id


def neutralizar_ajustes(chaves):
    """Limpa categoria/subcategoria de ajustes manuais que a regra já cobre.

    Pessoa e reembolsável são mantidos.
    """
    chaves = [c for c in set(chaves) if c]

    if not chaves:
        return

    with conectar() as conn:
        conn.executemany(
            "UPDATE classificacoes "
            "SET categoria = 'Pendente', subcategoria = NULL "
            "WHERE transacao_id = ?",
            [(c,) for c in chaves]
        )
