import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventario_regras import comparar, proximo, nota_segura, esperado_de, links_de  # noqa: E402

PAD = [
    {"id": 1, "nome": "colher", "ids_stays": ["c1"], "regra": "por_hospede", "quantidade": 1},
    {"id": 2, "nome": "jogo de panelas", "ids_stays": ["p1", "p2"], "regra": "fixo", "quantidade": 1},
    {"id": 3, "nome": "lixeira", "ids_stays": ["l1"], "regra": "fixo", "quantidade": 2},
]
COND = {"b": "bom", "n": "novo", "r": "ruim", "q": "quebrado"}
NOMES = {"x9": "vaso decorativo"}


def por_chave(linhas):
    return {l["chave"]: l for l in linhas}


class Comparar(unittest.TestCase):
    def test_esperado(self):
        self.assertEqual(esperado_de(PAD[0], 4, 2), 4)      # por hóspede segue a capacidade
        self.assertEqual(esperado_de(PAD[0], None, 2), 1)
        self.assertEqual(esperado_de(PAD[2], 4, 1), 1)      # fixo: vale o que está na Stays
        self.assertEqual(esperado_de(None, 4, 3), 3)

    def test_so_o_que_o_apartamento_tem(self):
        r = por_chave(comparar(PAD, 4, [
            {"_idname": "c1", "_i_qnt": 2, "_idcondName": "b"},
            {"_idname": "p2", "_i_qnt": 1, "_idcondName": "n"},
        ], NOMES, COND))
        self.assertEqual(sorted(r), ["p:1", "p:2"])         # lixeira não está na lista: sem linha
        self.assertEqual(r["p:1"]["situacao"], "abaixo")
        self.assertEqual(r["p:1"]["esperado"], 4)
        self.assertEqual(r["p:2"]["situacao"], "ok")

    def test_soma_linhas_do_mesmo_item(self):
        r = por_chave(comparar(PAD, 2, [
            {"_idname": "l1", "_i_qnt": 1, "_idcondName": "b", "note": "de chão"},
            {"_idname": "l1", "_i_qnt": 1, "_idcondName": "b", "note": "pia"},
        ], NOMES, COND))
        self.assertEqual(r["p:3"]["na_stays"], 2)
        self.assertEqual(r["p:3"]["esperado"], 2)
        self.assertEqual(r["p:3"]["situacao"], "ok")
        self.assertEqual(r["p:3"]["notas"], "de chão | pia")

    def test_equivalente_guarda_o_nome_da_stays(self):
        r = por_chave(comparar(PAD, 1, [{"_idname": "p2", "_i_qnt": 1, "_idcondName": "b", "note": "Tramontina"}],
                               {"p2": "kit de panelas"}, COND))
        self.assertEqual(r["p:2"]["nome"], "jogo de panelas")
        self.assertEqual(r["p:2"]["notas"], "kit de panelas | Tramontina")

    def test_condicao_ruim_vence(self):
        r = por_chave(comparar(PAD, 1, [
            {"_idname": "c1", "_i_qnt": 1, "_idcondName": "q"},
            {"_idname": "x9", "_i_qnt": 1, "_idcondName": "r"},
        ], NOMES, COND))
        self.assertEqual(r["p:1"]["situacao"], "condição")
        self.assertEqual(r["s:x9"]["situacao"], "condição")

    def test_item_proprio_do_apartamento(self):
        r = por_chave(comparar(PAD, 2, [{"_idname": "x9", "_i_qnt": 3, "_idcondName": "b"}], NOMES, COND))
        self.assertEqual(r["s:x9"]["situacao"], "ok")
        self.assertEqual(r["s:x9"]["nome"], "vaso decorativo")
        self.assertEqual(r["s:x9"]["esperado"], 3)

    def test_inventario_vazio_nao_gera_linha(self):
        self.assertEqual(comparar(PAD, 2, [], NOMES, COND), [])

    def test_quantidade_estranha_nao_quebra(self):
        r = por_chave(comparar(PAD, 2, [{"_idname": "c1", "_i_qnt": "abc"}, {"_i_qnt": 1}], NOMES, COND))
        self.assertEqual(r["p:1"]["situacao"], "abaixo")
        self.assertEqual(r["p:1"]["na_stays"], 0)

    def test_nota_sensivel_nao_passa(self):
        self.assertIsNone(nota_segura("senha 12#"))
        self.assertIsNone(nota_segura("porta 483920"))
        self.assertIsNone(nota_segura("Wi-Fi do prédio"))
        self.assertEqual(nota_segura("  LG -  quarto e sala "), "LG - quarto e sala")
        self.assertEqual(nota_segura("3 degraus"), "3 degraus")


class Proximo(unittest.TestCase):
    def test_deficiente_abre_e_preserva_data(self):
        self.assertEqual(proximo(None, "faltando", "T2")["pendencia"], "aberta")
        self.assertEqual(proximo(None, "faltando", "T2")["aberta_em"], "T2")
        self.assertEqual(proximo({"pendencia": "aberta", "aberta_em": "T1"}, "abaixo", "T2")["aberta_em"], "T1")

    def test_corrigido_por_fora_aguarda_validacao(self):
        r = proximo({"pendencia": "aberta", "aberta_em": "T1"}, "ok", "T2")
        self.assertEqual(r["pendencia"], "aguardando validação")
        self.assertEqual(r["resolvida_em"], "T2")

    def test_nunca_fecha_sozinha(self):
        r = proximo({"pendencia": "aguardando validação", "aberta_em": "T1", "resolvida_em": "T2"}, "ok", "T3")
        self.assertEqual(r["pendencia"], "aguardando validação")
        self.assertEqual(r["resolvida_em"], "T2")

    def test_conferencia_nao_ok_segura_aberta(self):
        r = proximo({"pendencia": "aberta", "aberta_em": "T1", "conferido_ok": False}, "ok", "T2")
        self.assertEqual(r["pendencia"], "aberta")

    def test_voltou_a_faltar_reabre(self):
        r = proximo({"pendencia": "aguardando validação", "aberta_em": "T1", "resolvida_em": "T2"}, "faltando", "T3")
        self.assertEqual((r["pendencia"], r["aberta_em"], r["resolvida_em"]), ("aberta", "T3", None))

    def test_sem_pendencia_continua_sem(self):
        self.assertEqual(proximo(None, "ok", "T1")["pendencia"], "nenhuma")
        self.assertEqual(proximo({"pendencia": "nenhuma"}, "ok", "T1")["pendencia"], "nenhuma")


class Links(unittest.TestCase):
    def test_monta_os_tres_canais(self):
        r = dict(links_de([{"name": "Airbnb", "listingId": "985", "hostId": "1"},
                           {"name": "Bookingcom", "propertyId": "118", "unitId": "11801"},
                           {"name": "Expedia", "propertyId": 102}, {"name": "Website"}]))
        self.assertEqual(r["Airbnb"], "https://www.airbnb.com.br/rooms/985")
        self.assertEqual(r["Booking"], "https://www.booking.com/searchresults.pt-br.html?dest_type=hotel&dest_id=118")
        self.assertEqual(r["Expedia"], "https://www.expedia.com.br/h102.Hotel-Information")
        self.assertEqual(len(r), 3)

    def test_id_estranho_fica_de_fora(self):
        self.assertEqual(links_de([{"name": "Airbnb", "listingId": "12/../x"}, {"name": "Expedia"}]), [])
        self.assertEqual(links_de(None), [])


if __name__ == "__main__":
    unittest.main()
