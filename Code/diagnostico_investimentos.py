"""Mostra os campos numericos que a Pluggy devolve para cada investimento.

Uso (dentro da pasta Code):
    python diagnostico_investimentos.py            # so Tesouro
    python diagnostico_investimentos.py todos      # todos os investimentos

Nao grava nada e nao imprime credenciais.
"""
import sys

from services.pluggy import autenticar, itens, consultar_investimentos


def main():
    mostrar_todos = len(sys.argv) > 1 and sys.argv[1].lower() == "todos"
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

        for inv in investimentos:
            nome = inv.get("name") or ""

            if not mostrar_todos and "tesouro" not in nome.lower():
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

            print("   metadata:", inv.get("metadata"))

    if not achou:
        print()
        print("Nenhum investimento com 'tesouro' no nome.")
        print("Rode com 'todos' para listar tudo:")
        print("    python diagnostico_investimentos.py todos")


if __name__ == "__main__":
    main()
