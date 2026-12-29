"""Verifica o mesmo comportamento do formulário e do processo agendado."""
import unittest
from test_golos_partes import APP, CRON, JOGO, previsao
from scripts.handicap import LINHAS_HANDICAP, TIPOS_HANDICAP, opcoes_handicap, probabilidade_handicap
from scripts.golos_partes import contradicao_golos_partes


def partida(h, a, **kwargs):
    return {"status": "FINISHED", "score": {"regularTime": {"home": h, "away": a}, **kwargs}}


class TestHandicap(unittest.TestCase):
    def test_todas_linhas_e_as_duas_equipas(self):
        for h, a in [(0, 0), (1, 0), (2, 0), (0, 2), (5, 0), (0, 5), (3, 1)]:
            for tipo, lado in TIPOS_HANDICAP.items():
                for linha in LINHAS_HANDICAP:
                    with self.subTest(h=h, a=a, tipo=tipo, linha=linha):
                        p = previsao(tipo, linha)
                        r = APP["avaliar_previsao"](p, partida(h, a))
                        self.assertEqual(r, CRON["assess_football"](p, partida(h, a)))
                        self.assertEqual(r[0], f"{h}-{a}")
                        self.assertEqual(r[2], (h-a if lado=="home" else a-h)+float(linha)>0)

    def test_prolongamento_e_dados_incompletos(self):
        p = previsao("handicap_casa", "-1.5")
        jogo = partida(1, 1, duration="EXTRA_TIME", fullTime={"home": 3, "away": 1})
        self.assertFalse(APP["avaliar_previsao"](p, jogo)[2])
        del jogo["score"]["regularTime"]
        for item in (jogo, partida(None, 0), partida(False, 0), partida(-1, 0),
                     dict(partida(2, 0), status="IN_PLAY")):
            self.assertIsNone(APP["avaliar_previsao"](p, item))
            self.assertIsNone(CRON["assess_football"](p, item))
        self.assertTrue(APP["avaliar_previsao"](p, {"status": "FINISHED", "score": {"fullTime": {"home": "2", "away": "0"}}})[2])
        self.assertIsNone(APP["avaliar_previsao"](previsao("handicap_casa", "-1"), partida(2, 0)))

    def test_incompatibilidades_em_ambas_as_ordens(self):
        tipo = "handicap_casa"
        for outro, valor in [("handicap_fora", "+1.5"), ("resultado", "Empate"),
                            ("dupla_possibilidade", "ForaEmpate"),
                            ("golos_tempo_regulamentar", "1-"),
                            ("golos_equipa_casa", "1-")]:
            self.assertTrue(contradicao_golos_partes([previsao(tipo, "-1.5")], outro, valor))
            self.assertTrue(contradicao_golos_partes([previsao(outro, valor)], tipo, "-1.5"))
        self.assertFalse(contradicao_golos_partes([previsao(tipo, "-1.5")], "handicap_fora", "+2.5"))
        self.assertTrue(contradicao_golos_partes(
            [previsao("golos_equipa_casa_intervalo", "0"),
             previsao("golos_equipa_casa_segunda_parte", "1-")], tipo, "-1.5"))

    def test_opcoes_e_estatisticas(self):
        for tipo, lado in TIPOS_HANDICAP.items():
            equipa = JOGO["casa" if lado == "home" else "fora"]
            self.assertEqual(APP["opcoes_para_tipo"](tipo, JOGO), opcoes_handicap())
            self.assertEqual(APP["equipa_associada_previsao"](previsao(tipo, "-1.5")), equipa)
            self.assertIn(f"{equipa} — Handicap -1,5", APP["texto_previsao"](tipo, "-1.5", JOGO))
            self.assertEqual(APP["categoria_estatistica"](tipo), "Handicap de golos")
            self.assertLess(APP["dificuldade_previsao"](tipo, "+3.5", JOGO, {})[1],
                            APP["dificuldade_previsao"](tipo, "-3.5", JOGO, {})[1])

    def test_dificuldade_refinada_por_resultados_recentes(self):
        vencedor, derrotado = [{"diferenca": 3}]*8, [{"diferenca": -3}]*8
        self.assertGreater(probabilidade_handicap("handicap_casa", "-1.5", vencedor, derrotado),
                           probabilidade_handicap("handicap_fora", "-1.5", vencedor, derrotado))

if __name__ == "__main__":
    unittest.main()
