import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import date, timedelta

from services.pluggy import (
    carregar_transacoes,
    carregar_cartoes,
    carregar_saldos,
    carregar_traducoes_pluggy,
    carregar_investimentos
)
from services import database as db
from services.provisoes import ocorrencias_mes, proximas
from services.dre import montar_dre, detalhar
from services.parcelas import marcar_parcelas, projetar, normalizar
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

COLUNAS_EDITAVEIS = [
    "Reembolsável",
    "Categoria",
    "Subcategoria",
    "Pessoa",
    "Restaurar"
]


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
        "🗃️ Cadastros",
        "🧾 Provisões",
        "📈 Investimentos",
        "📅 Agenda"
    ]
)

if st.sidebar.button("🔄 Atualizar dados"):
    carregar_transacoes.clear()
    carregar_cartoes.clear()
    carregar_saldos.clear()
    carregar_investimentos.clear()
    carregar_traducoes_pluggy.clear()
    st.rerun()

incluir_parcelas = st.sidebar.checkbox(
    "Projetar parcelas futuras",
    value=True,
    help=(
        "Quando a Pluggy só traz parte das parcelas, as que faltam "
        "são projetadas nos meses seguintes, com o mesmo valor."
    )
)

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

# ---------- parcelas ----------
# Identifica as parcelas e, se ativado, projeta as que a Pluggy ainda
# não trouxe (parcela 3/6 existe, então projeta 4/6, 5/6 e 6/6).
df = marcar_parcelas(df)

if incluir_parcelas:
    projetadas = projetar(df)

    if not projetadas.empty:
        df = pd.concat([df, projetadas], ignore_index=True)

# Chave da compra parcelada: todas as parcelas da mesma compra (reais e
# projetadas) compartilham a chave, e o ajuste vale para a compra toda.
df["compra_chave"] = [
    (
        f"compra|{a}|{normalizar(d)}|{int(t)}|{int(abs(v))}"
        if pd.notna(n) and pd.notna(t) else ""
    )
    for a, d, t, v, n in zip(
        df["account_id"],
        df["descricao"],
        df["parcela_t"],
        df["valor"],
        df["parcela_n"]
    )
]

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
# - conta corrente: pagamento de fatura (pela categoria ou pelo texto
#   da descrição) e transferência entre contas da mesma titularidade.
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

texto_lancamento = (
    df["descricao"].fillna("").astype(str)
    + " "
    + df["operacao"].fillna("").astype(str)
).str.lower()

pagamento_fatura_na_conta = ~eh_credito & (
    texto_lancamento.str.contains(
        r"(?:pag\w*|pgto|pagto).{0,25}(?:fatura|cart[aã]o)",
        regex=True
    )
    | texto_lancamento.str.contains(
        r"fatura.{0,25}(?:pag\w*|pgto|pagto)",
        regex=True
    )
)

saida_conta_ignorada = (
    ~eh_credito
    & (
        (df["categoria_original"] == "Credit card payment")
        | df["categoria_original"].str.startswith("Same person transfer")
    )
) | pagamento_fatura_na_conta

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


def classificacao_de(transacao_id, origem_id, compra_chave=""):
    # Prioridade: ajuste da compra parcelada, depois da transação, depois
    # da parcela real de origem (para parcelas projetadas).
    return (
        (classificacoes.get(compra_chave) if compra_chave else None)
        or classificacoes.get(transacao_id)
        or classificacoes.get(origem_id)
        or {}
    )


def categoria_final(transacao_id, origem_id, compra_chave, categoria_pluggy):
    c = classificacao_de(transacao_id, origem_id, compra_chave)
    if c.get("categoria") and c["categoria"] != "Pendente":
        return traduzir(c["categoria"])
    return categoria_pluggy


df["categoria"] = [
    categoria_final(i, o, k, p)
    for i, o, k, p in zip(
        df["id"],
        df["origem_id"],
        df["compra_chave"],
        df["categoria_pluggy"]
    )
]
df["categoria"] = df["categoria"].fillna(SEM_CAT)

df["subcategoria"] = [
    classificacao_de(i, o, k).get("subcategoria") or SEM_SUB
    for i, o, k in zip(df["id"], df["origem_id"], df["compra_chave"])
]

