"""Gera notas fictícias assinadas e uma lista de pedidos com problemas de propósito.

A estrutura das notas segue a de uma venda real do Full (mesmos grupos e campos),
mas todos os nomes, CNPJs e valores são inventados. As notas são assinadas com um
certificado de teste, então a validação roda de verdade.
"""
import base64
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from lxml import etree

from .chave import dv_chave
from .documento import DS, N, NS
from .validacao import c14n, digest

BR = timezone(timedelta(hours=-3))
AGORA = datetime(2026, 12, 18, 18, 0, tzinfo=BR)


def cnpj(base12: str) -> str:
    for _ in range(2):
        soma = sum((ord(c) - 48) * (2 + i % 8) for i, c in enumerate(reversed(base12)))
        base12 += "0" if soma % 11 < 2 else str(11 - soma % 11)
    return base12


MARKETPLACE = cnpj("990011220001")
LOGISTICA = cnpj("880011220001")          # raiz diferente do marketplace, como na nota real
OUTRA_TRANSPORTADORA = cnpj("770011220001")


@dataclass
class Lojista:
    nome: str
    cnpj: str
    chave_privada: object
    certificado: x509.Certificate


def novo_lojista(nome: str, base12: str) -> Lojista:
    doc = cnpj(base12)
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sujeito = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{nome}:{doc}")])
    cert = (x509.CertificateBuilder().subject_name(sujeito).issuer_name(sujeito)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(datetime(2026, 1, 1, tzinfo=timezone.utc))
            .not_valid_after(datetime(2027, 1, 1, tzinfo=timezone.utc))
            .sign(chave, hashes.SHA256()))
    return Lojista(nome, doc, chave, cert)


def montar_chave(cuf: str, emitente: str, serie: int, numero: int, quando: datetime) -> str:
    corpo = f"{cuf}{quando:%y%m}{emitente}55{serie:03d}{numero:09d}1{(numero * 7919) % 10**8:08d}"
    return corpo + dv_chave(corpo)


def _item(n, codigo, descricao, ncm, cfop, valor, pedido):
    icms = round(valor * 0.12, 2)
    base_ibs = round(valor * 0.73, 2)
    return f"""<det nItem="{n}"><prod><cProd>{codigo}</cProd><cEAN>SEM GTIN</cEAN><xProd>{descricao}</xProd><NCM>{ncm}</NCM><CFOP>{cfop}</CFOP><uCom>UN</uCom><qCom>1</qCom><vUnCom>{valor:.10f}</vUnCom><vProd>{valor:.2f}</vProd><cEANTrib>SEM GTIN</cEANTrib><uTrib>UN</uTrib><qTrib>1</qTrib><vUnTrib>{valor:.10f}</vUnTrib><indTot>1</indTot>{f'<xPed>{pedido}</xPed>' if pedido else ''}</prod><imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><modBC>3</modBC><vBC>{valor:.2f}</vBC><pICMS>12.0000</pICMS><vICMS>{icms:.2f}</vICMS></ICMS00></ICMS><PIS><PISNT><CST>04</CST></PISNT></PIS><COFINS><COFINSNT><CST>04</CST></COFINSNT></COFINS><IBSCBS><CST>000</CST><cClassTrib>000001</cClassTrib><gIBSCBS><vBC>{base_ibs:.2f}</vBC><gIBSUF><pIBSUF>0.10</pIBSUF><vIBSUF>{base_ibs * 0.001:.2f}</vIBSUF></gIBSUF><gIBSMun><pIBSMun>0.00</pIBSMun><vIBSMun>0.00</vIBSMun></gIBSMun><vIBS>{base_ibs * 0.001:.2f}</vIBS><gCBS><pCBS>0.90</pCBS><vCBS>{base_ibs * 0.009:.2f}</vCBS></gCBS></gIBSCBS></IBSCBS></imposto></det>"""


