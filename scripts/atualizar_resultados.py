"""Atualização agendada das previsões desportivas entre amigos.

Executado pelo GitHub Actions; não executa a interface Streamlit.
Só atualiza registos quando o resultado é final e inequívoco.
"""
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from tenis_regras import avaliar_tenis
from futebol_estatisticas import avaliar_estatistica, TIPOS_ESTATISTICA
from handicap import TIPOS_HANDICAP, avaliar_handicap, estado_avaliacao
from golos_partes import TIPOS_GOLOS_PARTES, avaliar_golos_equipa_parte
from estatisticas_web import complementar_estatisticas
from estatisticas_pitch import PitchAPI
from mma_regras import avaliar_mma
from intercontinental_espn import consultar_espn, resultado_final

TZ = ZoneInfo("Europe/Lisbon")
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "previsoes-amigos-resultados/1.0"})
UPDATED = 0
WARNINGS = []
BASE = os.getenv("SUPABASE_URL", "").rstrip("/")
ADMIN_KEY = os.getenv("SUPABASE_SECRET_KEY", "")


def warning(message):
    WARNINGS.append(message)
    print("AVISO:", message)


def json_get(url, *, headers=None, params=None):
    try:
        r = SESSION.get(url, headers=headers, params=params, timeout=18)
        if not r.ok:
            warning(f"{url.split('/')[2]}: HTTP {r.status_code}")
            return None
        return r.json()
    except (requests.RequestException, ValueError) as exc:
        warning(f"Consulta falhou: {type(exc).__name__}")
        return None


def admin_headers():
    return {
        "apikey": ADMIN_KEY,
        "Content-Type": "application/json",
    }


def pending_rows():
    data = json_get(
        f"{BASE}/rest/v1/previsoes",
        headers=admin_headers(),
        params={"select": "*", "resultado": "eq.Pendente", "limit": "500"},
    )
    return data if isinstance(data, list) else []


def started(row):
    try:
        dt = datetime.strptime(str(row.get("data")), "%d/%m/%Y %H:%M")
        return dt.replace(tzinfo=TZ) < datetime.now(TZ) - timedelta(hours=2)
    except (TypeError, ValueError):
        return False


def update_prediction(row, score, result_text, correct):
    global UPDATED
    rid = row["id"]
    payload = {
        "placar": str(score),
        "resultado_real": str(result_text),
        "resultado": estado_avaliacao(row.get("tipo_previsao"), correct),
    }
    try:
        response = SESSION.patch(
            f"{BASE}/rest/v1/previsoes",
            headers={**admin_headers(), "Prefer": "return=minimal"},
            params={"id": f"eq.{rid}", "resultado": "eq.Pendente"},
            json=payload,
            timeout=18,
        )
        if response.status_code in (200, 204):
            UPDATED += 1
            print(f"Previsão {rid} atualizada")
        else:
            warning(f"Supabase PATCH: HTTP {response.status_code}")
    except requests.RequestException:
        warning("Erro de ligação ao Supabase ao atualizar previsão")


def goals(partida):
    score = partida.get("score") or {}
    reg = score.get("regularTime") or {}
    full = score.get("fullTime") or {}
    half = score.get("halfTime") or {}
    h = reg.get("home")
    a = reg.get("away")
    if h is None or a is None:
        h, a = full.get("home"), full.get("away")
    return h, a, half.get("home"), half.get("away")


def threshold(actual, value):
    if str(value) == "0":
        return actual == 0
    if isinstance(value, str) and value.endswith("-"):
        try:
            return actual <= int(value[:-1])
        except ValueError:
            return False
    if isinstance(value, str) and value.endswith("+"):
        try:
            return actual >= int(value[:-1])
        except ValueError:
            return False
    return False

