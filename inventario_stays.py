#!/usr/bin/env python3
"""
Inventário da auditoria: Stays → Supabase (tabelas aud_inv_*).

Roda toda segunda à 01:00 de São Paulo (.github/workflows/inventario.yml)
ou na mão, pelo botão "Run workflow".

O que faz, para cada apartamento de aud_apartamentos:
  1. Lê o inventário cadastrado na Stays (todos os cômodos).
  2. A base é a lista do próprio apartamento na Stays. A única regra por
     cima é a dos itens "por hóspede" de aud_inv_padrao (talheres, pratos,
     copos…), que precisam acompanhar a capacidade do apartamento.
  3. Abre pendência para item por hóspede abaixo da capacidade ou item em
     condição ruim/quebrado.
  4. Pendência que aparece corrigida na Stays vira "aguardando validação".
     NUNCA fecha sozinha: quem fecha é a conferência no painel.
No fim grava uma linha em aud_rodadas, com data, hora e o resumo.

Só LÊ a Stays. Só grava em aud_inv_itens e aud_rodadas. As colunas de
conferência (conferido_*, observacao) não entram no payload, então o que o master
registrou no painel nunca é sobrescrito.
"""

import sys
import json
import time
from datetime import datetime

from sync_stays import (HTTP, STAYS, STAYS_AUTH, SB, SB_HEAD, TZ, TEMPO_LIMITE,
                        PAUSA_PAGINA, gravar, log, stays_listings)
from inventario_regras import comparar, proximo, links_de

VERSAO = "v1.2"
CABECALHO_STAYS = {"Authorization": STAYS_AUTH, "Accept": "application/json"}
# Acima disto de apartamentos sem leitura, a rodada é dada como falha.
LIMITE_DE_FALHAS = 0.2


def stays_get(caminho: str):
    r = HTTP.get(f"{STAYS}/external/v1/{caminho}", headers=CABECALHO_STAYS, timeout=TEMPO_LIMITE)
    r.raise_for_status()
    return r.json()


def traducao(caminho: str) -> dict:
    """id → nome em português."""
    saida = {}
    for x in stays_get(caminho) or []:
        t = x.get("_mstitle") or {}
        nome = t.get("pt_BR") or t.get("pt_PT") or t.get("en_US")
        if x.get("_id") and nome:
            saida[x["_id"]] = str(nome).strip()
    return saida


def tudo(tabela: str, params: dict) -> list:
    """Leitura paginada: o PostgREST corta em 1000 linhas por pedido."""
    saida, pulo = [], 0
    while True:
        r = HTTP.get(f"{SB}/rest/v1/{tabela}", headers=SB_HEAD, timeout=TEMPO_LIMITE,
                     params={**params, "order": "id", "limit": 1000, "offset": pulo})
        r.raise_for_status()
        pagina = r.json()
        saida += pagina
        if len(pagina) < 1000:
            return saida
        pulo += 1000


def apagar(tabela: str, ids: list) -> None:
    for i in range(0, len(ids), 100):
        r = HTTP.delete(f"{SB}/rest/v1/{tabela}", headers={**SB_HEAD, "Prefer": "return=minimal"},
                        params={"id": f"in.({','.join(str(x) for x in ids[i:i + 100])})"},
                        timeout=TEMPO_LIMITE)
        if r.status_code >= 300:
            raise RuntimeError(f"{tabela} delete: HTTP {r.status_code} — {r.text[:300]}")


def inventario_do_imovel(listing_id: str) -> list:
    comodos = stays_get(f"content/listing-rooms/{listing_id}")
    if not isinstance(comodos, list):
        raise RuntimeError("resposta inesperada da Stays")
    linhas = []
    for c in comodos:
        linhas += c.get("inventory") or []
    return linhas


def passo_links(codigos: set) -> int:
    """
    Links dos anúncios (Airbnb, Booking, Expedia) em aud_links.

    Só INSERE o que falta (ignore-duplicates): um link corrigido à mão no
    painel nunca é sobrescrito. Nunca derruba a rotina de inventário.
    """
    try:
        linhas = []
        for l in stays_listings("active"):
            cod = l.get("id")
            if cod not in codigos:
                continue
            for canal, url in links_de(l.get("otaChannels")):
                linhas.append({"codigo": cod, "canal": canal, "url": url,
                               "origem": "stays", "registrado_por": "inventario_stays"})
        if linhas:
            r = HTTP.post(f"{SB}/rest/v1/aud_links",
                          headers={**SB_HEAD, "Prefer": "resolution=ignore-duplicates,return=minimal"},
                          params={"on_conflict": "codigo,canal"},
                          data=json.dumps(linhas), timeout=TEMPO_LIMITE)
            if r.status_code >= 300:
                raise RuntimeError(f"aud_links: HTTP {r.status_code} — {r.text[:300]}")
        log(f"links: {len(linhas)} links de anúncio vistos na Stays")
        return len(linhas)
    except Exception as e:
        log(f"⚠️ links ignorados nesta rodada: {type(e).__name__}: {e}")
        return 0


