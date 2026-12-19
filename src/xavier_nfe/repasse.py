"""Recepção da cópia que o marketplace repassa.

Cada XML recebido gera uma confirmação. O que não for confirmado, o marketplace
(ou o conector da Xavier instalado do lado dele) reenvia. Receber a mesma nota duas
vezes não é problema: a chave de 44 dígitos evita duplicidade.
"""
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

from .base import Base
from .documento import DocumentoInvalido, Nota, ler
from .validacao import validar_nota

ACEITA, REPETIDA, REJEITADA = "aceita", "repetida", "rejeitada"


@dataclass
class Confirmacao:
    status: str
    chave: str | None = None
    motivo: str | None = None


def receber(base: Base, xml: bytes, agora: datetime | None = None) -> Confirmacao:
    agora = agora or datetime.now(timezone.utc)
    chave = None
    try:
        doc = ler(xml)
        chave = doc.chave.valor
        if isinstance(doc, Nota):
            validar_nota(xml)
    except DocumentoInvalido as e:
        with base.con:
            base.registrar_recebimento(xml, agora, REJEITADA, chave, str(e))
        return Confirmacao(REJEITADA, chave, str(e))
    with base.con:  # XML guardado e nota gravada juntos: ou os dois, ou nenhum
        nova = base.guardar(doc, agora)
        status = ACEITA if nova else REPETIDA
        base.registrar_recebimento(xml, agora, status, chave)
    return Confirmacao(status, chave)


def servidor(base: Base, porta: int = 8080):
    """Endpoint simples para o marketplace (ou o conector) mandar as notas.

    POST /notas   corpo = XML da nota ou do evento  ->  confirmação em JSON
    GET  /saude   -> horário do último recebimento (para o alerta de silêncio)

    Atende uma requisição por vez, o que basta para o piloto.
    """
    class Handler(BaseHTTPRequestHandler):
        def _json(self, codigo, corpo):
            dados = json.dumps(corpo, ensure_ascii=False).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def do_POST(self):
            if self.path != "/notas":
                return self._json(404, {"erro": "rota inexistente"})
            tamanho = int(self.headers.get("Content-Length", 0))
            if not 0 < tamanho <= 5_000_000:
                return self._json(413, {"erro": "tamanho inválido"})
            conf = receber(base, self.rfile.read(tamanho))
            self._json(200 if conf.status != REJEITADA else 422, asdict(conf))

        def do_GET(self):
            if self.path == "/saude":
                return self._json(200, {"ultimo_recebimento": base.ultimo_recebimento()})
            self._json(404, {"erro": "rota inexistente"})

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", porta), Handler)