df["pessoa"] = [
    classificacao_de(i, o, k).get("pessoa") or "Sozinho"
    for i, o, k in zip(df["id"], df["origem_id"], df["compra_chave"])
]

df["reembolsavel"] = [
    bool(classificacao_de(i, o, k).get("reembolsavel", False))
    for i, o, k in zip(df["id"], df["origem_id"], df["compra_chave"])
]

st.sidebar.divider()

hoje = date.today()

# O seletor de Mês/Ano é preenchido mais abaixo, depois de calcular os
# períodos, mas fica aqui no topo da barra lateral.
seletor_mes = st.sidebar.container()

modo_cartao = st.sidebar.radio(
    "Cartão agrupado por",
    ["Ciclo da fatura", "Mês da compra"],
    help=(
        "Ciclo da fatura: compras depois do dia de fechamento "
        "entram na fatura seguinte, como no banco."
    )
)

mes_fatura = st.sidebar.radio(
    "Fatura conta no mês do",
    ["Fechamento", "Pagamento"],
    index=1,
    help=(
        "Pagamento: a fatura entra no mês em que você paga. Se a "
        "fatura fecha em dezembro e você paga dia 05, ela aparece em "
        "janeiro (precisa do dia de pagamento em Cadastros). "
        "Fechamento: entra no mês em que fecha."
    )
)

# Mês de referência de cada lançamento. No cartão, usa o dia de
# fechamento cadastrado (ou o que a Pluggy informa) para montar o
# ciclo da fatura.
cartoes_cfg = db.buscar_cartoes_config()

fech_cadastrado = pd.to_numeric(
    df["account_id"].map(
        lambda a: (cartoes_cfg.get(a) or {}).get("dia_fechamento")
    ),
    errors="coerce"
)
venc_cadastrado = pd.to_numeric(
    df["account_id"].map(
        lambda a: (cartoes_cfg.get(a) or {}).get("dia_vencimento")
    ),
    errors="coerce"
)

data_dt = pd.to_datetime(df["data"], errors="coerce")
dia_fechamento = fech_cadastrado.fillna(
    pd.to_datetime(df["fechamento"], errors="coerce").dt.day
)

usa_ciclo = (
    (df["tipo_conta"] == "Crédito")
    & dia_fechamento.notna()
    & (modo_cartao == "Ciclo da fatura")
)
proximo_mes = usa_ciclo & (data_dt.dt.day > dia_fechamento)

periodo = data_dt.dt.to_period("M")
periodo = periodo.where(~proximo_mes, periodo + 1)

if mes_fatura == "Pagamento":
    paga_no_mes_seguinte = (
        usa_ciclo
        & venc_cadastrado.notna()
        & (venc_cadastrado <= dia_fechamento)
    )
    periodo = periodo.where(~paga_no_mes_seguinte, periodo + 1)

# ---------- seletor único de Mês/Ano ----------
periodo_hoje = pd.Period(hoje, freq="M")
periodos_validos = periodo.dropna()

inicio_meses = (
    min(periodos_validos.min(), periodo_hoje)
    if len(periodos_validos) else periodo_hoje
)
fim_meses = (
    max(periodos_validos.max(), periodo_hoje + 12)
    if len(periodos_validos) else periodo_hoje + 12
)

opcoes_meses = [
    p.strftime("%m/%Y")
    for p in pd.period_range(inicio_meses, fim_meses, freq="M")
]

mes_ano = seletor_mes.selectbox(
    "Mês/Ano",
    opcoes_meses,
    index=opcoes_meses.index(periodo_hoje.strftime("%m/%Y")),
    key="mes_ano"
)
mes = int(mes_ano[:2])
ano = int(mes_ano[3:])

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


