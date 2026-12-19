import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import exemplos
from .base import Base
from .conferencia import conferir, ler_pedidos
from .repasse import receber, servidor

NOMES = {
    "pedido_sem_nota": "Pedido sem nota depois do prazo",
    "valor_divergente": "Valor da nota diferente do pedido",
    "cancelada_com_pedido_entregue": "Nota cancelada com pedido entregue",
    "venda_sem_pedido": "Nota de venda sem pedido na lista",
    "numeracao_com_falta": "Número pulado na série do lojista",
}


def mostrar(resultado, confirmacoes=None):
    if confirmacoes:
        print("\nREPASSE")
        for status, qtd in Counter(c.status for _, c in confirmacoes).items():
            print(f"  {status}: {qtd}")
        for nome, c in confirmacoes:
            if c.status != "aceita":
                print(f"  - {nome}: {c.status}{f' ({c.motivo})' if c.motivo else ''}")

    print("\nRESUMO")
    for chave, valor in resultado.resumo.items():
        print(f"  {chave}: {valor}")

    print("\nPENDÊNCIAS PARA O MARKETPLACE")
    if not resultado.pendencias:
        print("  nenhuma")
    for tipo in NOMES:
        grupo = [p for p in resultado.pendencias if p.tipo == tipo]
        if grupo:
            print(f"  {NOMES[tipo]}:")
            for p in grupo:
                print(f"    - {p.referencia} | lojista {p.cnpj} | {p.detalhe}")
    if resultado.aguardando:
        print(f"\nAINDA NO PRAZO: {', '.join(resultado.aguardando)}")


def demo():
    print("Simulação de um dia de piloto (18/12/2026, conferência às 18h).")
    print("O marketplace repassa as notas que leu do Ambiente Nacional; a Xavier valida,")
    print("guarda e confere com a lista de pedidos.")
    repasse, linhas = exemplos.cenario()
    base = Base()
    confirmacoes = [(nome, receber(base, xml, exemplos.AGORA)) for nome, xml in repasse]
    tmp = Path("/tmp/xavier-pedidos.csv")
    import csv
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)
    resultado = conferir(base, ler_pedidos(tmp), exemplos.AGORA,
                         raiz_logistica=exemplos.LOGISTICA[:8])
    mostrar(resultado, confirmacoes)


def main():
    p = argparse.ArgumentParser(prog="xavier-nfe", description="Protótipo do case NF-e da Xavier")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("demo", help="roda o cenário de exemplo de ponta a ponta")

    c = s.add_parser("exemplos", help="gera as notas fictícias e o pedidos.csv")
    c.add_argument("pasta", type=Path, nargs="?", default=Path("exemplos"))

    c = s.add_parser("receber", help="recebe os XMLs de uma pasta, como se fosse o repasse")
    c.add_argument("pasta", type=Path)
    c.add_argument("--db", default="xavier.db")

    c = s.add_parser("conferir", help="confere as notas da base com a lista de pedidos")
    c.add_argument("pedidos", type=Path)
    c.add_argument("--db", default="xavier.db")
    c.add_argument("--agora", help="momento da conferência (ISO), padrão: agora")
    c.add_argument("--prazo-min", type=int, default=60)
    c.add_argument("--raiz-logistica", help="8 primeiros dígitos do CNPJ da logística do marketplace")

    c = s.add_parser("servidor", help="sobe o endpoint que recebe o repasse")
    c.add_argument("--db", default="xavier.db")
    c.add_argument("--porta", type=int, default=8080)

    a = p.parse_args()
    if a.cmd == "demo":
        demo()
    elif a.cmd == "exemplos":
        exemplos.gerar(a.pasta)
        print(f"Exemplos gerados em {a.pasta}/")
    elif a.cmd == "receber":
        base = Base(a.db)
        for arquivo in sorted(a.pasta.glob("*.xml")):
            c = receber(base, arquivo.read_bytes())
            print(f"{arquivo.name}: {c.status}{f' ({c.motivo})' if c.motivo else ''}")
    elif a.cmd == "conferir":
        agora = datetime.fromisoformat(a.agora) if a.agora else datetime.now(timezone.utc)
        resultado = conferir(Base(a.db), ler_pedidos(a.pedidos), agora,
                             timedelta(minutes=a.prazo_min), a.raiz_logistica)
        mostrar(resultado)
    elif a.cmd == "servidor":
        print(f"Recebendo notas em http://127.0.0.1:{a.porta}/notas")
        servidor(Base(a.db), a.porta).serve_forever()


if __name__ == "__main__":
    main()
