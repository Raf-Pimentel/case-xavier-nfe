"""Separa o que é venda do resto.

No Full, uma venda vem acompanhada de um retorno simbólico, e o estoque vai para o
centro de distribuição por remessa. Só a venda entra como receita na apuração.
"""
from .documento import Nota

VENDA, RETORNO, REMESSA, DEVOLUCAO, OUTRA = (
    "venda", "retorno_simbolico", "remessa", "devolucao", "outra")

CFOP_VENDA = {"5101", "5102", "5103", "5104", "5106", "5403", "5405",
              "6101", "6102", "6103", "6104", "6106", "6107", "6108", "6403", "6404"}
CFOP_REMESSA = {"5905", "6905", "5934", "6934"}
CFOP_RETORNO = {"1906", "2906", "1907", "2907", "5906", "6906", "5907", "6907"}
CFOP_DEVOLUCAO = {"1201", "1202", "2201", "2202", "1411", "2411"}


def classificar(nota: Nota) -> str:
    # 1. O próprio marketplace às vezes diz o tipo (na nota real veio "VENDA-sale").
    if nota.external_id:
        rotulo = nota.external_id.lower()
        if "sale" in rotulo or rotulo.startswith("venda"):
            return VENDA
        if "symbolic" in rotulo or "simbolico" in rotulo:
            return RETORNO
        if "inbound" in rotulo or "remessa" in rotulo:
            return REMESSA
        if "devolution" in rotulo or "devolucao" in rotulo:
            return DEVOLUCAO
    # 2. Senão, vai pela finalidade e pelo CFOP do primeiro item.
    if nota.fin_nfe == "4" or nota.cfop in CFOP_DEVOLUCAO:
        return DEVOLUCAO
    if nota.cfop in CFOP_RETORNO:
        return RETORNO
    if nota.cfop in CFOP_REMESSA:
        return REMESSA
    if nota.tp_nf == "1" and nota.cfop in CFOP_VENDA:
        return VENDA
    return OUTRA
