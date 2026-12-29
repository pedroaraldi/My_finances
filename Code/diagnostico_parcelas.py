"""Diagnóstico: como uma compra parcelada chega da API da Pluggy.

Só leitura. Não altera o banco nem o app.

Uso (dentro da pasta Code):
    python diagnostico_parcelas.py            # procura hmqwtq3rsj
    python diagnostico_parcelas.py outro_texto

O texto é comparado sem maiúsculas, espaços e símbolos, então
"AIRBNB * Hmqwtq3rsj" casa com "hmqwtq3rsj".

Saída completa em diagnostico_saida.json (não suba esse arquivo, ele
terá dados financeiros).
"""
import json
import re
import sys

import requests

from services.pluggy import (
    BASE_URL,
    autenticar,
    consultar_contas,
    consultar_transacoes,
    itens
)

TERMO_PADRAO = "hmqwtq3rsj"
DESDE = "2026-08-01"


def limpar(texto):
    return re.sub(r"[^a-z0-9]", "", str(texto or "").lower())


def transacoes_v1(api_key, account_id):
    resultados = []
    pagina = 1

    while pagina <= 50:
        resposta = requests.get(
            f"{BASE_URL}/transactions",
            headers={"X-API-KEY": api_key},
            params={
                "accountId": account_id,
                "from": DESDE,
                "pageSize": 500,
                "page": pagina
            },
            timeout=60
        )
        resposta.raise_for_status()
        dados = resposta.json()
        resultados.extend(dados.get("results", []))

        if pagina >= (dados.get("totalPages") or 1):
            break

        pagina += 1

    return resultados


def faturas(api_key, account_id):
    resposta = requests.get(
        f"{BASE_URL}/bills",
        headers={"X-API-KEY": api_key},
        params={"accountId": account_id, "pageSize": 100},
        timeout=60
    )
    resposta.raise_for_status()
    return resposta.json().get("results", [])


def linha(t):
    meta = t.get("creditCardMetadata") or {}
    return {
        "id": t.get("id"),
        "date": t.get("date"),
        "description": t.get("description"),
        "amount": t.get("amount"),
        "status": t.get("status"),
        "type": t.get("type"),
        "parcela": (
            f"{meta.get('installmentNumber')}/"
            f"{meta.get('totalInstallments')}"
        ),
        "purchaseDate": meta.get("purchaseDate"),
        "billId": meta.get("billId"),
        "totalAmount": meta.get("totalAmount")
    }


def imprimir_tabela(titulo, transacoes):
    print(f"\n=== {titulo} ({len(transacoes)}) ===")

    for t in sorted(transacoes, key=lambda x: str(x.get("date"))):
        r = linha(t)
        print(
            f"{str(r['date'])[:19]:19} | {str(r['amount']):>10} | "
            f"parc {r['parcela']:>5} | {str(r['status']):7} | "
            f"compra {str(r['purchaseDate'])[:10]:10} | "
            f"bill {str(r['billId'])[:8]:8} | {r['description']}"
        )
        print(f"   id: {r['id']}")


def main():
    termo = limpar(sys.argv[1]) if len(sys.argv) > 1 else TERMO_PADRAO
    api_key = autenticar()
    saida = {"termo": termo, "contas": []}

    for banco, item_id in itens().items():
        if not item_id:
            continue

        for conta in consultar_contas(api_key, item_id):
            if conta.get("type") != "CREDIT":
                continue

            account_id = conta["id"]
            print(
                f"\n##### {banco} · {conta.get('name')} "
                f"(account {account_id})"
            )
            credito = conta.get("creditData") or {}
            print(
                "fechamento:", credito.get("balanceCloseDate"),
                "| vencimento:", credito.get("balanceDueDate")
            )

            v2 = consultar_transacoes(api_key, account_id)

            try:
                v1 = transacoes_v1(api_key, account_id)
            except Exception as erro:
                v1 = []
                print(f"(v1 indisponível: {erro})")

            try:
                bills = faturas(api_key, account_id)
            except Exception as erro:
                bills = []
                print(f"(faturas indisponíveis: {erro})")

            alvo_v2 = [
                t for t in v2 if termo in limpar(t.get("description"))
            ]
            alvo_v1 = [
                t for t in v1 if termo in limpar(t.get("description"))
            ]
            airbnb_v2 = [
                t for t in v2 if "airbnb" in limpar(t.get("description"))
            ]

            imprimir_tabela(f"v2 (usado pelo app) com '{termo}'", alvo_v2)
            imprimir_tabela(f"v1 com '{termo}'", alvo_v1)
            imprimir_tabela("v2 com 'airbnb' (contexto)", airbnb_v2)

            print(f"\n=== faturas ({len(bills)}) ===")
            for b in sorted(bills, key=lambda x: str(x.get("dueDate"))):
                print(
                    f"{str(b.get('id'))[:8]:8} | venc "
                    f"{str(b.get('dueDate'))[:10]} | total "
                    f"{b.get('totalAmount')}"
                )

            saida["contas"].append({
                "banco": banco,
                "account_id": account_id,
                "creditData": credito,
                "v2_alvo_cru": alvo_v2,
                "v1_alvo_cru": alvo_v1,
                "v2_airbnb_cru": airbnb_v2,
                "faturas": bills
            })

    with open("diagnostico_saida.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2, default=str)

    print("\nJSON completo salvo em diagnostico_saida.json")


if __name__ == "__main__":
    main()
