"""Der Themen-Browser (27.11.2026).

Marc: "Synapse soll, wenn ich sie nach etwas frage, immer auch Webseiten
oeffnen, mir Bilder zum Thema anzeigen und im Browser Dinge zeigen, die zum
Thema gehoeren." Dazu: bei News die AKTUELLEN Bilder, und bei Vorlesungen
ein Browserfenster mit Bildern zum jeweiligen Abschnitt.

## Bauweise

Eine einzige Seite, ausgeliefert vom eigenen Webserver des Orb unter
``/themen``. Sie fragt ``/themen/stand`` im Sekundentakt ab und zeichnet sich
neu, sobald ein neues Thema da ist. So entsteht nicht bei jeder Frage ein
neuer Tab:

- Ist die Seite offen und SICHTBAR (sie meldet das bei jeder Abfrage), wird
  sie an Ort und Stelle aktualisiert.
- Sonst oeffnet der Orb sie neu im Standardbrowser - das holt den Browser
  nach vorn. Die neue Seite sagt den alten ueber einen BroadcastChannel
  Bescheid, und die schliessen sich selbst. Es bleibt also ein Tab.

Gesammelt wird im Hintergrund (eigener Faden); die Antwort des Orb wartet
nie darauf. Ein spaeteres Thema ersetzt ein frueheres; ein langsamer alter
Abruf kann ein neueres Thema nicht ueberschreiben (Generationszaehler).

## Quellen - alle kostenlos, ohne Schluessel

- Bilder allgemein: Bing-Bildersuche (HTML), DuckDuckGo-Bilder (JSON),
  Wikimedia Commons (ueber ``grafik.bildquellen``).
- Bilder zu News: Bing-News-RSS (Vorschaubild je Meldung), Bing- und
  DuckDuckGo-Bildersuche mit Zeitfilter "letzte Woche", dazu das
  ``og:image`` der Artikel.
- Seiten: die normale Websuche des Orb (``web_tools.search_web``), bei News
  die Meldungen selbst.

Faellt eine Quelle aus, bleiben die anderen. Ein Fehler hier darf nie eine
Antwort oder einen Vortrag stoeren.

Schalter in der config.yaml: ``themenbrowser.enabled`` (alles),
``themenbrowser.bei_fragen``, ``themenbrowser.bei_news``,
``themenbrowser.bei_vorlesung``.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from backend.system.logging_setup import get_logger

logger = get_logger(__name__)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_HOECHSTENS_BILDER = 12
_HOECHSTENS_LINKS = 8

# ---------------------------------------------------------------------------
#  Zustand
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_zustand: dict[str, Any] = {"version": 0, "thema": None}
_generation = 0
_sichtbar_um = 0.0        # letzte Abfrage einer SICHTBAREN Seite
_abfrage_um = 0.0         # letzte Abfrage ueberhaupt
_geoeffnet_um = 0.0       # wann der Orb die Seite zuletzt geoeffnet hat


def _einstellung(name: str, standard: Any) -> Any:
    try:
        from backend.config import get_config

        wert = get_config().get(f"themenbrowser.{name}", standard)
        return standard if wert is None else wert
    except Exception:  # noqa: BLE001
        return standard


def aktiv(art: str = "") -> bool:
    """Ob der Themen-Browser (fuer diese Art) eingeschaltet ist."""

    if not bool(_einstellung("enabled", True)):
        return False
    schalter = {"frage": "bei_fragen", "news": "bei_news", "vorlesung": "bei_vorlesung"}.get(art)
    return bool(_einstellung(schalter, True)) if schalter else True


def _port() -> int:
    try:
        from backend.config import get_config

        return int(get_config().get("backend.port", 8756) or 8756)
    except Exception:  # noqa: BLE001
        return 8756


def adresse() -> str:
    return f"http://127.0.0.1:{_port()}/themen"


def stand(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Antwort fuer ``GET /themen/stand`` - die Seite fragt hier ab."""

    global _sichtbar_um, _abfrage_um
    params = params or {}
    jetzt = time.time()
    with _lock:
        _abfrage_um = jetzt
        if str(params.get("sichtbar", "")) == "1":
            _sichtbar_um = jetzt
        version = _zustand["version"]
        try:
            bekannt = int(params.get("v", -1))
        except (TypeError, ValueError):
            bekannt = -1
        if bekannt == version:
            return {"v": version}
        return {"v": version, "thema": _zustand["thema"]}


