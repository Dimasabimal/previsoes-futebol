"""Regras das previsões MMA/UFC do jogo entre amigos."""


def round_final(resultado):
    """Só aceita um número de round final válido devolvido pela API."""
    try:
        bruto = resultado.get("round")
        if isinstance(bruto, bool) or bruto is None:
            return None
        numero = int(str(bruto))
        if numero < 1 or numero > 5:
            return None
        return numero
    except (ValueError, TypeError):
        return None


def avaliar_mma(previsao, resultado):
    """Retorna (descrição do resultado, texto real, acertou) ou None."""
    tipo = previsao.get("tipo_previsao") or "mma_vencedor"
    valor = str(previsao.get("valor_previsao") or "")
    placar = resultado.get("placar") or ""
    if resultado.get("status") != "FINISHED":
        return None
    if tipo == "mma_vencedor":
        if valor not in ("Lutador1", "Lutador2"):
            return None
        indice = resultado.get("winner_index")
        if indice not in (0, 1):
            return None
        return placar, resultado.get("winner_name") or "", (valor == "Lutador1") == (indice == 0)
    rnd = round_final(resultado)
    if rnd is None:
        return None
    try:
        num = int(valor)
    except ValueError:
        return None
    if num < 1 or num > 5:
        return None
    if tipo == "mma_round_final":
        return placar, f"Round final: {rnd}", num == rnd
    if tipo == "mma_chega_round":
        return placar, f"A luta chegou ao round {rnd}", rnd >= num
    return None


def opcoes_rounds(tipo, luta):
    """3 rounds habituais; 5 em lutas principais/título, salvo indicação da API."""
    bruto = luta.get("rounds_previstos")
    try:
        max_rounds = int(bruto)
    except (TypeError, ValueError):
        max_rounds = 5 if luta.get("is_title") or luta.get("is_main") else 3
    max_rounds = 5 if max_rounds >= 5 else 3
    if tipo == "mma_round_final":
        return {f"Round {i}": str(i) for i in range(1, max_rounds + 1)}
    if tipo == "mma_chega_round":
        return {f"Chega ao round {i}": str(i) for i in range(2, max_rounds + 1)}
    return {}


def dificuldade_round(tipo, valor, luta):
    """Heurística de pontos virtuais; não é uma probabilidade desportiva."""
    try:
        numero = int(valor)
    except (ValueError, TypeError):
        return "Média", 1.5
    maximo = 5 if luta.get("is_title") or luta.get("is_main") else 3
    if tipo == "mma_round_final":
        if numero == 1:
            return "Média", 1.5
        if numero == 2:
            return "Difícil", 2.0
        if numero == 3:
            return "Bastante difícil", 2.25
        if numero == 4:
            return "Muito difícil", 2.5
        if numero == 5:
            return "Extremamente difícil", 3.0
    if tipo == "mma_chega_round":
        if numero == 2:
            return "Fácil", 1.15
        if numero == 3:
            return "Média", 1.5
        if numero == 4:
            return "Difícil", 2.0
        if numero == 5:
            return "Bastante difícil", 2.25
    return "Média", 1.5
