"""Werkzeuge fuer Buchprojekte (23.11.2026): schreiben, notieren, zitieren, exportieren.

Die eigentliche Arbeit steckt in backend.knowledge.buchprojekt; hier stehen
nur die Werkzeuge, mit denen Synapse sie bedient.
"""

from __future__ import annotations

import asyncio
import re
import os
import sys
from typing import Any

from backend.system.logging_setup import get_logger
from backend.tools.base_tool import Tool, ToolParameter, ToolResult

logger = get_logger(__name__)

_SCHREIBWEISE = (
    "Schreibweise im Text: Leerzeile = neuer Absatz; '## Titel' = Unterkapitel; "
    "'- ' = Aufzaehlung; '> ' = Blockzitat; **fett**, *kursiv*; Quellenverweis "
    "[@schluessel] oder [@schluessel, S. 12]; Abbildung [BILD: nummer]."
)


def _bp():
    from backend.knowledge import buchprojekt

    return buchprojekt


class _BuchWerkzeug(Tool):
    permission = "write_files"

    async def _lauf(self, funktion, *args, **kwargs) -> ToolResult:
        bp = _bp()
        try:
            return ToolResult.success(await asyncio.to_thread(funktion, *args, **kwargs))
        except bp.BuchFehler as fehler:
            return ToolResult.failure(str(fehler))
        except Exception as fehler:  # noqa: BLE001
            logger.exception("Buchwerkzeug %s gescheitert.", self.name)
            return ToolResult.failure(f"Das ging schief: {fehler}")


