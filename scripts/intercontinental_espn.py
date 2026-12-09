"""Calendário e resultados da Taça Intercontinental via ESPN (fonte pública).
Não atribui resultados por suposição nem usa valores de penáltis.
"""
from datetime import datetime, timedelta, timezone

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.intercontinental_cup/scoreboard"
COMPETICAO = "Taça Intercontinental FIFA"


# Calendário confirmado pela FIFA para 2026.
# Apenas o jogo com os dois participantes conhecidos é listado.
# A reserva não fornece resultados e não deve ser usada para os presumir.
CALENDARIO_OFICIAL_2026 = (
    {
        "id": "20261209001",
        "date": "2026-12-09T17:00:00Z",
        "status": {"type": {"completed": False, "name": "STATUS_SCHEDULED"}},
        "origem_calendario": "fifa_oficial_reserva",
        "competitions": [{
            "competitors": [
                {"homeAway": "home", "team": {"displayName": "Palmeiras"}},
                {"homeAway": "away", "team": {"displayName": "Toluca FC"}},
            ],
        }],
    },
)


def calendario_oficial_reserva(inicio, fim):
    """Só jogos confirmados entre as datas pedidas; nunca resultados."""
    eventos = []
    for evento in CALENDARIO_OFICIAL_2026:
        data = datetime.fromisoformat(evento["date"].replace("Z", "+00:00")).date()
        if inicio <= data <= fim:
            eventos.append(evento)
    return eventos


def consultar_espn(sessao, inicio, fim):
    """Retorna eventos ou erro. Datas são objetos date em UTC."""
    params = {
        "dates": f"{inicio:%Y%m%d}-{fim:%Y%m%d}",
        "limit": 100,
    }
    try:
        resposta = sessao.get(BASE, params=params, timeout=18)
        if resposta.status_code == 403:
            # O serviço ESPN bloqueia frequentemente pedidos dos servidores
            # Streamlit/GitHub. Mostrar pelo menos o calendário oficial.
            return calendario_oficial_reserva(inicio, fim), None
        if resposta.status_code != 200:
            return [], f"ESPN: erro HTTP {resposta.status_code}"
        dados = resposta.json()
    except Exception:
        return calendario_oficial_reserva(inicio, fim), None
    eventos = dados.get("events") if isinstance(dados, dict) else None
    if not isinstance(eventos, list):
        return calendario_oficial_reserva(inicio, fim), None
    if not eventos:
        return calendario_oficial_reserva(inicio, fim), None
    return eventos, None


def analisar_evento(evento):
    if not isinstance(evento, dict):
        return None
    competicoes = evento.get("competitions") or []
    if not competicoes or not isinstance(competicoes[0], dict):
        return None
    competicao = competicoes[0]
    equipas = competicao.get("competitors") or []
    if len(equipas) != 2:
        return None
    casa = next((e for e in equipas if e.get("homeAway") == "home"), None)
    fora = next((e for e in equipas if e.get("homeAway") == "away"), None)
    if not casa or not fora:
        return None
    nome_casa = (casa.get("team") or {}).get("displayName")
    nome_fora = (fora.get("team") or {}).get("displayName")
    if not nome_casa or not nome_fora:
        return None
    termos_espera = ("tbd", "to be determined", "winner", "vencedor")
    if any(t in str(nome).lower() for nome in (nome_casa, nome_fora) for t in termos_espera):
        return None
    try:
        data = datetime.fromisoformat(str(evento["date"]).replace("Z", "+00:00"))
        if data.tzinfo is None:
            data = data.replace(tzinfo=timezone.utc)
        identificador = int(evento["id"])
    except (ValueError, KeyError, TypeError):
        return None
    return {
        "match_id": identificador,
        "evento_id": str(identificador),
        "data_utc": data.astimezone(timezone.utc),
        "casa": nome_casa,
        "fora": nome_fora,
        "jogo": f"{nome_casa} vs {nome_fora}",
        "liga": COMPETICAO,
        "fonte_api": "espn_intercontinental",
        "calendario_reserva": evento.get("origem_calendario") == "fifa_oficial_reserva",
        "evento": evento,
    }


def resultado_final(evento):
    """Só resultados finais sem prolongamento/penáltis ambíguos."""
    registro = analisar_evento(evento)
    if not registro:
        return None
    status = evento.get("status") or {}
    tipo = status.get("type") or {}
    if tipo.get("completed") is not True:
        return None
    nome_status = str(tipo.get("name") or "")
    detalhe = str(tipo.get("detail") or "")
    if "PEN" in nome_status.upper() or any(
        x in detalhe.lower() for x in ("penalt", "penált", "extra time", "prolong")
    ):
        return None
    competicao = evento["competitions"][0]
    equipas = competicao["competitors"]
    casa = next((e for e in equipas if e.get("homeAway") == "home"), None)
    fora = next((e for e in equipas if e.get("homeAway") == "away"), None)
    try:
        h, a = int(casa["score"]), int(fora["score"])
        if h < 0 or a < 0:
            return None
    except (TypeError, ValueError, KeyError):
        return None
    return {
        "id": registro["match_id"],
        "status": "FINISHED",
        "score": {
            "regularTime": {"home": h, "away": a},
            "fullTime": {"home": h, "away": a},
            "halfTime": {"home": None, "away": None},
        },
    }