def montar_nota(loja: Lojista, serie: int, numero: int, quando: datetime, itens: list,
                *, venda: bool = True, transportadora: str | None = LOGISTICA,
                referencia: str | None = None, external_id: str | None = None,
                uf_destino: str = "RS") -> bytes:
    """itens: lista de (codigo, descricao, ncm, valor, pedido)."""
    chave = montar_chave("35", loja.cnpj, serie, numero, quando)
    interestadual = uf_destino != "SP"
    if venda:
        cfop, nat, tp_nf = ("6106" if interestadual else "5106"), "Venda de mercadorias", "1"
    else:
        cfop, nat, tp_nf = "1907", "Retorno simbolico de mercadoria depositada", "0"
    total = sum(i[3] for i in itens)
    dets = "".join(_item(n, c, d, ncm, cfop, v, p) for n, (c, d, ncm, v, p) in enumerate(itens, 1))
    ref = f"<NFref><refNFe>{referencia}</refNFe></NFref>" if referencia else ""
    transp = (f"<transporta><CNPJ>{transportadora}</CNPJ><xNome>TRANSPORTADORA FICTICIA</xNome></transporta>"
              if transportadora else "")
    obs = (f'<obsCont xCampo="external_id"><xTexto>{external_id}</xTexto></obsCont>'
           if external_id else "")
    dh = quando.isoformat(timespec="seconds")
    inf = f"""<infNFe versao="4.00" Id="NFe{chave}"><ide><cUF>35</cUF><cNF>{chave[35:43]}</cNF><natOp>{nat}</natOp><mod>55</mod><serie>{serie}</serie><nNF>{numero}</nNF><dhEmi>{dh}</dhEmi><tpNF>{tp_nf}</tpNF><idDest>{2 if interestadual else 1}</idDest><cMunFG>3550308</cMunFG><tpImp>1</tpImp><tpEmis>1</tpEmis><cDV>{chave[-1]}</cDV><tpAmb>1</tpAmb><finNFe>1</finNFe><indFinal>1</indFinal><indPres>2</indPres><indIntermed>1</indIntermed><procEmi>0</procEmi><verProc>1</verProc>{ref}</ide><emit><CNPJ>{loja.cnpj}</CNPJ><xNome>{loja.nome}</xNome><enderEmit><xLgr>Rua Ficticia</xLgr><nro>100</nro><xBairro>Centro</xBairro><cMun>3550308</cMun><xMun>Sao Paulo</xMun><UF>SP</UF><CEP>01000000</CEP></enderEmit><IE>111111111111</IE><CRT>3</CRT></emit><dest><CPF>00000000000</CPF><xNome>COMPRADOR FICTICIO</xNome><enderDest><xLgr>Rua Ficticia</xLgr><nro>0</nro><xBairro>Centro</xBairro><cMun>4314902</cMun><xMun>Porto Alegre</xMun><UF>{uf_destino}</UF><CEP>90000000</CEP></enderDest><indIEDest>9</indIEDest></dest>{dets}<total><ICMSTot><vBC>{total:.2f}</vBC><vICMS>{total * 0.12:.2f}</vICMS><vProd>{total:.2f}</vProd><vFrete>0.00</vFrete><vDesc>0.00</vDesc><vNF>{total:.2f}</vNF></ICMSTot></total><transp><modFrete>0</modFrete>{transp}</transp><pag><detPag><tPag>99</tPag><xPag>Outros</xPag><vPag>{total:.2f}</vPag></detPag></pag><infIntermed><CNPJ>{MARKETPLACE}</CNPJ><idCadIntTran>{loja.cnpj[:8]}</idCadIntTran></infIntermed><infAdic>{obs}</infAdic></infNFe>"""
    recebido = (quando - timedelta(seconds=8)).isoformat(timespec="seconds")
    xml = f"""<nfeProc xmlns="{NS}" versao="4.00"><NFe>{inf}</NFe><protNFe versao="4.00"><infProt><tpAmb>1</tpAmb><verAplic>SP_NFE_PL009_V4</verAplic><chNFe>{chave}</chNFe><dhRecbto>{recebido}</dhRecbto><nProt>135{numero:012d}</nProt><digVal></digVal><cStat>100</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo></infProt></protNFe></nfeProc>"""
    return assinar(xml.encode(), loja)