def assess_football(prediction, partida):
    if prediction.get("tipo_previsao") in TIPOS_HANDICAP:
        return avaliar_handicap(prediction, partida)
    if prediction.get("tipo_previsao") in TIPOS_GOLOS_PARTES:
        return avaliar_golos_equipa_parte(prediction, partida)
    h, a, hh, ha = goals(partida)
    if h is None or a is None:
        return None
    try:
        h, a = int(h), int(a)
    except (TypeError, ValueError):
        return None
    typ = prediction.get("tipo_previsao") or "resultado"
    val = prediction.get("valor_previsao") or prediction.get("previsao")
    score = f"{h}-{a}"
    result = "Casa" if h > a else "Fora" if a > h else "Empate"
    if typ == "resultado":
        return score, result, val == result
    if typ == "dupla_possibilidade":
        matched = {
            "CasaEmpate": ("Casa", "Empate"),
            "ForaEmpate": ("Fora", "Empate"),
            "CasaFora": ("Casa", "Fora"),
        }
        if val not in matched:
            return None
        return score, result, result in matched[val]
    if typ == "golos_tempo_regulamentar":
        return score, f"{h + a} golos", threshold(h + a, val)
    if typ == "golos_intervalo":
        if hh is None or ha is None:
            return None
        total = int(hh) + int(ha)
        return score, f"{total} golos ao intervalo", threshold(total, val)
    if typ == "golos_segunda_parte":
        if hh is None or ha is None:
            return None
        try:
            total = h + a - int(hh) - int(ha)
        except (ValueError, TypeError):
            return None
        if total < 0:
            return None
        return score, f"{total} golos na 2.ª parte", threshold(total, val)
    if typ in TIPOS_ESTATISTICA:
        return avaliar_estatistica(prediction, partida)
    if typ in ("golos_equipa_casa", "golos_equipa_fora"):
        total = h if typ.endswith("casa") else a
        return score, f"{total} golos", threshold(total, val)
    if typ == "ambas_marcam":
        value = "Sim" if h > 0 and a > 0 else "Não"
        return score, value, val == value
    return None


def football_data(rows):
    key = os.getenv("FOOTBALL_API_KEY")
    if not rows or not key:
        return
    pitch = PitchAPI(os.getenv("PITCHAPI_API_KEY", ""), pedir=SESSION.get)
    ids = sorted({str(r["match_id"]) for r in rows if r.get("match_id")})
    for start in range(0, len(ids), 40):
        data = json_get(
            "https://api.football-data.org/v4/matches",
            headers={"X-Auth-Token": key},
            params={"ids": ",".join(ids[start:start + 40])},
        )
        matches = data.get("matches", []) if isinstance(data, dict) else []
        indexed = {
            str(m.get("id")): m
            for m in matches
            if isinstance(m, dict) and m.get("status") == "FINISHED"
        }
        # Os totais de remates/cantos podem não constar da lista de jogos.
        # Consultar o detalhe apenas para os jogos com essas previsões.
        detalhes = {}
        for row in rows:
            if row.get("tipo_previsao") not in TIPOS_ESTATISTICA:
                continue
            mid = str(row.get("match_id") or "")
            if mid in detalhes or mid not in indexed:
                continue
            if len(detalhes) >= 12:  # respeitar as quotas da API
                break
            detalhe = json_get(
                f"https://api.football-data.org/v4/matches/{mid}",
                headers={"X-Auth-Token": key},
            )
            if isinstance(detalhe, dict) and detalhe.get("status") == "FINISHED":
                detalhes[mid] = detalhe
            else:
                detalhes[mid] = None

        for row in rows:
            mid = str(row.get("match_id"))
            base_match = indexed.get(mid)
            if not base_match:
                continue
            if row.get("tipo_previsao") in TIPOS_ESTATISTICA:
                match = detalhes.get(mid) or base_match
                evaluation = assess_football(row, match)
                if evaluation is None:
                    # Manter a identidade e o estado final fornecidos pela API oficial.
                    match = {**base_match, **match}
                    match = complementar_estatisticas(row, match)
                    evaluation = assess_football(row, match)
                    if evaluation is None:
                        match = pitch.complementar(row, match)
                        evaluation = assess_football(row, match)
                    if evaluation is not None and match.get("_fonte_estatisticas"):
                        print(f"Estatísticas do jogo {mid}: {match['_fonte_estatisticas']}")
                if evaluation is None:
                    warning(f"Estatísticas finais indisponíveis para o jogo {mid}; continua pendente.")
            else:
                evaluation = assess_football(row, base_match)
            if evaluation is not None:
                update_prediction(row, *evaluation)
    if pitch.erro:
        warning(pitch.erro)