def main() -> int:
    agora = datetime.now(TZ).isoformat()
    log(f"inventário {VERSAO}")

    padroes = tudo("aud_inv_padrao", {"select": "id,nome,ids_stays,regra,quantidade", "ativo": "eq.true"})
    if not padroes:
        log("lista padrão vazia — nada a fazer")
        return 1
    aptos = tudo("aud_apartamentos", {"select": "id,codigo,listing_id,capacidade"})
    antigos = {}
    for l in tudo("aud_inv_itens", {"select": "id,codigo,chave,pendencia,aberta_em,resolvida_em,conferido_ok"}):
        antigos.setdefault(l["codigo"], {})[l["chave"]] = l
    nomes = traducao("translation/inventory-items")
    condicoes = traducao("translation/inventory-items-conditions")
    log(f"{len(padroes)} itens no padrão, {len(aptos)} apartamentos, {len(nomes)} nomes de item na Stays")

    gravar_linhas, apagar_ids, falhas, sem_cadastro = [], [], [], 0
    for a in aptos:
        cod = a["codigo"]
        if not a.get("listing_id"):
            falhas.append(f"{cod} (sem id da Stays)")
            continue
        try:
            linhas = inventario_do_imovel(a["listing_id"])
        except Exception as e:
            # Sem leitura não se conclui nada: o apartamento fica como estava.
            falhas.append(f"{cod} ({type(e).__name__})")
            continue
        if not linhas:
            sem_cadastro += 1
        velhos = antigos.get(cod, {})
        novas = comparar(padroes, a.get("capacidade"), linhas, nomes, condicoes)
        for n in novas:
            n.update(proximo(velhos.get(n["chave"]), n["situacao"], agora))
            n.update({"codigo": cod, "lido_em": agora})
            gravar_linhas.append(n)
        vistas = {n["chave"] for n in novas}
        apagar_ids += [v["id"] for k, v in velhos.items() if k not in vistas]
        time.sleep(PAUSA_PAGINA)

    lidos = len(aptos) - len(falhas)
    gravar("aud_inv_itens", gravar_linhas, "codigo,chave")
    apagar("aud_inv_itens", apagar_ids)

    abertas = sum(1 for l in gravar_linhas if l["pendencia"] == "aberta")
    aguardando = sum(1 for l in gravar_linhas if l["pendencia"] == "aguardando validação")
    com_pendencia = len({l["codigo"] for l in gravar_linhas if l["pendencia"] == "aberta"})
    vencidas = "não verificado"
    try:
        r = HTTP.get(f"{SB}/rest/v1/aud_v_apartamentos", headers=SB_HEAD, timeout=TEMPO_LIMITE,
                     params={"select": "codigo", "proxima_validacao": f"lt.{agora[:10]}"})
        r.raise_for_status()
        vencidas = str(len(r.json()))
    except Exception as e:
        log(f"⚠️ não deu para contar validações vencidas: {type(e).__name__}")

    resumo = (f"{lidos} de {len(aptos)} apartamentos lidos na Stays; "
              f"{abertas} pendências de inventário abertas em {com_pendencia} apartamentos; "
              f"{aguardando} aguardando validação; {sem_cadastro} apartamentos sem inventário "
              f"cadastrado na Stays; validações vencidas: {vencidas}.")
    log(resumo)
    r = HTTP.post(f"{SB}/rest/v1/aud_rodadas", headers={**SB_HEAD, "Prefer": "return=minimal"},
                  timeout=TEMPO_LIMITE, data=json.dumps({
                      "data": agora, "tipo": "Inventário semanal (automático)",
                      "escopo": "Inventário de cada apartamento na Stays; itens por hóspede conferidos contra a capacidade",
                      "verificado": resumo,
                      "nao_verificado": ("Sem leitura: " + ", ".join(falhas)) if falhas
                                        else "Presença física dos itens (depende da conferência no local).",
                      "responsavel": f"inventario_stays.py {VERSAO}",
                      "registrado_por": "inventario_stays"}))
    if r.status_code >= 300:
        log(f"⚠️ rodada não registrada: HTTP {r.status_code} — {r.text[:200]}")
        return 1
    if falhas:
        log("sem leitura: " + ", ".join(falhas))
    passo_links({a["codigo"] for a in aptos})
    return 1 if len(falhas) > len(aptos) * LIMITE_DE_FALHAS else 0


if __name__ == "__main__":
    sys.exit(main())
