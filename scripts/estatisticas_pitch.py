"""PitchAPI: complemento opcional para remates e cantos após jogos terminados."""
from copy import deepcopy
from datetime import datetime, timezone
import re
from time import monotonic

import requests

if __package__:
    from .estatisticas_web import equipa, inteiro, normalizar
    from .futebol_estatisticas import EQUIPAS_ESTATISTICA, TIPOS_ESTATISTICA
else:  # execução direta pela rotina do GitHub Actions
    from estatisticas_web import equipa, inteiro, normalizar
    from futebol_estatisticas import EQUIPAS_ESTATISTICA, TIPOS_ESTATISTICA

BASE = "https://api.pitchapi.dev/v1"
LIGAS = {
    "Bundesliga": {"bundesliga", "bundesliga germany", "germany bundesliga"},
    "Premier League": {"premier league", "premier league england", "england premier league"},
    "La Liga": {"la liga", "laliga", "laliga spain", "la liga spain"},
    "Serie A": {"serie a", "serie a italy", "italy serie a"},
    "Liga Francesa (Ligue 1)": {"ligue 1", "ligue 1 france", "france ligue 1"},
    "Liga Portuguesa": {"primeira liga", "liga portugal", "primeira liga portugal", "liga portugal portugal", "liga portugal betclic"},
    "Champions League": {"champions league", "uefa champions league"},
    "Liga Europa": {"europa league", "uefa europa league"},
    "Conference League": {"conference league", "uefa conference league", "uefa europa conference league"},
}
ALIASES = {
    "bayern munich": "bayern munchen",
    "bayern": "bayern munchen",
    "sv werder bremen": "werder bremen",
}
CAMPOS = {
    "totalshots": "shots", "shots": "shots", "shots total": "shots",
    "total shots": "shots", "shots total attempts": "shots", "total attempts": "shots",
    "shotsontarget": "shots_on_goal", "shotsongoal": "shots_on_goal",
    "shots on target": "shots_on_goal", "shots on goal": "shots_on_goal",
    "cornerkicks": "corner_kicks", "corners": "corner_kicks", "corner kicks": "corner_kicks",
}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _lista(value):
    return value if isinstance(value, list) else []


def _nome(value):
    nome = equipa(value)
    return ALIASES.get(nome, nome)


def _utc(value):
    try:
        hora = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return hora.astimezone(timezone.utc) if hora.tzinfo else None
    except (AttributeError, ValueError, TypeError, OverflowError):
        return None


def _token(value):
    return normalizar(value).replace(" ", "")


def _periodo(periodo, campo):
    # Rejeitar ocorrências conflitantes de uma mesma métrica.
    pares = set()
    for grupo in _lista(periodo.get("groups")):
        for valor in _lista(_dict(grupo).get("items")):
            item = _dict(valor)
            if item.get("format_type") not in ("", "integer"):
                continue
            chaves = {CAMPOS.get(normalizar(item.get(k)).replace("_", " ")) for k in ("key", "title")} - {None}
            if chaves == {campo}:
                pares.add((inteiro(item.get("home")), inteiro(item.get("away"))))
    return pares.pop() if len(pares) == 1 else None


def _totais(stats, campo):
    periodos = [_dict(p) for p in _lista(stats.get("periods"))]
    tipos = [_token(p.get("period")) for p in periodos]
    if any(t in {"extratime", "extratimefirsthalf", "extratimesecondhalf", "penalties", "penaltyshootout"} for t in tipos):
        return None
    completos = [p for p, t in zip(periodos, tipos) if t in {"all", "fulltime", "fullmatch", "match", "regulartime", "entirematch", "90"}]
    if len(completos) == 1:
        return _periodo(completos[0], campo)
    if completos:
        return None
    partes = [[p for p, t in zip(periodos, tipos) if t in nomes]
              for nomes in ({"firsthalf", "1sthalf", "1h"}, {"secondhalf", "2ndhalf", "2h"})]
    if not all(len(p) == 1 for p in partes):
        return None
    primeiro, segundo = [_periodo(p[0], campo) for p in partes]
    if primeiro is None or segundo is None:
        return None
    return tuple(a + b if a is not None and b is not None else None for a, b in zip(primeiro, segundo))