def brazil(rows):
    key = os.getenv("BRASILEIRAO_API_KEY")
    if not key:
        return
    headers = {
        "X-RapidAPI-Key": key,
        "X-RapidAPI-Host": "brasileirao-serie-a.p.rapidapi.com",
    }
    by_id = defaultdict(list)
    for row in rows:
        by_id[str(row.get("match_id"))].append(row)
    for identifier, predictions in list(by_id.items())[:12]:
        data = json_get(
            f"https://brasileirao-serie-a.p.rapidapi.com/matches/{identifier}",
            headers=headers,
        )
        item = data.get("data") if isinstance(data, dict) else None
        if not isinstance(item, dict):
            continue
        if str(item.get("status", "")).lower() != "finished":
            continue
        score = item.get("score") or {}
        halftime = (item.get("halfTime") or item.get("halftime")
                    or score.get("halfTime") or score.get("halftime") or {})
        match = {
            "score": {
                "regularTime": {
                    "home": score.get("home"), "away": score.get("away")
                },
                "halfTime": {
                    "home": halftime.get("home"), "away": halftime.get("away")
                },
            }
        }
        for row in predictions:
            evaluation = assess_football(row, match)
            if evaluation:
                update_prediction(row, *evaluation)


def ninjas(rows):
    key = os.getenv("API_NINJAS_KEY")
    if not rows or not key:
        return
    by_id = defaultdict(list)
    for row in rows:
        if row.get("evento_id"):
            by_id[row["evento_id"]].append(row)
    for game_id, predictions in list(by_id.items())[:8]:
        data = json_get(
            "https://api.api-ninjas.com/v1/soccermatches",
            headers={"X-Api-Key": key},
            params={"game_id": game_id},
        )
        if not isinstance(data, list):
            print(f"API Ninjas: resposta indisponível para {game_id}")
            continue
        item = next(
            (r for r in data if str(r.get("game_id")) == str(game_id)),
            None,
        )
        if not item:
            print(f"API Ninjas: encontro {game_id} não encontrado")
            continue
        status = str(item.get("status") or "desconhecido").lower()
        print(f"API Ninjas: {game_id}, estado={status}")
        if status != "final":
            continue
        # Em prolongamento/penáltis, usar apenas os dois períodos regulamentares.
        period = item.get("period_scores") or {}
        hp = period.get("home") or []
        ap = period.get("away") or []
        if item.get("decided_in") in ("extra_time", "penalties"):
            if not (isinstance(hp, list) and isinstance(ap, list)
                    and len(hp) >= 2 and len(ap) >= 2
                    and all(type(n) is int and n >= 0 for n in hp[:2] + ap[:2])):
                continue
            h, a = sum(hp[:2]), sum(ap[:2])
        else:
            h, a = item.get("home_score"), item.get("away_score")
        if not isinstance(h, int) or not isinstance(a, int):
            continue
        match = {
            "score": {
                "regularTime": {"home": h, "away": a},
                "halfTime": {
                    "home": hp[0] if hp else None,
                    "away": ap[0] if ap else None,
                },
            }
        }
        for row in predictions:
            evaluation = assess_football(row, match)
            if evaluation:
                update_prediction(row, *evaluation)


def normalize(text):
    t = unicodedata.normalize("NFKD", str(text or "").casefold())
    return re.sub(r"[^a-z0-9]", "", "".join(
        c for c in t if not unicodedata.combining(c)
    ))


def tennis(rows):
    key = os.getenv("TENNIS_SCHEDULE_API_KEY")
    if not rows or not key:
        return
    groups = defaultdict(list)
    for row in rows:
        try:
            date = datetime.strptime(row["data"], "%d/%m/%Y %H:%M").date()
            tour = "wta" if row.get("fonte_api") == "tennis_rapidapi_wta" else "atp"
            groups[(tour, date.isoformat())].append(row)
        except (KeyError, ValueError):
            continue
    headers = {
        "X-RapidAPI-Key": key,
        "X-RapidAPI-Host": "tennis-api-atp-wta-itf.p.rapidapi.com",
    }
    for (tour, date), predictions in list(groups.items())[:8]:
        data = json_get(
            f"https://tennis-api-atp-wta-itf.p.rapidapi.com/tennis/v2/{tour}/results/{date}",
            headers=headers,
        )
        if not isinstance(data, dict):
            continue
        records = data.get("data", [])
        if isinstance(records, dict):
            records = records.get("singles", [])
        if not isinstance(records, list):
            continue
        for row in predictions:
            pnames = {normalize(row.get("casa")), normalize(row.get("fora"))}
            candidates = []
            for item in records:
                if not isinstance(item, dict) or not item.get("result"):
                    continue
                player1 = item.get("player1") or {}
                player2 = item.get("player2") or {}
                if not isinstance(player1, dict) or not isinstance(player2, dict):
                    continue
                names = {normalize(player1.get("name")), normalize(player2.get("name"))}
                if pnames == names and all(names):
                    candidates.append(item)
            # Correspondência única de participantes e dia; caso contrário, não atribuir.
            if len(candidates) != 1:
                continue
            item = candidates[0]
            winner = (item.get("player1") or {}).get("name")
            if not winner:
                continue
            indice = (
                0 if normalize(winner) == normalize(row.get("casa"))
                else 1
            )
            resultado = {
                "placar": str(item["result"]),
                "winner_name": winner,
                "winner_index": indice,
            }
            avaliacao = avaliar_tenis(row, resultado)
            if avaliacao is not None:
                update_prediction(row, *avaliacao)


