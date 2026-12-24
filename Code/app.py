import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import date, timedelta

from services.pluggy import (
    carregar_transacoes,
    carregar_cartoes,
    carregar_traducoes_pluggy,
    carregar_investimentos
)
from services import database as db
from services.provisoes import ocorrencias_mes, proximas
from services.dre import montar_dre, detalhar
from services.investimentos import (
    nome_tipo,
    nome_subtipo,
    formatar_taxa,
    dias_para
)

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


def indice(lista, valor):
    return lista.index(valor) if valor in lista else 0


db.inicializar()

st.sidebar.title("💰 Minhas Finanças")

pagina = st.sidebar.radio(
    "Navegação",
    [
        "📊 DRE",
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
    carregar_cartoes.clear()
    carregar_investimentos.clear()
    carregar_traducoes_pluggy.clear()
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

for coluna in (
    "categoria_pluggy",
    "operacao",
    "tipo_conta",
    "tipo_mov",
    "status",
    "fechamento"
):
    if coluna not in df.columns:
        df[coluna] = None

df["tipo_conta"] = df["tipo_conta"].fillna("Corrente")

# ---------- tradução padronizada das categorias da Pluggy ----------
# Prioridade: sua tradução > tradução oficial da Pluggy > nome original.
try:
    trad_pluggy = carregar_traducoes_pluggy()
except Exception:
    trad_pluggy = {}

trad_manual = db.buscar_traducoes()


def traduzir(nome):
    if not nome:
        return nome
    if nome in trad_manual:
        return trad_manual[nome]
    return trad_pluggy.get(nome, nome)


df["categoria_original"] = (
    df["categoria_pluggy"]
    .fillna(SEM_CAT)
    .replace("", SEM_CAT)
)
df["categoria_pluggy"] = df["categoria_original"].map(traduzir)

# Fora do DRE e das metas:
# - cartão de crédito: só os positivos que são pagamento de fatura.
#   Todo lançamento negativo do cartão entra, com ou sem categoria.
# - conta corrente: pagamento de fatura e transferência entre contas
#   da mesma titularidade.
eh_credito = df["tipo_conta"] == "Crédito"

pagamento_cartao = (
    eh_credito
    & (df["valor"] > 0)
    & (
        (df["categoria_original"] == "Credit card payment")
        | df["operacao"].isin(["PAGAMENTO", "PAGAMENTO_FATURA"])
        | df["descricao"].fillna("").str.contains(
            "pagamento",
            case=False
        )
    )
)

saida_conta_ignorada = (
    ~eh_credito
    & (
        (df["categoria_original"] == "Credit card payment")
        | df["categoria_original"].str.startswith("Same person transfer")
    )
)

df["ignorar"] = pagamento_cartao | saida_conta_ignorada

classificacoes = db.buscar_classificacoes()

nomes_pluggy = set(df["categoria_pluggy"].unique())
nomes_manuais = {
    traduzir(c["categoria"])
    for c in classificacoes.values()
    if c["categoria"] and c["categoria"] != "Pendente"
}

db.garantir_categorias(nomes_pluggy, "pluggy")
db.garantir_categorias(nomes_manuais, "manual")
db.limpar_categorias_pluggy(nomes_pluggy | nomes_manuais)


def categoria_final(transacao_id, categoria_pluggy):
    c = classificacoes.get(transacao_id)
    if c and c["categoria"] and c["categoria"] != "Pendente":
        return traduzir(c["categoria"])
    return categoria_pluggy


df["categoria"] = [
    categoria_final(i, p)
    for i, p in zip(df["id"], df["categoria_pluggy"])
]
df["categoria"] = df["categoria"].fillna(SEM_CAT)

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

modo_cartao = st.sidebar.radio(
    "Cartão agrupado por",
    ["Ciclo da fatura", "Mês da compra"],
    help=(
        "Ciclo da fatura: compras depois do dia de fechamento "
        "entram no mês seguinte, como na fatura do banco."
    )
)

# Mês de referência de cada lançamento. No cartão, usa o dia de
# fechamento informado pela Pluggy para montar o ciclo da fatura.
data_dt = pd.to_datetime(df["data"], errors="coerce")
dia_fechamento = pd.to_datetime(
    df["fechamento"],
    errors="coerce"
).dt.day

usa_ciclo = (
    (df["tipo_conta"] == "Crédito")
    & dia_fechamento.notna()
    & (modo_cartao == "Ciclo da fatura")
)
proximo_mes = usa_ciclo & (data_dt.dt.day > dia_fechamento)

periodo = data_dt.dt.to_period("M")
periodo = periodo.where(~proximo_mes, periodo + 1)

df["ref_ano"] = periodo.dt.year
df["ref_mes"] = periodo.dt.month
df["ref_periodo"] = periodo.astype(str)

df_mes = df[
    (df["ref_ano"] == int(ano)) & (df["ref_mes"] == int(mes))
].copy()

saidas = df_mes[(df_mes["valor"] < 0) & ~df_mes["ignorar"]].copy()

provisoes = db.listar_provisoes()
for p in provisoes:
    p["categoria"] = traduzir(p["categoria"])

# Provisões do mês que ainda não chegaram na data. Quando o dia
# chega, a provisão sai daqui e vale a transação real da Pluggy.
a_realizar = [
    o for o in ocorrencias_mes(provisoes, int(ano), int(mes))
    if o["data"] > hoje
]

mapa = db.mapa_categorias()
cats = sorted(mapa.keys())
bancos_disponiveis = sorted(df["banco"].dropna().unique())


def filtros_topo(base, chave):
    f1, f2 = st.columns(2)

    banco = f1.selectbox(
        "Banco",
        ["Todos"] + bancos_disponiveis,
        key=f"banco_{chave}"
    )
    conta = f2.selectbox(
        "Conta",
        ["Todas", "Corrente", "Crédito"],
        key=f"conta_{chave}"
    )

    if banco != "Todos":
        base = base[base["banco"] == banco]

    if conta != "Todas":
        base = base[base["tipo_conta"] == conta]

    return base, banco, conta


if pagina == "📊 DRE":

    st.title("📊 DRE do mês")
    st.caption(
        f"{int(mes):02d}/{int(ano)} · entradas, menos cartões e "
        f"despesas da conta, até o saldo · cartão: {modo_cartao.lower()}"
    )

    base, banco_f, conta_f = filtros_topo(df_mes, "dre")

    o1, o2 = st.columns([3, 1])
    extras = o1.multiselect(
        "Ignorar categorias no DRE (além de fatura e transferência "
        "da mesma titularidade)",
        cats
    )
    mostrar_sub = o2.checkbox("Mostrar subcategorias")

    base = base.copy()
    base["ignorar"] = base["ignorar"] | base["categoria"].isin(extras)

    prov_ent = {}
    prov_sai = {}

    if banco_f == "Todos" and conta_f == "Todas":
        for o in a_realizar:
            chave = o["categoria"] or SEM_CAT
            alvo = prov_ent if o["tipo"] == "Entrada" else prov_sai
            alvo[chave] = alvo.get(chave, 0) + o["valor"]

    tabela, total_entradas, saldo, saldo_proj = montar_dre(
        base,
        prov_ent,
        prov_sai,
        mostrar_sub,
        SEM_SUB
    )

    m1, m2, m3 = st.columns(3)
    m1.metric("Entradas", moeda(total_entradas))
    m2.metric("Saldo do mês", moeda(saldo))
    m3.metric("Saldo projetado", moeda(saldo_proj))

    exibir = tabela.copy()
    exibir["% das entradas"] = exibir["Valor"].map(
        lambda v: (
            f"{v / total_entradas * 100:.1f}%"
            if total_entradas > 0 else "—"
        )
    )
    exibir["Valor"] = exibir["Valor"].map(moeda)
    exibir = exibir[["Linha", "Valor", "% das entradas"]]

    altura = min(900, 35 * (len(exibir) + 1) + 3)

    try:
        evento = st.dataframe(
            exibir,
            hide_index=True,
            use_container_width=True,
            height=altura,
            on_select="rerun",
            selection_mode="single-row",
            key="dre_tabela"
        )
        selecionadas = list(evento.selection.rows)
    except TypeError:
        st.dataframe(
            exibir,
            hide_index=True,
            use_container_width=True,
            height=altura
        )
        selecionadas = []
        st.warning(
            "Atualize o Streamlit (pip install -U streamlit) para "
            "clicar nas linhas do DRE."
        )

    st.caption(
        "Clique em uma linha para ver os lançamentos que a compõem."
    )

    if banco_f != "Todos" or conta_f != "Todas":
        st.caption(
            "Com filtro de banco ou conta, as provisões ficam de fora, "
            "porque não têm banco associado."
        )

    if selecionadas and selecionadas[0] < len(tabela):
        linha_sel = tabela.iloc[selecionadas[0]]
        bloco_sel = linha_sel["Bloco"]
        cat_sel = linha_sel["Categoria"]
        sub_sel = linha_sel["Subcategoria"]

        bloco_sel = None if pd.isna(bloco_sel) else bloco_sel
        cat_sel = None if pd.isna(cat_sel) else cat_sel
        sub_sel = None if pd.isna(sub_sel) else sub_sel

        st.divider()
        st.subheader(f'Detalhe · {linha_sel["Linha"].strip()}')

        if bloco_sel is None:
            st.info(
                "Selecione uma linha de entrada, cartão ou despesa "
                "para ver os lançamentos."
            )
        elif bloco_sel in ("PROV_ENTRADA", "PROV_SAIDA"):
            tipo_p = "Entrada" if bloco_sel == "PROV_ENTRADA" else "Saída"
            itens_p = [
                o for o in a_realizar
                if o["tipo"] == tipo_p
                and (
                    cat_sel is None
                    or (o["categoria"] or SEM_CAT) == cat_sel
                )
            ]

            if itens_p:
                st.dataframe(
                    pd.DataFrame(itens_p)[
                        ["data", "descricao", "tipo", "valor", "origem"]
                    ],
                    hide_index=True,
                    use_container_width=True
                )
            else:
                st.info("Nenhuma provisão nessa linha.")
        else:
            det = detalhar(base, bloco_sel, cat_sel, sub_sel)

            if det.empty:
                st.info("Nenhum lançamento nessa linha.")
            else:
                det = (
                    det.assign(_abs=det["valor"].abs())
                    .sort_values("_abs", ascending=False)
                )[
                    [
                        "data",
                        "banco",
                        "tipo_conta",
                        "descricao",
                        "valor",
                        "categoria",
                        "subcategoria",
                        "ref_periodo",
                        "status",
                        "operacao",
                        "tipo_mov"
                    ]
                ].rename(columns={
                    "data": "Data",
                    "banco": "Banco",
                    "tipo_conta": "Conta",
                    "descricao": "Descrição",
                    "valor": "Valor",
                    "categoria": "Categoria",
                    "subcategoria": "Subcategoria",
                    "ref_periodo": "Mês de referência",
                    "status": "Status",
                    "operacao": "Operação",
                    "tipo_mov": "Movimento (Pluggy)"
                })

                st.caption(
                    f"{len(det)} lançamentos · soma {moeda(det['Valor'].sum())}"
                    f" · valor da linha {moeda(linha_sel['Valor'])}"
                )

                st.dataframe(
                    det,
                    hide_index=True,
                    use_container_width=True,
                    column_config={
                        "Valor": st.column_config.NumberColumn(
                            "Valor",
                            format="R$ %.2f"
                        )
                    }
                )

    with st.expander("🔎 Conferir cartão com a fatura da Pluggy"):
        cartao_total = df[df["tipo_conta"] == "Crédito"]

        if cartao_total.empty:
            st.warning(
                "Nenhum lançamento de conta de crédito foi carregado "
                "da Pluggy."
            )
        else:
            st.caption(
                f"{len(cartao_total)} lançamentos de cartão carregados, "
                f"de {cartao_total['data'].min()} até "
                f"{cartao_total['data'].max()}."
            )

        cartao_mes_resumo = df_mes[df_mes["tipo_conta"] == "Crédito"]

        if not cartao_mes_resumo.empty:
            resumo = (
                cartao_mes_resumo.assign(
                    sinal=cartao_mes_resumo["valor"].map(
                        lambda v: (
                            "Negativos (compras)" if v < 0
                            else "Positivos (pagamentos e estornos)"
                        )
                    ),
                    situacao=cartao_mes_resumo["ignorar"].map(
                        lambda i: "Ignorado" if i else "Considerado"
                    )
                )
                .groupby(["sinal", "situacao"])
                .agg(qtd=("id", "count"), total=("valor", "sum"))
                .reset_index()
            )
            resumo["total"] = resumo["total"].map(moeda)
            resumo.columns = [
                "Sinal", "Situação", "Lançamentos", "Total"
            ]
            st.dataframe(
                resumo,
                hide_index=True,
                use_container_width=True
            )

        try:
            cartoes = carregar_cartoes()
        except Exception as erro:
            cartoes = pd.DataFrame()
            st.warning(f"Não consegui consultar os cartões: {erro}")

        if not cartoes.empty:
            linhas_cartao = []

            for _, c in cartoes.iterrows():
                lancamentos = df_mes[
                    (df_mes["account_id"] == c["account_id"])
                    & ~df_mes["ignorar"]
                ]
                total_app = -lancamentos["valor"].sum()
                aberta = c["fatura_aberta"]

                linhas_cartao.append({
                    "Banco": c["banco"],
                    "Cartão": c["cartao"],
                    "Fatura aberta (Pluggy)": (
                        moeda(aberta) if pd.notna(aberta) else "—"
                    ),
                    "Fechamento": c["fechamento"],
                    "Vencimento": c["vencimento"],
                    "Lançamentos no app (mês selecionado)": moeda(total_app),
                    "Diferença": (
                        moeda(aberta - total_app)
                        if pd.notna(aberta) else "—"
                    )
                })

            st.dataframe(
                pd.DataFrame(linhas_cartao),
                hide_index=True,
                use_container_width=True
            )
            st.caption(
                "A comparação só vale para o mês da fatura aberta. "
                "Se a diferença não for zero, veja os lançamentos abaixo: "
                "status PENDING é compra ainda na fatura aberta."
            )

        if st.checkbox("Ver lançamentos do cartão neste mês"):
            cartao_mes = df_mes[df_mes["tipo_conta"] == "Crédito"]
            st.caption(
                "'Movimento (Pluggy)' é o campo type da Pluggy. No "
                "cartão ele não é usado para decidir nada: o que vale é "
                "o sinal do valor."
            )
            st.dataframe(
                cartao_mes[
                    [
                        "data",
                        "banco",
                        "tipo_conta",
                        "descricao",
                        "valor",
                        "tipo_mov",
                        "status",
                        "operacao",
                        "categoria_original",
                        "ref_periodo",
                        "ignorar"
                    ]
                ].rename(columns={
                    "tipo_conta": "Conta",
                    "tipo_mov": "Movimento (Pluggy)",
                    "ref_periodo": "Mês de referência"
                }).sort_values("data", ascending=False),
                hide_index=True,
                use_container_width=True
            )


elif pagina == "💳 Gastos":

    st.title("💳 Movimentações")

    dados, _, _ = filtros_topo(df_mes, "gastos")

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
                "tipo_conta",
                "categoria",
                "subcategoria",
                "pessoa",
                "reembolsavel",
                "ignorar"
            ]
        ].sort_values("data", ascending=False),
        hide_index=True,
        use_container_width=True
    )

    st.subheader("Análise por pessoa")

    pessoas = (
        dados[(dados["valor"] < 0) & ~dados["ignorar"]]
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

    base, _, _ = filtros_topo(df_mes, "ajuste")

    f1, f2, f3 = st.columns(3)
    busca = f1.text_input("Buscar na descrição")
    filtro_cat = f2.selectbox("Categoria atual", ["Todas"] + cats)
    so_saidas = f3.checkbox("Só saídas", value=True)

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
                f'{r["data"]} | {r["banco"]} {r["tipo_conta"]} | '
                f'{r["descricao"]} | {moeda(abs(r["valor"]))} | '
                f'{r["categoria"]}'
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

    st.divider()
    st.subheader("🌐 Tradução das categorias da Pluggy")
    st.caption(
        "Prioridade: sua tradução, depois a tradução oficial da "
        "Pluggy, depois o nome original. Deixe 'Sua tradução' vazio "
        "para usar a oficial."
    )

    originais = sorted(df["categoria_original"].unique())

    tabela_trad = pd.DataFrame([
        {
            "Pluggy (original)": o,
            "Tradução oficial": trad_pluggy.get(o, ""),
            "Sua tradução": trad_manual.get(o, "")
        }
        for o in originais
    ])

    editado = st.data_editor(
        tabela_trad,
        disabled=["Pluggy (original)", "Tradução oficial"],
        hide_index=True,
        use_container_width=True,
        key="editor_traducoes"
    )

    t1, t2 = st.columns(2)

    if t1.button("💾 Salvar traduções", type="primary"):
        for _, r in editado.iterrows():
            db.salvar_traducao(
                r["Pluggy (original)"],
                (r["Sua tradução"] or "").strip()
            )
        st.rerun()

    if t2.button("🔄 Recarregar traduções da Pluggy"):
        carregar_traducoes_pluggy.clear()
        st.rerun()

    if not trad_pluggy:
        st.warning(
            "Não consegui carregar as traduções oficiais da Pluggy. "
            "Use a coluna 'Sua tradução' ou recarregue."
        )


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

        st.divider()
        st.subheader("✏️ Editar ou excluir provisão")

        nomes = {
            p["id"]: f'{p["id"]} · {p["descricao"]}'
            for p in provisoes
        }
        alvo = st.selectbox(
            "Provisão",
            list(nomes.keys()),
            format_func=lambda x: nomes[x],
            key="prov_alvo"
        )
        p = next(x for x in provisoes if x["id"] == alvo)
        k = f"ed_{alvo}"

        e1, e2, e3 = st.columns([3, 1, 1])
        ed_desc = e1.text_input(
            "Descrição",
            value=p["descricao"],
            key=f"{k}_desc"
        )
        ed_tipo = e2.radio(
            "Tipo",
            ["Saída", "Entrada"],
            index=0 if p["tipo"] == "Saída" else 1,
            key=f"{k}_tipo"
        )
        ed_valor = e3.number_input(
            "Valor (R$)",
            min_value=0.0,
            value=float(p["valor"]),
            step=50.0,
            key=f"{k}_valor"
        )

        g1, g2 = st.columns(2)
        ed_cat = g1.selectbox(
            "Categoria",
            cats,
            index=indice(cats, p["categoria"]),
            key=f"{k}_cat"
        )
        ed_subs = [SEM_SUB] + mapa.get(ed_cat, [])
        ed_sub = g2.selectbox(
            "Subcategoria",
            ed_subs,
            index=indice(ed_subs, p["subcategoria"]),
            key=f"{k}_sub_{ed_cat}"
        )

        h1, h2 = st.columns(2)
        ed_rec = h1.radio(
            "Recorrência",
            ["Mensal", "Única"],
            index=0 if p["recorrencia"] == "Mensal" else 1,
            horizontal=True,
            key=f"{k}_rec"
        )

        ed_dia = None
        ed_data = None

        if ed_rec == "Mensal":
            ed_dia = h2.number_input(
                "Dia do mês",
                min_value=1,
                max_value=31,
                value=int(p["dia"] or 1),
                key=f"{k}_dia"
            )
        else:
            ed_data = h2.date_input(
                "Data",
                value=(
                    date.fromisoformat(p["data"])
                    if p["data"] else hoje
                ),
                key=f"{k}_data"
            )

        b1, b2 = st.columns(2)

        if b1.button("💾 Salvar alterações", type="primary"):
            if not ed_desc.strip() or ed_valor <= 0:
                st.warning("Informe descrição e valor maior que zero.")
            else:
                db.atualizar_provisao(
                    alvo,
                    ed_desc.strip(),
                    ed_tipo,
                    ed_valor,
                    ed_cat,
                    None if ed_sub == SEM_SUB else ed_sub,
                    ed_rec,
                    int(ed_dia) if ed_dia else None,
                    ed_data
                )
                st.success("Provisão atualizada!")
                st.rerun()

        if b2.button("🗑️ Excluir provisão"):
            db.excluir_provisao(alvo)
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

    try:
        with st.spinner("Consultando investimentos na Pluggy..."):
            inv, erros_inv = carregar_investimentos()
    except Exception as erro:
        st.error("Não foi possível consultar os investimentos.")
        st.code(str(erro))
        st.stop()

    for e in erros_inv:
        st.warning(e)

    if inv.empty:
        st.info(
            "A Pluggy não retornou investimentos para os bancos "
            "conectados."
        )
        st.stop()

    inv = inv.copy()
    inv["tipo_nome"] = inv["type"].map(nome_tipo)
    inv["aplicacao"] = inv["subtype"].map(nome_subtipo)
    inv["taxa"] = inv.apply(formatar_taxa, axis=1)
    inv["aplicado"] = inv["amountOriginal"].fillna(inv["amount"])
    inv["rendimento"] = inv["amountProfit"].fillna(
        inv["balance"] - inv["aplicado"]
    )
    inv["dias"] = inv["dueDate"].map(dias_para)

    banco_inv = st.selectbox(
        "Banco",
        ["Todos"] + sorted(inv["banco"].unique()),
        key="banco_inv"
    )

    if banco_inv != "Todos":
        inv = inv[inv["banco"] == banco_inv]

    i1, i2, i3, i4 = st.columns(4)
    i1.metric("Total investido (líquido)", moeda(inv["balance"].sum()))
    i2.metric("Total aplicado", moeda(inv["aplicado"].sum()))
    i3.metric("Rendimento", moeda(inv["rendimento"].sum()))
    i4.metric("Aplicações", len(inv))

    st.divider()
    st.subheader("Por banco")

    por_banco = (
        inv.groupby("banco")
        .agg(
            saldo=("balance", "sum"),
            aplicado=("aplicado", "sum"),
            rendimento=("rendimento", "sum"),
            aplicacoes=("id", "count")
        )
        .reset_index()
    )

    st.plotly_chart(
        px.bar(
            por_banco,
            x="banco",
            y="saldo",
            labels={"banco": "Banco", "saldo": "Saldo (R$)"}
        ),
        use_container_width=True
    )

    exibir_banco = por_banco.copy()
    for col in ["saldo", "aplicado", "rendimento"]:
        exibir_banco[col] = exibir_banco[col].map(moeda)
    exibir_banco.columns = [
        "Banco", "Saldo", "Aplicado", "Rendimento", "Aplicações"
    ]
    st.dataframe(
        exibir_banco,
        hide_index=True,
        use_container_width=True
    )

    st.subheader("Por aplicação")

    por_aplicacao = (
        inv.groupby(["banco", "tipo_nome", "aplicacao"])
        .agg(
            saldo=("balance", "sum"),
            quantidade=("id", "count")
        )
        .reset_index()
        .sort_values("saldo", ascending=False)
    )

    st.plotly_chart(
        px.treemap(
            por_aplicacao[por_aplicacao["saldo"] > 0],
            path=["banco", "tipo_nome", "aplicacao"],
            values="saldo"
        ),
        use_container_width=True
    )

    st.subheader("Detalhamento")

    detalhe = inv[
        [
            "banco",
            "name",
            "tipo_nome",
            "aplicacao",
            "issuer",
            "balance",
            "aplicado",
            "rendimento",
            "taxa",
            "issueDate",
            "dueDate",
            "dias",
            "gracePeriodDate"
        ]
    ].sort_values("balance", ascending=False).copy()

    for col in ["balance", "aplicado", "rendimento"]:
        detalhe[col] = detalhe[col].map(
            lambda v: moeda(v) if pd.notna(v) else "—"
        )

    detalhe.columns = [
        "Banco",
        "Nome",
        "Tipo",
        "Aplicação",
        "Emissor",
        "Saldo líquido",
        "Aplicado",
        "Rendimento",
        "Taxa",
        "Aplicado em",
        "Vencimento",
        "Dias p/ vencer",
        "Carência até"
    ]

    st.dataframe(
        detalhe,
        hide_index=True,
        use_container_width=True
    )

    st.subheader("Próximos vencimentos")

    venc = inv[inv["dueDate"].notna() & (inv["dias"] >= 0)].copy()

    if venc.empty:
        st.info("Nenhuma aplicação com vencimento futuro informado.")
    else:
        venc = venc.sort_values("dueDate")
        venc["mes"] = venc["dueDate"].map(
            lambda d: d.strftime("%Y-%m")
        )

        st.plotly_chart(
            px.bar(
                venc.groupby("mes")["balance"].sum().reset_index(),
                x="mes",
                y="balance",
                labels={"mes": "Mês do vencimento", "balance": "Saldo (R$)"}
            ),
            use_container_width=True
        )

        tabela_venc = venc[
            ["dueDate", "dias", "banco", "name", "balance", "taxa"]
        ].copy()
        tabela_venc["balance"] = tabela_venc["balance"].map(moeda)
        tabela_venc.columns = [
            "Vencimento", "Dias", "Banco", "Nome", "Saldo", "Taxa"
        ]
        st.dataframe(
            tabela_venc,
            hide_index=True,
            use_container_width=True
        )

    st.subheader("Rendimentos recebidos na conta")

    rend = df[
        (
            (df["categoria_original"] == "Proceeds interests and dividends")
            | (df["operacao"] == "RENDIMENTO_APLIC_FINANCEIRA")
        )
        & (df["valor"] > 0)
    ].copy()

    if banco_inv != "Todos":
        rend = rend[rend["banco"] == banco_inv]

    if rend.empty:
        st.info("Nenhum crédito de juros ou dividendos encontrado.")
    else:
        rend["mes"] = rend["data"].map(lambda d: d.strftime("%Y-%m"))

        st.plotly_chart(
            px.bar(
                rend.groupby("mes")["valor"].sum().reset_index(),
                x="mes",
                y="valor",
                labels={"mes": "Mês", "valor": "Recebido (R$)"}
            ),
            use_container_width=True
        )

        st.dataframe(
            rend.sort_values("data", ascending=False)[
                ["data", "banco", "descricao", "valor"]
            ],
            hide_index=True,
            use_container_width=True
        )

    st.caption(
        "A Pluggy informa o vencimento e o rendimento acumulado, mas "
        "não um calendário de pagamento de juros. Os juros que já caíram "
        "na conta aparecem na lista acima."
    )


elif pagina == "📅 Agenda":

    st.title("📅 Agenda financeira")

    st.info(
        "Próxima etapa: unir vencimentos de renda fixa, reembolsos "
        "e valores a receber em uma só linha do tempo."
    )
