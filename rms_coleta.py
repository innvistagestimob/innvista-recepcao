#!/usr/bin/env python3
"""
INNVISTA — RMS: coleta diária Stays → Supabase (schema rm)

Roda uma vez por dia, às 06h00 de São Paulo (ver .github/workflows/rms.yml).
SÓ LÊ a Stays: não existe aqui nenhuma chamada que altere tarifa, calendário
ou reserva. O que ela guarda é o que a Stays não guarda:

    calendário  o preço, a estadia mínima e a disponibilidade publicados para
                os próximos 365 dias de cada imóvel. A Stays não devolve o
                calendário de datas passadas, então o que não for coletado
                hoje não se recupera depois.
    reservas    com valores. A Stays zera o valor de reserva cancelada; o
                banco preserva o último valor conhecido.

O banco grava só o que mudou desde a última coleta (rm.gravar_calendario),
então rodar duas vezes no mesmo dia não duplica nada.

Uso:
    python rms_coleta.py                         # coleta do dia
    python rms_coleta.py --historico 2023-12-01  # carga das reservas antigas
    python rms_coleta.py --so reservas           # só uma das etapas

Variáveis de ambiente: as mesmas do sync_stays.py.
"""

import os
import sys
import json
import time
import base64
import argparse
from datetime import date, datetime, timedelta, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from rms_regras import TIPOS, janelas, linha_calendario, linha_reserva, lotes

VERSAO = "rms v0.2 (estoque por unidade nos grupos de preço e de clone)"

TZ = timezone(timedelta(hours=-3))          # America/Sao_Paulo
HORIZONTE = 365                             # dias de calendário à frente
RESERVAS_ATRAS = 30                         # reservas que tocam os últimos N dias
TEMPO_LIMITE = 60                           # segundos por chamada HTTP
PAUSA = 0.2                                 # respiro entre chamadas à Stays
PAGINA_RESERVAS = 20                        # teto real do endpoint paginado
# O papel do PostgREST tem statement_timeout de 8 s. Lotes pequenos mantêm
# cada gravação bem abaixo disso.
LOTE_CALENDARIO = 1500
LOTE_RESERVAS = 300


def env(nome: str) -> str:
    v = os.environ.get(nome, "").strip()
    if not v:
        sys.exit(f"Falta a variável de ambiente {nome}")
    return v


def log(msg: str) -> None:
    print(f"{datetime.now(TZ):%H:%M:%S}  {msg}", flush=True)


def hoje() -> date:
    return datetime.now(TZ).date()


class Cliente:
    """Stays (leitura) e Supabase (gravação por função), com retentativa."""

    def __init__(self):
        self.stays = env("STAYS_DOMAIN").rstrip("/") + "/external/v1"
        chave = f'{env("STAYS_CLIENT_ID")}:{env("STAYS_CLIENT_SECRET")}'
        self.stays_head = {"Authorization": "Basic " + base64.b64encode(chave.encode()).decode(),
                           "Accept": "application/json"}

        self.sb = env("SUPABASE_URL").rstrip("/")
        for sufixo in ("/rest/v1", "/rest"):
            if self.sb.endswith(sufixo):
                self.sb = self.sb[: -len(sufixo)]
        sb_key = env("SUPABASE_SERVICE_KEY")
        self.sb_head = {"apikey": sb_key, "Content-Type": "application/json"}
        if not sb_key.startswith("sb_secret_"):          # chave legada (eyJ...)
            self.sb_head["Authorization"] = f"Bearer {sb_key}"

        self.http = requests.Session()
        # Retentativa só em GET: as gravações têm o próprio tratamento de erro.
        politica = Retry(total=4, backoff_factor=0.5, status_forcelist=(429, 500, 502, 503, 504),
                         allowed_methods=frozenset(["GET"]), raise_on_status=False)
        self.http.mount("https://", HTTPAdapter(max_retries=politica))

    # ---- Stays: somente GET ---------------------------------------------

    def stays_get(self, caminho: str, params) -> list:
        r = self.http.get(self.stays + caminho, headers=self.stays_head,
                          params=params, timeout=TEMPO_LIMITE)
        r.raise_for_status()
        dados = r.json()
        time.sleep(PAUSA)
        return dados if isinstance(dados, list) else []

    def stays_paginado(self, caminho: str, params: list, limite: int) -> list:
        """Pagina até vir página incompleta, sem supor o tamanho máximo."""
        saida, pulo = [], 0
        while True:
            pagina = self.stays_get(caminho, params + [("limit", limite), ("skip", pulo)])
            saida += pagina
            if len(pagina) < limite:
                return saida
            pulo += limite

    # ---- Supabase -------------------------------------------------------

    def rpc(self, funcao: str, corpo: dict):
        r = self.http.post(f"{self.sb}/rest/v1/rpc/{funcao}", headers=self.sb_head,
                           data=json.dumps(corpo, default=str), timeout=TEMPO_LIMITE)
        if r.status_code >= 300:
            raise RuntimeError(f"{funcao}: HTTP {r.status_code} — {r.text[:400]}")
        return r.json() if r.text else None


# --------------------------------------------------------------------
# Etapas
# --------------------------------------------------------------------

def imoveis_vendaveis(c: Cliente) -> list:
    """Ativos e ocultos: os dois recebem reserva, então os dois têm preço."""
    saida = []
    for status in ("active", "hidden"):
        saida += c.stays_paginado("/content/listings", [("status", status)], 100)
    vistos, unicos = set(), []
    for l in saida:
        if l.get("_id") and l["_id"] not in vistos:
            vistos.add(l["_id"])
            unicos.append(l)
    return unicos