def intercontinental(rows):
    """Verificar resultados da Taça Intercontinental sem nova chave de API."""
    if not rows:
        return
    por_dia = defaultdict(list)
    for row in rows:
        try:
            dia = datetime.strptime(
                row["data"], "%d/%m/%Y %H:%M"
            ).date()
        except (ValueError, KeyError, TypeError):
            continue
        por_dia[dia].append(row)
    for dia, previsoes in list(por_dia.items())[:12]:
        eventos, erro = consultar_espn(
            SESSION, dia - timedelta(days=1), dia + timedelta(days=1)
        )
        if erro:
            warning(erro)
            continue
        index = {str(evento.get("id")): evento for evento in eventos
                 if isinstance(evento, dict) and evento.get("id")}
        for previsao in previsoes:
            jogo = index.get(str(previsao.get("match_id")))
            if not jogo:
                continue
            resultado = resultado_final(jogo)
            if resultado is None:
                continue
            avaliacao = assess_football(previsao, resultado)
            if avaliacao is not None:
                update_prediction(previsao, *avaliacao)


def ufc(rows):
    key = os.getenv("UFC_API_KEY")
    if not rows or not key:
        return
    ids = defaultdict(list)
    for row in rows:
        if row.get("evento_id"):
            ids[row["evento_id"]].append(row)
    for event_id, predictions in list(ids.items())[:6]:
        data = json_get(
            f"https://api.ufcalendar.com/v1/fights/{event_id}",
            headers={"Authorization": f"Bearer {key}"},
        )
        item = data.get("data") if isinstance(data, dict) else None
        if not isinstance(item, dict):
            continue
        outcome = item.get("result") or {}
        winner_id = outcome.get("winner_fighter_id")
        fighter_a = item.get("fighter_a") or {}
        fighter_b = item.get("fighter_b") or {}
        if winner_id is None:
            continue
        if str(winner_id) == str(fighter_a.get("id")):
            winner_name, idx = fighter_a.get("name"), 0
        elif str(winner_id) == str(fighter_b.get("id")):
            winner_name, idx = fighter_b.get("name"), 1
        else:
            continue
        ronda = outcome.get("round")
        score = str(outcome.get("method") or "Resultado final")
        if ronda is not None:
            score += f" · R{ronda}"
        resultado = {
            "status": "FINISHED",
            "round": ronda,
            "placar": score,
            "winner_index": idx,
            "winner_name": winner_name,
        }
        for row in predictions:
            avaliacao = avaliar_mma(row, resultado)
            if avaliacao is not None:
                update_prediction(row, *avaliacao)


def main():
    if not BASE or not ADMIN_KEY:
        print("GitHub Secrets SUPABASE_URL e SUPABASE_SECRET_KEY em falta.")
        return 2
    pending = [r for r in pending_rows() if started(r)]
    print(f"Previsões pendentes com início há mais de 2 horas: {len(pending)}")
    groups = defaultdict(list)
    for row in pending:
        source = row.get("fonte_api")
        if source == "espn_intercontinental":
            groups["intercontinental"].append(row)
        elif source in ("tennis_rapidapi_atp", "tennis_rapidapi_wta"):
            groups["tennis"].append(row)
        elif source in ("ufcalendar", "api_mma"):
            groups["ufc"].append(row)
        elif source == "rapidapi_brasileirao" or row.get("liga") == "Brasileirão Série A":
            groups["brazil"].append(row)
        elif source == "api_ninjas_football":
            groups["ninjas"].append(row)
        elif source == "football_data" or source is None:
            groups["football"].append(row)
    football_data(groups["football"])
    brazil(groups["brazil"])
    ninjas(groups["ninjas"])
    intercontinental(groups["intercontinental"])
    tennis(groups["tennis"])
    ufc(groups["ufc"])
    print(f"Previsões atualizadas: {UPDATED}; avisos: {len(WARNINGS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
