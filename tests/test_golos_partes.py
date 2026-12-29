"""Contract tests for the two result entry points; no live writes."""
import ast
import unittest
from pathlib import Path
from scripts.golos_partes import (
    TIPOS_GOLOS_PARTES, EQUIPAS_GOLOS, OPCOES_GOLOS_PARTES, golos_por_parte,
    avaliar_golos_equipa_parte, contradicao_golos_partes,
)

from scripts.handicap import TIPOS_HANDICAP, opcoes_handicap, etiqueta_handicap, avaliar_handicap, probabilidade_handicap, estado_avaliacao

ROOT = Path(__file__).resolve().parents[1]
JOGO = {"casa": "FC Porto", "fora": "Benfica"}


def carregar_funcoes(path, nomes):
    """Import the production functions without executing the UI/network startup."""
    arvore = ast.parse(path.read_text())
    corpo = [n for n in arvore.body if
             (isinstance(n, ast.FunctionDef) and n.name in nomes) or
             (isinstance(n, ast.Assign) and any(
                 isinstance(t, ast.Name) and t.id in nomes for t in n.targets))]
    env = dict(globals(), TIPOS_ESTATISTICA={}, EQUIPAS_ESTATISTICA={})
    exec(compile(ast.Module(body=corpo, type_ignores=[]), str(path), "exec"), env)
    return env


APP = carregar_funcoes(ROOT / "streamlit_app.py", {
    "avaliar_previsao", "categoria_estatistica", "opcoes_para_tipo",
    "calcular_pontos", "estatisticas_basicas",
    "texto_previsao", "verificar_contradicao", "equipa_associada_previsao",
    "modalidade_previsao", "NOMES_TIPOS", "REFERENCIAS_GOL",
    "valor_minimo_golos", "verificar_meta_golos", "dificuldade_por_probabilidade",
    "dificuldade_previsao_golos", "dificuldade_previsao",
    "obter_golos_regulamentares", "obter_golos_intervalo",
    "_resultado_brasileirao_normalizado",
})
CRON = carregar_funcoes(ROOT / "scripts/atualizar_resultados.py", {
    "assess_football", "goals", "threshold",
})


def jogo(h, a, hh, ha, **outros):
    return {"status": "FINISHED", "score": {
        "regularTime": {"home": h, "away": a},
        "halfTime": {"home": hh, "away": ha}, **outros}}


def previsao(tipo, valor):
    return {"tipo_previsao": tipo, "valor_previsao": valor, **JOGO}


