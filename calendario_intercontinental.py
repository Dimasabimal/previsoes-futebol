"""Página informativa autónoma: calendário e marcadores públicos da competição."""
import re
from html.parser import HTMLParser
from datetime import datetime, timezone

import requests
import streamlit as st

ARTICLE = "2026_FIFA_Intercontinental_Cup"
SOURCE = "https://en.wikipedia.org/wiki/" + ARTICLE
API = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "IntercontinentalCalendar/1.0 (+https://github.com/Dimasabimal/previsoes-futebol)"}


class MatchRows(HTMLParser):
    """Extrai apenas as células de equipa e marcador dos footballboxes."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.pending = {}
        self.cell = None
        self.cell_tag = None
        self.parts = []
        self.skip_sup = 0

    def handle_starttag(self, tag, attrs):
        if tag == "sup":
            self.skip_sup += 1
        if tag not in ("th", "td") or self.cell is not None:
            return
        classes = set(dict(attrs).get("class", "").split())
        for field in ("fhome", "fscore", "faway"):
            if field in classes:
                self.cell, self.cell_tag, self.parts = field, tag, []
                break

    def handle_data(self, data):
        if self.cell and not self.skip_sup:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "sup" and self.skip_sup:
            self.skip_sup -= 1
        if self.cell is None or tag != self.cell_tag:
            return
        value = " ".join(" ".join(self.parts).split())
        if self.cell == "fhome":
            self.pending = {}
        self.pending[self.cell] = value
        self.cell, self.cell_tag, self.parts = None, None, []
        if all(k in self.pending for k in ("fhome", "fscore", "faway")):
            home, score, away = (self.pending[k] for k in ("fhome", "fscore", "faway"))
            if home and away:
                row = (home, score, away)
                if row not in self.rows:
                    self.rows.append(row)
            self.pending = {}


def extract_matches(html):
    parser = MatchRows()
    parser.feed(html)
    parser.close()
    return parser.rows


@st.cache_data(ttl=900, show_spinner=False)
def read_public_calendar():
    # A API MediaWiki é preferida; usar a página pública se falhar.
    try:
        response = requests.get(
            API,
            params={"action": "parse", "page": ARTICLE, "prop": "text",
                    "format": "json", "formatversion": 2, "maxlag": 5},
            headers=HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        rows = extract_matches(response.json()["parse"]["text"])
    except (requests.RequestException, ValueError, KeyError, TypeError):
        rows = []
    if not rows:
        response = requests.get(SOURCE, headers=HEADERS, timeout=10)
        response.raise_for_status()
        rows = extract_matches(response.text)
    if not rows:
        raise ValueError("Formato de jogos não reconhecido.")
    return rows, datetime.now(timezone.utc).isoformat()


def mostrar_calendario():
    st.title("Taça Intercontinental FIFA 2026")
    st.caption("Calendário e marcadores informativos — fonte: Wikipédia.")
    try:
        rows, checked_at = read_public_calendar()
    except (requests.RequestException, ValueError, KeyError, TypeError):
        st.warning("Não foi possível consultar os dados agora. Consulta a fonte original.")
        st.markdown("[Calendário e resultados na Wikipédia](" + SOURCE + ")")
        return
    display = []
    for home, score, away in rows:
        if not re.search(r"\d+\s*[-–—:]\s*\d+", score):
            score = "Sem marcador publicado"
        display.append({"Equipa 1": home, "Marcador publicado": score, "Equipa 2": away})
    st.table(display)
    st.caption("Consulta em UTC: " + checked_at + ". Cache: 15 minutos. A fonte pode ter atrasos; um marcador publicado não comprova o fim do jogo.")
    st.markdown("[Fonte e histórico de edições](" + SOURCE + ") · [FIFA — competição oficial](https://www.fifa.com/pt/tournaments/mens/intercontinentalcup/2026/)")


def main():
    st.set_page_config(page_title="Taça Intercontinental FIFA 2026", page_icon="⚽")
    mostrar_calendario()


if __name__ == "__main__":
    main()
