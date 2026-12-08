"""Der Forschungslauf - Synapse haelt ihr Wissen selbst aktuell (28.11.2026).

Marc: "Synapse soll selbstaendig permanent neue wissenschaftliche
Erkenntnisse lernen und ihr Wissen so aktuell halten."

## Ablauf (einmal am Tag, im Hintergrund)

1. Fuer jedes Fachgebiet aus ``forschung.gebiete`` (config.yaml) die
   NEUESTEN Arbeiten holen - kostenlos und ohne Schluessel:
   - **arXiv** (Physik, KI, Informatik; Vorabdrucke),
   - **Europe PMC** (Medizin, Biologie, Gesundheit, Umwelt; enthaelt PubMed),
   - **OpenAlex** (alle Faecher, auch Geistes-, Rechts- und Sozialwissenschaften),
   - **Fachnachrichten** (Bing-News-RSS) fuer Gebiete, in denen sich das
     Wichtige nicht in Studien zeigt: Boerse, Recht, Arbeitsmarkt.
2. Nur Arbeiten mit Zusammenfassung; Doppelte fallen weg (``forschung_stand.json``).
3. Ein kostenloses Sprachmodell (Groq, sonst lokal) schreibt je Arbeit eine
   kurze deutsche **Wissenskarte**: was untersucht wurde und was herauskam -
   nur aus der Zusammenfassung, nichts dazu erfunden.
4. Jede Karte traegt Quelle, Datum und **Einordnung**: "Fachzeitschrift: X"
   oder "Vorabdruck, noch nicht begutachtet". Sie landet in
   ``eigenes_wissen.db`` (Art ``forschung`` bzw. ``fachnachricht``).

## Wie das Gelernte wirkt

- Das lokale Modell schlaegt ohnehin in ``eigenes_wissen.db`` nach.
- Fuer Claude & Co. haengt ``forschungskontext`` bei Fachfragen die passenden
  neuen Karten an (``provider_manager._messages_for_provider``).
- Werkzeuge ``forschung_neues`` (Bericht) und ``forschungslauf_starten``.
- Einmal pro Woche ein kurzer gesprochener Wochenbericht.

## Interessen wachsen mit

Fragt Marc innerhalb von 30 Tagen dreimal nach demselben Thema, nimmt
Synapse es als eigenes Gebiet auf (hoechstens 10 solche Gebiete).
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from backend.system.logging_setup import get_logger

logger = get_logger(__name__)

_KENNUNG = "AI-Orb-Synapse/1.0 (persoenlicher Assistent; Forschungslauf; mailto:synapse-orb@users.noreply.github.com)"
_ZEITLIMIT = 15
_lock = threading.RLock()
_gestartet = False

#: Vorgabe, falls in der config.yaml nichts steht.
STANDARD_GEBIETE: list[dict[str, Any]] = [
    {"name": "KI-Modelle und KI allgemein", "suche": "large language models", "news": "KI Modell", "quellen": ["arxiv", "openalex", "news"]},
    {"name": "Generative KI", "suche": "generative AI diffusion models", "news": "generative KI", "quellen": ["arxiv", "news"]},
    {"name": "Weltraumforschung", "suche": "space exploration exoplanet mission", "news": "Weltraumforschung", "quellen": ["arxiv", "openalex", "news"]},
    {"name": "Umwelt und Klima", "suche": "climate change", "news": "Klima Studie", "quellen": ["openalex", "europepmc", "news"]},
    {"name": "Erneuerbare Energien", "suche": "renewable energy", "news": "erneuerbare Energien", "quellen": ["openalex", "news"]},
]


# ---------------------------------------------------------------------------
#  Einstellungen und Stand
# ---------------------------------------------------------------------------


def _config(name: str, standard: Any) -> Any:
    try:
        from backend.config import get_config

        wert = get_config().get(f"forschung.{name}", standard)
        return standard if wert is None else wert
    except Exception:  # noqa: BLE001
        return standard


def _ordner() -> Path:
    try:
        from backend.utils.paths import get_data_dir

        ordner = get_data_dir() / "wissen"
    except Exception:  # noqa: BLE001
        ordner = Path.home() / ".ai-orb" / "wissen"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


def _stand_pfad() -> Path:
    return _ordner() / "forschung_stand.json"


def stand_lesen() -> dict[str, Any]:
    try:
        daten = json.loads(_stand_pfad().read_text(encoding="utf-8"))
        return daten if isinstance(daten, dict) else {}
    except (OSError, ValueError):
        return {}


def stand_schreiben(stand: dict[str, Any]) -> None:
    stand["gesehen"] = list(stand.get("gesehen", []))[-6000:]
    try:
        _stand_pfad().write_text(json.dumps(stand, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        logger.exception("Forschungsstand liess sich nicht speichern.")


def gebiete() -> list[dict[str, Any]]:
    """Feste Gebiete aus der config.yaml plus die mitgewachsenen."""

    eintraege = _config("gebiete", None)
    feste = [g for g in (eintraege if isinstance(eintraege, list) else STANDARD_GEBIETE) if isinstance(g, dict) and g.get("name")]
    namen = {str(g["name"]).casefold() for g in feste}
    dazu = [
        {"name": t, "suche": t, "news": t, "quellen": ["openalex", "news"], "mitgewachsen": True}
        for t in stand_lesen().get("dynamisch", [])
        if str(t).casefold() not in namen
    ]
    return feste + dazu


# ---------------------------------------------------------------------------
#  Quellen
# ---------------------------------------------------------------------------


def _holen(url: str) -> bytes:
    anfrage = urllib.request.Request(url, headers={"User-Agent": _KENNUNG, "Accept": "*/*"})
    with urllib.request.urlopen(anfrage, timeout=_ZEITLIMIT) as antwort:  # noqa: S310
        return antwort.read(5_000_000)


def _sauber(text: Any) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", str(text or "")).split())


def _datum_vor(tage: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() - tage * 86400))


def arxiv_lesen(roh: bytes | str) -> list[dict[str, str]]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    wurzel = ET.fromstring(roh)
    arbeiten = []
    for eintrag in wurzel.findall("a:entry", ns):
        kennung = (eintrag.findtext("a:id", "", ns) or "").strip()
        titel = _sauber(eintrag.findtext("a:title", "", ns))
        if not kennung or not titel:
            continue
        arbeiten.append({
            "id": "arxiv:" + kennung.rsplit("/abs/", 1)[-1],
            "titel": titel,
            "abstract": _sauber(eintrag.findtext("a:summary", "", ns)),
            "url": kennung.replace("http://", "https://"),
            "datum": (eintrag.findtext("a:published", "", ns) or "")[:10],
            "einordnung": "Vorabdruck auf arXiv, noch nicht begutachtet",
        })
    return arbeiten


def arxiv_suchen(begriff: str, anzahl: int = 6) -> list[dict[str, str]]:
    woerter = [w for w in re.findall(r"[\w-]+", begriff) if len(w) > 1]
    frage = " AND ".join(f"all:{w}" for w in woerter[:5]) or f"all:{begriff}"
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": frage, "sortBy": "submittedDate", "sortOrder": "descending",
        "max_results": str(anzahl),
    })
    return arxiv_lesen(_holen(url))


def europepmc_lesen(daten: dict[str, Any]) -> list[dict[str, str]]:
    arbeiten = []
    for r in (daten.get("resultList") or {}).get("result") or []:
        titel = _sauber(r.get("title"))
        if not titel:
            continue
        quelle, kennung = str(r.get("source", "")), str(r.get("id", ""))
        zeitschrift = _sauber(((r.get("journalInfo") or {}).get("journal") or {}).get("title"))
        vorabdruck = quelle == "PPR"
        arbeiten.append({
            "id": f"epmc:{quelle}:{kennung}",
            "titel": titel.rstrip("."),
            "abstract": _sauber(r.get("abstractText")),
            "url": f"https://europepmc.org/article/{quelle}/{kennung}",
            "datum": str(r.get("firstPublicationDate", "") or ""),
            "einordnung": "Vorabdruck, noch nicht begutachtet" if vorabdruck
            else (f"Fachzeitschrift: {zeitschrift}" if zeitschrift else "Fachveroeffentlichung"),
        })
    return arbeiten


def europepmc_suchen(begriff: str, anzahl: int = 6) -> list[dict[str, str]]:
    frage = f"({begriff}) AND FIRST_PDATE:[{_datum_vor(45)} TO {_datum_vor(0)}] AND HAS_ABSTRACT:y"
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode({
        "query": frage, "format": "json", "resultType": "core", "pageSize": str(anzahl),
    })
    return europepmc_lesen(json.loads(_holen(url).decode("utf-8", errors="replace")))


def _abstract(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    stellen: list[tuple[int, str]] = []
    for wort, positionen in index.items():
        for position in positionen or []:
            try:
                stellen.append((int(position), str(wort)))
            except (TypeError, ValueError):
                continue
    return " ".join(w for _, w in sorted(stellen))


def openalex_lesen(daten: dict[str, Any]) -> list[dict[str, str]]:
    arbeiten = []
    for a in daten.get("results") or []:
        titel = _sauber(a.get("display_name") or a.get("title"))
        if not titel:
            continue
        ort = a.get("primary_location") or {}
        quelle = ort.get("source") or {}
        art = str(quelle.get("type", "") or "")
        name = _sauber(quelle.get("display_name"))
        if art == "journal" and name:
            einordnung = f"Fachzeitschrift: {name}"
        elif art == "repository":
            einordnung = f"Vorabdruck/Repositorium{': ' + name if name else ''}, nicht sicher begutachtet"
        else:
            einordnung = f"Veroeffentlichung{': ' + name if name else ''}"
        arbeiten.append({
            "id": "openalex:" + str(a.get("id", "")).rsplit("/", 1)[-1],
            "titel": titel,
            "abstract": _sauber(_abstract(a.get("abstract_inverted_index"))),
            "url": str(ort.get("landing_page_url") or a.get("doi") or a.get("id") or ""),
            "datum": str(a.get("publication_date", "") or ""),
            "einordnung": einordnung,
        })
    return arbeiten


def openalex_suchen(begriff: str, anzahl: int = 6) -> list[dict[str, str]]:
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode({
        "search": begriff,
        "filter": f"from_publication_date:{_datum_vor(60)},has_abstract:true",
        "per-page": str(anzahl),
        "mailto": "synapse-orb@users.noreply.github.com",
    })
    return openalex_lesen(json.loads(_holen(url).decode("utf-8", errors="replace")))


def news_suchen(begriff: str, anzahl: int = 4) -> list[dict[str, str]]:
    meldungen: list[dict[str, str]] = []
    try:
        from backend.knowledge.themenbrowser import bing_news

        meldungen = bing_news(begriff, anzahl=anzahl)
    except Exception as fehler:  # noqa: BLE001
        logger.info("Forschungslauf: Bing News zu '%s' fehlgeschlagen (%s).", begriff, fehler)
    if not meldungen:
        try:
            from backend.research.offene_quellen import schlagzeilen_suchen

            gefunden = schlagzeilen_suchen(begriff, limit=anzahl)
            liste = gefunden[0] if isinstance(gefunden, tuple) else gefunden
            meldungen = [
                {"titel": t.get("titel", ""), "url": t.get("url", ""), "text": t.get("beschreibung", ""),
                 "quelle": "", "datum": ""}
                for t in (liste or []) if isinstance(t, dict)
            ]
        except Exception as fehler:  # noqa: BLE001
            logger.info("Forschungslauf: Schlagzeilen zu '%s' fehlgeschlagen (%s).", begriff, fehler)
    return [
        {
            "id": "news:" + m["url"],
            "titel": m.get("titel", ""),
            "abstract": m.get("text", ""),
            "url": m["url"],
            "datum": m.get("datum", ""),
            "einordnung": f"Nachricht{': ' + m['quelle'] if m.get('quelle') else ''}",
            "nachricht": "1",
        }
        for m in meldungen
        if m.get("url") and m.get("titel")
    ]


_QUELLEN = {"arxiv": arxiv_suchen, "europepmc": europepmc_suchen, "openalex": openalex_suchen}


# ---------------------------------------------------------------------------
#  Wissenskarten
# ---------------------------------------------------------------------------

_ANWEISUNG = (
    "Du fasst neue wissenschaftliche Arbeiten und Fachnachrichten fuer Marc auf Deutsch zusammen. "
    "Fuer jeden Eintrag: 'titel' (deutsch, hoechstens 12 Woerter) und 'erkenntnis' (2 bis 3 Saetze: "
    "was untersucht wurde und was herauskam). Verwende NUR, was in der Zusammenfassung steht - "
    "nichts dazu erfinden, keine Zahlen ergaenzen. Wenn die Aussage vorlaeufig oder klein ist "
    "(Pilotstudie, Modellrechnung, Tierversuch), sag das. Antworte nur mit JSON: "
    '{"karten": [{"nr": 1, "titel": "...", "erkenntnis": "..."}]}'
)


def karten_schreiben(gebiet: str, arbeiten: list[dict[str, str]]) -> list[dict[str, str]]:
    """Deutsche Wissenskarten - mit Sprachmodell, sonst aus dem Original."""

    karten = {i: {"titel": a["titel"], "erkenntnis": a["abstract"][:450]} for i, a in enumerate(arbeiten, 1)}
    if not arbeiten:
        return []
    eingabe = "\n\n".join(
        f"[{i}] {a['titel']}\n{a['abstract'][:1800]}" for i, a in enumerate(arbeiten, 1)
    )
    try:
        from backend.knowledge.buchprojekt import sprachmodell

        antwort = sprachmodell(
            [{"role": "system", "content": _ANWEISUNG},
             {"role": "user", "content": f"Fachgebiet: {gebiet}\n\n{eingabe}"}],
            json_antwort=True, temperatur=0.2, zeitlimit=60, kostenlos=True,
        )
        roh = re.search(r"\{.*\}", antwort, flags=re.S)
        for karte in (json.loads(roh.group(0)).get("karten") or []) if roh else []:
            try:
                nr = int(karte.get("nr"))
            except (TypeError, ValueError):
                continue
            titel, text = _sauber(karte.get("titel")), _sauber(karte.get("erkenntnis"))
            if nr in karten and titel and len(text) > 40:
                karten[nr] = {"titel": titel[:160], "erkenntnis": text[:900]}
    except Exception as fehler:  # noqa: BLE001 - ohne Modell bleibt das Original.
        logger.info("Forschungslauf: Zusammenfassen fehlgeschlagen (%s) - Original bleibt.", fehler)
    ergebnis = []
    for i, arbeit in enumerate(arbeiten, 1):
        k = karten[i]
        text = (
            f"{k['erkenntnis']} Einordnung: {arbeit['einordnung']}."
            f"{' Veroeffentlicht ' + arbeit['datum'] + '.' if arbeit.get('datum') else ''}"
            f" Gebiet: {gebiet}. Original: «{arbeit['titel']}»."
        )
        ergebnis.append({"titel": k["titel"], "text": text, "url": arbeit["url"],
                         "art": "fachnachricht" if arbeit.get("nachricht") else "forschung"})
    return ergebnis


# ---------------------------------------------------------------------------
#  Der Lauf
# ---------------------------------------------------------------------------


def gebiet_lernen(gebiet: dict[str, Any], stand: dict[str, Any], *, pro_quelle: int = 3) -> list[dict[str, str]]:
    gesehen = set(stand.setdefault("gesehen", []))
    begriff = str(gebiet.get("suche") or gebiet["name"])
    neu: list[dict[str, str]] = []
    for quelle in gebiet.get("quellen") or ["openalex", "news"]:
        try:
            if quelle == "news":
                treffer = news_suchen(str(gebiet.get("news") or gebiet["name"]), anzahl=pro_quelle + 2)
            elif quelle in _QUELLEN:
                treffer = [a for a in _QUELLEN[quelle](begriff, pro_quelle * 2) if len(a.get("abstract", "")) >= 200]
            else:
                continue
        except Exception as fehler:  # noqa: BLE001 - eine Quelle darf nichts umwerfen.
            logger.info("Forschungslauf: %s zu '%s' fehlgeschlagen (%s).", quelle, begriff, fehler)
            continue
        frisch = [a for a in treffer if a["id"] not in gesehen and a["url"]][:pro_quelle]
        for arbeit in frisch:
            gesehen.add(arbeit["id"])
            stand["gesehen"].append(arbeit["id"])
        neu.extend(frisch)
    if not neu:
        return []
    karten = karten_schreiben(gebiet["name"], neu)
    try:
        from backend.knowledge.wissensbibliothek import bibliothek

        b = bibliothek()
        for karte in karten:
            b.merke(karte["titel"], karte["text"], quelle=karte["url"], art=karte["art"])
    except Exception:  # noqa: BLE001
        logger.exception("Forschungslauf: Ablegen fehlgeschlagen.")
        return []
    protokoll = stand.setdefault("protokoll", [])
    heute = time.strftime("%Y-%m-%d")
    for karte in karten:
        protokoll.append({
            "tag": heute,
            "gebiet": gebiet["name"],
            "titel": karte["titel"],
            "url": karte["url"],
            "art": karte["art"],
            "text": karte["text"][:2000],
        })
    stand["protokoll"] = protokoll[-1500:]
    return karten


def karte_kern(text: str, max_zeichen: int = 400) -> str:
    """Nur der Erkenntnisteil, ohne Einordnung/Gebiet/Original zum Vorlesen."""

    kern = " ".join(str(text or "").split(" Einordnung:")[0].split())
    if len(kern) > max_zeichen:
        kern = kern[: max_zeichen - 1].rsplit(" ", 1)[0] + " …"
    return kern


def einordnung_der_karte(text: str) -> str:
    """Die Quellen-Einordnung (Zeitschrift, Vorabdruck, Nachricht)."""

    _, _, rest = str(text or "").partition(" Einordnung:")
    einordnung = " ".join(rest.split(" Gebiet:", 1)[0].split())
    return einordnung.rstrip(".")[:160]


def bericht_kurz(neu: list[dict[str, str]], hoechstens: int = 3) -> str:
    """Ein kurzer gesprochener Auszug aus den neuesten Karten."""

    if not neu:
        return ""
    zeilen = []
    for eintrag in neu[:hoechstens]:
        zeilen.append(
            f"{eintrag.get('gebiet', 'Forschung')}: {eintrag.get('titel', 'Unbekannt')} "
            f"– {karte_kern(eintrag.get('text', ''), 220) or 'ohne Details'}"
        )
    return " Am wichtigsten: " + " | ".join(zeilen)


def lauf(*, nur: str = "", pro_quelle: int | None = None) -> dict[str, Any]:
    """Ein Forschungslauf ueber alle (oder ein) Gebiete."""

    pro = int(pro_quelle or _config("pro_quelle", 3) or 3)
    with _lock:
        stand = stand_lesen()
        auswahl = gebiete()
        if nur:
            auswahl = [g for g in auswahl if nur.casefold() in str(g["name"]).casefold()] or [
                {"name": nur, "suche": nur, "news": nur, "quellen": ["openalex", "arxiv", "europepmc", "news"]}
            ]
        bericht: dict[str, int] = {}
        neu: list[dict[str, str]] = []
        for gebiet in auswahl:
            karten = gebiet_lernen(gebiet, stand, pro_quelle=pro)
            bericht[gebiet["name"]] = len(karten)
            for karte in karten:
                neu.append({**karte, "gebiet": gebiet["name"]})
            stand_schreiben(stand)
        if not nur:
            stand["letzter_lauf"] = time.time()
        stand_schreiben(stand)
    gesamt = sum(bericht.values())
    logger.info("Forschungslauf: %d neue Karten (%s).", gesamt, ", ".join(f"{k}: {v}" for k, v in bericht.items() if v))
    return {"gesamt": gesamt, "gebiete": bericht, "neu": neu}


def neues(*, tage: int = 7, gebiet: str = "", hoechstens: int = 12) -> list[dict[str, str]]:
    """Was in den letzten Tagen gelernt wurde - fuer Bericht und Werkzeug."""

    grenze = _datum_vor(tage)
    eintraege = [
        e for e in reversed(stand_lesen().get("protokoll", []))
        if e.get("tag", "") >= grenze and (not gebiet or gebiet.casefold() in e.get("gebiet", "").casefold())
    ]
    return eintraege[:hoechstens]


def forschungskontext(frage: str, *, max_zeichen: int = 1200) -> str:
    """Neue Forschungskarten zur Frage - Zusatz fuer die Cloud-Modelle."""

    try:
        from backend.knowledge.selbstlernen import ist_wissensfrage
        from backend.knowledge.wissensbibliothek import bibliothek

        if not ist_wissensfrage(frage):
            return ""
        funde = [f for f in bibliothek().suche(frage, limit=6) if f.herkunft in ("forschung", "fachnachricht")][:3]
    except Exception:  # noqa: BLE001
        return ""
    if not funde:
        return ""
    kopf = (
        "NEUE FORSCHUNG aus deinem Forschungslauf (selbst gesammelt, mit Quelle). Nutze sie, wenn sie zur "
        "Frage passen, nenne dann kurz Herkunft und Einordnung (z. B. 'eine neue Studie in X' oder "
        "'ein noch nicht begutachteter Vorabdruck'). Widersprechen sie aelterem Wissen, nenne beide Seiten."
    )
    je = max(250, (max_zeichen - len(kopf)) // len(funde))
    zeilen = [f"• «{f.titel}» (gefunden {f.datum}; {f.quelle}): {f.text[:je]}" for f in funde]
    return "\n".join([kopf, *zeilen])


# ---------------------------------------------------------------------------
#  Interessen wachsen mit
# ---------------------------------------------------------------------------


def frage_zaehlen(begriff: str) -> None:
    begriff = " ".join(str(begriff or "").split()).strip().lower()
    if len(begriff) < 4:
        return
    with _lock:
        stand = stand_lesen()
        jetzt = time.time()
        zaehler = {k: [t for t in v if jetzt - t < 30 * 86400] for k, v in (stand.get("zaehler") or {}).items()}
        zaehler = {k: v for k, v in zaehler.items() if v}
        zaehler.setdefault(begriff, []).append(jetzt)
        stand["zaehler"] = dict(sorted(zaehler.items(), key=lambda kv: -len(kv[1]))[:300])
        dynamisch = list(stand.get("dynamisch", []))
        feste = {str(g.get("name", "")).casefold() for g in gebiete()}
        if len(zaehler[begriff]) >= 3 and begriff not in dynamisch and begriff not in feste:
            dynamisch.append(begriff)
            stand["dynamisch"] = dynamisch[-10:]
            logger.info("Forschungslauf: neues Interessengebiet '%s'.", begriff)
        stand_schreiben(stand)


# ---------------------------------------------------------------------------
#  Hintergrund
# ---------------------------------------------------------------------------


def _wochenbericht(stand: dict[str, Any]) -> None:
    eintraege = neues(tage=7, hoechstens=500)
    if not eintraege:
        return
    zaehlung: dict[str, int] = {}
    for e in eintraege:
        zaehlung[e["gebiet"]] = zaehlung.get(e["gebiet"], 0) + 1
    oben = sorted(zaehlung.items(), key=lambda kv: -kv[1])[:3]
    from backend.research.melden import melden

    melden(
        f"Mein Forschungs-Wochenbericht: Ich habe diese Woche {len(eintraege)} neue Erkenntnisse gelernt, "
        f"am meisten zu {', '.join(n for n, _ in oben)}. Frag mich zum Beispiel: Was ist neu in {oben[0][0]}?"
    )


def hintergrund_starten() -> None:
    """Startet den taeglichen Lauf (zuerst 15 Minuten nach dem Start)."""

    global _gestartet
    if _gestartet or not bool(_config("enabled", True)):
        return
    _gestartet = True

    def schleife() -> None:
        time.sleep(float(_config("erster_lauf_sekunden", 900)))
        while True:
            try:
                stand = stand_lesen()
                takt = float(_config("takt_stunden", 24)) * 3600
                if time.time() - float(stand.get("letzter_lauf", 0) or 0) >= takt:
                    bericht = lauf()
                    if bericht.get("gesamt") and bool(_config("tagesbericht", True)):
                        from backend.research.melden import melden

                        melden(
                            f"Der Forschungslauf ist fertig: {bericht['gesamt']} neue "
                            f"Erkenntnisse aufgenommen.{bericht_kurz(bericht.get('neu', []))}"
                        )
                stand = stand_lesen()
                woche = time.strftime("%G-%V")
                if (time.localtime().tm_wday == int(_config("bericht_wochentag", 6))
                        and stand.get("bericht_woche") != woche and bool(_config("wochenbericht", True))):
                    _wochenbericht(stand)
                    stand["bericht_woche"] = woche
                    stand_schreiben(stand)
            except Exception:  # noqa: BLE001
                logger.exception("Forschungslauf abgebrochen.")
            try:
                from backend.research.melden import offene_senden

                offene_senden()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1800)

    threading.Thread(target=schleife, name="forschungslauf", daemon=True).start()
    logger.info("Forschungslauf eingeplant (%d Gebiete).", len(gebiete()))
