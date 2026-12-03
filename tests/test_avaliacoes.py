import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from avaliacoes_regras import montar, sinal_de, tem_queixa, predio_de, grupo_de  # noqa: E402

PREDIOS = {"FR14I": "Uwin", "FR01I": "Uwin", "LC06I": "Allure"}


def booking(ident, cod, nome, hospede="h1", original=9, nota=4.5, negativo="Falta de estacionamento."):
    return {"source": "bookingcom", "_id": ident, "day": "2026-12-01", "rating": nota,
            "client": {"_id": hospede, "fName": "Fulano"},
            "apartment": {"_id": "L" + cod, "avatar": nome, "id": cod},
            "reserve": {"_id": "x", "id": "RO12J"},
            "headlineComment": "Tudo muito bom", "positiveComment": "Bem localizado",
            "negativeComment": negativo, "originalRating": original,
            "cleanRating": 3.5, "staffRating": 5, "originalServicesRating": 0}


class Regras(unittest.TestCase):
    def test_booking_repetido_vira_um_grupo(self):
        a = montar(booking("a1", "FR14I", "Uwin 1211"), PREDIOS)
        b = montar(booking("a2", "FR01I", "Uwin 1801"), PREDIOS)
        self.assertEqual(a["grupo"], b["grupo"])
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(a["canal"], "Booking")
        self.assertEqual(a["predio"], "Uwin")
        self.assertEqual(a["nota_canal"], "9/10")
        self.assertEqual(a["reserva"], "RO12J")
        self.assertEqual(a["sinal"], "comentário negativo")

    def test_hospedes_diferentes_nao_se_misturam(self):
        a = montar(booking("a1", "FR14I", "Uwin 1211", hospede="h1", negativo=""), PREDIOS)
        b = montar(booking("a2", "FR01I", "Uwin 1801", hospede="h2", negativo=""), PREDIOS)
        self.assertNotEqual(a["grupo"], b["grupo"])

    def test_nao_guarda_nome_do_hospede(self):
        a = montar(booking("a1", "FR14I", "Uwin 1211"), PREDIOS)
        self.assertNotIn("Fulano", str(a))
        self.assertNotIn("h1", str(a))

    def test_airbnb_por_apartamento(self):
        r = {"source": "airbnb", "_id": "b1", "day": "2026-11-23", "rating": 4,
             "client": {"_id": "h9"}, "apartment": {"_id": "L1", "avatar": "Allure 616", "id": "LC06I"},
             "reserve": {"id": "RH05J"}, "cleanlinessRating": 5, "valueRating": 4,
             "privateFeedback": "Porta-toalha caindo.", "publicReview": "Lugar muito limpo"}
        a = montar(r, PREDIOS)
        self.assertEqual(a["grupo"], "b1")
        self.assertEqual(a["nota_canal"], "4/5")
        self.assertEqual(a["sinal"], "recado privado")
        self.assertEqual(a["subnotas"], {"limpeza": 5, "custo-benefício": 4})

    def test_avaliacao_boa_nao_tem_sinal(self):
        self.assertIsNone(sinal_de(5, "", "", {"limpeza": 5}))
        self.assertIsNone(sinal_de(4, "sem reclamações", "", {}))
        self.assertIsNone(sinal_de(4.5, "Nada.", "", {}))

    def test_sinais(self):
        self.assertEqual(sinal_de(2.5, "", "", {}), "nota abaixo de 4")
        self.assertEqual(sinal_de(4, "", "", {"limpeza": 1, "equipe": 5}), "subnota baixa: limpeza 1")
        self.assertEqual(sinal_de(1.5, "Sujo", "", {"limpeza": 2.5}),
                         "nota abaixo de 4; comentário negativo; subnota baixa: limpeza 2,5")

    def test_queixa(self):
        self.assertTrue(tem_queixa("avisei de problemas na descarga"))
        self.assertFalse(tem_queixa("N/A"))
        self.assertFalse(tem_queixa("Gostei de tudo."))
        self.assertFalse(tem_queixa(""))

    def test_predio_sem_cadastro(self):
        self.assertEqual(predio_de("La Vida 431"), "La Vida")
        self.assertEqual(predio_de("AD 203 Helena"), "AD")
        self.assertEqual(montar(booking("a1", "ZZ99Z", "Haus Mitre 408"), PREDIOS)["predio"], "Haus Mitre")

    def test_expedia_e_registro_invalido(self):
        r = {"source": "expedia", "_id": "e1", "day": "2026-11-27", "rating": 2, "overallRating": 1,
             "client": {"_id": "h3"}, "apartment": {"id": "FR14I", "avatar": "Uwin 1211"},
             "roomCleanRating": 2, "hotelConditionRating": 0, "publicReview": "Cheiro de esgoto"}
        a = montar(r, PREDIOS)
        self.assertEqual((a["canal"], a["nota_canal"]), ("Expedia", "1/5"))
        self.assertEqual(a["sinal"], "nota abaixo de 4; subnota baixa: limpeza 2")
        self.assertTrue(a["grupo"].startswith("g"))
        self.assertIsNone(montar({"source": "airbnb", "day": "2026-11-27"}, PREDIOS))
        self.assertIsNone(montar({"_id": "x", "day": "ontem"}, PREDIOS))
        self.assertEqual(grupo_de({"_id": "s1", "day": "2026-11-27"}, "Booking", "Uwin"), "s1")


if __name__ == "__main__":
    unittest.main()
