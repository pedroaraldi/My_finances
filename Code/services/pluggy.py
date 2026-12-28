import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import requests
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from services.operacoes import posicao_operacoes

load_dotenv()

BASE_URL = "https://api.pluggy.ai"

TIPO_CONTA = {
    "BANK": "Corrente",
    "CREDIT": "Crédito"
}


def itens():
    return {
        "Nubank": os.getenv("PLUGGY_ITEM_NUBANK"),
        "Inter": os.getenv("PLUGGY_ITEM_INTER")
    }


def autenticar():
    response = requests.post(
        f"{BASE_URL}/auth",
        json={
            "clientId": os.getenv("PLUGGY_CLIENT_ID"),
            "clientSecret": os.getenv("PLUGGY_CLIENT_SECRET")
        },
        timeout=30
    )
    response.raise_for_status()
    return response.json()["apiKey"]


def consultar_contas(api_key, item_id):
    response = requests.get(
        f"{BASE_URL}/accounts",
        headers={"X-API-KEY": api_key},
        params={"itemId": item_id},
        timeout=30
    )
    response.raise_for_status()
    return response.json().get("results", [])


def consultar_transacoes(api_key, account_id):
    from urllib.parse import parse_qs, urlparse

    transacoes = []
    cursor = None

    for _ in range(100):
        params = {"accountId": account_id}

        if cursor:
            params["after"] = cursor

        response = requests.get(
            f"{BASE_URL}/v2/transactions",
            headers={"X-API-KEY": api_key},
            params=params,
            timeout=60
        )
        response.raise_for_status()

        dados = response.json()
        transacoes.extend(dados.get("results", []))

        proxima = dados.get("next")

        if not proxima:
            break

        cursor = parse_qs(
            urlparse(proxima).query
        ).get("after", [None])[0]

        if not cursor:
            break

    return transacoes


def _hora_local(texto):
    """Hora do lançamento no fuso de São Paulo, ou vazio.

    Quando a Pluggy manda só a data (meia-noite local ou UTC), não há
    hora real e devolvemos vazio.
    """
    if not texto:
        return ""

    try:
        momento = pd.to_datetime(texto, utc=True)
    except (ValueError, TypeError):
        return ""

    if pd.isna(momento):
        return ""

    if (
        momento.second == 0
        and momento.minute == 0
        and momento.hour in (0, 3)
    ):
        return ""

    return momento.tz_convert("America/Sao_Paulo").strftime("%H:%M")


@st.cache_data(ttl=3600, show_spinner=False)
def carregar_transacoes():
    api_key = autenticar()
    registros = []

    for banco, item_id in itens().items():
        if not item_id:
            continue

        contas = consultar_contas(api_key, item_id)

        for conta in contas:
            account_id = conta.get("id")

            if not account_id:
                continue

            fechamento = (
                (conta.get("creditData") or {}).get("balanceCloseDate")
            )

            transacoes = consultar_transacoes(
                api_key,
                account_id
            )

            for t in transacoes:
                meta = t.get("creditCardMetadata") or {}

                registros.append({
                    "id": t.get("id"),
                    "data": t.get("date"),
                    "descricao": t.get("description"),
                    "valor": t.get("amount"),
                    "categoria_pluggy": t.get("category"),
                    "operacao": t.get("operationType"),
                    "tipo_mov": t.get("type"),
                    "status": t.get("status"),
                    "bill_id": meta.get("billId"),
                    "parcela_num": meta.get("installmentNumber"),
                    "parcela_total": meta.get("totalInstallments"),
                    "fechamento": fechamento,
                    "banco": banco,
                    "conta": conta.get("type"),
                    "account_id": account_id
                })

    df = pd.DataFrame(registros)

    if not df.empty:
        df["hora"] = df["data"].map(_hora_local)

        df["data"] = pd.to_datetime(
            df["data"],
            errors="coerce",
            utc=True
        ).dt.date

        df["valor"] = pd.to_numeric(
            df["valor"],
            errors="coerce"
        ).fillna(0)

        # Na Pluggy, o cartão de crédito usa o sinal invertido:
        # compra vem positiva e pagamento de fatura vem negativo.
        # Aqui padronizamos: gasto sempre negativo.
        df.loc[df["conta"] == "CREDIT", "valor"] = (
            -df.loc[df["conta"] == "CREDIT", "valor"]
        )

        df["tipo_conta"] = (
            df["conta"].map(TIPO_CONTA).fillna("Corrente")
        )

        df = df.drop_duplicates(subset=["id"])

    return df


