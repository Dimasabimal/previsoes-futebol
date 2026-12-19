"""Contract tests with mocked provider responses; never call the live APIs."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import os
from pathlib import Path
import runpy
import sys

import requests

from scripts.estatisticas_pitch import PitchAPI
from scripts.estatisticas_web import enriquecer
from scripts.futebol_estatisticas import avaliar_estatistica

PREVISAO = {
    "match_id": 565894, "casa": "FC Bayern München", "fora": "SV Werder Bremen",
    "liga": "Bundesliga", "tipo_previsao": "remates_equipa_casa", "valor_previsao": "28+",
}
PARTIDA = {
    "id": 565894, "status": "FINISHED", "utcDate": "2026-12-18T19:30:00Z",
    "homeTeam": {"name": "FC Bayern München"}, "awayTeam": {"name": "SV Werder Bremen"},
    "score": {"fullTime": {"home": 2, "away": 0}, "duration": "REGULAR"},
}
JOGO = {
    "id": "m_Test01", "status": "finished", "time_utc": "2026-12-18T20:30:00+01:00",
    "league": {"name": "Bundesliga"}, "score_home": 2, "score_away": 0,
    "home_team": {"id": "t_Test01", "name": "Bayern Munich"},
    "away_team": {"id": "t_Test02", "name": "Werder Bremen"},
}


def periodo(nome="All", remates=("19", "7")):
    return {"period": nome, "groups": [{"group_name": "Shots", "items": [
        {"key": "totalShots", "title": "Total shots", "home": remates[0], "away": remates[1], "format_type": "integer"},
        {"key": "shotsOnTarget", "title": "Shots on target", "home": "9", "away": "4", "format_type": ""},
        {"key": "cornerKicks", "title": "Corner kicks", "home": "8", "away": "1", "format_type": "integer"},
    ]}]}


class Resposta:
    def __init__(self, dados, status=200):
        self.dados = dados
        self.status_code = status

    def json(self):
        return {"data": self.dados}


class TestPitch(unittest.TestCase):
    def setUp(self):
        self.jogos = [deepcopy(JOGO)]
        self.stats = {"match_id": JOGO["id"], "home_team": JOGO["home_team"], "away_team": JOGO["away_team"],
                      "periods": [periodo()]}
        self.status = 200
        self.rotas = []
        self.pitch = PitchAPI("test", pedir=self.pedir)

    def pedir(self, rota, **kwargs):
        self.rotas.append(rota)
        # Keep credentials away from redirect hosts.
        assert kwargs["allow_redirects"] is False
        return Resposta({"matches": self.jogos} if "/date/" in rota else self.stats, self.status)

    def test_bayern_without_shots_in_csv(self):
        vazia = {"date": "2026-12-18", "home": "FC Bayern München", "away": "SV Werder Bremen",
                 "ft_home": "2", "ft_away": "0", "home_shots": "", "away_shots": ""}
        partida = enriquecer(PREVISAO, PARTIDA, [vazia])
        self.assertIsNone(avaliar_estatistica(PREVISAO, partida))
        novo = self.pitch.complementar(PREVISAO, partida)
        self.assertEqual(avaliar_estatistica(PREVISAO, novo), ("2-0", "19 remates", False))
        self.assertNotIn("statistics", PARTIDA["homeTeam"])
        self.assertEqual(novo["_fonte_estatisticas"], "PitchAPI")

    def test_other_markets_and_cache(self):
        for tipo, real in [("remates_total", "26 remates"),
                           ("remates_baliza_equipa_fora", "4 remates à baliza"), ("cantos_total", "9 cantos")]:
            p = dict(PREVISAO, tipo_previsao=tipo)
            self.assertEqual(avaliar_estatistica(p, self.pitch.complementar(p, PARTIDA))[1], real)
        self.assertEqual(len(self.rotas), 2)

    def test_do_not_guess_candidate_on_wrong_score_time_league_or_status(self):
        for k, v in [("score_home", 1), ("time_utc", "2026-12-18T20:30:00Z"),
                     ("league", {"name": "2. Bundesliga"}), ("status", "live"),
                     ("away_team", JOGO["home_team"])]:
            with self.subTest(k=k):
                self.jogos = [dict(JOGO, **{k: v})]
                self.pitch.cache.clear()
                self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)
        self.assertTrue(all("/date/" in rota for rota in self.rotas))

    def test_duplicate_matches_are_rejected(self):
        self.jogos *= 2
        self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)

    def test_wrong_team_ids_in_stats_are_rejected(self):
        self.stats["away_team"] = {"id": "t_Error1"}
        self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)

    def test_not_finished_and_extra_time(self):
        partida = dict(PARTIDA, status="IN_PLAY")
        self.assertIs(self.pitch.complementar(PREVISAO, partida), partida)
        partida = dict(PARTIDA, score=dict(PARTIDA["score"], duration="EXTRA_TIME"))
        self.assertIs(self.pitch.complementar(PREVISAO, partida), partida)
        self.assertFalse(self.rotas)

    def test_null_is_not_zero_but_zero_is_accepted(self):
        self.stats["periods"] = [periodo(remates=(None, "0"))]
        self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)
        p = dict(PREVISAO, tipo_previsao="remates_equipa_fora")
        self.assertEqual(avaliar_estatistica(p, self.pitch.complementar(p, PARTIDA))[1], "0 remates")

    def test_conflicting_value_does_not_replace_primary_data(self):
        partida = dict(PARTIDA, homeTeam=dict(PARTIDA["homeTeam"], statistics={"shots": 18}))
        p = dict(PREVISAO, tipo_previsao="remates_total")
        self.assertIs(self.pitch.complementar(p, partida), partida)

    def test_use_both_regulation_halves_or_neither(self):
        self.stats["periods"] = [periodo("FirstHalf", ("10", "1")), periodo("SecondHalf", ("9", "6"))]
        self.assertEqual(avaliar_estatistica(PREVISAO, self.pitch.complementar(PREVISAO, PARTIDA))[1], "19 remates")
        self.stats["periods"] = self.stats["periods"][:1]
        self.pitch.cache.clear()
        self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)

    def test_without_key_or_after_unauthorized(self):
        self.assertIs(PitchAPI("", pedir=self.pedir).complementar(PREVISAO, PARTIDA), PARTIDA)
        self.status = 401
        self.assertIs(self.pitch.complementar(PREVISAO, PARTIDA), PARTIDA)
        self.assertIn("401", self.pitch.erro)
        self.assertEqual(self.pitch.restantes, 0)
        self.assertEqual(len(self.rotas), 1)

    def test_scheduled_runner_saves_verified_result(self):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
            runner = runpy.run_path("scripts/atualizar_resultados.py")
        executar = runner["football_data"]
        guardados = []
        context = executar.__globals__
        with patch.dict(os.environ, {"FOOTBALL_API_KEY": "test", "PITCHAPI_API_KEY": "test"}), patch.dict(context, {
            "json_get": lambda url, **kw: {"matches": [PARTIDA]} if url.endswith("/matches") else PARTIDA,
            "complementar_estatisticas": lambda row, partida: partida,
            "update_prediction": lambda row, *resultado: guardados.append(resultado),
            "PitchAPI": lambda chave, **kw: self.pitch,
        }):
            executar([PREVISAO])
        self.assertEqual(guardados, [("2-0", "19 remates", False)])

    def test_network_error_is_safe(self):
        def falha(*args, **kwargs):
            raise requests.Timeout()
        pitch = PitchAPI("test", pedir=falha)
        self.assertIs(pitch.complementar(PREVISAO, PARTIDA), PARTIDA)
        self.assertIsNotNone(pitch.erro)


if __name__ == "__main__":
    unittest.main()
