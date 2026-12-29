"""Handicap de golos: linhas inteiras e meias, com anulação no empate ajustado."""
TIPOS_HANDICAP = {"handicap_casa": "home", "handicap_fora": "away"}
LINHAS_INTEIRAS = tuple(f"{n:+d}" for n in (-1, -2, -3, -4, -5, 1, 2, 3, 4, 5))
LINHAS_HANDICAP = LINHAS_INTEIRAS + tuple(f"{n / 2:+.1f}" for n in range(-9, 10, 2))


def etiqueta_handicap(valor):
    return str(valor).replace(".", ",")


def opcoes_handicap():
    opcoes = {}
    for valor in LINHAS_HANDICAP:
        linha = float(valor)
        if linha.is_integer():
            n = int(abs(linha))
            if linha < 0:
                explicacao = f"vence por {n + 1} ou mais; anula por {n}"
            elif n == 1:
                explicacao = "vence ou empata; anula se perder por 1"
            else:
                explicacao = f"pode perder por até {n - 1}; anula se perder por {n}"
        elif linha < 0:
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
    margem = diferenca + float(valor)
    return None if margem == 0 else margem > 0


def estado_avaliacao(tipo, acertou):
    """Um empate após handicap inteiro é uma previsão anulada, não um erro."""
    if tipo in TIPOS_HANDICAP and acertou is None:
        return "Anulada"
    return "Acertou" if acertou else "Errou"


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
    texto = f"Com handicap: {ajustado[0]:g} – {ajustado[1]:g}".replace(".", ",")
    if acertou is None:
        texto += " (empate ajustado — anulada)"
    return f"{h}-{a}", texto, acertou


def probabilidade_handicap(tipo, valor, jogos_casa, jogos_fora):
    """Estimativa heurística de dificuldade, refinada pelo diferencial recente."""
    if tipo not in TIPOS_HANDICAP or valor not in LINHAS_HANDICAP:
        return None
    linha = float(valor)
    # Referência neutra, não uma probabilidade oficial.
    negativas = {0.5: 0.37, 1.5: 0.19, 2.5: 0.09, 3.5: 0.035, 4.5: 0.015, 5.5: 0.006}
    def referencia_meia(l):
        return negativas[abs(l)] if l < 0 else 1 - negativas[l]
    # Anulações não contam na precisão; condicionar a dificuldade aos
    # resultados que efetivamente rendem ou retiram pontos.
    if linha.is_integer():
        ref_ganha = referencia_meia(linha - 0.5)
        ref_perde = 1 - referencia_meia(linha + 0.5)
    else:
        ref_ganha = referencia_meia(linha)
        ref_perde = 1 - ref_ganha
    escolhidos, adversarios = (jogos_casa, jogos_fora) if tipo == "handicap_casa" else (jogos_fora, jogos_casa)
    amostra = []
    for lista, sinal in ((escolhidos, 1), (adversarios, -1)):
        for jogo in lista:
            diferenca = jogo.get("diferenca") if isinstance(jogo, dict) else None
            if type(diferenca) is int:
                amostra.append(sinal * diferenca)
    decididos = [d for d in amostra if d + linha != 0]
    return (8 * ref_ganha + sum(d + linha > 0 for d in decididos)) / (8 * (ref_ganha + ref_perde) + len(decididos))