@st.cache_data(ttl=3600, show_spinner=False)
def carregar_cartoes():
    api_key = autenticar()
    registros = []

    for banco, item_id in itens().items():
        if not item_id:
            continue

        for conta in consultar_contas(api_key, item_id):
            if conta.get("type") != "CREDIT":
                continue

            credito = conta.get("creditData") or {}

            registros.append({
                "banco": banco,
                "account_id": conta.get("id"),
                "cartao": conta.get("name"),
                "fatura_aberta": conta.get("balance"),
                "fechamento": credito.get("balanceCloseDate"),
                "vencimento": credito.get("balanceDueDate"),
                "limite": credito.get("creditLimit"),
                "disponivel": credito.get("availableCreditLimit")
            })

    df = pd.DataFrame(registros)

    if not df.empty:
        for coluna in ["fatura_aberta", "limite", "disponivel"]:
            df[coluna] = pd.to_numeric(df[coluna], errors="coerce")

    return df


@st.cache_data(ttl=3600, show_spinner=False)
def carregar_saldos():
    api_key = autenticar()
    registros = []

    for banco, item_id in itens().items():
        if not item_id:
            continue

        for conta in consultar_contas(api_key, item_id):
            if conta.get("type") != "BANK":
                continue

            registros.append({
                "banco": banco,
                "account_id": conta.get("id"),
                "conta": conta.get("name"),
                "subtipo": conta.get("subtype"),
                "saldo": conta.get("balance")
            })

    df = pd.DataFrame(registros)

    if not df.empty:
        df["saldo"] = pd.to_numeric(df["saldo"], errors="coerce")

    return df


@st.cache_data(ttl=86400, show_spinner=False)
def carregar_traducoes_pluggy():
    api_key = autenticar()
    traducoes = {}
    pagina = 1

    while pagina <= 20:
        response = requests.get(
            f"{BASE_URL}/categories",
            headers={"X-API-KEY": api_key},
            params={"page": pagina, "pageSize": 500},
            timeout=30
        )
        response.raise_for_status()
        dados = response.json()

        for c in dados.get("results", []):
            original = c.get("description")
            traduzida = c.get("descriptionTranslated")

            if original and traduzida:
                traducoes[original] = traduzida

        if pagina >= (dados.get("totalPages") or 1):
            break

        pagina += 1

    return traducoes


def consultar_investimentos(api_key, item_id):
    resultados = []
    pagina = 1

    while pagina <= 20:
        response = requests.get(
            f"{BASE_URL}/investments",
            headers={"X-API-KEY": api_key},
            params={
                "itemId": item_id,
                "page": pagina,
                "pageSize": 500
            },
            timeout=60
        )
        response.raise_for_status()
        dados = response.json()
        resultados.extend(dados.get("results", []))

        if pagina >= (dados.get("totalPages") or 1):
            break

        pagina += 1

    return resultados


def consultar_transacoes_investimento(api_key, investimento_id):
    resultados = []
    pagina = 1

    while pagina <= 20:
        response = requests.get(
            f"{BASE_URL}/investments/{investimento_id}/transactions",
            headers={"X-API-KEY": api_key},
            params={"page": pagina, "pageSize": 500},
            timeout=60
        )
        response.raise_for_status()
        dados = response.json()
        resultados.extend(dados.get("results", []))

        if pagina >= (dados.get("totalPages") or 1):
            break

        pagina += 1

    return resultados


def _posicoes_manuais():
    """Lê POSICOES_MANUAIS do .env: TICKER:quantidade:preço_médio.

    Vários tickers separados por ponto e vírgula. Exemplo:
        POSICOES_MANUAIS=WEGE3:140:33.90
    Alternativa simples ao operacoes_manuais.csv, que tem prioridade.
    """
    posicoes = {}

    for parte in os.getenv("POSICOES_MANUAIS", "").split(";"):
        campos = [c.strip() for c in parte.split(":")]

        if len(campos) != 3 or not campos[0]:
            continue

        try:
            quantidade = float(campos[1].replace(",", "."))
            preco_medio = float(campos[2].replace(",", "."))
        except ValueError:
            continue

        posicoes[campos[0].upper()] = (quantidade, preco_medio)

    return posicoes


def _cotacao_fechamento(ticker):
    """Fechamento do último pregão encerrado antes de hoje.

    Usa o endpoint público de gráficos da Yahoo Finance (não oficial, sem
    chave). Retorna (preço, data) ou (None, None).
    """
    simbolo = ticker.upper()

    if not simbolo.endswith(".SA"):
        simbolo += ".SA"

    resposta = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{simbolo}",
        params={"range": "10d", "interval": "1d"},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=20
    )
    resposta.raise_for_status()

    resultado = resposta.json()["chart"]["result"][0]
    datas = resultado.get("timestamp") or []
    fechamentos = resultado["indicators"]["quote"][0].get("close") or []
    hoje = date.today()
    fuso = ZoneInfo("America/Sao_Paulo")

    for carimbo, preco in reversed(list(zip(datas, fechamentos))):
        if preco is None:
            continue

        dia = datetime.fromtimestamp(carimbo, tz=timezone.utc).astimezone(
            fuso
        ).date()

        if dia < hoje:
            return float(preco), dia

    return None, None


