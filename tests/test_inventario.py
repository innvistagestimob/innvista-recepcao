import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventario_regras import comparar, proximo, nota_segura, esperado_de  # noqa: E402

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
    def test_quantidade_por_hospede(self):
        self.assertEqual(esperado_de(PAD[0], 4), 4)
        self.assertEqual(esperado_de(PAD[0], None), 1)
        self.assertEqual(esperado_de(PAD[2], 4), 2)

    def test_ok_abaixo_faltando(self):
        r = por_chave(comparar(PAD, 4, [
            {"_idname": "c1", "_i_qnt": 2, "_idcondName": "b"},
            {"_idname": "p2", "_i_qnt": 1, "_idcondName": "n"},
        ], NOMES, COND))
        self.assertEqual(r["p:1"]["situacao"], "abaixo")
        self.assertEqual(r["p:1"]["esperado"], 4)
        self.assertEqual(r["p:2"]["situacao"], "ok")       # id equivalente conta
        self.assertEqual(r["p:3"]["situacao"], "faltando")
        self.assertEqual(r["p:3"]["na_stays"], 0)

    def test_soma_linhas_do_mesmo_item(self):
        r = por_chave(comparar(PAD, 2, [
            {"_idname": "l1", "_i_qnt": 1, "_idcondName": "b", "note": "de chão"},
            {"_idname": "l1", "_i_qnt": 1, "_idcondName": "b", "note": "pia"},
        ], NOMES, COND))
        self.assertEqual(r["p:3"]["na_stays"], 2)
        self.assertEqual(r["p:3"]["situacao"], "ok")
        self.assertEqual(r["p:3"]["notas"], "de chão | pia")

    def test_condicao_ruim_vence(self):
        r = por_chave(comparar(PAD, 1, [
            {"_idname": "c1", "_i_qnt": 1, "_idcondName": "q"},
            {"_idname": "x9", "_i_qnt": 1, "_idcondName": "r"},
        ], NOMES, COND))
        self.assertEqual(r["p:1"]["situacao"], "condição")
        self.assertEqual(r["s:x9"]["situacao"], "condição")

    def test_fora_do_padrao(self):
        r = por_chave(comparar(PAD, 2, [{"_idname": "x9", "_i_qnt": 3, "_idcondName": "b"}], NOMES, COND))
        self.assertEqual(r["s:x9"]["situacao"], "fora do padrão")
        self.assertEqual(r["s:x9"]["nome"], "vaso decorativo")
        self.assertIsNone(r["s:x9"]["esperado"])

    def test_inventario_vazio_marca_tudo_faltando(self):
        r = comparar(PAD, 2, [], NOMES, COND)
        self.assertEqual([l["situacao"] for l in r], ["faltando"] * 3)

    def test_quantidade_estranha_nao_quebra(self):
        r = por_chave(comparar(PAD, 2, [{"_idname": "c1", "_i_qnt": "abc"}, {"_i_qnt": 1}], NOMES, COND))
        self.assertEqual(r["p:1"]["situacao"], "faltando")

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
        self.assertEqual(proximo({"pendencia": "nenhuma"}, "fora do padrão", "T1")["pendencia"], "nenhuma")


if __name__ == "__main__":
    unittest.main()
