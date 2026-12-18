import calendar
from datetime import date


def ocorrencias_mes(provisoes, ano, mes):
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    ocorrencias = []

    for p in provisoes:
        if p["recorrencia"] == "Mensal":
            inicio = date.fromisoformat(p["inicio"])

            if (ano, mes) < (inicio.year, inicio.month):
                continue

            dia = min(p["dia"] or 1, ultimo_dia)
            data = date(ano, mes, dia)
        else:
            data = date.fromisoformat(p["data"])

            if (data.year, data.month) != (ano, mes):
                continue

        ocorrencias.append({
            "id": p["id"],
            "data": data,
            "descricao": p["descricao"],
            "tipo": p["tipo"],
            "valor": p["valor"],
            "categoria": p["categoria"],
            "subcategoria": p["subcategoria"],
            "origem": (
                "Reembolso"
                if p["origem_transacao_id"]
                else "Manual"
            )
        })

    return sorted(ocorrencias, key=lambda o: o["data"])


def proximas(provisoes, hoje, meses=3):
    itens = []
    ano, mes = hoje.year, hoje.month

    for _ in range(meses + 1):
        itens += [
            o for o in ocorrencias_mes(provisoes, ano, mes)
            if o["data"] > hoje
        ]
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1

    return sorted(itens, key=lambda o: o["data"])