def _posicao_por_transacoes(transacoes):
    """Quantidade e custo atuais a partir do histórico de movimentos.

    Compra soma quantidade e custo. Venda baixa a quantidade e o custo
    na mesma proporção (custo médio). Come-cotas (TAX) baixa só a
    quantidade. Quantidade zero ou negativa significa posição encerrada.
    """
    ordenadas = sorted(
        transacoes,
        key=lambda t: str(t.get("tradeDate") or t.get("date") or "")
    )

    quantidade = 0.0
    custo = 0.0

    for t in ordenadas:
        tipo = str(t.get("type") or "").upper()
        q = abs(float(t.get("quantity") or 0))
        v = abs(float(t.get("amount") or 0))

        if tipo == "BUY":
            quantidade += q
            custo += v
        elif tipo in ("SELL", "TAX"):
            if tipo == "SELL" and quantidade > 0:
                custo -= custo * min(q / quantidade, 1.0)
            quantidade -= q

    return quantidade, max(custo, 0.0)


def _aliquota_ir(dias):
    if dias <= 180:
        return 0.225
    if dias <= 360:
        return 0.20
    if dias <= 720:
        return 0.175
    return 0.15


def _estimar_tesouro(linha):
    """Saldo líquido de Tesouro que a Pluggy marcou como resgatado.

    A Pluggy zera o saldo e a quantidade, mas mantém o valor aplicado e o
    IR (taxes). Como o IR é a alíquota regressiva sobre o lucro, dá para
    voltar ao bruto: bruto = aplicado + IR / alíquota. O líquido é o
    bruto menos o IR. Não inclui tarifa de custódia da B3.
    """
    if linha["subtype"] != "TREASURY":
        return None
    if linha["status"] != "TOTAL_WITHDRAWAL":
        return None
    if linha["balance"] > 0:
        return None

    ir = linha["taxes"]
    aplicado = linha["amountOriginal"]

    if pd.isna(ir) or pd.isna(aplicado) or ir <= 0 or aplicado <= 0:
        return None

    compra = linha["purchaseDate"]
    if pd.isna(compra):
        compra = linha["issueDate"]
    if pd.isna(compra):
        return None

    referencia = linha["date"]
    if pd.isna(referencia):
        referencia = date.today()

    dias = (referencia - compra).days
    bruto = aplicado + ir / _aliquota_ir(dias)

    return bruto - ir