def assinar(xml: bytes, loja: Lojista) -> bytes:
    raiz = etree.fromstring(xml)
    nfe = raiz.find("n:NFe", N)
    inf = nfe.find("n:infNFe", N)
    valor_digest = digest(inf)
    cert = base64.b64encode(loja.certificado.public_bytes(serialization.Encoding.DER)).decode()
    assinatura = etree.fromstring(f"""<Signature xmlns="{DS}"><SignedInfo><CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/><SignatureMethod Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1"/><Reference URI="#{inf.get('Id')}"><Transforms><Transform Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature"/><Transform Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/></Transforms><DigestMethod Algorithm="http://www.w3.org/2000/09/xmldsig#sha1"/><DigestValue>{valor_digest}</DigestValue></Reference></SignedInfo><SignatureValue></SignatureValue><KeyInfo><X509Data><X509Certificate>{cert}</X509Certificate></X509Data></KeyInfo></Signature>""")
    nfe.append(assinatura)
    assinatura.find(f"{{{DS}}}SignatureValue").text = base64.b64encode(loja.chave_privada.sign(
        c14n(assinatura.find(f"{{{DS}}}SignedInfo")), padding.PKCS1v15(), hashes.SHA1())).decode()
    raiz.find("n:protNFe/n:infProt/n:digVal", N).text = valor_digest
    return etree.tostring(raiz, xml_declaration=True, encoding="UTF-8")