class PitchAPI:
    """Limita pedidos e evita repetir a mesma consulta numa verificação."""
    def __init__(self, chave, pedir=requests.get, max_pedidos=10, orcamento=15):
        self.chave = chave.strip() if isinstance(chave, str) else ""
        self.pedir = pedir
        self.restantes = max_pedidos
        self.orcamento = orcamento
        self.inicio = None
        self.cache = {}
        self.erro = None

    def _pedir(self, rota):
        if rota in self.cache:
            return self.cache[rota]
        if not self.chave or self.restantes <= 0:
            return {}
        agora = monotonic()
        if self.inicio is None:
            self.inicio = agora
        restante = self.orcamento - (agora - self.inicio)
        if restante <= 0:
            return {}
        self.restantes -= 1
        resultado = {}
        try:
            resposta = self.pedir(BASE + rota, headers={"X-API-KEY": self.chave},
                                  timeout=min(4, restante), allow_redirects=False)
            if resposta.status_code == 200:
                resultado = _dict(_dict(resposta.json()).get("data"))
            elif resposta.status_code in {401, 403, 429}:
                self.erro = f"PitchAPI indisponível nesta verificação (HTTP {resposta.status_code})."
                if resposta.status_code in {401, 429}:
                    self.restantes = 0
            else:
                self.erro = f"Não foi possível consultar a PitchAPI (HTTP {resposta.status_code})."
        except (requests.RequestException, ValueError):
            self.erro = "Não foi possível consultar a PitchAPI."
        self.cache[rota] = resultado
        return resultado

    def complementar(self, previsao, partida):
        tipo = previsao.get("tipo_previsao")
        ligas = LIGAS.get(previsao.get("liga"))
        if not self.chave or not ligas or tipo not in TIPOS_ESTATISTICA:
            return partida
        if partida.get("status") != "FINISHED" or str(partida.get("id")) != str(previsao.get("match_id")):
            return partida
        score = _dict(partida.get("score"))
        if score.get("duration") not in (None, "REGULAR"):
            return partida
        placar = _dict(score.get("regularTime") or score.get("fullTime"))
        h, a = inteiro(placar.get("home")), inteiro(placar.get("away"))
        inicio = _utc(partida.get("utcDate"))
        lados = ("homeTeam", "awayTeam")
        casa, fora = [_nome(_dict(partida.get(lado)).get("name")) for lado in lados]
        if (
            h is None or a is None or inicio is None or not casa or not fora or casa == fora
            or (casa, fora) != (_nome(previsao.get("casa")), _nome(previsao.get("fora")))
        ):
            return partida

        data = inicio.date().isoformat()
        candidatos = [
            m for m in _lista(self._pedir(f"/date/{data}").get("matches"))
            if isinstance(m, dict) and m.get("status") == "finished"
            and normalizar(_dict(m.get("league")).get("name")) in ligas
            and _utc(m.get("time_utc")) == inicio
            and (_nome(_dict(m.get("home_team")).get("name")), _nome(_dict(m.get("away_team")).get("name"))) == (casa, fora)
            and (inteiro(m.get("score_home")), inteiro(m.get("score_away"))) == (h, a)
        ]
        if len(candidatos) != 1:
            return partida
        partida_pitch = candidatos[0]
        id_pitch = partida_pitch.get("id")
        if not isinstance(id_pitch, str) or not re.fullmatch(r"m_[A-Za-z0-9]{6}", id_pitch):
            return partida
        dados = self._pedir(f"/matches/{id_pitch}/stats")
        ids = tuple(_dict(partida_pitch.get(lado)).get("id") for lado in ("home_team", "away_team"))
        if not all(ids) or ids[0] == ids[1] or dados.get("match_id") != id_pitch:
            return partida
        if tuple(_dict(dados.get(lado)).get("id") for lado in ("home_team", "away_team")) != ids:
            return partida

        campo = TIPOS_ESTATISTICA[tipo][0]
        valores = _totais(dados, campo)
        if valores is None:
            return partida
        lado = EQUIPAS_ESTATISTICA.get(tipo)
        alvos = (0,) if lado == "home" else (1,) if lado == "away" else (0, 1)
        if any(valores[i] is None for i in alvos):
            return partida

        resultado = deepcopy(partida)
        mudou = False
        for i in alvos:
            stats = resultado.setdefault(lados[i], {}).get("statistics")
            stats = dict(_dict(stats))
            anterior = inteiro(stats.get(campo))
            if anterior is not None and anterior != valores[i]:
                return partida
            if type(stats.get(campo)) is not int:
                stats[campo] = valores[i]
                resultado[lados[i]]["statistics"] = stats
                mudou = True
        if mudou:
            resultado["_fonte_estatisticas"] = "PitchAPI"
            return resultado
        return partida
