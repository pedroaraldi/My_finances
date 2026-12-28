import os
from datetime import date

import pandas as pd
import streamlit as st

from services.operacoes import posicao_operacoes
from services.pluggy import (
    autenticar,
    consultar_transacoes_investimento
)


def _datas_manuais():
    """Lê DATAS_MANUAIS do .env: TICKER:AAAA-MM-DD, separados por ';'.

    Exemplo: DATAS_MANUAIS=WEGE3:2023-05-10;BBAS3:2026-10-27
    Serve para ativos cuja compra não aparece no histórico da Pluggy.
    """
    datas = {}

    for parte in os.getenv("DATAS_MANUAIS", "").split(";"):
        campos = [c.strip() for c in parte.split(":")]

        if len(campos) != 2 or not campos[0]:
            continue

        try:
            datas[campos[0].upper()] = date.fromisoformat(campos[1])
        except ValueError:
            continue

    return datas


def _data_media_compra(transacoes):
    """Data média das compras (BUY), ponderada pelo valor aplicado."""
    compras = []

    for t in transacoes:
        if str(t.get("type") or "").upper() != "BUY":
            continue

        momento = pd.to_datetime(
            t.get("tradeDate") or t.get("date"),
            errors="coerce",
            utc=True
        )

        if pd.isna(momento):
            continue

        valor = abs(float(t.get("amount") or 0))
        compras.append((momento.date(), valor))

    if not compras:
        return None

    total = sum(valor for _, valor in compras)

    if total <= 0:
        return min(dia for dia, _ in compras)

    ordinal = sum(dia.toordinal() * valor for dia, valor in compras) / total

    return date.fromordinal(round(ordinal))


@st.cache_data(ttl=3600, show_spinner=False)
def datas_de_compra(ids):
    api_key = autenticar()
    resultado = {}

    for investimento_id in ids:
        try:
            transacoes = consultar_transacoes_investimento(
                api_key,
                investimento_id
            )
        except Exception:
            continue

        data = _data_media_compra(transacoes)

        if data:
            resultado[investimento_id] = data

    return resultado


def adicionar_data_compra(inv):
    """Adiciona a coluna data_compra.

    Ordem: operacoes_manuais.csv, DATAS_MANUAIS, purchaseDate da Pluggy
    e, por último, as transações de compra.
    """
    inv = inv.copy()
    manuais = _datas_manuais()

    faltando = tuple(
        inv.loc[inv["purchaseDate"].isna(), "id"]
    )
    consultadas = datas_de_compra(faltando) if faltando else {}

    def escolher(linha):
        ticker = str(linha["code"] or linha["name"] or "").upper()

        posicao = posicao_operacoes(ticker)

        if posicao and posicao["data_media"]:
            return posicao["data_media"]

        if ticker in manuais:
            return manuais[ticker]

        if pd.notna(linha["purchaseDate"]):
            return linha["purchaseDate"]

        return consultadas.get(linha["id"])

    inv["data_compra"] = [escolher(linha) for _, linha in inv.iterrows()]

    return inv
