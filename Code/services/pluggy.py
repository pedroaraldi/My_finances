import os
import requests
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://api.pluggy.ai"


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

        from urllib.parse import parse_qs, urlparse

        cursor = parse_qs(
            urlparse(proxima).query
        ).get("after", [None])[0]

        if not cursor:
            break

    return transacoes


@st.cache_data(ttl=3600, show_spinner=False)
def carregar_transacoes():
    api_key = autenticar()
    registros = []

    bancos = {
        "Nubank": os.getenv("PLUGGY_ITEM_NUBANK"),
        "Inter": os.getenv("PLUGGY_ITEM_INTER")
    }

    for banco, item_id in bancos.items():
        if not item_id:
            continue

        contas = consultar_contas(api_key, item_id)

        for conta in contas:
            account_id = conta.get("id")

            if not account_id:
                continue

            transacoes = consultar_transacoes(
                api_key,
                account_id
            )

            for t in transacoes:
                registros.append({
                    "id": t.get("id"),
                    "data": t.get("date"),
                    "descricao": t.get("description"),
                    "valor": t.get("amount"),
                    "categoria_pluggy": t.get("category"),
                    "banco": banco,
                    "conta": conta.get("type"),
                    "account_id": account_id
                })

    df = pd.DataFrame(registros)

    if not df.empty:
        df["data"] = pd.to_datetime(
            df["data"],
            errors="coerce",
            utc=True
        ).dt.date

        df["valor"] = pd.to_numeric(
            df["valor"],
            errors="coerce"
        ).fillna(0)

        df = df.drop_duplicates(subset=["id"])

    return df
