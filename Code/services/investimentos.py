from datetime import date

TIPOS = {
    "FIXED_INCOME": "Renda fixa",
    "MUTUAL_FUND": "Fundos",
    "EQUITY": "Renda variável",
    "ETF": "ETF",
    "COE": "COE",
    "SECURITY": "Previdência / títulos",
    "OTHER": "Outros"
}

SUBTIPOS = {
    "CDB": "CDB",
    "LCI": "LCI",
    "LCA": "LCA",
    "LC": "LC",
    "CRI": "CRI",
    "CRA": "CRA",
    "DEBENTURE": "Debênture",
    "TREASURY": "Tesouro Direto",
    "INVESTMENT_FUND": "Fundo de investimento",
    "MULTIMARKET_FUND": "Fundo multimercado",
    "FIXED_INCOME_FUND": "Fundo de renda fixa",
    "STOCK_FUND": "Fundo de ações",
    "REAL_ESTATE_FUND": "Fundo imobiliário",
    "STOCK": "Ação",
    "ETF_FUND": "ETF",
    "RETIREMENT": "Previdência",
    "PGBL": "PGBL",
    "VGBL": "VGBL"
}


def nome_tipo(valor):
    return TIPOS.get(valor, valor or "Outros")


def nome_subtipo(valor):
    if not valor:
        return "—"
    return SUBTIPOS.get(valor, str(valor).replace("_", " ").title())


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def formatar_taxa(linha):
    rate = _num(linha.get("rate"))
    tipo = linha.get("rateType")
    fixa = _num(linha.get("fixedAnnualRate"))
    anual = _num(linha.get("annualRate"))

    if rate is not None and tipo in ("CDI", "SELIC"):
        return f"{rate:g}% {tipo}"
    if rate is not None and tipo:
        return f"{tipo} + {rate:g}% a.a."
    if fixa is not None:
        return f"{fixa:g}% a.a."
    if rate is not None:
        return f"{rate:g}%"
    if anual is not None:
        return f"{anual:g}% (12 meses)"
    return "—"


def dias_para(data, hoje=None):
    hoje = hoje or date.today()
    if data is None or data != data:
        return None
    return (data - hoje).days
