import sqlite3
from datetime import date

DB = "financas.db"


def conectar():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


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

        CREATE TABLE IF NOT EXISTS categorias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            pai_id INTEGER NOT NULL DEFAULT 0,
            origem TEXT NOT NULL DEFAULT 'manual',
            UNIQUE (nome, pai_id)
        );

        CREATE TABLE IF NOT EXISTS categorias_excluidas (
            nome TEXT PRIMARY KEY
        );

        CREATE TABLE IF NOT EXISTS traducoes (
            original TEXT PRIMARY KEY,
            traducao TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cartoes_config (
            account_id TEXT PRIMARY KEY,
            banco TEXT,
            cartao TEXT,
            dia_fechamento INTEGER,
            dia_vencimento INTEGER
        );

        CREATE TABLE IF NOT EXISTS provisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            descricao TEXT NOT NULL,
            tipo TEXT NOT NULL,
            valor REAL NOT NULL,
            categoria TEXT,
            subcategoria TEXT,
            recorrencia TEXT NOT NULL,
            dia INTEGER,
            data TEXT,
            inicio TEXT NOT NULL,
            origem_transacao_id TEXT UNIQUE
        );

        CREATE TABLE IF NOT EXISTS investimentos_manuais (
            investimento_id TEXT PRIMARY KEY,
            valor_liquido REAL NOT NULL,
            atualizado TEXT NOT NULL
        );
        """)

        colunas = [
            r["name"]
            for r in conn.execute("PRAGMA table_info(classificacoes)")
        ]
        if "subcategoria" not in colunas:
            conn.execute(
                "ALTER TABLE classificacoes ADD COLUMN subcategoria TEXT"
            )

        if "reembolso_pct" not in colunas:
            conn.execute(
                "ALTER TABLE classificacoes ADD COLUMN reembolso_pct REAL"
            )
            # Itens já marcados mantêm 100% (valor atual); os demais
            # começam no padrão de 50%.
            conn.execute(
                "UPDATE classificacoes SET reembolso_pct = "
                "CASE WHEN reembolsavel = 1 THEN 100 ELSE 50 END"
            )


# ---------- classificações ----------

def salvar_classificacao(
    transacao_id,
    categoria,
    subcategoria,
    pessoa,
    reembolsavel,
    reembolso_pct=50.0
):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO classificacoes
            (transacao_id, categoria, subcategoria, pessoa,
             reembolsavel, reembolso_pct)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(transacao_id)
            DO UPDATE SET
                categoria = excluded.categoria,
                subcategoria = excluded.subcategoria,
                pessoa = excluded.pessoa,
                reembolsavel = excluded.reembolsavel,
                reembolso_pct = excluded.reembolso_pct
        """, (
            transacao_id,
            categoria,
            subcategoria,
            pessoa,
            int(reembolsavel),
            float(reembolso_pct)
        ))


def remover_classificacao(transacao_id):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM classificacoes WHERE transacao_id = ?",
            (transacao_id,)
        )


def buscar_classificacoes():
    with conectar() as conn:
        cursor = conn.execute(
            "SELECT transacao_id, categoria, subcategoria, "
            "pessoa, reembolsavel, reembolso_pct FROM classificacoes"
        )
        return {
            row["transacao_id"]: {
                "categoria": row["categoria"],
                "subcategoria": row["subcategoria"],
                "pessoa": row["pessoa"],
                "reembolsavel": bool(row["reembolsavel"]),
                "reembolso_pct": row["reembolso_pct"]
            }
            for row in cursor.fetchall()
        }


# ---------- cartões de crédito ----------

def buscar_cartoes_config():
    with conectar() as conn:
        return {
            r["account_id"]: {
                "banco": r["banco"],
                "cartao": r["cartao"],
                "dia_fechamento": r["dia_fechamento"],
                "dia_vencimento": r["dia_vencimento"]
            }
            for r in conn.execute(
                "SELECT account_id, banco, cartao, "
                "dia_fechamento, dia_vencimento FROM cartoes_config"
            ).fetchall()
        }


