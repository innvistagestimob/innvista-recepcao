"""
INNVISTA — RMS: conversões puras (sem rede, sem banco).

Transformam o que a Stays devolve no formato das tabelas rm.calendario_historico
e rm.reserva. Ficam separadas do rms_coleta.py para poderem ser testadas sem
credencial nenhuma (tests/test_rms.py).
"""

from datetime import date, timedelta

MOEDA = "BRL"

# Tipos que a Stays usa em /booking/reservations. Reserva vendida é só
# reserved, booked e contract; blocked e maintenance tiram a noite do
# inventário vendável e nunca contam como demanda.
TIPOS = ["reserved", "booked", "contract", "canceled", "blocked", "maintenance"]


def janelas(inicio: date, dias: int, passo: int = 90) -> list:
    """
    Fatia `dias` a partir de `inicio` em janelas de até `passo` dias.

    O calendário da Stays é consultado em janelas de 90 dias. As pontas são
    inclusivas e não se sobrepõem: 365 dias viram 5 janelas.
    """
    saida, d, fim = [], inicio, inicio + timedelta(days=dias - 1)
    while d <= fim:
        ate = min(d + timedelta(days=passo - 1), fim)
        saida.append((d.isoformat(), ate.isoformat()))
        d = ate + timedelta(days=1)
    return saida


def _valor(mcval) -> float | None:
    """Preço em reais de um objeto _mcval ({"BRL": 175, "USD": 31})."""
    if isinstance(mcval, dict) and mcval.get(MOEDA) is not None:
        return float(mcval[MOEDA])
    return None


def linha_calendario(listing_id: str, d: dict) -> dict | None:
    """
    Um dia do calendário da Stays → uma linha de rm.calendario_historico.

    A Stays não tem campo de estadia mínima: ela é a MENOR faixa minStay que
    tem preço no dia. No Trends, por exemplo, a menor faixa é 3 — e é assim
    que a regra do condomínio aparece nos dados.

    Dia sem preço nenhum continua sendo gravado (com preco_base nulo): a
    disponibilidade e os bloqueios interessam mesmo sem tarifa.
    """
    dia = str(d.get("date") or "")[:10]
    if not listing_id or len(dia) != 10:
        return None

    precos = {}
    for p in d.get("prices") or []:
        v = _valor(p.get("_mcval"))
        if p.get("minStay") is not None and v is not None:
            precos[int(p["minStay"])] = v

    min_stay = min(precos) if precos else None
    return {
        "listing_id": listing_id,
        "data_estadia": dia,
        "min_stay": min_stay,
        "preco_base": precos[min_stay] if precos else None,
        # Chave em texto e em ordem: o banco compara o JSON inteiro para
        # saber se o dia mudou, então a mesma tarifa tem de gerar o mesmo JSON.
        "precos": {str(k): precos[k] for k in sorted(precos)},
        "avail": d.get("avail"),
        "blocked_count": d.get("blockedCount"),
        "cta": bool(d.get("closedToArrival")),
        "ctd": bool(d.get("closedToDeparture")),
    }


def linha_reserva(r: dict) -> dict | None:
    """
    Uma reserva (ou bloqueio) da Stays → uma linha de rm.reserva.

    Guarda só o que o RMS usa. Nome, telefone e e-mail do hóspede ficam de
    fora de propósito: precificação não precisa de dado pessoal.
    """
    ident = r.get("id") or r.get("_id")
    listing = r.get("_idlisting")
    check_in = str(r.get("checkInDate") or "")[:10]
    check_out = str(r.get("checkOutDate") or "")[:10]
    tipo = str(r.get("type") or "").strip().lower()
    if not (ident and listing and tipo and len(check_in) == 10 and len(check_out) == 10):
        return None

    preco = r.get("price") or {}
    hospedagem = preco.get("hostingDetails") or {}
    parceiro = r.get("partner") or {}
    comissao = (parceiro.get("commission") or {}).get("_mcval")
    taxas = [t.get("_f_val") or 0 for t in hospedagem.get("fees") or []]

    return {
        "id": ident,
        "codigo": r.get("partnerCode"),
        "listing_id": listing,
        "tipo": tipo,
        "criada_em": r.get("creationDateTime") or r.get("creationDate"),
        "check_in": check_in,
        "check_out": check_out,
        "hospedes": r.get("guests"),
        "canal": parceiro.get("name") or (r.get("agent") or {}).get("name"),
        "total": preco.get("_f_total"),
        "diarias": hospedagem.get("_f_nightPrice"),
        "taxa_limpeza": sum(taxas) if taxas else None,
        "comissao_canal": _valor(comissao),
        "diarias_detalhe": hospedagem.get("pricePeriods"),
        "atualizado_stays": r.get("lastUpdateDateTime"),
    }


def lotes(itens: list, tamanho: int):
    for i in range(0, len(itens), tamanho):
        yield itens[i:i + tamanho]
