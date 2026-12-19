"""Chave de acesso da NF-e (44 posições), já compatível com CNPJ alfanumérico."""
import re
from dataclasses import dataclass

_FORMATO = re.compile(r"[0-9]{6}[0-9A-Z]{12}[0-9]{26}")


def dv_chave(corpo: str) -> str:
    """Módulo 11, pesos 2 a 9 da direita para a esquerda. Letra vale ASCII - 48."""
    soma = sum((ord(c) - 48) * (2 + i % 8) for i, c in enumerate(reversed(corpo)))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


@dataclass(frozen=True)
class Chave:
    valor: str
    cuf: str
    cnpj: str
    modelo: str
    serie: int
    numero: int
    tp_emis: str


def ler_chave(valor: str) -> Chave:
    if not _FORMATO.fullmatch(valor):
        raise ValueError(f"chave fora do formato: {valor!r}")
    if dv_chave(valor[:43]) != valor[43]:
        raise ValueError(f"dígito verificador inválido: {valor}")
    return Chave(valor, valor[:2], valor[6:20], valor[20:22],
                 int(valor[22:25]), int(valor[25:34]), valor[34])
