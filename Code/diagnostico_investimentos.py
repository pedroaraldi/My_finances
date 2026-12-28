"""Mostra o que a Pluggy devolve para cada investimento.

Uso (dentro da pasta Code):
    python diagnostico_investimentos.py            # so Tesouro
    python diagnostico_investimentos.py variavel   # tudo que nao e renda fixa
    python diagnostico_investimentos.py todos      # todos os investimentos

Para cada ativo imprime os campos numericos, os campos de texto e data e
as transacoes do endpoint /investments/{id}/transactions. Nos modos
tesouro e todos imprime tambem uma estimativa de valor bruto e liquido a
partir das compras e da taxa anual.

Nao grava nada e nao imprime credenciais.
"""
import sys
from collections import Counter
from datetime import date, datetime

import requests

from services.pluggy import (
    BASE_URL,
    autenticar,
    itens,
    consultar_investimentos
)

CAMPOS_EXTRAS = [
    "status", "date", "code", "isin", "number", "owner",
    "currencyCode", "issuer", "issueDate", "purchaseDate", "dueDate",
    "gracePeriodDate", "rateType", "ratePeriodicity",
    "couponPayment", "institution"
]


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


def para_data(texto):
    if not texto:
        return None
    try:
        return datetime.fromisoformat(
            str(texto).replace("Z", "+00:00")
        ).date()
    except ValueError:
        return None


def aliquota_ir(dias):
    if dias <= 180:
        return 0.225
    if dias <= 360:
        return 0.20
    if dias <= 720:
        return 0.175
    return 0.15


def estimar(transacoes, taxa_anual):
    hoje = date.today()
    taxa = (taxa_anual or 0) / 100
    aplicado = 0.0
    bruto = 0.0
    ir = 0.0

    for t in transacoes:
        tipo = str(t.get("type") or "").upper()
        quando = para_data(t.get("tradeDate") or t.get("date"))
        valor = abs(float(t.get("amount") or 0))

        if quando is None or valor == 0:
            continue

        if tipo == "BUY":
            sinal = 1
        elif tipo == "SELL":
            sinal = -1
        else:
            continue

        dias = (hoje - quando).days
        atual = valor * (1 + taxa) ** (dias / 365)
        lucro = atual - valor

        aplicado += sinal * valor
        bruto += sinal * atual
        ir += sinal * lucro * aliquota_ir(dias)

    return aplicado, bruto, ir


def selecionado(inv, modo):
    if modo == "todos":
        return True
    if modo == "variavel":
        return inv.get("type") != "FIXED_INCOME"
    return "tesouro" in (inv.get("name") or "").lower()


def resumo(investimentos):
    contagem = Counter()
    zerados = Counter()

    for inv in investimentos:
        chave = f"{inv.get('type')} / {inv.get('subtype')}"
        contagem[chave] += 1

        sem_saldo = not (inv.get("balance") or 0)
        sem_aplicado = not (inv.get("amountOriginal") or 0)

        if sem_saldo and sem_aplicado:
            zerados[chave] += 1

    print("   resumo por tipo (total / com saldo e aplicado zerados):")
    for chave, total in sorted(contagem.items()):
        print(f"     {chave}: {total} / {zerados[chave]}")


def main():
    modo = sys.argv[1].lower() if len(sys.argv) > 1 else "tesouro"
    api_key = autenticar()
    achou = False

    for banco, item_id in itens().items():
        if not item_id:
            print(f"[{banco}] sem item configurado no .env")
            continue

        try:
            investimentos = consultar_investimentos(api_key, item_id)
        except Exception as erro:
            print(f"[{banco}] erro ao consultar: {erro}")
            continue

        print(f"[{banco}] {len(investimentos)} investimentos retornados")
        resumo(investimentos)

        for inv in investimentos:
            nome = inv.get("name") or ""

            if not selecionado(inv, modo):
                continue

            achou = True
            print()
            print("==", banco, "|", nome)
            print("   type/subtype:", inv.get("type"), "/", inv.get("subtype"))

            for campo, valor in inv.items():
                eh_numero = (
                    isinstance(valor, (int, float))
                    and not isinstance(valor, bool)
                )
                if eh_numero:
                    print(f"   {campo}: {valor}")

            print("   -- texto e datas --")
            for campo in CAMPOS_EXTRAS:
                print(f"   {campo}: {inv.get(campo)}")

            print("   chaves devolvidas:", sorted(inv.keys()))
            print("   metadata:", inv.get("metadata"))

            try:
                transacoes = consultar_transacoes_investimento(
                    api_key,
                    inv.get("id")
                )
            except Exception as erro:
                print(f"   transacoes: erro ao consultar: {erro}")
                continue

            print(f"   -- {len(transacoes)} transacoes --")
            for t in transacoes:
                print(
                    "   ",
                    t.get("tradeDate") or t.get("date"),
                    t.get("type"),
                    t.get("movementType"),
                    "valor:", t.get("amount"),
                    "qtd:", t.get("quantity"),
                    "|", t.get("description")
                )

            if transacoes and modo != "variavel":
                aplicado, bruto, ir = estimar(
                    transacoes,
                    inv.get("fixedAnnualRate") or inv.get("rate")
                )
                print("   -- estimativa pela taxa anual --")
                print(f"   aplicado (compras): {aplicado:,.2f}")
                print(f"   bruto estimado:     {bruto:,.2f}")
                print(f"   IR estimado:        {ir:,.2f}")
                print(f"   liquido estimado:   {bruto - ir:,.2f}")
                print("   (sem tarifa de custodia da B3)")

    if not achou:
        print()
        print(f"Nenhum investimento encontrado no modo '{modo}'.")
        print("Modos: tesouro, variavel, todos")


if __name__ == "__main__":
    main()
