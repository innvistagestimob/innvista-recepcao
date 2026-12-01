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


def esperado_de(padrao: dict | None, capacidade, na_stays: int) -> int:
    """
    A base é o inventário do próprio apartamento na Stays: o esperado é a
    quantidade cadastrada lá. A única regra por cima é a dos itens "por
    hóspede" (talheres, pratos, copos…), que precisam acompanhar a capacidade.
    """
    if padrao and padrao.get("regra") == "por_hospede":
        return max(int(padrao.get("quantidade") or 1) * max(int(capacidade or 1), 1), 1)
    return na_stays


def comparar(padroes: list, capacidade, linhas: list, nomes: dict, condicoes: dict) -> list:
    """
    padroes: linhas ativas de aud_inv_padrao (servem para a regra por
             hóspede e para juntar nomes diferentes do mesmo item).
    linhas: inventário da Stays, de todos os cômodos do imóvel
            ({_idname, _i_qnt, _idcondName, note}).
    Devolve uma linha por item que o apartamento tem na Stays. Item que não
    está na lista do apartamento não vira linha nem pendência.
    """
    dono, por_id = {}, {}
    for p in padroes:
        por_id[p["id"]] = p
        for ident in p.get("ids_stays") or []:
            dono[ident] = p["id"]

    soma, conds, notas, ordem = {}, {}, {}, []
    for l in linhas:
        ident = l.get("_idname")
        if not ident:
            continue
        chave = f"p:{dono[ident]}" if ident in dono else f"s:{ident}"
        if chave not in soma:
            ordem.append(chave)
        try:
            qtd = max(int(l.get("_i_qnt") or 0), 0)
        except (TypeError, ValueError):
            qtd = 0
        soma[chave] = soma.get(chave, 0) + qtd
        conds.setdefault(chave, []).append(condicoes.get(l.get("_idcondName")))
        # Quando o item entra por equivalência (caneca contando como xícara),
        # o nome usado na Stays fica na descrição, para ninguém se perder.
        nome_stays = nomes.get(ident)
        if ident in dono and nome_stays and nome_stays.lower() != por_id[dono[ident]]["nome"].lower():
            if nome_stays not in notas.setdefault(chave, []):
                notas[chave].append(nome_stays)
        n = nota_segura(l.get("note"))
        if n:
            notas.setdefault(chave, []).append(n)

    saida = []
    for chave in ordem:
        padrao = por_id.get(int(chave[2:])) if chave.startswith("p:") else None
        tem = soma[chave]
        esperado = esperado_de(padrao, capacidade, tem)
        cond = pior_condicao(conds.get(chave, []))
        if tem < esperado:
            situacao = "abaixo"
        elif cond in CONDICAO_RUIM:
            situacao = "condição"
        else:
            situacao = "ok"
        saida.append({"chave": chave, "padrao_id": padrao["id"] if padrao else None,
                      "nome": padrao["nome"] if padrao else (nomes.get(chave[2:]) or "item sem nome na Stays"),
                      "esperado": esperado, "na_stays": tem, "condicao": cond,
                      "notas": " | ".join(notas.get(chave, []))[:400] or None,
                      "situacao": situacao})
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


def links_de(canais) -> list:
    """
    Links públicos dos anúncios a partir dos ids que a Stays guarda
    (otaChannels). Airbnb é por apartamento; Booking e Expedia abrem a
    página do prédio, que é como esses canais organizam as unidades.
    Só aceita id numérico, para nada estranho ir parar numa URL.
    """
    def num(v):
        v = str(v or "").strip()
        return v if v.isdigit() else None
    saida = []
    for c in canais or []:
        nome = c.get("name")
        if nome == "Airbnb" and num(c.get("listingId")):
            saida.append(("Airbnb", f"https://www.airbnb.com.br/rooms/{num(c.get('listingId'))}"))
        elif nome == "Bookingcom" and num(c.get("propertyId")):
            saida.append(("Booking", "https://www.booking.com/searchresults.pt-br.html?dest_type=hotel&dest_id="
                          + num(c.get("propertyId"))))
        elif nome == "Expedia" and num(c.get("propertyId")):
            saida.append(("Expedia", f"https://www.expedia.com.br/h{num(c.get('propertyId'))}.Hotel-Information"))
    return saida