class TestGolosPartes(unittest.TestCase):
    def test_quatro_tipos_e_todos_os_limiares_nos_dois_avaliadores(self):
        partida = jogo(4, 2, 1, 2)
        for tipo, n in zip(TIPOS_GOLOS_PARTES, (1, 2, 3, 0)):
            lado, parte = TIPOS_GOLOS_PARTES[tipo]
            for valor in OPCOES_GOLOS_PARTES.values():
                with self.subTest(tipo=tipo, valor=valor):
                    p = previsao(tipo, valor)
                    acerto = n == 0 if valor == "0" else (
                        n >= int(valor[:-1]) if valor[-1] == "+" else n <= int(valor[:-1]))
                    esperado = ("4-2", f"{n} golos na {parte}.ª parte", acerto)
                    self.assertEqual(APP["avaliar_previsao"](p, partida), esperado)
                    self.assertEqual(CRON["assess_football"](p, partida), esperado)

    def test_dados_em_falta_incoerentes_ou_jogo_em_curso(self):
        p = previsao("golos_equipa_fora_segunda_parte", "0")
        for partida in (jogo(3, 0, None, 0), jogo(3, 0, 0, 1),
                        jogo(3, 0, -1, 0), jogo(3, None, 0, 0),
                        jogo(3, 0, 0.5, 0), dict(jogo(3, 0, 0, 0), status="IN_PLAY"),
                        dict(jogo(3, 0, 0, 0), _intervalo_estimado=True)):
            self.assertIsNone(APP["avaliar_previsao"](p, partida))
            self.assertIsNone(CRON["assess_football"](p, partida))

    def test_zero_nao_e_dado_em_falta(self):
        p = previsao("golos_equipa_casa_intervalo", "0")
        self.assertEqual(avaliar_golos_equipa_parte(p, jogo("0", "0", "0", "0")),
                         ("0-0", "0 golos na 1.ª parte", True))

    def test_prolongamento_so_tempo_regulamentar(self):
        p = previsao("golos_equipa_casa_segunda_parte", "0")
        partida = jogo(1, 1, 1, 0, duration="EXTRA_TIME", fullTime={"home": 3, "away": 1})
        self.assertEqual(avaliar_golos_equipa_parte(p, partida), ("1-1", "0 golos na 2.ª parte", True))
        del partida["score"]["regularTime"]
        self.assertIsNone(avaliar_golos_equipa_parte(p, partida))

    def test_brasil_sem_intervalo_confirmado_nao_conclui(self):
        item = {"id": 1, "status": "finished", "score": {"home": 1, "away": 0},
                "homeTeam": {"id": 1}, "awayTeam": {"id": 2},
                "events": [{"type": "goal", "minute": 12, "teamId": 1}]}
        p = previsao("golos_equipa_casa_intervalo", "1+")
        normal = APP["_resultado_brasileirao_normalizado"](item)
        self.assertIsNone(APP["avaliar_previsao"](p, normal))
        item["halfTime"] = {"home": 1, "away": 0}
        self.assertTrue(APP["avaliar_previsao"](p, APP["_resultado_brasileirao_normalizado"](item))[2])

    def test_opcoes_textos_equipa_e_estatisticas(self):
        for tipo, (lado, parte) in TIPOS_GOLOS_PARTES.items():
            with self.subTest(tipo=tipo):
                nome = JOGO["casa" if lado == "home" else "fora"]
                self.assertEqual(APP["opcoes_para_tipo"](tipo, JOGO), OPCOES_GOLOS_PARTES)
                self.assertIn(f"{nome} — {parte}.ª parte", APP["texto_previsao"](tipo, "2+", JOGO))
                self.assertEqual(APP["equipa_associada_previsao"](previsao(tipo, "2+")), nome)
                self.assertEqual(APP["categoria_estatistica"](tipo), f"Golos — equipa ({parte}.ª parte)")
                facil = APP["dificuldade_previsao"](tipo, "1-", JOGO, {})[1]
                dificil = APP["dificuldade_previsao"](tipo, "3+", JOGO, {})[1]
                self.assertLess(facil, dificil)

    def test_perfil_real_da_equipa_e_da_parte(self):
        perfis = {"FC Porto": [{"marcados_intervalo": 3, "marcados_segunda": 0}] * 8,
                  "Benfica": [{"marcados_intervalo": 0, "marcados_segunda": 3}] * 8}
        def pontos(t):
            return APP["dificuldade_previsao"](t, "2+", JOGO, {}, perfis)[1]
        self.assertLess(pontos("golos_equipa_casa_intervalo"), pontos("golos_equipa_fora_intervalo"))
        self.assertLess(pontos("golos_equipa_fora_segunda_parte"), pontos("golos_equipa_casa_segunda_parte"))

    def test_contradicoes_com_outros_mercados(self):
        novo = "golos_equipa_casa_intervalo"
        for tipo, val in [("golos_tempo_regulamentar", "0"),
                          ("golos_equipa_casa", "0"), ("golos_intervalo", "0")]:
            self.assertTrue(contradicao_golos_partes([previsao(tipo, val)], novo, "1+"))
            self.assertTrue(contradicao_golos_partes([previsao(novo, "1+")], tipo, val))
        existentes = [previsao(novo, "2+"), previsao("golos_equipa_casa_segunda_parte", "2+")]
        self.assertTrue(contradicao_golos_partes(existentes, "golos_equipa_casa", "3-"))
        self.assertFalse(contradicao_golos_partes(existentes, "golos_equipa_casa", "4+"))
        self.assertFalse(contradicao_golos_partes([previsao("golos_equipa_fora", "0")], novo, "1+"))

    def test_previsoes_antigas_inalteradas(self):
        partida = jogo(4, 2, 1, 2)
        for tipo, val in [("resultado", "Casa"), ("golos_equipa_fora", "2+"),
                          ("golos_segunda_parte", "3+"), ("ambas_marcam", "Sim")]:
            self.assertTrue(APP["avaliar_previsao"](previsao(tipo, val), partida)[2])
            self.assertTrue(CRON["assess_football"](previsao(tipo, val), partida)[2])


if __name__ == "__main__":
    unittest.main()
