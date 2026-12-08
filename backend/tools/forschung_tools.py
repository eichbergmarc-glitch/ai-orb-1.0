"""Werkzeuge zu Forschungslauf und Stellen-Waechter (28.11.2026)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from backend.system.logging_setup import get_logger
from backend.tools.base_tool import Tool, ToolParameter, ToolResult

logger = get_logger(__name__)


def _wahr(wert: Any) -> bool:
    return str(wert).strip().lower() in ("true", "1", "ja", "yes")


def forschungsbericht_angefragt(text: str, verlauf: str = "") -> bool:
    """True, wenn Marc eine Auskunft aus dem Lauf will - nicht einen Lauf starten.

    Die aktuelle Nachricht entscheidet ueber 'starten'; der Verlauf duerft
    bereits gefragte Fragen tragen ('zähl mir diese auch bitte').
    """

    aktuell = " ".join(str(text or "").lower().split())
    if not aktuell:
        return False
    if any(
        wort in aktuell
        for wort in (
            "starte einen", "starte sofort", "startet einen",
            "forschungslauf starten", "lernlauf starten",
        )
    ):
        return False
    k = " ".join(f"{aktuell} {verlauf}".lower().split())
    fragt = any(
        wort in k
        for wort in (
            "was hast du", "was habe ich", "was sind deine", "welche",
            "bericht", "erzähl", "erzaehle", "liste", "zähl", "zähl mir",
            "wie viel", "was ist neu", "was lernst du",
        )
    )
    thema = any(
        wort in k
        for wort in ("forschung", "studie", "wissenschaft", "erkenntnis", "gelernt", "neues", "neue", "lernen")
    )
    return fragt and thema


class ForschungNeuesTool(Tool):
    name = "forschung_neues"
    description = (
        "Berichtet, welche neuen wissenschaftlichen Erkenntnisse und Fachnachrichten du in deinem "
        "taeglichen Forschungslauf gelernt hast - mit Gebiet, Titel und Quelle. Benutze das bei "
        "'was ist neu in ...', 'was hast du Neues gelernt', 'neue Studien zu ...', 'Forschungsbericht'. "
        "'gebiet' leer = alle Gebiete; 'tage' = Zeitraum (Standard 7). Mit 'zeigen' = true erscheint "
        "die Liste auch im Browser."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("gebiet", "string", "Fachgebiet oder Teil davon, leer fuer alle.", required=False, default=""),
        ToolParameter("tage", "integer", "Wie viele Tage zurueck.", required=False, default=7),
        ToolParameter("zeigen", "boolean", "Auch im Browser zeigen.", required=False, default=False),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.research import forschungslauf as fl

        gebiet = str(arguments.get("gebiet", "") or "").strip()
        try:
            tage = max(1, min(int(arguments.get("tage") or 7), 90))
        except (TypeError, ValueError):
            tage = 7
        eintraege = await asyncio.to_thread(fl.neues, tage=tage, gebiet=gebiet, hoechstens=10)
        if not eintraege:
            letzter = fl.stand_lesen().get("letzter_lauf")
            return ToolResult.success(
                f"In den letzten {tage} Tagen habe ich {'zu ' + gebiet + ' ' if gebiet else ''}noch nichts Neues "
                f"gelernt{'' if letzter else ' - der erste Forschungslauf steht noch aus'}. "
                "Mit 'forschungslauf_starten' kann ich sofort nachsehen."
            )
        # Der Stand protokolliert seit dem Fix den Erkenntnisteil. Aeltere
        # Eintraege haben ihn nicht; der Wissensbestand nachschlagen, sonst
        # waere der Bericht nur eine Liste von Titeln.
        try:
            from backend.knowledge.wissensbibliothek import bibliothek

            wissen = bibliothek()
            for e in eintraege:
                if e.get("text"):
                    continue
                try:
                    funde = wissen.suche(e["titel"], limit=1)
                    if funde and str(funde[0].titel) == e["titel"]:
                        e["text"] = funde[0].text
                except Exception:  # noqa: BLE001 - ein fehlender Treffer ist kein Abbruch
                    logger.debug("Karte nicht im Wissensbestand gefunden: %s", e.get("titel"))
        except Exception:  # noqa: BLE001
            logger.debug("Wissensbestand für den Forschungsbericht nicht verfügbar.")

        zeilen = []
        for e in eintraege:
            kern = fl.karte_kern(e.get("text", ""), 400)
            einordnung = fl.einordnung_der_karte(e.get("text", ""))
            zeile = f"- [{e['gebiet']}] {e['titel']}: {kern or 'ohne Erkenntnis'}"
            if einordnung:
                zeile += f" (Einordnung: {einordnung})"
            zeile += f" ({e['url']})"
            zeilen.append(zeile)
        if _wahr(arguments.get("zeigen", False)):
            from backend.knowledge.themenbrowser import liste_zeigen

            liste_zeigen(
                f"Neu gelernt{': ' + gebiet if gebiet else ''}",
                [{"titel": e["titel"], "url": e["url"], "quelle": e["gebiet"], "datum": e.get("tag", "")} for e in eintraege],
                untertitel=f"Forschungslauf, letzte {tage} Tage", art="forschung",
            )
        return ToolResult.success(
            f"Neu gelernt in den letzten {tage} Tagen ({len(eintraege)}):\n" + "\n".join(zeilen)
            + "\nFasse fuer Marc das Wichtigste in eigenen Worten zusammen und sag, ob es begutachtete Studien "
            "oder Vorabdrucke sind (steht in deinem Wissen unter 'Einordnung').",
            anzahl=len(eintraege),
        )


class ForschungslaufStartenTool(Tool):
    name = "forschungslauf_starten"
    description = (
        "Startet sofort einen Forschungslauf: neue Studien (arXiv, Europe PMC/PubMed, OpenAlex) und "
        "Fachnachrichten holen, auf Deutsch zusammenfassen und dauerhaft in dein Wissen aufnehmen. "
        "'thema' leer = alle Fachgebiete; sonst nur dieses Thema (auch ein neues). Laeuft im Hintergrund; "
        "du meldest dich, wenn er fertig ist. Fuer 'starte einen Lernlauf zu ...', 'lerne die neueste "
        "Forschung zu ...', 'halte dein Wissen zu ... aktuell'."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("thema", "string", "Ein Thema, oder leer fuer alle Gebiete.", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.research import forschungslauf as fl
        from backend.research.melden import melden

        thema = " ".join(str(arguments.get("thema", "") or "").split())

        def laufen() -> None:
            try:
                bericht = fl.lauf(nur=thema)
                n = bericht["gesamt"]
                melden(
                    f"Der Forschungslauf{' zu ' + thema if thema else ''} ist fertig: "
                    + (f"{n} neue Erkenntnisse aufgenommen." if n else "nichts Neues gefunden.")
                    + (fl.bericht_kurz(bericht.get("neu", [])) if n else "")
                )
            except Exception:  # noqa: BLE001
                logger.exception("Forschungslauf auf Zuruf abgebrochen.")

        threading.Thread(target=laufen, name="forschungslauf-zuruf", daemon=True).start()
        return ToolResult.success(
            f"Forschungslauf{' zu ' + thema if thema else ' ueber alle Gebiete'} gestartet; er laeuft im "
            "Hintergrund und ich melde mich, wenn er fertig ist. Sag Marc das in einem kurzen Satz."
        )


class StellenZeigenTool(Tool):
    name = "stellen_zeigen"
    description = (
        "Zeigt die Stelleninserate, die dein Stellen-Waechter fuer Marc gefunden hat (Lager, Lagerist, "
        "Staplerfahrer, Call Center Inbound usw., Kanton Bern) und oeffnet sie im Browser. "
        "'nur_neue' = nur noch nicht gezeigte; 'jetzt_suchen' = vorher sofort neu suchen (dauert bis zu "
        "einer Minute). Fuer 'zeig mir die neuen Stellen', 'gibt es neue Stellen', 'such mir Stellen'."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("nur_neue", "boolean", "Nur noch nicht gezeigte Stellen.", required=False, default=False),
        ToolParameter("jetzt_suchen", "boolean", "Vorher sofort neu suchen.", required=False, default=False),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.research import stellenwaechter as sw

        neu_jetzt: list[dict[str, Any]] = []
        if _wahr(arguments.get("jetzt_suchen", False)):
            try:
                neu_jetzt = await asyncio.wait_for(
                    asyncio.to_thread(sw.pruefen, melden_wenn_neu=False), timeout=150
                )
            except asyncio.TimeoutError:
                return ToolResult.failure("Die Stellensuche dauerte zu lange; sie laeuft beim naechsten Mal weiter.")
        stellen = sw.liste(nur_neue=_wahr(arguments.get("nur_neue", False)))
        if not stellen:
            return ToolResult.success(
                "Ich habe noch keine passenden Stellen gefunden. Der Stellen-Waechter sucht alle 12 Stunden "
                "weiter und meldet sich, sobald etwas auftaucht."
            )
        from backend.knowledge.themenbrowser import liste_zeigen

        liste_zeigen(
            "Mögliche Stellen für dich",
            [{"titel": s["titel"], "url": s["url"], "text": s.get("text", ""), "quelle": s.get("quelle", ""),
              "datum": "neu" if not s.get("gezeigt") else s.get("gefunden", "")} for s in stellen],
            untertitel=", ".join(sw._config().get("berufe", [])[:3]) + " · " + str(sw._config().get("region", "")),
        )
        sw.als_gezeigt([s["url"] for s in stellen])
        zeilen = [f"- {s['titel']} ({s.get('quelle', '')})" for s in stellen[:10]]
        return ToolResult.success(
            f"{len(stellen)} Stellen im Browser geoeffnet"
            + (f", davon {len(neu_jetzt)} gerade neu gefunden" if neu_jetzt else "")
            + ":\n" + "\n".join(zeilen)
            + "\nSag Marc kurz, wie viele es sind und nenne die zwei passendsten; nicht alle vorlesen.",
            anzahl=len(stellen),
        )


def build_forschung_tools() -> list[Tool]:
    for name in ("forschungslauf", "stellenwaechter"):
        try:
            modul = __import__(f"backend.research.{name}", fromlist=["x"])
            modul.hintergrund_starten()
        except Exception:  # noqa: BLE001
            logger.info("%s nicht gestartet.", name, exc_info=True)
    return [ForschungNeuesTool(), ForschungslaufStartenTool(), StellenZeigenTool()]