def salvar_cartao_config(
    account_id,
    banco,
    cartao,
    dia_fechamento,
    dia_vencimento
):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO cartoes_config
            (account_id, banco, cartao, dia_fechamento, dia_vencimento)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account_id)
            DO UPDATE SET
                banco = excluded.banco,
                cartao = excluded.cartao,
                dia_fechamento = excluded.dia_fechamento,
                dia_vencimento = excluded.dia_vencimento
        """, (
            account_id,
            banco,
            cartao,
            int(dia_fechamento),
            int(dia_vencimento)
        ))


def excluir_cartao_config(account_id):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM cartoes_config WHERE account_id = ?",
            (account_id,)
        )


# ---------- metas ----------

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
        return {
            r["categoria"]: r["valor"]
            for r in conn.execute(
                "SELECT categoria, valor FROM metas"
            ).fetchall()
        }


def excluir_meta(categoria):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM metas WHERE categoria = ?",
            (categoria,)
        )


# ---------- categorias e subcategorias ----------

def garantir_categorias(nomes, origem="manual"):
    with conectar() as conn:
        excluidas = {
            r["nome"]
            for r in conn.execute("SELECT nome FROM categorias_excluidas")
        }

        for nome in nomes:
            if nome is None:
                continue
            nome = str(nome).strip()
            if not nome or nome == "Pendente" or nome in excluidas:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO categorias "
                "(nome, pai_id, origem) VALUES (?, 0, ?)",
                (nome, origem)
            )


def limpar_categorias_pluggy(validos):
    validos = set(validos)
    with conectar() as conn:
        raizes = conn.execute(
            "SELECT id, nome FROM categorias "
            "WHERE pai_id = 0 AND origem = 'pluggy'"
        ).fetchall()

        for r in raizes:
            if r["nome"] in validos:
                continue

            tem_filhos = conn.execute(
                "SELECT 1 FROM categorias WHERE pai_id = ? LIMIT 1",
                (r["id"],)
            ).fetchone()

            if not tem_filhos:
                conn.execute(
                    "DELETE FROM categorias WHERE id = ?",
                    (r["id"],)
                )


def criar_categoria(nome, pai_id=0):
    nome = (nome or "").strip()
    if not nome:
        return False
    try:
        with conectar() as conn:
            conn.execute(
                "INSERT INTO categorias (nome, pai_id, origem) "
                "VALUES (?, ?, 'manual')",
                (nome, pai_id)
            )
            if pai_id == 0:
                conn.execute(
                    "DELETE FROM categorias_excluidas WHERE nome = ?",
                    (nome,)
                )
        return True
    except sqlite3.IntegrityError:
        return False


def excluir_categoria(categoria_id):
    """Exclui uma categoria (com as subcategorias) ou uma subcategoria.

    Categoria: fica registrada como excluída, para não voltar quando vier
    da Pluggy; os ajustes manuais dela voltam para a categoria original
    da Pluggy e as metas dela são removidas. Subcategoria: os
    lançamentos ajustados ficam sem subcategoria.
    """
    with conectar() as conn:
        linha = conn.execute(
            "SELECT nome, pai_id FROM categorias WHERE id = ?",
            (categoria_id,)
        ).fetchone()

        if not linha:
            return

        if linha["pai_id"] == 0:
            nome = linha["nome"]

            conn.execute(
                "INSERT OR IGNORE INTO categorias_excluidas (nome) "
                "VALUES (?)",
                (nome,)
            )
            conn.execute(
                "DELETE FROM categorias WHERE pai_id = ?",
                (categoria_id,)
            )
            conn.execute(
                "DELETE FROM categorias WHERE id = ?",
                (categoria_id,)
            )
            conn.execute(
                "UPDATE classificacoes "
                "SET categoria = 'Pendente', subcategoria = NULL "
                "WHERE categoria = ?",
                (nome,)
            )
            conn.execute(
                "DELETE FROM metas WHERE categoria = ?",
                (nome,)
            )
        else:
            pai = conn.execute(
                "SELECT nome FROM categorias WHERE id = ?",
                (linha["pai_id"],)
            ).fetchone()

            conn.execute(
                "DELETE FROM categorias WHERE id = ?",
                (categoria_id,)
            )

            if pai:
                conn.execute(
                    "UPDATE classificacoes SET subcategoria = NULL "
                    "WHERE categoria = ? AND subcategoria = ?",
                    (pai["nome"], linha["nome"])
                )


def listar_categorias():
    with conectar() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT id, nome, pai_id, origem "
                "FROM categorias ORDER BY nome"
            ).fetchall()
        ]


def mapa_categorias():
    mapa = {}
    todas = listar_categorias()
    for c in todas:
        if c["pai_id"] == 0:
            mapa[c["nome"]] = [
                s["nome"] for s in todas if s["pai_id"] == c["id"]
            ]
    return mapa


# ---------- traduções de categorias ----------

def buscar_traducoes():
    with conectar() as conn:
        return {
            r["original"]: r["traducao"]
            for r in conn.execute(
                "SELECT original, traducao FROM traducoes"
            ).fetchall()
        }


def salvar_traducao(original, traducao):
    with conectar() as conn:
        if not traducao:
            conn.execute(
                "DELETE FROM traducoes WHERE original = ?",
                (original,)
            )
            return

        conn.execute("""
            INSERT INTO traducoes (original, traducao)
            VALUES (?, ?)
            ON CONFLICT(original)
            DO UPDATE SET traducao = excluded.traducao
        """, (original, traducao))


# ---------- provisões ----------

def criar_provisao(
    descricao,
    tipo,
    valor,
    categoria,
    subcategoria,
    recorrencia,
    dia=None,
    data=None
):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO provisoes
            (descricao, tipo, valor, categoria, subcategoria,
             recorrencia, dia, data, inicio)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            descricao,
            tipo,
            valor,
            categoria,
            subcategoria,
            recorrencia,
            dia,
            data.isoformat() if data else None,
            date.today().isoformat()
        ))


def atualizar_provisao(
    provisao_id,
    descricao,
    tipo,
    valor,
    categoria,
    subcategoria,
    recorrencia,
    dia=None,
    data=None
):
    with conectar() as conn:
        conn.execute("""
            UPDATE provisoes SET
                descricao = ?, tipo = ?, valor = ?, categoria = ?,
                subcategoria = ?, recorrencia = ?, dia = ?, data = ?
            WHERE id = ?
        """, (
            descricao,
            tipo,
            valor,
            categoria,
            subcategoria,
            recorrencia,
            dia,
            data.isoformat() if data else None,
            provisao_id
        ))


def listar_provisoes():
    with conectar() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM provisoes ORDER BY id"
            ).fetchall()
        ]


def excluir_provisao(provisao_id):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM provisoes WHERE id = ?",
            (provisao_id,)
        )


def buscar_reembolso(transacao_id):
    with conectar() as conn:
        r = conn.execute(
            "SELECT valor, data FROM provisoes "
            "WHERE origem_transacao_id = ?",
            (transacao_id,)
        ).fetchone()
        return dict(r) if r else None


def sincronizar_reembolso(
    transacao_id,
    reembolsavel,
    descricao=None,
    valor=0.0,
    categoria=None,
    subcategoria=None,
    data_prevista=None
):
    with conectar() as conn:
        if not reembolsavel:
            conn.execute(
                "DELETE FROM provisoes WHERE origem_transacao_id = ?",
                (transacao_id,)
            )
            return

        conn.execute("""
            INSERT INTO provisoes
            (descricao, tipo, valor, categoria, subcategoria,
             recorrencia, data, inicio, origem_transacao_id)
            VALUES (?, 'Entrada', ?, ?, ?, 'Única', ?, ?, ?)
            ON CONFLICT(origem_transacao_id)
            DO UPDATE SET
                descricao = excluded.descricao,
                valor = excluded.valor,
                categoria = excluded.categoria,
                subcategoria = excluded.subcategoria,
                data = excluded.data
        """, (
            f"Reembolso: {descricao}",
            valor,
            categoria,
            subcategoria,
            data_prevista.isoformat(),
            date.today().isoformat(),
            transacao_id
        ))


# ---------- investimentos: saldo líquido digitado ----------

def buscar_investimentos_manuais():
    with conectar() as conn:
        return {
            r["investimento_id"]: {
                "valor_liquido": r["valor_liquido"],
                "atualizado": r["atualizado"]
            }
            for r in conn.execute(
                "SELECT investimento_id, valor_liquido, atualizado "
                "FROM investimentos_manuais"
            ).fetchall()
        }


def salvar_investimento_manual(investimento_id, valor_liquido):
    with conectar() as conn:
        conn.execute("""
            INSERT INTO investimentos_manuais
            (investimento_id, valor_liquido, atualizado)
            VALUES (?, ?, ?)
            ON CONFLICT(investimento_id)
            DO UPDATE SET
                valor_liquido = excluded.valor_liquido,
                atualizado = excluded.atualizado
        """, (
            investimento_id,
            float(valor_liquido),
            date.today().isoformat()
        ))


def remover_investimento_manual(investimento_id):
    with conectar() as conn:
        conn.execute(
            "DELETE FROM investimentos_manuais "
            "WHERE investimento_id = ?",
            (investimento_id,)
        )
