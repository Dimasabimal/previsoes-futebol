"""Regras comuns ao site e à atualização agendada: golos por equipa e parte."""
from itertools import product

if __package__:
    from .handicap import TIPOS_HANDICAP, LINHAS_HANDICAP, cumpre_handicap
else:
    from handicap import TIPOS_HANDICAP, LINHAS_HANDICAP, cumpre_handicap

TIPOS_GOLOS_PARTES = {
    "golos_equipa_casa_intervalo": ("home", 1),
    "golos_equipa_fora_intervalo": ("away", 1),
    "golos_equipa_casa_segunda_parte": ("home", 2),
    "golos_equipa_fora_segunda_parte": ("away", 2),
}
EQUIPAS_GOLOS = {
    "golos_equipa_casa": "home",
    "golos_equipa_fora": "away",
    **{tipo: lado for tipo, (lado, _) in TIPOS_GOLOS_PARTES.items()},
}
OPCOES_GOLOS_PARTES = {
    "0 golos": "0", "1 ou mais": "1+", "2 ou mais": "2+",
    "3 ou mais": "3+", "1 ou menos": "1-", "2 ou menos": "2-",
    "3 ou menos": "3-",
}


def inteiro_golos(valor):
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int) and valor >= 0:
        return valor
    if isinstance(valor, str) and valor.isascii() and valor.isdigit():
        return int(valor)
    return None


def golos_por_parte(partida):
    """Devolve (casa 1P, fora 1P, casa 2P, fora 2P), ou None sem dados seguros."""
    score = partida.get("score") or {}
    if not isinstance(score, dict):
        return None
    regular = score.get("regularTime") or {}
    full = score.get("fullTime") or {}
    half = score.get("halfTime") or {}
    if not all(isinstance(item, dict) for item in (regular, full, half)):
        return None
    h, a = (inteiro_golos(regular.get(k)) for k in ("home", "away"))
    if h is None or a is None:
        # Não utilizar um placar que possa incluir prolongamento ou penáltis.
        if score.get("duration") not in (None, "", "REGULAR"):
            return None
        h, a = (inteiro_golos(full.get(k)) for k in ("home", "away"))
    hh, ha = (inteiro_golos(half.get(k)) for k in ("home", "away"))
    if None in (h, a, hh, ha) or hh > h or ha > a:
        return None
    if partida.get("_intervalo_estimado"):
        return None
    return hh, ha, h - hh, a - ha


def avaliar_golos_equipa_parte(previsao, partida):
    tipo = previsao.get("tipo_previsao")
    if tipo not in TIPOS_GOLOS_PARTES:
        return None
    if partida.get("status", "FINISHED") != "FINISHED":
        return None
    valores = golos_por_parte(partida)
    valor = previsao.get("valor_previsao")
    if valores is None or valor not in OPCOES_GOLOS_PARTES.values():
        return None
    hh, ha, sh, sa = valores
    lado, parte = TIPOS_GOLOS_PARTES[tipo]
    n = valores[(parte - 1) * 2 + (lado == "away")]
    acertou = cumpre(n, valor)
    return f"{hh + sh}-{ha + sa}", f"{n} golos na {parte}.ª parte", acertou


def cumpre(n, valor):
    if valor == "0":
        return n == 0
    if valor.endswith("+"):
        return n >= int(valor[:-1])
    return n <= int(valor[:-1])


def contradicao_golos_partes(existentes, novo_tipo, novo_valor):
    """Verificar se existe um placar por partes compatível com as previsões.
    Só entra em ação quando existe um tipo por parte ou handicap.
    """
    limites = {
        "golos_tempo_regulamentar": 5,
        "golos_intervalo": 3,
        "golos_segunda_parte": 3,
        "golos_equipa_casa": 4,
        "golos_equipa_fora": 4,
        **dict.fromkeys(TIPOS_GOLOS_PARTES, 3),
    }
    alternativas = {
        "resultado": {"Casa", "Fora", "Empate"},
        "dupla_possibilidade": {"CasaEmpate", "ForaEmpate", "CasaFora"},
        "ambas_marcam": {"Sim", "Não"},
    }
    if novo_tipo not in limites and novo_tipo not in alternativas and novo_tipo not in TIPOS_HANDICAP:
        return False
    previsoes = [(p.get("tipo_previsao"), p.get("valor_previsao")) for p in existentes]
    previsoes.append((novo_tipo, novo_valor))
    if not any(t in TIPOS_GOLOS_PARTES or t in TIPOS_HANDICAP for t, _ in previsoes):
        return False
    regras = []
    for tipo, valor in previsoes:
        if tipo in limites:
            opcoes = {"0"} | {f"{i}{s}" for i in range(1, limites[tipo] + 1) for s in "+-"}
            if valor in opcoes:
                regras.append((tipo, valor))
        elif tipo in TIPOS_HANDICAP and valor in LINHAS_HANDICAP:
            regras.append((tipo, valor))
        elif tipo in alternativas and valor in alternativas[tipo]:
            regras.append((tipo, valor))
    # Acima do maior limite (5), valores adicionais só interessam para
    # distinguir vitória/empate; 12 cobre também os dois períodos agregados.
    for hh, ha, sh, sa in product(range(13), repeat=4):
        h, a = hh + sh, ha + sa
        numeros = {
            "golos_tempo_regulamentar": h + a,
            "golos_intervalo": hh + ha,
            "golos_segunda_parte": sh + sa,
            "golos_equipa_casa": h, "golos_equipa_fora": a,
            "golos_equipa_casa_intervalo": hh, "golos_equipa_fora_intervalo": ha,
            "golos_equipa_casa_segunda_parte": sh, "golos_equipa_fora_segunda_parte": sa,
        }
        resultado = "Casa" if h > a else "Fora" if a > h else "Empate"
        def valida(tipo, valor):
            if tipo in TIPOS_HANDICAP:
                return cumpre_handicap(tipo, valor, h, a)
            if tipo in numeros:
                return cumpre(numeros[tipo], valor)
            if tipo == "ambas_marcam":
                return (h > 0 and a > 0) == (valor == "Sim")
            if tipo == "resultado":
                return resultado == valor
            return resultado in {
                "CasaEmpate": {"Casa", "Empate"},
                "ForaEmpate": {"Fora", "Empate"},
                "CasaFora": {"Casa", "Fora"},
            }[valor]
        if all(valida(t, v) for t, v in regras):
            return False
    return True
