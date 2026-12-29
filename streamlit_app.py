import streamlit as st
import requests
from scripts.tenis_regras import avaliar_tenis
# O Streamlit pode conservar o módulo anterior em memória durante o deploy.
# Recarregar a versão atual e manter o arranque compatível com a versão antiga.
from importlib import reload as _reload_module
from scripts import futebol_estatisticas as _futebol_estatisticas
if not hasattr(_futebol_estatisticas, "EQUIPAS_ESTATISTICA"):
    try:
        _reload_module(_futebol_estatisticas)
    except (ImportError, OSError):
        pass
avaliar_estatistica = _futebol_estatisticas.avaliar_estatistica
TIPOS_ESTATISTICA = _futebol_estatisticas.TIPOS_ESTATISTICA
EQUIPAS_ESTATISTICA = {
    tipo: lado
    for tipo, lado in getattr(_futebol_estatisticas, "EQUIPAS_ESTATISTICA", {}).items()
    if tipo in TIPOS_ESTATISTICA
}
from scripts.estatisticas_pitch import PitchAPI
from scripts.golos_partes import (
    TIPOS_GOLOS_PARTES, EQUIPAS_GOLOS, OPCOES_GOLOS_PARTES,
    golos_por_parte, avaliar_golos_equipa_parte, contradicao_golos_partes,
)
from scripts.handicap import (TIPOS_HANDICAP, opcoes_handicap, etiqueta_handicap, avaliar_handicap, probabilidade_handicap, estado_avaliacao)
from scripts.mma_regras import avaliar_mma, opcoes_rounds, dificuldade_round
from scripts.intercontinental_espn import consultar_espn, analisar_evento, resultado_final
import re
import hashlib
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from collections import defaultdict, Counter


# =========================================================
# CONFIGURAÇÃO
# =========================================================

st.set_page_config(
    page_title="Previsões Desportivas",
    page_icon="⚽",
    layout="wide"
)

SUPABASE_URL = st.secrets["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]
SUPABASE_SECRET_KEY = st.secrets["SUPABASE_SECRET_KEY"]
FOOTBALL_API_KEY = st.secrets["FOOTBALL_API_KEY"]
API_FOOTBALL_KEY = st.secrets.get("API_FOOTBALL_KEY", "")
PITCHAPI_API_KEY = st.secrets.get("PITCHAPI_API_KEY", "")
API_NINJAS_KEY = st.secrets.get("API_NINJAS_KEY", "")
BRASILEIRAO_API_KEY = st.secrets.get("BRASILEIRAO_API_KEY", "")
TENNIS_SCHEDULE_API_KEY = st.secrets.get("TENNIS_SCHEDULE_API_KEY", "")
MMA_API_KEY = st.secrets.get("MMA_API_KEY", "")
UFC_API_KEY = st.secrets.get("UFC_API_KEY", "")

# Cookie encriptado para manter a sessão iniciada entre visitas.
# A chave privada do servidor é usada apenas como palavra-passe de encriptação.
# Sessão temporária do Streamlit: sem componente externo de cookies.
# Nota: a sessão não persiste depois de fechar/recarregar a página.
class SessionCookies:
    def __init__(self):
        if "_cookies_temporarios" not in st.session_state:
            st.session_state["_cookies_temporarios"] = {}

    def get(self, chave, default=None):
        return st.session_state["_cookies_temporarios"].get(chave, default)

    def __getitem__(self, chave):
        return st.session_state["_cookies_temporarios"][chave]

    def __setitem__(self, chave, valor):
        st.session_state["_cookies_temporarios"][chave] = valor

    def __contains__(self, chave):
        return chave in st.session_state["_cookies_temporarios"]

    def __delitem__(self, chave):
        st.session_state["_cookies_temporarios"].pop(chave, None)

    def save(self):
        pass


cookies = SessionCookies()

TZ = ZoneInfo("Europe/Lisbon")

LIGAS = {
    "Liga Portuguesa": "PPL",
    "Premier League": "PL",
    "La Liga": "PD",
    "Serie A": "SA",
    "Liga Francesa (Ligue 1)": "FL1",
    "Bundesliga": "BL1",
    "Champions League": "CL",
    "Liga Europa": "EL",
    "Conference League": "UCL",
    "Liga das Nações (UEFA)": "API_NINJAS_UNL",
    "Mundial de Clubes FIFA": "API_NINJAS_CWC",
    "Taça Intercontinental FIFA": "FIFA_CALENDARIO",
    "Brasileirão Série A": "API_FOOTBALL_BR",
}

NOMES_TIPOS = {
    "resultado": "Resultado do jogo",
    "handicap_casa": "Handicap — equipa da casa",
    "handicap_fora": "Handicap — equipa visitante",
    "golos_tempo_regulamentar": "Golos — tempo regulamentar",
    "golos_intervalo": "Golos — 1.ª parte",
    "golos_segunda_parte": "Golos — 2.ª parte",
    "remates_total": "Remates — total",
    "remates_baliza": "Remates à baliza — total",
    "cantos_total": "Cantos — total",
    "remates_equipa_casa": "Remates — equipa da casa",
    "remates_equipa_fora": "Remates — equipa visitante",
    "remates_baliza_equipa_casa": "Remates à baliza — equipa da casa",
    "remates_baliza_equipa_fora": "Remates à baliza — equipa visitante",
    "golos_equipa_casa": "Golos — equipa da casa",
    "golos_equipa_fora": "Golos — equipa visitante",
    "golos_equipa_casa_intervalo": "Golos — equipa da casa (1.ª parte)",
    "golos_equipa_fora_intervalo": "Golos — equipa visitante (1.ª parte)",
    "golos_equipa_casa_segunda_parte": "Golos — equipa da casa (2.ª parte)",
    "golos_equipa_fora_segunda_parte": "Golos — equipa visitante (2.ª parte)",
    "ambas_marcam": "Ambas as equipas marcam",
    "dupla_possibilidade": "Dupla possibilidade",
    "tenis_vencedor": "Vencedor do encontro",
    "tenis_total_sets": "Número de sets (exato)",
    "tenis_jogador_set": "Jogador ganha pelo menos 1 set",
    "tenis_ambos_sets": "Ambos ganham pelo menos 1 set",
    "tenis_total_jogos": "Total de jogos (games)",
    "mma_vencedor": "Vencedor da luta",
    "mma_round_final": "Round final da luta",
    "mma_chega_round": "A luta chega ao round",
}

MINIMO_RANKING_PRECISAO = 10


# =========================================================
# FUNÇÕES GERAIS
# =========================================================

def limpar_username(username):
    username = username.strip().lower()
    username = unicodedata.normalize("NFKD", username)
    username = "".join(
        c for c in username
        if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9_]", "", username)


def username_para_email(username):
    return f"{limpar_username(username)}@users.example.com"


def parse_data_jogo(valor):
    if not valor:
        return None
    try:
        return datetime.strptime(
            valor,
            "%d/%m/%Y %H:%M"
        ).replace(tzinfo=TZ)
    except Exception:
        try:
            # Registos antigos podem conter só o dia, sem hora.
            return datetime.strptime(valor, "%d/%m/%Y").replace(tzinfo=TZ)
        except (ValueError, TypeError):
            return None


def parse_created_at(valor):
    if not valor:
        return None
    try:
        return datetime.fromisoformat(
            valor.replace("Z", "+00:00")
        ).astimezone(TZ)
    except Exception:
        return None


def jogo_comecou(previsao_ou_jogo):
    data = parse_data_jogo(
        previsao_ou_jogo.get("data")
    )
    if data is None:
        return False
    return datetime.now(TZ) >= data



def modalidade_previsao(p):
    return p.get("modalidade") or "Futebol"


def chave_evento(p):
    return (
        modalidade_previsao(p),
        p.get("fonte_api") or "",
        p.get("evento_id") or p.get("match_id"),
    )



def calcular_pontos(previsao):
    resultado = previsao.get("resultado", "Pendente")
    try:
        confianca = int(previsao.get("confianca", 0) or 0)
    except Exception:
        confianca = 0

    try:
        multiplicador = float(previsao.get("multiplicador", 1) or 1)
    except Exception:
        multiplicador = 1.0

    if resultado == "Acertou":
        return confianca * multiplicador
    if resultado == "Errou":
        return -confianca
    return 0


def formatar_pontos(valor):
    try:
        numero = float(valor)
    except Exception:
        numero = 0.0

    if numero.is_integer():
        return f"{int(numero):+d}"
    return f"{numero:+.1f}"


def inicio_semana(agora=None):
    agora = agora or datetime.now(TZ)
    base = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    return base - timedelta(days=base.weekday())


def filtrar_periodo(lista, periodo):
    agora = datetime.now(TZ)
    if periodo == "Total":
        return list(lista)

    if periodo == "Esta semana":
        inicio = inicio_semana(agora)
        return [p for p in lista if (parse_data_jogo(p.get("data")) or parse_created_at(p.get("created_at"))) and (parse_data_jogo(p.get("data")) or parse_created_at(p.get("created_at"))) >= inicio]

    if periodo == "Este mês":
        inicio = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return [p for p in lista if (parse_data_jogo(p.get("data")) or parse_created_at(p.get("created_at"))) and (parse_data_jogo(p.get("data")) or parse_created_at(p.get("created_at"))) >= inicio]

    return list(lista)


def valor_minimo_golos(valor):
    if valor == "0":
        return 0
    if isinstance(valor, str) and valor.endswith("+"):
        try:
            return int(valor[:-1])
        except Exception:
            return None
    return None


def verificar_meta_golos(golos, valor):
    if golos is None:
        return None
    if valor == "0":
        return golos == 0
    if isinstance(valor, str) and valor.endswith("-"):
        try:
            return golos <= int(valor[:-1])
        except ValueError:
            return False
    minimo = valor_minimo_golos(valor)
    if minimo is not None:
        return golos >= minimo
    return False


def categoria_estatistica(tipo):
    if tipo in TIPOS_HANDICAP:
        return "Handicap de golos"
    if tipo in TIPOS_GOLOS_PARTES:
        return f"Golos — equipa ({TIPOS_GOLOS_PARTES[tipo][1]}.ª parte)"
    if tipo in [
        "golos_equipa_casa",
        "golos_equipa_fora",
    ]:
        return "Golos — equipa"
    return NOMES_TIPOS.get(tipo, tipo or "Sem tipo")


def estatisticas_basicas(lista):
    acertos = sum(
        1 for p in lista
        if p.get("resultado") == "Acertou"
    )
    erros = sum(
        1 for p in lista
        if p.get("resultado") == "Errou"
    )
    pendentes = sum(
        1 for p in lista
        if p.get("resultado", "Pendente") == "Pendente"
    )
    anuladas = sum(1 for p in lista if p.get("resultado") == "Anulada")
    concluidas = acertos + erros
    taxa = (
        acertos / concluidas * 100
        if concluidas else 0
    )
    pontos = sum(calcular_pontos(p) for p in lista)
    return {
        "acertos": acertos,
        "erros": erros,
        "pendentes": pendentes,
        "anuladas": anuladas,
        "concluidas": concluidas,
        "taxa": taxa,
        "pontos": pontos,
        "total": len(lista),
    }


def sequencias(lista):
    concluidas = [
        p for p in lista
        if p.get("resultado") in ["Acertou", "Errou"]
    ]
    concluidas.sort(
        key=lambda p: parse_created_at(
            p.get("created_at")
        ) or datetime.min.replace(tzinfo=TZ)
    )

    atual = 0
    melhor = 0

    for p in concluidas:
        if p.get("resultado") == "Acertou":
            atual += 1
            melhor = max(melhor, atual)
        else:
            atual = 0

    return atual, melhor


def melhor_categoria(lista):
    grupos = defaultdict(list)
    for p in lista:
        if p.get("resultado") in ["Acertou", "Errou"]:
            grupos[categoria_estatistica(
                p.get("tipo_previsao")
            )].append(p)

    ranking = []
    for nome, itens in grupos.items():
        e = estatisticas_basicas(itens)
        ranking.append((e["taxa"], e["concluidas"], nome))
    ranking.sort(reverse=True)

    return ranking[0][2] if ranking else "—"


def melhor_liga(lista):
    grupos = defaultdict(list)
    for p in lista:
        if p.get("resultado") in ["Acertou", "Errou"]:
            grupos[p.get("liga", "Sem liga")].append(p)

    ranking = []
    for nome, itens in grupos.items():
        e = estatisticas_basicas(itens)
        ranking.append((e["taxa"], e["concluidas"], nome))
    ranking.sort(reverse=True)

    return ranking[0][2] if ranking else "—"


def equipa_associada_previsao(p):
    if modalidade_previsao(p) == "MMA":
        valor = p.get("valor_previsao")
        if valor == "Lutador1":
            return p.get("casa")
        if valor == "Lutador2":
            return p.get("fora")
        return None

    if modalidade_previsao(p) == "Ténis":
        valor = p.get("valor_previsao")
        if valor == "Jogador1":
            return p.get("casa")
        if valor == "Jogador2":
            return p.get("fora")
        return None

    # Devolve apenas a equipa realmente associada à previsão.
    tipo = p.get("tipo_previsao")
    valor = p.get("valor_previsao")

    if tipo == "resultado":
        if valor == "Casa":
            return p.get("casa")
        if valor == "Fora":
            return p.get("fora")
        return None

    if tipo == "dupla_possibilidade":
        if valor == "CasaEmpate":
            return p.get("casa")
        if valor == "ForaEmpate":
            return p.get("fora")
        return None

    if EQUIPAS_GOLOS.get(tipo) == "home" or EQUIPAS_ESTATISTICA.get(tipo) == "home" or TIPOS_HANDICAP.get(tipo) == "home":
        return p.get("equipa_previsao") or p.get("casa")

    if EQUIPAS_GOLOS.get(tipo) == "away" or EQUIPAS_ESTATISTICA.get(tipo) == "away" or TIPOS_HANDICAP.get(tipo) == "away":
        return p.get("equipa_previsao") or p.get("fora")

    return None


def melhor_equipa(lista):
    grupos = defaultdict(list)

    for p in lista:
        if p.get("resultado") not in ["Acertou", "Errou"]:
            continue

        equipa = equipa_associada_previsao(p)
        if equipa:
            grupos[equipa].append(p)

    ranking = []
    for nome, itens in grupos.items():
        e = estatisticas_basicas(itens)
        ranking.append((e["taxa"], e["concluidas"], nome))

    ranking.sort(reverse=True)
    return ranking[0][2] if ranking else "—"


# =========================================================
# AUTENTICAÇÃO
# =========================================================

def criar_conta(username, password):
    url = f"{SUPABASE_URL}/auth/v1/signup"
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }
    dados = {
        "email": username_para_email(username),
        "password": password,
        "data": {
            "nome": username,
            "username": limpar_username(username),
        },
    }
    try:
        return requests.post(
            url,
            headers=headers,
            json=dados,
            timeout=20,
        )
    except requests.RequestException as erro:
        st.error(f"Erro de ligação: {erro}")
        return None


def fazer_login(username, password):
    url = (
        f"{SUPABASE_URL}/auth/v1/token"
        "?grant_type=password"
    )
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }
    dados = {
        "email": username_para_email(username),
        "password": password,
    }
    try:
        return requests.post(
            url,
            headers=headers,
            json=dados,
            timeout=20,
        )
    except requests.RequestException as erro:
        st.error(f"Erro de ligação: {erro}")
        return None


def fazer_refresh(refresh_token):
    url = (
        f"{SUPABASE_URL}/auth/v1/token"
        "?grant_type=refresh_token"
    )
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }
    try:
        return requests.post(
            url,
            headers=headers,
            json={"refresh_token": refresh_token},
            timeout=20,
        )
    except requests.RequestException:
        return None


def aplicar_sessao(dados, nome_fallback=None):
    # Um login real volta a permitir a restauração automática.
    st.session_state["manual_logout"] = False

    user = dados.get("user") or {}
    metadata = user.get("user_metadata", {}) or {}

    st.session_state["access_token"] = dados["access_token"]
    st.session_state["expires_at"] = dados.get("expires_at")
    st.session_state["user_id"] = user.get("id")
    st.session_state["nome"] = (
        metadata.get("nome")
        or metadata.get("username")
        or nome_fallback
        or "Utilizador"
    )

    refresh_token = dados.get("refresh_token")
    if refresh_token:
        cookies["refresh_token"] = refresh_token


def tentar_restaurar_sessao():
    if "access_token" in st.session_state:
        return True

    # Se o utilizador carregou em "Sair", não restaurar a sessão
    # automaticamente mesmo que o navegador ainda entregue o cookie antigo
    # durante o rerun imediato.
    if st.session_state.get("manual_logout"):
        return False

    refresh_token = cookies.get("refresh_token")
    if not refresh_token:
        return False

    r = fazer_refresh(refresh_token)

    if r is not None and r.status_code == 200:
        aplicar_sessao(r.json())
        return True

    if "refresh_token" in cookies:
        del cookies["refresh_token"]
        cookies.save()

    return False


def garantir_sessao_valida():
    if st.session_state.get("manual_logout"):
        return False

    if "access_token" not in st.session_state:
        return tentar_restaurar_sessao()

    expires_at = st.session_state.get("expires_at")
    if not expires_at:
        return True

    agora_ts = datetime.now(ZoneInfo("UTC")).timestamp()

    # Renova dois minutos antes do fim do token de acesso.
    if agora_ts < float(expires_at) - 120:
        return True

    refresh_token = cookies.get("refresh_token")
    if not refresh_token:
        return False

    r = fazer_refresh(refresh_token)
    if r is not None and r.status_code == 200:
        aplicar_sessao(r.json())
        return True

    return False


def terminar_sessao():
    # Bloqueia a restauração automática no rerun imediato.
    st.session_state["manual_logout"] = True

    # Apaga o refresh token persistente.
    if "refresh_token" in cookies:
        del cookies["refresh_token"]

    # Também gravamos um valor vazio para evitar que alguns navegadores
    # reutilizem o valor anterior enquanto o cookie é sincronizado.
    cookies["refresh_token"] = ""
    cookies.save()

    # Remove apenas os dados ligados à autenticação e sessão do utilizador.
    chaves_auth = [
        "access_token",
        "expires_at",
        "user_id",
        "nome",
        "resultados_verificados",
    ]

    for chave in chaves_auth:
        st.session_state.pop(chave, None)

    st.rerun()


# =========================================================
# SUPABASE
# =========================================================

def headers_utilizador():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": (
            f"Bearer {st.session_state['access_token']}"
        ),
        "Content-Type": "application/json",
    }


def headers_admin():
    return {
        "apikey": SUPABASE_SECRET_KEY,
        "Content-Type": "application/json",
    }


def carregar_previsoes():
    url = (
        f"{SUPABASE_URL}/rest/v1/previsoes"
        "?select=*"
        "&order=created_at.desc"
    )
    try:
        r = requests.get(
            url,
            headers=headers_utilizador(),
            timeout=20,
        )
        if r.status_code == 200:
            return r.json()
        st.error(
            f"Erro ao carregar previsões: {r.status_code}"
        )
    except requests.RequestException as erro:
        st.error(f"Erro ao carregar dados: {erro}")
    return []


def guardar_previsao(registo):
    url = f"{SUPABASE_URL}/rest/v1/previsoes"
    headers = headers_utilizador()
    headers["Prefer"] = "return=representation"
    try:
        return requests.post(
            url,
            headers=headers,
            json=registo,
            timeout=20,
        )
    except requests.RequestException as erro:
        st.error(f"Erro ao guardar: {erro}")
        return None


def atualizar_previsao_utilizador(previsao_id, dados):
    url = (
        f"{SUPABASE_URL}/rest/v1/previsoes"
        f"?id=eq.{previsao_id}"
    )
    headers = headers_utilizador()
    headers["Prefer"] = "return=minimal"
    try:
        return requests.patch(
            url,
            headers=headers,
            json=dados,
            timeout=20,
        )
    except requests.RequestException:
        return None


def apagar_previsao_utilizador(previsao_id):
    url = (
        f"{SUPABASE_URL}/rest/v1/previsoes"
        f"?id=eq.{previsao_id}"
    )
    headers = headers_utilizador()
    headers["Prefer"] = "return=minimal"
    try:
        return requests.delete(
            url,
            headers=headers,
            timeout=20,
        )
    except requests.RequestException:
        return None


# =========================================================
# API DE FUTEBOL
# =========================================================



BRASILEIRAO_RAPIDAPI_HOST = "brasileirao-serie-a.p.rapidapi.com"
BRASILEIRAO_RAPIDAPI_BASE = (
    f"https://{BRASILEIRAO_RAPIDAPI_HOST}"
)


def fonte_api_liga(nome_liga):
    if nome_liga == "Taça Intercontinental FIFA":
        return "fifa_recreativo"
    if nome_liga == "Brasileirão Série A":
        return "rapidapi_brasileirao"
    if nome_liga in API_NINJAS_COMPETICOES:
        return "api_ninjas_football"
    return "football_data"


def headers_brasileirao():
    return {
        "X-RapidAPI-Key": BRASILEIRAO_API_KEY,
        "X-RapidAPI-Host": BRASILEIRAO_RAPIDAPI_HOST,
    }


