"""Base da Xavier em SQLite. Todo XML recebido fica guardado, inclusive os rejeitados."""
import json
import sqlite3
from datetime import datetime, timezone

from .classificacao import classificar
from .documento import Evento, Nota

ESQUEMA = """
CREATE TABLE IF NOT EXISTS recebimentos (
  id INTEGER PRIMARY KEY, recebido_em TEXT NOT NULL, chave TEXT,
  status TEXT NOT NULL, motivo TEXT, xml BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS notas (
  chave TEXT PRIMARY KEY, cnpj_emitente TEXT NOT NULL, serie INTEGER NOT NULL,
  numero INTEGER NOT NULL, tipo TEXT NOT NULL, cfop TEXT, valor_total REAL NOT NULL,
  autorizada_em TEXT NOT NULL, recebida_em TEXT NOT NULL, transportadora TEXT,
  intermediador TEXT, pedidos TEXT NOT NULL, referencias TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS itens (
  chave TEXT REFERENCES notas(chave), numero INTEGER, codigo TEXT, descricao TEXT,
  ncm TEXT, cfop TEXT, valor REAL, pedido TEXT, impostos TEXT,
  PRIMARY KEY (chave, numero));
CREATE TABLE IF NOT EXISTS eventos (
  chave TEXT, tipo TEXT, sequencia INTEGER, recebido_em TEXT,
  PRIMARY KEY (chave, tipo, sequencia));
CREATE VIEW IF NOT EXISTS notas_situacao AS
  SELECT n.*, EXISTS (SELECT 1 FROM eventos e WHERE e.chave = n.chave
                      AND e.tipo IN ('110111', '110112')) AS cancelada
  FROM notas n;
"""


def iso(quando: datetime) -> str:
    return quando.astimezone(timezone.utc).isoformat(timespec="seconds")


class Base:
    def __init__(self, caminho: str = ":memory:"):
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)

    def registrar_recebimento(self, xml: bytes, agora: datetime, status: str,
                              chave: str | None = None, motivo: str | None = None):
        self.con.execute(
            "INSERT INTO recebimentos (recebido_em, chave, status, motivo, xml) VALUES (?,?,?,?,?)",
            (iso(agora), chave, status, motivo, xml))

    def guardar(self, doc: Nota | Evento, agora: datetime) -> bool:
        """Grava a nota ou o evento. Devolve False se já existia (repasse repetido)."""
        if isinstance(doc, Evento):
            cur = self.con.execute("INSERT OR IGNORE INTO eventos VALUES (?,?,?,?)",
                                   (doc.chave.valor, doc.tipo, doc.sequencia, iso(agora)))
            return cur.rowcount == 1
        c = doc.chave
        cur = self.con.execute(
            "INSERT OR IGNORE INTO notas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (c.valor, c.cnpj, c.serie, c.numero, classificar(doc), doc.cfop,
             float(doc.valor_total), iso(datetime.fromisoformat(doc.autorizada_em)), iso(agora),
             doc.transportadora, doc.intermediador, json.dumps(doc.pedidos),
             json.dumps(doc.referencias)))
        if cur.rowcount == 0:
            return False
        self.con.executemany(
            "INSERT INTO itens VALUES (?,?,?,?,?,?,?,?,?)",
            [(c.valor, i.numero, i.codigo, i.descricao, i.ncm, i.cfop, float(i.valor),
              i.pedido, json.dumps(i.impostos, ensure_ascii=False)) for i in doc.itens])
        return True

    def notas(self):
        return self.con.execute("SELECT * FROM notas_situacao").fetchall()

    def ultimo_recebimento(self) -> str | None:
        return self.con.execute("SELECT MAX(recebido_em) FROM recebimentos").fetchone()[0]
