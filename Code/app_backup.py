import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import date

from services.pluggy import carregar_transacoes
from services.database import (
    inicializar,
    salvar_classificacao,
    buscar_classificacoes,
    salvar_meta,
    buscar_metas
)

st.set_page_config(
    page_title="Minhas Finanças",
    page_icon="💰",
    layout="wide"
)

CATEGORIAS = [
    "Pendente",
    "Alimentação",
    "Transporte",
    "Entretenimento",
    "Moradia",
    "Saúde",
    "Educação",
    "Compras",
    "Assinaturas",
    "Viagem",
    "Transferência",
    "Investimento",
    "Outros"
]


def moeda(valor):
    return (
        f"R$ {valor:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


inicializar()

st.sidebar.title("💰 Minhas Finanças")

pagina = st.sidebar.radio(
    "Navegação",
    [
        "🏠 Início",
        "💳 Gastos",
        "🏷️ Categorizar",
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

classificacoes = buscar_classificacoes()

df["categoria"] = df["id"].map(
    lambda x: classificacoes.get(
        x, {}
    ).get("categoria", "Pendente")
)

df["pessoa"] = df["id"].map(
    lambda x: classificacoes.get(
        x, {}
    ).get("pessoa", "Sozinho")
)

df["reembolsavel"] = df["id"].map(
    lambda x: classificacoes.get(
        x, {}
    ).get("reembolsavel", False)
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

# Nesta versão, saídas bancárias e compras no cartão
# são apresentadas como movimentações, não como
# despesas pessoais conciliadas.
saidas = df_mes[df_mes["valor"] < 0].copy()
entradas = df_mes[df_mes["valor"] > 0].copy()

total_saidas = -saidas["valor"].sum()
total_entradas = entradas["valor"].sum()

if pagina == "🏠 Início":

    st.title("🏠 Visão Geral")
    st.caption("Movimentações bancárias ainda não conciliadas")

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Entradas", moeda(total_entradas))
    c2.metric("Saídas", moeda(total_saidas))
    c3.metric(
        "Diferença",
        moeda(total_entradas - total_saidas)
    )
    c4.metric(
        "Pendentes",
        len(saidas[
            saidas["categoria"] == "Pendente"
        ])
    )

    st.divider()

    despesas_categoria = (
        saidas.groupby("categoria")["valor"]
        .sum()
        .abs()
        .reset_index()
    )

    if not despesas_categoria.empty:
        fig = px.bar(
            despesas_categoria,
            x="categoria",
            y="valor",
            title="Saídas por categoria",
            labels={
                "categoria": "Categoria",
                "valor": "Valor (R$)"
            }
        )

        st.plotly_chart(
            fig,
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
                "categoria"
            ]
        ],
        hide_index=True,
        use_container_width=True
    )


elif pagina == "💳 Gastos":

    st.title("💳 Movimentações")

    categoria = st.selectbox(
        "Categoria",
        ["Todas"] + CATEGORIAS
    )

    dados = df_mes.copy()

    if categoria != "Todas":
        dados = dados[
            dados["categoria"] == categoria
        ]

    st.dataframe(
        dados[
            [
                "data",
                "descricao",
                "valor",
                "banco",
                "categoria",
                "pessoa",
                "reembolsavel"
            ]
        ],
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


elif pagina == "🏷️ Categorizar":

    st.title("🏷️ Central de categorização")

    pendentes = saidas[
        saidas["categoria"] == "Pendente"
    ].copy()

    st.metric(
        "Transações pendentes",
        len(pendentes)
    )

    if pendentes.empty:
        st.success(
            "Nenhuma saída pendente neste período!"
        )
    else:
        opcoes = {
            str(row["id"]): (
                f'{row["data"]} | '
                f'{row["descricao"]} | '
                f'{moeda(abs(row["valor"]))}'
            )
            for _, row in pendentes.iterrows()
        }

        escolhido = st.selectbox(
            "Selecione a transação",
            list(opcoes.keys()),
            format_func=lambda x: opcoes[x]
        )

        with st.form("classificar"):
            categoria = st.selectbox(
                "Categoria",
                CATEGORIAS[1:]
            )

            with st.expander("Exceções"):
                pessoa = st.text_input(
                    "Com quem?",
                    value="Sozinho"
                )

                reembolsavel = st.checkbox(
                    "Reembolsável"
                )

            salvar = st.form_submit_button(
                "Salvar classificação"
            )

            if salvar:
                salvar_classificacao(
                    escolhido,
                    categoria,
                    pessoa or "Sozinho",
                    reembolsavel
                )

                st.success("Classificação salva!")
                st.rerun()


elif pagina == "🎯 Metas":

    st.title("🎯 Metas mensais")

    metas = buscar_metas()

    with st.form("nova_meta"):
        categoria = st.selectbox(
            "Categoria",
            CATEGORIAS[1:]
        )

        valor = st.number_input(
            "Meta mensal (R$)",
            min_value=0.0,
            step=50.0
        )

        if st.form_submit_button("Salvar meta"):
            salvar_meta(categoria, valor)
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
