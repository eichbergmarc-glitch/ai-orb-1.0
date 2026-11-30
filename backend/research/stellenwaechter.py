"""Der Stellen-Waechter - Synapse macht von selbst auf neue Stellen aufmerksam (28.11.2026).

Marc will, dass Synapse ihn selbststaendig auf neue, passende Stellen
hinweist. Seit 29.11.2026 vor allem: Lager, Lagerist, Staplerfahrer und
Call Center Inbound (Kanton Bern und Umgebung).

Ablauf (alle ``stellen.takt_stunden``, Standard 12):

1. Fuer jeden Beruf aus ``stellen.berufe`` die normale Websuche des Orb,
   einmal frei und gezielt auf Stellenportalen (``stellen.portale``,
   z. B. jobs.ch, sozialinfo.ch, jobup.ch).
2. Behalten wird nur, was wirklich nach Inserat aussieht: Berufsbegriff im
   Titel oder Text, dazu ein Ort aus ``stellen.orte`` (oder die Region),
   und ein Stellenportal oder typische Inseratwoerter.
3. Neue Adressen kommen in ``stellen.json``. Gibt es neue, sagt Synapse es
   (ueber ``research.melden`` - aufs Handy oder am PC, nachts erst morgens).

Werkzeug ``stellen_zeigen`` listet die gefundenen Stellen und zeigt sie im
Themen-Browser; mit ``jetzt_suchen`` sucht es sofort.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from backend.system.logging_setup import get_logger

logger = get_logger(__name__)

_lock = threading.RLock()
_gestartet = False

STANDARD = {
    "berufe": ["Lagerist", "Lagermitarbeiter", "Staplerfahrer", "Logistiker", "Call Center Inbound"],
    "stichwoerter": ["lager", "logistik", "stapler", "kommission", "magazin", "warenein", "warenaus",
                     "call center", "callcenter", "call-center", "inbound", "kundendienst",
                     "kundenservice", "customer service", "hotline", "telefonist"],
    "region": "Kanton Bern",
    "orte": ["Bern", "Biel", "Thun", "Burgdorf", "Langenthal", "Langnau", "Interlaken", "Solothurn", "Olten",
             "Herzogenbuchsee", "Zofingen"],
    "portale": ["jobs.ch", "jobup.ch", "jobscout24.ch"],
    "zusatz": "",
}


def berufsstaemme(werte: dict[str, Any]) -> list[str]:
    """Woerter, an denen man ein passendes Inserat erkennt - aus der config.yaml."""

    staemme = [str(w).lower() for w in werte.get("stichwoerter", []) if str(w).strip()]
    for beruf in werte.get("berufe", []):
        staemme += [w.lower() for w in str(beruf).split() if len(w) >= 5]
    return list(dict.fromkeys(staemme))
_INSERATWOERTER = re.compile(
    r"\b(stelle|stellen|job|jobs|pensum|\d{2,3}\s?(-|–|bis)\s?\d{2,3}\s?%|\d{2,3}\s?%|"
    r"gesucht|wir suchen|m/w|w/m|w/m/d|m/w/d|mitarbeiter\w*|fachperson|praktikum|vakanz|bewerb\w*)\b",
    re.I,
)
_NICHT = re.compile(r"wikipedia|youtube|facebook\.com/(?!jobs)|lohnrechner|ausbildung\.ch/beruf|berufsberatung", re.I)


def _config() -> dict[str, Any]:
    try:
        from backend.config import get_config

        eintrag = get_config().get("stellen", None)
    except Exception:  # noqa: BLE001
        eintrag = None
    werte = dict(STANDARD)
    if isinstance(eintrag, dict):
        werte.update({k: v for k, v in eintrag.items() if v not in (None, "")})
    return werte


def _pfad() -> Path:
    try:
        from backend.utils.paths import get_data_dir

        ordner = get_data_dir()
    except Exception:  # noqa: BLE001
        ordner = Path.home() / ".ai-orb"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner / "stellen.json"


def lesen() -> dict[str, Any]:
    try:
        daten = json.loads(_pfad().read_text(encoding="utf-8"))
        return daten if isinstance(daten, dict) else {}
    except (OSError, ValueError):
        return {}


def schreiben(daten: dict[str, Any]) -> None:
    daten["stellen"] = list(daten.get("stellen", []))[-400:]
    try:
        _pfad().write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        logger.exception("Stellenliste liess sich nicht speichern.")


def _domain(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def anfragen(werte: dict[str, Any] | None = None) -> list[str]:
    werte = werte or _config()
    region = str(werte.get("region", "") or "")
    fragen: list[str] = []
    for beruf in werte.get("berufe", []):
        fragen.append(f"{beruf} Stelle {region} {werte.get('zusatz', '')}".strip())
        for portal in list(werte.get("portale", []))[:3]:
            fragen.append(f"site:{portal} {beruf} {region.replace('Kanton ', '')}".strip())
    return list(dict.fromkeys(" ".join(f.split()) for f in fragen))


def passt(treffer: dict[str, str], werte: dict[str, Any] | None = None) -> bool:
    """Ob ein Suchtreffer wie ein passendes Stelleninserat aussieht."""

    werte = werte or _config()
    url = str(treffer.get("url", ""))
    titel = str(treffer.get("titel", ""))
    text = f"{titel} {treffer.get('beschreibung', '')}"
    klein = f"{text} {url}".lower()
    if not url.startswith("http") or _NICHT.search(url):
        return False
    if not any(stamm in klein for stamm in berufsstaemme(werte)):
        return False
    orte = [str(o).lower() for o in werte.get("orte", [])]
    region = str(werte.get("region", "")).lower().replace("kanton ", "")
    if region:
        orte += [region, "kanton " + region]
    if orte and not any(re.search(rf"\b{re.escape(o)}\b", klein) for o in orte):
        return False
    portal = any(_domain(url).endswith(p) for p in werte.get("portale", []))
    return portal or bool(_INSERATWOERTER.search(text))


def suchen(werte: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Alle passenden Treffer der aktuellen Suche (noch ohne Abgleich)."""

    from backend.tools.web_tools import search_web

    werte = werte or _config()
    gefunden: dict[str, dict[str, str]] = {}
    for frage in anfragen(werte):
        try:
            treffer = search_web(frage, limit=8)
        except Exception as fehler:  # noqa: BLE001
            logger.info("Stellen-Waechter: Suche '%s' fehlgeschlagen (%s).", frage, fehler)
            continue
        for t in treffer:
            url = str(t.get("url", "")).split("#")[0]
            if url and url not in gefunden and passt(t, werte):
                gefunden[url] = {
                    "titel": " ".join(str(t.get("titel", "")).split())[:200],
                    "url": url,
                    "text": " ".join(str(t.get("beschreibung", "")).split())[:300],
                    "quelle": _domain(url),
                }
        time.sleep(1.0)
    return list(gefunden.values())