def erro_rapidapi(dados, status_code):
    if status_code != 200:
        return f"Erro Brasileirão API: {status_code}"

    if isinstance(dados, dict) and dados.get("error"):
        erro = dados.get("error") or {}
        return (
            erro.get("message")
            or erro.get("code")
            or "Erro na API do Brasileirão."
        )

    return None


@st.cache_data(ttl=300, show_spinner=False)
def buscar_jogos_brasileirao():
    if not BRASILEIRAO_API_KEY:
        return [], (
            "BRASILEIRAO_API_KEY não está configurada "
            "nos Secrets do Streamlit."
        )

    agora = datetime.now(TZ)
    data_inicio = agora.date()
    data_fim = (agora + timedelta(days=45)).date()

    url = f"{BRASILEIRAO_RAPIDAPI_BASE}/matches"
    params = {
        "season": str(agora.year),
        "from": data_inicio.isoformat(),
        "to": data_fim.isoformat(),
        "limit": 200,
    }

    try:
        r = requests.get(
            url,
            headers=headers_brasileirao(),
            params=params,
            timeout=20,
        )
    except requests.RequestException as erro:
        return [], f"Erro de ligação à API do Brasileirão: {erro}"

    try:
        dados = r.json()
    except Exception:
        return [], (
            "A API do Brasileirão devolveu uma resposta inválida."
        )

    erro = erro_rapidapi(dados, r.status_code)
    if erro:
        return [], erro

    jogos = []

    for item in dados.get("data", []):
        status = str(item.get("status", "")).lower()

        if status in {"finished", "cancelled"}:
            continue

        data_iso = item.get("kickoff")
        if not data_iso:
            continue

        try:
            data_pt = datetime.fromisoformat(
                data_iso.replace("Z", "+00:00")
            ).astimezone(TZ)
        except Exception:
            continue

        if data_pt <= agora:
            continue

        casa = (
            item.get("homeTeam", {}).get("name")
            or "Casa"
        )
        fora = (
            item.get("awayTeam", {}).get("name")
            or "Fora"
        )

        match_id = item.get("id")
        if match_id is None:
            continue

        jogos.append({
            "match_id": match_id,
            "jogo": f"{casa} vs {fora}",
            "casa": casa,
            "fora": fora,
            "liga": "Brasileirão Série A",
            "data": data_pt.strftime("%d/%m/%Y %H:%M"),
            "data_obj": data_pt,
            "fonte_api": "rapidapi_brasileirao",
        })

    jogos.sort(key=lambda x: x["data_obj"])

    for jogo in jogos:
        jogo.pop("data_obj", None)

    return jogos[:40], None


@st.cache_data(ttl=600, show_spinner=False)
def buscar_classificacao_brasileirao():
    if not BRASILEIRAO_API_KEY:
        return {}

    url = f"{BRASILEIRAO_RAPIDAPI_BASE}/standings"
    params = {
        "season": str(datetime.now(TZ).year),
    }

    try:
        r = requests.get(
            url,
            headers=headers_brasileirao(),
            params=params,
            timeout=20,
        )
    except requests.RequestException:
        return {}

    if r.status_code != 200:
        return {}

    try:
        dados = r.json()
    except Exception:
        return {}

    if dados.get("error"):
        return {}

    posicoes = {}

    for linha in dados.get("data", []):
        equipa = (
            linha.get("team", {}).get("name")
            or linha.get("teamName")
        )
        posicao = (
            linha.get("position")
            or linha.get("rank")
        )

        if equipa and posicao is not None:
            try:
                posicoes[equipa] = int(posicao)
            except Exception:
                pass

    return posicoes


@st.cache_data(ttl=600, show_spinner=False)
def buscar_perfil_golos_brasileirao():
    """
    Perfil recente para dificuldade de:
    - ambas marcam
    - total de golos
    - golos por equipa

    O endpoint de lista fornece o placar final.
    Se não houver informação de intervalo no item, a dificuldade
    de golos ao intervalo cai para a regra neutra.
    """
    if not BRASILEIRAO_API_KEY:
        return {}

    agora = datetime.now(TZ)
    data_fim = agora.date()
    data_inicio = (agora - timedelta(days=90)).date()

    url = f"{BRASILEIRAO_RAPIDAPI_BASE}/matches"
    params = {
        "season": str(agora.year),
        "from": data_inicio.isoformat(),
        "to": data_fim.isoformat(),
        "status": "finished",
        "limit": 200,
    }

    try:
        r = requests.get(
            url,
            headers=headers_brasileirao(),
            params=params,
            timeout=20,
        )
    except requests.RequestException:
        return {}

    if r.status_code != 200:
        return {}

    try:
        dados = r.json()
    except Exception:
        return {}

    if dados.get("error"):
        return {}

    perfis = defaultdict(list)
    partidas = dados.get("data", [])

    partidas.sort(
        key=lambda p: p.get("kickoff", ""),
        reverse=True,
    )

    for item in partidas:
        casa = (
            item.get("homeTeam", {}).get("name")
        )
        fora = (
            item.get("awayTeam", {}).get("name")
        )

        if not casa or not fora:
            continue

        score = item.get("score", {}) or {}
        gc = score.get("home")
        gf = score.get("away")

        if gc is None or gf is None:
            continue

        try:
            gc = int(gc)
            gf = int(gf)
        except Exception:
            continue

        # Algumas respostas podem trazer halftime/halfTime.
        half = (
            item.get("halfTime")
            or item.get("halftime")
            or score.get("halfTime")
            or score.get("halftime")
            or {}
        )

        hc = (
            half.get("home")
            if isinstance(half, dict)
            else None
        )
        hf = (
            half.get("away")
            if isinstance(half, dict)
            else None
        )

        total = gc + gf
        ambas = gc >= 1 and gf >= 1

        total_intervalo = None
        if hc is not None and hf is not None:
            try:
                total_intervalo = int(hc) + int(hf)
            except Exception:
                total_intervalo = None

        partes = golos_por_parte({
            "score": {"regularTime": {"home": gc, "away": gf},
                      "halfTime": {"home": hc, "away": hf}}
        })
        registo_casa = {
            "marcados_intervalo": partes[0] if partes is not None else None,
            "marcados_segunda": partes[2] if partes is not None else None,
            "marcados": gc,
            "diferenca": gc - gf,
            "total": total,
            "intervalo_total": total_intervalo,
            "segunda_total": (
                total - total_intervalo if total_intervalo is not None else None
            ),
            "ambas": ambas,
        }

        registo_fora = {
            "marcados_intervalo": partes[1] if partes is not None else None,
            "marcados_segunda": partes[3] if partes is not None else None,
            "marcados": gf,
            "diferenca": gf - gc,
            "total": total,
            "intervalo_total": total_intervalo,
            "segunda_total": (
                total - total_intervalo if total_intervalo is not None else None
            ),
            "ambas": ambas,
        }

        if len(perfis[casa]) < 8:
            perfis[casa].append(registo_casa)

        if len(perfis[fora]) < 8:
            perfis[fora].append(registo_fora)

    return dict(perfis)


def _resultado_brasileirao_normalizado(item):
    """
    Converte a resposta da RapidAPI para a estrutura usada
    pelo avaliador já existente da app.
    """
    if not item:
        return None

    status = str(item.get("status", "")).lower()

    score = item.get("score", {}) or {}
    gc = score.get("home")
    gf = score.get("away")

    half_home = None
    half_away = None
    intervalo_estimado = False

    half = (
        item.get("halfTime")
        or item.get("halftime")
        or score.get("halfTime")
        or score.get("halftime")
        or {}
    )

    if isinstance(half, dict):
        half_home = half.get("home")
        half_away = half.get("away")

    # Se o detalhe não trouxer placar do intervalo, tentamos
    # reconstruí-lo pelos eventos de golo até aos 45 minutos.
    if half_home is None or half_away is None:
        home_id = item.get("homeTeam", {}).get("id")
        away_id = item.get("awayTeam", {}).get("id")

        if home_id is not None and away_id is not None:
            h = 0
            a = 0
            encontrou_eventos_golo = False

            for evento in item.get("events", []) or []:
                if str(evento.get("type", "")).lower() != "goal":
                    continue

                minuto = evento.get("minute")
                try:
                    minuto = int(minuto)
                except Exception:
                    continue

                if minuto > 45:
                    continue

                encontrou_eventos_golo = True
                team_id = evento.get("teamId")

                if team_id == home_id:
                    h += 1
                elif team_id == away_id:
                    a += 1

            if encontrou_eventos_golo:
                half_home = h
                half_away = a
                intervalo_estimado = True

    return {
        "id": item.get("id"),
        "_intervalo_estimado": intervalo_estimado,
        "status": (
            "FINISHED"
            if status == "finished"
            else status.upper()
        ),
        "score": {
            "regularTime": {
                "home": gc,
                "away": gf,
            },
            "fullTime": {
                "home": gc,
                "away": gf,
            },
            "halfTime": {
                "home": half_home,
                "away": half_away,
            },
        },
    }


def buscar_resultados_brasileirao(match_ids):
    resultados = {}

    if not match_ids or not BRASILEIRAO_API_KEY:
        return resultados

    for match_id in match_ids:
        url = (
            f"{BRASILEIRAO_RAPIDAPI_BASE}"
            f"/matches/{match_id}"
        )

        try:
            r = requests.get(
                url,
                headers=headers_brasileirao(),
                timeout=20,
            )
        except requests.RequestException:
            continue

        if r.status_code != 200:
            continue

        try:
            dados = r.json()
        except Exception:
            continue

        if dados.get("error"):
            continue

        item = dados.get("data")
        normalizado = _resultado_brasileirao_normalizado(
            item
        )

        if normalizado and normalizado.get("id") is not None:
            resultados[
                normalizado["id"]
            ] = normalizado

    return resultados


# API Ninjas: jogos e resultados da Liga Europa / Conference League.
# Identificadores textuais da API são guardados em evento_id.
# match_id usa um identificador numérico estável por compatibilidade com Supabase.
API_NINJAS_COMPETICOES = {
    "Liga Europa": "uel",
    "Conference League": "uecl",
    "Liga das Nações (UEFA)": "nationsleague",
    "Mundial de Clubes FIFA": "clubworldcup",
}
API_NINJAS_URL = "https://api.api-ninjas.com/v1/soccermatches"


def _match_id_ninjas(game_id):
    # Identificador determinístico positivo de 63 bits (PostgreSQL BIGINT).
    digest = hashlib.sha256(str(game_id).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)


def _pedido_ninjas(params):
    if not API_NINJAS_KEY:
        return None, "Falta API_NINJAS_KEY nos Secrets do Streamlit."
    try:
        resposta = requests.get(
            API_NINJAS_URL,
            headers={"X-Api-Key": API_NINJAS_KEY},
            params=params,
            timeout=15,
        )
    except requests.RequestException:
        return None, "Não foi possível contactar a API Ninjas."

    if resposta.status_code != 200:
        detalhe = ""
        try:
            dados_erro = resposta.json()
            detalhe = str(
                dados_erro.get("error") or dados_erro.get("message") or ""
            ) if isinstance(dados_erro, dict) else ""
        except ValueError:
            pass
        return None, (
            f"API Ninjas: erro HTTP {resposta.status_code}"
            + (f" — {detalhe[:200]}" if detalhe else "")
        )

    try:
        dados = resposta.json()
    except ValueError:
        return None, "A API Ninjas devolveu dados inválidos."
    if not isinstance(dados, list):
        return None, "Formato de resposta inesperado da API Ninjas."
    return dados, None


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_jogos_ninjas(nome_liga):
    agora = datetime.now(TZ)
    limite = agora + timedelta(days=45)
    epoca = agora.year if agora.month >= 7 else agora.year - 1
    liga = API_NINJAS_COMPETICOES[nome_liga]
    jogos = []
    ids_vistos = set()

    # A API devolve até 50 encontros por página, ordenados pela data.
    # Consultamos só páginas necessárias para cobrir os 45 dias.
    for offset in range(0, 400, 50):
        itens, erro = _pedido_ninjas({
            "league": liga,
            "season": epoca,
            "status": "scheduled",
            "offset": offset,
        })
        if erro:
            return (jogos, None) if jogos else ([], erro)
        ultrapassou_limite = False
        for item in itens:
            if not isinstance(item, dict):
                continue
            game_id = str(item.get("game_id") or "")
            equipa_casa = item.get("home_team") or {}
            equipa_fora = item.get("away_team") or {}
            casa = equipa_casa.get("name") if isinstance(equipa_casa, dict) else ""
            fora = equipa_fora.get("name") if isinstance(equipa_fora, dict) else ""
            if not game_id or not casa or not fora or game_id in ids_vistos:
                continue
            if item.get("status") != "scheduled":
                continue
            horario = item.get("start_time")
            if not horario:
                continue
            try:
                inicio = datetime.fromisoformat(
                    str(horario).replace("Z", "+00:00")
                ).astimezone(TZ)
            except (ValueError, TypeError):
                continue
            if inicio > limite:
                ultrapassou_limite = True
                continue
            if inicio <= agora:
                continue
            ids_vistos.add(game_id)
            jogos.append({
                "match_id": _match_id_ninjas(game_id),
                "evento_id": game_id,
                "fonte_api": "api_ninjas_football",
                "jogo": f"{casa} vs {fora}",
                "casa": casa,
                "fora": fora,
                "liga": nome_liga,
                "data": inicio.strftime("%d/%m/%Y %H:%M"),
                "data_obj": inicio,
            })
        if len(itens) < 50 or ultrapassou_limite:
            break

    jogos.sort(key=lambda x: x["data_obj"])
    for jogo in jogos:
        jogo.pop("data_obj", None)
    return jogos[:80], None


@st.cache_data(ttl=1800, show_spinner=False)
def buscar_resultado_ninjas(game_id):
    itens, erro = _pedido_ninjas({"game_id": str(game_id)})
    if erro or not itens:
        return None
    item = next(
        (i for i in itens if str(i.get("game_id")) == str(game_id)),
        None,
    )
    if not item or item.get("status") != "final":
        return None

    periodo = item.get("period_scores") or {}
    casa_periodos = periodo.get("home") if isinstance(periodo, dict) else None
    fora_periodos = periodo.get("away") if isinstance(periodo, dict) else None
    hc = casa_periodos[0] if isinstance(casa_periodos, list) and casa_periodos else None
    hf = fora_periodos[0] if isinstance(fora_periodos, list) and fora_periodos else None

    # Em jogos com prolongamento/penáltis só contam os primeiros 90 minutos.
    if (item.get("decided_in") in ("extra_time", "penalties")):
        if not (
            isinstance(casa_periodos, list) and len(casa_periodos) >= 2
            and isinstance(fora_periodos, list) and len(fora_periodos) >= 2
        ):
            return None
        gc = sum(casa_periodos[:2])
        gf = sum(fora_periodos[:2])
    else:
        gc = item.get("home_score")
        gf = item.get("away_score")

    if not isinstance(gc, (int, float)) or not isinstance(gf, (int, float)):
        return None
    gc, gf = int(gc), int(gf)
    return {
        "status": "FINISHED",
        "score": {
            "regularTime": {"home": gc, "away": gf},
            "fullTime": {"home": gc, "away": gf},
            "halfTime": {"home": hc, "away": hf},
        },
    }


# API-Football / API-Sports: mantida para compatibilidade com registos antigos.
API_SPORTS_COMPETICOES = {
    "Liga Europa": 3,
    "Conference League": 848,
}
API_SPORTS_URL = "https://v3.football.api-sports.io"


def _pedido_api_sports(endpoint, params):
    if not API_FOOTBALL_KEY:
        return None, "Falta API_FOOTBALL_KEY nos Secrets do Streamlit."

    try:
        r = requests.get(
            f"{API_SPORTS_URL}/{endpoint}",
            headers={"x-apisports-key": API_FOOTBALL_KEY},
            params=params,
            timeout=15,
        )
    except requests.RequestException:
        return None, "Não foi possível ligar à API-Football."

    if r.status_code != 200:
        return None, f"API-Football: erro HTTP {r.status_code}."

    try:
        dados = r.json()
    except ValueError:
        return None, "A API-Football devolveu uma resposta inválida."

    erros = dados.get("errors")
    if erros:
        if isinstance(erros, dict):
            detalhe = "; ".join(str(v) for v in erros.values())
        else:
            detalhe = str(erros)
        return None, "API-Football: " + detalhe[:350]

    return dados, None


@st.cache_data(ttl=3600, show_spinner=False)
def identificar_intercontinental_api_sports(epoca):
    dados, erro = _pedido_api_sports("leagues", {"search": "Intercontinental"})
    if erro:
        return None, erro
    candidatos = []
    for item in dados.get("response", []):
        liga = item.get("league") or {}
        if str(liga.get("name", "")).strip().casefold() != "fifa intercontinental cup":
            continue
        if not any(s.get("year") == epoca for s in item.get("seasons", [])):
            continue
        identificador = liga.get("id")
        if isinstance(identificador, int) and identificador > 0:
            candidatos.append(identificador)
    ids = set(candidatos)
    if len(ids) != 1:
        return None, f"API-Football: não foi possível identificar inequivocamente a Taça Intercontinental FIFA na época {epoca}."
    return ids.pop(), None