def montar_cancelamento(chave: str, quando: datetime) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?><procEventoNFe xmlns="{NS}" versao="1.00"><evento versao="1.00"><infEvento Id="ID110111{chave}01"><cOrgao>35</cOrgao><tpAmb>1</tpAmb><CNPJ>{chave[6:20]}</CNPJ><chNFe>{chave}</chNFe><dhEvento>{quando.isoformat(timespec='seconds')}</dhEvento><tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento><verEvento>1.00</verEvento><detEvento versao="1.00"><descEvento>Cancelamento</descEvento><xJust>Cancelamento ficticio para teste</xJust></detEvento></infEvento></evento><retEvento versao="1.00"><infEvento><tpAmb>1</tpAmb><cOrgao>35</cOrgao><cStat>135</cStat><xMotivo>Evento registrado e vinculado a NF-e</xMotivo><chNFe>{chave}</chNFe><tpEvento>110111</tpEvento><nSeqEvento>1</nSeqEvento></infEvento></retEvento></procEventoNFe>""".encode()


def alterar_valor(xml: bytes, de: str, para: str) -> bytes:
    """Simula uma cópia adulterada depois da autorização."""
    return xml.replace(f"<vNF>{de}</vNF>".encode(), f"<vNF>{para}</vNF>".encode())


def cenario() -> tuple[list[tuple[str, bytes]], list[dict]]:
    """Monta o repasse de um dia de piloto e a lista de pedidos do marketplace.

    O que está escondido aqui, de propósito:
    - Loja Cosméticos vende pelo Full: cada venda cita um retorno simbólico, e só um
      dos retornos é repassado (os outros não podem virar falso alarme);
    - uma nota repassada duas vezes;
    - Loja Casa: uma nota cancelada com o pedido entregue, uma venda com pedido que não
      existe e um número pulado na série;
    - uma cópia adulterada (valor mudado depois da assinatura);
    - Loja Eletro: uma nota com valor diferente do pedido, um pedido sem nota e uma
      venda com entrega própria, que chegou pelo canal de reserva;
    - um lojista dispensado de emitir, um pedido cancelado e um pedido recente.
    """
    cosmeticos = novo_lojista("LOJA FICTICIA COSMETICOS LTDA", "112233440001")
    casa = novo_lojista("LOJA FICTICIA CASA LTDA", "223344550001")
    eletro = novo_lojista("LOJA FICTICIA ELETRO LTDA", "334455660001")
    h = lambda hora, minuto=0: AGORA.replace(hour=hora, minute=0) + timedelta(minutes=minuto)
    repasse, pedidos = [], []

    def pedido(cod, loja_cnpj, valor, quando, status="entregue", dispensado="nao"):
        pedidos.append({"pedido": cod, "cnpj_lojista": loja_cnpj, "valor": f"{valor:.2f}",
                        "data": quando.isoformat(timespec="seconds"), "status": status,
                        "dispensado": dispensado})

    # Loja Cosméticos, Full: par retorno simbólico + venda
    produtos = [("Body splash 100ml", 89.90), ("Creme de maos 50ml", 34.90),
                ("Kit hidratante", 129.00), ("Sabonete liquido", 24.50)]
    for i, (produto, valor) in enumerate(produtos):
        quando, cod = h(14, 20 * i), f"MKP-1{i + 1:03d}"
        retorno = montar_nota(cosmeticos, 6, 101 + 2 * i, quando,
                              [(f"COS-{i}", produto, "33049910", valor, None)],
                              venda=False, transportadora=None,
                              external_id="RETORNO-symbolic_return")
        venda = montar_nota(cosmeticos, 6, 102 + 2 * i, quando,
                            [(f"COS-{i}", produto, "33049910", valor, cod)],
                            referencia=montar_chave("35", cosmeticos.cnpj, 6, 101 + 2 * i, quando),
                            external_id="VENDA-sale")
        if i == 0:
            repasse.append(("cosmeticos-retorno-101.xml", retorno))
        repasse.append((f"cosmeticos-venda-{102 + 2 * i}.xml", venda))
        pedido(cod, cosmeticos.cnpj, valor, quando)
    repasse.append(("cosmeticos-venda-102-de-novo.xml", repasse[1][1]))

    # Loja Casa, ERP próprio com entrega pelo marketplace
    casa_notas = [(21, "MKP-2001", "Jogo de toalhas", 159.90, h(14, 5)),
                  (22, "MKP-2002", "Luminaria de mesa", 89.00, h(14, 50)),
                  (23, "MKP-2003", "Tapete 1,5m", 249.90, h(15, 10))]
    for numero, cod, produto, valor, quando in casa_notas:
        xml = montar_nota(casa, 1, numero, quando, [(f"CASA-{numero}", produto, "63026000", valor, cod)],
                          uf_destino="SP")
        repasse.append((f"casa-venda-{numero}.xml", xml))
        pedido(cod, casa.cnpj, valor, quando)
    chave_23 = montar_chave("35", casa.cnpj, 1, 23, h(15, 10))
    repasse.append(("casa-cancelamento-23.xml", montar_cancelamento(chave_23, h(16, 30))))
    repasse.append(("casa-venda-25-sem-pedido.xml", montar_nota(
        casa, 1, 25, h(16), [("CASA-25", "Cortina blackout", "63039200", 119.90, "MKP-2999")],
        uf_destino="SP")))
    adulterada = montar_nota(casa, 1, 26, h(16, 15), [("CASA-26", "Kit potes", "39241000", 79.90, "MKP-2005")],
                             uf_destino="SP")
    repasse.append(("casa-venda-26-adulterada.xml", alterar_valor(adulterada, "79.90", "19.90")))
    pedido("MKP-2005", casa.cnpj, 79.90, h(16, 15))
    pedido("MKP-2004", casa.cnpj, 59.90, h(15, 40), status="cancelado")
    pedido("MKP-2006", casa.cnpj, 45.00, h(17, 30), status="em_transito")  # recente: ainda no prazo

    # Loja Eletro
    repasse.append(("eletro-venda-31.xml", montar_nota(
        eletro, 2, 31, h(14, 30), [("ELE-31", "Fone bluetooth", "85183000", 240.00, "MKP-3001")])))
    pedido("MKP-3001", eletro.cnpj, 250.00, h(14, 30))                  # valor diferente da nota
    pedido("MKP-3002", eletro.cnpj, 399.00, h(15, 30))                  # nota nunca emitida
    pedido("MKP-3003", eletro.cnpj, 189.90, h(15, 45))                  # nota 32 com entrega própria, não chegou
    repasse.append(("eletro-venda-33-entrega-propria.xml", montar_nota(
        eletro, 2, 33, h(16, 10), [("ELE-33", "Carregador portatil", "85044010", 129.90, "MKP-3004")],
        transportadora=OUTRA_TRANSPORTADORA)))
    pedido("MKP-3004", eletro.cnpj, 129.90, h(16, 10))

    # Lojista pessoa física, dispensado de emitir
    pedido("MKP-4001", "00000000000000", 35.00, h(15), dispensado="sim")
    return repasse, pedidos


def gerar(pasta: Path) -> None:
    repasse, pedidos = cenario()
    destino = pasta / "repasse"
    destino.mkdir(parents=True, exist_ok=True)
    for i, (nome, xml) in enumerate(repasse, 1):
        (destino / f"{i:02d}-{nome}").write_bytes(xml)
    with open(pasta / "pedidos.csv", "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(pedidos[0]))
        escritor.writeheader()
        escritor.writerows(pedidos)