@st.cache_data(ttl=3600, show_spinner=False)
def carregar_investimentos():
    api_key = autenticar()
    registros = []
    erros = []

    for banco, item_id in itens().items():
        if not item_id:
            continue

        try:
            investimentos = consultar_investimentos(api_key, item_id)
        except Exception as erro:
            erros.append(f"{banco}: {erro}")
            continue

        for i in investimentos:
            registros.append({
                "id": i.get("id"),
                "banco": banco,
                "name": i.get("name"),
                "code": i.get("code"),
                "type": i.get("type"),
                "subtype": i.get("subtype"),
                "issuer": i.get("issuer"),
                "status": i.get("status"),
                "balance": i.get("balance"),
                "amount": i.get("amount"),
                "amountOriginal": i.get("amountOriginal"),
                "amountProfit": i.get("amountProfit"),
                "amountWithdrawal": i.get("amountWithdrawal"),
                "value": i.get("value"),
                "taxes": i.get("taxes"),
                "taxes2": i.get("taxes2"),
                "quantity": i.get("quantity"),
                "rate": i.get("rate"),
                "rateType": i.get("rateType"),
                "fixedAnnualRate": i.get("fixedAnnualRate"),
                "annualRate": i.get("annualRate"),
                "lastMonthRate": i.get("lastMonthRate"),
                "lastTwelveMonthsRate": i.get("lastTwelveMonthsRate"),
                "issueDate": i.get("issueDate"),
                "purchaseDate": i.get("purchaseDate"),
                "dueDate": i.get("dueDate"),
                "date": i.get("date"),
                "gracePeriodDate": i.get("gracePeriodDate")
            })

    df = pd.DataFrame(registros)

    if not df.empty:
        for coluna in [
            "balance", "amount", "amountOriginal", "amountProfit",
            "amountWithdrawal", "value",
            "taxes", "taxes2", "quantity", "rate", "fixedAnnualRate",
            "annualRate", "lastMonthRate", "lastTwelveMonthsRate"
        ]:
            df[coluna] = pd.to_numeric(
                df[coluna],
                errors="coerce"
            ).astype(float)

        # Alguns bancos (ex.: renda variável na B3) mandam o saldo líquido
        # zerado. Nesse caso usamos o primeiro valor positivo entre:
        # cotação x quantidade, valor disponível para resgate e valor bruto.
        df["balance_pluggy"] = df["balance"]

        valor_mercado = df["value"].fillna(0) * df["quantity"].fillna(0)

        candidatos = pd.concat(
            [
                df["balance"],
                valor_mercado,
                df["amountWithdrawal"],
                df["amount"]
            ],
            axis=1
        )
        candidatos = candidatos.where(candidatos > 0)

        df["balance"] = (
            candidatos.bfill(axis=1).iloc[:, 0].fillna(0)
        )

        for coluna in [
            "issueDate", "purchaseDate", "dueDate", "date",
            "gracePeriodDate"
        ]:
            df[coluna] = pd.to_datetime(
                df[coluna],
                errors="coerce",
                utc=True
            ).dt.date

        # Tesouro que a Pluggy marca como resgatado, mas que o banco ainda
        # mostra: estima o líquido pelo IR que a própria Pluggy informa.
        estimado = df.apply(_estimar_tesouro, axis=1)
        tem_estimativa = estimado.notna()
        df["saldo_estimado"] = tem_estimativa
        df["sem_cotacao"] = False
        df["cotacao_fechamento"] = float("nan")
        df["data_cotacao"] = None
        df["preco_medio"] = float("nan")
        df["rentabilidade"] = float("nan")
        df.loc[tem_estimativa, "balance"] = estimado[tem_estimativa]

        # Ações e fundos que a Pluggy zera: a posição vem do histórico de
        # operacoes_manuais.csv (compras, vendas e desdobramentos), de
        # POSICOES_MANUAIS ou das transações da Pluggy. Quantidade positiva
        # = ainda tem. Ação: saldo = quantidade x fechamento do último
        # pregão. Fundo: quantidade x cota (campo value). Sem preço, usa o
        # custo.
        manuais = _posicoes_manuais()
        precisa = (
            df["type"].isin(["EQUITY", "MUTUAL_FUND"])
            & (df["balance"] <= 0)
            & ~df["saldo_estimado"]
        )

        for idx in df.index[precisa]:
            tipo = df.at[idx, "type"]
            ticker = str(
                df.at[idx, "code"] or df.at[idx, "name"] or ""
            ).upper()

            posicao_op = (
                posicao_operacoes(ticker) if tipo == "EQUITY" else None
            )

            if posicao_op is not None:
                quantidade = posicao_op["quantidade"]
                custo = posicao_op["custo"]
            elif tipo == "EQUITY" and ticker in manuais:
                quantidade, preco_medio = manuais[ticker]
                custo = quantidade * preco_medio
            else:
                try:
                    transacoes = consultar_transacoes_investimento(
                        api_key,
                        df.at[idx, "id"]
                    )
                except Exception as erro:
                    erros.append(
                        f"{df.at[idx, 'banco']} {df.at[idx, 'name']}: "
                        f"transações indisponíveis ({erro})"
                    )
                    continue

                quantidade, custo = _posicao_por_transacoes(transacoes)

            if quantidade <= 0.001:
                continue

            preco = df.at[idx, "value"]
            tem_preco = pd.notna(preco) and preco > 0

            if tipo == "EQUITY":
                try:
                    cotacao, data_cotacao = _cotacao_fechamento(ticker)
                except Exception as erro:
                    cotacao, data_cotacao = None, None
                    erros.append(
                        f"Cotação de {ticker} indisponível, usando o "
                        f"custo ({erro})"
                    )

                if cotacao:
                    preco = cotacao
                    tem_preco = True
                    df.at[idx, "cotacao_fechamento"] = cotacao
                    df.at[idx, "data_cotacao"] = data_cotacao

            saldo = quantidade * preco if tem_preco else custo

            df.at[idx, "balance"] = saldo
            df.at[idx, "quantity"] = quantidade
            df.at[idx, "amountOriginal"] = custo
            df.at[idx, "saldo_estimado"] = True
            df.at[idx, "sem_cotacao"] = not tem_preco
            df.at[idx, "preco_medio"] = custo / quantidade

            if custo > 0:
                df.at[idx, "rentabilidade"] = (saldo / custo - 1) * 100

        # Esconde o que está zerado: sem saldo e sem valor aplicado.
        aplicado = df["amountOriginal"].fillna(df["amount"]).fillna(0)
        ativo = (df["balance"] > 0) | (aplicado > 0)
        df = df[ativo].reset_index(drop=True)

    return df, erros
