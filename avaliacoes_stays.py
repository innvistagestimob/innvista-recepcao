#!/usr/bin/env python3
"""
Avaliações de hóspedes: Stays → Supabase (tabela aud_avaliacoes).

Roda toda segunda às 07:00 de São Paulo (.github/workflows/avaliacoes.yml),
pelo botão "Buscar na Stays agora" da aba Avaliações da auditoria, ou na
mão pelo "Run workflow".

O que faz:
  1. Lê na Stays as avaliações dos últimos DIAS_JANELA dias (Airbnb, Booking
     e Expedia). Na primeira vez, com a tabela vazia, lê desde INICIO.
  2. Grava cada uma em aud_avaliacoes, já com o prédio, o grupo (Booking e
     Expedia por prédio, Airbnb por apartamento) e o sinal de problema.
No fim grava uma linha em aud_rodadas, com data, hora e o resumo.

Só LÊ a Stays. Só grava em aud_avaliacoes e aud_rodadas. O tratamento
(situação, resumo, manutenção, rascunho de resposta) fica em
aud_avaliacoes_tratativa, que esta rotina nunca toca. O nome e o contato
do hóspede não são gravados.
"""

import sys
import json
import time
from datetime import datetime, timedelta

from sync_stays import (HTTP, STAYS, STAYS_AUTH, SB, SB_HEAD, TZ, TEMPO_LIMITE,
                        PAUSA_PAGINA, gravar, consultar, log)
from avaliacoes_regras import montar

VERSAO = "v1.0"
# A direção decidiu (03/12/2026) considerar só de outubro de 2026 em diante.
INICIO = "2026-10-01"
# A rotina é semanal; três semanas de sobreposição cobrem uma rodada que
# falhe e a avaliação que a Stays só recebe dias depois da saída.
DIAS_JANELA = 21
PAGINA = 100


def stays_avaliacoes(de: str, ate: str) -> list:
    """GET /reviews/guest, paginado (página começa em zero)."""
    saida, pagina = [], 0
    while True:
        r = HTTP.get(f"{STAYS}/external/v1/reviews/guest",
                     headers={"Authorization": STAYS_AUTH, "Accept": "application/json"},
                     params={"from": de, "to": ate, "limit": PAGINA, "page": pagina},
                     timeout=TEMPO_LIMITE)
        r.raise_for_status()
        dados = r.json()
        lote = dados.get("reviewList") if isinstance(dados, dict) else dados
        if not isinstance(lote, list):
            raise RuntimeError("resposta inesperada da Stays em reviews/guest")
        saida += lote
        if len(lote) < PAGINA:
            return saida
        pagina += 1
        time.sleep(PAUSA_PAGINA)
        if pagina > 100:                     # trava de segurança
            log("avaliações: passou de 100 páginas, parando")
            return saida


def main() -> int:
    agora = datetime.now(TZ)
    hoje = agora.date().isoformat()
    log(f"avaliações {VERSAO}")

    vazia = not consultar("aud_avaliacoes", {"select": "id", "limit": 1})
    de = INICIO if vazia else max(INICIO, (agora.date() - timedelta(days=DIAS_JANELA)).isoformat())
    predios = {a["codigo"]: a["predio"] for a in
               consultar("aud_apartamentos", {"select": "codigo,predio"}) if a.get("predio")}

    brutas = stays_avaliacoes(de, hoje)
    linhas, vistos = [], set()
    for r in brutas:
        linha = montar(r, predios)
        if not linha or linha["id"] in vistos:
            continue
        vistos.add(linha["id"])
        linha["sincronizado_em"] = agora.isoformat()
        linhas.append(linha)
    gravar("aud_avaliacoes", linhas, "id")

    com_sinal = len({l["grupo"] for l in linhas if l["sinal"]})
    por_canal = {}
    for l in linhas:
        por_canal[l["canal"]] = por_canal.get(l["canal"], 0) + 1
    canais = ", ".join(f"{c} {n}" for c, n in sorted(por_canal.items())) or "nenhuma"
    resumo = (f"{len(linhas)} avaliações lidas na Stays de {de} a {hoje} ({canais}); "
              f"{com_sinal} com nota abaixo de 4, comentário negativo, recado privado ou subnota baixa.")
    log(resumo)

    r = HTTP.post(f"{SB}/rest/v1/aud_rodadas", headers={**SB_HEAD, "Prefer": "return=minimal"},
                  timeout=TEMPO_LIMITE, data=json.dumps({
                      "data": agora.isoformat(), "tipo": "Avaliações semanais (automático)",
                      "escopo": "Avaliações de hóspedes na Stays (Airbnb, Booking e Expedia)",
                      "verificado": resumo,
                      "nao_verificado": "Se a avaliação já tem resposta publicada no canal; "
                                        "o teor do recado privado (pode ser só um elogio).",
                      "responsavel": f"avaliacoes_stays.py {VERSAO}",
                      "registrado_por": "avaliacoes_stays"}))
    if r.status_code >= 300:
        log(f"⚠️ rodada não registrada: HTTP {r.status_code} — {r.text[:200]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