@st.cache_data(ttl=1800, show_spinner=False)
def buscar_jogos_api_sports(nome_liga):
    agora = datetime.now(TZ)
    ate = agora + timedelta(days=45)
    if nome_liga == "Taça Intercontinental FIFA":
        epoca = agora.year
        liga_id, erro = identificar_intercontinental_api_sports(epoca)
        if erro:
            return [], erro
    else:
        liga_id = API_SPORTS_COMPETICOES[nome_liga]
        # Ano de arranque da época europeia (julho-junho).
        epoca = agora.year if agora.month >= 7 else agora.year - 1
    dados, erro = _pedido_api_sports(
        "fixtures",
        {"league": liga_id, "season": epoca,
         "from": agora.date().isoformat(), "to": ate.date().isoformat()},
    )
    if erro:
        return [], erro

    jogos = []
    for item in dados.get("response", []):
        fixture = item.get("fixture") or {}
        equipas = item.get("teams") or {}
        casa = (equipas.get("home") or {}).get("name")
        fora = (equipas.get("away") or {}).get("name")
        if not casa or not fora or "TBD" in {casa, fora}:
            continue
        if (fixture.get("status") or {}).get("short") not in {"NS", "TBD"}:
            continue
        try:
            inicio = datetime.fromisoformat(
                fixture["date"].replace("Z", "+00:00")
            ).astimezone(TZ)
            match_id = int(fixture["id"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if inicio <= agora:
            continue
        jogos.append({
            "match_id": match_id,
            "jogo": f"{casa} vs {fora}",
            "casa": casa,
            "fora": fora,
            "liga": nome_liga,
            "data": inicio.strftime("%d/%m/%Y %H:%M"),
            "data_obj": inicio,
            "fonte_api": "api_sports_football",
        })

    jogos.sort(key=lambda j: j["data_obj"])
    for jogo in jogos:
        jogo.pop("data_obj", None)
    return jogos[:40], None


@st.cache_data(ttl=1200, show_spinner=False)
def buscar_detalhe_jogo_football_data(match_id):
    """Detalhes finais para remates/cantos; podem não existir no plano."""
    if not match_id or not FOOTBALL_API_KEY:
        return None
    try:
        r = requests.get(
            f"https://api.football-data.org/v4/matches/{match_id}",
            headers={"X-Auth-Token": FOOTBALL_API_KEY},
            timeout=18,
        )
        if r.status_code != 200:
            st.session_state.setdefault("erros_verificacao", []).append(
                f"Estatísticas do jogo {match_id}: HTTP {r.status_code}."
            )
            return None
        dados = r.json()
        return dados if dados.get("status") == "FINISHED" else None
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return None


@st.cache_data(ttl=1800, show_spinner=False)
def buscar_resultados_api_sports(match_ids):
    # Um pedido para um grupo de jogos, em vez de um pedido por previsão.
    resultados = {}
    for k in range(0, len(match_ids), 20):
        bloco = match_ids[k:k + 20]
        dados, erro = _pedido_api_sports(
            "fixtures", {"ids": "-".join(str(x) for x in bloco)}
        )
        if erro:
            continue
        for item in dados.get("response", []):
            fixture = item.get("fixture") or {}
            if (fixture.get("status") or {}).get("short") not in {"FT", "AET", "PEN"}:
                continue
            score = item.get("score") or {}
            full = score.get("fulltime") or {}
            half = score.get("halftime") or {}
            # fulltime na API-Sports corresponde aos 90 minutos.
            # Sem este campo não avaliamos resultados que foram a prolongamento.
            gc, gf = full.get("home"), full.get("away")
            if gc is None or gf is None:
                continue
            try:
                fixture_id = int(fixture["id"])
            except (KeyError, ValueError, TypeError):
                continue
            resultados[fixture_id] = {
                "id": fixture_id,
                "status": "FINISHED",
                "score": {
                    "regularTime": {"home": gc, "away": gf},
                    "fullTime": {"home": gc, "away": gf},
                    "halfTime": {
                        "home": half.get("home"), "away": half.get("away")
                    },
                },
            }
    return resultados


@st.cache_data(ttl=900, show_spinner=False)
def buscar_jogos_intercontinental():
    agora = datetime.now(TZ)
    eventos, erro = consultar_espn(
        requests,
        agora.date() - timedelta(days=1),
        (agora + timedelta(days=45)).date(),
    )
    if erro:
        return [], erro
    jogos = []
    for evento in eventos:
        jogo = analisar_evento(evento)
        if not jogo:
            continue
        data_utc = jogo.pop("data_utc")
        jogo.pop("evento", None)
        data = data_utc.astimezone(TZ)
        if data <= agora or data > agora + timedelta(days=45):
            continue
        jogo["data"] = data.strftime("%d/%m/%Y %H:%M")
        jogos.append(jogo)
    jogos.sort(key=lambda linha: datetime.strptime(linha["data"], "%d/%m/%Y %H:%M"))
    return jogos[:40], None


@st.cache_data(ttl=1200, show_spinner=False)
def buscar_resultado_intercontinental(match_id, data_texto):
    try:
        data = datetime.strptime(data_texto, "%d/%m/%Y %H:%M").date()
    except (ValueError, TypeError):
        return None
    eventos, erro = consultar_espn(
        requests,
        data - timedelta(days=1),
        data + timedelta(days=1),
    )
    if erro:
        st.session_state.setdefault("erros_verificacao", []).append(erro)
        return None
    for evento in eventos:
        if str(evento.get("id")) != str(match_id):
            continue
        return resultado_final(evento)
    return None


@st.cache_data(ttl=300, show_spinner=False)
def buscar_jogos(nome_liga):
    if nome_liga == "Taça Intercontinental FIFA":
        # Calendário de reserva: só encontros com ambos os clubes identificados.
        # Mantém o identificador já utilizado nos palpites guardados.
        confirmados = [
            {"match_id": 20261212001, "evento_id": "20261212001",
             "data": "12/12/2026 17:00", "casa": "Palmeiras",
             "fora": "Mamelodi Sundowns", "jogo": "Palmeiras vs Mamelodi Sundowns",
             "liga": nome_liga, "fonte_api": "fifa_recreativo"},
        ]
        return [j for j in confirmados if not jogo_comecou(j)], None
    if nome_liga in API_NINJAS_COMPETICOES:
        return buscar_jogos_ninjas(nome_liga)
    if nome_liga in API_SPORTS_COMPETICOES:
        return buscar_jogos_api_sports(nome_liga)
    if nome_liga == "Brasileirão Série A":
        return buscar_jogos_brasileirao()

    codigo = LIGAS[nome_liga]

    agora = datetime.now(TZ)
    data_inicio = agora.date()
    data_fim = (agora + timedelta(days=45)).date()

    url = (
        "https://api.football-data.org/v4/"
        f"competitions/{codigo}/matches"
        f"?dateFrom={data_inicio.isoformat()}"
        f"&dateTo={data_fim.isoformat()}"
    )

    headers = {"X-Auth-Token": FOOTBALL_API_KEY}

    try:
        r = requests.get(
            url,
            headers=headers,
            timeout=20,
        )
    except requests.RequestException as erro:
        return [], f"Erro de ligação: {erro}"

    if r.status_code != 200:
        detalhe = ""
        try:
            detalhe = r.json().get("message", "")
        except Exception:
            pass

        mensagem = f"Erro da API: {r.status_code}"
        if detalhe:
            mensagem += f" — {detalhe}"
        return [], mensagem

    jogos = []

    estados_ignorados = {
        "FINISHED",
        "CANCELLED",
        "AWARDED",
    }

    for partida in r.json().get("matches", []):
        if partida.get("status") in estados_ignorados:
            continue

        utc_date = partida.get("utcDate")
        if not utc_date:
            continue

        try:
            data_utc = datetime.strptime(
                utc_date,
                "%Y-%m-%dT%H:%M:%SZ",
            ).replace(tzinfo=ZoneInfo("UTC"))
        except ValueError:
            continue

        data_pt = data_utc.astimezone(TZ)

        if data_pt <= agora:
            continue

        casa = (
            partida.get("homeTeam", {}).get("name")
            or "Casa"
        )

        fora = (
            partida.get("awayTeam", {}).get("name")
            or "Fora"
        )

        jogos.append({
            "match_id": partida["id"],
            "jogo": f"{casa} vs {fora}",
            "casa": casa,
            "fora": fora,
            "liga": nome_liga,
            "data": data_pt.strftime(
                "%d/%m/%Y %H:%M"
            ),
            "data_obj": data_pt,
            "fonte_api": "football_data",
        })

    jogos.sort(key=lambda x: x["data_obj"])

    for jogo in jogos:
        jogo.pop("data_obj", None)

    return jogos[:40], None


@st.cache_data(ttl=300, show_spinner=False)
@st.cache_data(ttl=600, show_spinner=False)
def buscar_classificacao(nome_liga):
    if nome_liga == "Taça Intercontinental FIFA":
        return {}
    if nome_liga in API_NINJAS_COMPETICOES or nome_liga in API_SPORTS_COMPETICOES:
        return {}
    if nome_liga == "Brasileirão Série A":
        return buscar_classificacao_brasileirao()

    codigo = LIGAS[nome_liga]
    url = (
        "https://api.football-data.org/v4/"
        f"competitions/{codigo}/standings"
    )
    headers = {"X-Auth-Token": FOOTBALL_API_KEY}

    try:
        r = requests.get(url, headers=headers, timeout=20)
    except requests.RequestException:
        return {}

    if r.status_code != 200:
        return {}

    posicoes = {}
    for bloco in r.json().get("standings", []):
        if bloco.get("type") not in ["TOTAL", None]:
            continue

        for linha in bloco.get("table", []):
            equipa = linha.get("team", {}).get("name")
            posicao = linha.get("position")

            if equipa and posicao:
                posicoes[equipa] = int(posicao)

        if posicoes:
            break

    return posicoes


@st.cache_data(ttl=600, show_spinner=False)
def buscar_perfil_golos_liga(nome_liga):
    if nome_liga == "Taça Intercontinental FIFA":
        return {}
    if nome_liga in API_NINJAS_COMPETICOES or nome_liga in API_SPORTS_COMPETICOES:
        return {}
    if nome_liga == "Brasileirão Série A":
        return buscar_perfil_golos_brasileirao()

    # Usa jogos finalizados recentes da competição para criar
    # internamente um perfil simples de golos por equipa.
    # Estes comentários não aparecem na interface.
    codigo = LIGAS[nome_liga]

    agora = datetime.now(TZ)
    data_fim = agora.date()
    data_inicio = (agora - timedelta(days=90)).date()

    url = (
        "https://api.football-data.org/v4/"
        f"competitions/{codigo}/matches"
        f"?dateFrom={data_inicio.isoformat()}"
        f"&dateTo={data_fim.isoformat()}"
        "&status=FINISHED"
    )

    headers = {"X-Auth-Token": FOOTBALL_API_KEY}

    try:
        r = requests.get(
            url,
            headers=headers,
            timeout=20,
        )
    except requests.RequestException:
        return {}

    if r.status_code != 200:
        return {}

    perfis = defaultdict(list)

    partidas = r.json().get("matches", [])

    # Mais recentes primeiro.
    partidas.sort(
        key=lambda p: p.get("utcDate", ""),
        reverse=True,
    )

    for partida in partidas:
        casa = (
            partida.get("homeTeam", {}).get("name")
        )
        fora = (
            partida.get("awayTeam", {}).get("name")
        )

        if not casa or not fora:
            continue

        score = partida.get("score", {}) or {}

        regular = score.get("regularTime", {}) or {}
        gc = regular.get("home")
        gf = regular.get("away")
        if gc is None or gf is None:
            if score.get("duration") not in (None, "", "REGULAR"):
                continue
            full = score.get("fullTime", {}) or {}
            gc = full.get("home")
            gf = full.get("away")

        if gc is None or gf is None:
            continue

        half = score.get("halfTime", {}) or {}
        hc = half.get("home")
        hf = half.get("away")

        total = gc + gf
        ambas = gc >= 1 and gf >= 1

        total_intervalo = None
        if hc is not None and hf is not None:
            total_intervalo = hc + hf

        partes = golos_por_parte({
            "score": {"regularTime": {"home": gc, "away": gf},
                      "halfTime": {"home": hc, "away": hf}}
        })
        registo_casa = {
            "marcados_intervalo": partes[0] if partes is not None else None,
            "marcados_segunda": partes[2] if partes is not None else None,
            "marcados": gc,
            "diferenca": gc - gf,
            "total": total,
            "intervalo_total": total_intervalo,
            "segunda_total": (
                total - total_intervalo if total_intervalo is not None else None
            ),
            "ambas": ambas,
        }

        registo_fora = {
            "marcados_intervalo": partes[1] if partes is not None else None,
            "marcados_segunda": partes[3] if partes is not None else None,
            "marcados": gf,
            "diferenca": gf - gc,
            "total": total,
            "intervalo_total": total_intervalo,
            "segunda_total": (
                total - total_intervalo if total_intervalo is not None else None
            ),
            "ambas": ambas,
        }

        if len(perfis[casa]) < 8:
            perfis[casa].append(registo_casa)

        if len(perfis[fora]) < 8:
            perfis[fora].append(registo_fora)

    return dict(perfis)


def dificuldade_por_probabilidade(probabilidade):
    """Onze níveis de dificuldade a partir da frequência estimada."""
    if probabilidade is None:
        return "Média", 1.5
    if probabilidade >= 0.93:
        return "Extremamente fácil", 0.75
    if probabilidade >= 0.85:
        return "Muito fácil", 0.9
    if probabilidade >= 0.78:
        return "Bastante fácil", 1.0
    if probabilidade >= 0.70:
        return "Fácil", 1.15
    if probabilidade >= 0.62:
        return "Ligeiramente fácil", 1.3
    if probabilidade >= 0.52:
        return "Média", 1.5
    if probabilidade >= 0.43:
        return "Ligeiramente difícil", 1.7
    if probabilidade >= 0.35:
        return "Difícil", 2.0
    if probabilidade >= 0.27:
        return "Bastante difícil", 2.25
    if probabilidade >= 0.17:
        return "Muito difícil", 2.5
    return "Extremamente difícil", 3.0

def frequencia_evento(lista, funcao):
    valores = []

    for item in lista:
        try:
            resultado = funcao(item)
        except Exception:
            resultado = None

        if resultado is not None:
            valores.append(1 if resultado else 0)

    if not valores:
        return None

    return sum(valores) / len(valores)


def media_probabilidades(*valores):
    validos = [
        valor
        for valor in valores
        if valor is not None
    ]

    if not validos:
        return None

    return sum(validos) / len(validos)


def dificuldade_por_delta_ranking(delta, dupla=False):
    """Distingue diferenças na classificação sem alterar previsões antigas."""
    # Dupla possibilidade é avaliada com margens ligeiramente diferentes.
    margens = (
        (-16, -12, -9, -6, -3, 2, 4, 7, 10, 14)
        if dupla else
        (-16, -12, -9, -6, -3, 1, 3, 6, 9, 13)
    )
    niveis = [
        ("Extremamente fácil", 0.75),
        ("Muito fácil", 0.9),
        ("Bastante fácil", 1.0),
        ("Fácil", 1.15),
        ("Ligeiramente fácil", 1.3),
        ("Média", 1.5),
        ("Ligeiramente difícil", 1.7),
        ("Difícil", 2.0),
        ("Bastante difícil", 2.25),
        ("Muito difícil", 2.5),
        ("Extremamente difícil", 3.0),
    ]
    for limite, nivel in zip(margens, niveis):
        if delta <= limite:
            return nivel
    return niveis[-1]


def ajustar_dificuldade_dupla(dificuldade, multiplicador):
    """Dupla possibilidade: acerta com dois resultados, por isso pontua menos.

    Dois escalões mais fáceis que a previsão simples comparável.
    Nos escalões mínimos usa um multiplicador próprio para garantir
    sempre uma diferença entre escolha simples e dupla.
    """
    niveis = [
        ("Extremamente fácil", 0.75),
        ("Muito fácil", 0.9),
        ("Bastante fácil", 1.0),
        ("Fácil", 1.15),
        ("Ligeiramente fácil", 1.3),
        ("Média", 1.5),
        ("Ligeiramente difícil", 1.7),
        ("Difícil", 2.0),
        ("Bastante difícil", 2.25),
        ("Muito difícil", 2.5),
        ("Extremamente difícil", 3.0),
    ]
    idx = next(
        (i for i, (nome, _) in enumerate(niveis) if nome == dificuldade),
        5,
    )
    if idx == 0:
        return "Extremamente fácil", 0.55
    if idx == 1:
        return "Extremamente fácil", 0.65
    return niveis[max(0, idx - 2)]


# Escala detalhada de pontos do jogo (não são probabilidades oficiais).
ESCALA_DIFICULDADE_GOL = [
    ("Extremamente fácil", 0.75),
    ("Muito fácil", 0.90),
    ("Bastante fácil", 1.00),
    ("Fácil", 1.15),
    ("Ligeiramente fácil", 1.30),
    ("Média", 1.50),
    ("Ligeiramente difícil", 1.70),
    ("Difícil", 2.00),
    ("Bastante difícil", 2.25),
    ("Muito difícil", 2.50),
    ("Extremamente difícil", 3.00),
]

# Valores iniciais heurísticos; os últimos jogos disponíveis refinam-nos.
# Não são taxas oficiais nem garantias de ocorrência.
REFERENCIAS_GOL = {
    "golos_tempo_regulamentar": {
        "0": 0.07, "1+": 0.93, "2+": 0.75,
        "3+": 0.50, "4+": 0.29, "5+": 0.15,
        "1-": 0.25, "2-": 0.50, "3-": 0.71,
        "4-": 0.85, "5-": 0.93,
    },
    "golos_intervalo": {
        "0": 0.36, "1+": 0.64, "2+": 0.29, "3+": 0.10,
        "1-": 0.71, "2-": 0.90, "3-": 0.97,
    },
    "golos_segunda_parte": {
        "0": 0.27, "1+": 0.73, "2+": 0.36, "3+": 0.13,
        "1-": 0.64, "2-": 0.87, "3-": 0.96,
    },
    "golos_equipa_intervalo": {
        "0": 0.55, "1+": 0.45, "2+": 0.13, "3+": 0.03,
        "1-": 0.87, "2-": 0.97, "3-": 0.99,
    },
    "golos_equipa_segunda": {
        "0": 0.47, "1+": 0.53, "2+": 0.18, "3+": 0.05,
        "1-": 0.82, "2-": 0.95, "3-": 0.98,
    },
    "golos_equipa": {
        "0": 0.29, "1+": 0.71, "2+": 0.38,
        "3+": 0.16, "4+": 0.06,
        "1-": 0.62, "2-": 0.84, "3-": 0.94, "4-": 0.98,
    },
}


def dificuldade_previsao_golos(tipo, valor, jogos_casa, jogos_fora):
    """Atribui dificuldade própria a cada limiar de golos.

    A estimativa combina uma referência neutra com resultados disponíveis.
    Ao mapear as opções para os onze níveis, evita rótulos e pontuações
    repetidos dentro da mesma categoria (0, 1+, 2+, 3+...).
    """
    chave = (
        "golos_equipa" if tipo in (
            "golos_equipa_casa", "golos_equipa_fora"
        ) else tipo
    )
    if tipo in TIPOS_GOLOS_PARTES:
        chave = "golos_equipa_intervalo" if TIPOS_GOLOS_PARTES[tipo][1] == 1 else "golos_equipa_segunda"
    referencias = REFERENCIAS_GOL.get(chave)
    if not referencias or valor not in referencias:
        return "Média", 1.50

    campo = (
        "total" if tipo == "golos_tempo_regulamentar"
        else "intervalo_total" if tipo == "golos_intervalo"
        else "segunda_total" if tipo == "golos_segunda_parte"
        else "marcados"
    )
    if tipo in TIPOS_GOLOS_PARTES:
        campo = "marcados_intervalo" if TIPOS_GOLOS_PARTES[tipo][1] == 1 else "marcados_segunda"
    if EQUIPAS_GOLOS.get(tipo) == "home":
        jogos = jogos_casa
    elif EQUIPAS_GOLOS.get(tipo) == "away":
        jogos = jogos_fora
    else:
        jogos = list(jogos_casa) + list(jogos_fora)

    amostra = []
    for item in jogos:
        numero = item.get(campo) if isinstance(item, dict) else None
        if isinstance(numero, (int, float)) and numero >= 0:
            amostra.append(numero)

    estimativas = {}
    peso_referencia = 8
    for escolha, referencia in referencias.items():
        limite = valor_minimo_golos(escolha)
        acertos = sum(
            verificar_meta_golos(numero, escolha)
            for numero in amostra
        )
        estimativas[escolha] = (
            referencia * peso_referencia + acertos
        ) / (peso_referencia + len(amostra))

    # A dificuldade é estimada por escolha, sem forçar escalões artificiais.
    # Permite misturar "mais" e "menos" sem ultrapassar os onze níveis.
    return dificuldade_por_probabilidade(estimativas[valor])


def dificuldade_previsao(
    tipo,
    valor,
    jogo,
    posicoes,
    perfis_golos=None,
):
    casa = jogo.get("casa")
    fora = jogo.get("fora")

    # =====================================================
    # RESULTADO / DUPLA POSSIBILIDADE
    # =====================================================

    if tipo in [
        "resultado",
        "dupla_possibilidade",
    ]:
        pc = posicoes.get(casa)
        pf = posicoes.get(fora)

        if tipo == "resultado" and valor == "Empate":
            return "Difícil", 2.0

        if (
            tipo == "dupla_possibilidade"
            and valor == "CasaFora"
        ):
            return ajustar_dificuldade_dupla("Média", 1.5)

        if not pc or not pf:
            if tipo == "dupla_possibilidade":
                return ajustar_dificuldade_dupla("Média", 1.5)
            return "Média", 1.5

        if tipo == "resultado":
            if valor == "Casa":
                delta = pc - pf
            else:
                delta = pf - pc
            return dificuldade_por_delta_ranking(delta)

        if valor == "CasaEmpate":
            delta = pc - pf
        else:
            delta = pf - pc
        dificuldade, multiplicador = dificuldade_por_delta_ranking(delta)
        return ajustar_dificuldade_dupla(dificuldade, multiplicador)

    # =====================================================
    # MERCADOS DE GOLOS
    # =====================================================
    perfis_golos = perfis_golos or {}
    jogos_casa = perfis_golos.get(casa, [])
    jogos_fora = perfis_golos.get(fora, [])

    if tipo in TIPOS_HANDICAP:
        return dificuldade_por_probabilidade(probabilidade_handicap(tipo, valor, jogos_casa, jogos_fora))

    if tipo == "ambas_marcam":
        freq_casa = frequencia_evento(
            jogos_casa, lambda x: x.get("ambas")
        )
        freq_fora = frequencia_evento(
            jogos_fora, lambda x: x.get("ambas")
        )
        prob_sim = media_probabilidades(freq_casa, freq_fora)
        if prob_sim is None:
            return "Média", 1.5
        prob = prob_sim if valor == "Sim" else 1 - prob_sim
        return dificuldade_por_probabilidade(prob)

    if tipo in (
        "golos_tempo_regulamentar",
        "golos_intervalo",
        "golos_segunda_parte",
        "golos_equipa_casa",
        "golos_equipa_fora",
        *TIPOS_GOLOS_PARTES,
    ):
        return dificuldade_previsao_golos(
            tipo, valor, jogos_casa, jogos_fora
        )

    if tipo in TIPOS_ESTATISTICA:
        import math
        medias = {"shots": 24, "shots_on_goal": 8, "corner_kicks": 9}
        media = medias[TIPOS_ESTATISTICA[tipo][0]]
        if tipo in EQUIPAS_ESTATISTICA:
            media /= 2  # Referência genérica, não uma média real do clube.
        try:
            alvo = int(str(valor)[:-1])
            sinal = str(valor)[-1]
        except (ValueError, TypeError):
            return "Média", 1.5
        if sinal not in ("+", "-"):
            return "Média", 1.5
        # Aproximação pedagógica para pontuação entre amigos.
        if sinal == "+":
            z = (alvo - 0.5 - media) / math.sqrt(media)
            prob = 0.5 * math.erfc(z / math.sqrt(2))
        else:
            z = (alvo + 0.5 - media) / math.sqrt(media)
            prob = 0.5 * math.erfc(-z / math.sqrt(2))
        return dificuldade_por_probabilidade(max(0, min(1, prob)))

    return "Média", 1.5


# =========================================================
# TÉNIS — UMA ÚNICA FONTE (RAPIDAPI TENNIS API)
# =========================================================

TENNIS_SCHEDULE_HOST = "tennis-api-atp-wta-itf.p.rapidapi.com"
TENNIS_RAPID_BASE = f"https://{TENNIS_SCHEDULE_HOST}/tennis/v2"


def opcoes_tenis(tipo, jogo):
    """Opções das previsões de ténis — pontos virtuais entre amigos."""
    if tipo == "tenis_vencedor":
        return {
            jogo["casa"] + " vence": "Jogador1",
            jogo["fora"] + " vence": "Jogador2",
        }
    if tipo == "tenis_total_sets":
        liga = str(jogo.get("liga", "")).casefold()
        grandes = ("australian open", "roland garros", "french open",
                   "wimbledon", "us open", "usopen")
        melhor_de_cinco = (
            jogo.get("circuito") == "ATP"
            and any(nome in liga for nome in grandes)
        )
        valores = (3, 4, 5) if melhor_de_cinco else (2, 3)
        return {f"Exatamente {numero} sets": str(numero) for numero in valores}
    if tipo == "tenis_jogador_set":
        return {
            jogo["casa"] + " ganha 1 ou mais sets": "Jogador1",
            jogo["fora"] + " ganha 1 ou mais sets": "Jogador2",
        }
    if tipo == "tenis_ambos_sets":
        return {"Sim": "Sim", "Não": "Não"}
    if tipo == "tenis_total_jogos":
        liga = str(jogo.get("liga", "")).casefold()
        grandes = ("australian open", "roland garros", "french open",
                   "wimbledon", "us open", "usopen")
        maior = (
            jogo.get("circuito") == "ATP"
            and any(nome in liga for nome in grandes)
        )
        limiares = (24, 28, 32, 36, 40, 45, 50) if maior else (
            18, 20, 22, 24, 26, 28, 30, 35
        )
        return {f"{n} ou mais jogos": f"{n}+" for n in limiares}
    return {}


def dificuldade_tenis_extra(tipo, valor, jogo):
    """Níveis ilustrativos de desafio, não previsões de probabilidades reais."""
    if tipo == "tenis_total_sets":
        niveis = {
            "2": ("Fácil", 1.15), "3": ("Difícil", 2.0),
            "4": ("Bastante difícil", 2.25),
            "5": ("Extremamente difícil", 3.0),
        }
        return niveis.get(valor, ("Média", 1.5))
    if tipo == "tenis_jogador_set":
        rank1 = jogo.get("rank_casa")
        rank2 = jogo.get("rank_fora")
        if not rank1 or not rank2:
            return "Média", 1.5
        escolhido = rank1 if valor == "Jogador1" else rank2
        outro = rank2 if valor == "Jogador1" else rank1
        proporcao = escolhido / outro
        if proporcao < .35:
            return "Muito fácil", .9
        if proporcao < .80:
            return "Fácil", 1.15
        if proporcao < 1.7:
            return "Média", 1.5
        if proporcao < 3:
            return "Difícil", 2.0
        return "Muito difícil", 2.5
    if tipo == "tenis_ambos_sets":
        return ("Difícil", 2.0) if valor == "Sim" else ("Fácil", 1.15)
    if tipo == "tenis_total_jogos":
        try:
            limiar = int(str(valor).rstrip("+"))
        except ValueError:
            return "Média", 1.5
        liga = str(jogo.get("liga", "")).casefold()
        grandes = ("australian open", "roland garros", "french open",
                   "wimbledon", "us open", "usopen")
        maior = jogo.get("circuito") == "ATP" and any(
            nome in liga for nome in grandes
        )
        baixo, alto = (24, 50) if maior else (18, 35)
        pos = (limiar - baixo) / max(1, alto - baixo)
        niveis = [
            ("Muito fácil", .9), ("Bastante fácil", 1.0),
            ("Fácil", 1.15), ("Ligeiramente fácil", 1.3),
            ("Média", 1.5), ("Ligeiramente difícil", 1.7),
            ("Difícil", 2.0), ("Bastante difícil", 2.25),
            ("Muito difícil", 2.5),
        ]
        indice = min(len(niveis)-1, max(0, round(pos * (len(niveis)-1))))
        return niveis[indice]
    return "Média", 1.5


def _normalizar_nome_tenis(valor):
    txt = unicodedata.normalize("NFKD", str(valor or "").casefold())
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", txt)


def _cabecalhos_tenis_rapidapi():
    return {
        "X-RapidAPI-Key": TENNIS_SCHEDULE_API_KEY,
        "X-RapidAPI-Host": TENNIS_SCHEDULE_HOST,
        "Accept": "application/json",
    }


def _pedido_tenis_rapidapi(caminho, parametros=None):
    if not TENNIS_SCHEDULE_API_KEY:
        return None, "Falta TENNIS_SCHEDULE_API_KEY nos Secrets."
    try:
        resposta = requests.get(
            f"{TENNIS_RAPID_BASE}{caminho}",
            headers=_cabecalhos_tenis_rapidapi(),
            params=parametros or {},
            timeout=20,
        )
    except requests.RequestException:
        return None, "Não foi possível contactar a API de ténis."
    if resposta.status_code != 200:
        return None, f"Tennis API: HTTP {resposta.status_code}."
    try:
        return resposta.json(), None
    except (ValueError, TypeError):
        return None, "A API devolveu dados inválidos."


def _dados_tenis_resposta(dados):
    if isinstance(dados, dict):
        item = dados.get("data")
        return item if isinstance(item, dict) else dados
    return {}


def _dt_tenis_rapidapi(valor):
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(TZ)
    except (ValueError, TypeError):
        return None


def _ranking_jogador_tenis(item):
    # A API pode omitir rankings nos encontros futuros.
    valor = item.get("rank") or item.get("ranking")
    if isinstance(valor, dict):
        valor = valor.get("rank") or valor.get("position")
    try:
        numero = int(valor)
        return numero if numero > 0 else None
    except (TypeError, ValueError):
        return None


@st.cache_data(ttl=7200, show_spinner=False)
def buscar_jogos_tenis(circuito):
    """Obtém ATP/WTA apenas da Tennis API; não cruza fornecedores."""
    diag = {"fonte": "Tennis API (RapidAPI)", "circuito": circuito,
            "chave_configurada": bool(TENNIS_SCHEDULE_API_KEY),
            "pedidos": [], "encontros_disponiveis": 0}
    if not TENNIS_SCHEDULE_API_KEY:
        return [], "Falta TENNIS_SCHEDULE_API_KEY nos Secrets.", diag

    tour = "atp" if circuito.upper() == "ATP" else "wta"
    hoje = datetime.now(TZ).date()
    base = {
        "group": "singles",
        "dateFrom": hoje.isoformat(),
        "dateTo": (hoje + timedelta(days=10)).isoformat(),
        "rank": "2,3,4,7",  # Tour, Masters, Grand Slam e finais
        "sortBy": "startTime",
        "limit": 100,
        "page": 1,
        "include": "fixtureDetails,metadata",
    }
    pesquisas = []
    if tour == "atp":
        pesquisas.append(("Paris Masters", {**base, "tournament": "Paris"}))
    pesquisas.append(("Torneios principais", base))

    vistos = set()
    jogos = []
    erros = []
    for descricao, params in pesquisas:
        payload, erro = _pedido_tenis_rapidapi(
            f"/upcoming/matches/{tour}", params
        )
        if erro:
            diag["pedidos"].append({"pesquisa": descricao, "erro": erro})
            erros.append(erro)
            continue
        lista = payload.get("matches", []) if isinstance(payload, dict) else []
        if not isinstance(lista, list):
            lista = []
        diag["pedidos"].append({"pesquisa": descricao,
                                "recebidos": len(lista),
                                "total_api": payload.get("total")})
        for item in lista:
            if not isinstance(item, dict):
                continue
            if item.get("doubles") is True or item.get("awaitingParticipants") or item.get("isBye"):
                continue
            p1, p2 = item.get("player1") or {}, item.get("player2") or {}
            if not isinstance(p1, dict) or not isinstance(p2, dict):
                continue
            nome1, nome2 = p1.get("name"), p2.get("name")
            id1, id2 = p1.get("id"), p2.get("id")
            torneio = item.get("tournament") or {}
            if not isinstance(torneio, dict):
                continue
            nome_torneio = torneio.get("name") or "ATP/WTA"
            rank = torneio.get("rankId")
            try:
                rank = int(rank)
            except (TypeError, ValueError):
                rank = None
            if rank is not None and rank not in (2, 3, 4, 7):
                continue
            inicio = _dt_tenis_rapidapi(item.get("startTime") or item.get("date"))
            if inicio is None or not nome1 or not nome2 or not id1 or not id2:
                continue
            if inicio.date() < hoje or inicio.date() > hoje + timedelta(days=10):
                continue
            event_id = item.get("liveMatchId")
            if not event_id:
                # Sem ID duradouro não é possível corrigir depois sem ambiguidades.
                continue
            event_id = str(event_id)
            if event_id in vistos:
                continue
            vistos.add(event_id)
            fonte_hora = str(item.get("startTimeSource") or "schedule").lower()
            jogos.append({
                "evento_id": event_id,
                "jogo": f"{nome1} vs {nome2}",
                "casa": nome1, "fora": nome2,
                "liga": nome_torneio,
                "data": inicio.strftime("%d/%m/%Y %H:%M"),
                "data_obj": inicio,
                "fonte_api": "tennis_rapidapi_wta" if circuito == "WTA" else "tennis_rapidapi_atp",
                "modalidade": "Ténis",
                "hora_confirmada": True,
                "horario_previsto": True,
                "origem_horario": fonte_hora,
                "estado_api": "scheduled",
                "circuito": circuito,
                "rank_casa": _ranking_jogador_tenis(p1),
                "rank_fora": _ranking_jogador_tenis(p2),
            })
    jogos.sort(key=lambda j: j["data_obj"])
    for j in jogos:
        j.pop("data_obj", None)
    diag["encontros_disponiveis"] = len(jogos)
    if not jogos and erros:
        return [], "; ".join(dict.fromkeys(erros)), diag
    return jogos[:100], None, diag


def estado_previsao_tenis(jogo):
    """Nunca assume que hora prevista garante que o encontro não começou."""
    dt = parse_data_jogo(jogo.get("data"))
    if dt is None:
        return False, "Horário desconhecido."
    agora = datetime.now(TZ)
    if jogo.get("estado_api") in {"live", "inplay", "ended", "finished", "completed"}:
        return False, "O encontro já começou ou terminou."
    # Reserva de 1h, pois horários de ténis podem ser antecipados.
    if agora >= dt - timedelta(hours=1):
        return False, "Previsões fechadas por segurança antes da hora prevista."
    return True, "Horário previsto pela Tennis API; pode sofrer alterações."


def dificuldade_tenis(jogo, valor):
    rank1, rank2 = jogo.get("rank_casa"), jogo.get("rank_fora")
    if rank1 is None or rank2 is None:
        return "Média", 1.5
    escolhido = rank1 if valor == "Jogador1" else rank2
    adversario = rank2 if valor == "Jogador1" else rank1
    if escolhido <= 0 or adversario <= 0:
        return "Média", 1.5
    # A razão entre rankings é um indicador, não uma probabilidade.
    proporcao = escolhido / adversario
    if proporcao <= 0.12:
        return "Extremamente fácil", 0.75
    if proporcao <= 0.22:
        return "Muito fácil", 0.9
    if proporcao <= 0.36:
        return "Bastante fácil", 1.0
    if proporcao <= 0.58:
        return "Fácil", 1.15
    if proporcao <= 0.78:
        return "Ligeiramente fácil", 1.3
    if proporcao <= 1.15:
        return "Média", 1.5
    if proporcao <= 1.50:
        return "Ligeiramente difícil", 1.7
    if proporcao <= 2.0:
        return "Difícil", 2.0
    if proporcao <= 3.0:
        return "Bastante difícil", 2.25
    if proporcao <= 5.0:
        return "Muito difícil", 2.5
    return "Extremamente difícil", 3.0

@st.cache_data(ttl=1200, show_spinner=False)
def _resultados_tenis_por_dia(tour, dia):
    # Rota de resultados oficialmente documentada pelo fornecedor.
    payload, erro = _pedido_tenis_rapidapi(
        f"/{tour}/results/{dia}", {"filter": "PlayerGroup:singles", "pageSize": 500}
    )
    if erro:
        return [], erro
    lista = payload.get("data", []) if isinstance(payload, dict) else []
    if isinstance(lista, dict):
        lista = lista.get("singles", [])
    if isinstance(lista, list):
        return lista, None
    return [], "A API de ténis devolveu um formato inesperado."


def _chave_partida_tenis(row):
    """Compara IDs de jogadores ignorando a ordem vencedor/perdedor."""
    if not isinstance(row, dict):
        return None
    raw = row.get("liveMatchId") or row.get("matchKey") or ""
    partes = str(raw).split("-")
    if len(partes) == 4 and all(partes):
        return (tuple(sorted(partes[:2])), partes[2], partes[3])
    p1 = row.get("player1Id") or (row.get("player1") or {}).get("id")
    p2 = row.get("player2Id") or (row.get("player2") or {}).get("id")
    torneio = row.get("tournamentId") or (row.get("tournament") or {}).get("id")
    ronda = row.get("roundId")
    if all(x is not None for x in (p1, p2, torneio, ronda)):
        return (tuple(sorted([str(p1), str(p2)])), str(torneio), str(ronda))
    return None


def buscar_resultado_tenis(evento_id, circuito="ATP", nome1="", nome2="", data_jogo=None):
    if not evento_id or not TENNIS_SCHEDULE_API_KEY or not data_jogo:
        return None
    dt = parse_data_jogo(data_jogo)
    if not dt:
        return None
    tour = "wta" if str(circuito).upper() == "WTA" else "atp"
    lista, erro = _resultados_tenis_por_dia(tour, dt.date().isoformat())
    if erro:
        st.session_state.setdefault("erros_verificacao", []).append(erro)
        return None
    chave_alvo = _chave_partida_tenis({"liveMatchId": str(evento_id)})
    nomes_alvo = {
        _normalizar_nome_tenis(nome1), _normalizar_nome_tenis(nome2)
    }
    encontrados = []
    for row in lista:
        if not isinstance(row, dict) or not row.get("result"):
            continue
        primeiro = row.get("player1") or {}
        segundo = row.get("player2") or {}
        if not isinstance(primeiro, dict) or not isinstance(segundo, dict):
            continue
        n1 = _normalizar_nome_tenis(primeiro.get("name"))
        n2 = _normalizar_nome_tenis(segundo.get("name"))
        if not n1 or not n2 or {n1, n2} != nomes_alvo:
            continue
        chave_row = _chave_partida_tenis(row)
        # Se ambos os IDs estáveis estiverem disponíveis têm de coincidir.
        if chave_alvo and chave_row and chave_alvo != chave_row:
            continue
        encontrados.append(row)
    if len(encontrados) != 1:
        return {"status": "PENDING"}
    row = encontrados[0]
    nome_vencedor = (row.get("player1") or {}).get("name") or ""
    indice = 0 if _normalizar_nome_tenis(nome_vencedor) == _normalizar_nome_tenis(nome1) else 1
    return {
        "status": "FINISHED", "winner_index": indice,
        "winner_name": nome_vencedor, "placar": str(row["result"])
    }


# =========================================================
# UFC / MMA — UFCALENDAR FIGHT API
# =========================================================

UFC_API_BASE = "https://api.ufcalendar.com/v1"


def headers_ufc():
    return {
        "Authorization": f"Bearer {UFC_API_KEY}",
        "Accept": "application/json",
    }


@st.cache_data(ttl=21600, show_spinner=False)
def buscar_lutas_mma():
    if not UFC_API_KEY:
        return [], (
            "UFC_API_KEY não está configurada "
            "nos Secrets do Streamlit."
        )

    # 1) Próximos eventos UFC
    try:
        r = requests.get(
            f"{UFC_API_BASE}/events",
            headers=headers_ufc(),
            params={
                "org": "ufc",
                "status": "upcoming",
                "limit": 5,
            },
            timeout=20,
        )
    except requests.RequestException as erro:
        return [], f"Erro de ligação à Fight API: {erro}"

    if r.status_code != 200:
        return [], f"Erro Fight API: {r.status_code}"

    try:
        dados = r.json()
    except Exception:
        return [], "A Fight API devolveu uma resposta inválida."

    eventos = dados.get("data") or []
    if not isinstance(eventos, list):
        eventos = []

    agora = datetime.now(TZ)
    lutas = []

    # 2) Buscar o card completo de cada evento.
    # Limitamos a 5 eventos e usamos cache de 6h para poupar o plano gratuito.
    for evento in eventos[:5]:
        if not isinstance(evento, dict):
            continue

        slug = evento.get("slug")
        if not slug:
            continue

        try:
            revent = requests.get(
                f"{UFC_API_BASE}/events/{slug}",
                headers=headers_ufc(),
                timeout=20,
            )
        except requests.RequestException:
            continue

        if revent.status_code != 200:
            continue

        try:
            detalhe = revent.json().get("data") or {}
        except Exception:
            continue

        titulo_evento = (
            detalhe.get("title")
            or evento.get("title")
            or evento.get("short_title")
            or "UFC"
        )

        valor_data = (
            detalhe.get("starts_at")
            or evento.get("starts_at")
        )

        if not valor_data:
            continue

        try:
            dt = datetime.fromisoformat(
                str(valor_data).replace("Z", "+00:00")
            )
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("UTC"))
            dt = dt.astimezone(TZ)
        except Exception:
            continue

        # Não mostrar eventos já passados.
        if dt < agora - timedelta(hours=8):
            continue

        card = detalhe.get("card") or []

        for luta in card:
            if not isinstance(luta, dict):
                continue

            # Se já tem resultado, não é previsão futura.
            if luta.get("result"):
                continue

            fighter_a = luta.get("fighter_a") or {}
            fighter_b = luta.get("fighter_b") or {}

            nome1 = fighter_a.get("name")
            nome2 = fighter_b.get("name")

            if not nome1 or not nome2:
                continue

            fight_id = luta.get("id")
            if fight_id is None:
                continue

            peso = luta.get("weight_class") or ""
            titulo = bool(luta.get("is_title"))
            main_event = bool(luta.get("is_main"))

            # A UFCalendar inclui no próprio card o ranking oficial
            # e a sequência atual de cada lutador.
            rank1 = fighter_a.get("rank")
            rank2 = fighter_b.get("rank")
            streak1 = fighter_a.get("streak")
            streak2 = fighter_b.get("streak")

            lutas.append({
                "evento_id": str(fight_id),
                "jogo": f"{nome1} vs {nome2}",
                "casa": nome1,
                "fora": nome2,
                "liga": titulo_evento,
                "data": dt.strftime("%d/%m/%Y %H:%M"),
                "data_obj": dt,
                "fonte_api": "ufcalendar",
                "modalidade": "MMA",
                "categoria": peso,
                "is_title": titulo,
                "is_main": main_event,
                "rounds_previstos": luta.get("scheduled_rounds") or luta.get("rounds"),
                "rank_casa": rank1,
                "rank_fora": rank2,
                "streak_casa": streak1,
                "streak_fora": streak2,
            })

    lutas.sort(
        key=lambda x: (
            x["data_obj"],
            not x.get("is_main", False),
        )
    )

    for luta in lutas:
        luta.pop("data_obj", None)

    return lutas[:100], None


def _rank_mma_valido(valor):
    try:
        if valor is None:
            return None
        return int(valor)
    except (TypeError, ValueError):
        return None


def _streak_mma_valido(valor):
    try:
        if valor is None:
            return 0
        return int(valor)
    except (TypeError, ValueError):
        return 0


def dificuldade_mma(luta, valor):
    """
    Dificuldade baseada apenas em dados desportivos:
    ranking oficial UFC + sequência atual.
    Não usa odds.
    """

    if valor == "Lutador1":
        rank_escolhido = _rank_mma_valido(
            luta.get("rank_casa")
        )
        rank_adversario = _rank_mma_valido(
            luta.get("rank_fora")
        )
        streak_escolhido = _streak_mma_valido(
            luta.get("streak_casa")
        )
        streak_adversario = _streak_mma_valido(
            luta.get("streak_fora")
        )
    else:
        rank_escolhido = _rank_mma_valido(
            luta.get("rank_fora")
        )
        rank_adversario = _rank_mma_valido(
            luta.get("rank_casa")
        )
        streak_escolhido = _streak_mma_valido(
            luta.get("streak_fora")
        )
        streak_adversario = _streak_mma_valido(
            luta.get("streak_casa")
        )

    score = 0

    # Ranking: 0 = campeão, números menores = melhor posição.
    if (
        rank_escolhido is not None
        and rank_adversario is not None
    ):
        diferenca = rank_escolhido - rank_adversario

        if diferenca >= 8:
            score += 3
        elif diferenca >= 4:
            score += 2
        elif diferenca >= 2:
            score += 1
        elif diferenca <= -8:
            score -= 2
        elif diferenca <= -4:
            score -= 1

    elif (
        rank_escolhido is None
        and rank_adversario is not None
    ):
        score += 2

    elif (
        rank_escolhido is not None
        and rank_adversario is None
    ):
        score -= 1

    # Sequência: streak positivo = vitórias; negativo = derrotas.
    diferenca_streak = streak_adversario - streak_escolhido

    if diferenca_streak >= 4:
        score += 2
    elif diferenca_streak >= 2:
        score += 1
    elif diferenca_streak <= -4:
        score -= 1

    if score >= 6:
        return "Extremamente difícil", 3.0
    if score >= 5:
        return "Muito difícil", 2.5
    if score >= 4:
        return "Bastante difícil", 2.25
    if score >= 3:
        return "Difícil", 2.0
    if score >= 2:
        return "Ligeiramente difícil", 1.7
    if score >= 0:
        return "Média", 1.5
    if score >= -1:
        return "Ligeiramente fácil", 1.3
    if score >= -2:
        return "Fácil", 1.15
    if score >= -3:
        return "Bastante fácil", 1.0
    if score >= -4:
        return "Muito fácil", 0.9
    return "Extremamente fácil", 0.75




def texto_rank_mma(rank):
    rank = _rank_mma_valido(rank)
    if rank is None:
        return "Não ranqueado"
    if rank == 0:
        return "Campeão"
    return f"#{rank}"


def texto_streak_mma(streak):
    streak = _streak_mma_valido(streak)
    if streak > 0:
        return f"{streak} vitórias seguidas"
    if streak < 0:
        return f"{abs(streak)} derrotas seguidas"
    return "Sem sequência"



@st.cache_data(ttl=1800, show_spinner=False)
def buscar_resultado_mma(evento_id):
    if not UFC_API_KEY or not evento_id:
        return None

    try:
        r = requests.get(
            f"{UFC_API_BASE}/fights/{evento_id}",
            headers=headers_ufc(),
            timeout=20,
        )
    except requests.RequestException:
        return None

    if r.status_code != 200:
        return None

    try:
        luta = r.json().get("data") or {}
    except Exception:
        return None

    resultado = luta.get("result")
    if not resultado:
        return {"status": "PENDING"}

    fighter_a = luta.get("fighter_a") or {}
    fighter_b = luta.get("fighter_b") or {}

    id_a = fighter_a.get("id")
    id_b = fighter_b.get("id")
    winner_id = resultado.get("winner_fighter_id")

    if winner_id is None:
        return None

    vencedor_indice = None
    vencedor_nome = ""

    if str(winner_id) == str(id_a):
        vencedor_indice = 0
        vencedor_nome = fighter_a.get("name") or ""
    elif str(winner_id) == str(id_b):
        vencedor_indice = 1
        vencedor_nome = fighter_b.get("name") or ""
    else:
        # Draw / no contest
        return None

    metodo = resultado.get("method") or ""
    round_n = resultado.get("round")
    tempo = resultado.get("time") or ""

    partes = [metodo]
    if round_n is not None:
        partes.append(f"R{round_n}")
    if tempo:
        partes.append(str(tempo))

    placar = " · ".join(p for p in partes if p)

    return {
        "status": "FINISHED",
        "winner_index": vencedor_indice,
        "winner_name": vencedor_nome,
        "placar": placar,
        "round": round_n,
    }


# =========================================================
# RESULTADOS AUTOMÁTICOS
# =========================================================

def carregar_pendentes_admin():
    url = (
        f"{SUPABASE_URL}/rest/v1/previsoes"
        "?select=*"
        "&resultado=eq.Pendente"
    )
    try:
        r = requests.get(
            url,
            headers=headers_admin(),
            timeout=20,
        )
        if r.status_code == 200:
            return r.json()
    except requests.RequestException:
        pass
    return []


def buscar_resultados_api(match_ids):
    """Verifica todos os jogos num único pedido (rota oficial /v4/matches?ids=)."""
    resultados = {}
    if not match_ids:
        return resultados
    ids = sorted({str(m) for m in match_ids if m is not None})
    try:
        r = requests.get(
            "https://api.football-data.org/v4/matches",
            headers={"X-Auth-Token": FOOTBALL_API_KEY},
            params={"ids": ",".join(ids)},
            timeout=18,
        )
        if r.status_code != 200:
            st.session_state.setdefault("erros_verificacao", []).append(
                f"Champions League e restantes ligas: HTTP {r.status_code} "
                "na consulta de resultados."
            )
            return resultados
        payload = r.json()
        for partida in payload.get("matches", []):
            if isinstance(partida, dict) and partida.get("id") is not None:
                resultados[partida["id"]] = partida
    except (requests.RequestException, ValueError, TypeError):
        st.session_state.setdefault("erros_verificacao", []).append(
            "Não foi possível obter os resultados da API de futebol."
        )
    return resultados




def atualizar_previsao_admin(
    previsao_id,
    placar,
    resultado_real,
    resultado,
):
    url = (
        f"{SUPABASE_URL}/rest/v1/previsoes"
        f"?id=eq.{previsao_id}"
    )
    headers = headers_admin()
    headers["Prefer"] = "return=minimal"
    dados = {
        "placar": placar,
        "resultado_real": resultado_real,
        "resultado": resultado,
    }
    try:
        return requests.patch(
            url,
            headers=headers,
            json=dados,
            timeout=20,
        )
    except requests.RequestException:
        return None


def obter_golos_regulamentares(partida):
    score = partida.get("score", {})

    regular = score.get("regularTime", {}) or {}
    casa = regular.get("home")
    fora = regular.get("away")

    if casa is not None and fora is not None:
        return casa, fora

    full = score.get("fullTime", {}) or {}
    return full.get("home"), full.get("away")


def obter_golos_intervalo(partida):
    intervalo = (
        partida.get("score", {})
        .get("halfTime", {})
        or {}
    )
    return (
        intervalo.get("home"),
        intervalo.get("away"),
    )


def avaliar_previsao(previsao, partida):
    tipo = previsao.get("tipo_previsao")
    valor = previsao.get("valor_previsao")

    if not tipo:
        antiga = previsao.get("previsao")
        if antiga in ["Casa", "Empate", "Fora"]:
            tipo = "resultado"
            valor = antiga
        else:
            return None

    if tipo in TIPOS_HANDICAP:
        return avaliar_handicap(previsao, partida)
    if tipo in TIPOS_GOLOS_PARTES:
        return avaliar_golos_equipa_parte(previsao, partida)

    golos_casa, golos_fora = (
        obter_golos_regulamentares(partida)
    )

    if golos_casa is None or golos_fora is None:
        return None

    placar = f"{golos_casa}-{golos_fora}"

    if tipo == "resultado":
        if golos_casa > golos_fora:
            real = "Casa"
        elif golos_fora > golos_casa:
            real = "Fora"
        else:
            real = "Empate"

        return placar, real, valor == real

    if tipo == "dupla_possibilidade":
        if golos_casa > golos_fora:
            real = "Casa"
        elif golos_fora > golos_casa:
            real = "Fora"
        else:
            real = "Empate"

        acertou = (
            (valor == "CasaEmpate" and real in ["Casa", "Empate"])
            or (valor == "ForaEmpate" and real in ["Fora", "Empate"])
            or (valor == "CasaFora" and real in ["Casa", "Fora"])
        )
        return placar, real, acertou

    if tipo == "golos_tempo_regulamentar":
        total = golos_casa + golos_fora
        return (
            placar,
            f"{total} golos",
            verificar_meta_golos(total, valor),
        )

    if tipo == "golos_intervalo":
        casa_int, fora_int = obter_golos_intervalo(
            partida
        )
        if casa_int is None or fora_int is None:
            return None

        total = casa_int + fora_int
        return (
            placar,
            f"{total} golos ao intervalo",
            verificar_meta_golos(total, valor),
        )

    if tipo == "golos_segunda_parte":
        casa_int, fora_int = obter_golos_intervalo(partida)
        if casa_int is None or fora_int is None:
            return None
        total = (golos_casa + golos_fora) - (casa_int + fora_int)
        if total < 0:
            return None
        return placar, f"{total} golos na 2.ª parte", verificar_meta_golos(total, valor)

    if tipo in TIPOS_ESTATISTICA:
        return avaliar_estatistica(previsao, partida)

    if tipo == "golos_equipa_casa":
        return (
            placar,
            f"{golos_casa} golos",
            verificar_meta_golos(golos_casa, valor),
        )

    if tipo == "golos_equipa_fora":
        return (
            placar,
            f"{golos_fora} golos",
            verificar_meta_golos(golos_fora, valor),
        )

    if tipo == "ambas_marcam":
        real = (
            "Sim"
            if golos_casa >= 1 and golos_fora >= 1
            else "Não"
        )
        return placar, real, valor == real

    return None


def atualizar_resultados_automaticamente():
    st.session_state["erros_verificacao"] = []
    pendentes = carregar_pendentes_admin()
    if not pendentes:
        return 0

    pendentes_football_data = []
    pendentes_intercontinental = []
    pendentes_api_sports = []
    pendentes_ninjas = []
    pendentes_brasileirao = []
    pendentes_tenis = []
    pendentes_mma = []

    for p in pendentes:
        fonte = p.get("fonte_api")
        modalidade = modalidade_previsao(p)

        if fonte == "fifa_recreativo":
            # A fonte informativa não certifica o resultado final.
            continue
        if modalidade == "MMA" or fonte in {"api_mma", "ufcalendar"}:
            if jogo_comecou(p):
                pendentes_mma.append(p)
        elif modalidade == "Ténis" or fonte in {"api_tennis", "tennis_rapidapi_atp", "tennis_rapidapi_wta"}:
            # Só consultar a API depois da hora prevista do encontro,
            # para poupar o limite mensal.
            if fonte in {"tennis_rapidapi_atp", "tennis_rapidapi_wta"} and jogo_comecou(p):
                pendentes_tenis.append(p)
        elif fonte == "espn_intercontinental":
            if jogo_comecou(p):
                pendentes_intercontinental.append(p)
        elif fonte == "api_ninjas_football":
            if jogo_comecou(p):
                pendentes_ninjas.append(p)
        elif fonte == "api_sports_football":
            if jogo_comecou(p):
                pendentes_api_sports.append(p)
        elif (
            fonte == "rapidapi_brasileirao"
            or p.get("liga") == "Brasileirão Série A"
        ):
            pendentes_brasileirao.append(p)
        else:
            pendentes_football_data.append(p)

    ids_football_data = list({
        p["match_id"]
        for p in pendentes_football_data
        if p.get("match_id") is not None
    })

    ids_api_sports = list({
        p["match_id"]
        for p in pendentes_api_sports
        if p.get("match_id") is not None
    })

    ids_brasileirao = list({
        p["match_id"]
        for p in pendentes_brasileirao
        if p.get("match_id") is not None
    })

    resultados_fd = buscar_resultados_api(
        ids_football_data
    )
    st.session_state["diagnostico_resultados"] = {
        "Futebol (jogos consultados)": len(ids_football_data),
        "Futebol (jogos encontrados)": len(resultados_fd),
        "Futebol (jogos finalizados)": sum(
            1 for p in resultados_fd.values()
            if p.get("status") == "FINISHED"
        ),
        "Ténis (previsões a verificar)": len(pendentes_tenis),
        "Brasileirão (jogos a verificar)": len(ids_brasileirao),
    }

    resultados_br = buscar_resultados_brasileirao(
        ids_brasileirao
    )
    resultados_as = buscar_resultados_api_sports(ids_api_sports) if ids_api_sports else {}

    atualizados = 0
    pitch = PitchAPI(PITCHAPI_API_KEY)

    # Futebol
    for previsao in (pendentes_football_data + pendentes_brasileirao +
                     pendentes_api_sports + pendentes_ninjas +
                     pendentes_intercontinental):
        fonte = previsao.get("fonte_api")

        if (
            fonte == "rapidapi_brasileirao"
            or previsao.get("liga") == "Brasileirão Série A"
        ):
            partida = resultados_br.get(
                previsao.get("match_id")
            )
        elif fonte == "espn_intercontinental":
            partida = buscar_resultado_intercontinental(
                previsao.get("match_id"), previsao.get("data")
            )
        elif fonte == "api_ninjas_football":
            partida = buscar_resultado_ninjas(previsao.get("evento_id")) if previsao.get("evento_id") else None
        elif fonte == "api_sports_football":
            partida = resultados_as.get(previsao.get("match_id"))
        else:
            partida = resultados_fd.get(
                previsao.get("match_id")
            )
            if (
                partida is not None
                and previsao.get("tipo_previsao") in TIPOS_ESTATISTICA
                and partida.get("status") == "FINISHED"
            ):
                partida_base = partida
                detalhe = buscar_detalhe_jogo_football_data(
                    previsao.get("match_id")
                )
                partida = {**partida_base, **detalhe} if detalhe else partida_base
                if avaliar_estatistica(previsao, partida) is None:
                    try:
                        from scripts.estatisticas_web import complementar_estatisticas
                        partida = complementar_estatisticas(previsao, partida)
                    except (ImportError, OSError):
                        st.session_state.setdefault("erros_verificacao", []).append(
                            "Fonte complementar de estatísticas indisponível."
                        )
                    if avaliar_estatistica(previsao, partida) is None:
                        if pitch.chave:
                            partida = pitch.complementar(previsao, partida)
                        elif not pitch.erro:
                            pitch.erro = "PitchAPI não configurada. Adiciona PITCHAPI_API_KEY nos Secrets do Streamlit."
                    if avaliar_estatistica(previsao, partida) is None:
                        st.session_state.setdefault("erros_verificacao", []).append(
                            f"Estatísticas finais indisponíveis: {previsao.get('jogo', '')}. Continua pendente."
                        )

        if not partida:
            continue

        if partida.get("status") != "FINISHED":
            continue

        avaliacao = avaliar_previsao(
            previsao,
            partida,
        )

        if avaliacao is None:
            continue

        placar, resultado_real, acertou = avaliacao

        r = atualizar_previsao_admin(
            previsao["id"],
            placar,
            resultado_real,
            estado_avaliacao(previsao.get("tipo_previsao"), acertou),
        )

        if (
            r is not None
            and r.status_code in [200, 204]
        ):
            atualizados += 1
            if partida.get("_fonte_estatisticas") == "PitchAPI":
                diagnostico = st.session_state["diagnostico_resultados"]
                chave = "Previsões fechadas com PitchAPI"
                diagnostico[chave] = diagnostico.get(chave, 0) + 1

    if pitch.erro:
        st.session_state["erros_verificacao"].append(pitch.erro)

    # Ténis
    # Limitar consultas por execução para proteger a quota gratuita.
    eventos_vistos = set()
    for previsao in pendentes_tenis:
        chave_evento = previsao.get("evento_id")
        if chave_evento not in eventos_vistos:
            if len(eventos_vistos) >= 4:
                break
            eventos_vistos.add(chave_evento)
        resultado = buscar_resultado_tenis(
            previsao.get("evento_id"),
            "WTA" if previsao.get("fonte_api") == "tennis_rapidapi_wta" else "ATP",
            previsao.get("casa") or "",
            previsao.get("fora") or "",
            previsao.get("data"),
        )

        if not resultado:
            continue

        if resultado.get("status") != "FINISHED":
            continue

        avaliacao = avaliar_tenis(previsao, resultado)
        if avaliacao is None:
            continue
        placar, resultado_real, acertou = avaliacao
        r = atualizar_previsao_admin(
            previsao["id"],
            placar,
            resultado_real,
            "Acertou" if acertou else "Errou",
        )

        if (
            r is not None
            and r.status_code in [200, 204]
        ):
            atualizados += 1

    # MMA / UFC
    for previsao in pendentes_mma:
        resultado = buscar_resultado_mma(
            previsao.get("evento_id")
        )

        if not resultado:
            continue

        if resultado.get("status") != "FINISHED":
            continue

        avaliacao = avaliar_mma(previsao, resultado)
        if avaliacao is None:
            continue
        placar, resultado_real, acertou = avaliacao
        r = atualizar_previsao_admin(
            previsao["id"],
            placar,
            resultado_real,
            "Acertou" if acertou else "Errou",
        )

        if (
            r is not None
            and r.status_code in [200, 204]
        ):
            atualizados += 1

    return atualizados


# =========================================================
# CONTRADIÇÕES
# =========================================================

def verificar_contradicao(
    existentes,
    novo_tipo,
    novo_valor,
):
    if contradicao_golos_partes(existentes, novo_tipo, novo_valor):
        return True, "Esta escolha contradiz as previsões de resultado, golos ou handicap já guardadas."
    for p in existentes:
        tipo = p.get("tipo_previsao")
        valor = p.get("valor_previsao")

        if (
            novo_tipo == "golos_tempo_regulamentar"
            and novo_valor == "0"
        ):
            if (
                tipo == "resultado"
                and valor in ["Casa", "Fora"]
            ):
                return True, (
                    "0 golos contradiz uma previsão "
                    "de vitória."
                )

            if (
                tipo == "golos_intervalo"
                and (valor_minimo_golos(valor) or 0) >= 1
            ):
                return True, (
                    "0 golos no jogo contradiz golos "
                    "previstos ao intervalo."
                )

            if (
                tipo in [
                    "golos_equipa_casa",
                    "golos_equipa_fora",
                ]
                and (valor_minimo_golos(valor) or 0) >= 1
            ):
                return True, (
                    "0 golos no jogo contradiz golos "
                    "previstos para uma equipa."
                )

            if tipo == "ambas_marcam" and valor == "Sim":
                return True, (
                    "0 golos contradiz "
                    "'Ambas marcam: Sim'."
                )

        if (
            novo_tipo == "resultado"
            and novo_valor in ["Casa", "Fora"]
            and tipo == "golos_tempo_regulamentar"
            and valor == "0"
        ):
            return True, (
                "Uma equipa não pode vencer "
                "com 0 golos no jogo."
            )

        if (
            novo_tipo == "golos_intervalo"
            and (valor_minimo_golos(novo_valor) or 0) >= 1
            and tipo == "golos_tempo_regulamentar"
            and valor == "0"
        ):
            return True, (
                "Não podes prever golos ao intervalo "
                "com 0 golos no jogo."
            )

        if (
            novo_tipo in [
                "golos_equipa_casa",
                "golos_equipa_fora",
            ]
            and (valor_minimo_golos(novo_valor) or 0) >= 1
            and tipo == "golos_tempo_regulamentar"
            and valor == "0"
        ):
            return True, (
                "Não podes prever golos para uma equipa "
                "com 0 golos no jogo."
            )

        if (
            novo_tipo == "ambas_marcam"
            and novo_valor == "Sim"
        ):
            if (
                tipo == "golos_tempo_regulamentar"
                and valor == "0"
            ):
                return True, (
                    "'Ambas marcam: Sim' contradiz "
                    "0 golos no jogo."
                )

            if (
                tipo in [
                    "golos_equipa_casa",
                    "golos_equipa_fora",
                ]
                and valor == "0"
            ):
                return True, (
                    "'Ambas marcam: Sim' contradiz "
                    "0 golos para uma equipa."
                )

        if (
            novo_tipo in [
                "golos_equipa_casa",
                "golos_equipa_fora",
            ]
            and novo_valor == "0"
            and tipo == "ambas_marcam"
            and valor == "Sim"
        ):
            return True, (
                "0 golos para uma equipa contradiz "
                "'Ambas marcam: Sim'."
            )

        # Resultado exato vs dupla possibilidade incompatível.
        if novo_tipo == "resultado":
            if novo_valor == "Casa" and tipo == "dupla_possibilidade" and valor == "ForaEmpate":
                return True, "'Casa vence' contradiz 'Fora ou Empate'."
            if novo_valor == "Fora" and tipo == "dupla_possibilidade" and valor == "CasaEmpate":
                return True, "'Fora vence' contradiz 'Casa ou Empate'."
            if novo_valor == "Empate" and tipo == "dupla_possibilidade" and valor == "CasaFora":
                return True, "'Empate' contradiz 'Casa ou Fora'."

        if novo_tipo == "dupla_possibilidade":
            if novo_valor == "CasaEmpate" and tipo == "resultado" and valor == "Fora":
                return True, "'Casa ou Empate' contradiz 'Fora vence'."
            if novo_valor == "ForaEmpate" and tipo == "resultado" and valor == "Casa":
                return True, "'Fora ou Empate' contradiz 'Casa vence'."
            if novo_valor == "CasaFora" and tipo == "resultado" and valor == "Empate":
                return True, "'Casa ou Fora' contradiz 'Empate'."
            if novo_valor == "CasaFora" and tipo == "golos_tempo_regulamentar" and valor == "0":
                return True, "'Casa ou Fora' contradiz 0 golos no jogo."

        if novo_tipo == "golos_tempo_regulamentar" and novo_valor == "0":
            if tipo == "dupla_possibilidade" and valor == "CasaFora":
                return True, "0 golos no jogo contradiz 'Casa ou Fora'."

    return False, ""


# =========================================================
# OPÇÕES DE PREVISÃO
# =========================================================

def opcoes_para_tipo(tipo, jogo):
    if tipo in TIPOS_HANDICAP:
        return opcoes_handicap()
    if tipo in TIPOS_GOLOS_PARTES:
        return dict(OPCOES_GOLOS_PARTES)
    if tipo == "mma_vencedor":
        return {
            jogo.get("casa", "Lutador 1"): "Lutador1",
            jogo.get("fora", "Lutador 2"): "Lutador2",
        }
    if tipo in ("mma_round_final", "mma_chega_round"):
        return opcoes_rounds(tipo, jogo)

    if tipo == "tenis_vencedor":
        return {
            jogo.get("casa", "Jogador 1"): "Jogador1",
            jogo.get("fora", "Jogador 2"): "Jogador2",
        }

    if tipo == "resultado":
        return {
            f"{jogo['casa']} vence": "Casa",
            "Empate": "Empate",
            f"{jogo['fora']} vence": "Fora",
        }

    if tipo == "dupla_possibilidade":
        return {
            f"{jogo['casa']} ou Empate": "CasaEmpate",
            f"{jogo['fora']} ou Empate": "ForaEmpate",
            f"{jogo['casa']} ou {jogo['fora']}": "CasaFora",
        }

    if tipo == "golos_tempo_regulamentar":
        return {
            "0 golos": "0",
            "1 ou mais": "1+",
            "2 ou mais": "2+",
            "3 ou mais": "3+",
            "4 ou mais": "4+",
            "5 ou mais": "5+",
            "1 ou menos": "1-",
            "2 ou menos": "2-",
            "3 ou menos": "3-",
            "4 ou menos": "4-",
            "5 ou menos": "5-",
        }

    if tipo == "golos_intervalo":
        return {
            "0 golos": "0",
            "1 ou mais": "1+",
            "2 ou mais": "2+",
            "3 ou mais": "3+",
            "1 ou menos": "1-",
            "2 ou menos": "2-",
            "3 ou menos": "3-",
        }

    if tipo == "golos_segunda_parte":
        return {
            "0 golos": "0", "1 ou mais": "1+", "2 ou mais": "2+",
            "3 ou mais": "3+", "1 ou menos": "1-",
            "2 ou menos": "2-", "3 ou menos": "3-",
        }
    if tipo == "remates_total":
        return {f"{n} ou mais remates": f"{n}+" for n in (10,15,20,25,30,35)} | {
            f"{n} ou menos remates": f"{n}-" for n in (15,20,25,30)
        }
    if tipo == "remates_baliza":
        return {f"{n} ou mais remates à baliza": f"{n}+" for n in (3,5,7,9,11)} | {
            f"{n} ou menos remates à baliza": f"{n}-" for n in (5,7,9)
        }
    if tipo in EQUIPAS_ESTATISTICA:
        baliza = TIPOS_ESTATISTICA[tipo][0] == "shots_on_goal"
        unidade = "remates à baliza" if baliza else "remates"
        maximo = 15 if baliza else 35
        return {f"{n} ou mais {unidade}": f"{n}+" for n in range(1, maximo + 1)} | {
            f"{n} ou menos {unidade}": f"{n}-" for n in range(0, maximo + 1)
        }
    if tipo == "cantos_total":
        return {f"{n} ou mais cantos": f"{n}+" for n in (4,6,8,10,12,14)} | {
            f"{n} ou menos cantos": f"{n}-" for n in (6,8,10,12)
        }


    if tipo in [
        "golos_equipa_casa",
        "golos_equipa_fora",
    ]:
        return {
            "0 golos": "0",
            "1 ou mais": "1+",
            "2 ou mais": "2+",
            "3 ou mais": "3+",
            "4 ou mais": "4+",
            "1 ou menos": "1-",
            "2 ou menos": "2-",
            "3 ou menos": "3-",
            "4 ou menos": "4-",
        }

    if tipo == "ambas_marcam":
        return {"Sim": "Sim", "Não": "Não"}

    return {}


def texto_previsao(tipo, valor, jogo):
    if tipo in TIPOS_HANDICAP:
        equipa = jogo["casa"] if TIPOS_HANDICAP[tipo] == "home" else jogo["fora"]
        return f"{equipa} — Handicap {etiqueta_handicap(valor)}"
    if tipo in TIPOS_GOLOS_PARTES:
        lado, parte = TIPOS_GOLOS_PARTES[tipo]
        equipa = jogo["casa"] if lado == "home" else jogo["fora"]
        nome = next((k for k, v in OPCOES_GOLOS_PARTES.items() if v == valor), valor)
        return f"{equipa} — {parte}.ª parte: {nome}"
    if tipo == "mma_vencedor":
        if valor == "Lutador1":
            return f"{jogo.get('casa')} vence"
        return f"{jogo.get('fora')} vence"
    if tipo == "mma_round_final":
        return f"A luta termina no round {valor}"
    if tipo == "mma_chega_round":
        return f"A luta chega pelo menos ao round {valor}"

    if tipo == "tenis_vencedor":
        if valor == "Jogador1":
            return f"{jogo.get('casa')} vence"
        return f"{jogo.get('fora')} vence"

    if tipo == "resultado":
        if valor == "Casa":
            return f"{jogo['casa']} vence"
        if valor == "Fora":
            return f"{jogo['fora']} vence"
        return "Empate"

    if tipo == "dupla_possibilidade":
        if valor == "CasaEmpate":
            return f"{jogo['casa']} ou Empate"
        if valor == "ForaEmpate":
            return f"{jogo['fora']} ou Empate"
        return f"{jogo['casa']} ou {jogo['fora']}"

    if tipo == "golos_tempo_regulamentar":
        nome = next(
            (
                k for k, v in opcoes_para_tipo(
                    tipo, jogo
                ).items()
                if v == valor
            ),
            valor,
        )
        return f"Tempo regulamentar: {nome}"

    if tipo in ("golos_intervalo", "golos_segunda_parte"):
        nome = next(
            (
                k for k, v in opcoes_para_tipo(
                    tipo, jogo
                ).items()
                if v == valor
            ),
            valor,
        )
        return f"{'1.ª parte' if tipo == 'golos_intervalo' else '2.ª parte'}: {nome}"

    if tipo == "golos_equipa_casa":
        nome = next(
            (
                k for k, v in opcoes_para_tipo(
                    tipo, jogo
                ).items()
                if v == valor
            ),
            valor,
        )
        return f"{jogo['casa']}: {nome}"

    if tipo == "golos_equipa_fora":
        nome = next(
            (
                k for k, v in opcoes_para_tipo(
                    tipo, jogo
                ).items()
                if v == valor
            ),
            valor,
        )
        return f"{jogo['fora']}: {nome}"

    if tipo in EQUIPAS_ESTATISTICA:
        equipa = jogo["casa"] if EQUIPAS_ESTATISTICA[tipo] == "home" else jogo["fora"]
        label = next((k for k, v in opcoes_para_tipo(tipo, jogo).items() if v == valor), str(valor))
        return f"{equipa}: {label}"
    if tipo in TIPOS_ESTATISTICA:
        return NOMES_TIPOS[tipo] + ": " + str(valor)
    if tipo == "ambas_marcam":
        return f"Ambas as equipas marcam: {valor}"

    return str(valor)


def linhas_desempenho_equipa(lista):
    grupos = defaultdict(list)

    for p in lista:
        equipa = equipa_associada_previsao(p)
        if equipa:
            grupos[equipa].append(p)

    linhas = []
    for nome, itens in grupos.items():
        e = estatisticas_basicas(itens)
        if e["concluidas"] == 0:
            continue
        linhas.append({
            "Equipa": nome,
            "Taxa": f"{e['taxa']:.1f}%",
            "Concluídas": e["concluidas"],
            "Pontos": e["pontos"],
            "_taxa": e["taxa"],
        })

    linhas.sort(
        key=lambda x: (x["_taxa"], x["Concluídas"]),
        reverse=True,
    )

    for x in linhas:
        x.pop("_taxa", None)

    return linhas


def mostrar_estatisticas_completas(lista, prefixo=""):
    stats = estatisticas_basicas(lista)
    streak_atual, melhor_streak = sequencias(lista)

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Previsões", stats["total"])
    m2.metric("Acertos", stats["acertos"])
    m3.metric("Erros", stats["erros"])
    m4.metric("Pendentes", stats["pendentes"])
    m5.metric("Taxa", f"{stats['taxa']:.1f}%")
    m6.metric("Pontos", formatar_pontos(stats["pontos"]))
    if stats["anuladas"]:
        st.caption(f"Anuladas (sem pontos e sem efeito na taxa de acerto): {stats['anuladas']}")

    st.subheader("Resumo do perfil")
    r1, r2, r3, r4, r5 = st.columns(5)
    r1.metric("Melhor tipo", melhor_categoria(lista))
    r2.metric("Melhor liga", melhor_liga(lista))
    r3.metric("Melhor equipa", melhor_equipa(lista))
    r4.metric("Sequência atual", streak_atual)
    r5.metric("Melhor sequência", melhor_streak)

    st.subheader("🧠 Desempenho por confiança")
    linhas_conf = []
    for nivel in range(5, 0, -1):
        itens = [
            p for p in lista
            if int(p.get("confianca", 0) or 0) == nivel
            and p.get("resultado") in ["Acertou", "Errou"]
        ]
        if not itens:
            continue
        e = estatisticas_basicas(itens)
        linhas_conf.append({
            "Confiança": f"{nivel}/5",
            "Taxa de acerto": f"{e['taxa']:.1f}%",
            "Acertos": e["acertos"],
            "Concluídas": e["concluidas"],
            "Pontos": e["pontos"],
        })

    if linhas_conf:
        st.dataframe(linhas_conf, hide_index=True, use_container_width=True)
    else:
        st.info("Ainda sem previsões concluídas.")

    st.subheader("🎯 Desempenho por tipo")
    grupos_tipo = defaultdict(list)
    for p in lista:
        grupos_tipo[categoria_estatistica(p.get("tipo_previsao"))].append(p)

    linhas_tipo = []
    for nome, itens in grupos_tipo.items():
        e = estatisticas_basicas(itens)
        linhas_tipo.append({
            "Tipo": nome,
            "Taxa": f"{e['taxa']:.1f}%",
            "Acertos": e["acertos"],
            "Erros": e["erros"],
            "Concluídas": e["concluidas"],
            "Pendentes": e["pendentes"],
            "Anuladas": e["anuladas"],
            "Pontos": e["pontos"],
            "_taxa": e["taxa"],
        })
    linhas_tipo.sort(key=lambda x: x["_taxa"], reverse=True)
    for x in linhas_tipo:
        x.pop("_taxa", None)
    if linhas_tipo:
        st.dataframe(linhas_tipo, hide_index=True, use_container_width=True)

    st.subheader("🏟️ Desempenho por liga")
    grupos_liga = defaultdict(list)
    for p in lista:
        grupos_liga[p.get("liga", "Sem liga")].append(p)

    linhas_liga = []
    for nome, itens in grupos_liga.items():
        e = estatisticas_basicas(itens)
        linhas_liga.append({
            "Liga": nome,
            "Taxa": f"{e['taxa']:.1f}%",
            "Acertos": e["acertos"],
            "Concluídas": e["concluidas"],
            "Pontos": e["pontos"],
            "_taxa": e["taxa"],
        })
    linhas_liga.sort(key=lambda x: x["_taxa"], reverse=True)
    for x in linhas_liga:
        x.pop("_taxa", None)
    if linhas_liga:
        st.dataframe(linhas_liga, hide_index=True, use_container_width=True)

    st.subheader("👕 Desempenho por equipa")
    linhas_equipa = linhas_desempenho_equipa(lista)
    if linhas_equipa:
        st.dataframe(
            linhas_equipa[:15],
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption("Ainda não existem previsões suficientes associadas a uma equipa específica.")

    st.subheader("📅 Histórico mensal")
    meses = defaultdict(list)
    for p in lista:
        criado = parse_created_at(p.get("created_at"))
        if criado:
            meses[criado.strftime("%Y-%m")].append(p)

    historico = []
    for mes in sorted(meses):
        e = estatisticas_basicas(meses[mes])
        historico.append({
            "Mês": mes,
            "Taxa": e["taxa"],
            "Pontos": e["pontos"],
            "Concluídas": e["concluidas"],
        })

    if historico:
        st.dataframe(
            [
                {
                    "Mês": x["Mês"],
                    "Taxa": f"{x['Taxa']:.1f}%",
                    "Pontos": x["Pontos"],
                    "Concluídas": x["Concluídas"],
                }
                for x in historico
            ],
            hide_index=True,
            use_container_width=True,
        )
        st.line_chart({x["Mês"]: x["Taxa"] for x in historico})

    st.subheader("⏱️ Forma recente")
    agora = datetime.now(TZ)
    for dias in [7, 30]:
        itens = []
        for p in lista:
            criado = parse_created_at(p.get("created_at"))
            if criado and criado >= agora - timedelta(days=dias):
                itens.append(p)
        e = estatisticas_basicas(itens)
        st.write(
            f"**Últimos {dias} dias:** "
            f"{e['taxa']:.1f}% • {formatar_pontos(e['pontos'])} pontos • "
            f"{e['concluidas']} concluídas"
        )

    st.subheader("🏅 Recordes pessoais")
    melhor_mes = "—"
    if historico:
        info = max(historico, key=lambda x: (x["Taxa"], x["Concluídas"]))
        melhor_mes = f"{info['Mês']} ({info['Taxa']:.1f}%)"

    fins_semana = defaultdict(list)
    for p in lista:
        criado = parse_created_at(p.get("created_at"))
        if criado and criado.weekday() in [5, 6]:
            chave = (criado.isocalendar().year, criado.isocalendar().week)
            fins_semana[chave].append(p)

    melhor_fds = 0
    for itens in fins_semana.values():
        melhor_fds = max(melhor_fds, sum(calcular_pontos(p) for p in itens))

    st.write(f"**Melhor sequência:** {melhor_streak}")
    st.write(f"**Melhor mês:** {melhor_mes}")
    st.write(f"**Melhor fim de semana:** {formatar_pontos(melhor_fds)} pontos")
    st.write(f"**Melhor liga:** {melhor_liga(lista)}")
    st.write(f"**Melhor categoria:** {melhor_categoria(lista)}")


# =========================================================
# INTERFACE — LOGIN
# =========================================================

st.title("🏆 Previsões Desportivas")
st.caption("Jogo de previsões entre amigos.")

# Recupera e renova automaticamente a sessão guardada no navegador.
garantir_sessao_valida()

if "access_token" not in st.session_state:
    tab_login, tab_criar = st.tabs([
        "Entrar",
        "Criar conta",
    ])

    with tab_login:
        username_login = st.text_input(
            "Nome de utilizador",
            key="username_login",
        )
        password_login = st.text_input(
            "Palavra-passe",
            type="password",
            key="password_login",
        )

        if st.button(
            "Entrar",
            type="primary",
        ):
            if not limpar_username(
                username_login
            ) or not password_login:
                st.warning("Preenche os dois campos.")
            else:
                r = fazer_login(
                    username_login,
                    password_login,
                )

                if (
                    r is not None
                    and r.status_code == 200
                ):
                    dados = r.json()
                    user = dados["user"]

                    aplicar_sessao(
                        dados,
                        nome_fallback=username_login,
                    )
                    cookies.save()
                    st.rerun()
                else:
                    st.error(
                        "Nome de utilizador ou "
                        "palavra-passe incorretos."
                    )

    with tab_criar:
        novo_username = st.text_input(
            "Nome de utilizador",
            key="novo_username",
        )
        nova_password = st.text_input(
            "Palavra-passe",
            type="password",
            key="nova_password",
        )
        repetir_password = st.text_input(
            "Repetir palavra-passe",
            type="password",
        )

        if st.button(
            "Criar conta",
            type="primary",
        ):
            if len(
                limpar_username(novo_username)
            ) < 3:
                st.warning(
                    "O nome deve ter pelo menos "
                    "3 caracteres."
                )
            elif len(nova_password) < 6:
                st.warning(
                    "A palavra-passe deve ter pelo "
                    "menos 6 caracteres."
                )
            elif nova_password != repetir_password:
                st.warning(
                    "As palavras-passe não são iguais."
                )
            else:
                r = criar_conta(
                    novo_username,
                    nova_password,
                )

                if (
                    r is not None
                    and r.status_code in [200, 201]
                ):
                    dados = r.json()

                    if dados.get("access_token"):
                        aplicar_sessao(
                            dados,
                            nome_fallback=novo_username.strip(),
                        )
                        cookies.save()
                        st.rerun()
                    else:
                        st.success(
                            "Conta criada. Agora faz login."
                        )
                else:
                    st.error(
                        "Não foi possível criar a conta."
                    )

    st.stop()


# =========================================================
# UTILIZADOR AUTENTICADO
# =========================================================

col_nome, col_sair = st.columns([5, 1])

with col_nome:
    st.success(
        f"👤 Olá, {st.session_state['nome']}!"
    )

with col_sair:
    if st.button("Sair"):
        terminar_sessao()


# O arranque da app não deve aguardar dezenas de pedidos a APIs.
# Atualização de resultados fica disponível sob ação explícita do utilizador.
with st.sidebar:
    st.caption("Resultados e desempenho")
    if st.button("🔄 Verificar resultados concluídos", key="atualizar_resultados_manual"):
        with st.spinner("A verificar resultados..."):
            try:
                n_atualizados = atualizar_resultados_automaticamente()
                st.success(f"{n_atualizados} previsões atualizadas.")
            except Exception as erro:
                st.error(f"Falha na verificação: {type(erro).__name__}.")
    with st.expander("🔎 Diagnóstico da última verificação"):
        diagnostico = st.session_state.get("diagnostico_resultados", {})
        if diagnostico:
            for chave, numero in diagnostico.items():
                st.write(f"{chave}: **{numero}**")
        else:
            st.caption("Carrega no botão acima para consultar os resultados.")
        for erro in st.session_state.get("erros_verificacao", []):
            st.warning(erro)

previsoes = carregar_previsoes()
# Palpites informais sem pontuação: guardar com a conta existente,
# mas não misturar com as classificações nem com o sistema de dificuldade.
palpites_fifa = [
    p for p in previsoes
    if p.get("fonte_api") == "fifa_recreativo"
    and str(p.get("user_id")) == str(st.session_state["user_id"])
]
previsoes = [p for p in previsoes if p.get("fonte_api") != "fifa_recreativo"]

minhas = [
    p for p in previsoes
    if str(p.get("user_id"))
    == str(st.session_state["user_id"])
]

# Aviso simples de novos resultados desde a última visita.
concluidas_agora = sum(1 for p in minhas if p.get("resultado") in ["Acertou", "Errou", "Anulada"])
try:
    concluidas_antes = int(cookies.get("concluidas_vistas") or 0)
except Exception:
    concluidas_antes = 0

if concluidas_agora > concluidas_antes and concluidas_antes > 0:
    st.info(
        f"✅ {concluidas_agora - concluidas_antes} das tuas previsões "
        "foram atualizadas desde a última visita."
    )

# Evita chamar o componente de cookies em todos os reruns.
if str(cookies.get("concluidas_vistas") or "") != str(concluidas_agora):
    cookies["concluidas_vistas"] = str(concluidas_agora)
    cookies.save()


# =========================================================
# TABS PRINCIPAIS
# =========================================================

PAGINAS = {
    "⚽ Prever": "tab_prever",
    "📋 Minhas previsões": "tab_minhas",
    "📊 Estatísticas": "tab_stats",
    "📜 Histórico": "tab_historico",
    "🏆 Ranking": "tab_ranking",
    "⚖️ Comparar": "tab_comparar",
    "👥 Perfis": "tab_perfis",
}

# Ao contrário de st.tabs, a navegação condicional só executa a página aberta.
pagina_ativa = st.radio(
    "Navegação",
    options=list(PAGINAS),
    index=0,
    horizontal=True,
    label_visibility="collapsed",
    key="pagina_ativa",
)



# =========================================================
# TAB — PREVER
# =========================================================

if pagina_ativa == "⚽ Prever":

    st.subheader("Nova previsão")

    modalidade = st.selectbox(
        "Modalidade",
        ["⚽ Futebol", "🎾 Ténis", "🥋 MMA/UFC"],
        key="modalidade_prever",
    )

    if modalidade == "🎾 Ténis":
        circuito = st.selectbox(
            "Circuito",
            ["ATP", "WTA"],
            key="circuito_tenis",
        )

        with st.spinner("A carregar encontros de ténis..."):
            jogos_tenis, erro_tenis, diag_tenis = buscar_jogos_tenis(circuito)

        if erro_tenis:
            if "limitar pedidos" in erro_tenis.lower():
                st.warning(
                    "⏳ A API Tennis está a receber pedidos demasiado depressa. "
                    "Espera alguns segundos e tenta novamente."
                )
            else:
                st.error(erro_tenis)
            jogos_tenis = []

        st.caption("A partir desta versão, as novas previsões de ténis usam uma única API. "
                   "As previsões antigas continuam no histórico e não são recalculadas automaticamente nesta migração.")
        with st.expander("🔧 Diagnóstico do calendário ATP/WTA"):
            st.json(diag_tenis)

        if not jogos_tenis and not erro_tenis:
            st.info(
                "Não encontrei encontros futuros de "
                f"{circuito} nos próximos 7 dias."
            )




        if not jogos_tenis:
            with st.expander("🔧 Diagnóstico ATP/WTA (sem mostrar a chave)"):
                st.json(diag_tenis)

        if jogos_tenis:
            indice_tenis = st.selectbox(
                "Escolhe o encontro",
                options=range(len(jogos_tenis)),
                format_func=lambda i: (
                    f"{'✅' if estado_previsao_tenis(jogos_tenis[i])[0] else '🔒'} "
                    f"{jogos_tenis[i]['data']} — "
                    f"{jogos_tenis[i]['jogo']} "
                    f"({jogos_tenis[i]['liga']})"
                ),
                key="indice_tenis_novo",
            )

            jogo = jogos_tenis[indice_tenis]
            previsao_aberta, aviso_horario = estado_previsao_tenis(jogo)
            if previsao_aberta:
                st.caption(f"✅ {aviso_horario}")
            else:
                st.warning(f"🔒 {aviso_horario}")
            st.caption("🕒 Horário previsto pela Tennis API; pode mudar conforme os encontros anteriores.")
            if "paris" in jogo.get("liga", "").lower():
                st.caption("O horário previsto de cada encontro deve ser confirmado na ordem de jogos oficial, não na hora de abertura da sessão.")
                st.markdown("[Consultar programação oficial do Rolex Paris Masters](https://tickets.rolexparismasters.com/en/programme-previsionnel)")

            existentes = [
                p for p in minhas
                if (
                    modalidade_previsao(p) == "Ténis"
                    and str(p.get("evento_id"))
                    == str(jogo["evento_id"])
                )
            ]

            tipos_tenis = [
                "tenis_vencedor",
                "tenis_total_sets",
                "tenis_jogador_set",
                "tenis_ambos_sets",
                "tenis_total_jogos",
            ]
            tipo = st.selectbox(
                "Tipo de previsão",
                tipos_tenis,
                format_func=lambda item: NOMES_TIPOS[item],
                key=f"tenis_tipo_{jogo['evento_id']}",
            )
            ja_tem = any(
                p.get("tipo_previsao") == tipo for p in existentes
            )
            opcoes = opcoes_tenis(tipo, jogo)
            label_valor = st.selectbox(
                "Escolha",
                list(opcoes.keys()),
                key=f"tenis_valor_{jogo['evento_id']}_{tipo}",
            )
            valor = opcoes[label_valor]

            confianca = st.select_slider(
                "Confiança",
                options=[1, 2, 3, 4, 5],
                value=3,
                key=f"tenis_conf_{jogo['evento_id']}",
            )

            dificuldade, multiplicador = (
                dificuldade_tenis(jogo, valor)
                if tipo == "tenis_vencedor"
                else dificuldade_tenis_extra(tipo, valor, jogo)
            )

            texto = label_valor
            if tipo == "tenis_ambos_sets":
                texto = "Ambos ganham pelo menos um set: " + valor
            if tipo == "tenis_total_jogos":
                st.caption("Jogos = games disputados em todos os sets. "
                           "Não inclui pontos individuais.")
            if tipo == "tenis_jogador_set":
                st.caption("Um set ou mais, não exatamente um set.")
            if tipo == "tenis_total_sets":
                st.caption("Número exato de sets de um encontro concluído.")

            st.info(
                f"🎯 {texto}\n\n"
                f"Dificuldade: **{dificuldade} ×{multiplicador:g}** • "
                f"Se acertar: **{formatar_pontos(confianca * multiplicador)} pontos** • "
                f"Se errar: **-{confianca} pontos**"
            )

            if ja_tem:
                st.warning("Já guardaste uma previsão desta categoria neste encontro.")

            if st.button(
                "Guardar previsão de ténis",
                type="primary",
                key=f"guardar_tenis_{jogo['evento_id']}",
                disabled=not previsao_aberta or ja_tem,
            ):
                aberto_agora, motivo_agora = estado_previsao_tenis(jogo)
                if not aberto_agora:
                    st.error(motivo_agora)
                elif ja_tem:
                    st.warning("Já tens uma previsão deste tipo neste encontro.")
                else:
                    equipa_previsao = (
                        jogo["casa"] if valor == "Jogador1"
                        else jogo["fora"] if valor == "Jogador2"
                        else None
                    )
                    registo = {
                        "user_id": st.session_state["user_id"],
                        "utilizador": st.session_state["nome"],
                        "modalidade": "Ténis",
                        "evento_id": jogo["evento_id"],
                        "match_id": None,
                        "fonte_api": "tennis_rapidapi_wta" if circuito == "WTA" else "tennis_rapidapi_atp",
                        "jogo": jogo["jogo"],
                        "casa": jogo["casa"],
                        "fora": jogo["fora"],
                        "liga": jogo["liga"],
                        "data": jogo["data"],
                        "previsao": texto,
                        "tipo_previsao": tipo,
                        "valor_previsao": valor,
                        "equipa_previsao": equipa_previsao,
                        "confianca": confianca,
                        "dificuldade": dificuldade,
                        "multiplicador": multiplicador,
                        "placar": "",
                        "resultado": "Pendente",
                        "resultado_real": None,
                    }
                    r = guardar_previsao(registo)
                    if r is not None and r.status_code in [200, 201]:
                        st.success("✅ Previsão de ténis guardada!")
                        st.rerun()
                    else:
                        st.error("Não foi possível guardar a previsão de ténis.")
                        if r is not None:
                            try:
                                detalhe = r.json()
                                codigo = detalhe.get("code", "") if isinstance(detalhe, dict) else ""
                                mensagem = detalhe.get("message", "") if isinstance(detalhe, dict) else ""
                                st.warning(f"Erro {r.status_code} ({codigo}): {mensagem[:300]}")
                            except Exception:
                                st.warning(f"Erro HTTP {r.status_code}. Consulta os logs do Streamlit.")

    elif modalidade == "🥋 MMA/UFC":
        with st.spinner("A carregar o próximo card UFC..."):
            lutas_mma, erro_mma = buscar_lutas_mma()

        if erro_mma:
            st.error(erro_mma)
            lutas_mma = []

        if not lutas_mma and not erro_mma:
            st.info(
                "Não encontrei lutas UFC futuras "
                "nos próximos 60 dias."
            )

        if lutas_mma:
            indice_mma = st.selectbox(
                "Escolhe a luta",
                options=range(len(lutas_mma)),
                format_func=lambda i: (
                    f"{'⭐ ' if lutas_mma[i].get('is_main') else ''}"
                    f"{'🏆 ' if lutas_mma[i].get('is_title') else ''}"
                    f"{lutas_mma[i]['data']} — "
                    f"{lutas_mma[i]['jogo']} "
                    f"({lutas_mma[i]['categoria']})"
                ),
                key="indice_mma_novo",
            )

            luta = lutas_mma[indice_mma]

            etiquetas = []
            if luta.get("is_main"):
                etiquetas.append("⭐ Main Event")
            if luta.get("is_title"):
                etiquetas.append("🏆 Luta de título")

            if etiquetas:
                st.markdown(" • ".join(etiquetas))

            st.caption(
                f"🥋 {luta.get('categoria') or 'Categoria não indicada'}"
            )

            col_mma_a, col_mma_b = st.columns(2)

            with col_mma_a:
                st.markdown(f"**{luta['casa']}**")
                st.write(
                    f"Ranking: {texto_rank_mma(luta.get('rank_casa'))}"
                )
                st.caption(
                    texto_streak_mma(luta.get("streak_casa"))
                )

            with col_mma_b:
                st.markdown(f"**{luta['fora']}**")
                st.write(
                    f"Ranking: {texto_rank_mma(luta.get('rank_fora'))}"
                )
                st.caption(
                    texto_streak_mma(luta.get("streak_fora"))
                )

            existentes_mma = [
                p for p in minhas
                if (
                    modalidade_previsao(p) == "MMA"
                    and str(p.get("evento_id"))
                    == str(luta["evento_id"])
                )
            ]

            tipo_mma = st.selectbox(
                "Tipo de previsão",
                ["mma_vencedor", "mma_round_final", "mma_chega_round"],
                format_func=lambda chave: NOMES_TIPOS[chave],
                key=f"tipo_mma_{luta['evento_id']}",
            )
            ja_tem_mma = any(
                p.get("tipo_previsao") == tipo_mma
                for p in existentes_mma
            )
            opcoes_mma = opcoes_para_tipo(tipo_mma, luta)
            label_mma = st.selectbox(
                "Escolha",
                list(opcoes_mma.keys()),
                key=f"mma_valor_{luta['evento_id']}_{tipo_mma}",
            )
            valor_mma = opcoes_mma[label_mma]
            if tipo_mma != "mma_vencedor":
                st.caption(
                    "O round final inclui uma vitória por decisão no último round. "
                    "A correção só ocorre quando a API confirma o round."
                )
            if ja_tem_mma:
                st.warning("Já tens uma previsão deste tipo nesta luta.")

            confianca_mma = st.select_slider(
                "Confiança",
                options=[1, 2, 3, 4, 5],
                value=3,
                key=f"mma_conf_{luta['evento_id']}",
            )

            dificuldade_mma_nome, multiplicador_mma = (
                dificuldade_mma(luta, valor_mma)
                if tipo_mma == "mma_vencedor"
                else dificuldade_round(tipo_mma, valor_mma, luta)
            )

            texto_mma = texto_previsao(
                tipo_mma,
                valor_mma,
                luta,
            )

            st.info(
                f"🥋 {texto_mma}\n\n"
                f"Dificuldade: **{dificuldade_mma_nome} "
                f"×{multiplicador_mma:g}** • "
                f"Se acertar: **"
                f"{formatar_pontos(confianca_mma * multiplicador_mma)} "
                f"pontos** • "
                f"Se errar: **-{confianca_mma} pontos**\n\n"
                f"_Dificuldade estimada para o jogo de pontos._"
            )

            if st.button(
                "Guardar previsão de MMA",
                type="primary",
                key=f"guardar_mma_{luta['evento_id']}",
                disabled=ja_tem_mma,
            ):
                if jogo_comecou(luta):
                    st.error("A luta já começou.")
                elif ja_tem_mma:
                    st.warning(
                        "Já tens uma previsão para esta luta."
                    )
                else:
                    lutador_previsto = (
                        luta["casa"] if valor_mma == "Lutador1"
                        else luta["fora"] if valor_mma == "Lutador2"
                        else None
                    )

                    registo_mma = {
                        "user_id":
                            st.session_state["user_id"],
                        "utilizador":
                            st.session_state["nome"],
                        "modalidade":
                            "MMA",
                        "evento_id":
                            luta["evento_id"],
                        "match_id":
                            None,
                        "fonte_api":
                            "ufcalendar",
                        "jogo":
                            luta["jogo"],
                        "casa":
                            luta["casa"],
                        "fora":
                            luta["fora"],
                        "liga":
                            luta["liga"],
                        "data":
                            luta["data"],
                        "previsao":
                            texto_mma,
                        "tipo_previsao":
                            tipo_mma,
                        "valor_previsao":
                            valor_mma,
                        "equipa_previsao":
                            lutador_previsto,
                        "confianca":
                            confianca_mma,
                        "dificuldade":
                            dificuldade_mma_nome,
                        "multiplicador":
                            multiplicador_mma,
                        "placar":
                            "",
                        "resultado":
                            "Pendente",
                        "resultado_real":
                            None,
                    }

                    r = guardar_previsao(registo_mma)

                    if (
                        r is not None
                        and r.status_code in [200, 201]
                    ):
                        st.success(
                            "✅ Previsão de MMA guardada!"
                        )
                        st.rerun()
                    else:
                        st.error(
                            "Não foi possível guardar."
                        )
                        if r is not None:
                            st.code(r.text)


    else:
        liga = st.selectbox(
            "Competição",
            list(LIGAS.keys()),
            key="liga_prever",
        )

        # Os jogos são carregados automaticamente quando a competição muda.
        with st.spinner("A carregar jogos..."):
            jogos, erro = buscar_jogos(liga)
            classificacao_atual = buscar_classificacao(liga)
            perfil_golos_atual = buscar_perfil_golos_liga(liga)

        st.session_state["classificacao"] = classificacao_atual
        st.session_state["perfil_golos"] = perfil_golos_atual

        if liga == "Taça Intercontinental FIFA":
            st.caption("Calendário FIFA de reserva. Resultados automáticos ainda indisponíveis.")
            with st.expander("Calendário e resultados oficiais"):
                st.markdown("[Consultar a competição na FIFA](https://www.fifa.com/pt/tournaments/mens/intercontinentalcup/2026/)")
                if st.checkbox("Carregar marcadores publicados", key="intercontinental_marcadores_publicos"):
                    from calendario_intercontinental import mostrar_calendario
                    mostrar_calendario()
            if erro:
                st.warning(erro)
        elif erro:
            st.error(erro)
            jogos = []

        if not jogos and not erro:
            st.info(
                "Não encontrei jogos futuros desta competição "
                "nos próximos 45 dias."
            )

        if jogos:
            indice_jogo = st.selectbox(
                "Escolhe o jogo",
                options=range(len(jogos)),
                format_func=lambda i: (
                    f"{jogos[i]['data']} — "
                    f"{jogos[i]['jogo']}"
                ),
                key="indice_jogo_novo",
            )

            jogo = jogos[indice_jogo]
            if jogo.get("calendario_reserva"):
                st.warning(
                    "Calendário confirmado pela FIFA. A ESPN está indisponível "
                    "neste servidor; os resultados podem não ser atualizados "
                    "automaticamente até haver uma fonte acessível."
                )
            bloqueado = jogo_comecou(jogo)

            fonte_jogo = jogo.get(
                "fonte_api",
                fonte_api_liga(jogo["liga"]),
            )

            recreativo = fonte_jogo == "fifa_recreativo"
            existentes = [
                p for p in (palpites_fifa if recreativo else minhas)
                if (
                    str(p.get("match_id"))
                    == str(jogo["match_id"])
                    and (
                        p.get("fonte_api")
                        or (
                            "rapidapi_brasileirao"
                            if p.get("liga") == "Brasileirão Série A"
                            else "football_data"
                        )
                    )
                    == fonte_jogo
                )
            ]

            tipos_ja_feitos = {
                p.get("tipo_previsao")
                for p in existentes
            }

            st.caption(
                f"{len(existentes)} previsões já feitas "
                f"neste jogo."
            )

            if tipos_ja_feitos:
                st.write(
                    "**Já preenchidos:** "
                    + ", ".join(
                        categoria_estatistica(t)
                        for t in tipos_ja_feitos
                        if t
                    )
                )

            if bloqueado:
                st.error(
                    "🔒 O jogo já começou. "
                    "As previsões estão fechadas."
                )
            else:
                tipos_ui = {
                    "Resultado do jogo": "resultado",
                    "Dupla possibilidade": "dupla_possibilidade",
                    f"Handicap do {jogo['casa']}": "handicap_casa",
                    f"Handicap do {jogo['fora']}": "handicap_fora",
                    "Golos — tempo regulamentar":
                        "golos_tempo_regulamentar",
                    "Golos — 1.ª parte":
                        "golos_intervalo",
                    "Golos — 2.ª parte":
                        "golos_segunda_parte",
                    f"Golos do {jogo['casa']}":
                        "golos_equipa_casa",
                    f"Golos do {jogo['fora']}":
                        "golos_equipa_fora",
                    f"Golos do {jogo['casa']} — 1.ª parte":
                        "golos_equipa_casa_intervalo",
                    f"Golos do {jogo['fora']} — 1.ª parte":
                        "golos_equipa_fora_intervalo",
                    f"Golos do {jogo['casa']} — 2.ª parte":
                        "golos_equipa_casa_segunda_parte",
                    f"Golos do {jogo['fora']} — 2.ª parte":
                        "golos_equipa_fora_segunda_parte",
                    "Ambas as equipas marcam":
                        "ambas_marcam",
                }
                if recreativo:
                    tipos_ui = {"Resultado do jogo": "resultado"}
                if fonte_jogo == "espn_intercontinental":
                    # ESPN não garante resultados parciais em todos os encontros.
                    tipos_ui.pop("Golos — 1.ª parte", None)
                    tipos_ui.pop("Golos — 2.ª parte", None)
                    tipos_ui = {k: v for k, v in tipos_ui.items() if v not in TIPOS_GOLOS_PARTES}
                if fonte_jogo == "football_data":
                    tipos_ui.update({
                        "Remates — total": "remates_total",
                        "Remates à baliza — total": "remates_baliza",
                        "Cantos — total": "cantos_total",
                    })
                    tipos_equipa = {
                        f"Remates do {jogo['casa']}": "remates_equipa_casa",
                        f"Remates do {jogo['fora']}": "remates_equipa_fora",
                        f"Remates à baliza do {jogo['casa']}": "remates_baliza_equipa_casa",
                        f"Remates à baliza do {jogo['fora']}": "remates_baliza_equipa_fora",
                    }
                    tipos_ui.update({
                        label: tipo for label, tipo in tipos_equipa.items()
                        if tipo in EQUIPAS_ESTATISTICA
                    })

                label_tipo = st.selectbox(
                    "Tipo de previsão",
                    list(tipos_ui.keys()),
                    key=f"tipo_{jogo['match_id']}",
                )

                tipo = tipos_ui[label_tipo]
                opcoes = opcoes_para_tipo(
                    tipo,
                    jogo,
                )
                if tipo in TIPOS_HANDICAP:
                    st.caption("O handicap soma ou retira golos à equipa escolhida. Acertas se a equipa vencer após o ajuste, nos 90 minutos mais compensação. Se o placar ajustado empatar numa linha inteira, a previsão é anulada (0 pontos).")
                if tipo in TIPOS_GOLOS_PARTES:
                    st.caption("Contam apenas os golos da equipa na parte escolhida, incluindo compensação. Sem placar parcial confirmado, fica pendente.")
                if tipo in TIPOS_ESTATISTICA:
                    st.caption(
                        "Se faltarem dados na API, o site consulta o arquivo complementar. "
                        "Sem estatísticas finais confirmadas, a previsão fica pendente."
                    )
                    st.caption("Fonte complementar: [open-matchday](https://github.com/oladeeayo/open-matchday) — dados não comerciais, sujeitos a atraso.")

                label_valor = st.selectbox(
                    "Escolha",
                    list(opcoes.keys()),
                    key=(
                        f"valor_{jogo['match_id']}_"
                        f"{tipo}"
                    ),
                )

                valor = opcoes[label_valor]

                if recreativo:
                    confianca, dificuldade, multiplicador = 0, "Sem pontuação", 1
                    texto = texto_previsao(tipo, valor, jogo)
                    st.info(f"🎯 {texto}")
                    st.caption("Palpite recreativo, sem pontos em risco.")
                else:
                    confianca = st.select_slider(
                        "Confiança",
                        options=[1, 2, 3, 4, 5],
                        value=3,
                        key=(
                            f"confianca_{jogo['match_id']}"
                        ),
                    )

                    texto = texto_previsao(
                        tipo,
                        valor,
                        jogo,
                    )

                    posicoes = st.session_state.get("classificacao", {})
                    perfis_golos = st.session_state.get("perfil_golos", {})

                    dificuldade, multiplicador = dificuldade_previsao(
                        tipo,
                        valor,
                        jogo,
                        posicoes,
                        perfis_golos,
                    )

                    st.info(
                        f"🎯 {texto}\n\n"
                        f"Dificuldade: **{dificuldade} ×{multiplicador:g}** • "
                        f"Se acertar: **{formatar_pontos(confianca * multiplicador)} pontos** • "
                        f"Se errar: **-{confianca} pontos**"
                    )

                previsao_guardada = tipo in tipos_ja_feitos
                if st.button(
                    "Previsão guardada" if previsao_guardada else "Guardar previsão",
                    type="secondary" if previsao_guardada else "primary",
                    disabled=previsao_guardada,
                    key=(
                        f"guardar_{jogo['match_id']}"
                    ),
                ):
                    if jogo_comecou(jogo):
                        st.error(
                            "O jogo já começou."
                        )
                    elif tipo in tipos_ja_feitos:
                        st.warning(
                            "Já tens uma previsão "
                            "deste tipo neste jogo."
                        )
                    else:
                        contradicao, mensagem = (
                            verificar_contradicao(
                                existentes,
                                tipo,
                                valor,
                            )
                        )

                        if contradicao:
                            st.warning(
                                f"⚠️ {mensagem}"
                            )
                        else:
                            equipa_previsao = None
                            if EQUIPAS_GOLOS.get(tipo) == "home" or EQUIPAS_ESTATISTICA.get(tipo) == "home" or TIPOS_HANDICAP.get(tipo) == "home":
                                equipa_previsao = jogo["casa"]
                            elif EQUIPAS_GOLOS.get(tipo) == "away" or EQUIPAS_ESTATISTICA.get(tipo) == "away" or TIPOS_HANDICAP.get(tipo) == "away":
                                equipa_previsao = jogo["fora"]

                            registo = {
                                "user_id":
                                    st.session_state[
                                        "user_id"
                                    ],
                                "utilizador":
                                    st.session_state["nome"],
                                "match_id":
                                    jogo["match_id"],
                                "evento_id":
                                    jogo.get("evento_id"),
                                "fonte_api":
                                    jogo.get(
                                        "fonte_api",
                                        fonte_api_liga(jogo["liga"]),
                                    ),
                                "jogo":
                                    jogo["jogo"],
                                "casa":
                                    jogo["casa"],
                                "fora":
                                    jogo["fora"],
                                "liga":
                                    jogo["liga"],
                                "data":
                                    jogo["data"],
                                "previsao":
                                    texto,
                                "tipo_previsao":
                                    tipo,
                                "valor_previsao":
                                    valor,
                                "equipa_previsao":
                                    equipa_previsao,
                                "confianca":
                                    confianca,
                                "dificuldade":
                                    dificuldade,
                                "multiplicador":
                                    multiplicador,
                                "placar":
                                    "",
                                "resultado":
                                    "Pendente",
                                "resultado_real":
                                    None,
                            }

                            r = guardar_previsao(
                                registo
                            )

                            if (
                                r is not None
                                and r.status_code
                                in [200, 201]
                            ):
                                st.success(
                                    "✅ Previsão guardada!"
                                )
                                st.rerun()
                            else:
                                st.error(
                                    "Não foi possível guardar."
                                )
                                if r is not None:
                                    st.code(r.text)


# =========================================================
# TAB — MINHAS PREVISÕES
# =========================================================

if pagina_ativa == "📋 Minhas previsões":

    if palpites_fifa:
        st.subheader("Palpites da Taça Intercontinental")
        st.table([
            {"Jogo": p.get("jogo"), "Data": p.get("data"),
             "Previsão": p.get("previsao")}
            for p in palpites_fifa
        ])
        st.caption("Palpites sem pontuação. Consulta o resultado oficial no calendário da competição.")

    st.subheader("Filtros")

    ligas_filtro = sorted({
        p.get("liga")
        for p in minhas
        if p.get("liga")
    })

    tipos_filtro = sorted({
        categoria_estatistica(
            p.get("tipo_previsao")
        )
        for p in minhas
        if p.get("tipo_previsao")
    })

    c0, c1, c2, c3, c4 = st.columns(5)

    with c0:
        filtro_modalidade = st.selectbox(
            "Modalidade",
            ["Todas", "Futebol", "Ténis", "MMA"],
            key="filtro_modalidade_minhas",
        )

    with c1:
        filtro_liga = st.selectbox(
            "Liga",
            ["Todas"] + ligas_filtro,
        )

    with c2:
        filtro_tipo = st.selectbox(
            "Tipo",
            ["Todos"] + tipos_filtro,
        )

    with c3:
        filtro_estado = st.selectbox(
            "Estado",
            [
                "Todos",
                "Pendente",
                "Acertou",
                "Errou",
                "Anulada",
            ],
        )

    with c4:
        filtro_periodo = st.selectbox(
            "Período",
            [
                "Tudo",
                "Últimos 7 dias",
                "Últimos 30 dias",
            ],
        )

    filtradas = []

    agora = datetime.now(TZ)

    for p in minhas:
        if (
            filtro_modalidade != "Todas"
            and modalidade_previsao(p) != filtro_modalidade
        ):
            continue

        if (
            filtro_liga != "Todas"
            and p.get("liga") != filtro_liga
        ):
            continue

        if (
            filtro_tipo != "Todos"
            and categoria_estatistica(
                p.get("tipo_previsao")
            ) != filtro_tipo
        ):
            continue

        if (
            filtro_estado != "Todos"
            and p.get(
                "resultado",
                "Pendente",
            ) != filtro_estado
        ):
            continue

        criado = parse_created_at(
            p.get("created_at")
        )

        if (
            filtro_periodo == "Últimos 7 dias"
            and criado
            and criado < agora - timedelta(days=7)
        ):
            continue

        if (
            filtro_periodo == "Últimos 30 dias"
            and criado
            and criado < agora - timedelta(days=30)
        ):
            continue

        filtradas.append(p)

    if not filtradas:
        st.info(
            "Nenhuma previsão com estes filtros."
        )
    else:
        grupos = defaultdict(list)

        for p in filtradas:
            grupos[chave_evento(p)].append(p)

        for chave_jogo, lista in grupos.items():
            primeira = lista[0]

            titulo = (
                f"{primeira.get('jogo', '')} "
                f"({len(lista)} previsões)"
            )

            with st.expander(titulo):
                st.caption(
                    f"{primeira.get('liga', '')} • "
                    f"{primeira.get('data', '')}"
                )

                for p in lista:
                    estado = p.get(
                        "resultado",
                        "Pendente",
                    )

                    icone = {
                        "Acertou": "✅",
                        "Errou": "❌",
                        "Pendente": "⏳",
                        "Anulada": "⚪",
                    }.get(estado, "⏳")

                    st.write(
                        f"### {icone} "
                        f"{categoria_estatistica(p.get('tipo_previsao'))}"
                    )

                    st.write(
                        "**Previsão:**",
                        p.get("previsao", ""),
                    )

                    st.write(
                        "**Confiança:**",
                        f"{p.get('confianca', '')}/5",
                    )
                    st.write(
                        "**Dificuldade:**",
                        f"{p.get('dificuldade', 'Fácil')} ×{float(p.get('multiplicador', 1) or 1):g}",
                    )

                    if estado == "Anulada":
                        st.caption("Previsão anulada — 0 pontos.")
                    if p.get("tipo_previsao") in TIPOS_HANDICAP and p.get("resultado_real"):
                        st.write("**Resultado com handicap:**", p["resultado_real"])
                    if estado != "Pendente":
                        st.write(
                            "**Pontos:**",
                            formatar_pontos(calcular_pontos(p)),
                        )

                    if p.get("placar"):
                        st.write(
                            "**Placar final:**",
                            p.get("placar"),
                        )

                    if not jogo_comecou(p):
                        col_editar, col_apagar = (
                            st.columns(2)
                        )

                        with col_editar:
                            with st.popover(
                                "✏️ Editar"
                            ):
                                opcoes = opcoes_para_tipo(
                                    p.get(
                                        "tipo_previsao"
                                    ),
                                    p,
                                )

                                labels = list(
                                    opcoes.keys()
                                )

                                atual_valor = p.get(
                                    "valor_previsao"
                                )

                                atual_label = next(
                                    (
                                        k
                                        for k, v
                                        in opcoes.items()
                                        if v == atual_valor
                                    ),
                                    labels[0]
                                    if labels
                                    else "",
                                )

                                novo_label = st.selectbox(
                                    "Nova previsão",
                                    labels,
                                    index=(
                                        labels.index(
                                            atual_label
                                        )
                                        if atual_label
                                        in labels
                                        else 0
                                    ),
                                    key=(
                                        f"edit_val_"
                                        f"{p['id']}"
                                    ),
                                )

                                nova_conf = st.select_slider(
                                    "Nova confiança",
                                    options=[
                                        1, 2, 3, 4, 5
                                    ],
                                    value=int(
                                        p.get(
                                            "confianca",
                                            3,
                                        ) or 3
                                    ),
                                    key=(
                                        f"edit_conf_"
                                        f"{p['id']}"
                                    ),
                                )

                                if st.button(
                                    "Guardar alterações",
                                    key=(
                                        f"confirm_edit_"
                                        f"{p['id']}"
                                    ),
                                ):
                                    if jogo_comecou(p):
                                        st.error(
                                            "O jogo já começou."
                                        )
                                    else:
                                        novo_valor = (
                                            opcoes[
                                                novo_label
                                            ]
                                        )

                                        outros = [
                                            x for x in minhas
                                            if (
                                                str(
                                                    x.get(
                                                        "match_id"
                                                    )
                                                )
                                                ==
                                                str(
                                                    p.get(
                                                        "match_id"
                                                    )
                                                )
                                                and
                                                x.get("id")
                                                != p.get("id")
                                            )
                                        ]

                                        contradicao, msg = (
                                            verificar_contradicao(
                                                outros,
                                                p.get(
                                                    "tipo_previsao"
                                                ),
                                                novo_valor,
                                            )
                                        )

                                        if contradicao:
                                            st.warning(msg)
                                        else:
                                            novo_texto = (
                                                texto_previsao(
                                                    p.get(
                                                        "tipo_previsao"
                                                    ),
                                                    novo_valor,
                                                    p,
                                                )
                                            )

                                            r = (
                                                atualizar_previsao_utilizador(
                                                    p["id"],
                                                    {
                                                        "valor_previsao":
                                                            novo_valor,
                                                        "previsao":
                                                            novo_texto,
                                                        "confianca":
                                                            nova_conf,
                                                    },
                                                )
                                            )

                                            if (
                                                r is not None
                                                and r.status_code
                                                in [200, 204]
                                            ):
                                                st.success(
                                                    "Alterado."
                                                )
                                                st.rerun()
                                            else:
                                                st.error(
                                                    "Não foi possível editar."
                                                )

                        with col_apagar:
                            if st.button(
                                "🗑️ Apagar",
                                key=(
                                    f"apagar_{p['id']}"
                                ),
                            ):
                                if jogo_comecou(p):
                                    st.error(
                                        "O jogo já começou."
                                    )
                                else:
                                    r = (
                                        apagar_previsao_utilizador(
                                            p["id"]
                                        )
                                    )
                                    if (
                                        r is not None
                                        and r.status_code
                                        in [200, 204]
                                    ):
                                        st.success(
                                            "Previsão apagada."
                                        )
                                        st.rerun()
                                    else:
                                        st.error(
                                            "Não foi possível apagar."
                                        )
                    else:
                        st.caption(
                            "🔒 Previsão fechada."
                        )

                    st.divider()


# =========================================================
# TAB — ESTATÍSTICAS
# =========================================================

if pagina_ativa == "📊 Estatísticas":
    mostrar_estatisticas_completas(minhas, prefixo="minhas")


# =========================================================
# TAB — HISTÓRICO DOS ÚLTIMOS 7 DIAS
# =========================================================

if pagina_ativa == "📜 Histórico":
    st.subheader("📜 Histórico dos últimos 7 dias")
    st.caption("Todos podem consultar o histórico recente dos participantes.")

    nomes_historico = sorted({
        p.get("utilizador")
        for p in previsoes
        if p.get("utilizador")
    })

    if not nomes_historico:
        st.info("Ainda não existem previsões no histórico.")
    else:
        nome_historico = st.selectbox(
            "Escolhe um utilizador",
            nomes_historico,
            key="historico_utilizador",
        )

        agora = datetime.now(TZ)
        inicio = agora - timedelta(days=7)

        historico_recente = []
        for p in previsoes:
            if p.get("utilizador") != nome_historico:
                continue

            # As previsões dos outros só ficam visíveis depois do início do jogo.
            if (
                str(p.get("user_id")) != str(st.session_state["user_id"])
                and not jogo_comecou(p)
            ):
                continue

            data_jogo = parse_data_jogo(p.get("data"))
            if data_jogo and inicio <= data_jogo <= agora:
                historico_recente.append(p)

        historico_recente.sort(
            key=lambda p: parse_data_jogo(p.get("data"))
            or datetime.min.replace(tzinfo=TZ),
            reverse=True,
        )

        if not historico_recente:
            st.info("Este utilizador não tem jogos previstos nos últimos 7 dias.")
        else:
            resumo = estatisticas_basicas(historico_recente)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Previsões", resumo["total"])
            c2.metric("Acertos", resumo["acertos"])
            c3.metric("Taxa", f"{resumo['taxa']:.1f}%")
            c4.metric("Pontos", formatar_pontos(resumo["pontos"]))

            grupos_hist = defaultdict(list)
            for p in historico_recente:
                grupos_hist[chave_evento(p)].append(p)

            for _, lista in grupos_hist.items():
                primeira = lista[0]
                with st.expander(
                    f"{primeira.get('data', '')} — {primeira.get('jogo', '')}"
                ):
                    st.caption(primeira.get("liga", ""))

                    for p in lista:
                        estado = p.get("resultado", "Pendente")
                        icone = {
                            "Acertou": "✅",
                            "Errou": "❌",
                            "Pendente": "⏳",
                            "Anulada": "⚪",
                        }.get(estado, "⏳")

                        st.write(
                            f"**{icone} {categoria_estatistica(p.get('tipo_previsao'))}**"
                        )
                        st.write(f"Previsão: {p.get('previsao', '')}")
                        st.write(f"Confiança: {p.get('confianca', '')}/5")
                        st.write(
                            f"Dificuldade: {p.get('dificuldade', 'Fácil')} "
                            f"×{float(p.get('multiplicador', 1) or 1):g}"
                        )
                        st.write(f"Resultado: {estado}")
                        if p.get("tipo_previsao") in TIPOS_HANDICAP and p.get("resultado_real"):
                            st.write(p["resultado_real"])
                        if estado != "Pendente":
                            st.write(f"Pontos: {formatar_pontos(calcular_pontos(p))}")
                        if p.get("placar"):
                            st.write(f"Placar: {p.get('placar')}")
                        st.divider()


# =========================================================
# TAB — RANKING
# =========================================================

if pagina_ativa == "🏆 Ranking":
    modalidade_ranking = st.radio(
        "Modalidade",
        ["Geral", "Futebol", "Ténis", "MMA"],
        horizontal=True,
        key="modalidade_ranking",
    )

    periodo_ranking = st.radio(
        "Período",
        ["Total", "Esta semana", "Este mês"],
        horizontal=True,
        key="periodo_ranking",
    )

    previsoes_ranking = filtrar_periodo(
        previsoes,
        periodo_ranking,
    )

    if modalidade_ranking != "Geral":
        previsoes_ranking = [
            p for p in previsoes_ranking
            if modalidade_previsao(p) == modalidade_ranking
        ]

    grupos_amigos = defaultdict(list)
    for p in previsoes_ranking:
        grupos_amigos[p.get("utilizador", "Sem nome")].append(p)

    elegiveis = []
    insuficientes = []

    for nome, itens in grupos_amigos.items():
        e = estatisticas_basicas(itens)
        linha = {"nome": nome, **e}
        if e["concluidas"] >= MINIMO_RANKING_PRECISAO:
            elegiveis.append(linha)
        else:
            insuficientes.append(linha)

    elegiveis.sort(
        key=lambda x: (x["taxa"], x["concluidas"], x["acertos"]),
        reverse=True,
    )
    insuficientes.sort(
        key=lambda x: (x["taxa"], x["concluidas"]),
        reverse=True,
    )

    st.subheader("🏆 Ranking por precisão")
    tabela_precisao = []

    for pos, pessoa in enumerate(elegiveis, start=1):
        tabela_precisao.append({
            "Posição": pos,
            "Utilizador": pessoa["nome"],
            "Precisão": f"{pessoa['taxa']:.1f}%",
            "Acertos": pessoa["acertos"],
            "Concluídas": pessoa["concluidas"],
            "Estado": "Ranking",
        })

    for pessoa in insuficientes:
        tabela_precisao.append({
            "Posição": "—",
            "Utilizador": pessoa["nome"],
            "Precisão": f"{pessoa['taxa']:.1f}%",
            "Acertos": pessoa["acertos"],
            "Concluídas": pessoa["concluidas"],
            "Estado": f"Amostra insuficiente (<{MINIMO_RANKING_PRECISAO})",
        })

    if tabela_precisao:
        st.dataframe(
            tabela_precisao,
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("Ainda não existem previsões concluídas.")

    st.subheader("⭐ Ranking por pontos")
    ranking_pontos = []

    for nome, itens in grupos_amigos.items():
        e = estatisticas_basicas(itens)
        ranking_pontos.append({"nome": nome, **e})

    ranking_pontos.sort(
        key=lambda x: (x["pontos"], x["acertos"], x["taxa"]),
        reverse=True,
    )

    tabela_pontos = []
    for pos, pessoa in enumerate(ranking_pontos, start=1):
        tabela_pontos.append({
            "Posição": pos,
            "Utilizador": pessoa["nome"],
            "Pontos": pessoa["pontos"],
            "Acertos": pessoa["acertos"],
            "Erros": pessoa["erros"],
        })

    if tabela_pontos:
        st.dataframe(
            tabela_pontos,
            hide_index=True,
            use_container_width=True,
        )

    st.subheader("🌟 Melhor previsão da semana")
    semana = filtrar_periodo(previsoes, "Esta semana")
    if modalidade_ranking != "Geral":
        semana = [
            p for p in semana
            if modalidade_previsao(p) == modalidade_ranking
        ]
    acertos_semana = [p for p in semana if p.get("resultado") == "Acertou"]
    if acertos_semana:
        melhor_prev = max(
            acertos_semana,
            key=lambda p: (
                float(p.get("multiplicador", 1) or 1),
                int(p.get("confianca", 0) or 0),
            ),
        )
        st.success(
            f"{melhor_prev.get('utilizador')} — {melhor_prev.get('previsao')} • "
            f"{melhor_prev.get('dificuldade', 'Fácil')} "
            f"×{float(melhor_prev.get('multiplicador', 1) or 1):g} • "
            f"{formatar_pontos(calcular_pontos(melhor_prev))} pontos"
        )
    else:
        st.info("Ainda não há previsões certas esta semana.")

    st.subheader("🥇 Melhor por categoria")

    categorias = sorted({
        categoria_estatistica(p.get("tipo_previsao"))
        for p in previsoes
        if p.get("tipo_previsao")
    })

    linhas_categoria = []
    for categoria in categorias:
        melhor = None

        for nome, itens in grupos_amigos.items():
            filtrados = [
                p for p in itens
                if categoria_estatistica(p.get("tipo_previsao")) == categoria
            ]
            e = estatisticas_basicas(filtrados)
            if e["concluidas"] == 0:
                continue

            candidato = (e["taxa"], e["concluidas"], nome)
            if melhor is None or candidato > melhor:
                melhor = candidato

        if melhor:
            linhas_categoria.append({
                "Categoria": categoria,
                "Melhor": melhor[2],
                "Taxa": f"{melhor[0]:.1f}%",
                "Concluídas": melhor[1],
            })

    if linhas_categoria:
        st.dataframe(
            linhas_categoria,
            hide_index=True,
            use_container_width=True,
        )


# =========================================================
# TAB — COMPARAR E CONSENSO
# =========================================================

if pagina_ativa == "⚖️ Comparar":
    nomes_comparar = sorted({
        p.get("utilizador") for p in previsoes if p.get("utilizador")
    })

    st.subheader("⚖️ Comparar utilizadores")
    if len(nomes_comparar) < 2:
        st.info("São necessários pelo menos dois utilizadores.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            nome_a = st.selectbox("Utilizador A", nomes_comparar, key="comp_a")
        with c2:
            opcoes_b = [n for n in nomes_comparar if n != nome_a]
            nome_b = st.selectbox("Utilizador B", opcoes_b, key="comp_b")

        a = [p for p in previsoes if p.get("utilizador") == nome_a]
        b = [p for p in previsoes if p.get("utilizador") == nome_b]
        ea = estatisticas_basicas(a)
        eb = estatisticas_basicas(b)
        sa, ma = sequencias(a)
        sb, mb = sequencias(b)

        st.dataframe([
            {"Métrica": "Precisão", nome_a: f"{ea['taxa']:.1f}%", nome_b: f"{eb['taxa']:.1f}%"},
            {"Métrica": "Pontos", nome_a: formatar_pontos(ea['pontos']), nome_b: formatar_pontos(eb['pontos'])},
            {"Métrica": "Concluídas", nome_a: ea['concluidas'], nome_b: eb['concluidas']},
            {"Métrica": "Melhor liga", nome_a: melhor_liga(a), nome_b: melhor_liga(b)},
            {"Métrica": "Melhor tipo", nome_a: melhor_categoria(a), nome_b: melhor_categoria(b)},
            {"Métrica": "Sequência atual", nome_a: sa, nome_b: sb},
            {"Métrica": "Melhor sequência", nome_a: ma, nome_b: mb},
        ], hide_index=True, use_container_width=True)

    st.divider()
    st.subheader("🤝 Consenso entre amigos")
    jogos_comecados = {}
    for p in previsoes:
        if jogo_comecou(p):
            jogos_comecados[p.get("match_id")] = p

    if not jogos_comecados:
        st.info("Ainda não há jogos começados com previsões.")
    else:
        ids = list(jogos_comecados.keys())
        id_escolhido = st.selectbox(
            "Jogo",
            ids,
            format_func=lambda mid: f"{jogos_comecados[mid].get('data', '')} — {jogos_comecados[mid].get('jogo', '')}",
            key="consenso_jogo",
        )
        itens = [p for p in previsoes if p.get("match_id") == id_escolhido]
        contagem = defaultdict(int)
        for p in itens:
            contagem[p.get("previsao", "Sem descrição")] += 1
        tabela_consenso = [
            {"Previsão": nome, "Pessoas": total}
            for nome, total in sorted(contagem.items(), key=lambda x: x[1], reverse=True)
        ]
        st.dataframe(tabela_consenso, hide_index=True, use_container_width=True)


# =========================================================
# TAB — PERFIS
# =========================================================

if pagina_ativa == "👥 Perfis":
    nomes = sorted({
        p.get("utilizador")
        for p in previsoes
        if p.get("utilizador")
    })

    if not nomes:
        st.info("Ainda não existem perfis.")
    else:
        nome_escolhido = st.selectbox(
            "Escolhe um amigo",
            nomes,
            key="perfil_amigo",
        )

        perfil = [
            p for p in previsoes
            if p.get("utilizador") == nome_escolhido
        ]

        st.subheader(f"👤 {nome_escolhido}")
        mostrar_estatisticas_completas(
            perfil,
            prefixo=f"perfil_{nome_escolhido}",
        )

        st.subheader("🏅 Conquistas")
        e_perfil = estatisticas_basicas(perfil)
        atual, melhor_seq = sequencias(perfil)
        badges = []
        if e_perfil["concluidas"] >= 10:
            badges.append("🎯 10 previsões concluídas")
        if melhor_seq >= 5:
            badges.append("🔥 5 acertos seguidos")
        conf5 = [p for p in perfil if int(p.get("confianca", 0) or 0) == 5 and p.get("resultado") in ["Acertou", "Errou"]]
        if len(conf5) >= 5 and estatisticas_basicas(conf5)["taxa"] >= 70:
            badges.append("🧠 70%+ com confiança 5/5")
        if e_perfil["concluidas"] >= 20:
            badges.append("🏟️ Veterano — 20 previsões concluídas")
        if badges:
            for badge in badges:
                st.write(badge)
        else:
            st.caption("Ainda sem conquistas desbloqueadas.")