def _setzen(generation: int, thema: dict[str, Any]) -> bool:
    with _lock:
        if generation != _generation:
            return False
        _zustand["version"] += 1
        _zustand["thema"] = dict(thema)
        return True


# ---------------------------------------------------------------------------
#  Wann zeigen - und was suchen
# ---------------------------------------------------------------------------

_NEWS = re.compile(
    r"\b(news|nachricht\w*|schlagzeil\w*|neuigkeit\w*|meldung\w*|tagesschau|"
    r"was gibt es neues|was gibts neues|was ist passiert|aktuelle lage|"
    r"was passiert (gerade|in|im|bei))\b"
)
_FRAGE = re.compile(
    r"^(was|wer|wie|warum|wieso|weshalb|wo|wohin|woher|wann|welche\w*|"
    r"erz(ä|ae)hl\w*|erkl(ä|ae)r\w*|beschreib\w*|zeig\w*|kennst|wei(ss|ß)t|"
    r"gibt es|sag mir|recherchier\w*|such\w*|finde?|informier\w*)\b"
)
# Befehle und Plaudereien, bei denen ein Browser mit Bildern nur stoeren wuerde.
_NICHT = re.compile(
    r"\b(stopp?|halt|ruhe|pause|weiter|lauter|leiser|timer|wecker|erinner\w*|"
    r"termin\w*|kalender|e-?mails?|musik|tidal|playlist|lied|song|uhrzeit|"
    r"wie sp(ä|ae)t|datum|buch|b(ü|ue)cher|kapitel\w*|h(ö|oe)rbuch|video\w*|"
    r"pr(ä|ae)sentation\w*|vorlesung\w*|tagebuch|notiz\w*|datei\w*|ordner|"
    r"dokument\w*|schreib\w*|(ö|oe)ffne|starte?|schlie(ss|ß)\w*|stimme|"
    r"wetter|regnet|temperatur|bildschirm|fenster|mikrofon|lautst(ä|ae)rke|"
    r"wie geht('?s| es)|wer bist du|was kannst du|danke|hallo|tsch(ü|ue)ss|"
    r"guten (morgen|abend|tag)|gute nacht|zug|z(ü|ue)ge|fahrplan|verbindung\w*|bus|"
    r"ich|meine?[mnrs]?|wir|uns|unser\w*)\b"
)
# Woerter, die nach ``suchbegriff_aus`` noch uebrig bleiben, aber kein Thema sind.
_LEER = {
    "zeig", "zeige", "news", "nachrichten", "neues", "neuigkeiten", "aktuell",
    "aktuelle", "aktuellen", "heute", "bilder", "bild", "fotos", "foto",
    "browser", "alles", "bitte", "mal", "geht", "bist", "kannst", "machst",
    "meldungen", "schlagzeilen", "gerade", "jetzt", "passiert", "neu", "neue",
}


def _ohne_weckwort(text: str) -> str:
    try:
        from backend.tools.web_tools import weckwort_entfernen

        return weckwort_entfernen(text)
    except Exception:  # noqa: BLE001
        return re.sub(r"^\s*(hey\s+|hallo\s+)?synapse[\s,:.!]*", "", text, flags=re.I)


def _suchbegriff(text: str) -> str:
    try:
        from backend.tools.web_tools import suchbegriff_aus

        roh = suchbegriff_aus(text)
    except Exception:  # noqa: BLE001
        roh = text
    woerter = [w for w in roh.split() if w.lower() not in _LEER]
    return " ".join(woerter).strip()