class BuchAnlegenTool(_BuchWerkzeug):
    name = "buch_anlegen"
    description = (
        "Legt ein Buchprojekt an (oder aktualisiert ein vorhandenes mit gleichem "
        "Titel: Autor, Untertitel, Gliederung). 'gliederung' = Kapitel mit "
        "Unterkapiteln in der Form 'Kapitel A: Unter 1; Unter 2 | Kapitel B: "
        "Unter 1; Unter 2'. Uebernimm dabei ALLE Kapitel und Unterkapitel, die "
        "Marc im Gespraech festgelegt hat - vollstaendig, in seinen Worten. "
        "Danach schreibst du Kapitel mit kapitel_schreiben."
    )
    parameters = (
        ToolParameter("titel", "string", "Titel des Buchs."),
        ToolParameter("gliederung", "string", "Kapitel: Unterkapitel; ... | naechstes Kapitel: ...",
                      required=False, default=""),
        ToolParameter("untertitel", "string", "Untertitel.", required=False, default=""),
        ToolParameter("autor", "string", "Autor.", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            titel = str(arguments.get("titel") or "")
            gliederung = str(arguments.get("gliederung") or arguments.get("kapitel") or "")
            try:
                daten = bp.anlegen(titel, untertitel=str(arguments.get("untertitel") or ""),
                                   autor=str(arguments.get("autor") or "Marc"))
                kopf = "Buchprojekt angelegt."
            except bp.BuchFehler:
                # 23.11.2026: Gibt es das Buch schon, wird es aktualisiert statt abgewiesen.
                daten = bp.laden(titel)
                kopf = "Das Buch gab es schon - aktualisiert."
            for feld in ("autor", "untertitel"):
                wert = str(arguments.get(feld) or "").strip()
                # "Marc" ueberschreibt nie den vollen Namen (am 23.11. wurde so
                # aus "Marc Eichberg" wieder "Marc").
                if wert and not (feld == "autor" and wert.lower() in daten.get("autor", "").lower()):
                    daten[feld] = wert
            bp.speichern(daten)
            ort = f"\nDas Dokument liegt in: {bp.ausgabe_ordner()}"
            if gliederung.strip():
                return kopf + "\n" + bp.gliederung_setzen(daten, gliederung) + ort
            return kopf + "\n" + bp.uebersicht(daten, mit_unterkapiteln=True) + ort

        return await self._lauf(tun)


class GliederungSetzenTool(_BuchWerkzeug):
    name = "gliederung_setzen"
    description = (
        "Setzt oder aendert die Gliederung (Inhaltsverzeichnis) des Buchs: alle "
        "Kapitel mit ihren Unterkapiteln, Form 'Kapitel A: Unter 1; Unter 2 | "
        "Kapitel B: ...'. Benutze das IMMER, wenn Marc Kapitel oder Unterkapitel "
        "festlegt oder aendert ('nimm das ins Inhaltsverzeichnis', 'uebernimm "
        "das'). Gib die vollstaendige Gliederung an; vorhandener Text bleibt "
        "erhalten. Sag nie, du haettest etwas ins Buch uebernommen, ohne dieses "
        "Werkzeug benutzt zu haben."
    )
    parameters = (
        ToolParameter("gliederung", "string", "Vollstaendige Gliederung."),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            return bp.gliederung_setzen(daten, str(arguments.get("gliederung") or "")) + f"\nDas Dokument liegt in: {bp.ausgabe_ordner()}"

        return await self._lauf(tun)


class BuchUebersichtTool(_BuchWerkzeug):
    name = "buch_uebersicht"
    description = (
        "Zeigt die Gliederung eines Buchprojekts (Kapitel, Wortzahl, Notizen, "
        "Quellen, Abbildungen) oder - ohne Angabe und wenn keines aktiv ist - "
        "alle Buchprojekte. 'buch' leer = das zuletzt bearbeitete."
    )
    permission = "read_files"
    parameters = (ToolParameter("buch", "string", "Titel des Buchs (optional).", required=False, default=""),)

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            try:
                return bp.uebersicht(bp.laden(str(arguments.get("buch") or "")), mit_unterkapiteln=True)
            except bp.BuchFehler:
                alle = bp.alle_buecher()
                if not alle:
                    raise
                return "Buchprojekte: " + "; ".join(b["titel"] for b in alle)

        return await self._lauf(tun)


class KapitelSchreibenTool(_BuchWerkzeug):
    name = "kapitel_schreiben"
    description = (
        "Schreibt oder ueberarbeitet ein Kapitel im Buchprojekt. Du verfasst den "
        "Text selbst - ausgearbeitet, in Marcs Ton, sachlich korrekt. 'kapitel' = "
        "Nummer oder Titel; 'modus': 'anhaengen' (Standard), 'ersetzen' (ganzes "
        "Kapitel neu), 'neu' (neues Kapitel, 'kapitel' = sein Titel), "
        "'umbenennen' ('text' = neuer Titel). Zitiere nur aus Quellen, die mit "
        "quelle_hinzufuegen erfasst sind, und woertlich nur, was du wirklich "
        "gelesen hast; Seitenzahlen nie erfinden. Lies vor dem Ueberarbeiten "
        "mit kapitel_lesen. " + _SCHREIBWEISE
    )
    parameters = (
        ToolParameter("kapitel", "string", "Kapitelnummer oder -titel."),
        ToolParameter("text", "string", "Der Kapiteltext in der Schreibweise oben."),
        ToolParameter("modus", "string", "anhaengen, ersetzen, neu oder umbenennen.", required=False,
                      default="anhaengen", choices=("anhaengen", "ersetzen", "neu", "umbenennen")),
        ToolParameter("unterkapitel", "string", "Nur dieses Unterkapitel schreiben/ersetzen (Nummer wie '2' "
                      "oder '1.2', oder Titel). Leer = ganzes Kapitel.", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            text = str(arguments.get("text") or "")
            modus = str(arguments.get("modus") or "anhaengen")
            unter = str(arguments.get("unterkapitel") or "").strip()
            pruefen = modus not in ("umbenennen",)
            korrekturen = 0
            # 23.11.2026: KEINE automatische Rechtschreibkorrektur mehr - sie veraenderte
            # Woerter, die Marc bewusst so geschrieben hatte. Nur noch auf Wunsch
            # (rechtschreibung_pruefen).
            if modus == "ersetzen" and not unter:
                k = daten["kapitel"][bp.kapitel_finden(daten, str(arguments.get("kapitel") or ""))]
                vorhandene = [t for t, inh in bp._abschnitte(k["text"]) if t and len(inh.split()) > 30]
                if len(vorhandene) >= 2:
                    raise bp.BuchFehler(
                        "Abgelehnt: Das wuerde das GANZE Kapitel mit allen geschriebenen Unterkapiteln ("
                        + ", ".join(vorhandene[:6]) + ") ersetzen. Schreibe nur das Unterkapitel, das Marc "
                        "verlangt hat (Parameter unterkapitel), und aendere nichts, worum er nicht gebeten hat.")
            if unter:
                meldung = bp.abschnitt_schreiben(daten, str(arguments.get("kapitel") or ""), unter, text,
                                                 modus="anhaengen" if modus == "anhaengen" else "ersetzen")
            else:
                meldung = bp.kapitel_schreiben(daten, str(arguments.get("kapitel") or ""), text, modus=modus)
            hinweise = bp.verweise_pruefen(daten, text) if pruefen else []
            if hinweise:
                meldung += "\nBITTE BEHEBEN:\n- " + "\n- ".join(hinweise)
            return meldung

        return await self._lauf(tun)


class KapitelLesenTool(_BuchWerkzeug):
    name = "kapitel_lesen"
    description = (
        "Liest ein Kapitel samt Notizen vor dem Ueberarbeiten oder Weiterschreiben "
        "- oder mit kapitel 'notizen' alle Notizen zum Buch, mit 'quellen' das "
        "Quellenverzeichnis mit den Schluesseln fuer [@...]."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("kapitel", "string", "Nummer, Titel, 'notizen' oder 'quellen'."),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            angabe = str(arguments.get("kapitel") or "").strip()
            if angabe.lower() == "quellen":
                if not daten["quellen"]:
                    return "Noch keine Quellen erfasst."
                return "\n".join(f"[@{k}] {bp.literatur_eintrag(q)}" for k, q in daten["quellen"].items())
            if angabe.lower() == "notizen":
                zeilen = [f"- ({n['datum']}) {n['text']}" for n in daten["notizen"]]
                for i, k in enumerate(daten["kapitel"], 1):
                    zeilen += [f"- Kap. {i} ({n['datum']}): {n['text']}" for n in k["notizen"]]
                return "\n".join(zeilen) or "Keine Notizen."
            i = bp.kapitel_finden(daten, angabe)
            k = daten["kapitel"][i]
            notizen = "\n".join(f"- {n['text']}" for n in k["notizen"])
            from backend.knowledge.schreibstil import fuer_schreiben

            return (f"Kapitel {i + 1}: {k['titel']}\n\n{k['text'] or '(leer)'}"
                    + (f"\n\nNotizen dazu:\n{notizen}" if notizen else ""))[:10000] + "\n\n" + fuer_schreiben(1500)

        return await self._lauf(tun)


class BuchNotizTool(_BuchWerkzeug):
    name = "buch_notiz"
    description = (
        "Haelt eine Notiz, Idee oder einen Gedanken zum Buch fest - zu einem "
        "Kapitel oder allgemein. Benutze das bei 'notier dir', 'halt fest', "
        "'Idee fuers Buch'. Schreib Marcs Gedanken moeglichst in seinen Worten auf."
    )
    parameters = (
        ToolParameter("text", "string", "Die Notiz."),
        ToolParameter("kapitel", "string", "Kapitel (optional).", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            return bp.notiz(daten, str(arguments.get("text") or ""), str(arguments.get("kapitel") or ""))

        return await self._lauf(tun)


class QuelleHinzufuegenTool(_BuchWerkzeug):
    name = "quelle_hinzufuegen"
    description = (
        "Erfasst eine Quelle im Buchprojekt und gibt ihren Schluessel zurueck "
        "(z. B. 'gabriel2013'), den du im Text als [@gabriel2013, S. 12] "
        "verwendest. Nur echte, ueberpruefte Angaben eintragen - nichts "
        "erfinden. Autor als 'Nachname, Vorname; Nachname, Vorname'."
    )
    parameters = (
        ToolParameter("autor", "string", "Autor(en)."),
        ToolParameter("jahr", "string", "Erscheinungsjahr."),
        ToolParameter("titel", "string", "Titel."),
        ToolParameter("verlag", "string", "Verlag (Buch).", required=False, default=""),
        ToolParameter("ort", "string", "Verlagsort.", required=False, default=""),
        ToolParameter("zeitschrift", "string", "Zeitschrift (Artikel).", required=False, default=""),
        ToolParameter("seiten", "string", "Seiten (Artikel).", required=False, default=""),
        ToolParameter("doi", "string", "DOI.", required=False, default=""),
        ToolParameter("url", "string", "Webadresse.", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            felder = {k: str(arguments.get(k) or "") for k in
                      ("autor", "jahr", "titel", "verlag", "ort", "zeitschrift", "seiten", "doi", "url")}
            if felder["url"] and not felder["doi"]:
                import datetime as _dt

                felder["abgerufen"] = _dt.date.today().strftime("%d.%m.%Y")
            schluessel = bp.quelle_hinzufuegen(daten, **felder)
            return f"Quelle erfasst als [@{schluessel}]: {bp.literatur_eintrag(daten['quellen'][schluessel])}"

        return await self._lauf(tun)


class LiteraturSuchenTool(_BuchWerkzeug):
    name = "literatur_suchen"
    description = (
        "Recherchiert wissenschaftliche Literatur (OpenAlex: ueber 250 Millionen "
        "Buecher und Artikel, frei) mit vollstaendigen Angaben fuer das "
        "Literaturverzeichnis - deutsche Werke zuerst, andere mit deutscher "
        "Uebersetzung von Titel und Inhalt, jeweils mit direktem Link zum Lesen. Mit 'aufnehmen' = Nummern (z. B. '1,3') werden "
        "Treffer gleich als Quellen ins Buch uebernommen. Fuer den Inhalt einer "
        "Quelle lies sie mit webseite_lesen (url/doi), bevor du daraus zitierst."
    )
    permission = "network"
    parameters = (
        ToolParameter("thema", "string", "Suchbegriffe (englisch findet oft mehr)."),
        ToolParameter("anzahl", "integer", "Wie viele Treffer (bis 10).", required=False, default=6),
        ToolParameter("aufnehmen", "string", "Trefferpositionen, die als Quelle ins Buch sollen.", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            try:
                anzahl = int(arguments.get("anzahl") or 6)
            except (TypeError, ValueError):
                anzahl = 6
            treffer = bp.literatur_suchen(str(arguments.get("thema") or ""), anzahl=anzahl)
            if not treffer:
                return "Keine Literatur gefunden - versuch andere oder englische Begriffe."
            zeilen = []
            for i, t in enumerate(treffer, 1):
                titel_de = t.get("titel_de")
                zeile = f"{i}. {bp.literatur_eintrag(t)}"
                if titel_de and titel_de.lower() != t.get("titel", "").lower():
                    zeile += f" [Deutsch: {titel_de}]"
                if t.get("lesen"):
                    zeile += f" {'Frei lesen' if t.get('frei') else 'Zum Werk'}: {t['lesen']}"
                text_de = t.get("kurzfassung_de") or (t.get("kurzfassung") if t.get("sprache") == "de" else "")
                if text_de:
                    zeile += f" Inhalt: {text_de[:220]}…"
                zeilen.append(zeile)
            wahl = [int(x) for x in str(arguments.get("aufnehmen") or "").replace(" ", "").split(",") if x.isdigit()]
            if wahl:
                daten = bp.laden(str(arguments.get("buch") or ""))
                aufgenommen = []
                for n in wahl:
                    if 1 <= n <= len(treffer):
                        felder = {k: v for k, v in treffer[n - 1].items()
                                  if k in ("autor", "jahr", "titel", "doi", "url", "verlag", "zeitschrift", "band", "seiten")}
                        aufgenommen.append(f"[@{bp.quelle_hinzufuegen(daten, **felder)}]")
                zeilen.append("Als Quellen aufgenommen: " + ", ".join(aufgenommen))
            return "\n".join(zeilen)

        return await self._lauf(tun)


class BuchBildTool(_BuchWerkzeug):
    name = "buch_bild"
    description = (
        "Fuegt eine Abbildung ins Buch ein. Die Bilddatei erzeugst du vorher mit "
        "bild_erzeugen (Illustration), diagramm_zeichnen (Zahlen), "
        "infografik_erstellen oder bild_suchen (freie Fotos) - deren Pfad gibst "
        "du hier an. Mit 'kapitel' haengt die Abbildung ans Kapitelende; sonst "
        "setzt du [BILD: nummer] selbst an die passende Stelle. Bei gefundenen "
        "Fotos immer die Quelle/Lizenz angeben."
    )
    parameters = (
        ToolParameter("datei", "string", "Pfad der Bilddatei."),
        ToolParameter("beschriftung", "string", "Bildunterschrift."),
        ToolParameter("kapitel", "string", "Kapitel, an dessen Ende sie kommt (optional).", required=False, default=""),
        ToolParameter("quelle", "string", "Bildquelle/Lizenz (z. B. 'Wikimedia Commons, CC BY-SA').",
                      required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            nummer = bp.bild_hinzufuegen(daten, str(arguments.get("datei") or ""),
                                         str(arguments.get("beschriftung") or ""),
                                         kapitel=str(arguments.get("kapitel") or ""),
                                         quelle=str(arguments.get("quelle") or ""))
            ort = "am Kapitelende eingefuegt" if arguments.get("kapitel") else "bereit - setze [BILD: %d] in den Text" % nummer
            return f"Abbildung {nummer} {ort}."

        return await self._lauf(tun)


class BuchExportierenTool(_BuchWerkzeug):
    name = "buch_exportieren"
    description = (
        "Erstellt aus dem Buchprojekt ein OpenOffice-Dokument (.odt) mit "
        "Titelseite, Inhaltsverzeichnis, Kapiteln, Abbildungen, Quellenverweisen "
        "und Literaturverzeichnis, legt es in Dokumente/Synapse-Buecher ab und "
        "oeffnet es. Benutze das bei 'erstell das Dokument', 'zeig mir das Buch', "
        "'exportier'."
    )
    parameters = (
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
        ToolParameter("oeffnen", "boolean", "Danach in OpenOffice oeffnen.", required=False, default=True),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            try:
                pfad, hinweise = bp.exportieren(daten)
            except bp.DokumentOffen as offen:
                # Office lief ohne Steuerverbindung (z. B. per Doppelklick geoeffnet):
                # sie nachtraeglich einschalten und es noch einmal live versuchen.
                try:
                    import time

                    from backend.integrations.office_live import oeffnen

                    oeffnen(offen.ziel)
                    time.sleep(3)
                    pfad, hinweise = bp.exportieren(daten)
                except bp.DokumentOffen:
                    return str(offen)
            if arguments.get("oeffnen", True) not in (False, "false", "False", 0) and sys.platform == "win32":
                try:
                    from backend.integrations.office_live import oeffnen

                    oeffnen(pfad)   # mit Steuerverbindung: spaetere Aenderungen erscheinen live
                except OSError:
                    hinweise.append("Kein Programm fuer .odt gefunden - OpenOffice oder LibreOffice installieren")
            text = (f"Dokument aktualisiert: {pfad}\n{bp.uebersicht(daten, mit_unterkapiteln=True)}\n"
                    "Seitenzahlen im Inhaltsverzeichnis: in OpenOffice Extras -> Verzeichnisse -> Aktualisieren.")
            if hinweise:
                text += "\nHinweise: " + "; ".join(hinweise)
            return text

        return await self._lauf(tun)


class LiteraturRechercheTool(_BuchWerkzeug):
    name = "literatur_recherche"
    description = (
        "Macht die Literaturrecherche fuer das Buch: sucht zu JEDEM Unterkapitel "
        "(oder nur zu einem Kapitel) passende Fachliteratur (OpenAlex, deutsch und "
        "englisch, ab 2005), erfasst die Funde als Quellen im Buch, notiert sie "
        "beim Kapitel und schreibt ein eigenes Dokument 'Literaturrecherche - "
        "<Titel>.odt' in Dokumente/Synapse-Buecher, das sich danach oeffnet. "
        "Dauert ein bis drei Minuten und laeuft im Hintergrund. Benutze das bei "
        "'mach eine Literaturrecherche', 'such Quellen fuer Kapitel 2'."
    )
    permission = "network"
    parameters = (
        ToolParameter("kapitel", "string", "Nur dieses Kapitel (Nummer/Titel); leer = ganzes Buch.",
                      required=False, default=""),
        ToolParameter("je_unterkapitel", "integer", "Quellen pro Unterkapitel (1-6).", required=False, default=3),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        import threading

        bp = _bp()
        try:
            daten = bp.laden(str(arguments.get("buch") or ""))
            kapitel = str(arguments.get("kapitel") or "")
            if kapitel.strip():
                bp.kapitel_finden(daten, kapitel)   # frueh pruefen, damit der Fehler hier ankommt
        except bp.BuchFehler as fehler:
            return ToolResult.failure(str(fehler))
        try:
            je = max(1, min(6, int(arguments.get("je_unterkapitel") or 3)))
        except (TypeError, ValueError):
            je = 3

        def hintergrund() -> None:
            try:
                pfad, bericht = bp.recherche(daten, kapitel=kapitel, je_unterkapitel=je)
                logger.info("Literaturrecherche fertig: %s (%s)", pfad, bericht)
                if sys.platform == "win32" and not bp._ist_offen(pfad):
                    from backend.integrations.office_live import oeffnen

                    oeffnen(pfad)
            except Exception:  # noqa: BLE001
                logger.exception("Literaturrecherche gescheitert.")

        threading.Thread(target=hintergrund, name="literaturrecherche", daemon=True).start()
        umfang = f"Kapitel {kapitel}" if kapitel.strip() else "alle Kapitel"
        return ToolResult.success(
            f"Literaturrecherche fuer {umfang} von „{daten['titel']}“ laeuft im Hintergrund "
            f"(ein bis drei Minuten). Danach oeffnet sich das Dokument 'Literaturrecherche - "
            f"{daten['titel']}.odt' in {bp.ausgabe_ordner()}, und die Quellen stehen im Buch. "
            "Sag Marc genau das - behaupte nicht, sie sei schon fertig."
        )


class UnterkapitelVorbereitenTool(_BuchWerkzeug):
    name = "unterkapitel_vorbereiten"
    description = (
        "IMMER aufrufen, bevor du mit Marc ein Unterkapitel schreibst ('schreib mit mir Kapitel 1.2', "
        "'weiter mit dem naechsten Abschnitt'). Liefert Gliederung, bisherigen Text, Marcs Notizen, die "
        "passenden Quellen mit Inhalt und Marcs Schreibstil. Leeres 'unterkapitel' = das naechste noch "
        "leere. Danach schreibst du genau dieses Unterkapitel und speicherst es mit kapitel_schreiben "
        "(kapitel, unterkapitel, text)."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("kapitel", "string", "Kapitelnummer oder -titel (bei '1.2' die 1)."),
        ToolParameter("unterkapitel", "string", "Nummer oder Titel des Unterkapitels (bei '1.2' die 2).",
                      required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            kapitel = str(arguments.get("kapitel") or "").strip()
            unter = str(arguments.get("unterkapitel") or "").strip()
            teil = __import__("re").fullmatch(r"(\d+)\.(\d+)", kapitel)
            if teil:
                kapitel, unter = teil.group(1), unter or teil.group(2)
            return bp.vorbereitung(bp.laden(str(arguments.get("buch") or "")), kapitel, unter)

        return await self._lauf(tun)


class SchreibstilLernenTool(_BuchWerkzeug):
    name = "schreibstil_lernen"
    description = (
        "Analysiert Marcs eigene Texte (Word, OpenOffice, PDF, Text) und merkt sich seinen Schreibstil "
        "dauerhaft; danach schreibst du Buchkapitel in diesem Stil. 'pfad' = Ordner oder Datei; leer = "
        "Marcs Dokumentordner. Mit pfad 'zeigen' gibst du das gespeicherte Stilprofil zurueck."
    )
    parameters = (
        ToolParameter("pfad", "string", "Ordner/Datei mit Marcs Texten, leer = Standardordner, 'zeigen'.",
                      required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.knowledge import schreibstil

        pfad = str(arguments.get("pfad") or "").strip()
        if pfad.lower() == "zeigen":
            profil = schreibstil.laden()
            return ToolResult.success(schreibstil.fuer_schreiben() if profil else
                                      "Noch kein Stilprofil - zuerst schreibstil_lernen ohne 'zeigen' aufrufen.")
        def tun() -> str:
            try:
                profil = schreibstil.lernen(pfad)
            except ValueError as fehler:
                raise _bp().BuchFehler(str(fehler)) from fehler
            w = profil["messwerte"]
            return (f"Schreibstil aus {len(profil['quellen'])} Texten gelernt und gespeichert "
                    f"({', '.join(profil['quellen'][:6])}{' …' if len(profil['quellen']) > 6 else ''}). "
                    f"Mittlere Satzlaenge {w.get('satzlaenge_mittel')} Woerter.\n"
                    + (profil.get("beschreibung") or ""))

        return await self._lauf(tun)


class RechtschreibungPruefenTool(_BuchWerkzeug):
    name = "rechtschreibung_pruefen"
    description = (
        "Prueft ein Kapitel (oder alle mit 'alle') auf Rechtschreibung, Grammatik und Zeichensetzung "
        "(Schweizer Hochdeutsch). Mit anwenden=true werden die sicheren Korrekturen uebernommen und das "
        "Dokument aktualisiert, sonst nur aufgelistet."
    )
    parameters = (
        ToolParameter("kapitel", "string", "Kapitelnummer, -titel oder 'alle'."),
        ToolParameter("anwenden", "boolean", "Korrekturen direkt uebernehmen.", required=False, default=False),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            angabe = str(arguments.get("kapitel") or "").strip()
            nummern = range(len(daten["kapitel"])) if angabe.lower() in ("alle", "", "buch") \
                else [bp.kapitel_finden(daten, angabe)]
            anwenden = str(arguments.get("anwenden")).lower() in ("true", "1", "ja")
            zeilen, summe = [], 0
            for i in nummern:
                k = daten["kapitel"][i]
                if not k["text"].strip():
                    continue
                funde = bp.rechtschreibung(k["text"])
                if anwenden:
                    k["text"], n = bp.korrigieren(k["text"], funde)
                    summe += n
                    rest = len(funde) - n
                    zeilen.append(f"Kapitel {i + 1}: {n} korrigiert" + (f", {rest} Stilhinweise offen" if rest else ""))
                else:
                    summe += len(funde)
                    zeilen.append(f"Kapitel {i + 1}: {len(funde)} Fundstellen")
                    zeilen += [f"  - «{f['stelle'].strip()}»: {f['meldung']}"
                               + (f" → {f['vorschlag']}" if f['vorschlag'] else "") for f in funde[:15]]
            if anwenden and summe:
                bp.speichern(daten)
            return "\n".join(zeilen) or "Kein Text zum Pruefen."

        return await self._lauf(tun)


class BuchAendernTool(_BuchWerkzeug):
    name = "buch_aendern"
    description = (
        "Aendert das Buch selbst: aktion 'untertitel' / 'titel' / 'autor' (wert = neuer Text, leer = "
        "entfernen) oder 'verschieben' (kapitel = welches, ziel = 'anfang', 'ende', Nummer, 'vor X' oder "
        "'nach X'). Fuer 'Untertitel ...', 'die Einleitung an den Anfang', 'Kapitel 3 nach hinten'. Das "
        "Dokument wird dabei erneuert - es entsteht keine neue Datei."
    )
    parameters = (
        ToolParameter("aktion", "string", "untertitel, titel, autor oder verschieben.",
                      choices=("untertitel", "titel", "autor", "verschieben")),
        ToolParameter("wert", "string", "Neuer Titel/Untertitel/Autor.", required=False, default=""),
        ToolParameter("kapitel", "string", "Beim Verschieben: Kapitelnummer oder -titel.", required=False, default=""),
        ToolParameter("ziel", "string", "Beim Verschieben: anfang, ende, Nummer, 'vor X', 'nach X'.",
                      required=False, default="anfang"),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            aktion = str(arguments.get("aktion") or "").strip().lower()
            if aktion == "verschieben":
                return bp.kapitel_verschieben(daten, str(arguments.get("kapitel") or ""),
                                              str(arguments.get("ziel") or "anfang"))
            if aktion in ("untertitel", "titel", "autor"):
                return bp.eigenschaften_setzen(daten, **{aktion: str(arguments.get("wert") or "")})
            raise bp.BuchFehler("aktion muss untertitel, titel, autor oder verschieben sein.")

        return await self._lauf(tun)


class AbschnittVerfassenTool(_BuchWerkzeug):
    name = "abschnitt_verfassen"
    description = (
        "Schreibt einen Teil des Buchs SELBST und speichert ihn direkt im Buch (live im offenen Dokument): "
        "ein Kapitel ohne Unterkapitel (z. B. die Einleitung) oder ein Unterkapitel - in Marcs Stil, mit "
        "seinen Notizen und Quellen. Fuer 'schreib eine neue Einleitung', 'schreib Kapitel 2.3', 'die "
        "Einleitung gefaellt mir nicht'. 'wunsch' = Marcs Vorgaben. Lies den Text danach NICHT vor."
    )
    parameters = (
        ToolParameter("kapitel", "string", "Kapitelnummer oder -titel (z. B. 'Einleitung' oder '2')."),
        ToolParameter("unterkapitel", "string", "Unterkapitel (Nummer oder Titel), leer = ganzes Kapitel.",
                      required=False, default=""),
        ToolParameter("wunsch", "string", "Marcs Vorgaben zu Inhalt und Ton.", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            kapitel = str(arguments.get("kapitel") or "").strip()
            unter = str(arguments.get("unterkapitel") or "").strip()
            teil = __import__("re").fullmatch(r"(\d+)\.(\d+)", kapitel)
            if teil:
                kapitel, unter = teil.group(1), unter or teil.group(2)
            if kapitel.startswith("__neu__"):   # Einleitung/Vorwort gibt es noch nicht
                kapitel = kapitel[7:]
                bp.kapitel_schreiben(daten, kapitel, "", modus="neu")
                daten = bp.laden(str(arguments.get("buch") or ""))
            ziel = bp.ausgabe_ordner() / (__import__("re").sub(r'[<>:"/\\|?*]', "", daten["titel"][:60]).strip()
                                         + ".odt")
            if sys.platform == "win32" and not bp._ist_offen(ziel):
                try:   # Marc soll zusehen koennen
                    from backend.integrations.office_live import oeffnen

                    oeffnen(ziel)
                    __import__("time").sleep(6)
                except OSError:
                    pass
            return bp.verfassen(daten, kapitel, unter, str(arguments.get("wunsch") or ""))

        return await self._lauf(tun)


class QuellenEinarbeitenTool(_BuchWerkzeug):
    name = "quellen_einarbeiten"
    description = (
        "Setzt die bei der Recherche gefundenen Quellen als wissenschaftliche Verweise in den vorhandenen "
        "Buchtext (nur dort, wo sie die Aussage stuetzen) und erneuert das Quellen- und Literaturverzeichnis "
        "am Ende des Buchs (APA, im Inhaltsverzeichnis). Fuer 'fuege die Quellen im Text an', 'leg das "
        "Quellenverzeichnis an', 'wo ist das Literaturverzeichnis'. Keine neue Recherche."
    )
    parameters = (
        ToolParameter("kapitel", "string", "Nur dieses Kapitel (leer = ganzes Buch).", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            return bp.belege_einarbeiten(bp.laden(str(arguments.get("buch") or "")), str(arguments.get("kapitel") or ""))

        return await self._lauf(tun)


class TitelbildTool(_BuchWerkzeug):
    name = "titelbild_erstellen"
    description = (
        "Erzeugt ein Titelbild (Buchumschlag, Hochformat) fuer das Buch und setzt es als erste Seite ins "
        "Dokument. 'beschreibung' = Marcs Wunsch fuer das Motiv (leer = passend zum Thema). Ein neuer Aufruf "
        "ersetzt das bisherige Titelbild. Mit beschreibung 'entfernen' wird es wieder herausgenommen."
    )
    parameters = (
        ToolParameter("beschreibung", "string", "Motivwunsch, z. B. 'Erde im Morgenlicht, Hand haelt Saemling'.",
                      required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            daten = bp.laden(str(arguments.get("buch") or ""))
            wunsch = str(arguments.get("beschreibung") or "").strip()
            if wunsch.lower() in ("entfernen", "weg", "loeschen", "löschen"):
                daten.pop("titelbild", None)
                return "Titelbild entfernt." + bp.dokument_hinweis(bp.speichern(daten))
            return bp.titelbild_erzeugen(daten, wunsch)

        return await self._lauf(tun)


class HoerbuchTool(_BuchWerkzeug):
    name = "hoerbuch_erstellen"
    description = (
        "Macht aus dem Buch ein Hoerbuch: eine MP3 je Unterkapitel (zum Durchspringen) plus Wiedergabeliste, "
        "im Ordner 'Hoerbuch - <Titel>' neben dem Buch. Laeuft im Hintergrund (je nach Laenge 10-40 Minuten), "
        "der Ordner oeffnet sich, wenn es fertig ist. 'kapitel' = nur dieses Kapitel (Nummer), leer = ganzes Buch. "
        "Ein zweiter Aufruf waehrend des Laufs meldet den Stand."
    )
    parameters = (
        ToolParameter("kapitel", "string", "Nur dieses Kapitel (Nummer), leer = ganzes Buch.", required=False, default=""),
        ToolParameter("buch", "string", "Titel des Buchs (leer = aktuelles).", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        bp = _bp()

        def tun() -> str:
            from backend.knowledge import hoerbuch

            daten = bp.laden(str(arguments.get("buch") or ""))
            kap = str(arguments.get("kapitel") or "").strip()
            if kap.lower().startswith("letzt"):
                kap = str(len(daten["kapitel"]))
            nur = bp.kapitel_finden(daten, kap) + 1 if kap else None
            ordner = bp.ausgabe_ordner() / f"Hoerbuch - {hoerbuch._dateiname(daten['titel'])}"
            spuren = hoerbuch.abschnitte_des_buchs(daten)
            woerter = sum(len(s[2].split()) for s in spuren if not nur or s[0].startswith(f"{nur:02d}"))

            def fertig(bericht: dict) -> None:
                logger.info("Hoerbuch fertig: %s", bericht)
                if sys.platform == "win32":
                    try:
                        os.startfile(bericht["ordner"])  # type: ignore[attr-defined]
                    except OSError:
                        pass

            stand = hoerbuch.im_hintergrund(daten, ordner, nur_kapitel=nur, danach=fertig)
            if stand.startswith("LAEUFT"):
                return f"Das Hoerbuch wird gerade erstellt: {stand[7:] or 'laeuft'}"
            minuten = round(woerter / 150)
            return (f"Hoerbuch wird im Hintergrund erstellt ({woerter} Woerter, etwa {minuten} Minuten Hoerzeit). "
                    f"Es entsteht in {ordner}; der Ordner oeffnet sich, wenn alles fertig ist. "
                    "Sag Marc das in einem Satz - behaupte NICHT, es sei schon fertig.")

        return await self._lauf(tun)


class HoerbuchAusDateiTool(Tool):
    """Hoerbuch aus einer beliebigen Textdatei (27.11.2026)."""

    name = "hoerbuch_aus_datei"
    description = (
        "Macht aus einer Textdatei (Word, OpenOffice, PDF, TXT, Markdown) ein Hoerbuch mit einer MP3 je Kapitel "
        "plus Wiedergabeliste. Kapitel werden aus den Ueberschriften erkannt (Formatvorlagen, 'Kapitel 3', "
        "'2.1 Titel', '# Titel'); ohne Ueberschriften wird in Teile von etwa 15 Minuten geteilt. 'datei' = Pfad, "
        "Name einer im Chat angehaengten Datei oder Teil des Dateinamens (gesucht in Dokumente, Downloads, "
        "Desktop). Laeuft im Hintergrund; der Ordner oeffnet sich, wenn es fertig ist."
    )
    permission = "write_files"
    parameters = (
        ToolParameter("datei", "string", "Pfad oder Dateiname (leer = zuletzt angehaengte Datei).",
                      required=False, default=""),
    )

    @staticmethod
    def _finden(angabe: str):
        from pathlib import Path

        a = angabe.strip().strip('"')
        if a and Path(a).is_file():
            return Path(a)
        try:
            from backend.knowledge import anhaenge

            return anhaenge.finden(a)
        except Exception:  # noqa: BLE001
            pass
        if not a:
            return None
        endungen = {".txt", ".md", ".docx", ".odt", ".pdf", ".rtf"}
        heim = Path.home()
        orte = [heim / "OneDrive" / "Dokumente", heim / "Documents", heim / "Downloads", heim / "Desktop",
                heim / "OneDrive" / "Desktop"]
        treffer = []
        for ort in orte:
            if not ort.is_dir():
                continue
            for p in ort.rglob("*"):
                if p.suffix.lower() in endungen and a.lower() in p.name.lower() and not p.name.startswith(".~lock"):
                    treffer.append(p)
                if len(treffer) > 20:
                    break
        return max(treffer, key=lambda p: p.stat().st_mtime) if treffer else None

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        def tun() -> str:
            from backend.knowledge import hoerbuch

            pfad = self._finden(str(arguments.get("datei") or ""))
            if pfad is None:
                return ("FEHLER: Datei nicht gefunden. Frag Marc nach dem Namen oder bitte ihn, sie im Chat "
                        "anzuhaengen (Bueroklammer).")
            titel, spuren = hoerbuch.spuren_aus_datei(pfad)
            if not spuren:
                return f"FEHLER: In {pfad.name} steht kein lesbarer Text."
            ordner = pfad.parent / f"Hoerbuch - {hoerbuch._dateiname(titel)}"
            woerter = sum(len(s[2].split()) for s in spuren)

            def fertig(bericht: dict) -> None:
                logger.info("Hoerbuch aus Datei fertig: %s", bericht)
                if sys.platform == "win32":
                    try:
                        os.startfile(bericht["ordner"])  # type: ignore[attr-defined]
                    except OSError:
                        pass

            stand = hoerbuch.im_hintergrund({"titel": titel}, ordner, spuren=spuren, danach=fertig)
            if stand.startswith("LAEUFT"):
                return f"Dieses Hoerbuch wird gerade erstellt: {stand[7:] or 'laeuft'}"
            namen = ", ".join(s[0][3:] for s in spuren[:8]) + (" …" if len(spuren) > 8 else "")
            return (f"Hoerbuch aus {pfad.name} wird im Hintergrund erstellt: {len(spuren)} Kapitel ({namen}), "
                    f"{woerter} Woerter, etwa {round(woerter / 150)} Minuten Hoerzeit. Es entsteht in {ordner}; der "
                    "Ordner oeffnet sich, wenn alles fertig ist. Sag Marc das kurz - NICHT behaupten, es sei fertig.")

        try:
            ausgabe = await asyncio.to_thread(tun)
        except Exception as fehler:  # noqa: BLE001
            logger.exception("Hoerbuch aus Datei gescheitert.")
            return ToolResult.failure(f"Das ging schief: {fehler}")
        return ToolResult.failure(ausgabe[8:]) if ausgabe.startswith("FEHLER: ") else ToolResult.success(ausgabe)


class VideoErstellenTool(Tool):
    """Erklaervideo fuer YouTube aus dem Buch oder einer Textdatei (27.11.2026)."""

    name = "video_erstellen"
    description = (
        "Macht aus dem Buch (oder einer Textdatei) ein YouTube-Video: Sprecherstimme, passende KI-Bilder mit "
        "Kamerafahrten und Zooms, Titeltafeln je Kapitel, 1920x1080. Dazu Untertitel (.srt) und Kapitelmarken fuer "
        "die YouTube-Beschreibung. 'kapitel' = nur dieses Kapitel (Nummer, empfohlen - ein ganzes Buch dauert "
        "Stunden), leer = alles. 'datei' = statt des Buchs eine Datei. Laeuft im Hintergrund; der Ordner oeffnet "
        "sich am Ende. Hochladen macht Marc selbst."
    )
    permission = "write_files"
    parameters = (
        ToolParameter("kapitel", "string", "Kapitelnummer (leer = alles).", required=False, default=""),
        ToolParameter("datei", "string", "Textdatei statt des Buchs (Pfad/Name), leer = Buch.", required=False,
                      default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        def tun() -> str:
            from backend.knowledge import buchprojekt as bp, hoerbuch, video

            datei = str(arguments.get("datei") or "").strip()
            kap = str(arguments.get("kapitel") or "").strip()
            if datei:
                pfad = HoerbuchAusDateiTool._finden(datei)
                if pfad is None:
                    return "FEHLER: Datei nicht gefunden."
                titel, spuren = hoerbuch.spuren_aus_datei(pfad)
                untertitel, basis = "", pfad.parent
            else:
                daten = bp.laden("")
                titel, untertitel, basis = daten["titel"], daten.get("untertitel", ""), bp.ausgabe_ordner()
                spuren = hoerbuch.abschnitte_des_buchs(daten)
            if kap:
                if kap.lower().startswith("letzt"):
                    nummern = [int(s[0][:2]) for s in spuren if s[0][:2].isdigit() and s[0][:2] != "00"]
                    n = max(nummern) if nummern else 0
                else:
                    n = int(re.sub(r"\D", "", kap) or 0)
                kopf = [s for s in spuren if s[0].startswith("00 ")]
                spuren = kopf + [s for s in spuren if s[0].startswith(f"{n:02d}")]
                titel_video = f"{titel} - Kapitel {n}"
            else:
                titel_video = titel
            if len([s for s in spuren if s[2].strip()]) == 0:
                return "FEHLER: In diesem Teil steht noch kein Text."
            woerter = sum(len(s[2].split()) for s in spuren)
            minuten = max(1, round(woerter / 150))
            ordner = basis / f"Video - {hoerbuch._dateiname(titel_video)}"

            def fertig(bericht: dict) -> None:
                logger.info("Video fertig: %s", bericht)
                if sys.platform == "win32":
                    try:
                        os.startfile(bericht["ordner"])  # type: ignore[attr-defined]
                    except OSError:
                        pass

            stand = video.im_hintergrund(titel_video, untertitel, spuren, ordner, danach=fertig)
            if stand.startswith("LAEUFT"):
                return f"Das Video wird gerade erstellt: {stand[7:] or 'laeuft'}"
            bilder = sum(max(1, min(video.HOECHSTENS_BILDER, -(-len(s[2].split()) * 60 // 150 // video.SEKUNDEN_JE_BILD)))
                         for s in spuren if s[2].strip())
            return (f"Video wird im Hintergrund erstellt: etwa {minuten} Minuten lang, rund {bilder} Bilder, "
                    f"Herstellung etwa {max(5, minuten * 2)}-{max(10, minuten * 4)} Minuten. Es entsteht in {ordner} "
                    "(MP4, Untertitel, Kapitelmarken fuer YouTube); der Ordner oeffnet sich am Ende. "
                    "Sag Marc das kurz - NICHT behaupten, es sei fertig.")

        try:
            ausgabe = await asyncio.to_thread(tun)
        except Exception as fehler:  # noqa: BLE001
            logger.exception("Video gescheitert.")
            return ToolResult.failure(f"Das ging schief: {fehler}")
        return ToolResult.failure(ausgabe[8:]) if ausgabe.startswith("FEHLER: ") else ToolResult.success(ausgabe)


def build_buch_tools() -> list[Tool]:
    return [BuchAnlegenTool(), GliederungSetzenTool(), BuchUebersichtTool(), KapitelSchreibenTool(), KapitelLesenTool(),
            BuchNotizTool(), QuelleHinzufuegenTool(), LiteraturSuchenTool(), LiteraturRechercheTool(), BuchBildTool(),
            BuchExportierenTool(), UnterkapitelVorbereitenTool(), SchreibstilLernenTool(),
            RechtschreibungPruefenTool(), BuchAendernTool(),
            AbschnittVerfassenTool(), QuellenEinarbeitenTool(),
            TitelbildTool(), HoerbuchTool(), HoerbuchAusDateiTool(),
            VideoErstellenTool()]
