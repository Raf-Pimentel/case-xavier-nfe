"""Conferência: cada pedido de lojista deveria ter uma nota de venda.

É aqui que se prova que nenhuma nota ficou de fora. O cruzamento usa o número do
pedido que o marketplace coloca em cada item da nota (campo xPed).
"""
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .base import Base
from .chave import ler_chave
from .classificacao import VENDA


@dataclass
class Pedido:
    pedido: str
    cnpj_lojista: str
    valor: float
    data: datetime
    status: str          # entregue, em_transito ou cancelado
    dispensado: bool     # lojista dispensado de emitir nota (pessoa física, alguns MEI)


@dataclass
class Pendencia:
    tipo: str
    cnpj: str
    referencia: str
    detalhe: str


@dataclass
class Resultado:
    pendencias: list[Pendencia] = field(default_factory=list)
    aguardando: list[str] = field(default_factory=list)
    resumo: dict = field(default_factory=dict)


def reais(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ler_pedidos(caminho) -> list[Pedido]:
    with open(caminho, newline="", encoding="utf-8") as f:
        return [Pedido(l["pedido"], l["cnpj_lojista"], float(l["valor"]),
                       datetime.fromisoformat(l["data"]), l["status"],
                       l["dispensado"].strip().lower() == "sim")
                for l in csv.DictReader(f)]


def conferir(base: Base, pedidos: list[Pedido], agora: datetime,
             prazo: timedelta = timedelta(hours=1), raiz_logistica: str | None = None,
             inutilizadas: list[tuple[str, int, int, int]] = ()) -> Resultado:
    """inutilizadas: faixas (cnpj, série, de, até) que o lojista inutilizou na SEFAZ."""
    r = Resultado()
    notas = base.notas()
    vendas = [n for n in notas if n["tipo"] == VENDA]
    por_pedido: dict[str, list] = {}
    for n in vendas:
        for p in json.loads(n["pedidos"]):
            por_pedido.setdefault(p, []).append(n)

    conhecidos = {p.pedido for p in pedidos}
    esperados = com_nota = 0
    for p in pedidos:
        if p.status == "cancelado" or p.dispensado:
            continue
        esperados += 1
        ativas = [n for n in por_pedido.get(p.pedido, []) if not n["cancelada"]]
        canceladas = [n for n in por_pedido.get(p.pedido, []) if n["cancelada"]]
        if ativas:
            com_nota += 1
            total = sum(n["valor_total"] for n in ativas)
            if abs(total - p.valor) > 0.01:
                r.pendencias.append(Pendencia(
                    "valor_divergente", p.cnpj_lojista, p.pedido,
                    f"pedido de {reais(p.valor)}, nota de {reais(total)}"))
        elif canceladas and p.status == "entregue":
            r.pendencias.append(Pendencia(
                "cancelada_com_pedido_entregue", p.cnpj_lojista, p.pedido,
                f"nota {canceladas[0]['chave']} cancelada, mas o pedido consta como entregue"))
        elif agora - p.data > prazo:
            horas = (agora - p.data).total_seconds() / 3600
            r.pendencias.append(Pendencia(
                "pedido_sem_nota", p.cnpj_lojista, p.pedido,
                f"sem nota há {horas:.1f} h".replace(".", ",")))
        else:
            r.aguardando.append(p.pedido)

    for n in vendas:
        sem_pedido = [x for x in json.loads(n["pedidos"]) if x not in conhecidos]
        if sem_pedido or not json.loads(n["pedidos"]):
            r.pendencias.append(Pendencia(
                "venda_sem_pedido", n["cnpj_emitente"], n["chave"],
                f"pedido {', '.join(sem_pedido) or 'não informado'} não está na lista"))

    r.pendencias += _falhas_de_numeracao(notas, inutilizadas)
    esperados -= len(r.aguardando)  # quem ainda está no prazo não entra na conta

    cobertura = None
    if raiz_logistica and vendas:
        com_logistica = sum(1 for n in vendas if (n["transportadora"] or "")[:8] == raiz_logistica)
        cobertura = round(100 * com_logistica / len(vendas), 1)
    r.resumo = {
        "Notas na base": len(notas),
        "Notas de venda": len(vendas),
        "Pedidos que já deveriam ter nota": esperados,
        "Pedidos com nota": com_nota,
        "Pedidos com nota (%)": round(100 * com_nota / esperados, 1) if esperados else None,
        "Vendas com a logística do marketplace como transportadora (%)": cobertura,
        "Último repasse recebido": base.ultimo_recebimento(),
    }
    return r


def _falhas_de_numeracao(notas, inutilizadas) -> list[Pendencia]:
    """Números pulados na série de um emitente.

    No Full, cada venda cita o retorno simbólico, que tem o número anterior na mesma
    série. Esse retorno pode não ser repassado, então um número citado por outra nota
    não conta como falta.
    """
    presentes: dict[tuple, set[int]] = {}
    citados: dict[tuple, set[int]] = {}
    for n in notas:
        presentes.setdefault((n["cnpj_emitente"], n["serie"]), set()).add(n["numero"])
        for ref in json.loads(n["referencias"]):
            try:
                c = ler_chave(ref)
            except ValueError:
                continue
            citados.setdefault((c.cnpj, c.serie), set()).add(c.numero)
    faltas = []
    for (cnpj, serie), numeros in sorted(presentes.items()):
        livres = set(range(min(numeros), max(numeros) + 1)) - numeros - citados.get((cnpj, serie), set())
        for c, s, de, ate in inutilizadas:
            if c == cnpj and s == serie:
                livres -= set(range(de, ate + 1))
        for numero in sorted(livres):
            faltas.append(Pendencia("numeracao_com_falta", cnpj, f"série {serie}, nº {numero}",
                                    "número pulado sem nota recebida nem inutilização"))
    return faltas