def anfrage_pruefen(text: str) -> tuple[str, str] | None:
    """(Art, Suchbegriff) fuer eine Frage, die den Themen-Browser verdient.

    Art ist ``"news"`` oder ``"frage"``; ``None`` heisst: nichts zeigen.
    """

    satz = " ".join(_ohne_weckwort(str(text or "")).split())
    klein = satz.lower().strip(" .!?")
    if len(klein) < 6 or len(klein) > 400:
        return None
    news = bool(_NEWS.search(klein))
    if not news and (_NICHT.search(klein) or not _FRAGE.search(klein)):
        return None
    begriff = _suchbegriff(satz)
    # suchbegriff_aus gibt bei leerem Ergebnis den ganzen Satz zurueck.
    if begriff.lower().strip(" .!?") == klein or begriff.lower().strip(" .!?") == satz.lower().strip(" .!?"):
        begriff = ""
    if news:
        return "news", begriff or "Schweiz"
    if not any(len(w) >= 4 for w in begriff.split()):
        return None
    return "frage", begriff


# ---------------------------------------------------------------------------
#  Netz
# ---------------------------------------------------------------------------


def _holen(url: str, *, zeitlimit: float = 8.0, kopf: dict[str, str] | None = None,
           hoechstens: int = 3_000_000) -> str:
    anfrage = urllib.request.Request(
        url,
        headers={
            "User-Agent": _UA,
            "Accept-Language": "de-CH,de;q=0.9,en;q=0.5",
            "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
            **(kopf or {}),
        },
    )
    with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:
        roh = antwort.read(hoechstens)
        if antwort.headers.get("Content-Encoding", "") == "gzip":
            import gzip

            roh = gzip.decompress(roh)
        zeichensatz = antwort.headers.get_content_charset() or "utf-8"
    return roh.decode(zeichensatz, errors="replace")


def _domain(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.removeprefix("www.")
    except Exception:  # noqa: BLE001
        return ""


def _bing_bilder_aus(seite: str) -> list[dict[str, str]]:
    """Liest die Treffer aus einer Bing-Bilder-Ergebnisseite."""

    bilder: list[dict[str, str]] = []
    for roh in re.findall(r'\sm="(\{[^"]*?murl[^"]*?\})"', seite):
        try:
            daten = json.loads(html.unescape(roh))
        except (ValueError, TypeError):
            continue
        bild = str(daten.get("murl", "") or "")
        if not bild.startswith("http"):
            continue
        seite_url = str(daten.get("purl", "") or "")
        bilder.append({
            "bild": bild,
            "vorschau": str(daten.get("turl", "") or ""),
            "titel": html.unescape(str(daten.get("t", "") or "")).strip(),
            "seite": seite_url,
            "quelle": _domain(seite_url) or "Bing",
        })
    return bilder


def bing_bilder(begriff: str, *, frisch: bool = False, anzahl: int = 12) -> list[dict[str, str]]:
    frage = {"q": begriff, "form": "HDRSC2", "first": "1", "setlang": "de", "cc": "CH"}
    if frisch:
        # Zeitfilter "letzte Woche" (10080 Minuten).
        frage["qft"] = "+filterui:age-lt10080"
    seite = _holen("https://www.bing.com/images/search?" + urllib.parse.urlencode(frage))
    return _bing_bilder_aus(seite)[:anzahl]


def ddg_bilder(begriff: str, *, frisch: bool = False, anzahl: int = 12) -> list[dict[str, str]]:
    start = _holen(
        "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": begriff, "iax": "images", "ia": "images"})
    )
    treffer = re.search(r"vqd=[\"']?([\d-]+)", start)
    if not treffer:
        return []
    frage = {
        "l": "de-de", "o": "json", "q": begriff, "vqd": treffer.group(1),
        "f": "time:Week,,,,," if frisch else ",,,,,", "p": "1",
    }
    daten = json.loads(
        _holen(
            "https://duckduckgo.com/i.js?" + urllib.parse.urlencode(frage),
            kopf={"Referer": "https://duckduckgo.com/", "Accept": "application/json"},
        )
    )
    bilder = []
    for eintrag in (daten.get("results") or [])[:anzahl]:
        bild = str(eintrag.get("image", "") or "")
        if not bild.startswith("http"):
            continue
        seite_url = str(eintrag.get("url", "") or "")
        bilder.append({
            "bild": bild,
            "vorschau": str(eintrag.get("thumbnail", "") or ""),
            "titel": str(eintrag.get("title", "") or "").strip(),
            "seite": seite_url,
            "quelle": str(eintrag.get("source", "") or "") or _domain(seite_url),
        })
    return bilder


