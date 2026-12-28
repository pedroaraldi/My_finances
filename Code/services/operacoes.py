import os
from datetime import date, datetime
from pathlib import Path

ARQUIVO_PADRAO = (
    Path(__file__).resolve().parent.parent / "operacoes_manuais.csv"
)


def _caminho():
    return Path(os.getenv("OPERACOES_ARQUIVO") or ARQUIVO_PADRAO)


def _data(texto):
    texto = texto.strip()

    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue

    raise ValueError(texto)


def _ler():
    """Lê operacoes_manuais.csv.

    Colunas: ticker;tipo;quantidade;preco;data
    tipo: C (compra), V (venda) ou D (desdobramento; o fator vai na
    coluna quantidade, ex.: 2 para um desdobramento de 2:1).
    Aceita ';' ou ',' como separador e data AAAA-MM-DD ou DD/MM/AAAA.
    Linhas que começam com # são ignoradas.
    """
    caminho = _caminho()

    if not caminho.exists():
        return {}

    operacoes = {}
    linhas = caminho.read_text(encoding="utf-8-sig").splitlines()

    for ordem, linha in enumerate(linhas):
        linha = linha.strip()

        if not linha or linha.startswith("#"):
            continue

        separador = ";" if ";" in linha else ","
        campos = [c.strip() for c in linha.split(separador)]

        if len(campos) < 5 or campos[0].lower() == "ticker":
            continue

        ticker, tipo, quantidade, preco, data = campos[:5]
        tipo = tipo.upper()[:1]

        if tipo not in ("C", "V", "D"):
            continue

        try:
            q = float(quantidade.replace(",", "."))
            p = float(preco.replace(",", ".")) if preco else 0.0
            dia = _data(data)
        except ValueError:
            continue

        operacoes.setdefault(ticker.upper(), []).append(
            (dia, ordem, tipo, q, p)
        )

    return operacoes


def posicao_operacoes(ticker):
    """Posição atual de um ticker a partir do histórico manual.

    Custo médio ponderado: a venda baixa quantidade e custo na mesma
    proporção, e o desdobramento só multiplica a quantidade. A data
    média é ponderada pelo custo que ainda resta na posição. Taxas de
    corretagem e B3 não entram.
    Retorna None se o ticker não está no arquivo.
    """
    operacoes = _ler().get(str(ticker).upper())

    if not operacoes:
        return None

    quantidade = 0.0
    custo = 0.0
    peso_data = 0.0
    lucro = 0.0

    for dia, _, tipo, q, preco in sorted(operacoes):
        if tipo == "D":
            quantidade *= q
        elif tipo == "C":
            valor = q * preco
            quantidade += q
            custo += valor
            peso_data += dia.toordinal() * valor
        elif quantidade > 0:
            q = min(q, quantidade)
            fracao = q / quantidade
            lucro += q * preco - custo * fracao
            custo -= custo * fracao
            peso_data -= peso_data * fracao
            quantidade -= q

    if quantidade <= 0.001:
        return {
            "quantidade": 0.0,
            "custo": 0.0,
            "preco_medio": None,
            "data_media": None,
            "lucro_realizado": lucro
        }

    return {
        "quantidade": quantidade,
        "custo": custo,
        "preco_medio": custo / quantidade,
        "data_media": (
            date.fromordinal(round(peso_data / custo))
            if custo > 0 else None
        ),
        "lucro_realizado": lucro
    }
