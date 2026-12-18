import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import date, timedelta

from services.pluggy import carregar_transacoes
from services import database as db
from services.provisoes import ocorrencias_mes, proximas

st.set_page_config(
    page_title="Minhas Finanças",
    page_icon="💰",
    layout="wide"
)

SEM_CAT = "Sem categoria"
SEM_SUB = "(sem subcategoria)"


def moeda(valor):
    return (
        f"R$ {valor:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


db.inicializar()

st.sidebar.title("💰 Minhas Finanças")

pagina = st.sidebar.radio(
    "Navegação",
    [
        "🏠 Início",
        "💳 Gastos",
        "🏷️ Ajuste",
        "🗂️ Categorias",
        "🧾 Provisões",
        "🎯 Metas",
        "📈 Investimentos",
        "📅 Agenda"
    ]
)

if st.sidebar.button("🔄 Atualizar dados"):
    carregar_transacoes.clear()
    st.rerun()

try:
    with st.spinner("Consultando Pluggy..."):
        df = carregar_transacoes()
except Exception as erro:
    st.error("Não foi possível consultar a Pluggy.")
    st.code(str(erro))
    st.stop()

if df.empty:
    st.warning("Nenhuma transação encontrada.")
    st.stop()

if "categoria_pluggy" not in df.columns:
    df["categoria_pluggy"] = None

df["categoria_pluggy"] = (
    df["categoria_pluggy"]
    .fillna(SEM_CAT)
    .replace("", SEM_CAT)
)

classificacoes = db.buscar_classificacoes()

db.garantir_categorias(df["categoria_pluggy"].unique(), "pluggy")
db.garantir_categorias(
    [c["categoria"] for c in classificacoes.values()],
    "manual"
)


def categoria_final(transacao_id, categoria_pluggy):
    c = classificacoes.get(transacao_id)
    if c and c["categoria"] and c["categoria"] != "Pendente":
        return c["categoria"]
    return categoria_pluggy


df["categoria"] = [
    categoria_final(i, p)
    for i, p in zip(df["id"], df["categoria_pluggy"])
]

df["subcategoria"] = df["id"].map(
    lambda x: (classificacoes.get(x) or {}).get("subcategoria") or SEM_SUB
)

df["pessoa"] = df["id"].map(
    lambda x: (classificacoes.get(x) or {}).get("pessoa") or "Sozinho"
)

df["reembolsavel"] = df["id"].map(
    lambda x: (classificacoes.get(x) or {}).get("reembolsavel", False)
)

st.sidebar.divider()

banco = st.sidebar.selectbox(
    "Banco",
    ["Todos", "Nubank", "Inter"]
)

if banco != "Todos":
    df = df[df["banco"] == banco]

hoje = date.today()

mes = st.sidebar.selectbox(
    "Mês",
    list(range(1, 13)),
    index=hoje.month - 1
)

ano = st.sidebar.number_input(
    "Ano",
    min_value=2020,
    max_value=2100,
    value=hoje.year
)

df_mes = df[
    df["data"].apply(
        lambda x: (
            pd.notna(x)
            and x.month == mes
            and x.year == ano
        )
    )
].copy()

saidas = df_mes[df_mes["valor"] < 0].copy()
entradas = df_mes[df_mes["valor"] > 0].copy()

total_saidas = -saidas["valor"].sum()
total_entradas = entradas["valor"].sum()

# Provisões do mês selecionado que ainda não chegaram na data.
# Quando o dia chega, a provisão sai daqui e passa a valer
# a transação real que vem da Pluggy.
provisoes = db.listar_provisoes()
a_realizar = [
    o for o in ocorrencias_mes(provisoes, int(ano), int(mes))
    if o["data"] > hoje
]
prov_entradas = sum(
    o["valor"] for o in a_realizar if o["tipo"] == "Entrada"
)
prov_saidas = sum(
    o["valor"] for o in a_realizar if o["tipo"] == "Saída"
)

mapa = db.mapa_categorias()
cats = sorted(mapa.keys())


def indice(lista, valor):
    return lista.index(valor) if valor in lista else 0


if pagina == "🏠 Início":

    st.title("🏠 Visão do mês")
    st.caption(f"{int(mes):02d}/{int(ano)} · análise por categoria")

    c1, c2, c3 = st.columns(3)
    c1.metric("Entradas", moeda(total_entradas))
    c2.metric("Saídas", moeda(total_saidas))
    c3.metric(
        "Diferença",
        moeda(total_entradas - total_saidas)
    )

    c4, c5, c6, c7 = st.columns(4)
    c4.metric("A receber (provisionado)", moeda(prov_entradas))
    c5.metric("A pagar (provisionado)", moeda(prov_saidas))
    c6.metric(
        "Saldo projetado do mês",
        moeda(
            total_entradas - total_saidas
            + prov_entradas - prov_saidas
        )
    )
    c7.metric(
        "Sem categoria",
        len(saidas[saidas["categoria"] == SEM_CAT])
    )

    st.divider()

    real = (
        saidas.assign(v=saidas["valor"].abs())
        .groupby("categoria")["v"]
        .sum()
    )

    prov_cat = {}
    for o in a_realizar:
        if o["tipo"] == "Saída":
            k = o["categoria"] or SEM_CAT
            prov_cat[k] = prov_cat.get(k, 0) + o["valor"]

    tabela = pd.DataFrame({
        "Realizado": real,
        "Provisionado": pd.Series(prov_cat, dtype=float)
    }).fillna(0)

    if tabela.empty:
        st.info("Sem saídas neste mês.")
    else:
        tabela["Total previsto"] = tabela.sum(axis=1)
        tabela = (
            tabela.sort_values("Total previsto", ascending=False)
            .rename_axis("Categoria")
            .reset_index()
        )

        st.subheader("Saídas por categoria")

        st.plotly_chart(
            px.bar(
                tabela,
                x="Categoria",
                y=["Realizado", "Provisionado"],
                barmode="stack",
                labels={"value": "Valor (R$)", "variable": ""}
            ),
            use_container_width=True
        )

        total_real = tabela["Realizado"].sum()
        tabela["% do realizado"] = (
            tabela["Realizado"] / total_real * 100
            if total_real > 0 else 0
        ).round(1)

        exibir = tabela.copy()
        for col in ["Realizado", "Provisionado", "Total previsto"]:
            exibir[col] = exibir[col].map(moeda)

        st.dataframe(
            exibir,
            hide_index=True,
            use_container_width=True
        )

        if not saidas.empty:
            st.subheader("Categorias e subcategorias")
            st.plotly_chart(
                px.treemap(
                    saidas.assign(v=saidas["valor"].abs()),
                    path=["categoria", "subcategoria"],
                    values="v"
                ),
                use_container_width=True
            )

    if a_realizar:
        st.subheader("Provisões ainda por vir neste mês")
        st.dataframe(
            pd.DataFrame(a_realizar)[
                ["data", "descricao", "tipo", "valor", "categoria"]
            ],
            hide_index=True,
            use_container_width=True
        )

    st.subheader("Últimas movimentações")

    st.dataframe(
        df_mes.sort_values(
            "data",
            ascending=False
        )[
            [
                "data",
                "descricao",
                "valor",
                "banco",
                "categoria",
                "subcategoria"
            ]
        ],
        hide_index=True,
        use_container_width=True
    )


elif pagina == "💳 Gastos":

    st.title("💳 Movimentações")

    g1, g2 = st.columns(2)

    categoria = g1.selectbox(
        "Categoria",
        ["Todas"] + cats
    )

    subs_filtro = (
        ["Todas"] + mapa.get(categoria, []) + [SEM_SUB]
        if categoria != "Todas" else ["Todas"]
    )
    subcategoria = g2.selectbox("Subcategoria", subs_filtro)

    dados = df_mes.copy()

    if categoria != "Todas":
        dados = dados[dados["categoria"] == categoria]

    if subcategoria != "Todas":
        dados = dados[dados["subcategoria"] == subcategoria]

    st.dataframe(
        dados[
            [
                "data",
                "descricao",
                "valor",
                "banco",
                "categoria",
                "subcategoria",
                "pessoa",
                "reembolsavel"
            ]
        ].sort_values("data", ascending=False),
        hide_index=True,
        use_container_width=True
    )

    st.subheader("Análise por pessoa")

    pessoas = (
        dados[dados["valor"] < 0]
        .groupby("pessoa")["valor"]
        .sum()
        .abs()
        .reset_index()
    )

    if not pessoas.empty:
        st.plotly_chart(
            px.bar(
                pessoas,
                x="pessoa",
                y="valor"
            ),
            use_container_width=True
        )


elif pagina == "🏷️ Ajuste":

    st.title("🏷️ Ajuste de transações")
    st.caption(
        "Troque a categoria que veio da Pluggy, defina a "
        "subcategoria e marque o que é reembolsável."
    )

    f1, f2, f3 = st.columns(3)
    busca = f1.text_input("Buscar na descrição")
    filtro_cat = f2.selectbox("Categoria atual", ["Todas"] + cats)
    so_saidas = f3.checkbox("Só saídas", value=True)

    base = df_mes.copy()

    if so_saidas:
        base = base[base["valor"] < 0]

    if busca:
        base = base[
            base["descricao"]
            .fillna("")
            .str.contains(busca, case=False, regex=False)
        ]

    if filtro_cat != "Todas":
        base = base[base["categoria"] == filtro_cat]

    base = base.sort_values("data", ascending=False)

    if base.empty:
        st.info("Nenhuma transação com esses filtros.")
    else:
        opcoes = {
            str(r["id"]): (
                f'{r["data"]} | {r["descricao"]} | '
                f'{moeda(abs(r["valor"]))} | {r["categoria"]}'
            )
            for _, r in base.iterrows()
        }

        escolhido = st.selectbox(
            "Transação",
            list(opcoes.keys()),
            format_func=lambda x: opcoes[x]
        )

        linha = base[base["id"].astype(str) == escolhido].iloc[0]

        k1, k2 = st.columns(2)

        cat = k1.selectbox(
            "Categoria",
            cats,
            index=indice(cats, linha["categoria"]),
            key=f"cat_{escolhido}"
        )

        subs = [SEM_SUB] + mapa.get(cat, [])

        sub = k2.selectbox(
            "Subcategoria",
            subs,
            index=indice(subs, linha["subcategoria"]),
            key=f"sub_{escolhido}_{cat}"
        )

        pessoa = st.text_input(
            "Com quem?",
            value=linha["pessoa"],
            key=f"pes_{escolhido}"
        )

        eh_saida = linha["valor"] < 0
        reemb = False
        valor_reemb = 0.0
        data_reemb = hoje

        if eh_saida:
            reemb = st.checkbox(
                "Reembolsável",
                value=bool(linha["reembolsavel"]),
                key=f"re_{escolhido}"
            )

        if reemb:
            existente = db.buscar_reembolso(escolhido)

            valor_padrao = (
                existente["valor"]
                if existente else abs(float(linha["valor"]))
            )
            data_padrao = (
                date.fromisoformat(existente["data"])
                if existente else hoje + timedelta(days=30)
            )

            r1, r2 = st.columns(2)

            valor_reemb = r1.number_input(
                "Valor a receber (R$)",
                min_value=0.0,
                value=float(valor_padrao),
                step=10.0,
                key=f"vr_{escolhido}"
            )
            data_reemb = r2.date_input(
                "Previsão de recebimento",
                value=data_padrao,
                key=f"dr_{escolhido}"
            )

            st.caption(
                "Ao salvar, isso vira uma provisão de entrada "
                "na página Provisões."
            )

        b1, b2 = st.columns(2)

        if b1.button("💾 Salvar", type="primary"):
            sub_valor = None if sub == SEM_SUB else sub

            db.salvar_classificacao(
                escolhido,
                cat,
                sub_valor,
                pessoa or "Sozinho",
                reemb
            )
            db.sincronizar_reembolso(
                escolhido,
                reemb,
                linha["descricao"],
                valor_reemb,
                cat,
                sub_valor,
                data_reemb
            )

            st.success("Salvo!")
            st.rerun()

        if b2.button("↩️ Voltar à categoria da Pluggy"):
            db.remover_classificacao(escolhido)
            db.sincronizar_reembolso(escolhido, False)
            st.rerun()


elif pagina == "🗂️ Categorias":

    st.title("🗂️ Categorias e subcategorias")

    n1, n2 = st.columns(2)

    with n1:
        st.subheader("Nova categoria")
        nome_cat = st.text_input("Nome da categoria", key="nova_cat")

        if st.button("Criar categoria"):
            if db.criar_categoria(nome_cat):
                st.rerun()
            else:
                st.warning("Nome vazio ou categoria já existe.")

    with n2:
        st.subheader("Nova subcategoria")
        pais = {
            c["id"]: c["nome"]
            for c in db.listar_categorias()
            if c["pai_id"] == 0
        }
        pai = st.selectbox(
            "Categoria",
            list(pais.keys()),
            format_func=lambda x: pais[x]
        ) if pais else None
        nome_sub = st.text_input("Nome da subcategoria", key="nova_sub")

        if st.button("Criar subcategoria") and pai is not None:
            if db.criar_categoria(nome_sub, pai):
                st.rerun()
            else:
                st.warning("Nome vazio ou subcategoria já existe.")

    st.divider()

    todas = db.listar_categorias()

    for raiz in [c for c in todas if c["pai_id"] == 0]:
        filhos = [c for c in todas if c["pai_id"] == raiz["id"]]
        origem = "Pluggy" if raiz["origem"] == "pluggy" else "Manual"

        with st.expander(
            f'{raiz["nome"]} · {origem} · {len(filhos)} sub'
        ):
            for filho in filhos:
                a, b = st.columns([5, 1])
                a.write(f'↳ {filho["nome"]}')
                if b.button("🗑️", key=f'del_{filho["id"]}'):
                    db.excluir_categoria(filho["id"])
                    st.rerun()

            if raiz["origem"] == "manual":
                if st.button(
                    "Excluir categoria (e subcategorias)",
                    key=f'del_{raiz["id"]}'
                ):
                    db.excluir_categoria(raiz["id"])
                    st.rerun()


elif pagina == "🧾 Provisões":

    st.title("🧾 Provisões")
    st.caption(
        "Gastos e entradas previstos. Quando a data chega, a "
        "provisão sai daqui e vale a transação real."
    )

    st.subheader("Nova provisão")

    p1, p2, p3 = st.columns([3, 1, 1])
    descricao = p1.text_input("Descrição", key="prov_desc")
    tipo = p2.radio("Tipo", ["Saída", "Entrada"], key="prov_tipo")
    valor_prov = p3.number_input(
        "Valor (R$)",
        min_value=0.0,
        step=50.0,
        key="prov_valor"
    )

    q1, q2 = st.columns(2)
    cat_prov = q1.selectbox("Categoria", cats, key="prov_cat")
    sub_opcoes = [SEM_SUB] + mapa.get(cat_prov, [])
    sub_prov = q2.selectbox(
        "Subcategoria",
        sub_opcoes,
        key=f"prov_sub_{cat_prov}"
    )

    s1, s2 = st.columns(2)
    recorrencia = s1.radio(
        "Recorrência",
        ["Mensal", "Única"],
        horizontal=True,
        key="prov_rec"
    )

    dia_prov = None
    data_prov = None

    if recorrencia == "Mensal":
        dia_prov = s2.number_input(
            "Dia do mês",
            min_value=1,
            max_value=31,
            value=1,
            key="prov_dia"
        )
    else:
        data_prov = s2.date_input(
            "Data",
            value=hoje,
            key="prov_data"
        )

    if st.button("➕ Adicionar provisão", type="primary"):
        if not descricao.strip() or valor_prov <= 0:
            st.warning("Informe descrição e valor maior que zero.")
        else:
            db.criar_provisao(
                descricao.strip(),
                tipo,
                valor_prov,
                cat_prov,
                None if sub_prov == SEM_SUB else sub_prov,
                recorrencia,
                int(dia_prov) if dia_prov else None,
                data_prov
            )
            st.success("Provisão adicionada!")
            st.rerun()

    st.divider()
    st.subheader("Provisões cadastradas")

    if not provisoes:
        st.info("Nenhuma provisão cadastrada.")
    else:
        tabela_prov = pd.DataFrame(provisoes)
        tabela_prov["quando"] = tabela_prov.apply(
            lambda r: (
                f'todo dia {int(r["dia"])}'
                if r["recorrencia"] == "Mensal"
                else r["data"]
            ),
            axis=1
        )
        tabela_prov["origem"] = tabela_prov[
            "origem_transacao_id"
        ].apply(lambda x: "Reembolso" if x else "Manual")

        st.dataframe(
            tabela_prov[
                [
                    "id",
                    "descricao",
                    "tipo",
                    "valor",
                    "quando",
                    "categoria",
                    "subcategoria",
                    "origem"
                ]
            ],
            hide_index=True,
            use_container_width=True
        )

        nomes = {
            p["id"]: f'{p["id"]} · {p["descricao"]}'
            for p in provisoes
        }
        d1, d2 = st.columns([3, 1])
        excluir = d1.selectbox(
            "Excluir provisão",
            list(nomes.keys()),
            format_func=lambda x: nomes[x]
        )
        d2.write("")
        d2.write("")
        if d2.button("🗑️ Excluir"):
            db.excluir_provisao(excluir)
            st.rerun()

    st.divider()
    st.subheader("Próximos 3 meses")

    futuras = proximas(provisoes, hoje, 3)

    if not futuras:
        st.info("Nada provisionado para os próximos meses.")
    else:
        linhas = []
        acumulado = 0.0
        for o in futuras:
            sinal = 1 if o["tipo"] == "Entrada" else -1
            acumulado += sinal * o["valor"]
            linhas.append({
                "data": o["data"],
                "descricao": o["descricao"],
                "tipo": o["tipo"],
                "valor": sinal * o["valor"],
                "acumulado": acumulado
            })

        st.dataframe(
            pd.DataFrame(linhas),
            hide_index=True,
            use_container_width=True
        )


elif pagina == "🎯 Metas":

    st.title("🎯 Metas mensais")

    metas = db.buscar_metas()

    with st.form("nova_meta"):
        categoria = st.selectbox("Categoria", cats)

        valor = st.number_input(
            "Meta mensal (R$)",
            min_value=0.0,
            step=50.0
        )

        if st.form_submit_button("Salvar meta"):
            db.salvar_meta(categoria, valor)
            st.success("Meta salva!")
            st.rerun()

    st.divider()

    for categoria, limite in metas.items():

        gasto = abs(
            saidas[
                saidas["categoria"] == categoria
            ]["valor"].sum()
        )

        percentual = (
            gasto / limite
            if limite > 0
            else 0
        )

        st.write(f"**{categoria}**")

        st.progress(
            min(percentual, 1.0)
        )

        st.caption(
            f"{moeda(gasto)} de {moeda(limite)} "
            f"| Restante: {moeda(limite - gasto)}"
        )


elif pagina == "📈 Investimentos":

    st.title("📈 Investimentos")

    st.info(
        "Próxima etapa: posições de renda fixa "
        "do Inter, cadastro de BTC e ETH, "
        "cotações e evolução patrimonial."
    )


elif pagina == "📅 Agenda":

    st.title("📅 Agenda financeira")

    st.info(
        "Próxima etapa: vencimentos de renda fixa, "
        "reembolsos e valores a receber."
    )
