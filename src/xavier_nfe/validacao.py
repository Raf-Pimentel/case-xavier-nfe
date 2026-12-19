"""Validação da cópia repassada pelo marketplace.

Como a nota não vem direto do governo, a Xavier confere três coisas:
1. o resumo (digest) do conteúdo bate com o que está na assinatura;
2. a assinatura digital é válida para o certificado que veio junto;
3. o protocolo da SEFAZ foi dado para esse mesmo conteúdo (digVal).

Se alguém mudar um valor depois da autorização, o passo 1 ou o 3 falha.

Fica fora do protótipo: conferir se o certificado é ICP-Brasil e se pertence ao
emitente. Em produção isso entra aqui.
"""
import base64
import hashlib

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from .documento import DS, N, DocumentoInvalido, abrir

AUTORIZADA = {"100", "150"}


def c14n(elemento) -> bytes:
    from lxml import etree
    return etree.tostring(elemento, method="c14n")


def digest(elemento) -> str:
    return base64.b64encode(hashlib.sha1(c14n(elemento)).digest()).decode()


def validar_nota(xml: bytes) -> None:
    """Levanta DocumentoInvalido com o motivo, se a nota não passar."""
    raiz = abrir(xml)
    inf = raiz.find("n:NFe/n:infNFe", N)
    assinatura = raiz.find("n:NFe/ds:Signature", N)
    prot = raiz.find("n:protNFe/n:infProt", N)
    if inf is None or prot is None:
        raise DocumentoInvalido("NF-e sem protocolo de autorização")
    if assinatura is None:
        raise DocumentoInvalido("NF-e sem assinatura digital")

    c_stat = prot.findtext("n:cStat", namespaces=N)
    if c_stat not in AUTORIZADA:
        raise DocumentoInvalido(f"nota não autorizada (cStat {c_stat})")
    chave = prot.findtext("n:chNFe", namespaces=N)
    if inf.get("Id") != f"NFe{chave}":
        raise DocumentoInvalido("chave do protocolo diferente da chave da nota")

    ref = assinatura.find("ds:SignedInfo/ds:Reference", N)
    if ref is None or ref.get("URI") != f"#{inf.get('Id')}":
        raise DocumentoInvalido("a assinatura não aponta para esta nota")
    esperado = ref.findtext("ds:DigestValue", namespaces=N)
    if digest(inf) != esperado:
        raise DocumentoInvalido("conteúdo alterado depois da assinatura")
    if prot.findtext("n:digVal", namespaces=N) != esperado:
        raise DocumentoInvalido("protocolo da SEFAZ não corresponde a este conteúdo")

    cert_b64 = assinatura.findtext("ds:KeyInfo/ds:X509Data/ds:X509Certificate", namespaces=N)
    valor_b64 = assinatura.findtext("ds:SignatureValue", namespaces=N)
    try:
        cert = x509.load_der_x509_certificate(base64.b64decode(cert_b64))
        cert.public_key().verify(
            base64.b64decode(valor_b64),
            c14n(assinatura.find(f"{{{DS}}}SignedInfo")),
            padding.PKCS1v15(), hashes.SHA1(),
        )
    except (ValueError, TypeError, InvalidSignature) as e:
        raise DocumentoInvalido("assinatura digital inválida") from e
