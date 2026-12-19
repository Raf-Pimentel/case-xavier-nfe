import csv
import json
import threading
import urllib.request
from datetime import timedelta

import pytest

from xavier_nfe import exemplos
from xavier_nfe.base import Base
from xavier_nfe.classificacao import RETORNO, VENDA, classificar
from xavier_nfe.conferencia import conferir, ler_pedidos
from xavier_nfe.documento import DocumentoInvalido, ler
from xavier_nfe.repasse import ACEITA, REJEITADA, REPETIDA, receber, servidor
from xavier_nfe.validacao import validar_nota

AGORA = exemplos.AGORA


@pytest.fixture(scope="module")
def loja():
    return exemplos.novo_lojista("LOJA TESTE LTDA", "445566770001")


def nota(loja, numero=1, valor=100.0, pedido="MKP-1", **kw):
    return exemplos.montar_nota(loja, 1, numero, AGORA - timedelta(hours=2),
                                [("P1", "Produto", "33049910", valor, pedido)], **kw)


def pedidos_csv(tmp_path, linhas):
    caminho = tmp_path / "pedidos.csv"
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["pedido", "cnpj_lojista", "valor", "data", "status", "dispensado"])
        w.writeheader()
        w.writerows(linhas)
    return ler_pedidos(caminho)


# Validação da cópia

def test_nota_assinada_passa(loja):
    validar_nota(nota(loja))


def test_valor_alterado_depois_da_assinatura_e_recusado(loja):
    with pytest.raises(DocumentoInvalido, match="alterado"):
        validar_nota(exemplos.alterar_valor(nota(loja), "100.00", "10.00"))


def test_protocolo_de_outro_conteudo_e_recusado(loja):
    xml = nota(loja)
    inicio = xml.index(b"<digVal>") + 8
    fim = xml.index(b"</digVal>")
    with pytest.raises(DocumentoInvalido, match="protocolo"):
        validar_nota(xml[:inicio] + b"AAAAAAAAAAAAAAAAAAAAAAAAAAA=" + xml[fim:])


def test_assinatura_trocada_e_recusada(loja):
    xml = nota(loja)
    inicio = xml.index(b"<SignatureValue>") + 16
    with pytest.raises(DocumentoInvalido, match="assinatura"):
        validar_nota(xml[:inicio] + b"QUJD" + xml[inicio + 4:])


def test_xml_com_dtd_e_recusado():
    with pytest.raises(DocumentoInvalido):
        ler(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><nfeProc/>')


# Leitura e classificação

def test_le_pedido_transportadora_e_intermediador(loja):
    n = ler(nota(loja, pedido="MKP-77"))
    assert n.pedidos == ["MKP-77"]
    assert n.transportadora == exemplos.LOGISTICA
    assert n.intermediador == exemplos.MARKETPLACE
    assert n.itens[0].impostos["ICMS"]["ICMS00.pICMS"] == "12.0000"
    assert "IBSCBS" in n.itens[0].impostos


def test_classifica_venda_e_retorno(loja):
    assert classificar(ler(nota(loja, external_id="VENDA-sale"))) == VENDA
    assert classificar(ler(nota(loja, venda=False, external_id="RETORNO-symbolic_return"))) == RETORNO
    assert classificar(ler(nota(loja))) == VENDA                 # sem rótulo, vai pelo CFOP
    assert classificar(ler(nota(loja, venda=False))) == RETORNO


# Repasse

def test_mesma_nota_duas_vezes_conta_uma(loja):
    base = Base()
    xml = nota(loja)
    assert receber(base, xml, AGORA).status == ACEITA
    assert receber(base, xml, AGORA).status == REPETIDA
    assert len(base.notas()) == 1


def test_rejeitada_fica_guardada_com_o_motivo(loja):
    base = Base()
    c = receber(base, exemplos.alterar_valor(nota(loja), "100.00", "1.00"), AGORA)
    assert c.status == REJEITADA
    linha = base.con.execute("SELECT status, motivo FROM recebimentos").fetchone()
    assert linha["status"] == REJEITADA and "alterado" in linha["motivo"]
    assert base.notas() == []


def test_servidor_recebe_e_confirma(loja):
    base = Base()
    srv = servidor(base, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        req = urllib.request.Request(f"{url}/notas", data=nota(loja), method="POST")
        resposta = json.loads(urllib.request.urlopen(req).read())
        assert resposta["status"] == ACEITA
        saude = json.loads(urllib.request.urlopen(f"{url}/saude").read())
        assert saude["ultimo_recebimento"]
    finally:
        srv.shutdown()


# Conferência

def test_cenario_completo_acha_cada_problema_plantado(tmp_path):
    repasse, linhas = exemplos.cenario()
    base = Base()
    for _, xml in repasse:
        receber(base, xml, AGORA)
    r = conferir(base, pedidos_csv(tmp_path, linhas), AGORA, raiz_logistica=exemplos.LOGISTICA[:8])
    achados = {(p.tipo, p.referencia) for p in r.pendencias}
    assert ("pedido_sem_nota", "MKP-3002") in achados          # nunca emitida
    assert ("pedido_sem_nota", "MKP-3003") in achados          # entrega própria, não chegou
    assert ("pedido_sem_nota", "MKP-2005") in achados          # a cópia veio adulterada
    assert ("valor_divergente", "MKP-3001") in achados
    assert ("cancelada_com_pedido_entregue", "MKP-2003") in achados
    assert any(t == "venda_sem_pedido" for t, _ in achados)
    assert ("numeracao_com_falta", "série 1, nº 24") in achados
    assert ("numeracao_com_falta", "série 2, nº 32") in achados
    # o que não pode virar alarme
    assert not any("MKP-4001" in ref or "MKP-2004" in ref for _, ref in achados)
    assert not any(t == "numeracao_com_falta" and "série 6" in ref for t, ref in achados)
    assert r.aguardando == ["MKP-2006"]
    assert len(r.pendencias) == 8


def test_retorno_simbolico_citado_nao_vira_falta(loja, tmp_path):
    base = Base()
    retorno = exemplos.montar_chave("35", loja.cnpj, 1, 2, AGORA - timedelta(hours=2))
    receber(base, nota(loja, numero=1, pedido="A"), AGORA)
    receber(base, nota(loja, numero=3, pedido="B", referencia=retorno), AGORA)
    assert not [p for p in conferir(base, [], AGORA).pendencias if p.tipo == "numeracao_com_falta"]


def test_inutilizacao_tira_o_numero_da_conta(loja):
    base = Base()
    receber(base, nota(loja, numero=1, pedido="A"), AGORA)
    receber(base, nota(loja, numero=5, pedido="B"), AGORA)
    faltas = lambda inut: [p.referencia for p in conferir(base, [], AGORA, inutilizadas=inut).pendencias
                           if p.tipo == "numeracao_com_falta"]
    assert faltas([]) == ["série 1, nº 2", "série 1, nº 3", "série 1, nº 4"]
    assert faltas([(loja.cnpj, 1, 2, 3)]) == ["série 1, nº 4"]


def test_pedido_dentro_do_prazo_ainda_nao_e_pendencia(loja, tmp_path):
    base = Base()
    pedidos = pedidos_csv(tmp_path, [{"pedido": "X", "cnpj_lojista": loja.cnpj, "valor": "10.00",
                                      "data": (AGORA - timedelta(minutes=30)).isoformat(),
                                      "status": "em_transito", "dispensado": "nao"}])
    r = conferir(base, pedidos, AGORA)
    assert r.pendencias == [] and r.aguardando == ["X"]
