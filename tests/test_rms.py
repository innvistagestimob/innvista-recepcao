import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rms_regras import janelas, linha_calendario, linha_reserva, lotes  # noqa: E402


def dia_stays(**extra):
    d = {"date": "2027-01-11", "avail": 1, "blockedCount": 0,
         "closedToArrival": False, "closedToDeparture": False,
         "prices": [{"minStay": 7, "_mcval": {"BRL": 166, "USD": 29}},
                    {"minStay": 1, "_mcval": {"BRL": 175, "USD": 31}},
                    {"minStay": 28, "_mcval": {"BRL": 149, "USD": 26}}]}
    d.update(extra)
    return d


class Janelas(unittest.TestCase):
    def test_365_dias_viram_5_janelas_sem_sobra(self):
        j = janelas(date(2026, 12, 28), 365)
        self.assertEqual(len(j), 5)
        self.assertEqual(j[0], ("2026-12-28", "2027-03-27"))
        self.assertEqual(j[1][0], "2027-03-28")              # não repete o dia da ponta
        self.assertEqual(j[-1][1], "2027-12-27")             # 365 dias contando o primeiro

    def test_periodo_curto(self):
        self.assertEqual(janelas(date(2027, 1, 1), 1), [("2027-01-01", "2027-01-01")])


class Calendario(unittest.TestCase):
    def test_estadia_minima_e_a_menor_faixa(self):
        l = linha_calendario("abc", dia_stays())
        self.assertEqual(l["min_stay"], 1)
        self.assertEqual(l["preco_base"], 175)
        self.assertEqual(l["precos"], {"1": 175, "7": 166, "28": 149})
        self.assertEqual(list(l["precos"]), ["1", "7", "28"])    # sempre na mesma ordem

    def test_trends_minimo_de_3_noites(self):
        l = linha_calendario("abc", dia_stays(prices=[
            {"minStay": 3, "_mcval": {"BRL": 190}}, {"minStay": 7, "_mcval": {"BRL": 167}}]))
        self.assertEqual((l["min_stay"], l["preco_base"]), (3, 190))

    def test_dia_bloqueado_sem_preco_continua_gravado(self):
        l = linha_calendario("abc", dia_stays(prices=[], avail=0, blockedCount=1))
        self.assertIsNone(l["preco_base"])
        self.assertIsNone(l["min_stay"])
        self.assertEqual((l["avail"], l["blocked_count"]), (0, 1))

    def test_preco_so_em_dolar_nao_vira_real(self):
        l = linha_calendario("abc", dia_stays(prices=[{"minStay": 1, "_mcval": {"USD": 31}}]))
        self.assertIsNone(l["preco_base"])

    def test_sem_data_ou_sem_imovel_e_descartado(self):
        self.assertIsNone(linha_calendario("abc", {"avail": 1}))
        self.assertIsNone(linha_calendario("", dia_stays()))


RESERVA = {
    "_id": "6b23ecb8aec5f0ea0c4ec42b", "id": "UN02J", "type": "booked",
    "creationDate": "2026-12-17", "creationDateTime": "2026-12-17T14:07:52.940Z",
    "lastUpdateDateTime": "2026-12-17T14:07:53.215Z",
    "checkInDate": "2027-02-13", "checkOutDate": "2027-02-16",
    "_idlisting": "681d7187771222a8e7cdf11d", "guests": 3, "partnerCode": "6068033330",
    "partner": {"name": "API booking.com", "commission": {"type": "fixed", "_mcval": {"BRL": 160.47}}},
    "price": {"currency": "BRL", "_f_total": 891.5, "hostingDetails": {
        "fees": [{"name": "Taxa de limpeza", "_f_val": 185}], "_f_nightPrice": 706.5,
        "pricePeriods": [{"days": 1, "_f_pricePerDay": 237.53}]}},
    "bookerDetails": {"name": "Fulano", "email": "x@y.z"},
}


class Reserva(unittest.TestCase):
    def test_campos_financeiros(self):
        l = linha_reserva(RESERVA)
        self.assertEqual(l["id"], "UN02J")
        self.assertEqual(l["canal"], "API booking.com")
        self.assertEqual((l["total"], l["diarias"], l["taxa_limpeza"], l["comissao_canal"]),
                         (891.5, 706.5, 185, 160.47))
        self.assertEqual(l["criada_em"], "2026-12-17T14:07:52.940Z")

    def test_nao_leva_dado_do_hospede(self):
        self.assertNotIn("Fulano", str(linha_reserva(RESERVA)))

    def test_bloqueio_nao_tem_preco_nem_canal(self):
        l = linha_reserva({"id": "UA02J", "type": "blocked", "_idlisting": "x",
                           "checkInDate": "2027-01-31", "checkOutDate": "2027-06-14"})
        self.assertEqual(l["tipo"], "blocked")
        self.assertIsNone(l["total"])
        self.assertIsNone(l["canal"])
        self.assertIsNone(l["taxa_limpeza"])

    def test_cancelada_vem_zerada_e_segue_zerada(self):
        # Quem preserva o valor antigo é o banco (rm.gravar_reservas), não aqui.
        r = dict(RESERVA, type="canceled", price={"_f_total": 0, "hostingDetails": {"fees": [], "_f_nightPrice": 0}})
        l = linha_reserva(r)
        self.assertEqual((l["tipo"], l["total"]), ("canceled", 0))

    def test_incompleta_e_descartada(self):
        self.assertIsNone(linha_reserva({"id": "A", "type": "booked", "checkInDate": "2027-01-01"}))


class Lotes(unittest.TestCase):
    def test_fatia(self):
        self.assertEqual([len(x) for x in lotes(list(range(7)), 3)], [3, 3, 1])


if __name__ == "__main__":
    unittest.main()
