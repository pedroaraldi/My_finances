import calendar
import re
from datetime import date

import pandas as pd

PADRAO_PARCELA = re.compile(
    r"parc(?:ela)?\.?\s*(\d{1,2})\s*(?:/|de)\s*(\d{1,2})",
    re.IGNORECASE
)


def _inteiro(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else int(v)


def extrair_parcela(descricao, numero=None, total=None):
    n = _inteiro(numero)
    t = _inteiro(total)

    if n and t and t > 1 and 1 <= n <= t:
        return n, t

    m = PADRAO_PARCELA.search(descricao or "")

    if m:
        n, t = int(m.group(1)), int(m.group(2))
        if t > 1 and 1 <= n <= t:
            return n, t

    return None, None


def normalizar(descricao):
    texto = PADRAO_PARCELA.sub("", descricao or "").lower()
    texto = re.sub(r"[^a-z0-9à-ÿ ]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def somar_meses(d, k):
    m = d.month - 1 + k
    ano = d.year + m // 12
    mes = m % 12 + 1
    dia = min(d.day, calendar.monthrange(ano, mes)[1])
    return date(ano, mes, dia)


def marcar_parcelas(df):
    df = df.copy()

    for coluna in ("parcela_num", "parcela_total"):
        if coluna not in df.columns:
            df[coluna] = None

    ns, ts = [], []

    for desc, n, t, conta in zip(
        df["descricao"],
        df["parcela_num"],
        df["parcela_total"],
        df["tipo_conta"]
    ):
        if conta != "Crédito":
            ns.append(None)
            ts.append(None)
            continue

        a, b = extrair_parcela(desc, n, t)
        ns.append(a)
        ts.append(b)

    df["parcela_n"] = pd.to_numeric(
        pd.Series(ns, index=df.index), errors="coerce"
    )
    df["parcela_t"] = pd.to_numeric(
        pd.Series(ts, index=df.index), errors="coerce"
    )
    df["parcela"] = [
        f"{int(a)}/{int(b)}" if pd.notna(a) else ""
        for a, b in zip(df["parcela_n"], df["parcela_t"])
    ]
    df["projetada"] = False
    df["origem_id"] = df["id"]

    return df


def projetar(df):
    cartao = df[
        (df["tipo_conta"] == "Crédito")
        & (df["valor"] < 0)
        & df["parcela_n"].notna()
        & df["data"].notna()
    ].copy()

    if cartao.empty:
        return df.iloc[0:0]

    cartao["chave"] = [
        f"{a}|{normalizar(d)}|{int(t)}|{int(abs(v))}"
        for a, d, t, v in zip(
            cartao["account_id"],
            cartao["descricao"],
            cartao["parcela_t"],
            cartao["valor"]
        )
    ]

    novas = []

    for chave, grupo in cartao.groupby("chave"):
        grupo = grupo.sort_values("parcela_n")
        ultima = grupo.iloc[-1]
        n_ultima = int(ultima["parcela_n"])
        total = int(ultima["parcela_t"])
        existentes = set(grupo["parcela_n"].astype(int))
        base_desc = PADRAO_PARCELA.sub(
            "", str(ultima["descricao"])
        ).strip(" -")

        for n in range(n_ultima + 1, total + 1):
            if n in existentes:
                continue

            nova = ultima.copy()
            nova["data"] = somar_meses(ultima["data"], n - n_ultima)
            nova["parcela_n"] = n
            nova["parcela"] = f"{n}/{total}"
            nova["id"] = f"proj|{chave}|{n}"
            nova["origem_id"] = ultima["id"]
            nova["status"] = "PROJETADA"
            nova["projetada"] = True
            nova["descricao"] = f"{base_desc} (parcela {n}/{total})"
            novas.append(nova.drop(labels=["chave"]))

    if not novas:
        return df.iloc[0:0]

    return pd.DataFrame(novas)
