"""
Regras das avaliações de hóspedes (sem rede, sem banco: só transformação).

Usadas por avaliacoes_stays.py e testadas em tests/test_avaliacoes.py.

Duas decisões da direção moram aqui:
  - Booking e Expedia são tratadas POR PRÉDIO; Airbnb POR APARTAMENTO.
    Quando o mesmo hóspede reserva vários apartamentos, o Booking repete a
    mesma avaliação em cada um: todas recebem o mesmo `grupo`.
  - Só merece atenção a avaliação com nota abaixo de 4 ou com reclamação.
    Avaliação boa não é pendência.
"""

import re
import hashlib

CANAIS = {"bookingcom": "Booking", "booking": "Booking", "airbnb": "Airbnb", "expedia": "Expedia"}

# Nome curto de cada subnota, para o painel e para o texto do sinal.
SUBNOTAS = {
    "cleanRating": "limpeza", "cleanlinessRating": "limpeza", "roomCleanRating": "limpeza",
    "facilitiesRating": "instalações", "hotelConditionRating": "instalações",
    "roomAmenitiesScoreRating": "comodidades", "locationRating": "localização",
    "staffRating": "equipe", "communicationRating": "comunicação",
    "valueRating": "custo-benefício", "accuracyRating": "anúncio",
    "checkinRating": "check-in", "ecoFriendlinessRating": "sustentabilidade",
}
SUBNOTA_BAIXA = 2.5        # em escala de 0 a 5; zero quer dizer "não avaliado"

# "Ponto negativo" preenchido só para dizer que não houve nenhum.
SEM_QUEIXA = re.compile(
    r"^(nada|n/?a|nenhum[a]?|sem reclama[cç][aã]o|sem reclama[cç][oõ]es|nada a (declarar|reclamar)|"
    r"n[aã]o( h[aá]| tem| teve)?( nada)?|tudo ([oó]timo|perfeito|certo|ok)|gostei de tudo|"
    r"nothing|none|no|-+|\.+)[\s.!]*$",
    re.IGNORECASE)


def texto(v) -> str:
    return str(v or "").strip()


def predio_de(apartamento: str) -> str:
    """'La Vida 431' → 'La Vida'; 'AD 203 Helena' → 'AD'. Só para quando o cadastro não tem o prédio."""
    partes = texto(apartamento).split()
    fica = []
    for p in partes:
        if any(c.isdigit() for c in p):
            break
        fica.append(p)
    return " ".join(fica) or texto(apartamento)


def numero(v) -> str:
    return f"{float(v):g}".replace(".", ",")


def nota_canal(r: dict, canal: str) -> str:
    if canal == "Booking" and r.get("originalRating") is not None:
        return numero(r["originalRating"]) + "/10"
    if canal == "Expedia" and r.get("overallRating") is not None:
        return numero(r["overallRating"]) + "/5"
    if r.get("rating") is not None:
        return numero(r["rating"]) + "/5"
    return ""


def subnotas_de(r: dict) -> dict:
    saida = {}
    for chave, nome in SUBNOTAS.items():
        v = r.get(chave)
        if isinstance(v, (int, float)) and v > 0:
            saida[nome] = min(v, saida.get(nome, v))
    return saida


def tem_queixa(negativo: str) -> bool:
    return bool(negativo) and not SEM_QUEIXA.match(negativo)


def sinal_de(nota, negativo: str, privado: str, subnotas: dict) -> str | None:
    """Motivos pelos quais a avaliação merece ser olhada; None se não há nenhum."""
    motivos = []
    if isinstance(nota, (int, float)) and nota < 4:
        motivos.append("nota abaixo de 4")
    if tem_queixa(negativo):
        motivos.append("comentário negativo")
    if privado:
        motivos.append("recado privado")
    baixas = [f"{nome} {numero(v)}" for nome, v in sorted(subnotas.items()) if v <= SUBNOTA_BAIXA]
    if baixas:
        motivos.append("subnota baixa: " + ", ".join(baixas))
    return "; ".join(motivos) or None


def grupo_de(r: dict, canal: str, predio: str) -> str:
    """
    Airbnb: cada avaliação é um grupo. Booking e Expedia: mesmo hóspede, mesmo
    dia, mesmo prédio e mesma nota = uma avaliação só, repetida por apartamento.
    O id do hóspede entra só no hash; nome e contato não são guardados.
    """
    ident = texto(r.get("_id"))
    if canal == "Airbnb":
        return ident
    hospede = texto((r.get("client") or {}).get("_id"))
    if not hospede:
        return ident
    base = "|".join([canal, texto(r.get("day"))[:10], predio.lower(), hospede,
                     texto(r.get("originalRating", r.get("overallRating", r.get("rating"))))])
    return "g" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]


def montar(r: dict, predios: dict) -> dict | None:
    """Uma avaliação da Stays → uma linha de aud_avaliacoes. None se não dá para identificar."""
    ident, dia = texto(r.get("_id")), texto(r.get("day"))[:10]
    if not ident or not re.match(r"^\d{4}-\d{2}-\d{2}$", dia):
        return None
    canal = CANAIS.get(texto(r.get("source")).lower(), "Outro")
    apto = r.get("apartment") or {}
    codigo, nome = texto(apto.get("id")) or None, texto(apto.get("avatar")) or None
    predio = predios.get(codigo) or (predio_de(nome) if nome else None)
    negativo, privado = texto(r.get("negativeComment")), texto(r.get("privateFeedback"))
    subnotas = subnotas_de(r)
    nota = r.get("rating") if isinstance(r.get("rating"), (int, float)) else None
    return {
        "id": ident,
        "grupo": grupo_de(r, canal, predio or ""),
        "canal": canal,
        "dia": dia,
        "nota": nota,
        "nota_canal": nota_canal(r, canal) or None,
        "listing_id": texto(apto.get("_id")) or None,
        "codigo": codigo,
        "apartamento": nome,
        "predio": predio,
        "reserva": texto((r.get("reserve") or {}).get("id")) or None,
        "titulo": texto(r.get("headlineComment"))[:1000] or None,
        "positivo": texto(r.get("positiveComment"))[:4000] or None,
        "negativo": negativo[:4000] or None,
        "publico": texto(r.get("publicReview"))[:6000] or None,
        "privado": privado[:6000] or None,
        "subnotas": subnotas or None,
        "sinal": sinal_de(nota, negativo, privado, subnotas),
    }