def commons_bilder(begriff: str, *, anzahl: int = 6) -> list[dict[str, str]]:
    from backend.grafik.bildquellen import bilder_suchen

    return [
        {
            "bild": t.bild_url,
            "vorschau": "",
            "titel": t.titel,
            "seite": t.seite_url,
            "quelle": t.quelle or "Wikimedia Commons",
        }
        for t in bilder_suchen(begriff, anzahl=anzahl, zeitlimit=8)
        if t.bild_url
    ]


def _bing_bildgroesse(url: str) -> str:
    """Bing-Vorschaubilder der News sind winzig; groesser anfordern."""

    if "bing.com/th" in url and "&w=" not in url:
        return url + "&w=640&h=360&c=7&rs=1"
    return url


def _news_aus_rss(seite: str) -> list[dict[str, str]]:
    meldungen: list[dict[str, str]] = []
    for block in re.findall(r"<item>(.*?)</item>", seite, flags=re.S):
        def feld(name: str) -> str:
            gefunden = re.search(rf"<{name}[^>]*>(.*?)</{name}>", block, flags=re.S)
            if not gefunden:
                return ""
            wert = gefunden.group(1).strip()
            wert = re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", wert, flags=re.S)
            return html.unescape(re.sub(r"<[^>]+>", "", html.unescape(wert))).strip()

        link = feld("link")
        try:
            from backend.tools.web_tools import _zieladresse

            link = _zieladresse(link)
        except Exception:  # noqa: BLE001
            pass
        titel = feld("title")
        if not titel or not link.startswith("http"):
            continue
        bild = feld("News:Image") or feld("media:thumbnail")
        if not bild:
            medien = re.search(r'<media:(?:content|thumbnail)[^>]*url="([^"]+)"', block)
            bild = html.unescape(medien.group(1)) if medien else ""
        meldungen.append({
            "titel": titel,
            "url": link,
            "text": feld("description")[:300],
            "datum": feld("pubDate"),
            "quelle": feld("News:Source") or _domain(link),
            "bild": _bing_bildgroesse(bild) if bild.startswith("http") else "",
        })
    return meldungen


def bing_news(begriff: str, *, anzahl: int = 10) -> list[dict[str, str]]:
    frage = {"q": begriff, "format": "rss", "setlang": "de", "cc": "CH", "qft": "sortbydate=\"1\""}
    return _news_aus_rss(_holen("https://www.bing.com/news/search?" + urllib.parse.urlencode(frage)))[:anzahl]


def og_bild(url: str) -> str:
    """Das Vorschaubild (og:image / twitter:image) einer Artikelseite."""

    seite = _holen(url, zeitlimit=6.0, hoechstens=400_000)
    for muster in (
        r'<meta[^>]+(?:property|name)=["\'](?:og:image|og:image:url|twitter:image)["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
    ):
        gefunden = re.search(muster, seite, flags=re.I)
        if gefunden:
            return urllib.parse.urljoin(url, html.unescape(gefunden.group(1)).strip())
    return ""


def webseiten(begriff: str, *, anzahl: int = 6) -> list[dict[str, str]]:
    from backend.tools.web_tools import search_web

    return [
        {
            "titel": str(t.get("titel", "") or ""),
            "url": str(t.get("url", "") or ""),
            "text": str(t.get("beschreibung", "") or "")[:300],
            "quelle": _domain(str(t.get("url", "") or "")),
        }
        for t in search_web(begriff, limit=anzahl)
        if str(t.get("url", "")).startswith("http")
    ]


def _versuchen(name: str, aufgabe: Callable[[], list[dict[str, str]]]) -> list[dict[str, str]]:
    try:
        return list(aufgabe() or [])
    except Exception as fehler:  # noqa: BLE001 - eine Quelle darf nichts umwerfen.
        logger.info("Themen-Browser: %s fehlgeschlagen (%s).", name, fehler)
        return []


