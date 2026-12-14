"""Fonte complementar de estatísticas: open-matchday (uso não comercial).
Não utiliza odds, nem dados de jogos em curso, nem estima valores em falta.
Fonte: https://github.com/oladeeayo/open-matchday
"""
import csv
import io
import re
import time
import unicodedata
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache

import requests

FONTE = "https://github.com/oladeeayo/open-matchday"
BASE = "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/data"
LIGAS = {
    "Premier League": "ENG_1_premier-league",
    "La Liga": "ESP_1_la-liga",
    "Serie A": "ITA_1_serie-a",
    "Bundesliga": "GER_1_bundesliga",
    "Liga Francesa (Ligue 1)": "FRA_1_ligue-1",
    "Liga Portuguesa": "POR_1_primeira-liga",
    "Champions League": "UEFA_1_champions-league",
    "Liga Europa": "UEFA_1_europa-league",
    "Conference League": "UEFA_1_conference-league",
}
COLUNAS = {
    "homeTeam": {"shots": "home_shots", "shots_on_goal": "home_target", "corner_kicks": "home_corners"},
    "awayTeam": {"shots": "away_shots", "shots_on_goal": "away_target", "corner_kicks": "away_corners"},
}


def normalizar(nome):
    nome = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().lower()
    tokens = re.findall(r"[a-z0-9]+", nome)
    return " ".join(t for t in tokens if t not in {"fc", "cf", "afc", "sc", "club", "football", "futbol", "futebol"})


# Apenas aliases explícitos; não há correspondência aproximada.
ALIASES = {
    "brighton hove albion": "brighton",
    "brighton and hove albion": "brighton",
    "real sociedad de": "real sociedad",
    "atletico madrid": "atletico de madrid",
    "man utd": "manchester united",
    "man united": "manchester united",
    "man city": "manchester city",
    "nott m forest": "nottingham forest",
    "nottingham": "nottingham forest",
    "newcastle utd": "newcastle united",
    "newcastle": "newcastle united",
    "west ham": "west ham united",
    "tottenham hotspur": "tottenham",
    "wolverhampton wanderers": "wolves",
    "wolverhampton": "wolves",
    "leeds": "leeds united",
    "sunderland": "sunderland",
    "bournemouth": "bournemouth",
    "rc deportivo": "deportivo la coruna",
    "rc deportivo de la coruna": "deportivo la coruna",
    "athletic bilbao": "athletic",
    "athletic de bilbao": "athletic",
    "sporting cp": "sporting lisboa",
    "sporting lisbon": "sporting lisboa",
    "sl benfica": "benfica",
    "psg": "paris saint germain",
    "internazionale milano": "inter",
    "inter milan": "inter",
    "fc internazionale milano": "inter",
}


def equipa(nome):
    nome = normalizar(nome)
    return ALIASES.get(nome, nome)


def inteiro(valor):
    if type(valor) is int:
        return valor if valor >= 0 else None
    if isinstance(valor, str) and re.fullmatch(r"[0-9]+", valor.strip()):
        return int(valor)
    return None


def contexto(previsao, partida):
    if not isinstance(partida, dict) or partida.get("status") != "FINISHED":
        return None
    if str(partida.get("id")) != str(previsao.get("match_id")):
        return None
    score = partida.get("score") or {}
    # Não misturar prolongamento e 90 minutos.
    if score.get("duration") not in (None, "REGULAR"):
        return None
    reg = score.get("regularTime") or score.get("fullTime") or {}
    h, a = inteiro(reg.get("home")), inteiro(reg.get("away"))
    if h is None or a is None:
        return None
    try:
        dt = datetime.fromisoformat(partida["utcDate"].replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        dia = dt.astimezone(timezone.utc).date()
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
    casa = equipa((partida.get("homeTeam") or {}).get("name"))
    fora = equipa((partida.get("awayTeam") or {}).get("name"))
    if not casa or not fora or casa == fora:
        return None
    if casa != equipa(previsao.get("casa")) or fora != equipa(previsao.get("fora")):
        return None
    pasta = LIGAS.get(previsao.get("liga"))
    # O arquivo atual publica a época 2026/27.
    if not pasta or not ("2026-07-01" <= dia.isoformat() <= "2027-06-30"):
        return None
    return pasta, dia.isoformat(), casa, fora, h, a


def enriquecer(previsao, partida, linhas):
    ctx = contexto(previsao, partida)
    if ctx is None:
        return partida
    _, dia, casa, fora, h, a = ctx
    # Um único encontro com a mesma data, os mesmos lados e o mesmo placar.
    candidatos = [
        linha for linha in linhas
        if linha.get("date") == dia
        and equipa(linha.get("home")) == casa
        and equipa(linha.get("away")) == fora
    ]
    if len(candidatos) != 1:
        return partida
    linha = candidatos[0]
    if (inteiro(linha.get("ft_home")), inteiro(linha.get("ft_away"))) != (h, a):
        return partida
    novo = deepcopy(partida)
    alterado = False
    for lado, campos in COLUNAS.items():
        clube = novo.get(lado) or {}
        stats = dict(clube.get("statistics") or {})
        for campo, coluna in campos.items():
            valor = inteiro(linha.get(coluna))
            original = inteiro(stats.get(campo))
            if valor is None:
                continue
            if original is not None and original != valor:
                # Divergência entre fontes: não complementar este encontro.
                return partida
            if original is None:
                stats[campo] = valor
                alterado = True
        clube["statistics"] = stats
        novo[lado] = clube
    if alterado:
        novo["_fonte_estatisticas"] = "open-matchday"
        return novo
    return partida


@lru_cache(maxsize=32)
def carregar_liga(pasta, hora):
    # Uma consulta por liga por hora neste processo.
    if pasta not in LIGAS.values():
        return ()
    try:
        resposta = requests.get(
            f"{BASE}/{pasta}/results_2627.csv",
            headers={"User-Agent": "Previsoes-Amigos/1.0 (non-commercial)"},
            timeout=10,
        )
        resposta.raise_for_status()
        if len(resposta.content) > 2_000_000:
            return ()
        texto = resposta.content.decode("utf-8-sig")
        leitor = csv.DictReader(io.StringIO(texto))
        if not {"date", "home", "away", "ft_home", "ft_away"}.issubset(leitor.fieldnames or []):
            return ()
        return tuple(leitor)
    except (requests.RequestException, UnicodeError, csv.Error):
        return ()


def complementar_estatisticas(previsao, partida):
    ctx = contexto(previsao, partida)
    if ctx is None:
        return partida
    return enriquecer(previsao, partida, carregar_liga(ctx[0], int(time.time() // 3600)))