def aplicar_edicoes(original, editado, col_valor):
    """Grava só as linhas que mudaram. Retorna (salvos, avisos)."""
    salvos = 0
    invalidos = []

    for id_, novo in editado.iterrows():
        antigo = original.loc[id_]

        if all(
            str(novo[c]) == str(antigo[c]) for c in COLUNAS_EDITAVEIS
        ):
            continue

        if novo["Restaurar"]:
            db.remover_classificacao(id_)
            db.sincronizar_reembolso(id_, False)
            salvos += 1
            continue

        cat_novo = novo["Categoria"]
        sub_novo = novo["Subcategoria"]

        if (
            sub_novo != SEM_SUB
            and sub_novo not in mapa.get(cat_novo, [])
        ):
            invalidos.append(
                f'{antigo["Descrição"]}: "{sub_novo}" não '
                f'pertence a "{cat_novo}"'
            )
            continue

        sub_valor = None if sub_novo == SEM_SUB else sub_novo
        pessoa_nova = (novo["Pessoa"] or "").strip() or "Sozinho"

        db.salvar_classificacao(
            id_,
            cat_novo,
            sub_valor,
            pessoa_nova,
            bool(novo["Reembolsável"])
        )

        if novo["Reembolsável"]:
            existente = db.buscar_reembolso(id_)
            valor_r = (
                existente["valor"]
                if existente else abs(float(antigo[col_valor]))
            )
            data_r = (
                date.fromisoformat(existente["data"])
                if existente else hoje + timedelta(days=30)
            )
            db.sincronizar_reembolso(
                id_,
                True,
                antigo["Descrição"],
                valor_r,
                cat_novo,
                sub_valor,
                data_r
            )
        elif antigo["Reembolsável"]:
            db.sincronizar_reembolso(id_, False)

        salvos += 1

    return salvos, invalidos


def finalizar_salvamento(salvos, invalidos):
    for aviso in invalidos:
        st.warning(aviso)

    if salvos:
        st.session_state["ajuste_v"] = (
            st.session_state.get("ajuste_v", 0) + 1
        )
        st.session_state["ajuste_msg"] = f"{salvos} item(ns) salvo(s)."

        if not invalidos:
            st.rerun()
    elif not invalidos:
        st.info("Nenhuma alteração para salvar.")


def config_classificacao(opcoes_cat, opcoes_sub):
    return {
        "Reembolsável": st.column_config.CheckboxColumn("Reembolsável"),
        "Categoria": st.column_config.SelectboxColumn(
            "Categoria",
            options=opcoes_cat,
            required=True
        ),
        "Subcategoria": st.column_config.SelectboxColumn(
            "Subcategoria",
            options=opcoes_sub,
            required=True
        ),
        "Pessoa": st.column_config.TextColumn("Pessoa"),
        "Restaurar": st.column_config.CheckboxColumn(
            "Restaurar Pluggy",
            help=(
                "Marque para apagar o ajuste e voltar à categoria "
                "original da Pluggy."
            )
        )
    }