def _ohne_doppelte_bilder(listen: list[list[dict[str, str]]], hoechstens: int) -> list[dict[str, str]]:
    """Mischt mehrere Bildlisten reihum und wirft Doppelte weg."""

    gesehen: set[str] = set()
    ergebnis: list[dict[str, str]] = []
    zeiger = [iter(liste) for liste in listen]
    while zeiger and len(ergebnis) < hoechstens:
        for it in list(zeiger):
            eintrag = next(it, None)
            if eintrag is None:
                zeiger.remove(it)
                continue
            schluessel = re.sub(r"[?#].*$", "", eintrag.get("bild", "")).lower()
            if not schluessel or schluessel in gesehen:
                continue
            gesehen.add(schluessel)
            ergebnis.append(eintrag)
            if len(ergebnis) >= hoechstens:
                break
    return ergebnis


# ---------------------------------------------------------------------------
#  Sammeln und zeigen
# ---------------------------------------------------------------------------


def _links_dazu(art: str, begriff: str) -> list[dict[str, str]]:
    q = urllib.parse.quote_plus(begriff)
    weitere = [
        {"titel": f"Mehr Bilder zu «{begriff}»", "url": f"https://www.bing.com/images/search?q={q}", "quelle": "Bing Bilder"},
    ]
    if art == "news":
        weitere.append({"titel": f"Alle Meldungen zu «{begriff}»", "url": f"https://news.google.com/search?q={q}&hl=de&gl=CH&ceid=CH:de", "quelle": "Google News"})
    else:
        weitere.append({"titel": f"Wikipedia: {begriff}", "url": f"https://de.wikipedia.org/w/index.php?search={q}", "quelle": "Wikipedia"})
    return weitere


def _sammeln(generation: int, grund: dict[str, Any], art: str, begriff: str) -> None:
    def zeigen_mit(**felder: Any) -> None:
        grund.update(felder)
        _setzen(generation, grund)

    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="themen") as pool:
        if art == "news":
            f_news = pool.submit(_versuchen, "Bing News", lambda: bing_news(begriff))
            f_bing = pool.submit(_versuchen, "Bing Bilder", lambda: bing_bilder(begriff, frisch=True))
            f_ddg = pool.submit(_versuchen, "DuckDuckGo Bilder", lambda: ddg_bilder(begriff, frisch=True))
            meldungen = f_news.result()
            links = [
                {k: m[k] for k in ("titel", "url", "text", "quelle", "datum")}
                for m in meldungen[:_HOECHSTENS_LINKS]
            ]
            news_bilder = [
                {"bild": m["bild"], "vorschau": "", "titel": m["titel"], "seite": m["url"], "quelle": m["quelle"]}
                for m in meldungen if m.get("bild")
            ]
            zeigen_mit(links=links + _links_dazu(art, begriff), bilder=news_bilder, stufe="links")
            # Fehlt einer Meldung das Bild, das Vorschaubild des Artikels holen.
            ohne = [m for m in meldungen[:6] if not m.get("bild")]
            og = list(pool.map(lambda m: (m, _versuchen("og:image", lambda: [{"bild": og_bild(m["url"])}])), ohne))
            for meldung, gefunden in og:
                if gefunden and gefunden[0].get("bild"):
                    news_bilder.append({"bild": gefunden[0]["bild"], "vorschau": "", "titel": meldung["titel"],
                                        "seite": meldung["url"], "quelle": meldung["quelle"]})
            bilder = _ohne_doppelte_bilder([news_bilder, f_bing.result(), f_ddg.result()], _HOECHSTENS_BILDER)
            if not links:
                links = _versuchen("Websuche", lambda: webseiten(begriff + " aktuell"))
                zeigen_mit(links=links + _links_dazu(art, begriff))
        else:
            f_bing = pool.submit(_versuchen, "Bing Bilder", lambda: bing_bilder(begriff))
            f_commons = pool.submit(_versuchen, "Commons", lambda: commons_bilder(begriff))
            f_web = pool.submit(_versuchen, "Websuche", lambda: webseiten(begriff))
            erste = f_bing.result()
            if not erste:
                erste = _versuchen("DuckDuckGo Bilder", lambda: ddg_bilder(begriff))
            # Vorlesung: freie Lehrbilder (Commons) zuerst, sonst Bing zuerst.
            reihen = [f_commons.result(), erste] if art == "vorlesung" else [erste, f_commons.result()]
            bilder = _ohne_doppelte_bilder(reihen, _HOECHSTENS_BILDER)
            zeigen_mit(bilder=bilder, stufe="bilder")
            links = f_web.result()[:_HOECHSTENS_LINKS]
            zeigen_mit(links=links + _links_dazu(art, begriff))
    zeigen_mit(bilder=bilder, stufe="fertig")
    logger.info("Themen-Browser: '%s' (%s) - %d Bilder, %d Seiten.", begriff, art,
                len(bilder), len(grund.get("links", [])))


