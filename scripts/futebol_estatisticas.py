"""Avaliação de estatísticas de futebol, apenas com dados finais verificados.

Sem dados suficientes a previsão fica pendente, nunca é marcada errada.
"""
TIPOS_ESTATISTICA = {
    "remates_total": ("shots", "remates"),
    "remates_baliza": ("shots_on_goal", "remates à baliza"),
    "cantos_total": ("corner_kicks", "cantos"),
    "remates_equipa_casa": ("shots", "remates"),
    "remates_equipa_fora": ("shots", "remates"),
    "remates_baliza_equipa_casa": ("shots_on_goal", "remates à baliza"),
    "remates_baliza_equipa_fora": ("shots_on_goal", "remates à baliza"),
}

EQUIPAS_ESTATISTICA = {
    "remates_equipa_casa": "home",
    "remates_equipa_fora": "away",
    "remates_baliza_equipa_casa": "home",
    "remates_baliza_equipa_fora": "away",
}


def verificar_limiar(actual, escolha):
    if not isinstance(actual, int) or actual < 0:
        return None
    escolha = str(escolha or "")
    try:
        if escolha.endswith("+"):
            return actual >= int(escolha[:-1])
        if escolha.endswith("-"):
            return actual <= int(escolha[:-1])
    except ValueError:
        pass
    return None


def avaliar_estatistica(previsao, partida):
    """Retorna (placar, resultado_real, certo) ou None."""
    tipo = previsao.get("tipo_previsao")
    if tipo not in TIPOS_ESTATISTICA:
        return None
    if partida.get("status") != "FINISHED":
        return None
    info = partida.get("score") or {}
    score = info.get("regularTime") or info.get("fullTime") or {}
    h, a = score.get("home"), score.get("away")
    if not isinstance(h, int) or not isinstance(a, int):
        return None
    campo, unidade = TIPOS_ESTATISTICA[tipo]
    home = (partida.get("homeTeam") or {}).get("statistics") or {}
    away = (partida.get("awayTeam") or {}).get("statistics") or {}
    x, y = home.get(campo), away.get(campo)
    lado = EQUIPAS_ESTATISTICA.get(tipo)
    if lado:
        total = x if lado == "home" else y
        if type(total) is not int or total < 0:
            return None
    else:
        if type(x) is not int or type(y) is not int or x < 0 or y < 0:
            return None
        total = x + y
    certo = verificar_limiar(total, previsao.get("valor_previsao"))
    if certo is None:
        return None
    return f"{h}-{a}", f"{total} {unidade}", certo