if pagina == "📊 DRE":

    st.title("📊 DRE do mês")
    st.caption(
        f"{int(mes):02d}/{int(ano)} · entradas, menos cartões, "
        f"parcelas e despesas da conta, até o saldo · cartão: "
        f"{modo_cartao.lower()} · fatura no mês do {mes_fatura.lower()}"
    )

    base, banco_f, conta_f = filtros_topo(df_mes, "dre")

    x1, x2 = st.columns(2)

    extras = x1.multiselect(
        "Ignorar categorias no DRE (além de fatura e transferência "
        "da mesma titularidade)",
        cats
    )
    termos_txt = x2.text_input(
        "Ignorar lançamentos que contenham (separe por vírgula)",
        placeholder="ex.: nu pagamentos, fatura"
    )

    base = base.copy()
    base["ignorar"] = base["ignorar"] | base["categoria"].isin(extras)

    termos = [
        t.strip().lower() for t in termos_txt.split(",") if t.strip()
    ]

    if termos:
        texto_base = base["descricao"].fillna("").str.lower()
        mascara = pd.Series(False, index=base.index)

        for t in termos:
            mascara = mascara | texto_base.str.contains(t, regex=False)

        base["ignorar"] = base["ignorar"] | mascara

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
        True,
        SEM_SUB
    )

    try:
        saldos_contas = carregar_saldos()
    except Exception:
        saldos_contas = pd.DataFrame()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Entradas", moeda(total_entradas))
    m2.metric("Saldo do mês", moeda(saldo))
    m3.metric("Saldo projetado", moeda(saldo_proj))

    if saldos_contas.empty:
        m4.metric("Saldo em conta corrente", "—")
    else:
        m4.metric(
            "Saldo em conta corrente",
            moeda(saldos_contas["saldo"].sum())
        )
        por_banco_saldo = saldos_contas.groupby("banco")["saldo"].sum()
        st.caption(
            "Saldo atual por banco: "
            + " · ".join(
                f"{b} {moeda(v)}" for b, v in por_banco_saldo.items()
            )
        )

    # ---------- grupos expansíveis (+/-) ----------
    blocos_com_filhos = set(
        tabela.loc[tabela["Tipo"] == "linha", "Bloco"]
    )
    todos_blocos = set(
        tabela.loc[tabela["Tipo"] == "titulo", "Bloco"]
    )
    categorias_com_filhos = {
        f'{r["Bloco"]}|{r["Categoria"]}'
        for _, r in tabela[tabela["Tipo"] == "sub"].iterrows()
    }

    if "dre_exp" not in st.session_state:
        st.session_state["dre_exp"] = set()

    # Blocos que aparecem pela primeira vez já entram expandidos.
    vistos = st.session_state.setdefault("dre_blocos_vistos", set())
    novos_blocos = todos_blocos - vistos
    st.session_state["dre_exp"] |= novos_blocos
    vistos |= novos_blocos

    expandidos = st.session_state["dre_exp"]

    def alternar(chave):
        estado = st.session_state["dre_exp"]
        if chave in estado:
            estado.discard(chave)
        else:
            estado.add(chave)

    def abrir_detalhe(posicao):
        st.session_state["dre_detalhe"] = posicao

    b1, b2, _ = st.columns([1.2, 1.2, 6])

    if b1.button("➕ Expandir tudo"):
        st.session_state["dre_exp"] = (
            set(todos_blocos) | set(categorias_com_filhos)
        )
        st.rerun()

    if b2.button("➖ Recolher tudo"):
        st.session_state["dre_exp"] = set()
        st.rerun()

    larguras = [0.6, 5, 2, 1.3, 0.7]

    cab = st.columns(larguras)
    cab[1].markdown("**Linha**")
    cab[2].markdown("**Valor**")
    cab[3].markdown("**% entradas**")

    for i, r in tabela.iterrows():
        tipo = r["Tipo"]
        bloco = r["Bloco"]
        chave_cat = f'{bloco}|{r["Categoria"]}'

        if tipo in ("linha", "sub") and bloco not in expandidos:
            continue

        if tipo == "sub" and chave_cat not in expandidos:
            continue

        chave_toggle = None

        if tipo == "titulo" and bloco in blocos_com_filhos:
            chave_toggle = bloco
        elif tipo == "linha" and chave_cat in categorias_com_filhos:
            chave_toggle = chave_cat

        c = st.columns(larguras)

        if chave_toggle:
            c[0].button(
                "➖" if chave_toggle in expandidos else "➕",
                key=f"tg_{i}",
                on_click=alternar,
                args=(chave_toggle,)
            )

        nome = r["Linha"].strip().replace("$", "\\$")
        valor_txt = moeda(r["Valor"]).replace("$", "\\$")
        pct = (
            f"{r['Valor'] / total_entradas * 100:.1f}%"
            if total_entradas > 0 else "—"
        )

        if tipo in ("titulo", "saldo"):
            c[1].markdown(f"**{nome}**")
            c[2].markdown(f"**{valor_txt}**")
        else:
            recuo = "&nbsp;" * (6 if tipo == "linha" else 14)
            c[1].markdown(f"{recuo}{nome}", unsafe_allow_html=True)
            c[2].markdown(valor_txt)

        c[3].markdown(pct)

        if tipo != "saldo":
            c[4].button(
                "🔍",
                key=f"dt_{i}",
                on_click=abrir_detalhe,
                args=(i,),
                help="Ver os lançamentos desta linha"
            )

    if banco_f != "Todos" or conta_f != "Todas":
        st.caption(
            "Com filtro de banco ou conta, as provisões ficam de fora, "
            "porque não têm banco associado."
        )

    posicao_sel = st.session_state.get("dre_detalhe")

    if posicao_sel is not None and posicao_sel < len(tabela):
        linha_sel = tabela.iloc[posicao_sel]
        bloco_sel = linha_sel["Bloco"]
        cat_sel = linha_sel["Categoria"]
        sub_sel = linha_sel["Subcategoria"]

        bloco_sel = None if pd.isna(bloco_sel) else bloco_sel
        cat_sel = None if pd.isna(cat_sel) else cat_sel
        sub_sel = None if pd.isna(sub_sel) else sub_sel

        st.divider()

        t1, t2 = st.columns([6, 1])
        t1.subheader(f'Detalhe · {linha_sel["Linha"].strip()}')

        if t2.button("Fechar"):
            st.session_state["dre_detalhe"] = None
            st.rerun()

        if bloco_sel in ("PROV_ENTRADA", "PROV_SAIDA"):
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
                        "parcela",
                        "projetada",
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
                    "parcela": "Parcela",
                    "projetada": "Projetada",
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
            reais = cartao_total[~cartao_total["projetada"]]
            st.caption(
                f"{len(reais)} lançamentos de cartão carregados, "
                f"de {reais['data'].min()} até {reais['data'].max()}. "
                f"Parcelas projetadas: "
                f"{int(cartao_total['projetada'].sum())}."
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
                "A comparação só vale para o mês da fatura aberta e "
                "soma compras e parcelas do cartão. Se a diferença não "
                "for zero, veja os lançamentos abaixo: status PENDING é "
                "compra ainda na fatura aberta."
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
                        "parcela",
                        "projetada",
                        "tipo_mov",
                        "status",
                        "operacao",
                        "categoria_original",
                        "ref_periodo",
                        "ignorar"
                    ]
                ].rename(columns={
                    "tipo_conta": "Conta",
                    "parcela": "Parcela",
                    "projetada": "Projetada",
                    "tipo_mov": "Movimento (Pluggy)",
                    "ref_periodo": "Mês de referência"
                }).sort_values("data", ascending=False),
                hide_index=True,
                use_container_width=True
            )