def _browser_sichern() -> None:
    """Oeffnet die Themenseite, wenn sie nicht gerade sichtbar offen ist."""

    global _geoeffnet_um
    jetzt = time.time()
    with _lock:
        sichtbar = jetzt - _sichtbar_um < 5.0
        frisch_geoeffnet = jetzt - _geoeffnet_um < 8.0 and _abfrage_um < _geoeffnet_um
        if sichtbar or frisch_geoeffnet:
            return
        _geoeffnet_um = jetzt
    try:
        import webbrowser

        webbrowser.open(adresse(), new=2)
    except Exception:  # noqa: BLE001
        logger.exception("Themen-Browser liess sich nicht oeffnen.")


def zeigen(
    titel: str,
    *,
    art: str = "frage",
    suchbegriff: str = "",
    untertitel: str = "",
    karten: list[Any] | tuple[Any, ...] = (),
    browser: bool = True,
) -> bool:
    """Zeigt ein Thema im Browser und sammelt Bilder und Seiten im Hintergrund.

    Kehrt sofort zurueck. ``False``, wenn der Themen-Browser fuer diese Art
    abgeschaltet ist.
    """

    global _generation
    if not aktiv(art):
        return False
    begriff = " ".join(str(suchbegriff or titel).split())[:120]
    if not begriff:
        return False
    karten_sauber = []
    for karte in karten or ():
        if isinstance(karte, dict):
            kopf = str(karte.get("title") or karte.get("titel") or "").strip()
            text = str(karte.get("text") or "").strip()
        else:
            kopf, text = "", str(karte).strip()
        if kopf or text:
            karten_sauber.append({"titel": kopf, "text": text})
    with _lock:
        _generation += 1
        generation = _generation
    grund: dict[str, Any] = {
        "titel": " ".join(str(titel).split())[:200],
        "untertitel": untertitel,
        "art": art,
        "begriff": begriff,
        "karten": karten_sauber[:6],
        "bilder": [],
        "links": [],
        "stufe": "suche",
        "zeit": time.strftime("%H:%M"),
    }
    _setzen(generation, grund)
    if browser:
        _browser_sichern()
    threading.Thread(
        target=lambda: _sicher_sammeln(generation, grund, art, begriff),
        name=f"themenbrowser-{generation}",
        daemon=True,
    ).start()
    return True


def liste_zeigen(titel: str, links: list[dict[str, str]], *, untertitel: str = "", art: str = "stellen") -> bool:
    """Zeigt eine fertige Liste (z. B. gefundene Stellen) ohne Bildersuche (28.11.2026)."""

    global _generation
    if not bool(_einstellung("enabled", True)):
        return False
    with _lock:
        _generation += 1
        generation = _generation
    _setzen(generation, {
        "titel": " ".join(str(titel).split())[:200], "untertitel": untertitel, "art": art,
        "begriff": titel, "karten": [], "bilder": [], "links": list(links)[:40],
        "stufe": "fertig", "zeit": time.strftime("%H:%M"),
    })
    _browser_sichern()
    return True


def _sicher_sammeln(generation: int, grund: dict[str, Any], art: str, begriff: str) -> None:
    try:
        _sammeln(generation, grund, art, begriff)
    except Exception:  # noqa: BLE001
        logger.exception("Themen-Browser: Sammeln abgebrochen.")
        grund["stufe"] = "fertig"
        _setzen(generation, grund)


