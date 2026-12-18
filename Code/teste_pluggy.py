import os
import requests
from dotenv import load_dotenv

load_dotenv()

# Autenticar na Pluggy
response = requests.post(
    "https://api.pluggy.ai/auth",
    json={
        "clientId": os.getenv("PLUGGY_CLIENT_ID"),
        "clientSecret": os.getenv("PLUGGY_CLIENT_SECRET")
    },
    timeout=30
)

response.raise_for_status()
api_key = response.json()["apiKey"]

headers = {"X-API-KEY": api_key}

# Bancos conectados
bancos = {
    "Nubank": os.getenv("PLUGGY_ITEM_NUBANK"),
    "Inter": os.getenv("PLUGGY_ITEM_INTER")
}

# Consultar contas
for banco, item_id in bancos.items():

    print(f"\n===== {banco} =====")

    response = requests.get(
        "https://api.pluggy.ai/accounts",
        headers=headers,
        params={"itemId": item_id},
        timeout=30
    )

    response.raise_for_status()
    contas = response.json().get("results", [])

    print(f"Contas encontradas: {len(contas)}")

for conta in contas:
    print(f"\nConta: {conta.get('type')}")

    account_id = conta.get("id")

    resposta = requests.get(
        "https://api.pluggy.ai/v2/transactions",
        headers=headers,
        params={
            "accountId": account_id,
        },
        timeout=30
    )

    resposta.raise_for_status()

    transacoes = resposta.json().get("results", [])

    print(f"Transações retornadas: {len(transacoes)}")

    for t in transacoes:
        print(
            t.get("date"),
            "|",
            t.get("description"),
            "| R$",
            t.get("amount")
        )