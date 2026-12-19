"""Leitura do XML da NF-e: só o que a Xavier precisa para conferir e apurar."""
from dataclasses import dataclass, field

from lxml import etree

from .chave import Chave, ler_chave

NS = "http://www.portalfiscal.inf.br/nfe"
DS = "http://www.w3.org/2000/09/xmldsig#"
N = {"n": NS, "ds": DS}


class DocumentoInvalido(ValueError):
    pass


@dataclass
class Item:
    numero: int
    codigo: str
    descricao: str
    ncm: str
    cfop: str
    valor: str
    pedido: str | None
    impostos: dict  # {"ICMS": {"ICMS00.pICMS": "12.0000", ...}, "IBSCBS": {...}}


@dataclass
class Nota:
    chave: Chave
    tp_nf: str              # 0 = entrada, 1 = saída
    fin_nfe: str            # 1 = normal, 4 = devolução
    nat_op: str
    autorizada_em: str
    valor_total: str
    transportadora: str | None
    intermediador: str | None
    external_id: str | None  # campo de observação que alguns marketplaces usam para dizer o tipo
    referencias: list[str]   # chaves de outras notas citadas (ex.: o retorno simbólico)
    itens: list[Item] = field(default_factory=list)

    @property
    def pedidos(self) -> list[str]:
        return sorted({i.pedido for i in self.itens if i.pedido})

    @property
    def cfop(self) -> str:
        return self.itens[0].cfop if self.itens else ""


@dataclass
class Evento:
    chave: Chave
    tipo: str        # 110111 = cancelamento, 110110 = carta de correção
    sequencia: int


def abrir(xml: bytes):
    """Abre o XML sem resolver entidades nem buscar nada na rede."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                             remove_blank_text=False)
    try:
        raiz = etree.fromstring(xml, parser)
    except etree.XMLSyntaxError as e:
        raise DocumentoInvalido(f"XML malformado: {e}") from e
    if raiz.getroottree().docinfo.doctype:
        raise DocumentoInvalido("XML com DTD não é aceito")
    return raiz


def _txt(no, caminho, obrigatorio=True):
    valor = no.findtext(caminho, namespaces=N)
    if valor is None and obrigatorio:
        raise DocumentoInvalido(f"campo ausente: {caminho}")
    return valor


def _folhas(no, prefixo=""):
    for filho in no:
        if not isinstance(filho.tag, str):
            continue
        nome = prefixo + etree.QName(filho).localname
        if len(filho):
            yield from _folhas(filho, nome + ".")
        else:
            yield nome, filho.text or ""


def ler(xml: bytes) -> Nota | Evento:
    raiz = abrir(xml)
    tipo = etree.QName(raiz).localname
    try:
        if tipo == "nfeProc":
            return ler_nota(raiz)
        if tipo == "procEventoNFe":
            return ler_evento(raiz)
    except DocumentoInvalido:
        raise
    except ValueError as e:
        raise DocumentoInvalido(str(e)) from e
    raise DocumentoInvalido(f"documento não suportado: {tipo}")


def ler_nota(raiz) -> Nota:
    inf = raiz.find("n:NFe/n:infNFe", N)
    prot = raiz.find("n:protNFe/n:infProt", N)
    if inf is None or prot is None:
        raise DocumentoInvalido("NF-e sem protocolo de autorização")
    chave = ler_chave(_txt(prot, "n:chNFe"))
    emitente = _txt(inf, "n:emit/n:CNPJ", False) or (_txt(inf, "n:emit/n:CPF") or "").zfill(14)
    if emitente != chave.cnpj:
        raise DocumentoInvalido("CNPJ do emitente diferente do que está na chave")

    obs = inf.find("n:infAdic/n:obsCont[@xCampo='external_id']", N)
    itens = []
    for det in inf.findall("n:det", N):
        imposto = det.find("n:imposto", N)
        itens.append(Item(
            numero=int(det.get("nItem")),
            codigo=_txt(det, "n:prod/n:cProd"),
            descricao=_txt(det, "n:prod/n:xProd"),
            ncm=_txt(det, "n:prod/n:NCM"),
            cfop=_txt(det, "n:prod/n:CFOP"),
            valor=_txt(det, "n:prod/n:vProd"),
            pedido=_txt(det, "n:prod/n:xPed", False),
            impostos={etree.QName(t).localname: dict(_folhas(t))
                      for t in (imposto if imposto is not None else [])
                      if isinstance(t.tag, str) and len(t)},
        ))
    return Nota(
        chave=chave,
        tp_nf=_txt(inf, "n:ide/n:tpNF"),
        fin_nfe=_txt(inf, "n:ide/n:finNFe"),
        nat_op=_txt(inf, "n:ide/n:natOp"),
        autorizada_em=_txt(prot, "n:dhRecbto"),
        valor_total=_txt(inf, "n:total/n:ICMSTot/n:vNF"),
        transportadora=_txt(inf, "n:transp/n:transporta/n:CNPJ", False),
        intermediador=_txt(inf, "n:infIntermed/n:CNPJ", False),
        external_id=obs.findtext("n:xTexto", namespaces=N) if obs is not None else None,
        referencias=[r.text for r in inf.findall("n:ide/n:NFref/n:refNFe", N)],
        itens=itens,
    )


def ler_evento(raiz) -> Evento:
    inf = raiz.find("n:evento/n:infEvento", N)
    if inf is None:
        raise DocumentoInvalido("evento sem infEvento")
    c_stat = _txt(raiz, "n:retEvento/n:infEvento/n:cStat")
    if c_stat not in {"135", "136", "155"}:
        raise DocumentoInvalido(f"evento não registrado na SEFAZ (cStat {c_stat})")
    return Evento(ler_chave(_txt(inf, "n:chNFe")), _txt(inf, "n:tpEvento"),
                  int(_txt(inf, "n:nSeqEvento")))
