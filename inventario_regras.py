"""
Regras do inventário da auditoria — só contas, sem rede nem banco.

Ficam separadas do inventario_stays.py para poderem ser testadas sem
credencial nenhuma (tests/test_inventario.py).
"""

import re

CONDICAO_RUIM = {"ruim", "quebrado"}
DEFICIENTE = {"faltando", "abaixo", "condição"}

# A descrição do item na Stays é texto livre. Se alguém escrever ali uma
# senha ou um código, ele não pode vir parar no painel de auditoria.
_SENSIVEL = re.compile(r"senha|c[oó]digo|wi-?fi|password|\d{4,}", re.I)


def nota_segura(texto) -> str | None:
    t = " ".join(str(texto or "").split())
    if not t or _SENSIVEL.search(t):
        return None
    return t[:200]


def pior_condicao(condicoes) -> str | None:
    """quebrado > ruim > bom > novo; None se não veio nenhuma."""
    ordem = ["quebrado", "ruim", "bom", "novo"]
    vistas = [c for c in condicoes if c]
    for c in ordem:
        if c in vistas:
            return c
    return vistas[0] if vistas else None


def esperado_de(padrao: dict, capacidade) -> int:
    q = int(padrao.get("quantidade") or 1)
    if padrao.get("regra") == "por_hospede":
        return q * max(int(capacidade or 1), 1)
    return q


def comparar(padroes: list, capacidade, linhas: list, nomes: dict, condicoes: dict) -> list:
    """
    padroes: linhas ativas de aud_inv_padrao.
    linhas: inventário da Stays, de todos os cômodos do imóvel
            ({_idname, _i_qnt, _idcondName, note}).
    Devolve uma linha por item padrão (sempre, mesmo que falte na Stays) e
    uma por item da Stays que não está no padrão.
    """
    dono = {}
    for p in padroes:
        for ident in p.get("ids_stays") or []:
            dono[ident] = p["id"]

    soma, conds, notas = {}, {}, {}
    for l in linhas:
        ident = l.get("_idname")
        if not ident:
            continue
        chave = f"p:{dono[ident]}" if ident in dono else f"s:{ident}"
        try:
            qtd = max(int(l.get("_i_qnt") or 0), 0)
        except (TypeError, ValueError):
            qtd = 0
        soma[chave] = soma.get(chave, 0) + qtd
        conds.setdefault(chave, []).append(condicoes.get(l.get("_idcondName")))
        n = nota_segura(l.get("note"))
        if n:
            notas.setdefault(chave, []).append(n)

    saida = []
    for p in padroes:
        chave = f"p:{p['id']}"
        esperado = esperado_de(p, capacidade)
        tem = soma.get(chave, 0)
        cond = pior_condicao(conds.get(chave, []))
        if tem == 0:
            situacao = "faltando"
        elif tem < esperado:
            situacao = "abaixo"
        elif cond in CONDICAO_RUIM:
            situacao = "condição"
        else:
            situacao = "ok"
        saida.append({"chave": chave, "padrao_id": p["id"], "nome": p["nome"],
                      "esperado": esperado, "na_stays": tem, "condicao": cond,
                      "notas": " | ".join(notas.get(chave, []))[:400] or None,
                      "situacao": situacao})

    for chave in sorted(k for k in soma if k.startswith("s:")):
        cond = pior_condicao(conds.get(chave, []))
        saida.append({"chave": chave, "padrao_id": None,
                      "nome": nomes.get(chave[2:]) or "item sem nome na Stays",
                      "esperado": None, "na_stays": soma[chave], "condicao": cond,
                      "notas": " | ".join(notas.get(chave, []))[:400] or None,
                      "situacao": "condição" if cond in CONDICAO_RUIM else "fora do padrão"})
    return saida


def proximo(antigo: dict | None, situacao: str, agora: str) -> dict:
    """
    Estado da pendência depois desta leitura.

    - Item deficiente na Stays: pendência aberta.
    - Estava aberta e a Stays agora mostra certo: "aguardando validação".
      A rotina NUNCA fecha sozinha — quem fecha é a conferência no painel.
    - Exceção: se a última conferência no local disse "não ok", a correção
      do cadastro na Stays não prova nada; continua aberta.
    """
    antigo = antigo or {}
    velha = antigo.get("pendencia") or "nenhuma"
    if situacao in DEFICIENTE:
        return {"pendencia": "aberta",
                "aberta_em": antigo.get("aberta_em") if velha == "aberta" and antigo.get("aberta_em") else agora,
                "resolvida_em": None}
    if velha == "aberta":
        if antigo.get("conferido_ok") is False:
            return {"pendencia": "aberta", "aberta_em": antigo.get("aberta_em") or agora,
                    "resolvida_em": None}
        return {"pendencia": "aguardando validação", "aberta_em": antigo.get("aberta_em"),
                "resolvida_em": agora}
    return {"pendencia": velha, "aberta_em": antigo.get("aberta_em"),
            "resolvida_em": antigo.get("resolvida_em")}