elif pagina == "💳 Gastos":

    st.title("💳 Gastos")
    st.caption(
        f"{int(mes):02d}/{int(ano)} · veja os gastos e ajuste direto na "
        "tabela, depois clique em Salvar. Nas parcelas, o ajuste vale "
        "para a compra inteira."
    )

    mensagem = st.session_state.pop("ajuste_msg", None)

    if mensagem:
        st.success(mensagem)

    base, _, _ = filtros_topo(df_mes, "gastos")

    f1, f2, f3, f4 = st.columns(4)
    busca = f1.text_input("Buscar na descrição")
    filtro_cat = f2.selectbox("Categoria atual", ["Todas"] + cats)
    so_saidas = f3.checkbox("Só saídas", value=True)
    ver_ignorados = f4.checkbox(
        "Mostrar ignorados",
        value=False,
        help=(
            "Pagamento de fatura e transferência entre contas da mesma "
            "titularidade, que ficam fora do DRE."
        )
    )

    if so_saidas:
        base = base[base["valor"] < 0]

    if not ver_ignorados:
        base = base[~base["ignorar"]]

    if busca:
        base = base[
            base["descricao"]
            .fillna("")
            .str.contains(busca, case=False, regex=False)
        ]

    if filtro_cat != "Todas":
        base = base[base["categoria"] == filtro_cat]

    todas_subs = sorted({s for lista in mapa.values() for s in lista})
    opcoes_cat = sorted(set(cats) | set(base["categoria"]))
    opcoes_sub = [SEM_SUB] + sorted(
        (set(todas_subs) | set(base["subcategoria"])) - {SEM_SUB}
    )
    config_comum = config_classificacao(opcoes_cat, opcoes_sub)
    versao = st.session_state.get("ajuste_v", 0)

    tem_parcela = base["parcela"].fillna("") != ""
    avista = base[~tem_parcela].sort_values("data", ascending=False)
    parcelado = base[tem_parcela]

    # ---------------- tabela à vista ----------------
    st.subheader(f"À vista · {len(avista)} lançamentos")

    if avista.empty:
        st.info("Nenhum lançamento à vista com esses filtros.")
    else:
        tab_avista = pd.DataFrame(
            {
                "Reembolsável": avista["reembolsavel"].astype(bool).values,
                "Data": avista["data"].astype(str).values,
                "Banco": avista["banco"].values,
                "Conta": avista["tipo_conta"].values,
                "Descrição": avista["descricao"].fillna("").values,
                "Valor": avista["valor"].values,
                "Categoria": avista["categoria"].values,
                "Subcategoria": avista["subcategoria"].values,
                "Pessoa": avista["pessoa"].values,
                "Restaurar": False
            },
            index=avista["id"].astype(str).values
        )

        st.caption(f"Total à vista: {moeda(avista['valor'].sum())}")

        with st.form("form_avista"):
            editado_avista = st.data_editor(
                tab_avista,
                key=f"avista_{versao}_{abs(hash(tuple(tab_avista.index)))}",
                hide_index=True,
                use_container_width=True,
                height=min(600, 35 * (len(tab_avista) + 1) + 3),
                disabled=[
                    "Data", "Banco", "Conta", "Descrição", "Valor"
                ],
                column_config={
                    **config_comum,
                    "Valor": st.column_config.NumberColumn(
                        "Valor",
                        format="R$ %.2f"
                    )
                }
            )
            enviar_avista = st.form_submit_button(
                "💾 Salvar à vista",
                type="primary"
            )

        if enviar_avista:
            s, inv = aplicar_edicoes(tab_avista, editado_avista, "Valor")
            finalizar_salvamento(s, inv)

    st.divider()

    # ---------------- tabela de parcelas ----------------
    linhas_parcelas = []

    for chave, g in parcelado.groupby("compra_chave"):
        if not chave:
            continue

        historico = df[df["compra_chave"] == chave]
        datas = historico["data"].dropna()
        g = g.sort_values("parcela_n")
        ultima = g.iloc[-1]
        total_parcelas = int(ultima["parcela_t"])
        valor_parcela = float(g["valor"].sum())
        descricao_base = (
            str(ultima["descricao"])
            .replace("(parcela " + str(ultima["parcela"]) + ")", "")
            .strip(" -")
        )

        linhas_parcelas.append({
            "chave": chave,
            "Reembolsável": bool(g["reembolsavel"].any()),
            "Descrição": descricao_base,
            "Banco": ultima["banco"],
            "Parcela no mês": ", ".join(g["parcela"]),
            "Valor da parcela": valor_parcela,
            "Total da compra": -abs(float(ultima["valor"])) * total_parcelas,
            "1ª parcela": (
                min(datas).strftime("%m/%Y") if len(datas) else ""
            ),
            "Última parcela": (
                max(datas).strftime("%m/%Y") if len(datas) else ""
            ),
            "Categoria": g.iloc[0]["categoria"],
            "Subcategoria": g.iloc[0]["subcategoria"],
            "Pessoa": g.iloc[0]["pessoa"],
            "Restaurar": False
        })

    st.subheader(f"Parcelas · {len(linhas_parcelas)} compras")

    if not linhas_parcelas:
        st.info("Nenhuma parcela neste mês com esses filtros.")
    else:
        tab_parcelas = (
            pd.DataFrame(linhas_parcelas)
            .assign(_abs=lambda d: d["Valor da parcela"].abs())
            .sort_values("_abs", ascending=False)
            .drop(columns="_abs")
            .set_index("chave")
        )

        st.caption(
            f"Total de parcelas no mês: "
            f"{moeda(tab_parcelas['Valor da parcela'].sum())}"
        )

        with st.form("form_parcelas"):
            editado_parcelas = st.data_editor(
                tab_parcelas,
                key=(
                    f"parcelas_{versao}_"
                    f"{abs(hash(tuple(tab_parcelas.index)))}"
                ),
                hide_index=True,
                use_container_width=True,
                height=min(600, 35 * (len(tab_parcelas) + 1) + 3),
                disabled=[
                    "Descrição",
                    "Banco",
                    "Parcela no mês",
                    "Valor da parcela",
                    "Total da compra",
                    "1ª parcela",
                    "Última parcela"
                ],
                column_config={
                    **config_comum,
                    "Valor da parcela": st.column_config.NumberColumn(
                        "Valor da parcela",
                        format="R$ %.2f"
                    ),
                    "Total da compra": st.column_config.NumberColumn(
                        "Total da compra",
                        format="R$ %.2f"
                    )
                }
            )
            enviar_parcelas = st.form_submit_button(
                "💾 Salvar parcelas",
                type="primary"
            )

        if enviar_parcelas:
            s, inv = aplicar_edicoes(
                tab_parcelas,
                editado_parcelas,
                "Total da compra"
            )
            finalizar_salvamento(s, inv)

    st.divider()
    st.subheader("Análise por pessoa")

    pessoas = (
        base[(base["valor"] < 0) & ~base["ignorar"]]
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


elif pagina == "🗃️ Cadastros":

    st.title("🗃️ Cadastros")

    aba_cartoes, aba_categorias, aba_traducoes, aba_metas = st.tabs(
        [
            "💳 Cartões",
            "🗂️ Categorias",
            "🌐 Traduções",
            "🎯 Metas"
        ]
    )

    # ---------------- cartões ----------------
    with aba_cartoes:
        st.caption(
            "Informe o dia em que a fatura fecha e o dia em que você "
            "paga. Compras depois do fechamento entram na fatura "
            "seguinte, mesmo que caiam no mesmo mês do calendário. O "
            "valor da Pluggy é usado como sugestão."
        )

        try:
            cartoes_cad = carregar_cartoes()
        except Exception as erro:
            cartoes_cad = pd.DataFrame()
            st.error("Não consegui consultar os cartões na Pluggy.")
            st.code(str(erro))

        if cartoes_cad.empty:
            st.info("Nenhum cartão de crédito encontrado na Pluggy.")
        else:
            cfg_atual = db.buscar_cartoes_config()

            with st.form("form_cartoes"):
                valores = {}

                for _, c in cartoes_cad.iterrows():
                    atual = cfg_atual.get(c["account_id"]) or {}

                    fech_pluggy = pd.to_datetime(
                        c["fechamento"], errors="coerce"
                    )
                    venc_pluggy = pd.to_datetime(
                        c["vencimento"], errors="coerce"
                    )

                    padrao_f = int(
                        atual.get("dia_fechamento")
                        or (
                            fech_pluggy.day
                            if pd.notna(fech_pluggy) else 1
                        )
                    )
                    padrao_v = int(
                        atual.get("dia_vencimento")
                        or (
                            venc_pluggy.day
                            if pd.notna(venc_pluggy) else 5
                        )
                    )

                    st.markdown(f'**{c["banco"]} · {c["cartao"]}**')

                    a, b = st.columns(2)
                    fech = a.number_input(
                        "Dia do fechamento da fatura",
                        min_value=1,
                        max_value=31,
                        value=padrao_f,
                        key=f'fech_{c["account_id"]}'
                    )
                    venc = b.number_input(
                        "Dia do pagamento (vencimento)",
                        min_value=1,
                        max_value=31,
                        value=padrao_v,
                        key=f'venc_{c["account_id"]}'
                    )

                    valores[c["account_id"]] = (
                        c["banco"],
                        c["cartao"],
                        int(fech),
                        int(venc)
                    )

                if st.form_submit_button(
                    "💾 Salvar cartões",
                    type="primary"
                ):
                    for acc, (banco_c, nome_c, f, v) in valores.items():
                        db.salvar_cartao_config(acc, banco_c, nome_c, f, v)

                    st.success("Cartões salvos!")
                    st.rerun()

    # ---------------- categorias ----------------
    with aba_categorias:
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
            nome_sub = st.text_input(
                "Nome da subcategoria",
                key="nova_sub"
            )

            if st.button("Criar subcategoria") and pai is not None:
                if db.criar_categoria(nome_sub, pai):
                    st.rerun()
                else:
                    st.warning(
                        "Nome vazio ou subcategoria já existe."
                    )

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

    # ---------------- traduções ----------------
    with aba_traducoes:
        st.caption(
            "Prioridade: sua tradução, depois a tradução oficial da "
            "Pluggy, depois o nome original. Deixe 'Sua tradução' "
            "vazio para usar a oficial."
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
                "Não consegui carregar as traduções oficiais da "
                "Pluggy. Use a coluna 'Sua tradução' ou recarregue."
            )

    # ---------------- metas ----------------
    with aba_metas:
        st.caption(
            f"Gasto de {int(mes):02d}/{int(ano)} contra a meta mensal "
            "de cada categoria."
        )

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

    msg_inv = st.session_state.pop("inv_msg", None)

    if msg_inv:
        st.success(msg_inv)

    inv = inv.copy()
    inv["tipo_nome"] = inv["type"].map(nome_tipo)
    inv["aplicacao"] = inv["subtype"].map(nome_subtipo)
    inv["taxa"] = inv.apply(formatar_taxa, axis=1)

    # Saldo líquido digitado por você (para títulos em que a Pluggy não
    # traz o saldo atual) substitui o saldo da Pluggy.
    manuais = db.buscar_investimentos_manuais()

    if "balance_pluggy" not in inv.columns:
        inv["balance_pluggy"] = inv["balance"]

    inv["saldo_manual"] = pd.to_numeric(
        inv["id"].map(
            lambda i: (manuais.get(str(i)) or {}).get("valor_liquido")
        ),
        errors="coerce"
    )
    inv["balance"] = inv["saldo_manual"].fillna(inv["balance"])

    inv["aplicado"] = inv["amountOriginal"].fillna(inv["amount"])
    inv["rendimento"] = inv["amountProfit"].fillna(
        inv["balance"] - inv["aplicado"]
    )
    inv.loc[inv["saldo_manual"].notna(), "rendimento"] = (
        inv["balance"] - inv["aplicado"]
    )
    inv["dias"] = inv["dueDate"].map(dias_para)

    inv_total = inv.copy()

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

    with st.expander(
        "✏️ Corrigir saldo líquido (quando a Pluggy não traz)"
    ):
        st.caption(
            "Alguns títulos, como Tesouro no Inter, vêm sem saldo atual "
            "da Pluggy. Digite o valor líquido que o app do banco mostra. "
            "Ele substitui o saldo da Pluggy e o rendimento passa a ser "
            "líquido menos aplicado. O valor não se atualiza sozinho: a "
            "data da última atualização aparece na tabela. Apague a célula "
            "para voltar ao saldo da Pluggy."
        )

        tab_manual = pd.DataFrame(
            {
                "Banco": inv_total["banco"].values,
                "Nome": inv_total["name"].values,
                "Aplicado": inv_total["aplicado"].values,
                "Saldo na Pluggy": inv_total["balance_pluggy"].values,
                "Saldo líquido manual": inv_total["saldo_manual"].values,
                "Atualizado em": [
                    (manuais.get(str(i)) or {}).get("atualizado") or ""
                    for i in inv_total["id"]
                ]
            },
            index=inv_total["id"].astype(str).values
        ).sort_values("Saldo na Pluggy")

        versao_inv = st.session_state.get("inv_manual_v", 0)

        with st.form("form_inv_manual"):
            editado_manual = st.data_editor(
                tab_manual,
                key=f"inv_manual_{versao_inv}",
                hide_index=True,
                use_container_width=True,
                disabled=[
                    "Banco",
                    "Nome",
                    "Aplicado",
                    "Saldo na Pluggy",
                    "Atualizado em"
                ],
                column_config={
                    "Aplicado": st.column_config.NumberColumn(
                        "Aplicado",
                        format="R$ %.2f"
                    ),
                    "Saldo na Pluggy": st.column_config.NumberColumn(
                        "Saldo na Pluggy",
                        format="R$ %.2f"
                    ),
                    "Saldo líquido manual": st.column_config.NumberColumn(
                        "Saldo líquido manual",
                        format="R$ %.2f",
                        min_value=0.0
                    )
                }
            )
            enviar_manual = st.form_submit_button(
                "💾 Salvar saldos",
                type="primary"
            )

        if enviar_manual:
            alterados = 0

            for id_, linha_m in editado_manual.iterrows():
                novo_m = linha_m["Saldo líquido manual"]
                antigo_m = tab_manual.loc[id_, "Saldo líquido manual"]

                novo_v = None if pd.isna(novo_m) else float(novo_m)
                antigo_v = None if pd.isna(antigo_m) else float(antigo_m)

                if novo_v == antigo_v:
                    continue

                if novo_v is None:
                    db.remover_investimento_manual(id_)
                else:
                    db.salvar_investimento_manual(id_, novo_v)

                alterados += 1

            if alterados:
                st.session_state["inv_manual_v"] = versao_inv + 1
                st.session_state["inv_msg"] = (
                    f"{alterados} saldo(s) atualizado(s)."
                )
                st.rerun()
            else:
                st.info("Nenhuma alteração para salvar.")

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
