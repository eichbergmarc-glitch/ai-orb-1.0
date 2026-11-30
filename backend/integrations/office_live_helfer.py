# -*- coding: utf-8 -*-
"""Laeuft im Python von OpenOffice/LibreOffice (Python 2 oder 3), nicht im Orb.

Aktualisiert ein Dokument, das Marc gerade offen hat, ohne das Fenster zu
schliessen, springt an die geaenderte Stelle und schreibt den neuen Text dort
sichtbar hinein ("live"). Aufruf: python office_live_helfer.py auftrag.json
"""
from __future__ import print_function

import json
import os
import re
import shutil
import sys
import time

import uno
from com.sun.star.beans import PropertyValue


def _prop(name, wert):
    p = PropertyValue()
    p.Name = name
    p.Value = wert
    return p


def _verbinden(port):
    lokal = uno.getComponentContext()
    resolver = lokal.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", lokal)
    ctx = resolver.resolve("uno:socket,host=127.0.0.1,port=%d;urp;StarOffice.ComponentContext" % port)
    return ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)


def _gleich(a, b):
    return uno.fileUrlToSystemPath(a).lower().replace("\\", "/") == uno.fileUrlToSystemPath(b).lower().replace("\\", "/")


def _dokument_finden(desktop, url):
    aufzaehlung = desktop.getComponents().createEnumeration()
    while aufzaehlung.hasMoreElements():
        teil = aufzaehlung.nextElement()
        try:
            if teil.getURL() and _gleich(teil.getURL(), url):
                return teil
        except Exception:  # noqa: BLE001
            continue
    return None


def _ist_ueberschrift(absatz):
    try:
        return str(absatz.ParaStyleName).startswith("Heading")
    except Exception:  # noqa: BLE001
        return False


def _ebene(absatz):
    name = str(absatz.ParaStyleName)
    try:
        return int(name.rsplit("_", 1)[-1])
    except ValueError:
        return 9


def _abschnitt_absaetze(doc, ueberschrift):
    """Die Textabsaetze nach einer Ueberschrift bis zur naechsten gleich hohen."""

    ebene = _ebene(ueberschrift)
    aufzaehlung = doc.getText().createEnumeration()
    drin, absaetze = False, []
    while aufzaehlung.hasMoreElements():
        teil = aufzaehlung.nextElement()
        if not teil.supportsService("com.sun.star.text.Paragraph"):
            if drin:
                continue
            continue
        if drin:
            if _ist_ueberschrift(teil) and _ebene(teil) <= ebene:
                break
            if not _ist_ueberschrift(teil):
                absaetze.append(teil)
        elif doc.getText().compareRegionStarts(teil.getStart(), ueberschrift.getStart()) == 0:
            drin = True
    return absaetze


def _ueberschrift_finden(doc, fokus):
    such = doc.createSearchDescriptor()
    such.SearchString = fokus
    such.SearchCaseSensitive = False
    fund = doc.findFirst(such)
    erster = None
    while fund is not None:
        absatz = fund.getText().createTextCursorByRange(fund.getStart())
        absatz.gotoStartOfParagraph(False)
        absatz.gotoEndOfParagraph(True)
        enum = absatz.createEnumeration()
        teil = enum.nextElement() if enum.hasMoreElements() else None
        if teil is not None:
            if erster is None:
                erster = teil
            # Inhaltsverzeichnis ueberspringen, echte Ueberschrift nehmen
            if _ist_ueberschrift(teil):
                return teil
        fund = doc.findNext(fund.getEnd(), such)
    return erster


def _einfach(absatz):
    """Nur Absaetze ohne Formatwechsel werden neu getippt (sonst ginge Kursiv verloren)."""

    try:
        anzahl = 0
        teile = absatz.createEnumeration()
        while teile.hasMoreElements():
            teil = teile.nextElement()
            if teil.TextPortionType != "Text":
                return False
            anzahl += 1
        return anzahl <= 1
    except Exception:  # noqa: BLE001
        return False


def _tippen(doc, absaetze, hoechstens_sekunden):
    ansicht = doc.getCurrentController().getViewCursor()
    texte = [(a, a.getString()) for a in absaetze if a.getString().strip()]
    woerter = sum(len(t.split()) for _, t in texte) or 1
    pause = max(0.008, min(0.06, float(hoechstens_sekunden) / (woerter / 3.0)))
    for absatz, text in texte:
        if not _einfach(absatz):
            absatz.CharBackColor = 0xFFF1A8   # markieren statt tippen
            ansicht.gotoRange(absatz.getStart(), False)
            continue
        absatz.setString("")
        rahmen = absatz.getText()
        zeiger = rahmen.createTextCursorByRange(absatz.getStart())
        stuecke = text.split(" ")
        for i in range(0, len(stuecke), 3):
            teil = " ".join(stuecke[i:i + 3]) + (" " if i + 3 < len(stuecke) else "")
            rahmen.insertString(zeiger, teil, False)
            ansicht.gotoRange(zeiger, False)
            time.sleep(pause)
    time.sleep(1.2)
    for absatz, _ in texte:
        try:
            absatz.setPropertyToDefault("CharBackColor")
        except Exception:  # noqa: BLE001
            pass


