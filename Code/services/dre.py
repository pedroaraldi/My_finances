import pandas as pd


def _linhas_categoria(dados, bloco, mostrar_sub, sem_sub):
    linhas = []

    por_cat = (
        dados.groupby("categoria", dropna=False)["valor"]
        .sum()
        .sort_values(key=lambda s: s.abs(), ascending=False)
    )

    for cat, valor in por_cat.items():
        linhas.append(("linha", f"      {cat}", valor, bloco, cat, None))

        if mostrar_sub:
            subs = (
                dados[dados["categoria"] == cat]
                .groupby("subcategoria", dropna=False)["valor"]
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


def _linhas_reembolso(prov_reembolso, bloco):
    if not prov_reembolso:
        return []

    total = sum(prov_reembolso.values())
    linhas = [("linha", "      REEMBOLSO", total, bloco, "REEMBOLSO", None)]
    ordenado = sorted(
        prov_reembolso.items(),
        key=lambda kv: abs(kv[1]),
        reverse=True
    )

    for cat, valor in ordenado:
        linhas.append((
            "sub",
            f"            ↳ {cat}",
            valor,
            bloco,
            "REEMBOLSO",
            cat
        ))

    return linhas


def _eh_parcela(d):
    if "parcela" not in d.columns:
        return pd.Series(False, index=d.index)
    return d["parcela"].fillna("").astype(str).ne("")


def detalhar(df, bloco, categoria=None, subcategoria=None):
    d = df[~df["ignorar"]]
    credito = d["tipo_conta"] == "Crédito"
    parcela = _eh_parcela(d)

    if bloco == "ENTRADAS":
        d = d[(d["valor"] > 0) & ~credito]
    elif bloco == "CORRENTE":
        d = d[(d["valor"] < 0) & ~credito]
    elif bloco == "PARCELAS":
        d = d[credito & parcela]
    elif bloco and bloco.startswith("CARTAO|"):
        banco = bloco.split("|", 1)[1]
        d = d[credito & ~parcela & (d["banco"] == banco)]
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
    sem_sub="(sem subcategoria)",
    prov_reembolso=None
):
    prov_entradas = prov_entradas or {}
    prov_saidas = prov_saidas or {}
    prov_reembolso = prov_reembolso or {}

    d = df[~df["ignorar"]]
    credito = d["tipo_conta"] == "Crédito"
    parcela = _eh_parcela(d)

    linhas = []

    entradas = d[(d["valor"] > 0) & ~credito]
    total_entradas = entradas["valor"].sum()
    linhas.append((
        "titulo", "ENTRADAS", total_entradas, "ENTRADAS", None, None
    ))
    linhas += _linhas_categoria(entradas, "ENTRADAS", mostrar_sub, sem_sub)

    saldo = total_entradas

    avista = d[credito & ~parcela]

    for banco in sorted(avista["banco"].dropna().unique()):
        cartao = avista[avista["banco"] == banco]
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

    parcelas = d[credito & parcela]

    if not parcelas.empty:
        total_parcelas = parcelas["valor"].sum()
        saldo += total_parcelas
        linhas.append((
            "titulo",
            "PARCELAS",
            total_parcelas,
            "PARCELAS",
            None,
            None
        ))
        linhas += _linhas_categoria(
            parcelas, "PARCELAS", mostrar_sub, sem_sub
        )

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

    if prov_entradas or prov_saidas or prov_reembolso:
        total_pe = (
            sum(prov_entradas.values()) + sum(prov_reembolso.values())
        )
        total_ps = sum(prov_saidas.values())
        saldo_projetado = saldo + total_pe - total_ps

        linhas.append((
            "titulo", "PROVISIONADO A RECEBER", total_pe,
            "PROV_ENTRADA", None, None
        ))
        linhas += _linhas_reembolso(prov_reembolso, "PROV_ENTRADA")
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