def zur_frage(text: str) -> bool:
    """Prueft eine Benutzerfrage und zeigt, wenn sie passt, ihr Thema."""

    try:
        befund = anfrage_pruefen(text)
        if befund is None:
            return False
        art, begriff = befund
        satz = " ".join(_ohne_weckwort(str(text)).split()).strip()
        titel = satz[:1].upper() + satz[1:] if satz else begriff
        if art == "news":
            titel = f"Aktuell: {begriff}" if begriff != "Schweiz" else "Aktuelle Schlagzeilen"
        else:
            try:   # 28.11.2026: oft gefragte Themen werden Forschungsgebiete
                from backend.research.forschungslauf import frage_zaehlen

                frage_zaehlen(begriff)
            except Exception:  # noqa: BLE001
                pass
        return zeigen(titel, art=art, suchbegriff=begriff)
    except Exception:  # noqa: BLE001 - nie die Antwort stoeren.
        logger.exception("Themen-Browser: Frage nicht auswertbar.")
        return False


# ---------------------------------------------------------------------------
#  Die Seite
# ---------------------------------------------------------------------------

SEITE = r"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Synapse – Thema</title>
<style>
:root { --grund:#0e1420; --hell:#161e2e; --linie:#25304a; --text:#dce8f7; --leise:#8ea3c0; --akzent:#4a9eff; --warm:#eb6834; }
* { box-sizing:border-box; }
body { margin:0; background:var(--grund); color:var(--text); font-family:"Segoe UI",system-ui,sans-serif; line-height:1.5; }
header { padding:2rem 2.5rem 1rem; border-bottom:1px solid var(--linie); }
.marke { color:var(--akzent); font-size:.8rem; letter-spacing:.12em; text-transform:uppercase; font-weight:600; }
.marke .art { color:var(--warm); margin-left:.6em; }
h1 { margin:.3rem 0 .2rem; font-size:2rem; font-weight:600; }
.unter { color:var(--leise); }
.status { color:var(--leise); font-size:.9rem; margin-top:.4rem; }
.status::before { content:""; display:inline-block; width:.55em; height:.55em; border-radius:50%; background:var(--akzent); margin-right:.5em; animation:puls 1.2s infinite; }
.status.fertig::before { animation:none; background:#2e9e5b; }
@keyframes puls { 50% { opacity:.25; } }
main { display:grid; grid-template-columns:minmax(0,1fr) 24rem; gap:2rem; padding:1.5rem 2.5rem 3rem; }
@media (max-width:1100px) { main { grid-template-columns:1fr; } }
.karten { display:grid; grid-template-columns:repeat(auto-fit,minmax(14rem,1fr)); gap:.8rem; margin-bottom:1.5rem; }
.karte { background:var(--hell); border:1px solid var(--linie); border-left:3px solid var(--akzent); border-radius:8px; padding:.8rem 1rem; }
.karte b { display:block; margin-bottom:.2rem; }
.bilder { columns:3 16rem; column-gap:1rem; }
figure { break-inside:avoid; margin:0 0 1rem; background:var(--hell); border:1px solid var(--linie); border-radius:10px; overflow:hidden; }
figure img { display:block; width:100%; height:auto; min-height:6rem; background:#0a0f18; cursor:zoom-in; }
figcaption { padding:.5rem .75rem .65rem; font-size:.85rem; }
figcaption a { color:var(--leise); text-decoration:none; font-size:.78rem; }
figcaption a:hover { color:var(--akzent); }
aside h2 { font-size:1rem; color:var(--leise); text-transform:uppercase; letter-spacing:.1em; margin:0 0 .8rem; }
.link { display:block; text-decoration:none; color:var(--text); background:var(--hell); border:1px solid var(--linie); border-radius:8px; padding:.75rem .9rem; margin-bottom:.7rem; }
.link:hover { border-color:var(--akzent); }
.link .t { font-weight:600; color:var(--akzent); }
.link .q { font-size:.75rem; color:var(--leise); }
.link .x { font-size:.85rem; margin-top:.2rem; color:#b9c8dc; }
.leer { color:var(--leise); padding:3rem 0; }
#gross { position:fixed; inset:0; background:rgba(5,8,14,.93); display:none; align-items:center; justify-content:center; z-index:9; cursor:zoom-out; }
#gross img { max-width:94vw; max-height:90vh; border-radius:8px; }
</style></head>
<body>
<header>
  <div class="marke">Synapse<span class="art" id="art"></span></div>
  <h1 id="titel">Warte auf eine Frage …</h1>
  <div class="unter" id="unter"></div>
  <div class="status" id="status">Bereit</div>
</header>
<main>
  <section><div class="karten" id="karten"></div><div class="bilder" id="bilder"></div></section>
  <aside><h2 id="linkkopf">Seiten zum Thema</h2><div id="links"></div></aside>
</main>
<div id="gross"><img alt=""></div>
<script>
const ARTEN = {frage:"Frage", news:"News", vorlesung:"Vorlesung", stellen:"Stellen", forschung:"Forschung"};
const STUFEN = {suche:"Suche Bilder und Seiten …", links:"Lade Bilder …", bilder:"Lade Seiten …", fertig:"Fertig"};
let v = -1, gezeigt = "";
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
function zeichnen(t) {
  document.title = "Synapse – " + t.titel;
  document.getElementById("art").textContent = ARTEN[t.art] || "";
  document.getElementById("titel").textContent = t.titel;
  document.getElementById("unter").textContent = t.untertitel || "";
  const st = document.getElementById("status");
  st.textContent = (STUFEN[t.stufe] || "") + (t.stufe === "fertig" ? " · " + t.zeit : "");
  st.className = "status" + (t.stufe === "fertig" ? " fertig" : "");
  document.getElementById("linkkopf").textContent = ({news:"Aktuelle Meldungen", stellen:"Gefundene Stellen", forschung:"Neue Erkenntnisse"})[t.art] || "Seiten zum Thema";
  const karten = document.getElementById("karten"); karten.replaceChildren();
  for (const k of (t.karten || [])) { const d = el("div", "karte"); if (k.titel) d.append(el("b", "", k.titel)); d.append(el("span", "", k.text)); karten.append(d); }
  const schluessel = (t.bilder || []).map(b => b.bild).join("|");
  if (schluessel !== gezeigt || !schluessel) {
    gezeigt = schluessel;
    const bilder = document.getElementById("bilder"); bilder.replaceChildren();
    for (const b of (t.bilder || [])) {
      const f = el("figure"), img = el("img");
      img.loading = "lazy"; img.referrerPolicy = "no-referrer"; img.alt = b.titel || "";
      img.src = b.bild;
      img.onerror = () => { if (b.vorschau && img.src !== b.vorschau) img.src = b.vorschau; else f.remove(); };
      img.onclick = () => { const g = document.getElementById("gross"); g.firstElementChild.src = img.src; g.style.display = "flex"; };
      const cap = el("figcaption"); if (b.titel) cap.append(el("div", "", b.titel));
      if (b.seite) { const a = el("a", "", "↗ " + (b.quelle || "Quelle")); a.href = b.seite; a.target = "_blank"; a.rel = "noopener noreferrer"; cap.append(a); }
      f.append(img, cap); bilder.append(f);
    }
    if (!(t.bilder || []).length && t.stufe === "fertig") bilder.append(el("div", "leer", "Keine Bilder gefunden."));
  }
  const links = document.getElementById("links"); links.replaceChildren();
  for (const l of (t.links || [])) {
    const a = el("a", "link"); a.href = l.url; a.target = "_blank"; a.rel = "noopener noreferrer";
    a.append(el("div", "t", l.titel || l.url), el("div", "q", [l.quelle, l.datum].filter(Boolean).join(" · ")));
    if (l.text) a.append(el("div", "x", l.text));
    links.append(a);
  }
}
async function holen() {
  try {
    const sichtbar = document.visibilityState === "visible" ? 1 : 0;
    const r = await fetch("/themen/stand?v=" + v + "&sichtbar=" + sichtbar, {cache: "no-store"});
    const d = await r.json();
    if (d.thema && d.v !== v) { v = d.v; zeichnen(d.thema); }
  } catch (e) {}
  setTimeout(holen, document.visibilityState === "visible" ? 1000 : 3000);
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") holen(); });
document.getElementById("gross").onclick = e => { e.currentTarget.style.display = "none"; };
// Nur ein Themen-Tab: Ein neu geoeffneter sagt den alten Bescheid, die schliessen sich.
try { const kanal = new BroadcastChannel("synapse-themen"); kanal.onmessage = () => window.close(); kanal.postMessage("neu"); } catch (e) {}
holen();
</script>
</body></html>
"""


def seite_html(_params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Antwort fuer ``GET /themen``."""

    return {"_html": SEITE, "_status": 200}