def _ersetzen(auftrag):
    for _ in range(20):
        try:
            shutil.copyfile(auftrag["neu"], auftrag["ziel"])
            return True
        except (IOError, OSError):
            time.sleep(0.25)
    return False


# --- Direkt im offenen Dokument arbeiten (23.11.2026, abends) -----------------
# Das Neuladen ins selbe Fenster brachte OpenOffice auf Marcs PC zum Absturz
# ("Binary URP bridge already disposed"). Jetzt wird nur der betroffene
# Abschnitt im offenen Dokument ersetzt - Marcs eigene Korrekturen an anderen
# Stellen bleiben unangetastet - und danach gespeichert.

def _norm(text):
    return " ".join(str(text or "").split()).strip().lower()


def _absaetze_liste(doc):
    aus = []
    aufzaehlung = doc.getText().createEnumeration()
    while aufzaehlung.hasMoreElements():
        teil = aufzaehlung.nextElement()
        if teil.supportsService("com.sun.star.text.Paragraph"):
            aus.append(teil)
    return aus


def _ebene_von(absatz):
    try:
        ebene = int(absatz.OutlineLevel)
        if ebene > 0:
            return ebene
    except Exception:  # noqa: BLE001
        pass
    return 0


def _einfuegen(rahmen, zeiger, text, ansicht, pause):
    """Fuegt Text mit *kursiv* und **fett** ein; mit pause > 0 sichtbar Stueck fuer Stueck."""

    from com.sun.star.awt.FontSlant import ITALIC, NONE
    teile = re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*)", text)
    for teil in teile:
        if not teil:
            continue
        fett = teil.startswith("**") and teil.endswith("**")
        kursiv = not fett and teil.startswith("*") and teil.endswith("*") and len(teil) > 1
        inhalt = teil[2:-2] if fett else teil[1:-1] if kursiv else teil
        zeiger.CharPosture = ITALIC if kursiv else NONE
        zeiger.CharWeight = 150.0 if fett else 100.0
        if pause > 0:
            woerter = inhalt.split(" ")
            for i in range(0, len(woerter), 3):
                stueck = " ".join(woerter[i:i + 3]) + (" " if i + 3 < len(woerter) else "")
                rahmen.insertString(zeiger, stueck, False)
                if ansicht is not None:
                    ansicht.gotoRange(zeiger, False)
                time.sleep(pause)
        else:
            rahmen.insertString(zeiger, inhalt, False)
    zeiger.CharPosture = NONE
    zeiger.CharWeight = 100.0


def _abschnitt_ersetzen(doc, op, ansicht, sekunden):
    from com.sun.star.text.ControlCharacter import PARAGRAPH_BREAK

    absaetze = _absaetze_liste(doc)
    ziel = _norm(op["ueberschrift"])
    start = None
    for i, a in enumerate(absaetze):
        if _ebene_von(a) > 0 and _norm(a.getString()) == ziel:
            start = i
            break
    if start is None:
        return False
    kopf = absaetze[start]
    ebene = _ebene_von(kopf)
    ende = start
    for j in range(start + 1, len(absaetze)):
        e = _ebene_von(absaetze[j])
        if 0 < e <= ebene:
            break
        ende = j
    rahmen = doc.getText()
    zeiger = rahmen.createTextCursorByRange(kopf.getEnd())
    if ende > start:
        zeiger.gotoRange(absaetze[ende].getEnd(), True)
        zeiger.setString("")
    if ansicht is not None:
        ansicht.gotoRange(kopf.getStart(), False)
    neu = op.get("absaetze") or []
    woerter = sum(len(str(a.get("text", "")).split()) for a in neu) or 1
    pause = (max(0.006, min(0.05, float(sekunden) / (woerter / 3.0))) if op.get("tippen") else 0)
    for a in neu:
        rahmen.insertControlCharacter(zeiger, PARAGRAPH_BREAK, False)
        try:
            zeiger.ParaStyleName = a.get("stil") or "Text body"
        except Exception:  # noqa: BLE001
            zeiger.ParaStyleName = "Standard"
        _einfuegen(rahmen, zeiger, str(a.get("text", "")), ansicht, pause)
    return True