def neue_abgleichen(treffer: list[dict[str, str]]) -> list[dict[str, str]]:
    """Traegt neue Treffer ein und gibt nur die neuen zurueck."""

    with _lock:
        daten = lesen()
        bekannt = {s["url"] for s in daten.get("stellen", [])}
        neu = []
        heute = time.strftime("%Y-%m-%d")
        for t in treffer:
            if t["url"] in bekannt:
                continue
            eintrag = {**t, "gefunden": heute, "gezeigt": False}
            daten.setdefault("stellen", []).append(eintrag)
            bekannt.add(t["url"])
            neu.append(eintrag)
        daten["letzte_suche"] = time.time()
        schreiben(daten)
    return neu


def hinweis_text(neu: list[dict[str, str]]) -> str:
    if not neu:
        return ""
    if len(neu) == 1:
        kopf = f"Ich habe eine neue Stelle gefunden, die passen könnte: {neu[0]['titel']}"
        if neu[0].get("quelle"):
            kopf += f" auf {neu[0]['quelle']}"
        return kopf + ". Sag «zeig mir die neuen Stellen», dann öffne ich sie dir."
    beispiele = "; ".join(s["titel"] for s in neu[:2])
    return (f"Ich habe {len(neu)} neue Stellen gefunden, die passen könnten, zum Beispiel {beispiele}. "
            "Sag «zeig mir die neuen Stellen», dann öffne ich sie dir.")


def pruefen(*, melden_wenn_neu: bool = True) -> list[dict[str, str]]:
    neu = neue_abgleichen(suchen())
    logger.info("Stellen-Waechter: %d neue Stellen.", len(neu))
    if neu and melden_wenn_neu:
        from backend.research.melden import melden

        melden(hinweis_text(neu))
    return neu


def liste(*, nur_neue: bool = False, tage: int = 30) -> list[dict[str, Any]]:
    grenze = time.strftime("%Y-%m-%d", time.localtime(time.time() - tage * 86400))
    staemme = berufsstaemme(_config())
    # Nur, was zu den AKTUELLEN Berufen passt (29.11.2026: Wechsel von Sozial- zu Lagerstellen).
    stellen = [
        s for s in reversed(lesen().get("stellen", []))
        if s.get("gefunden", "") >= grenze
        and any(st in f"{s.get('titel', '')} {s.get('text', '')} {s.get('url', '')}".lower() for st in staemme)
    ]
    return [s for s in stellen if not s.get("gezeigt")] if nur_neue else stellen


def als_gezeigt(urls: list[str]) -> None:
    with _lock:
        daten = lesen()
        for s in daten.get("stellen", []):
            if s.get("url") in urls:
                s["gezeigt"] = True
        schreiben(daten)


def hintergrund_starten() -> None:
    global _gestartet
    werte = _config()
    if _gestartet or not bool(werte.get("enabled", True)):
        return
    _gestartet = True

    def schleife() -> None:
        time.sleep(float(werte.get("erster_lauf_sekunden", 1200)))
        while True:
            try:
                takt = float(_config().get("takt_stunden", 12)) * 3600
                if time.time() - float(lesen().get("letzte_suche", 0) or 0) >= takt:
                    pruefen()
                from backend.research.melden import offene_senden

                offene_senden()
            except Exception:  # noqa: BLE001
                logger.exception("Stellen-Waechter abgebrochen.")
            time.sleep(1800)

    threading.Thread(target=schleife, name="stellenwaechter", daemon=True).start()
    logger.info("Stellen-Waechter eingeplant (%s).", ", ".join(werte.get("berufe", [])))
