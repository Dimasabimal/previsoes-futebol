"""Handicap de golos de meia unidade: sem empates no placar ajustado."""
TIPOS_HANDICAP = {"handicap_casa": "home", "handicap_fora": "away"}
LINHAS_HANDICAP = tuple(f"{n / 2:+.1f}" for n in range(-9, 10, 2))


def etiqueta_handicap(valor):
    return str(valor).replace(".", ",")


def opcoes_handicap():
    opcoes = {}
    for valor in LINHAS_HANDICAP:
        linha = float(valor)
        if linha < 0:
            minimo = int(-linha) + 1
            explicacao = f"vence por {minimo} ou mais" if minimo > 1 else "vence"
        else:
            maximo = int(linha)
            explicacao = f"pode perder por até {maximo}" if maximo else "vence ou empata"
        opcoes[f"{etiqueta_handicap(valor)} ({explicacao})"] = valor
    return opcoes


def cumpre_handicap(tipo, valor, h, a):
    """Resultado a partir da diferença de golos da equipa escolhida."""
    if tipo not in TIPOS_HANDICAP or valor not in LINHAS_HANDICAP:
        return None
    diferenca = h - a if TIPOS_HANDICAP[tipo] == "home" else a - h
    return diferenca + float(valor) > 0


def _golos_inteiros(valor):
    if type(valor) is int and valor >= 0:
        return valor
    if isinstance(valor, str) and valor.isascii() and valor.isdigit():
        return int(valor)
    return None


def avaliar_handicap(previsao, partida):
    tipo, valor = previsao.get("tipo_previsao"), previsao.get("valor_previsao")
    if tipo not in TIPOS_HANDICAP or valor not in LINHAS_HANDICAP:
        return None
    if partida.get("status", "FINISHED") != "FINISHED":
        return None
    score = partida.get("score") or {}
    if not isinstance(score, dict):
        return None
    regular, full = score.get("regularTime") or {}, score.get("fullTime") or {}
    if not isinstance(regular, dict) or not isinstance(full, dict):
        return None
    h, a = (_golos_inteiros(regular.get(k)) for k in ("home", "away"))
    if h is None or a is None:
        if score.get("duration") not in (None, "", "REGULAR"):
            return None
        h, a = (_golos_inteiros(full.get(k)) for k in ("home", "away"))
    if h is None or a is None:
        return None
    acertou = cumpre_handicap(tipo, valor, h, a)
    ajustado = (h + float(valor), a) if tipo == "handicap_casa" else (h, a + float(valor))
    return f"{h}-{a}", f"Com handicap: {ajustado[0]:g} – {ajustado[1]:g}".replace(".", ","), acertou


def probabilidade_handicap(tipo, valor, jogos_casa, jogos_fora):
    """Estimativa heurística de dificuldade, refinada pelo diferencial recente."""
    if tipo not in TIPOS_HANDICAP or valor not in LINHAS_HANDICAP:
        return None
    linha = float(valor)
    # Referência neutra, não uma probabilidade oficial.
    negativas = {0.5: 0.37, 1.5: 0.19, 2.5: 0.09, 3.5: 0.035, 4.5: 0.015}
    referencia = negativas[abs(linha)] if linha < 0 else 1 - negativas[linha]
    escolhidos, adversarios = (jogos_casa, jogos_fora) if tipo == "handicap_casa" else (jogos_fora, jogos_casa)
    amostra = []
    for lista, sinal in ((escolhidos, 1), (adversarios, -1)):
        for jogo in lista:
            diferenca = jogo.get("diferenca") if isinstance(jogo, dict) else None
            if type(diferenca) is int:
                amostra.append(sinal * diferenca)
    return (8 * referencia + sum(d + linha > 0 for d in amostra)) / (8 + len(amostra))