def bearbeiten(desktop, auftrag):
    doc = _dokument_finden(desktop, uno.systemPathToFileUrl(auftrag["ziel"]))
    if doc is None:
        print("NICHT_OFFEN")
        return
    ansicht = None
    try:
        ansicht = doc.getCurrentController().getViewCursor()
    except Exception:  # noqa: BLE001
        pass
    fehlend = []
    for op in auftrag.get("ops") or []:
        if not _abschnitt_ersetzen(doc, op, ansicht, auftrag.get("sekunden", 12)):
            fehlend.append(op["ueberschrift"])
    doc.store()
    print("FEHLT " + " | ".join(fehlend) if fehlend else "OK")


def speichern(desktop, auftrag):
    doc = _dokument_finden(desktop, uno.systemPathToFileUrl(auftrag["ziel"]))
    if doc is None:
        print("NICHT_OFFEN")
        return
    if doc.isModified():
        doc.store()
        print("GESPEICHERT")
    else:
        print("UNVERAENDERT")


def neu_laden(desktop, auftrag):
    """Fuer Umbauten (neue Kapitel, Reihenfolge, Titelbild): speichern, schliessen,
    Datei ersetzen, wieder oeffnen - ohne das absturzgefaehrdete Laden ins selbe Fenster."""

    ziel_url = uno.systemPathToFileUrl(auftrag["ziel"])
    doc = _dokument_finden(desktop, ziel_url)
    if doc is None:
        print("NICHT_OFFEN")
        return
    if doc.isModified():
        doc.store()
    doc.close(True)
    time.sleep(0.8)
    if not _ersetzen(auftrag):
        print("NICHT_ERSETZT")
        return
    neu = desktop.loadComponentFromURL(ziel_url, "_blank", 0, (_prop("Hidden", False),))
    fokus = (auftrag.get("fokus") or "").strip()
    if fokus:
        try:
            ueberschrift = _ueberschrift_finden(neu, fokus)
            if ueberschrift is not None:
                neu.getCurrentController().getViewCursor().gotoRange(ueberschrift.getStart(), False)
        except Exception:  # noqa: BLE001
            pass
    print("OK")


def main():
    auftrag = json.load(open(sys.argv[1]))
    try:
        desktop = _verbinden(int(auftrag.get("port", 2002)))
    except Exception as fehler:  # noqa: BLE001
        print("KEINE_VERBINDUNG", fehler)
        return
    art = auftrag.get("art", "")
    if art == "bearbeiten":
        return bearbeiten(desktop, auftrag)
    if art == "speichern":
        return speichern(desktop, auftrag)
    if art == "neu_laden":
        return neu_laden(desktop, auftrag)
    ziel_url = uno.systemPathToFileUrl(auftrag["ziel"])
    doc = _dokument_finden(desktop, ziel_url)
    if doc is None:
        print("NICHT_OFFEN")
        return
    rahmen = doc.getCurrentController().getFrame()
    try:
        doc.setModified(False)
    except Exception:  # noqa: BLE001
        pass
    versteckt = (_prop("Hidden", False),)
    try:
        # 1. Die neue Fassung in DASSELBE Fenster laden - das gibt die Originaldatei frei.
        rahmen.loadComponentFromURL(uno.systemPathToFileUrl(auftrag["neu"]), "_self", 0, versteckt)
        ersetzt = _ersetzen(auftrag)
        doc = rahmen.loadComponentFromURL(ziel_url, "_self", 0, versteckt)
    except Exception as fehler:  # noqa: BLE001
        # Rueckfall (23.11.2026, Fehler bei Marc): Dokument schliessen, Datei
        # ersetzen und im neuen Fenster wieder oeffnen.
        print("RUECKFALL", type(fehler).__name__, str(fehler)[:160])
        try:
            vorhanden = _dokument_finden(desktop, ziel_url)
            if vorhanden is not None:
                vorhanden.setModified(False)
                vorhanden.close(True)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.8)
        ersetzt = _ersetzen(auftrag)
        doc = desktop.loadComponentFromURL(ziel_url, "_blank", 0, versteckt)
    if not ersetzt:
        print("NICHT_ERSETZT")
        return
    try:
        os.remove(auftrag["neu"])
    except OSError:
        pass
    fokus = (auftrag.get("fokus") or "").strip()
    if fokus:
        ueberschrift = _ueberschrift_finden(doc, fokus)
        if ueberschrift is not None:
            ansicht = doc.getCurrentController().getViewCursor()
            ansicht.gotoRange(ueberschrift.getStart(), False)
            if auftrag.get("tippen") and _ist_ueberschrift(ueberschrift):
                _tippen(doc, _abschnitt_absaetze(doc, ueberschrift), auftrag.get("sekunden", 12))
            else:
                ueberschrift.CharBackColor = 0xFFF1A8
                time.sleep(2.0)
                ueberschrift.setPropertyToDefault("CharBackColor")
    try:
        doc.setModified(False)   # Inhalt entspricht der Datei
    except Exception:  # noqa: BLE001
        pass
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as fehler:  # noqa: BLE001
        print("FEHLER", type(fehler).__name__, str(fehler)[:200].replace("\n", " "))
