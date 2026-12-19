# Case Xavier: NF-e das vendas de lojistas em marketplaces

O problema que recebi:

> "Precisamos ter em tempo real todas as NF-es de saída dos nossos clientes. Como fazer isso? O Brasil tem 27 SEFAZs, onde poderíamos ter esses dados (não sabemos como ou em qual vai dar algum pau)."

Aqui estão a resolução do case e um protótipo que mostra a ideia funcionando.

## O que tem neste repositório

| Onde | O quê |
| --- | --- |
| [`docs/resolucao-do-case.pdf`](docs/resolucao-do-case.pdf) | Documento com a resolução completa: premissas, como a nota nasce no marketplace, fontes, arquitetura, conferência, riscos e plano |
| [`docs/fluxograma.png`](docs/fluxograma.png) | Fluxograma da solução |
| `src/xavier_nfe/` | Protótipo em Python |
| `exemplos/` | Notas fictícias e uma lista de pedidos para rodar o protótipo |
| `tests/` | Testes automatizados |

## A ideia em poucas linhas

Não precisamos integrar com as 27 SEFAZs. O Ambiente Nacional concentra as notas de todos os estados.

O problema é que o Ambiente Nacional não entrega a nota para quem emitiu. Ele entrega para o destinatário, para terceiros autorizados e para a transportadora. Analisando uma nota real de venda da Shopee, vi que a logística da própria Shopee aparece no campo de transportadora. Ou seja, o marketplace já recebe as notas dos lojistas pelo Ambiente Nacional, sem o lojista precisar autorizar nada.

Como o marketplace provavelmente já lê essa fila, e dois sistemas lendo a mesma fila geram bloqueio, minha proposta é que ele repasse uma cópia para a Xavier. A Xavier valida cada nota, guarda e confere com a lista de pedidos do marketplace. É essa conferência que mostra se alguma venda ficou sem nota.

![Fluxograma da solução](docs/fluxograma.png)

## O que o protótipo faz

O protótipo cobre a parte da Xavier, do repasse em diante:

1. **Recebe o repasse** (`repasse.py`). Cada XML recebido gera uma confirmação. Se a mesma nota chegar duas vezes, conta uma só, pela chave de 44 dígitos. Tem também um endpoint HTTP simples para o marketplace mandar as notas.
2. **Valida a cópia** (`validacao.py`). Como a nota não vem direto do governo, confiro se o conteúdo bate com a assinatura digital e com o protocolo da SEFAZ. Se alguém mudar um valor depois da autorização, a nota é recusada.
3. **Lê o que importa da nota** (`documento.py`): número do pedido em cada item, transportadora, intermediador, notas citadas e os impostos de cada item, inclusive IBS e CBS.
4. **Separa venda do resto** (`classificacao.py`). No Full, cada venda vem com um retorno simbólico, e só a venda entra na apuração.
5. **Guarda tudo** (`base.py`), inclusive os XMLs recusados, com o motivo.
6. **Confere com os pedidos** (`conferencia.py`) e gera a lista de pendências para o marketplace:
   - pedido sem nota depois do prazo (1 hora);
   - nota com valor diferente do pedido;
   - nota cancelada com o pedido entregue;
   - nota de venda com pedido que não está na lista;
   - número pulado na série do lojista.

## Como rodar

Precisa de Python 3.11 ou mais novo.

```bash
pip install -e ".[dev]"

# roda o cenário de exemplo do começo ao fim
xavier-nfe demo

# ou passo a passo, com os arquivos da pasta exemplos/
xavier-nfe receber exemplos/repasse --db xavier.db
xavier-nfe conferir exemplos/pedidos.csv --db xavier.db --agora 2026-12-18T18:00:00-03:00 --raiz-logistica 88001122

# testes
pytest
```

Para subir o endpoint que recebe o repasse: `xavier-nfe servidor --porta 8080` e mandar o XML com `POST /notas`.

## O que a demo mostra

O cenário simula um dia de piloto com três lojistas fictícios. Coloquei alguns problemas de propósito para ver se a conferência acha cada um:

- uma loja que vende pelo Full, em que só um dos retornos simbólicos é repassado (isso não pode virar alarme falso);
- uma nota repassada duas vezes;
- uma cópia adulterada, com o valor mudado depois da assinatura;
- uma nota cancelada com o pedido já entregue;
- uma venda com um pedido que não existe;
- uma nota com valor diferente do pedido;
- um pedido cuja nota nunca foi emitida;
- uma venda com entrega própria do lojista, que não passa pela logística do marketplace;
- um lojista dispensado de emitir, um pedido cancelado e um pedido recente, que ainda estão dentro do esperado.

A demo encontra as 8 pendências esperadas e não acusa nada nos casos que estão certos.

## Sobre os dados

Todas as notas da pasta `exemplos/` são inventadas. A estrutura segue a de uma nota real de venda do Full, mas nomes, CNPJs e valores são fictícios. As notas são assinadas com um certificado de teste, então a validação roda de verdade.

## O que ficou de fora

- A leitura da fila no Ambiente Nacional, que pela decisão do case fica com o marketplace.
- Conferir se o certificado da nota é ICP-Brasil e se pertence ao emitente. Em produção isso entra na validação.
- A validação da assinatura dos eventos (cancelamento, carta de correção).
- O cálculo do imposto em si. Os dados que ele precisa já ficam guardados por item.

## Premissas que ainda preciso confirmar

As premissas completas estão no documento. As que mais mexem no desenho:

- a logística do marketplace aparece como transportadora em todas as vendas de lojistas (confirmei numa nota do Full, falta ver as outras modalidades);
- o marketplace aceita repassar a cópia das notas;
- a Xavier tem acesso à lista de pedidos do marketplace.

Pensei o piloto para cerca de 100 notas por dia, por simplicidade. Se isso escalar muito, a leitura da fila precisa ser revista.