def etapa_calendario(c: Cliente, dia: date) -> dict:
    imoveis = imoveis_vendaveis(c)
    fatias = janelas(dia, HORIZONTE)
    recebidas = alteradas = 0
    falhas = []

    for i, im in enumerate(imoveis, 1):
        lid = im["_id"]
        try:
            linhas = []
            for de, ate in fatias:
                dias = c.stays_get(f"/calendar/listing/{lid}",
                                   {"from": de, "to": ate, "includeBlockedCount": "true",
                                    # Anúncio mestre de grupo (ex.: "Brera 25 -- Units: 3")
                                    # devolve por padrão o estoque do grupo INTEIRO. Como
                                    # as outras unidades do grupo também são coletadas,
                                    # isso contaria cada uma duas vezes. Com estes dois
                                    # parâmetros cada anúncio responde só pela própria
                                    # unidade; o total do grupo é a soma, feita no banco.
                                    "ignorePriceGroupUnits": "true",
                                    "ignoreCloneGroupUnits": "true"})
                linhas += [l for l in (linha_calendario(lid, d) for d in dias) if l]
            for pedaco in lotes(linhas, LOTE_CALENDARIO):
                r = c.rpc("rm_gravar_calendario",
                          {"p_data": dia.isoformat(), "p_fonte": "stays_calendar", "p_rows": pedaco})
                recebidas += (r or {}).get("recebidas", 0)
                alteradas += (r or {}).get("alteradas", 0)
        except Exception as e:
            # Um imóvel com problema não derruba os outros — mas a execução
            # sai marcada como incompleta, nunca como ok.
            falhas.append({"listing_id": lid, "nome": im.get("internalName"),
                           "erro": f"{type(e).__name__}: {e}"[:300]})
        if i % 20 == 0:
            log(f"  calendário: {i}/{len(imoveis)} imóveis")

    log(f"calendário: {len(imoveis)} imóveis, {recebidas} dias lidos, "
        f"{alteradas} mudaram desde a última coleta, {len(falhas)} falha(s)")
    return {"imoveis": len(imoveis), "dias_lidos": recebidas,
            "dias_alterados": alteradas, "falhas": falhas}


def etapa_reservas(c: Cliente, de: date, ate: date) -> dict:
    """
    Tudo o que ocupa algum imóvel entre `de` e `ate`, de todos os tipos.

    dateType "included" traz qualquer estadia que encoste na janela. As
    janelas são de 90 dias; a mesma reserva pode vir em duas, e por isso o
    dicionário por id.
    """
    por_id, lidas = {}, 0
    for j_de, j_ate in janelas(de, (ate - de).days + 1):
        params = [("from", j_de), ("to", j_ate), ("dateType", "included")]
        params += [("type", t) for t in TIPOS]
        brutas = c.stays_paginado("/booking/reservations", params, PAGINA_RESERVAS)
        lidas += len(brutas)
        for r in brutas:
            linha = linha_reserva(r)
            if linha:
                por_id[linha["id"]] = linha

    gravadas = 0
    for pedaco in lotes(list(por_id.values()), LOTE_RESERVAS):
        gravadas += c.rpc("rm_gravar_reservas", {"p_rows": pedaco}) or 0

    por_tipo = {}
    for l in por_id.values():
        por_tipo[l["tipo"]] = por_tipo.get(l["tipo"], 0) + 1
    log(f"reservas: {lidas} lidas, {len(por_id)} únicas, {gravadas} gravadas "
        f"({', '.join(f'{k}={v}' for k, v in sorted(por_tipo.items()))})")
    return {"lidas": lidas, "unicas": len(por_id), "gravadas": gravadas, "por_tipo": por_tipo}


def executar(c: Cliente, etapa: str, funcao) -> bool:
    """Roda uma etapa e registra o resultado em rm.execucao. Devolve se foi ok."""
    ident = c.rpc("rm_execucao", {"p_id": None, "p_etapa": etapa,
                                  "p_status": "rodando", "p_detalhes": None})
    try:
        detalhes = funcao()
        status = "incompleto" if detalhes.get("falhas") else "ok"
    except Exception as e:
        detalhes, status = {"erro": f"{type(e).__name__}: {e}"[:1000]}, "erro"
        log(f"❌ {etapa}: {detalhes['erro']}")
    c.rpc("rm_execucao", {"p_id": ident, "p_etapa": etapa,
                          "p_status": status, "p_detalhes": detalhes})
    return status == "ok"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--historico", metavar="AAAA-MM-DD",
                    help="carrega as reservas desde esta data (uma vez só)")
    ap.add_argument("--so", choices=["calendario", "reservas"],
                    help="roda só uma etapa")
    args = ap.parse_args()

    log(VERSAO)
    c = Cliente()
    dia = hoje()
    ok = True

    if args.historico:
        desde = date.fromisoformat(args.historico)
        ok &= executar(c, "reservas_historico", lambda: etapa_reservas(c, desde, dia))
    else:
        if args.so in (None, "reservas"):
            ok &= executar(c, "reservas", lambda: etapa_reservas(
                c, dia - timedelta(days=RESERVAS_ATRAS), dia + timedelta(days=HORIZONTE)))
        if args.so in (None, "calendario"):
            ok &= executar(c, "calendario", lambda: etapa_calendario(c, dia))

    log("✅ concluído" if ok else "⚠️ concluído com etapa incompleta ou com erro")
    # Sai com erro quando algo falhou: o GitHub avisa por e-mail, e ninguém
    # trata coleta parcial como coleta completa.
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
