import pandas as pd


def _linhas_categoria(dados, bloco, mostrar_sub, sem_sub):
    linhas = []

    por_cat = (
        dados.groupby("categoria")["valor"]
        .sum()
        .sort_values(key=lambda s: s.abs(), ascending=False)
    )

    for cat, valor in por_cat.items():
        linhas.append(("linha", f"      {cat}", valor, bloco, cat, None))

        if mostrar_sub:
            subs = (
                dados[dados["categoria"] == cat]
                .groupby("subcategoria")["valor"]
                .sum()
                .sort_values(key=lambda s: s.abs(), ascending=False)
            )

            if len(subs) > 1 or subs.index[0] != sem_sub:
                for sub, v in subs.items():
                    linhas.append((
                        "sub",
                        f"            ↳ {sub}",
                        v,
                        bloco,
                        cat,
                        sub
                    ))

    return linhas


def _linhas_dict(dicionario, sinal, bloco):
    ordenado = sorted(
        dicionario.items(),
        key=lambda kv: abs(kv[1]),
        reverse=True
    )
    return [
        ("linha", f"      {k}", sinal * v, bloco, k, None)
        for k, v in ordenado
    ]


def detalhar(df, bloco, categoria=None, subcategoria=None):
    d = df[~df["ignorar"]]
    credito = d["tipo_conta"] == "Crédito"

    if bloco == "ENTRADAS":
        d = d[(d["valor"] > 0) & ~credito]
    elif bloco == "CORRENTE":
        d = d[(d["valor"] < 0) & ~credito]
    elif bloco and bloco.startswith("CARTAO|"):
        banco = bloco.split("|", 1)[1]
        d = d[credito & (d["banco"] == banco)]
    else:
        return d.iloc[0:0]

    if categoria:
        d = d[d["categoria"] == categoria]

    if subcategoria:
        d = d[d["subcategoria"] == subcategoria]

    return d


def montar_dre(
    df,
    prov_entradas=None,
    prov_saidas=None,
    mostrar_sub=False,
    sem_sub="(sem subcategoria)"
):
    prov_entradas = prov_entradas or {}
    prov_saidas = prov_saidas or {}

    d = df[~df["ignorar"]]
    credito = d["tipo_conta"] == "Crédito"

    linhas = []

    entradas = d[(d["valor"] > 0) & ~credito]
    total_entradas = entradas["valor"].sum()
    linhas.append((
        "titulo", "ENTRADAS", total_entradas, "ENTRADAS", None, None
    ))
    linhas += _linhas_categoria(entradas, "ENTRADAS", mostrar_sub, sem_sub)

    saldo = total_entradas

    for banco in sorted(d.loc[credito, "banco"].dropna().unique()):
        cartao = d[credito & (d["banco"] == banco)]
        total = cartao["valor"].sum()
        saldo += total
        bloco = f"CARTAO|{banco}"
        linhas.append((
            "titulo",
            f"CARTÃO DE CRÉDITO {str(banco).upper()}",
            total,
            bloco,
            None,
            None
        ))
        linhas += _linhas_categoria(cartao, bloco, mostrar_sub, sem_sub)

    corrente = d[(d["valor"] < 0) & ~credito]
    total_corrente = corrente["valor"].sum()
    saldo += total_corrente
    linhas.append((
        "titulo",
        "CONTA CORRENTE (SAÍDAS)",
        total_corrente,
        "CORRENTE",
        None,
        None
    ))
    linhas += _linhas_categoria(corrente, "CORRENTE", mostrar_sub, sem_sub)

    linhas.append(("saldo", "SALDO DO MÊS", saldo, None, None, None))

    saldo_projetado = saldo

    if prov_entradas or prov_saidas:
        total_pe = sum(prov_entradas.values())
        total_ps = sum(prov_saidas.values())
        saldo_projetado = saldo + total_pe - total_ps

        linhas.append((
            "titulo", "PROVISIONADO A RECEBER", total_pe,
            "PROV_ENTRADA", None, None
        ))
        linhas += _linhas_dict(prov_entradas, 1, "PROV_ENTRADA")
        linhas.append((
            "titulo", "PROVISIONADO A PAGAR", -total_ps,
            "PROV_SAIDA", None, None
        ))
        linhas += _linhas_dict(prov_saidas, -1, "PROV_SAIDA")
        linhas.append((
            "saldo", "SALDO PROJETADO", saldo_projetado, None, None, None
        ))

    tabela = pd.DataFrame(
        linhas,
        columns=[
            "Tipo", "Linha", "Valor", "Bloco", "Categoria", "Subcategoria"
        ]
    )
    return tabela, total_entradas, saldo, saldo_projetado
