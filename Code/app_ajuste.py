from pathlib import Path

import streamlit as st

ORIGEM = Path(__file__).with_name("app.py")

TROCAS = [
    (
        "from services import regras as regras_db\n",
        "from services import regras as regras_db\n"
        "from services import ajuste_mes as mes_db\n",
    ),
    (
        "db.inicializar()\nregras_db.inicializar()\n",
        "db.inicializar()\nregras_db.inicializar()\nmes_db.inicializar()\n",
    ),
    (
        "# ---------- mês/ano selecionado ----------\n",
        "df['periodo_auto'] = periodo.astype(str)\n"
        "df['_chave_mes'] = [\n"
        "    chave if chave else str(i)\n"
        "    for chave, i in zip(df['compra_chave'], df['id'])\n"
        "]\n"
        "periodo = mes_db.aplicar(\n"
        "    periodo, list(df['_chave_mes']), mes_db.listar()\n"
        ")\n"
        "auto_periodo_linha = {}\n\n"
        "# ---------- mês/ano selecionado ----------\n",
    ),
    (
        "        if all(\n"
        "            str(novo[c]) == str(antigo[c]) for c in COLUNAS_EDITAVEIS\n"
        "        ):\n"
        "            continue\n\n"
        "        if novo[\"Restaurar\"]:\n"
        "            db.remover_classificacao(id_)\n"
        "            db.sincronizar_reembolso(id_, False)\n"
        "            salvos += 1\n"
        "            continue\n",
        "        mudou_mes = str(novo.get('Mês', '')) != str(antigo.get('Mês', ''))\n"
        "        mudou_class = any(\n"
        "            str(novo[c]) != str(antigo[c]) for c in COLUNAS_EDITAVEIS\n"
        "        )\n\n"
        "        if not mudou_mes and not mudou_class:\n"
        "            continue\n\n"
        "        if novo['Restaurar']:\n"
        "            db.remover_classificacao(id_)\n"
        "            db.sincronizar_reembolso(id_, False)\n"
        "            mes_db.remover(str(id_))\n"
        "            salvos += 1\n"
        "            continue\n\n"
        "        contado = False\n\n"
        "        if mudou_mes:\n"
        "            auto = auto_periodo_linha.get(str(id_))\n\n"
        "            if not auto or auto == 'NaT' or not novo['Mês']:\n"
        "                invalidos.append(\n"
        "                    f'{antigo[\"Descrição\"]}: não consegui ajustar o mês.'\n"
        "                )\n"
        "            else:\n"
        "                mes_db.salvar(\n"
        "                    str(id_), mes_db.deslocamento(auto, novo['Mês'])\n"
        "                )\n"
        "                salvos += 1\n"
        "                contado = True\n\n"
        "        if not mudou_class:\n"
        "            continue\n",
    ),
    (
        "        salvos += 1\n\n    return salvos, invalidos",
        "        if not contado:\n            salvos += 1\n\n    return salvos, invalidos",
    ),
    (
        "        \"Categoria\": st.column_config.SelectboxColumn(\n"
        "            \"Categoria\",",
        "        'Mês': st.column_config.SelectboxColumn(\n"
        "            'Mês da fatura',\n"
        "            options=opcoes_meses,\n"
        "            required=True,\n"
        "            help='Mês em que entra no DRE. Nas parcelas, vale para a compra toda.'\n"
        "        ),\n"
        "        \"Categoria\": st.column_config.SelectboxColumn(\n"
        "            \"Categoria\",",
    ),
    (
        "        tab_avista = pd.DataFrame(",
        "        for _id, _auto in zip(avista['id'], avista['periodo_auto']):\n"
        "            auto_periodo_linha[str(_id)] = _auto\n\n"
        "        tab_avista = pd.DataFrame(",
    ),
    (
        "\"Categoria\": avista[\"categoria\"].values,",
        "\"Mês\": avista[\"ref_periodo\"].map(mes_db.rotulo).values,\n"
        "                \"Categoria\": avista[\"categoria\"].values,",
    ),
    (
        "        linhas_parcelas.append({",
        "        auto_periodo_linha[str(chave)] = g.iloc[0]['periodo_auto']\n"
        "        linhas_parcelas.append({",
    ),
    (
        "\"Categoria\": g.iloc[0][\"categoria\"],",
        "\"Mês\": mes_db.rotulo(g.iloc[0][\"ref_periodo\"]),\n"
        "            \"Categoria\": g.iloc[0][\"categoria\"],",
    ),
    (
        "    if filtro_tipo == \"Saída\":",
        "    base_pre_tipo = base\n\n    if filtro_tipo == \"Saída\":",
    ),
    (
        "        with st.form(\"form_avista\"):",
        "        _pre = base_pre_tipo[base_pre_tipo['parcela'].fillna('') == '']\n"
        "        _sai = _pre.loc[_pre['valor'] < 0, 'valor'].sum()\n"
        "        _cre = _pre.loc[_pre['valor'] > 0, 'valor'].sum()\n"
        "        st.caption(\n"
        "            f'Saídas {moeda(_sai)} · créditos e estornos {moeda(_cre)} '\n"
        "            f'· líquido {moeda(_sai + _cre)} (o DRE soma o líquido do cartão)'\n"
        "        )\n\n"
        "        with st.form(\"form_avista\"):",
    ),
    (
        "    prov_ent = {}\n    prov_sai = {}\n",
        "    prov_ent = {}\n    prov_sai = {}\n    prov_reemb = {}\n",
    ),
    (
        "        alvo = prov_ent if o[\"tipo\"] == \"Entrada\" else prov_sai\n",
        "        if o['tipo'] == 'Entrada' and o['origem'] == 'Reembolso':\n"
        "            prov_reemb[chave] = prov_reemb.get(chave, 0) + o['valor']\n"
        "            continue\n\n"
        "        alvo = prov_ent if o[\"tipo\"] == \"Entrada\" else prov_sai\n",
    ),
    (
        "        prov_sai,\n        True,\n        SEM_SUB\n    )",
        "        prov_sai,\n        True,\n        SEM_SUB,\n        prov_reembolso=prov_reemb\n    )",
    ),
    (
        "                    cat_sel is None\n"
        "                    or (o[\"categoria\"] or SEM_CAT) == cat_sel\n",
        "                    cat_sel is None\n"
        "                    or (\n"
        "                        (\n"
        "                            o['origem'] == 'Reembolso'\n"
        "                            and tipo_p == 'Entrada'\n"
        "                            and (\n"
        "                                sub_sel is None\n"
        "                                or (o['categoria'] or SEM_CAT) == sub_sel\n"
        "                            )\n"
        "                        )\n"
        "                        if cat_sel == 'REEMBOLSO' and tipo_p == 'Entrada'\n"
        "                        else (\n"
        "                            not (\n"
        "                                o['origem'] == 'Reembolso'\n"
        "                                and tipo_p == 'Entrada'\n"
        "                            )\n"
        "                            and (o['categoria'] or SEM_CAT) == cat_sel\n"
        "                        )\n"
        "                    )\n",
    ),
]

fonte = ORIGEM.read_text(encoding="utf-8")

faltando = [t[0].strip().splitlines()[0] for t in TROCAS if t[0] not in fonte]

if faltando:
    st.error("Não achei estes trechos no app.py, nada foi alterado:")
    st.code("\n".join(faltando))
    st.stop()

for antigo, novo in TROCAS:
    fonte = fonte.replace(antigo, novo, 1)

exec(compile(fonte, str(ORIGEM), "exec"), globals())
