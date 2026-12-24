import pandas as pd


def _linhas_categoria(dados, mostrar_sub, sem_sub):
    linhas = []

    por_cat = (
        dados.groupby("categoria")["valor"]
        .sum()
        .sort_values(key=lambda s: s.abs(), ascending=False)
    )

    for cat, valor in por_cat.items():
        linhas.append(("linha", f"      {cat}", valor))

        if mostrar_sub:
            subs = (
                dados[dados["categoria"] == cat]
                .groupby("subcategoria")["valor"]
                .sum()
                .sort_values(key=lambda s: s.abs(), ascending=False)
            )

            if len(subs) > 1 or subs.index[0] != sem_sub:
                for sub, v in subs.items():
                    linhas.append(("sub", f"            ↳ {sub}", v))

    return linhas


def _linhas_dict(dicionario, sinal):
    ordenado = sorted(
        dicionario.items(),
        key=lambda kv: abs(kv[1]),
        reverse=True
    )
    return [("linha", f"      {k}", sinal * v) for k, v in ordenado]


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
    linhas.append(("titulo", "ENTRADAS", total_entradas))
    linhas += _linhas_categoria(entradas, mostrar_sub, sem_sub)

    saldo = total_entradas

    for banco in sorted(d.loc[credito, "banco"].dropna().unique()):
        cartao = d[credito & (d["banco"] == banco)]
        total = cartao["valor"].sum()
        saldo += total
        linhas.append((
            "titulo",
            f"CARTÃO DE CRÉDITO {str(banco).upper()}",
            total
        ))
        linhas += _linhas_categoria(cartao, mostrar_sub, sem_sub)

    corrente = d[(d["valor"] < 0) & ~credito]
    total_corrente = corrente["valor"].sum()
    saldo += total_corrente
    linhas.append(("titulo", "CONTA CORRENTE (SAÍDAS)", total_corrente))
    linhas += _linhas_categoria(corrente, mostrar_sub, sem_sub)

    linhas.append(("saldo", "SALDO DO MÊS", saldo))

    saldo_projetado = saldo

    if prov_entradas or prov_saidas:
        total_pe = sum(prov_entradas.values())
        total_ps = sum(prov_saidas.values())
        saldo_projetado = saldo + total_pe - total_ps

        linhas.append(("titulo", "PROVISIONADO A RECEBER", total_pe))
        linhas += _linhas_dict(prov_entradas, 1)
        linhas.append(("titulo", "PROVISIONADO A PAGAR", -total_ps))
        linhas += _linhas_dict(prov_saidas, -1)
        linhas.append(("saldo", "SALDO PROJETADO", saldo_projetado))

    tabela = pd.DataFrame(linhas, columns=["Tipo", "Linha", "Valor"])
    return tabela, total_entradas, saldo, saldo_projetado
