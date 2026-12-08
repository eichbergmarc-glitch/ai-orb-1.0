"""Buchprojekte: Synapse hilft Marc beim Schreiben (23.11.2026).

Ein Buch ist eine kleine JSON-Datei mit Kapiteln, Notizen, Quellen und
Bildern (``<daten>/buecher/<kurzname>/buch.json``). Daraus entsteht auf
Knopfdruck ein OpenDocument-Text (.odt) fuer OpenOffice/LibreOffice: mit
Titelseite, Inhaltsverzeichnis, Kapiteln, Abbildungen mit Beschriftung,
Zitaten im Text und Literaturverzeichnis.

## Schreibweise im Kapiteltext

Bewusst schlicht, damit das Sprachmodell sie sicher trifft:

* Leerzeile = neuer Absatz
* ``## Abschnitt`` = Unterkapitel, ``### ...`` = Unter-Unterkapitel
* ``- Punkt`` = Aufzaehlung
* ``> Text`` = eingeruecktes Zitat (Blockzitat)
* ``**fett**`` und ``*kursiv*``
* ``[@gabriel2013]`` oder ``[@gabriel2013, S. 12]`` = Quellenverweis.
  Im Dokument wird daraus "(Gabriel 2013, S. 12)", und die Quelle
  erscheint im Literaturverzeichnis.
* ``[BILD: 3]`` = Abbildung Nummer 3 an dieser Stelle

Das .odt wird ohne Zusatzbibliothek geschrieben (ein ZIP mit XML-Dateien).
Das Inhaltsverzeichnis ist ein echtes Verzeichnis: Es steht fertig im
Dokument und laesst sich in OpenOffice jederzeit aktualisieren
(Rechtsklick -> Verzeichnis aktualisieren).
"""

from __future__ import annotations

import datetime as _dt
import html
import json
import re
import shutil
import threading
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

_SPERRE = threading.RLock()


class BuchFehler(RuntimeError):
    """Meldung fuer Marc - der Text ist fuer ihn bestimmt."""


# --- Ablage -------------------------------------------------------------------

def _wurzel() -> Path:
    from backend.utils.paths import get_data_dir

    ordner = get_data_dir() / "buecher"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner


def kurzname(titel: str) -> str:
    roh = unicodedata.normalize("NFKD", str(titel or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", roh.lower()).strip("-")[:40] or "buch"


def ausgabe_ordner() -> Path:
    """Wo die fertigen Dokumente landen: Dokumente/Synapse-Buecher."""

    home = Path.home()
    for kandidat in (home / "OneDrive" / "Dokumente", home / "OneDrive" / "Documents",
                     home / "Documents", home / "Dokumente"):
        if kandidat.is_dir():
            ziel = kandidat / "Synapse-Buecher"
            ziel.mkdir(parents=True, exist_ok=True)
            return ziel
    ziel = _wurzel() / "export"
    ziel.mkdir(parents=True, exist_ok=True)
    return ziel


def _pfad(name: str) -> Path:
    return _wurzel() / name / "buch.json"


def alle_buecher() -> list[dict[str, Any]]:
    ergebnis = []
    for datei in sorted(_wurzel().glob("*/buch.json")):
        try:
            ergebnis.append(json.loads(datei.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return ergebnis


def aktuelles() -> str:
    datei = _wurzel() / "aktuell.txt"
    return datei.read_text(encoding="utf-8").strip() if datei.exists() else ""


def laden(buch: str = "") -> dict[str, Any]:
    """Laedt ein Buch nach Titel, Kurzname oder Teil davon - leer = das aktuelle."""

    gesucht = str(buch or "").strip()
    with _SPERRE:
        if not gesucht:
            gesucht = aktuelles()
            if not gesucht:
                raise BuchFehler("Es gibt noch kein Buchprojekt. Lege zuerst eines mit buch_anlegen an.")
        k = kurzname(gesucht)
        if _pfad(k).exists():
            daten = json.loads(_pfad(k).read_text(encoding="utf-8"))
        else:
            passende = [b for b in alle_buecher()
                        if k in b["kurzname"] or gesucht.lower() in b["titel"].lower()]
            if len(passende) != 1:
                namen = ", ".join(b["titel"] for b in alle_buecher()) or "keine"
                raise BuchFehler(f"Buch '{gesucht}' nicht eindeutig gefunden. Vorhanden: {namen}.")
            daten = passende[0]
        (_wurzel() / "aktuell.txt").write_text(daten["kurzname"], encoding="utf-8")
    try:   # 23.11.2026: Marcs Korrekturen im Dokument gelten - vor jeder Aenderung uebernehmen
        korrekturen_uebernehmen(daten)
    except Exception:  # noqa: BLE001
        pass
    return daten


#: 23.11.2026: Sprech-Markup der Stimme (<emphasis>, <breath>, <pause 0.4> ...)
#: gehoert nie ins Buch - das Modell schrieb es mit in den Text.
_SPRECHMARKUP = re.compile(
    r"</?\s*(?:emphasis|breath|pause|slow|fast|leise|laut|whisper|fluester\w*|prosody|break|say-as|sub|"
    r"lachen|seufzen|smile|laugh|sigh|speak|voice|p|s)\b[^>]{0,60}>", re.I)


def ohne_sprechmarkup(text: str) -> str:
    sauber = _SPRECHMARKUP.sub("", str(text or ""))
    return re.sub(r"[ \t]{2,}", " ", sauber)


def _ohne_doppelte(text: str) -> str:
    """Entfernt wortgleich wiederholte laengere Absaetze (z. B. doppelt angehaengte Einleitung)."""

    gesehen: set[str] = set()
    aus = []
    for absatz in re.split(r"\n\s*\n", str(text or "")):
        schluessel = " ".join(absatz.split())
        if len(schluessel) > 80 and not schluessel.startswith("#"):
            if schluessel in gesehen:
                continue
            gesehen.add(schluessel)
        aus.append(absatz)
    return "\n\n".join(aus)


def _saeubern(daten: dict[str, Any]) -> None:
    for feld in ("titel", "untertitel", "autor"):
        if daten.get(feld):
            daten[feld] = ohne_sprechmarkup(daten[feld]).strip()
    for k in daten.get("kapitel", []):
        k["titel"] = ohne_sprechmarkup(k["titel"]).strip()
        k["text"] = _ohne_doppelte(ohne_sprechmarkup(k["text"]))
        for n in k.get("notizen", []):
            n["text"] = ohne_sprechmarkup(n["text"])
    for n in daten.get("notizen", []):
        n["text"] = ohne_sprechmarkup(n["text"])


def speichern(daten: dict[str, Any], *, fokus: str = "", tippen: bool = False,
              bereiche: list[tuple[int, str | None]] | None = None) -> str:
    _saeubern(daten)
    with _SPERRE:
        pfad = _pfad(daten["kurzname"])
        pfad.parent.mkdir(parents=True, exist_ok=True)
        daten["geaendert"] = _dt.datetime.now().isoformat(timespec="seconds")
        zwischen = pfad.with_suffix(".tmp")
        zwischen.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
        if pfad.exists():
            shutil.copy(pfad, pfad.with_suffix(".bak"))   # eine Sicherung der letzten Fassung
        zwischen.replace(pfad)
        (_wurzel() / "aktuell.txt").write_text(daten["kurzname"], encoding="utf-8")
    # 23.11.2026: Nach jeder Aenderung liegt das Dokument sofort aktuell in
    # Dokumente/Synapse-Buecher. Vorher entstand es nur, wenn das Modell
    # ausdruecklich buch_exportieren aufrief - und das tat es oft nicht
    # ("Ich speichere es jetzt ... einen Moment"), sodass Marc vor einem
    # leeren Ordner stand.
    try:
        exportieren(daten, fokus=fokus, tippen=tippen, bereiche=bereiche)
        return "aktualisiert"
    except DokumentOffen:
        return "offen"   # wird automatisch nachgereicht, sobald Marc das Dokument schliesst
    except Exception as fehler:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).info("Dokument nicht automatisch erneuert: %s", fehler)
        return "fehler"


# --- Bearbeiten ---------------------------------------------------------------

def anlegen(titel: str, *, untertitel: str = "", autor: str = "Marc", kapitel: list[str] | None = None) -> dict[str, Any]:
    titel = " ".join(str(titel or "").split())
    if not titel:
        raise BuchFehler("Das Buch braucht einen Titel.")
    k = kurzname(titel)
    if _pfad(k).exists():
        raise BuchFehler(f"Ein Buch '{titel}' gibt es schon - ich arbeite damit weiter.")
    daten = {
        "titel": titel, "untertitel": untertitel.strip(), "autor": autor.strip() or "Marc",
        "kurzname": k, "angelegt": _dt.date.today().isoformat(),
        "kapitel": [{"titel": t.strip(), "text": "", "notizen": []} for t in (kapitel or []) if t.strip()],
        "notizen": [], "quellen": {}, "bilder": [],
    }
    speichern(daten)
    return daten


def gliederung_lesen(text: str) -> list[tuple[str, list[str]]]:
    """'Kapitel A: Unter 1; Unter 2 | Kapitel B: ...' (oder je Kapitel eine Zeile)."""

    ergebnis = []
    for teil in re.split(r"\s*(?:\||\n)\s*", str(text or "")):
        teil = re.sub(r"^\s*(?:kapitel\s*)?\d+[.):]?\s+", "", teil.strip(), flags=re.I)
        if not teil:
            continue
        titel, _, rest = teil.partition(":")
        unter = [re.sub(r"^\s*(?:\d+(?:\.\d+)*[.)]?|[-*•])\s*", "", u).strip() for u in re.split(r"\s*;\s*", rest)]
        ergebnis.append((titel.strip(), [u for u in unter if u]))
    return ergebnis


def gliederung_setzen(daten: dict[str, Any], gliederung: str) -> str:
    """Setzt Kapitel und Unterkapitel. Vorhandener Text bleibt erhalten:
    Ein Kapitel mit gleichem Titel wird nur um fehlende Unterkapitel ergaenzt."""

    eintraege = gliederung_lesen(gliederung)
    if not eintraege:
        raise BuchFehler("Die Gliederung ist leer. Form: 'Kapitel: Unterkapitel; Unterkapitel | naechstes Kapitel: ...'")
    alt = {k["titel"].lower(): k for k in daten["kapitel"]}
    neu = []
    for titel, unter in eintraege:
        k = alt.pop(titel.lower(), None) or {"titel": titel, "text": "", "notizen": []}
        vorhanden = {m.lower() for m in re.findall(r"^##\s+(.+)$", k["text"], re.M)}
        fehlend = [u for u in unter if u.lower() not in vorhanden]
        if fehlend:
            k["text"] = (k["text"].rstrip() + "\n\n" + "\n\n".join(f"## {u}" for u in fehlend)).strip()
        neu.append(k)
    # Kapitel, die in der neuen Gliederung fehlen, aber schon Text haben, gehen nicht verloren
    neu += [k for k in alt.values() if k["text"].strip() and not re.fullmatch(r"(\s*##[^\n]*\s*)*", k["text"])]
    daten["kapitel"] = neu
    speichern(daten)
    return "Gliederung gespeichert.\n" + uebersicht(daten, mit_unterkapiteln=True)


def kapitel_finden(daten: dict[str, Any], angabe: str | int) -> int:
    """'3', 3, 'Kapitel 3' oder ein Teil des Titels -> Index."""

    text = str(angabe or "").strip()
    nummer = re.fullmatch(r"(?:kapitel\s*)?(\d{1,3})\.?", text, re.I)
    if nummer:
        i = int(nummer.group(1)) - 1
        if 0 <= i < len(daten["kapitel"]):
            return i
        raise BuchFehler(f"Kapitel {i + 1} gibt es nicht - das Buch hat {len(daten['kapitel'])} Kapitel.")
    passende = [i for i, k in enumerate(daten["kapitel"]) if text.lower() in k["titel"].lower()]
    if len(passende) == 1:
        return passende[0]
    namen = "; ".join(f"{i + 1}. {k['titel']}" for i, k in enumerate(daten["kapitel"]))
    raise BuchFehler(f"Welches Kapitel? Vorhanden: {namen or 'noch keine'}.")


#: 23.11.2026: Was KEIN Buchtext ist - Werkzeugaufrufe ('kapitel_schreiben("...",
#: """') und Saetze ueber die Arbeit am Buch ("Die Einleitung steht jetzt ganz
#: vorne ...", "Ich habe die Quellen eingefuegt"). Beides stand im Buch.
_CODEZEILE = re.compile(r'^\s*(?:[a-z_]{4,}\s*\(|"""|\'\'\'|```|\)\s*$|["\']?\s*\)\s*$|\{\s*"|\}\s*$)')
_META = re.compile(
    r"\b(steht (?:jetzt|nun)|stehen (?:jetzt|nun)|wurde[n]? (?:jetzt |nun )?(?:eingefügt|eingefuegt|hinzugefügt|"
    r"hinzugefuegt|ergänzt|ergaenzt|angepasst|verschoben|gespeichert|aktualisiert)|ich habe|habe ich|ich füge|"
    r"ich fuege|füge ich|fuege ich|ich werde|ich schreibe|ich setze|wird als (?:prägnante |praegnante )?überschrift|"
    r"direkt nach dem inhaltsverzeichnis|ganz vorne im buch|ans ende des buch|im dokument|ins dokument|"
    r"synapse|marc,|lieber marc|wie gewünscht|wie gewuenscht|hier (?:ist|folgt|kommt) (?:die|der|das|eine|ein)\b)",
    re.I)
#: 23.11.2026: Saetze UEBER das Kapitel ("Es behandelt die wichtigsten technischen
#: Entwicklungen ...", "Dieses Kapitel zeigt ...") - Marc will sie nicht im Buch.
_UEBER_KAPITEL = re.compile(
    r"^es (?:behandelt|beleuchtet|gibt einen (?:überblick|ueberblick)|widmet sich|befasst sich|thematisiert|"
    r"beschreibt|erläutert|erlaeutert|untersucht|bietet einen)\b"
    r"|^(?:dieses kapitel|das kapitel|dieser abschnitt|der abschnitt|das unterkapitel|dieses unterkapitel|"
    r"im folgenden|in diesem (?:kapitel|abschnitt|unterkapitel)|im (?:nächsten|naechsten|folgenden) "
    r"(?:kapitel|abschnitt|unterkapitel))\b[^.!?]{0,200}?\b(?:behandelt|beleuchtet|"
    r"zeigt|gibt einen (?:überblick|ueberblick)|stellt[^.!?]{0,80}vor|widmet sich|befasst sich|geht[^.!?]{0,60}ein|"
    r"untersucht|thematisiert|beschreibt|erläutert|erlaeutert|fasst[^.!?]{0,40}zusammen|bietet)\b", re.I)

#: Rueckfragen an Marc gehoeren ins Gespraech, nicht ins Buch.
_RUECKFRAGE = re.compile(
    r"\b(soll ich|sollen wir|möchtest du|moechtest du|willst du|passt (?:der|das|es|dir|so)|gefällt (?:dir|es)|"
    r"gefaellt (?:dir|es)|sag mir|sag bescheid|lass mich wissen|fertig geschrieben|ist fertig|wurde gespeichert|"
    r"ist gespeichert|und gespeichert)\b", re.I)
_STRUKTUR = re.compile(r"\b(einleitung|kapitel|unterkapitel|untertitel|inhaltsverzeichnis|dokument|buch\w*|"
                       r"verzeichnis|abschnitt|quellen|text|entwurf|fassung)\b", re.I)


def ohne_anweisungen(text: str) -> tuple[str, int]:
    """Entfernt Werkzeugcode und Saetze ueber die Arbeit am Buch. Rueckgabe: (Text, entfernte Teile)."""

    weg = 0
    zeilen = []
    for zeile in str(text or "").splitlines():
        # 'kapitel_schreiben("Einleitung", "Die Frage ...' -> nur den Aufruf weg, Text behalten
        aufruf = re.match(r'^\s*[a-z_]{4,}\s*\(\s*(?:"[^"\n]{0,80}"\s*,\s*)*(?:"""|\'\'\'|"|\')?', zeile)
        if aufruf and aufruf.end() < len(zeile.rstrip()):
            zeile = zeile[aufruf.end():]
            weg += 1
        elif _CODEZEILE.match(zeile):
            weg += 1
            continue
        zeile = re.sub(r'^\s*"""|"""\s*\)?\s*$|(?<=[.!?…])\s*["\']\s*\)\s*$', "", zeile)
        # Rest eines Aufrufs: ...Text.", "ersetzen")  /  ...Text.""", modus="neu")
        zeile = re.sub(r'(?<=[.!?…])\s*(?:"""|["\'])\s*,\s*(?:\w+\s*=\s*)?["\'][a-z_]{2,20}["\']\s*\)\s*$', "", zeile)
        zeilen.append(zeile)
    absaetze = []
    for absatz in re.split(r"\n\s*\n", "\n".join(zeilen)):
        knapp = " ".join(absatz.split())
        if not knapp:
            continue
        if knapp.startswith("#") or knapp.startswith(">") or knapp.startswith("- "):
            absaetze.append(absatz.strip())
            continue
        saetze = re.split(r"(?<=[.!?…])\s+", knapp)
        behalten = [s for s in saetze if not ((_META.search(s) and _STRUKTUR.search(s)) or _RUECKFRAGE.search(s)
                                              or _UEBER_KAPITEL.search(s.strip()))]
        weg += len(saetze) - len(behalten)
        if behalten:
            absaetze.append(" ".join(behalten))
    return "\n\n".join(absaetze).strip(), weg


def kapitel_schreiben(daten: dict[str, Any], kapitel: str, text: str, *, modus: str = "anhaengen",
                      position: int | None = None) -> str:
    text = str(text or "").strip()
    if modus != "umbenennen":
        text, _weg = ohne_anweisungen(text)
    if modus == "neu" or (not daten["kapitel"] and kapitel):
        eintrag = {"titel": kapitel.strip() or f"Kapitel {len(daten['kapitel']) + 1}", "text": text, "notizen": []}
        vorne = eintrag["titel"].lower() in ("einleitung", "vorwort", "prolog", "geleitwort", "zur einfuehrung",
                                             "zur einführung", "einführung", "einfuehrung")
        if position and 1 <= position <= len(daten["kapitel"]) + 1:
            daten["kapitel"].insert(position - 1, eintrag)
        elif vorne:   # 23.11.2026: eine Einleitung gehoert an den Anfang, nicht ans Ende
            daten["kapitel"].insert(0, eintrag)
        else:
            daten["kapitel"].append(eintrag)
        stelle = daten["kapitel"].index(eintrag) + 1
        return (f"Neues Kapitel „{eintrag['titel']}“ angelegt ({len(text.split())} Wörter, Stelle {stelle})."
                + dokument_hinweis(speichern(daten, fokus=eintrag["titel"], tippen=True)))
    i = kapitel_finden(daten, kapitel)
    k = daten["kapitel"][i]
    if modus == "ersetzen":
        k["text"] = text
    elif modus == "umbenennen":
        k["titel"] = text
    else:
        k["text"] = (k["text"].rstrip() + "\n\n" + text).strip()
    stand = speichern(daten, fokus=k["titel"], tippen=True, bereiche=[(i, None)])
    return f"Kapitel {i + 1} „{k['titel']}“: jetzt {len(k['text'].split())} Wörter." + dokument_hinweis(stand)


def notiz(daten: dict[str, Any], text: str, kapitel: str = "") -> str:
    eintrag = {"text": str(text).strip(), "datum": _dt.datetime.now().strftime("%d.%m.%Y %H:%M")}
    if not eintrag["text"]:
        raise BuchFehler("Die Notiz ist leer.")
    if str(kapitel or "").strip():
        i = kapitel_finden(daten, kapitel)
        daten["kapitel"][i]["notizen"].append(eintrag)
        ort = f"zu Kapitel {i + 1} „{daten['kapitel'][i]['titel']}“"
    else:
        daten["notizen"].append(eintrag)
        ort = "zum Buch"
    speichern(daten)
    return f"Notiz {ort} festgehalten."


def quellen_schluessel(daten: dict[str, Any], autor: str, jahr: str) -> str:
    nachname = re.split(r"[,;&]| und | and ", str(autor or "anonym"))[0].strip().split()[-1:] or ["anonym"]
    basis = kurzname(nachname[0]).replace("-", "") + re.sub(r"\D", "", str(jahr))[:4]
    schluessel, n = basis or "quelle", 1
    while schluessel in daten["quellen"]:
        n += 1
        schluessel = f"{basis}{chr(96 + n)}"
    return schluessel


def quelle_hinzufuegen(daten: dict[str, Any], **felder: str) -> str:
    autor = str(felder.get("autor") or "").strip()
    titel = str(felder.get("titel") or "").strip()
    if not titel:
        raise BuchFehler("Die Quelle braucht mindestens einen Titel.")
    # Doppelte vermeiden (gleiche DOI oder gleicher Titel)
    for schluessel, q in daten["quellen"].items():
        if (felder.get("doi") and q.get("doi") == felder.get("doi")) or q.get("titel", "").lower() == titel.lower():
            return schluessel
    schluessel = quellen_schluessel(daten, autor, str(felder.get("jahr") or "o.J."))
    daten["quellen"][schluessel] = {k: str(v).strip() for k, v in felder.items() if str(v or "").strip()}
    speichern(daten)
    return schluessel


def bild_hinzufuegen(daten: dict[str, Any], datei: str, beschriftung: str, *, kapitel: str = "",
                     quelle: str = "") -> int:
    pfad = Path(str(datei or "").strip().strip('"'))
    if not pfad.is_file():
        raise BuchFehler(f"Die Bilddatei {pfad} gibt es nicht.")
    if pfad.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"):
        raise BuchFehler("Nur Bilder (png, jpg, gif) lassen sich einfügen.")
    nummer = len(daten["bilder"]) + 1
    ziel_ordner = _pfad(daten["kurzname"]).parent / "bilder"
    ziel_ordner.mkdir(parents=True, exist_ok=True)
    ziel = ziel_ordner / f"bild{nummer}{pfad.suffix.lower()}"
    shutil.copy(pfad, ziel)
    daten["bilder"].append({"nummer": nummer, "datei": str(ziel), "beschriftung": beschriftung.strip(),
                            "quelle": quelle.strip()})
    if str(kapitel or "").strip():
        i = kapitel_finden(daten, kapitel)
        daten["kapitel"][i]["text"] = (daten["kapitel"][i]["text"].rstrip() + f"\n\n[BILD: {nummer}]").strip()
    speichern(daten)
    return nummer


def uebersicht(daten: dict[str, Any], *, mit_unterkapiteln: bool = False) -> str:
    zeilen = [f"„{daten['titel']}“" + (f" – {daten['untertitel']}" if daten.get("untertitel") else "")
              + f" von {daten.get('autor', 'Marc')}"]
    gesamt = 0
    for i, k in enumerate(daten["kapitel"], 1):
        woerter = len(re.sub(r"^##+\s+.*$", "", k["text"], flags=re.M).split())
        gesamt += woerter
        zeilen.append(f"{i}. {k['titel']} – {woerter} Wörter" + (f", {len(k['notizen'])} Notizen" if k["notizen"] else ""))
        if mit_unterkapiteln:
            zeilen += [f"   {i}.{j} {u}" for j, u in enumerate(re.findall(r"^##\s+(.+)$", k["text"], re.M), 1)]
    zeilen.append(f"Insgesamt {gesamt} Wörter, {len(daten['quellen'])} Quellen, {len(daten['bilder'])} Abbildungen, "
                  f"{len(daten['notizen'])} Notizen zum Buch.")
    return "\n".join(zeilen)


# --- Zitieren -----------------------------------------------------------------

def _autor_kurz(autor: str) -> str:
    personen = [p.strip() for p in re.split(r";| und | and |&", autor or "") if p.strip()]
    if not personen:
        return "o. A."
    nachnamen = []
    for p in personen:
        nachnamen.append(p.split(",")[0].strip() if "," in p else p.split()[-1])
    if len(nachnamen) == 1:
        return nachnamen[0]
    if len(nachnamen) == 2:
        return f"{nachnamen[0]} & {nachnamen[1]}"
    return f"{nachnamen[0]} et al."


def verweis_text(q: dict[str, Any], zusatz: str = "") -> str:
    return f"{_autor_kurz(q.get('autor', ''))} {q.get('jahr', 'o. J.')}" + (f", {zusatz}" if zusatz else "")


def _apa_autoren(autor: str) -> str:
    """'Manuela Lenzen; Hans Muster' / 'Lenzen, Manuela' -> 'Lenzen, M., & Muster, H.' (APA 7)."""

    roh = str(autor or "").strip()
    if not roh:
        return "o. A."
    namen = [n.strip() for n in re.split(r"\s*;\s*|\s+und\s+|\s+&\s+", roh) if n.strip()]
    if len(namen) == 1 and roh.count(",") >= 2:
        namen = [n.strip() for n in roh.split(",") if n.strip()] if roh.count(",") > 1 and \
            not re.match(r"^[^,]+,\s*[A-ZÄÖÜ]\.", roh) else namen
    aus = []
    for n in namen:
        if n.lower() in ("et al.", "u. a.", "et al"):
            continue
        if "," in n:
            nach, vor = [x.strip() for x in n.split(",", 1)]
        else:
            teile = n.split()
            if len(teile) == 1 or n.isupper() or any(w in n.lower() for w in ("institut", "verband", "amt", "organisation",
                                                                                "bundes", "un ", "who", "ipcc", "oecd")):
                aus.append(n)
                continue
            # Namenszusaetze gehoeren zum Nachnamen: "Claudia de Witt" -> "de Witt, C."
            ende = len(teile) - 1
            while ende > 1 and teile[ende - 1].lower() in ("von", "van", "de", "der", "den", "del", "da", "di",
                                                            "du", "la", "le", "zu", "vom", "zum", "ten", "ter"):
                ende -= 1
            nach, vor = " ".join(teile[ende:]), " ".join(teile[:ende])
        initialen = " ".join(f"{v[0]}." for v in re.split(r"[\s\-]+", vor) if v and v[0].isalpha())
        aus.append(f"{nach}, {initialen}".strip().rstrip(","))
    if not aus:
        return "o. A."
    if len(aus) > 20:
        aus = aus[:19] + ["…", aus[-1]]
    return aus[0] if len(aus) == 1 else ", ".join(aus[:-1]) + ", & " + aus[-1]


def literatur_eintrag(q: dict[str, Any], *, kursiv: bool = False) -> str:
    """Eintrag im Literaturverzeichnis nach APA 7 (deutsche Fassung).

    Buch: Autor, A. (Jahr). *Titel*. Verlag. DOI/URL
    Artikel: Autor, A. (Jahr). Titel. *Zeitschrift*, *Band*, Seiten. DOI
    Mit kursiv=True stehen die kursiven Teile in *...* (fuer das Dokument)."""

    k = (lambda s: f"*{s}*") if kursiv else (lambda s: s)
    # 27.11.2026: Gendersternchen ("Aktivist*innen") sind keine Kursiv-Zeichen
    q = {f: (str(w).replace("*", "\\*") if kursiv and isinstance(w, str) else w) for f, w in q.items()}
    titel = str(q.get("titel", "")).strip().rstrip(".")
    teile = [f"{_apa_autoren(q.get('autor', ''))} ({q.get('jahr') or 'o. J.'})."]
    if q.get("zeitschrift"):
        teile.append(f"{titel}.")
        z = k(str(q["zeitschrift"]).strip())
        if q.get("band"):
            z += ", " + k(str(q["band"]))
        if q.get("seiten"):
            z += f", {q['seiten']}"
        teile.append(z + ".")
    else:
        teile.append(f"{k(titel)}." if titel else "")
        if q.get("verlag"):
            teile.append(f"{q['verlag']}.")
    if q.get("doi"):
        teile.append("https://doi.org/" + re.sub(r"^https?://(dx\.)?doi\.org/", "", str(q["doi"])))
    elif q.get("url"):
        teile.append((f"Abgerufen am {q['abgerufen']} von " if q.get("abgerufen") else "") + str(q["url"]))
    elif q.get("isbn"):
        teile.append(f"ISBN {q['isbn']}")
    return " ".join(x for x in teile if x)


# --- OpenDocument schreiben ---------------------------------------------------

def _x(text: str) -> str:
    return html.escape(str(text), quote=False)


_VERWEIS = re.compile(r"\[@([A-Za-z0-9_\-]+)(?:\s*,\s*([^\]]+))?\]")


class _Schreiber:
    def __init__(self, daten: dict[str, Any]) -> None:
        self.d = daten
        self.zitiert: list[str] = []
        #: 23.11.2026: zitierte Quellen je Kapitel - das Verzeichnis ist nach Kapiteln gegliedert
        self.je_kapitel: dict[int, list[str]] = {}
        self.kapitel_nr = 0
        self.bilder: dict[int, dict[str, Any]] = {b["nummer"]: b for b in daten["bilder"]}
        self.bild_dateien: list[tuple[str, Path]] = []
        self.ueberschriften: list[tuple[int, str]] = []
        self.fehlende: set[str] = set()

    # Inline: fett, kursiv, Verweise
    def inline(self, text: str) -> str:
        # 23.11.2026: Mehrfachverweise "[@a; @b, S. 3]" -> einzeln, danach "[1, 2]"
        text = re.sub(r"\[(@[^\]]*;\s*@[^\]]*)\]",
                      lambda m: "".join(f"[{x.strip()}]" for x in m.group(1).split(";") if x.strip()), text)
        return re.sub(r"\](\[)(?=\d)", ", ", self._inline(text))

    def _inline(self, text: str) -> str:
        teile: list[str] = []
        pos = 0
        for m in _VERWEIS.finditer(text):
            teile.append(self._formatiert(text[pos:m.start()]))
            schluessel, zusatz = m.group(1), (m.group(2) or "").strip()
            q = self.d["quellen"].get(schluessel)
            if q is None:
                self.fehlende.add(schluessel)
                teile.append(_x(f"[Quelle {schluessel} fehlt]"))
            else:
                if schluessel not in self.zitiert:
                    self.zitiert.append(schluessel)
                liste = self.je_kapitel.setdefault(self.kapitel_nr, [])
                if schluessel not in liste:
                    liste.append(schluessel)
                # 23.11.2026: Nur die Nummer als Verweis - sie zeigt auf den Eintrag im
                # Verzeichnis dieses Kapitels am Buchende (Nummerierung je Kapitel ab 1).
                nummer = liste.index(schluessel) + 1
                teile.append(_x(f"[{nummer}" + (f", {zusatz}" if zusatz else "") + "]"))
            pos = m.end()
        teile.append(self._formatiert(text[pos:]))
        return "".join(teile)

    @staticmethod
    def _formatiert(text: str) -> str:
        t = _x(text).replace("\\*", "\x01")
        t = re.sub(r"\*\*(.+?)\*\*", r'<text:span text:style-name="Fett">\1</text:span>', t)
        t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r'<text:span text:style-name="Kursiv">\1</text:span>', t)
        return t.replace("\x01", "*")

    def ueberschrift(self, ebene: int, text: str, *, nummer: str = "") -> str:
        anzeige = f"{nummer} {text}".strip()
        self.ueberschriften.append((ebene, anzeige))
        return (f'<text:h text:style-name="Heading_20_{ebene}" text:outline-level="{ebene}">'
                f"{_x(anzeige)}</text:h>")

    def bild(self, nummer: int) -> str:
        b = self.bilder.get(nummer)
        if b is None or not Path(b["datei"]).is_file():
            return f'<text:p text:style-name="Standard">{_x(f"[Abbildung {nummer} fehlt]")}</text:p>'
        pfad = Path(b["datei"])
        name = f"Pictures/bild{nummer}{pfad.suffix.lower()}"
        self.bild_dateien.append((name, pfad))
        breite_cm, hoehe_cm = 15.0, 10.0
        try:
            from PIL import Image

            with Image.open(pfad) as img:
                w, h = img.size
            breite_cm = min(15.0, 15.0)
            hoehe_cm = breite_cm * h / max(w, 1)
            if hoehe_cm > 18:
                breite_cm, hoehe_cm = breite_cm * 18 / hoehe_cm, 18.0
        except Exception:  # noqa: BLE001 - ohne PIL ein festes Format
            pass
        unterschrift = f"Abbildung {nummer}: {b.get('beschriftung', '')}"
        if b.get("quelle"):
            unterschrift += f" (Quelle: {b['quelle']})"
        return (f'<text:p text:style-name="Bildabsatz"><draw:frame draw:style-name="Bildrahmen" '
                f'draw:name="Abbildung{nummer}" text:anchor-type="as-char" svg:width="{breite_cm:.2f}cm" '
                f'svg:height="{hoehe_cm:.2f}cm" draw:z-index="0"><draw:image xlink:href="{name}" '
                f'xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/></draw:frame></text:p>'
                f'<text:p text:style-name="Bildunterschrift">{self.inline(unterschrift)}</text:p>')

    def block(self, text: str, kapitel_nr: int) -> str:
        aus: list[str] = []
        liste: list[str] = []
        unter = 0

        def liste_schliessen() -> None:
            if liste:
                aus.append('<text:list text:style-name="Aufzaehlung">' + "".join(
                    f'<text:list-item><text:p text:style-name="Listenabsatz">{p}</text:p></text:list-item>'
                    for p in liste) + "</text:list>")
                liste.clear()

        for absatz in re.split(r"\n\s*\n", str(text or "").strip()):
            zeilen = [z.rstrip() for z in absatz.strip().splitlines() if z.strip()]
            if not zeilen:
                continue
            if all(re.match(r"^\s*[-*•]\s+", z) for z in zeilen):
                liste.extend(self.inline(re.sub(r"^\s*[-*•]\s+", "", z)) for z in zeilen)
                continue
            liste_schliessen()
            erste = zeilen[0].strip()
            bild = re.fullmatch(r"\[BILD:\s*(\d+)\]", erste, re.I)
            if bild and len(zeilen) == 1:
                aus.append(self.bild(int(bild.group(1))))
                continue
            kopf = re.match(r"^(#{2,3})\s+(.+)$", erste)
            if kopf:
                ebene = len(kopf.group(1))
                if ebene == 2:
                    unter += 1
                    aus.append(self.ueberschrift(2, kopf.group(2).strip(), nummer=f"{kapitel_nr}.{unter}"))
                else:
                    aus.append(self.ueberschrift(3, kopf.group(2).strip()))
                zeilen = zeilen[1:]
                if not zeilen:
                    continue
            if all(z.lstrip().startswith(">") for z in zeilen):
                inhalt = " ".join(z.lstrip()[1:].strip() for z in zeilen)
                aus.append(f'<text:p text:style-name="Zitat">{self.inline(inhalt)}</text:p>')
                continue
            aus.append(f'<text:p text:style-name="Text_20_body">{self.inline(" ".join(z.strip() for z in zeilen))}</text:p>')
        liste_schliessen()
        return "".join(aus)

    def inhalt(self) -> str:
        d = self.d
        titelstil = "Title"
        umschlag = ""
        bild = Path(str(d.get("titelbild") or ""))
        if d.get("titelbild") and bild.is_file():   # 23.11.2026: Titelbild als erste Seite
            self.bild_dateien.append((f"Pictures/titelbild{bild.suffix.lower()}", bild))
            breite, hoehe = 15.0, 22.5
            try:
                from PIL import Image

                with Image.open(bild) as img:
                    w, h = img.size
                hoehe = breite * h / max(w, 1)
                if hoehe > 23.5:
                    breite, hoehe = breite * 23.5 / hoehe, 23.5
            except Exception:  # noqa: BLE001
                pass
            umschlag = (f'<text:p text:style-name="Titelbild"><draw:frame draw:style-name="Bildrahmen" '
                        f'draw:name="Titelbild" text:anchor-type="as-char" svg:width="{breite:.2f}cm" '
                        f'svg:height="{hoehe:.2f}cm" draw:z-index="0"><draw:image '
                        f'xlink:href="Pictures/titelbild{bild.suffix.lower()}" xlink:type="simple" '
                        f'xlink:show="embed" xlink:actuate="onLoad"/></draw:frame></text:p>')
            titelstil = "Titel_20_neue_20_Seite"
        titel = umschlag + (f'<text:p text:style-name="{titelstil}">{_x(d["titel"])}</text:p>'
                 + (f'<text:p text:style-name="Subtitle">{_x(d["untertitel"])}</text:p>' if d.get("untertitel") else "")
                 + f'<text:p text:style-name="Autor">{_x(d.get("autor", ""))}</text:p>'
                 + f'<text:p text:style-name="Autor">{_x(_dt.date.today().strftime("%d.%m.%Y"))}</text:p>')
        kapitel_xml = []
        for i, k in enumerate(d["kapitel"], 1):
            self.kapitel_nr = i
            kapitel_xml.append(self.ueberschrift(1, k["titel"], nummer=f"{i}"))
            kapitel_xml.append(self.block(k["text"], i) or
                               '<text:p text:style-name="Text_20_body">(Dieses Kapitel ist noch leer.)</text:p>')
        # 23.11.2026: Quellen- und Literaturverzeichnis am Ende, nummeriert wie ein
        # Kapitel und damit im Inhaltsverzeichnis. Verzeichnet wird, was im Text
        # zitiert ist (wissenschaftlicher Brauch, APA 7), alphabetisch.
        # 23.11.2026 (2): nach Kapiteln gegliedert, die Nummerierung beginnt in jedem
        # Kapitel wieder bei 1 (Marcs Wunsch); im Text steht nur die Nummer [n].
        if (self.zitiert or d["quellen"]) and not d.get("ohne_verzeichnis"):
            n_verz = len(d["kapitel"]) + 1
            kapitel_xml.append(self.ueberschrift(1, "Quellen- und Literaturverzeichnis", nummer=f"{n_verz}"))
            gruppen = {i: s for i, s in self.je_kapitel.items() if s}
            vorgemerkt = not gruppen
            if vorgemerkt:   # noch nichts zitiert: die bei der Recherche vorgemerkte Literatur je Kapitel
                for i, k in enumerate(d["kapitel"], 1):
                    s = [x for n in k["notizen"] for x in re.findall(r"\[@([^\],\s]+)", n["text"])
                         if x in d["quellen"]]
                    if s:
                        gruppen[i] = list(dict.fromkeys(s))
                kapitel_xml.append('<text:p text:style-name="Text_20_body">' + _x(
                    "Im Text ist noch keine Quelle zitiert. Vorgemerkte Literatur aus der Recherche:") + "</text:p>")
            for i in sorted(gruppen):
                k = d["kapitel"][i - 1]
                # 27.11.2026: als fetter Absatz, NICHT als Ueberschrift - sonst standen
                # "Kapitel 2: ...", "Kapitel 3: ..." noch einmal im Inhaltsverzeichnis.
                kapitel_xml.append('<text:p text:style-name="Verzeichnis_20_Kapitel">'
                                   + _x(f"Kapitel {i}: {k['titel']}") + "</text:p>")
                # Reihenfolge der ersten Nennung im Kapitel - so passen die Nummern im Text.
                eintraege = [literatur_eintrag(d["quellen"][s], kursiv=True) for s in gruppen[i]]
                if vorgemerkt:
                    eintraege.sort(key=lambda e: e.lower().lstrip("*"))
                kapitel_xml += [f'<text:p text:style-name="Literatur">{nr}. {self._formatiert(e)}</text:p>'
                                for nr, e in enumerate(eintraege, 1)]
        if self.bilder and any(b.get("quelle") for b in self.bilder.values()):
            pass
        # Das Verzeichnis zuletzt: erst jetzt kennen wir alle Ueberschriften.
        verzeichnis = self._verzeichnis()
        return titel + verzeichnis + "".join(kapitel_xml)

    def _verzeichnis(self) -> str:
        eintraege = "".join(
            f'<text:p text:style-name="Contents_20_{ebene}">{_x(text)}<text:tab/></text:p>'
            for ebene, text in self.ueberschriften if ebene <= 2)
        return ('<text:table-of-content text:style-name="Verzeichnis" text:protected="true" text:name="Inhaltsverzeichnis">'
                '<text:table-of-content-source text:outline-level="2">'
                '<text:index-title-template text:style-name="Contents_20_Heading">Inhaltsverzeichnis</text:index-title-template>'
                + "".join(
                    f'<text:table-of-content-entry-template text:outline-level="{e}" text:style-name="Contents_20_{e}">'
                    '<text:index-entry-chapter/><text:index-entry-text/><text:index-entry-tab-stop style:type="right" '
                    'style:leader-char="."/><text:index-entry-page-number/></text:table-of-content-entry-template>'
                    for e in (1, 2))
                + '</text:table-of-content-source><text:index-body>'
                '<text:index-title text:style-name="Verzeichnis" text:name="Inhaltsverzeichnis_Kopf">'
                '<text:p text:style-name="Contents_20_Heading">Inhaltsverzeichnis</text:p></text:index-title>'
                + eintraege + '</text:index-body></text:table-of-content>')


_NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
       'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
       'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
       'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
       'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
       'xmlns:xlink="http://www.w3.org/1999/xlink" '
       'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
       'xmlns:dc="http://purl.org/dc/elements/1.1/" '
       'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
       'office:version="1.2"')

_STILE = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles {_NS}>
<office:font-face-decls xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"/>
<office:styles>
 <style:default-style style:family="paragraph"><style:paragraph-properties fo:hyphenation-ladder-count="no-limit"/>
  <style:text-properties style:font-name="Liberation Serif" fo:font-family="'Liberation Serif', 'Times New Roman', serif" fo:font-size="12pt" fo:language="de" fo:country="CH" fo:hyphenate="true"/></style:default-style>
 <style:style style:name="Standard" style:family="paragraph" style:class="text"/>
 <style:style style:name="Text_20_body" style:display-name="Text body" style:family="paragraph" style:parent-style-name="Standard" style:class="text">
  <style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0.25cm" fo:line-height="140%" fo:text-align="justify"/></style:style>
 <style:style style:name="Heading" style:family="paragraph" style:parent-style-name="Standard" style:next-style-name="Text_20_body" style:class="text">
  <style:paragraph-properties fo:margin-top="0.6cm" fo:margin-bottom="0.3cm" fo:keep-with-next="always"/>
  <style:text-properties style:font-name="Liberation Sans" fo:font-family="'Liberation Sans', Arial, sans-serif" fo:font-weight="bold"/></style:style>
 <style:style style:name="Heading_20_1" style:display-name="Heading 1" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="1" style:class="text">
  <style:paragraph-properties fo:break-before="page" fo:margin-top="0.4cm" fo:margin-bottom="0.5cm"/><style:text-properties fo:font-size="20pt"/></style:style>
 <style:style style:name="Heading_20_2" style:display-name="Heading 2" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="2" style:class="text">
  <style:text-properties fo:font-size="15pt"/></style:style>
 <style:style style:name="Heading_20_3" style:display-name="Heading 3" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="3" style:class="text">
  <style:text-properties fo:font-size="13pt" fo:font-style="italic"/></style:style>
 <style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard" style:class="chapter">
  <style:paragraph-properties fo:margin-top="6cm" fo:margin-bottom="0.6cm" fo:text-align="center"/>
  <style:text-properties style:font-name="Liberation Sans" fo:font-family="'Liberation Sans', Arial, sans-serif" fo:font-size="28pt" fo:font-weight="bold"/></style:style>
 <style:style style:name="Subtitle" style:family="paragraph" style:parent-style-name="Standard" style:class="chapter">
  <style:paragraph-properties fo:margin-bottom="2cm" fo:text-align="center"/><style:text-properties fo:font-size="16pt" fo:font-style="italic"/></style:style>
 <style:style style:name="Autor" style:family="paragraph" style:parent-style-name="Standard">
  <style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.2cm"/><style:text-properties fo:font-size="13pt"/></style:style>
 <style:style style:name="Zitat" style:family="paragraph" style:parent-style-name="Text_20_body">
  <style:paragraph-properties fo:margin-left="1cm" fo:margin-right="1cm" fo:text-align="justify"/><style:text-properties fo:font-size="11pt" fo:font-style="italic"/></style:style>
 <style:style style:name="Listenabsatz" style:family="paragraph" style:parent-style-name="Text_20_body"/>
 <style:style style:name="Literatur" style:family="paragraph" style:parent-style-name="Standard">
  <style:paragraph-properties fo:margin-left="1cm" fo:text-indent="-1cm" fo:margin-bottom="0.2cm" fo:text-align="start"/><style:text-properties fo:font-size="11pt"/></style:style>
 <style:style style:name="Verzeichnis_20_Kapitel" style:display-name="Verzeichnis Kapitel" style:family="paragraph" style:parent-style-name="Standard">
  <style:paragraph-properties fo:margin-top="0.45cm" fo:margin-bottom="0.15cm" fo:keep-with-next="always"/>
  <style:text-properties fo:font-weight="bold" fo:font-size="12pt"/></style:style>
 <style:style style:name="Titel_20_neue_20_Seite" style:display-name="Titel neue Seite" style:family="paragraph" style:parent-style-name="Title">
  <style:paragraph-properties fo:break-before="page"/></style:style>
 <style:style style:name="Titelbild" style:family="paragraph" style:parent-style-name="Standard">
  <style:paragraph-properties fo:text-align="center" fo:margin-top="0cm"/></style:style>
 <style:style style:name="Bildabsatz" style:family="paragraph" style:parent-style-name="Standard">
  <style:paragraph-properties fo:text-align="center" fo:margin-top="0.3cm" fo:keep-with-next="always"/></style:style>
 <style:style style:name="Bildunterschrift" style:family="paragraph" style:parent-style-name="Standard" style:class="extra">
  <style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.4cm"/><style:text-properties fo:font-size="10pt" fo:font-style="italic"/></style:style>
 <style:style style:name="Contents_20_Heading" style:display-name="Contents Heading" style:family="paragraph" style:parent-style-name="Heading" style:class="index">
  <style:paragraph-properties fo:break-before="page"/><style:text-properties fo:font-size="18pt"/></style:style>
 <style:style style:name="Contents_20_1" style:display-name="Contents 1" style:family="paragraph" style:parent-style-name="Standard" style:class="index">
  <style:paragraph-properties fo:margin-top="0.2cm"><style:tab-stops><style:tab-stop style:position="16cm" style:type="right" style:leader-style="dotted" style:leader-text="."/></style:tab-stops></style:paragraph-properties>
  <style:text-properties fo:font-weight="bold"/></style:style>
 <style:style style:name="Contents_20_2" style:display-name="Contents 2" style:family="paragraph" style:parent-style-name="Standard" style:class="index">
  <style:paragraph-properties fo:margin-left="0.6cm"><style:tab-stops><style:tab-stop style:position="15.4cm" style:type="right" style:leader-style="dotted" style:leader-text="."/></style:tab-stops></style:paragraph-properties></style:style>
 <style:style style:name="Fett" style:family="text"><style:text-properties fo:font-weight="bold"/></style:style>
 <style:style style:name="Kursiv" style:family="text"><style:text-properties fo:font-style="italic"/></style:style>
 <text:list-style style:name="Aufzaehlung">
  <text:list-level-style-bullet text:level="1" text:bullet-char="•"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment">
   <style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="1cm" fo:text-indent="-0.5cm" fo:margin-left="1cm"/></style:list-level-properties></text:list-level-style-bullet>
 </text:list-style>
</office:styles>
<office:automatic-styles>
 <style:page-layout style:name="Seite"><style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" fo:margin-top="2.5cm" fo:margin-bottom="2cm" fo:margin-left="2.5cm" fo:margin-right="2.5cm"/>
  <style:footer-style><style:header-footer-properties fo:min-height="0.6cm" fo:margin-top="0.4cm"/></style:footer-style></style:page-layout>
 <style:style style:name="Fusszeile" style:family="paragraph"><style:paragraph-properties fo:text-align="center"/><style:text-properties fo:font-size="10pt"/></style:style>
</office:automatic-styles>
<office:master-styles>
 <style:master-page style:name="Standard" style:page-layout-name="Seite">
  <style:footer><text:p text:style-name="Fusszeile"><text:page-number text:select-page="current">1</text:page-number></text:p></style:footer>
 </style:master-page>
</office:master-styles>
</office:document-styles>"""

_AUTO = """<office:automatic-styles>
 <style:style style:name="Bildrahmen" style:family="graphic"><style:graphic-properties style:wrap="none" style:vertical-pos="top" style:vertical-rel="baseline" style:horizontal-pos="center" style:horizontal-rel="paragraph"/></style:style>
 <style:style style:name="Verzeichnis" style:family="section"><style:section-properties style:editable="false"/></style:style>
</office:automatic-styles>"""


def exportieren(daten: dict[str, Any], *, ziel: Path | None = None, fokus: str = "",
                tippen: bool = False, bereiche: list[tuple[int, str | None]] | None = None) -> tuple[Path, list[str]]:
    """Schreibt das Buch als .odt. Gibt Pfad und Hinweise (fehlende Quellen ...) zurueck."""

    s = _Schreiber(daten)
    koerper = s.inhalt()
    inhalt = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {_NS}>'
              f"{_AUTO}<office:body><office:text>{koerper}</office:text></office:body></office:document-content>")
    meta = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-meta {_NS}><office:meta>'
            f"<dc:title>{_x(daten['titel'])}</dc:title><meta:initial-creator>{_x(daten.get('autor', ''))}</meta:initial-creator>"
            f"<meta:generator>AI-Orb Synapse</meta:generator><dc:language>de-CH</dc:language>"
            f"</office:meta></office:document-meta>")
    bilder_manifest = "".join(
        f'<manifest:file-entry manifest:full-path="{n}" manifest:media-type="image/{"jpeg" if n.endswith((".jpg", ".jpeg")) else n.rsplit(".", 1)[-1]}"/>'
        for n, _ in s.bild_dateien)
    manifest = ('<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest '
                'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                '<manifest:file-entry manifest:full-path="/" manifest:version="1.2" '
                'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>'
                f"{bilder_manifest}</manifest:manifest>")
    if ziel is None:
        # 23.11.2026: Nur den DATEINAMEN saeubern. Vorher fiel auch der
        # Doppelpunkt in "C:" weg - aus C:\Users\... wurde ein relativer
        # Pfad, und das Speichern scheiterte ("No such file or directory").
        dateiname = re.sub(r'[<>:"/\\|?*]', "", daten["titel"][:60]).strip() or "Buch"
        ziel = ausgabe_ordner() / f"{dateiname}.odt"
    zwischen = ziel.with_suffix(".odt.tmp")
    with zipfile.ZipFile(zwischen, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", inhalt, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("styles.xml", _STILE, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("meta.xml", meta, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("META-INF/manifest.xml", manifest, compress_type=zipfile.ZIP_DEFLATED)
        for name, pfad in s.bild_dateien:
            z.write(pfad, name, compress_type=zipfile.ZIP_STORED)
    import time as _zeit

    for versuch in range(3):
        try:
            # Eine Sperrdatei kann auch von einem abgestuerzten Office uebrig
            # sein - deshalb wird trotzdem ersetzt, sobald Windows es zulaesst.
            if versuch == 0 and _ist_offen(ziel):
                raise PermissionError("in OpenOffice geoeffnet")
            zwischen.replace(ziel)
            break
        except PermissionError:
            # 23.11.2026 (2): Frueher entstand hier jedes Mal eine neue Datei
            # "(Stand ...)" - Marc hatte bald ein Dutzend Fassungen. Jetzt gibt
            # es nur EIN Dokument: Ist es gerade offen, wartet die neue Fassung
            # und wird geschrieben, sobald Marc es schliesst.
            # 23.11.2026 (3): Ist es offen, wird es LIVE im offenen Fenster
            # erneuert - Marc sieht, wie der Text hineinkommt.
            if versuch == 0 and _ist_offen(ziel):
                try:
                    stand = _live_einspielen(daten, ziel, zwischen, fokus=fokus, tippen=tippen, bereiche=bereiche)
                except Exception as fehler:  # noqa: BLE001
                    stand = f"FEHLER {fehler}"
                try:
                    from backend.system.logging_setup import get_logger

                    get_logger(__name__).info("Live-Aktualisierung von %s: %s", ziel.name, stand)
                except Exception:  # noqa: BLE001
                    pass
                if stand == "OK":
                    zwischen.unlink(missing_ok=True)
                    break
            if versuch < 2:
                _zeit.sleep(0.7)
                continue
            _nachreichen(zwischen, ziel)
            raise DokumentOffen(ziel)
    hinweise = [f"Quelle [@{k}] ist nicht erfasst" for k in sorted(s.fehlende)]
    return ziel, hinweise


class DokumentOffen(BuchFehler):
    def __init__(self, ziel: Path):
        self.ziel = ziel
        super().__init__(
            f"Die Aenderungen sind gespeichert. Das Dokument „{ziel.name}“ ist aber gerade in OpenOffice offen "
            "und kann deshalb nicht erneuert werden. Sobald Marc es schliesst, wird es automatisch "
            "aktualisiert (es entsteht KEINE neue Datei). Sag Marc kurz: Dokument schliessen und von dir "
            "oeffnen lassen ('oeffne das Buch') - dann siehst du kuenftig live, wie der Text hineinkommt.")


def _ist_offen(ziel: Path) -> bool:
    """OpenOffice/LibreOffice legt beim Oeffnen '.~lock.<name>#' daneben an."""

    return (ziel.parent / f".~lock.{ziel.name}#").exists()


_WARTEND: dict[str, Path] = {}


def dokument_hinweis(stand: str) -> str:
    if stand == "offen":
        return (" Das Dokument ist gerade in OpenOffice offen - die Aenderung steht drin, sobald Marc es "
                "schliesst und wieder oeffnet (keine neue Datei).")
    if stand == "fehler":
        return " Das Dokument liess sich gerade nicht erneuern - buch_exportieren versuchen."
    return " Das Dokument ist aktualisiert."


def _nachreichen(zwischen: Path, ziel: Path) -> None:
    """Schreibt die neueste Fassung, sobald das Dokument geschlossen ist."""

    import threading
    import time as _zeit

    warte = ziel.with_suffix(".odt.wartet")
    zwischen.replace(warte)
    schon = str(ziel) in _WARTEND
    _WARTEND[str(ziel)] = warte
    if schon:
        return

    def beobachten() -> None:
        try:
            for _ in range(4 * 60 * 20):   # bis zu vier Stunden
                _zeit.sleep(3)
                try:
                    _WARTEND[str(ziel)].replace(ziel)
                    return
                except PermissionError:
                    continue
                except FileNotFoundError:
                    return
        finally:
            _WARTEND.pop(str(ziel), None)

    threading.Thread(target=beobachten, name="dokument-nachreichen", daemon=True).start()


# --- Literatur suchen (OpenAlex, frei und ohne Konto) -------------------------

def _json_holen(adresse: str, *, zeitlimit: int = 25) -> dict[str, Any]:
    import time as _zeit
    import urllib.request

    letzter: Exception | None = None
    for versuch in range(3):   # 23.11.2026: das Netz war heute wackelig (SSL-Zeitueberschreitungen)
        try:
            anfrage = urllib.request.Request(adresse, headers={"User-Agent": "AI-Orb-Synapse/1.0"})
            with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:  # noqa: S310 - feste Quellen
                return json.loads(antwort.read().decode("utf-8"))
        except Exception as fehler:  # noqa: BLE001
            letzter = fehler
            _zeit.sleep(1.5 * (versuch + 1))
    raise letzter or RuntimeError("keine Antwort")


def ins_englische(text: str) -> str:
    """Kurze Suchbegriffe ins Englische (MyMemory, frei). Bei Ausfall: Original.

    Die meiste Fachliteratur ist englisch; eine deutsche Suche nach
    "Klimapolitik und internationale Abkommen" findet nur einen Bruchteil.
    """

    import urllib.parse

    try:
        daten = _json_holen("https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(
            {"q": text[:200], "langpair": "de|en"}), zeitlimit=10)
        uebersetzt = str((daten.get("responseData") or {}).get("translatedText") or "").strip()
        if uebersetzt and "MYMEMORY WARNING" not in uebersetzt.upper() and uebersetzt.lower() != text.lower():
            return uebersetzt
    except Exception:  # noqa: BLE001
        pass
    return text


def ins_deutsche(texte: list[str]) -> list[str]:
    """Uebersetzt Titel/Kurzfassungen ins Deutsche (23.11.2026).

    Zuerst ueber das OpenAI-Konto aus der .env (gpt-4.1-mini, Bruchteile eines
    Rappens pro Recherche), sonst ueber den freien Dienst MyMemory, sonst bleibt
    das Original stehen.
    """

    import os
    import urllib.parse
    import urllib.request

    texte = [str(x or "") for x in texte]
    if not any(texte):
        return texte
    schluessel = os.environ.get("OPENAI_API_KEY", "").split()[0] if os.environ.get("OPENAI_API_KEY") else ""
    if schluessel:
        try:
            nutzlast = json.dumps({
                "model": "gpt-4.1-mini", "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": (
                        "Uebersetze jeden Text der JSON-Liste 'texte' sachlich und fachlich korrekt ins Deutsche "
                        "(Schweizer Schreibweise, ss statt ß). Eigennamen bleiben. Antworte nur als JSON "
                        "{\"uebersetzt\": [...]} in derselben Reihenfolge und Anzahl.")},
                    {"role": "user", "content": json.dumps({"texte": texte}, ensure_ascii=False)},
                ]}).encode("utf-8")
            anfrage = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions", data=nutzlast,
                headers={"Authorization": f"Bearer {schluessel}", "Content-Type": "application/json"})
            with urllib.request.urlopen(anfrage, timeout=60) as antwort:  # noqa: S310
                inhalt = json.loads(antwort.read().decode("utf-8"))["choices"][0]["message"]["content"]
            ergebnis = [str(x) for x in json.loads(inhalt).get("uebersetzt", [])]
            if len(ergebnis) == len(texte):
                return [e.replace("ß", "ss") or o for e, o in zip(ergebnis, texte)]
        except Exception:  # noqa: BLE001
            pass
    aus = []
    for text in texte:
        if not text:
            aus.append(text)
            continue
        try:
            daten = _json_holen("https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(
                {"q": text[:480], "langpair": "en|de"}), zeitlimit=10)
            u = str((daten.get("responseData") or {}).get("translatedText") or "")
            aus.append(u if u and "MYMEMORY WARNING" not in u.upper() else text)
        except Exception:  # noqa: BLE001
            aus.append(text)
    return aus


def _kurzfassung(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    woerter: dict[int, str] = {}
    for wort, stellen in index.items():
        for s in stellen:
            woerter[s] = wort
    return " ".join(woerter[i] for i in sorted(woerter))[:700]


def _openalex(suche: str, *, anzahl: int, ab_jahr: int = 0, sprache: str = "") -> list[dict[str, Any]]:
    import urllib.parse

    filter_teile = ["type:article|book|book-chapter|review"]
    if sprache:
        filter_teile.append(f"language:{sprache}")
    else:
        filter_teile.append("has_abstract:true")
    if ab_jahr:
        filter_teile.append(f"from_publication_date:{ab_jahr}-01-01")
    daten = _json_holen("https://api.openalex.org/works?" + urllib.parse.urlencode(
        {"search": suche, "per-page": str(max(1, min(anzahl * 3, 25))), "filter": ",".join(filter_teile),
         "mailto": "synapse@ai-orb.invalid"}))
    return list(daten.get("results") or [])


def _eintrag_aus(w: dict[str, Any]) -> dict[str, str]:
    def umdrehen(name: str) -> str:   # "Jan Voosholz" -> "Voosholz, Jan" (wie im Literaturverzeichnis ueblich)
        teile = name.split()
        return f"{teile[-1]}, {' '.join(teile[:-1])}" if len(teile) > 1 and "," not in name else name

    autoren = "; ".join(
        umdrehen(str((a.get("author") or {}).get("display_name") or "")) for a in (w.get("authorships") or [])[:6])
    ort = w.get("primary_location") or {}
    quelle = ort.get("source") or {}
    oa = (w.get("open_access") or {}).get("oa_url") or ""
    biblio = w.get("biblio") or {}
    seiten = "-".join(x for x in (biblio.get("first_page"), biblio.get("last_page")) if x)
    typ = str(w.get("type") or "")
    eintrag = {
        "autor": autoren, "jahr": str(w.get("publication_year") or ""),
        "titel": str(w.get("display_name") or ""), "doi": str(w.get("doi") or "").replace("https://doi.org/", ""),
        "url": oa or str(ort.get("landing_page_url") or ""),
        "zitiert": str(w.get("cited_by_count") or 0), "typ": typ,
        "kurzfassung": _kurzfassung(w.get("abstract_inverted_index")),
        "sprache": str(w.get("language") or ""),
        "frei": "ja" if (w.get("open_access") or {}).get("is_oa") else "",
        "lesen": oa or str(ort.get("landing_page_url") or "") or (
            f"https://doi.org/{str(w.get('doi') or '').replace('https://doi.org/', '')}" if w.get("doi") else ""),
    }
    if typ in ("book", "book-chapter"):
        eintrag["verlag"] = str(quelle.get("host_organization_name") or quelle.get("display_name") or "")
    else:
        eintrag["zeitschrift"] = str(quelle.get("display_name") or "")
        if biblio.get("volume"):
            eintrag["band"] = str(biblio["volume"])
        if seiten:
            eintrag["seiten"] = seiten
    return {k: v for k, v in eintrag.items() if v}


def _google_buecher(suche: str, *, anzahl: int, ab_jahr: int = 0) -> list[dict[str, str]]:
    """Google Books (frei, ohne Schluessel): viele deutsche Buecher, mit Link
    zur Vorschau/Leseprobe und deutscher Beschreibung."""

    import urllib.parse

    daten = _json_holen("https://www.googleapis.com/books/v1/volumes?" + urllib.parse.urlencode(
        {"q": suche, "langRestrict": "de", "maxResults": str(max(1, min(anzahl * 2, 20))),
         "printType": "books", "orderBy": "relevance"}))
    ergebnis = []
    for item in daten.get("items") or []:
        info = item.get("volumeInfo") or {}
        zugang = item.get("accessInfo") or {}
        jahr = str(info.get("publishedDate") or "")[:4]
        if ab_jahr and jahr.isdigit() and int(jahr) < ab_jahr:
            continue
        autoren = info.get("authors") or []
        if not info.get("title") or not autoren:
            continue
        def umdrehen(name: str) -> str:
            teile = name.split()
            return f"{teile[-1]}, {' '.join(teile[:-1])}" if len(teile) > 1 and "," not in name else name
        titel = info["title"] + (f": {info['subtitle']}" if info.get("subtitle") else "")
        isbn = next((x.get("identifier") for x in info.get("industryIdentifiers") or []
                     if x.get("type") == "ISBN_13"), "")
        sicht = str(zugang.get("viewability") or "")
        ergebnis.append({k: v for k, v in {
            "autor": "; ".join(umdrehen(a) for a in autoren[:6]), "jahr": jahr, "titel": titel,
            "verlag": str(info.get("publisher") or ""), "url": str(info.get("infoLink") or ""),
            "isbn": isbn, "sprache": str(info.get("language") or "de"), "typ": "book",
            "kurzfassung": re.sub(r"<[^>]+>", " ", str(info.get("description") or ""))[:700],
            "lesen": str(info.get("previewLink") or info.get("infoLink") or ""),
            "frei": "ja" if sicht == "ALL_PAGES" else "",
            "leseprobe": "ja" if sicht == "PARTIAL" else "",
            "quelle_db": "Google Books",
        }.items() if v})
    return ergebnis


def literatur_suchen(thema: str, *, anzahl: int = 5, ab_jahr: int = 0, englisch: bool = True) -> list[dict[str, str]]:
    """Deutsche Literatur zuerst; fehlt sie, englische - mit deutscher Uebersetzung.

    Jeder Treffer bekommt 'lesen' (direkter Link: frei lesbare Fassung, sonst
    Verlags-/DOI-Seite) und - wenn nicht deutsch - 'titel_de' und
    'kurzfassung_de'.
    """

    import math

    thema = " ".join(str(thema or "").split())
    if not thema:
        return []
    anfragen: list[tuple[str, str]] = [(thema, "de")]
    if englisch:
        en = ins_englische(thema)
        anfragen.append((en, ""))
    gesehen: set[str] = set()
    kandidaten: list[tuple[float, dict[str, str]]] = []
    roh: list[tuple[int, dict[str, Any] | None, dict[str, str]]] = []
    for suche, sprache in anfragen:
        try:
            werke = _openalex(suche, anzahl=anzahl, ab_jahr=ab_jahr, sprache=sprache)
            if not werke and ab_jahr:      # Rueckfall: ohne Jahresgrenze
                werke = _openalex(suche, anzahl=anzahl, sprache=sprache)
        except Exception:  # noqa: BLE001
            werke = []
        roh += [(pos, w, _eintrag_aus(w)) for pos, w in enumerate(werke)]
    try:
        roh += [(pos, None, e) for pos, e in enumerate(_google_buecher(thema, anzahl=anzahl, ab_jahr=ab_jahr))]
    except Exception:  # noqa: BLE001
        pass
    if True:
        for pos, w, e in roh:
            schluessel = (e.get("doi") or e.get("titel", "")).lower()
            if not e.get("titel") or not e.get("autor") or schluessel in gesehen:
                continue
            if re.search(r"(^|\b)(erratum|corrigendum|retraction|front matter|table of contents|index)\b", e["titel"], re.I):
                continue
            gesehen.add(schluessel)
            relevanz = (float(w.get("relevance_score") or 0) if w else 0) or (30 - 2 * pos)
            wert = relevanz * (1 + 0.15 * math.log1p(int(e.get("zitiert", "0") or 0)))
            if e.get("leseprobe"):
                wert *= 1.15
            if e.get("sprache") == "de":
                wert *= 2.5                     # Deutsch klar bevorzugt
            if e.get("frei"):
                wert *= 1.3                     # frei lesbar bevorzugt
            kandidaten.append((wert, e))
    kandidaten.sort(key=lambda x: -x[0])
    auswahl = [e for _, e in kandidaten[:anzahl]]
    fremd = [e for e in auswahl if e.get("sprache") != "de"]
    if fremd:
        texte = []
        for e in fremd:
            texte += [e.get("titel", ""), e.get("kurzfassung", "")[:450]]
        deutsch = ins_deutsche(texte)
        for i, e in enumerate(fremd):
            e["titel_de"], e["kurzfassung_de"] = deutsch[2 * i], deutsch[2 * i + 1]
    return auswahl


# --- Literaturrecherche fuer ein ganzes Buch oder Kapitel ---------------------

def recherche(daten: dict[str, Any], *, kapitel: str = "", je_unterkapitel: int = 3,
              ab_jahr: int = 2005) -> tuple[Path, dict[str, int]]:
    """Sucht zu jedem Unterkapitel passende Literatur, erfasst sie als Quellen
    und schreibt ein eigenes Dokument 'Literaturrecherche - <Titel>.odt'."""

    if str(kapitel or "").strip():
        auswahl = [kapitel_finden(daten, kapitel)]
    else:
        auswahl = list(range(len(daten["kapitel"])))
    if not auswahl:
        raise BuchFehler("Das Buch hat noch keine Kapitel - zuerst die Gliederung festlegen.")
    bericht = {"themen": 0, "funde": 0, "neu": 0}
    rechercheteile = []
    for i in auswahl:
        k = daten["kapitel"][i]
        unter = [u for u in re.findall(r"^##\s+(.+)$", k["text"], re.M)
                 if not re.match(r"^\s*einleitung\b", u, re.I)] or [k["titel"]]
        abschnitte = []
        for u in unter:
            thema = re.sub(r"\s*[–-]\s*", " ", u)
            funde = literatur_suchen(thema, anzahl=je_unterkapitel, ab_jahr=ab_jahr)
            if len(funde) < je_unterkapitel:   # Rueckfall: mit dem Kapitelthema
                mehr = literatur_suchen(f"{thema} {k['titel']}", anzahl=je_unterkapitel, ab_jahr=ab_jahr)
                titel_da = {f["titel"].lower() for f in funde}
                funde += [m for m in mehr if m["titel"].lower() not in titel_da][: je_unterkapitel - len(funde)]
            bericht["themen"] += 1
            bericht["funde"] += len(funde)
            zeilen, schluessel = [f"## {u}"], []
            for f in funde:
                vorher = len(daten["quellen"])
                s = quelle_hinzufuegen(daten, **{x: y for x, y in f.items()
                                                 if x in ("autor", "jahr", "titel", "doi", "url", "verlag",
                                                          "zeitschrift", "band", "seiten", "isbn", "lesen")},
                                       inhalt=(f.get("kurzfassung_de") or f.get("kurzfassung") or "")[:700])
                bericht["neu"] += len(daten["quellen"]) - vorher
                if f"[@{s}]" not in schluessel:
                    schluessel.append(f"[@{s}]")
                deutsch_titel = f.get("titel_de") or f["titel"]
                kopf = f"**{deutsch_titel}**"
                if f.get("titel_de") and f["titel_de"].lower() != f["titel"].lower():
                    kopf += f" (Original: *{f['titel']}*)"
                zeilen.append(f"- {kopf} – {literatur_eintrag(daten['quellen'][s])}"
                              + (f" – {f['zitiert']}-mal zitiert" if f.get("zitiert") else ""))
                text_de = f.get("kurzfassung_de") or (f.get("kurzfassung") if f.get("sprache") == "de" else "")
                if text_de:
                    zeilen.append(f"> {text_de[:450]}…" + ("" if f.get("sprache") == "de" else " (übersetzt)"))
                if f.get("lesen"):
                    art = ("Frei lesen" if f.get("frei") else "Leseprobe (Google Books)" if f.get("leseprobe")
                           else "Zum Werk (Verlag/Bibliothek)")
                    zeilen.append(f"{art}: {f['lesen']}")
            if not funde:
                zeilen.append("Keine passende Fachliteratur gefunden – anderer Suchbegriff nötig.")
            abschnitte.append("\n\n".join(zeilen))
            if schluessel:
                k["notizen"].append({"text": f"Literatur zu «{u}»: " + ", ".join(schluessel),
                                     "datum": _dt.datetime.now().strftime("%d.%m.%Y %H:%M")})
        rechercheteile.append({"titel": k["titel"], "text": "\n\n".join(abschnitte), "notizen": []})
    speichern(daten)
    liste = {"titel": f"Literaturrecherche – {daten['titel']}", "untertitel": "Quellen nach Kapiteln (OpenAlex)",
             "autor": daten.get("autor", ""), "kurzname": daten["kurzname"] + "-recherche",
             "kapitel": rechercheteile, "notizen": [], "quellen": daten["quellen"], "bilder": [],
             "ohne_verzeichnis": True}
    dateiname = re.sub(r'[<>:"/\\|?*]', "", f"Literaturrecherche - {daten['titel'][:50]}").strip()
    try:
        pfad, _ = exportieren(liste, ziel=ausgabe_ordner() / f"{dateiname}.odt")
    except DokumentOffen as offen:
        pfad = offen.ziel
        bericht["offen"] = 1   # Recherchedokument wird beim Schliessen aktualisiert
    return pfad, bericht


# --- Schritt fuer Schritt schreiben (23.11.2026) -------------------------------

_KOPF = re.compile(r"^##\s+(.+?)\s*$", re.M)


def _abschnitte(text: str) -> list[tuple[str, str]]:
    """Zerlegt einen Kapiteltext in (Unterkapitel, Text). Text vor dem ersten
    '##' steht unter dem Titel ''."""

    teile: list[tuple[str, str]] = []
    pos, titel = 0, ""
    for m in _KOPF.finditer(text or ""):
        teile.append((titel, text[pos:m.start()].strip()))
        titel, pos = m.group(1).strip(), m.end()
    teile.append((titel, (text or "")[pos:].strip()))
    if teile and teile[0] == ("", ""):
        teile = teile[1:]
    return teile


def _zusammensetzen(teile: list[tuple[str, str]]) -> str:
    bloecke = []
    for titel, inhalt in teile:
        bloecke.append((f"## {titel}\n\n{inhalt}" if titel else inhalt).strip())
    return "\n\n".join(b for b in bloecke if b)


def abschnitt_finden(daten: dict[str, Any], kapitel_index: int, angabe: str) -> int:
    teile = _abschnitte(daten["kapitel"][kapitel_index]["text"])
    namen = [t for t, _ in teile]
    a = str(angabe or "").strip()
    nummer = re.fullmatch(r"(?:\d+\.)?(\d{1,2})", a)
    benannt = [i for i, t in enumerate(namen) if t]
    if nummer:
        n = int(nummer.group(1)) - 1
        if 0 <= n < len(benannt):
            return benannt[n]
    passend = [i for i, t in enumerate(namen) if t and a.lower() in t.lower()]
    if len(passend) == 1:
        return passend[0]
    liste = "; ".join(f"{kapitel_index + 1}.{j + 1} {namen[i]}" for j, i in enumerate(benannt))
    raise BuchFehler(f"Welches Unterkapitel? Vorhanden: {liste or 'keine'}.")


def abschnitt_schreiben(daten: dict[str, Any], kapitel: str, unterkapitel: str, text: str,
                        *, modus: str = "ersetzen") -> str:
    i = kapitel_finden(daten, kapitel)
    teile = _abschnitte(daten["kapitel"][i]["text"])
    j = abschnitt_finden(daten, i, unterkapitel)
    titel, alt = teile[j]
    text = re.sub(r"^##\s+.*\n+", "", str(text or "").strip())   # doppelte Ueberschrift vermeiden
    text, _weg = ohne_anweisungen(text)
    teile[j] = (titel, text if modus == "ersetzen" else (alt + "\n\n" + text).strip())
    daten["kapitel"][i]["text"] = _zusammensetzen(teile)
    stand = speichern(daten, fokus=titel, tippen=True, bereiche=[(i, titel)])
    nr = [t for t, _ in teile if t].index(titel) + 1
    return (f"Unterkapitel {i + 1}.{nr} „{titel}“ gespeichert ({len(teile[j][1].split())} Wörter)."
            + dokument_hinweis(stand))


def vorbereitung(daten: dict[str, Any], kapitel: str, unterkapitel: str = "") -> str:
    """Alles, was zum Schreiben EINES Unterkapitels gebraucht wird."""

    from backend.knowledge.schreibstil import fuer_schreiben

    i = kapitel_finden(daten, kapitel)
    k = daten["kapitel"][i]
    teile = _abschnitte(k["text"])
    benannt = [t for t, _ in teile if t]
    if not benannt:   # Kapitel ohne Unterkapitel (z. B. die Einleitung): das ganze Kapitel
        zeilen = [f"BUCH: {daten['titel']} | JETZT: Kapitel {i + 1} „{k['titel']}“ (ohne Unterkapitel)",
                  "Gliederung des Buchs: " + "; ".join(f"{n}. {x['titel']}" for n, x in enumerate(daten["kapitel"], 1))]
        if k["text"].strip():
            zeilen.append(f"BISHERIGER TEXT:\n{k['text'][:4000]}")
        if k["notizen"]:
            zeilen.append("NOTIZEN MARCS dazu:\n- " + "\n- ".join(n["text"] for n in k["notizen"][-12:]))
        zeilen.append(fuer_schreiben())
        zeilen.append("VORGEHEN: Schreibe den Text dieses Kapitels in Marcs Stil und speichere ihn mit "
                      "kapitel_schreiben (kapitel, text, modus 'ersetzen'). Danach in zwei Saetzen Bescheid geben "
                      "und fragen, ob es so passt.")
        return "\n\n".join(zeilen)
    if str(unterkapitel or "").strip():
        j = abschnitt_finden(daten, i, unterkapitel)
    else:   # das erste noch leere Unterkapitel
        leer = [n for n, (t, inh) in enumerate(teile) if t and len(inh.split()) < 30]
        if not leer:
            raise BuchFehler(f"In Kapitel {i + 1} sind alle Unterkapitel geschrieben.")
        j = leer[0]
    titel, inhalt = teile[j]
    nr = benannt.index(titel) + 1
    zeilen = [f"BUCH: {daten['titel']} | KAPITEL {i + 1}: {k['titel']} | JETZT: {i + 1}.{nr} {titel}",
              "Gliederung des Kapitels: " + "; ".join(f"{i + 1}.{n + 1} {t}" for n, t in enumerate(benannt))]
    if inhalt.strip():
        zeilen.append(f"BISHERIGER TEXT dieses Unterkapitels:\n{inhalt[:3000]}")
    if nr > 1:
        vorher = dict(teile).get(benannt[nr - 2], "")
        if vorher:
            zeilen.append(f"Schluss des vorigen Unterkapitels (Anschluss beachten): …{vorher[-600:]}")
    notizen = [n["text"] for n in k["notizen"] if titel.lower() in n["text"].lower() or "Literatur zu" not in n["text"]]
    if notizen:
        zeilen.append("NOTIZEN MARCS dazu:\n- " + "\n- ".join(notizen[-12:]))
    schluessel: list[str] = []
    for n in k["notizen"]:
        if titel.lower() in n["text"].lower():
            schluessel += re.findall(r"\[@([^\],\s]+)", n["text"])
    if schluessel:
        zeilen.append("QUELLEN FUER DIESES UNTERKAPITEL (nur diese zitieren, mit [@schluessel]; Seitenzahlen nur, "
                      "wenn sie wirklich bekannt sind):")
        for s in dict.fromkeys(schluessel):
            q = daten["quellen"].get(s)
            if q:
                zeilen.append(f"[@{s}] {literatur_eintrag(q)}" + (f"\n   Inhalt: {q['inhalt'][:400]}" if q.get("inhalt") else ""))
    else:
        zeilen.append("Noch keine Quellen fuer dieses Unterkapitel - biete eine Literaturrecherche an oder "
                      "schreibe ohne Belege, aber dann ohne konkrete Zahlen, Daten und Zitate.")
    zeilen.append(fuer_schreiben())
    zeilen.append(
        "VORGEHEN: Schreibe NUR dieses eine Unterkapitel (etwa 400-900 Woerter) in Marcs Stil, korrekte "
        "Schweizer Rechtschreibung (ss). Speichere es mit kapitel_schreiben (kapitel, unterkapitel, text). "
        "Sag Marc danach in zwei Saetzen, worum es geht, dass es im Dokument steht, und frag, was er "
        "aendern moechte oder ob es mit dem naechsten Unterkapitel weitergeht.")
    return "\n\n".join(zeilen)


def verweise_pruefen(daten: dict[str, Any], text: str) -> list[str]:
    """Warnungen zu Quellenverweisen und woertlichen Zitaten."""

    hinweise = []
    fehlend = sorted({m.group(1) for m in _VERWEIS.finditer(text) if m.group(1) not in daten["quellen"]})
    if fehlend:
        hinweise.append("Unbekannte Quellen: " + ", ".join(f"[@{s}]" for s in fehlend)
                        + " - erfasse sie mit quelle_hinzufuegen oder entferne den Verweis")
    for zitat in re.finditer(r"[„«\"]([^“»\"]{40,400})[“»\"](.{0,40})", text):
        if "[@" not in zitat.group(2):
            hinweise.append(f"Woertliches Zitat ohne Quellenverweis: „{zitat.group(1)[:60]}…“ - "
                            "Quelle [@schluessel, S. x] direkt dahinter setzen oder umformulieren")
    return hinweise


# --- Rechtschreibung (LanguageTool, frei) --------------------------------------

def rechtschreibung(text: str) -> list[dict[str, Any]]:
    """Prueft deutschen Text (de-CH). Gibt Fundstellen mit Vorschlaegen zurueck."""

    import urllib.parse
    import urllib.request

    sauber = _VERWEIS.sub(lambda m: " " * len(m.group(0)), str(text or ""))   # Verweise nicht pruefen
    sauber = re.sub(r"\[BILD:\s*\d+\]", lambda m: " " * len(m.group(0)), sauber)
    funde: list[dict[str, Any]] = []
    for start in range(0, len(sauber), 18000):
        stueck = sauber[start:start + 18000]
        daten = urllib.parse.urlencode({"text": stueck, "language": "de-CH",
                                        "disabledCategories": "TYPOGRAPHY"}).encode("utf-8")
        anfrage = urllib.request.Request("https://api.languagetool.org/v2/check", data=daten,
                                         headers={"User-Agent": "AI-Orb-Synapse/1.0"})
        with urllib.request.urlopen(anfrage, timeout=30) as antwort:  # noqa: S310
            ergebnis = json.loads(antwort.read().decode("utf-8"))
        for m in ergebnis.get("matches") or []:
            kategorie = str(((m.get("rule") or {}).get("category") or {}).get("id") or "")
            funde.append({
                "start": start + int(m.get("offset", 0)), "laenge": int(m.get("length", 0)),
                "meldung": str(m.get("message") or ""), "kategorie": kategorie,
                "vorschlag": str(((m.get("replacements") or [{}])[0] or {}).get("value") or ""),
                "stelle": stueck[max(0, m.get("offset", 0) - 20): m.get("offset", 0) + m.get("length", 0) + 20],
            })
    return funde


def korrigieren(text: str, funde: list[dict[str, Any]]) -> tuple[str, int]:
    """Uebernimmt die sicheren Vorschlaege (Rechtschreibung, Grammatik, Zeichensetzung)."""

    sicher = [f for f in funde if f["vorschlag"] and f["kategorie"] in
              ("TYPOS", "GRAMMAR", "PUNCTUATION", "CASING", "COMPOUNDING", "CONFUSED_WORDS")]
    for f in sorted(sicher, key=lambda f: -f["start"]):
        text = text[:f["start"]] + f["vorschlag"] + text[f["start"] + f["laenge"]:]
    return text, len(sicher)


# --- Aenderungen am Buch selbst (23.11.2026) -----------------------------------
# "Ich will einen Untertitel" / "die Einleitung nicht am Ende des Buches":
# Dafuer gab es kein Werkzeug - das Modell versprach es fuenfmal und tat nichts.

def eigenschaften_setzen(daten: dict[str, Any], *, titel: str | None = None, untertitel: str | None = None,
                         autor: str | None = None) -> str:
    geaendert = []
    for feld, wert in (("titel", titel), ("untertitel", untertitel), ("autor", autor)):
        if wert is None:
            continue
        wert = " ".join(str(wert).split()).strip(" .,;:„“«»\"'")
        if feld == "titel" and not wert:
            raise BuchFehler("Ein Buch braucht einen Titel.")
        if wert and wert[0].islower():
            wert = wert[0].upper() + wert[1:]
        daten[feld] = wert
        geaendert.append(f"{feld.capitalize()}: „{wert}“" if wert else f"{feld.capitalize()} entfernt")
    if not geaendert:
        raise BuchFehler("Was soll geaendert werden - Titel, Untertitel oder Autor?")
    stand = speichern(daten, fokus=next((w for w in (untertitel, titel) if w), "") or "")
    return "Gespeichert - " + "; ".join(geaendert) + "." + dokument_hinweis(stand)


def kapitel_verschieben(daten: dict[str, Any], kapitel: str, ziel: str) -> str:
    """ziel: 'anfang', 'ende', eine Nummer, 'vor <Kapitel>' oder 'nach <Kapitel>'."""

    i = kapitel_finden(daten, kapitel)
    k = daten["kapitel"].pop(i)
    z = " ".join(str(ziel or "").lower().split())
    if z in ("", "anfang", "vorne", "beginn", "1", "erstes", "zuerst"):
        pos = 0
    elif z in ("ende", "hinten", "schluss", "letztes"):
        pos = len(daten["kapitel"])
    elif re.fullmatch(r"\d{1,2}", z):
        pos = max(0, min(len(daten["kapitel"]), int(z) - 1))
    elif re.match(r"(vor|nach)\s+", z):
        richtung, rest = z.split(None, 1)
        daten["kapitel"].insert(i, k)   # zum Suchen kurz zuruecklegen
        j = kapitel_finden(daten, rest)
        daten["kapitel"].pop(i)
        j = j - 1 if j > i else j
        pos = j if richtung == "vor" else j + 1
    else:
        daten["kapitel"].insert(i, k)
        raise BuchFehler("Wohin? 'anfang', 'ende', eine Nummer oder 'vor/nach <Kapitel>'.")
    daten["kapitel"].insert(pos, k)
    stand = speichern(daten, fokus=k["titel"])
    reihenfolge = "; ".join(f"{n}. {x['titel']}" for n, x in enumerate(daten["kapitel"], 1))
    return f"„{k['titel']}“ steht jetzt an Stelle {pos + 1}. Reihenfolge: {reihenfolge}." + dokument_hinweis(stand)


def anweisung_verstehen(text: str, daten: dict[str, Any]) -> list[tuple[str, dict[str, str]]]:
    """Erkennt klare Buchaenderungen in Marcs Satz - fuer die direkte Ausfuehrung."""

    t = " ".join(str(text or "").split())
    klein = t.lower()
    aktionen: list[tuple[str, dict[str, str]]] = []

    # Untertitel
    if "untertitel" in klein:
        wert = ""
        m = re.search(r"[„«\"]([^“»\"]{3,140})[“»\"]\s*(?:ist|als|soll)?[^.!?]{0,20}untertitel", t, re.I) \
            or re.search(r"untertitel[^„«\".!?]{0,40}[„«\"]([^“»\"]{3,140})[“»\"]", t, re.I)
        if m:
            wert = m.group(1)
        else:
            m = re.search(r"(?:^|[.!?]\s*)(?:synapse,?\s*)?([^.!?]{3,140}?)\s+(?:ist|wird|soll)\s+(?:der|mein|als)\s+untertitel",
                          t, re.I)
            if m:
                wert = m.group(1)
            else:
                m = re.search(r"(?i:untertitel)\s*(?::|(?i:ist|lautet|heisst|heißt|soll\s+(?:lauten|heissen|heißen|sein)|"
                              r"wird))?\s*((?i:zwischen)\s[^.!?]{3,120}|[A-ZÄÖÜ][^.!?]{2,120})", t)
                if m and not re.match(r"(nicht|noch|fehlt|hinzu|ein|ins|im|in)\b", m.group(1), re.I):
                    wert = re.split(r"\s+(?:ins|in das|nach dem|unter dem|hinzu|bitte)\b", m.group(1))[0]
        wert = wert.strip(" ,.:;„“«»\"'")
        if 3 <= len(wert) <= 140 and wert.lower() != daten.get("untertitel", "").lower():
            aktionen.append(("untertitel", {"wert": wert}))

    # Kapitel verschieben ("Einleitung an den Anfang", "nicht am Ende")
    nach_vorn = re.search(r"an den anfang|am anfang|nach vorne|ganz vorne|zuerst|als erstes|"
                          r"nicht (?:am|ans) ende|nicht (?:am|ans) schluss|immer noch (?:am|ans) ende|noch immer (?:am|ans) ende|vor (?:das|dem) (?:erste|inhalt)", klein)
    nach_hinten = re.search(r"\b(?:ans|an das) ende\b|nach hinten|zum schluss|als letztes", klein)
    if nach_vorn or nach_hinten:
        for n, k in enumerate(daten["kapitel"]):
            if k["titel"].lower() in klein:
                ziel = "anfang" if nach_vorn else "ende"
                schon = (n == 0) if ziel == "anfang" else (n == len(daten["kapitel"]) - 1)
                if not schon:
                    aktionen.append(("verschieben", {"kapitel": k["titel"], "ziel": ziel}))
                break
    return aktionen


# --- Sprachmodell mit Offline-Rueckfall (23.11.2026) ---------------------------
# Ohne Internet (oder ohne OpenAI-Schluessel) schreibt das lokale Modell in
# Ollama weiter, statt dass Buchfunktionen ganz ausfallen.

def _lokales_modell() -> str:
    try:
        import yaml  # type: ignore[import-untyped]

        from backend.utils.paths import get_data_dir

        for kandidat in (get_data_dir().parent / "config.yaml", Path(__file__).resolve().parents[2] / "config.yaml"):
            if kandidat.exists():
                konf = yaml.safe_load(kandidat.read_text(encoding="utf-8")) or {}
                modell = ((konf.get("ai") or konf.get("providers") or {}).get("fallback") or {}).get("model")
                if modell:
                    return str(modell)
    except Exception:  # noqa: BLE001
        pass
    return "lfm2.5:8b"


def sprachmodell(nachrichten: list[dict[str, Any]], *, modell: str = "gpt-4.1", json_antwort: bool = False,
                 temperatur: float = 0.3, zeitlimit: int = 120, kostenlos: bool = False) -> str:
    import os
    import urllib.request

    schluessel = "" if kostenlos else os.environ.get("OPENAI_API_KEY", "").strip()
    fehler: Exception | None = None
    groq = os.environ.get("GROQ_API_KEY", "").strip() if kostenlos else ""
    if groq:   # 27.11.2026: kostenloses Kontingent bei Groq
        nutzlast_g: dict[str, Any] = {"model": "llama-3.3-70b-versatile", "temperature": temperatur,
                                      "messages": nachrichten}
        if json_antwort:
            nutzlast_g["response_format"] = {"type": "json_object"}
        try:
            anfrage = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions",
                                             data=json.dumps(nutzlast_g).encode("utf-8"),
                                             headers={"Authorization": f"Bearer {groq}",
                                                      "Content-Type": "application/json",
                                                      "User-Agent": "AI-Orb-Synapse/1.0"})
            with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:  # noqa: S310
                return json.loads(antwort.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
        except Exception as e:  # noqa: BLE001
            fehler = e
    if schluessel:
        nutzlast: dict[str, Any] = {"model": modell, "temperature": temperatur, "messages": nachrichten}
        if json_antwort:
            nutzlast["response_format"] = {"type": "json_object"}
        try:
            anfrage = urllib.request.Request("https://api.openai.com/v1/chat/completions",
                                             data=json.dumps(nutzlast).encode("utf-8"),
                                             headers={"Authorization": f"Bearer {schluessel}",
                                                      "Content-Type": "application/json"})
            with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:  # noqa: S310
                return json.loads(antwort.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
        except Exception as e:  # noqa: BLE001 - offline? dann lokal
            fehler = e
    try:   # Rueckfall: lokales Modell ueber Ollama
        nutzlast = {"model": _lokales_modell(), "messages": nachrichten, "stream": False,
                    "options": {"temperature": temperatur, "num_ctx": 8192}}
        if json_antwort:
            nutzlast["format"] = "json"
        anfrage = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(nutzlast).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(anfrage, timeout=max(zeitlimit, 300)) as antwort:  # noqa: S310
            return json.loads(antwort.read().decode("utf-8"))["message"]["content"].strip()
    except Exception as e:  # noqa: BLE001
        raise BuchFehler(f"Weder OpenAI noch das lokale Modell waren erreichbar ({fehler or e}).") from e


# --- Selbst schreiben (23.11.2026) ---------------------------------------------
# "Schreib eine neue Einleitung" - das Modell las den Text vor, statt ihn ins
# Buch zu schreiben. Jetzt verfasst das Werkzeug den Text selbst und
# speichert ihn; das Modell meldet nur noch, was im Buch steht.

def _modell_schreiben(anweisung: str, vorlage: str, *, schluss: bool = False) -> str:
    system = (
        "Du schreibst als Ghostwriter an Marcs Sachbuch mit. Schreibe NUR den Fliesstext des verlangten "
        "Abschnitts - keine Ueberschrift, keine Vorbemerkung, keine Rueckfrage. Deutsch in Schweizer "
        "Schreibweise (ss statt ß), Anfuehrungszeichen wie in Marcs Stil. Leerzeile = neuer Absatz. Zitiere nur "
        "Quellen aus der Vorlage mit [@schluessel] bzw. [@schluessel, S. x] und nur mit Seitenzahlen, die dort "
        "stehen; ohne Quelle keine konkreten Zahlen, Daten oder woertlichen Zitate. Nichts erfinden. "
        "KEINE Saetze ueber das Kapitel selbst (nicht 'Dieses Kapitel behandelt ...', 'Es behandelt ...'), "
        + ("das Schlusskapitel fasst das Buch inhaltlich zusammen - in eigenen Worten, nicht als Inhaltsangabe "
           "('Kapitel 3 behandelte ...')." if schluss else
           "keine Zusammenfassung oder Vorschau am Ende - der Text endet mit einem inhaltlichen Gedanken.")
    )
    text = sprachmodell([{"role": "system", "content": system},
                         {"role": "user", "content": f"{vorlage}\n\nAUFTRAG VON MARC: {anweisung}"}],
                        temperatur=0.7)
    text = re.sub(r"^\s*#+\s.*\n+", "", str(text).strip())   # versehentliche Ueberschrift weg
    return text.replace("ß", "ss").strip()


_SCHLUSS = re.compile(r"\b(schluss\w*|ausblick|fazit|zusammenfassung|resümee|resuemee|nachwort|epilog|"
                      r"abschliessend\w*|abschließend\w*)\b", re.I)


def _schlusstitel(wunsch: str) -> str:
    w = str(wunsch or "").lower()
    ausblick = "ausblick" in w
    fazit = any(x in w for x in ("fazit", "zusammenfassung", "resümee", "resuemee"))
    if ausblick and fazit:
        return "Fazit und Ausblick"
    if ausblick:
        return "Ausblick"
    if fazit:
        return "Fazit"
    if "nachwort" in w:
        return "Nachwort"
    return "Schlussbetrachtung"


def buch_ueberblick(daten: dict[str, Any], hoechstens: int = 7000) -> str:
    """Kurzfassung aller Kapitel - Grundlage fuer Schluss- und Einleitungskapitel."""

    zeilen = []
    for n, k in enumerate(daten["kapitel"], 1):
        zeilen.append(f"Kapitel {n}: {k['titel']}")
        for titel, inhalt in _abschnitte(k["text"]):
            saetze = re.split(r"(?<=[.!?])\s+", " ".join(_VERWEIS.sub("", inhalt).split()))
            kern = " ".join(saetze[:2])[:260]
            if kern:
                zeilen.append(f"  - {titel or k['titel']}: {kern}")
    return "\n".join(zeilen)[:hoechstens]


def _abschnitt_leer(titel: str, inhalt: str) -> bool:
    """Ein wirklich leeres bzw. Platzhalter-Unterkapitel - kein kurzer echter Text."""

    text = " ".join(str(inhalt or "").split()).strip("() .")
    return (not text or bool(re.fullmatch(
        r"(?:dieses kapitel ist noch leer|noch leer|tbd|offen)\.?", text, re.I)))


# --- Kapitel aus einem Dokument (27.11.2026) --------------------------------
# Wenn Marc ein Dokument angelegt und sagt, Kapitel 1 solle daraus werden,
# soll Synapse den Text aus dem Dokument nehmen - nicht mit dem Modell
# alles wieder raten. Der Text-PDF-Fallback in anhaenge.py lest einfache
# PDFs auch ohne pypdf/OpenAI.

_ABSchnitte_DOKUMENT = (
    "Zahlen: was sich sagen lässt und was nicht",
    "Wie lange es Rom gab",
    "Warum der Westen zerfiel",
    "Rom und unsere Zeit",
    "Größe im Vergleich",
    "Integration, Gewalt und eine These",
    "Quellen",
)


def _kapitel_text_reinigen(text: str) -> str:
    """Nimmt Deckseite/TOC und Kapitelmarke heraus und setzt Unterkapitel.

    Der PDF-Text beginnt bei vielen Exporteuren mit Titel, Autor und TOC.
    Damit daraus ein Kapitel wird, ab „KAPITEL 1“ nutzen - nicht das ganze
    Paket. Die gewohnten Ueberschriften des Dokuments werden zu ##-Abschnitten.
    """
    text = str(text or "").strip()
    if not text:
        return ""
    # Kapitelmarke und Titel des Kapitels entfernen, aber den Text behalten.
    # Das TOC enthaelt ebenfalls "Kapitel 1"; die letzte Marke ist das echte Kapitel.
    marken = list(re.finditer(r"KAPITEL\s+\d+\b", text, re.I))
    if marken:
        m = marken[-1]
        text = text[m.start():]
        # "KAPITEL 1 · AUFTAKT / Das Römische Reich" -> nichts, aber den
        # Einleitungssatz ("Dieser Auftakt ...") bleibt.
        if re.search(r"Dieser\s+Auftakt", text, re.I):
            text = re.sub(r"^\s*KAPITEL\s+\d+.*?(?=Dieser\s+Auftakt)", "",
                          text, count=1, flags=re.I | re.S)
        else:
            text = re.sub(r"^\s*KAPITEL\s+\d+[^\n]*\n?", "", text, count=1)
            text = re.sub(r"^\s*Das\s+Römische\s+Reich\s*\n?", "", text, count=1, flags=re.I)
    else:
        # Kein Kapitelmarken-Versprechen: erste zwei Zeilen sind oft Deckseite.
        zeilen = [z for z in text.splitlines() if z.strip()]
        if len(zeilen) > 2 and re.search(r"untergehen|buchanfang|skizze", zeilen[0], re.I):
            text = "\n".join(zeilen[2:])

    # Abschnittsueberschriften des Dokuments in ##-Absaetze.
    muster = "|".join(re.escape(a) for a in _ABSchnitte_DOKUMENT)
    teile = re.split(rf"(?=(?:{muster})\b)", text, flags=re.I)
    absaetze: list[str] = []
    for teil in teile:
        teil = " ".join(str(teil).split())
        if not teil:
            continue
        titel = next((a for a in _ABSchnitte_DOKUMENT
                      if re.match(rf"^{re.escape(a)}\b", teil, re.I)), None)
        if titel:
            inhalt = re.sub(rf"^\s*{re.escape(titel)}\b\.?\s*", "", teil, count=1, flags=re.I).strip()
            absaetze.append(f"## {titel}")
            if inhalt:
                absaetze.append(inhalt)
        else:
            absaetze.append(teil)
    return "\n\n".join(absaetze).strip()


def kapitel_aus_dokument(daten: dict[str, Any], kapitel: str | int, pfad: str | Path, *,
                        modus: str = "anhaengen", titel: str | None = None,
                        frage: str = "") -> str:
    """Schreibt ein Kapitel aus einem Dokument (PDF/ODT/Word) in das Buch.

    27.11.2026: Der Anhang „Wie Großreiche untergehen - Buchanfang.pdf“ ist
    die Quelle fuer Kapitel 1. Bisher liest Synapse die Datei nicht und
    erfindet dann allgemeine Weltreiche. Diese Funktion nimmt den Dokumenttext
    direkt, ersetzt das Kapitel (modus="ersetzen") oder haengt es an.
    """
    from backend.knowledge import anhaenge

    quelle = Path(str(pfad))
    if not quelle.is_file():
        raise BuchFehler(f"Dokument nicht gefunden: {quelle.name}")
    roh = anhaenge.lesen(quelle, frage=frage, hoechstens=60000)
    text = _kapitel_text_reinigen(roh)
    if len(text.split()) < 80:
        raise BuchFehler("Das Dokument liefert zu wenig Text - vielleicht ein Scan ohne Text-Ebene.")
    i = kapitel_finden(daten, kapitel)
    k = daten["kapitel"][i]
    if titel:
        k["titel"] = str(titel).strip()
    elif not k["titel"].strip() or k["titel"].strip().lower().startswith("kapitel "):
        # Ein rein nummerischer Titel wird mit dem dokumentinternen Titel verbessert.
        dokumenttitel = ""
        if re.search(r"Das\s+Römische\s+Reich", roh, re.I):
            dokumenttitel = "Das Römische Reich"
        elif "Römische Reich" in text:
            dokumenttitel = "Das Römische Reich"
        if dokumenttitel:
            k["titel"] = dokumenttitel
    if modus == "ersetzen":
        k["text"] = text
    else:
        k["text"] = (k["text"].rstrip() + "\n\n" + text).strip()
    stand = speichern(daten, fokus=k["titel"], tippen=True, bereiche=[(i, None)])
    return (f"Kapitel {i + 1} „{k['titel']}“ {modus} aus „{quelle.name}“: "
            f"{len(k['text'].split())} Wörter ({stand}).")


_DOKUMENT_WORT = re.compile(
    r"\b(dokumente?|datei(?:en)?|pdf|anhang(?:e)?|buchanfang|hochgeladen|uploaded)\b", re.I)
_INFO_WORT = re.compile(
    r"\b(infos?|angaben?|gegeben|dokumente?|dateien?|pdf|anhang(?:e)?|buchanfang)\b", re.I)
_SCHRIFT_WORT = re.compile(
    r"\b(schreib\w*|verfass\w*|ergänz\w*|ergaenz\w*|neu|ersetz\w*)\b", re.I)


def dokument_zu_kapitel(text: str, daten: dict[str, Any]) -> tuple[int, Path] | None:
    """Erkennt „Kapitel 1 aus dem Dokument/aus den Infos, die ich gegeben habe“.

    Rueckgabe (Kapitelnummer, Pfad) oder None. Der Aufrufer liest dann direkt
    mit kapitel_aus_dokument - das Modell bekommt den Text nicht als Bauchgefühl,
    sondern die Datei als Quelle.
    """
    t = " ".join(str(text or "").split())
    # "Schreib Kapitel 1, aber ohne Dokument" / "nicht aus dem PDF" ist kein
    # Anhangs-Fall, sondern ein normaler Schreibauftrag.
    if re.search(r"\b(?:ohne|auf wahlweise|kein)\s+(?:das\s+)?(?:dokument|pdf|anhang)\b"
                 r"|\bnicht\s+(?:aus|mit)\s+(?:dem\s+|dem\s+)?(?:dokument|pdf|anhang)\b", t, re.I):
        return None
    # Der Anhang ist die Quelle, wenn Marc das Kapitel aus dem Text/Dokument
    # ersetzt oder komplett neu schreibt - auch ohne das Wort "Dokument":
    # "das erste Kapitel des Textes, das wir angefangen haben ... komplett neu"
    # oder "das erste Kapitel im Text ersetzen".
    erkennt_quelle = bool(_DOKUMENT_WORT.search(t) or _INFO_WORT.search(t)
                         or re.search(r"nicht\s+(?:die\s+)?(?:infos|angaben)", t, re.I))
    ersetzt_oder_neu = bool(re.search(
        r"\b(?:ersetz\w*|komplett\s+neu|neu\s+schreib\w*|neu\s+mak\w*|"
        r"im\s+Text|des\s+Textes|angefangen)\b", t, re.I))
    if not (erkennt_quelle or ersetzt_oder_neu):
        return None
    if not re.search(r"\b(kapitel|buch)\b", t, re.I):
        return None
    if not _SCHRIFT_WORT.search(t) and not re.search(
            r"nicht\s+(?:die\s+)?(?:infos|angaben)", t, re.I):
        return None

    from backend.knowledge import anhaenge

    dateien = anhaenge.neueste(10)
    if not dateien:
        return None
    pfad: Path | None = None
    try:
        pfad = anhaenge.finden(t)
    except anhaenge.AnhangFehler:
        pass
    if pfad is None:
        kandidaten = [p for p in dateien
                      if p.suffix.lower() in {".pdf", ".odt", ".docx", ".rtf", ".txt"}]
        if len(kandidaten) == 1:
            pfad = kandidaten[0]
        else:
            # Kein Raten bei mehreren Dateien: nach den Worten aus der Anfrage.
            for frage in ("Buchanfang", "Grossreich", "Weltreich", "Römisch", "Roman", "Anhang"):
                try:
                    pfad = anhaenge.finden(frage)
                    break
                except anhaenge.AnhangFehler:
                    continue
    if pfad is None:
        return None
    kapitel = 1
    m = re.search(r"\bkapitel\s+(\d{1,2})\b", t, re.I)
    if m:
        kapitel = int(m.group(1))
    elif re.search(r"\b(erste|erstes)\b", t, re.I) or re.search(r"\bchapter\s*1\b", t, re.I):
        kapitel = 1
    try:
        kapitel_finden(daten, kapitel)
    except Exception:  # noqa: BLE001 - existierendes Kapitel pruefen
        return None
    return kapitel, pfad


def verfassen(daten: dict[str, Any], kapitel: str, unterkapitel: str = "", wunsch: str = "") -> str:
    """Schreibt ein Kapitel ohne Unterkapitel oder ein Unterkapitel neu und speichert es."""

    # 27.11.2026: "Schreibe Kapitel 8 als Zusammenfassung/Ausblick" scheiterte mit
    # "Kapitel 8 gibt es nicht". Das naechste Kapitel bzw. ein Schlusskapitel wird angelegt.
    angabe = str(kapitel or "").strip()
    neue_nummer = re.fullmatch(r"\d{1,2}", angabe) and int(angabe) == len(daten["kapitel"]) + 1
    schluss_gesucht = bool(_SCHLUSS.search(f"{angabe} {wunsch}"))
    if neue_nummer or (schluss_gesucht and not any(_SCHLUSS.search(k["titel"]) for k in daten["kapitel"])
                       and not re.fullmatch(r"\d{1,2}", angabe)):
        titel = _schlusstitel(wunsch) if schluss_gesucht or not neue_nummer else f"Kapitel {angabe}"
        if neue_nummer and not schluss_gesucht:
            m = re.search(r"(?:titel|heisst|heißt|namens|mit dem namen)\s+[«„\"]?([^»“\".,]{3,60})", wunsch, re.I)
            titel = m.group(1).strip() if m else titel
        daten["kapitel"].append({"titel": titel, "text": "", "notizen": []})
        speichern(daten)
        kapitel = str(len(daten["kapitel"]))
    elif schluss_gesucht and not re.fullmatch(r"\d{1,2}", angabe):
        kapitel = next(str(n) for n, k in enumerate(daten["kapitel"], 1) if _SCHLUSS.search(k["titel"]))

    i = kapitel_finden(daten, kapitel)
    k = daten["kapitel"][i]
    benannt = [t for t, _ in _abschnitte(k["text"]) if t]
    # "Komplett neu" / "im Text ersetzen" heisst das ganze Kapitel, nicht ein
    # Unterkapitel. Sonst kommt hier der alte Fehler "alle Unterkapitel
    # geschrieben", obwohl Marc den ganzen Kapiteltext ersetzen will.
    ganzes_kapitel = bool(re.search(
        r"\b(?:komplett\s+neu|im\s+Text\s+ersetzen|im\s+Text|des\s+Textes|"
        r"angefangen|gesamtes\s+Kapitel|ganzes\s+Kapitel|ganz\s+der\s+Text)\b",
        wunsch, re.I))
    ersetzen = bool(re.search(
        r"\b(neu schreiben|schreibe neu|ersetz\w*|vollständig(?:en)? (?:neue )?fassung|"
        r"complett(?:e)? (?:neue )?fassung|komplett\s+neu)\b", wunsch, re.I)) or ganzes_kapitel
    if benannt and not unterkapitel and (ersetzen or ganzes_kapitel):
        from backend.knowledge.schreibstil import fuer_schreiben

        gliederung = "; ".join(f"{n + 1}. {t}" for n, (t, _) in enumerate(_abschnitte(k["text"])) if t)
        vorlage = (
            f"BUCH: {daten['titel']} | KAPITEL {i + 1}: {k['titel']} | "
            f"GESAMTES KAPITEL ERSETZEN (nicht nur ein Unterkapitel)\n"
            f"Gliederung: {gliederung}\n\n"
            f"BISHERIGER TEXT:\n{k['text'][:6000]}\n\n{fuer_schreiben()}"
        )
    else:
        vorlage = vorbereitung(daten, str(i + 1), unterkapitel)
    ist_schluss = bool(_SCHLUSS.search(k["titel"])) and not unterkapitel
    if ist_schluss:
        vorlage = ("SCHLUSSKAPITEL DES BUCHS. Das Buch enthaelt bisher:\n" + buch_ueberblick(daten)
                   + "\n\n" + vorlage)
        wunsch = (wunsch + " Fasse die Kernaussagen der Kapitel in eigenen Worten zusammen, ziehe ein Fazit und "
                  "gib einen begruendeten Ausblick. Etwa 700-1100 Woerter.").strip()
    ziel = (f"Unterkapitel „{unterkapitel}“ in Kapitel {i + 1} „{k['titel']}“" if unterkapitel and benannt
            else f"Kapitel {i + 1} „{k['titel']}“")
    aufzaehlung = bool(re.search(r"Kontinente.*Völker.*Sprachen.*Städte.*Häfen.*Menschen.*Religionen.*Götter",
                                wunsch, re.I | re.S))
    if aufzaehlung:
        anweisung = (
            f"Schreibe {ziel} als nummerierte Liste in der exakten Reihenfolge: "
            "1 Kontinente, 2 Völker, 3 Sprachen, 4 Städte, 5 Häfen, 6 Menschen, "
            "7 Religionen, 8 Götter. Jede Zeile: Kategorie – Anzahl mit Quelle [@schluessel]. "
            "Wenn keine Quelle in der Vorlage steht, schreibe „Quelle: offen“ statt eines erfundenen [@schluessel]. "
            "Keine Fließtext-Erweiterung, keine allgemeinen Sätze, keine Zusammenfassung. "
            "Wenn eine Zahl nicht belegbar ist, schreibe „nicht belegbar“ statt zu erfinden. "
            "Etwa 150-350 Wörter. " + wunsch
        )
    else:
        anweisung = f"Schreibe {ziel} neu, etwa 400-800 Woerter. {wunsch}"
    text = _modell_schreiben(anweisung, vorlage, schluss=ist_schluss)
    text = re.sub(r"^\s*#+\s.*\n+", "", text).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Nummerierte Listen muessen eigene Absaetze bleiben, sonst fasst
    # ohne_anweisungen sie zu einem Textblock zusammen.
    text = re.sub(r"(?m)^\s*(\d{1,2})[.)]\s+", r"\n\n\1. ", text).strip()
    if benannt and unterkapitel:
        meldung = abschnitt_schreiben(daten, str(i + 1), unterkapitel, text, modus="ersetzen")
    elif benannt and not ersetzen:
        # Ein bestehendes Unterkapitel wird ersetzt, wenn Marc eines nennt.
        # Sonst wird ein neues angehängt - das alte Kapitel bleibt erhalten.
        leer = next((n for n, (t, inhalt) in enumerate(_abschnitte(k["text"]))
                        if t and _abschnitt_leer(t, inhalt)), None)
        titel = "Römisches Reich" if re.search(r"römisch|roma", wunsch, re.I) else "Aufzählung"
        teile = _abschnitte(k["text"])
        vorhanden = next((n for n, (t, inhalt) in enumerate(teile) if t and t.lower() == titel.lower()), None)
        if leer is not None and vorhanden is None:
            meldung = abschnitt_schreiben(daten, str(i + 1), _abschnitte(k["text"])[leer][0], text, modus="ersetzen")
        else:
            if vorhanden is not None:
                teile[vorhanden] = (titel, text)
            else:
                teile.append((titel, text))
            k["text"] = _zusammensetzen(teile)
            meldung = kapitel_schreiben(daten, str(i + 1), k["text"], modus="ersetzen")
    else:
        meldung = kapitel_schreiben(daten, str(i + 1), text, modus="ersetzen")
    hinweise = verweise_pruefen(daten, text)
    if aufzaehlung and not re.search(r"\[@[^\]]+\]", text):
        hinweise.append("Für die Zahlen fehlen noch Quellen. Bitte 'Literaturrecherche zu Kapitel 1' sagen.")
    hinweise = list(dict.fromkeys(hinweise))
    return (f"Buch aktualisiert: {meldung}"
            + (f"\nHinweise: {'; '.join(hinweise)}" if hinweise else ""))


_SCHREIBVERB = re.compile(r"\b(schreib\w*|verfass\w*|formulier\w*|überarbeit\w*|ueberarbeit\w*|ausarbeit\w*|"
                          r"entwirf|entwerf\w*|neu machen|neue fassung|umschreib\w*|ausformulier\w*|"
                          r"ergänz\w*|ergaenz\w*|aufzähl\w*|aufzaehl\w*)\b", re.I)
_AUFZAHLUNG = re.compile(r"\b(aufzählung|aufzaehlung|aufzählen|aufzaehlen|auflisten|liste)\b", re.I)
_ERGANZEN = re.compile(r"\b(ergänz\w*|ergaenz\w*|aufnehmen|einbau\w*|ins dokument|im dokument|"
                      r"in den text|im text|reinschreiben)\b", re.I)


def _wunsch_kürzen(text: str) -> str:
    """Zieht den eigentlichen Schreibauftrag aus einem lauten Gesprächssatz.

    „Synapse, ich möchte, dass du recherchierst ... Das Römische Reich umfasste
    Anzahl Kontinente, dann Anzahl Völker ...“ wird zu der konkreten Liste.
    Wenn keine Liste erkennbar ist, bleibt der Satz stehen.
    """

    w = " ".join(str(text or "").split())
    if not w:
        return ""
    # Der klarste Fall: ein Satz ab „Das Römische Reich ...“ mit der Kategorienliste.
    m = re.search(r"(Das\s+Römische\s+Reich[^.]*\.)", w, re.I)
    if m and re.search(r"Kontinente|Völker|Sprachen|Städte|Häfen|Menschen|Religionen|Götter", m.group(1), re.I):
        w = m.group(1)
    else:
        kategorien = (r"Kontinente", r"Völker", r"Sprachen", r"Städte", r"Häfen", r"Menschen", r"Religionen", r"Götter")
        stellen = [x.start() for k in kategorien for x in re.finditer(k, w, re.I)]
        if len(stellen) >= 4:
            start = max(0, min(stellen) - 120)
            # Am Satzanfang ansetzen, damit kein halber Satz übrig bleibt.
            start = max(w.rfind(". ", 0, start) + 2, start)
            ende = min(len(w), max(stellen) + 120)
            w = w[start:ende]
            w = re.sub(r"\s+(Das wäre der Text[^\n]*|Ich wiederhole[^\n]*|Nur schreiben[^\n]*).*$", "",
                       w, flags=re.I | re.S)
    if re.search(r"römisch|roma", w, re.I) and not re.match(r"^(das )?römische? reich", w, re.I):
        w = "Römisches Reich: " + w
    return w.strip(" ,.;:")


def schreibauftrag_verstehen(text: str, daten: dict[str, Any]) -> dict[str, str] | None:
    """'Schreib eine neue Einleitung' / 'schreib Kapitel 2.3' -> {kapitel, unterkapitel, wunsch}."""

    t = " ".join(str(text or "").split())
    klein = t.lower()
    schreibakt = bool(_SCHREIBVERB.search(t) or _AUFZAHLUNG.search(t) or _ERGANZEN.search(t)
                     or "gefällt mir nicht" in klein or "gefaellt mir nicht" in klein)
    # Reine Recherche-Anfragen gehen nicht in den Schreibauftrag. Ein Satz wie
    # „ich möchte recherchieren und Kapitel 1 ergänzen“ ist aber ein Schreibauftrag.
    if not schreibakt and re.search(r"\b(literatur|quellen|recherch|untertitel|notiz)\w*", klein):
        return None
    # 27.11.2026: "Wir brauchen noch ein abschliessendes Kapitel, einen Ausblick" / "Erstelle Kapitel 8"
    if "kapitel" in klein and (_SCHLUSS.search(t) or re.search(r"\b(erstell|brauch|leg\w* .{0,20}an|neues)\w*", klein)):
        m = re.search(r"\bkapitel\s*(\d{1,2})\b", klein)
        if _SCHLUSS.search(t) and not (m and int(m.group(1)) <= len(daten["kapitel"])):
            return {"kapitel": m.group(1) if m else "Schluss", "unterkapitel": "", "wunsch": t}
        if m and int(m.group(1)) == len(daten["kapitel"]) + 1:
            return {"kapitel": m.group(1), "unterkapitel": "", "wunsch": t}
    neu = re.search(r"\bneue[nrs]?\s+(einleitung|vorwort|fassung|version)", klein)
    if not (schreibakt or neu or "gefällt mir nicht" in klein or "gefaellt mir nicht" in klein):
        return None
    wunsch = _wunsch_kürzen(t)
    m = re.search(r"\b(?:unter)?kapitel\s*(\d{1,2})(?:\.(\d{1,2}))?", klein)
    if m:
        return {"kapitel": m.group(1), "unterkapitel": m.group(2) or "", "wunsch": wunsch}
    # „Schreibe jetzt Kapitel.“ ohne Nummer: wenn genau ein Kapitel existiert, ist das es.
    if "kapitel" in klein and len(daten["kapitel"]) == 1:
        return {"kapitel": "1", "unterkapitel": "", "wunsch": wunsch}
    for wort in ("einleitung", "vorwort", "schluss", "nachwort", "fazit"):
        if wort in klein:
            for k in daten["kapitel"]:
                if k["titel"].lower() == wort:
                    return {"kapitel": k["titel"], "unterkapitel": "", "wunsch": wunsch}
            if wort in ("einleitung", "vorwort"):
                return {"kapitel": "__neu__" + wort.capitalize(), "unterkapitel": "", "wunsch": wunsch}
    for k in daten["kapitel"]:   # Unterkapitel- oder Kapiteltitel im Satz
        for titel in [x for x, _ in _abschnitte(k["text"]) if x]:
            if len(titel) > 4 and titel.lower() in klein and titel.lower() != "einleitung":
                return {"kapitel": k["titel"], "unterkapitel": titel, "wunsch": wunsch}
        if len(k["titel"]) > 4 and k["titel"].lower() in klein:
            return {"kapitel": k["titel"], "unterkapitel": "", "wunsch": wunsch}
    return None


# --- Belege in den Text einarbeiten (23.11.2026) -------------------------------
# "Fuege die Quellen im Text an und lege das Quellenverzeichnis an": Bisher
# startete das jedes Mal eine neue Recherche. Jetzt werden die gefundenen
# Quellen an passender Stelle als [@schluessel] in den vorhandenen Text gesetzt;
# das Verzeichnis am Ende entsteht daraus von selbst.

def _kandidaten(daten: dict[str, Any], kapitel: dict[str, Any], titel: str, text: str, hoechstens: int = 14) -> list[str]:
    genannt: list[str] = []
    for n in kapitel["notizen"]:
        if f"«{titel}»".lower() in n["text"].lower() or (not titel and "Literatur zu" in n["text"]):
            genannt += re.findall(r"\[@([^\],\s]+)", n["text"])
    woerter = {w for w in re.findall(r"[a-zäöüß]{6,}", text.lower())}

    def punkte(s: str) -> int:
        q = daten["quellen"][s]
        inhalt = f"{q.get('titel', '')} {q.get('inhalt', '')} {q.get('titel_de', '')}".lower()
        return sum(1 for w in woerter if w in inhalt)

    rest = sorted((s for s in daten["quellen"] if s not in genannt), key=punkte, reverse=True)
    liste = [s for s in dict.fromkeys(genannt) if s in daten["quellen"]][:hoechstens]
    liste += [s for s in rest if punkte(s) >= 1][: max(0, hoechstens - len(liste))]
    return liste


def _belege_setzen(text: str, quellen: str) -> str:
    """Laesst das Modell nur die STELLEN fuer Verweise bestimmen und setzt sie selbst ein -
    der Text bleibt so Buchstabe fuer Buchstabe erhalten."""

    auftrag = (
        "Du bist Lektor eines Sachbuchs. Ordne den Saetzen des Textes passende Quellen aus der Liste zu: "
        "Eine Quelle passt, wenn sie das Thema bzw. die Aussage des Satzes behandelt. Pro Absatz moeglichst "
        "mindestens ein Verweis, wenn irgendeine Quelle passt; insgesamt hoechstens ein Verweis pro Satz. "
        "Antworte als JSON: {\"verweise\": [{\"stelle\": \"<die letzten 4 bis 8 Woerter des Satzes, exakt "
        "wie im Text, ohne Satzzeichen am Ende>\", \"quelle\": \"<schluessel>\"}]}. Nur Schluessel aus der "
        "Liste, keine Seitenzahlen.\n\n"
        f"QUELLEN:\n{quellen}\n\nTEXT:\n{text}"
    )
    roh = sprachmodell([{"role": "user", "content": auftrag}], json_antwort=True, temperatur=0)
    try:
        verweise = json.loads(roh).get("verweise") or []
    except (json.JSONDecodeError, AttributeError):
        return text
    return verweise_einsetzen(text, verweise)


def verweise_einsetzen(text: str, verweise: list[dict[str, Any]]) -> str:
    for v in verweise:
        stelle = " ".join(str(v.get("stelle") or "").split()).rstrip(".,;:!?")
        quelle = str(v.get("quelle") or "").strip().lstrip("@").strip("[]")
        if len(stelle) < 8 or not quelle:
            continue
        muster = re.escape(stelle).replace(r"\ ", r"\s+")
        m = re.search(muster + r"(?!\s*\[@)", text)
        if m:
            text = text[:m.end()] + f" [@{quelle}]" + text[m.end():]
    return text


def belege_einarbeiten(daten: dict[str, Any], kapitel: str = "") -> str:
    if not daten["quellen"]:
        raise BuchFehler("Es sind noch keine Quellen erfasst - zuerst eine Literaturrecherche machen.")
    nummern = [kapitel_finden(daten, kapitel)] if str(kapitel or "").strip() else range(len(daten["kapitel"]))
    gesetzt, abschnitte, letzter = 0, 0, ""
    geaenderte_bereiche: list[tuple[int, str | None]] = []
    for i in nummern:
        k = daten["kapitel"][i]
        teile = _abschnitte(k["text"])
        geaendert = False
        for n, (titel, inhalt) in enumerate(teile):
            if len(inhalt.split()) < 40:
                continue
            liste = _kandidaten(daten, k, titel or k["titel"], inhalt)
            if not liste:
                continue
            quellen = "\n".join(f"[@{s}] {literatur_eintrag(daten['quellen'][s])}"
                                + (f" | Inhalt: {daten['quellen'][s].get('inhalt', '')[:300]}"
                                   if daten["quellen"][s].get("inhalt") else "") for s in liste)
            neu = _belege_setzen(inhalt, quellen)
            if _VERWEIS.sub("", neu).split() != _VERWEIS.sub("", inhalt).split():
                continue   # Sicherheitsnetz: der Text selbst darf sich nie aendern
            unbekannt = {m.group(1) for m in _VERWEIS.finditer(neu)} - set(daten["quellen"])
            for s in unbekannt:
                neu = re.sub(r"\s*\[@" + re.escape(s) + r"[^\]]*\]", "", neu)
            dazu = len(_VERWEIS.findall(neu)) - len(_VERWEIS.findall(inhalt))
            try:
                from backend.system.logging_setup import get_logger

                get_logger(__name__).info("Belege %s / %s: %d Kandidaten, %d Verweise gesetzt.",
                                          k["titel"], titel or "-", len(liste), max(0, dazu))
            except Exception:  # noqa: BLE001
                pass
            if dazu > 0:
                teile[n] = (titel, neu)
                geaenderte_bereiche.append((i, titel or None))
                gesetzt += dazu
                abschnitte += 1
                geaendert = True
                letzter = titel or k["titel"]
        if geaendert:
            k["text"] = _zusammensetzen(teile)
    if not gesetzt:
        return ("Keine passende Stelle fuer Verweise gefunden (oder die Kapitel sind noch leer) - am Buch "
                "wurde nichts geaendert.")
    stand = speichern(daten, fokus="Quellen- und Literaturverzeichnis", bereiche=geaenderte_bereiche)
    return (f"{gesetzt} Quellenverweise in {abschnitte} Abschnitten gesetzt (zuletzt «{letzter}»). Das Quellen- und "
            f"Literaturverzeichnis steht als Kapitel {len(daten['kapitel']) + 1} am Ende und im "
            "Inhaltsverzeichnis." + dokument_hinweis(stand))


# --- Titelbild (23.11.2026) ----------------------------------------------------

def titelbild_erzeugen(daten: dict[str, Any], beschreibung: str = "") -> str:
    """Erzeugt ein Titelbild (Hochformat) und setzt es als erste Seite ins Buch."""

    import base64
    import os
    import urllib.request

    ordner = _pfad(daten["kurzname"]).parent
    ordner.mkdir(parents=True, exist_ok=True)
    motiv = " ".join(str(beschreibung or "").split())
    prompt = (
        f"Cover artwork for a German non-fiction book titled \"{daten['titel']}\""
        + (f" with the subtitle \"{daten['untertitel']}\"" if daten.get("untertitel") else "")
        + ". " + (f"Motif requested by the author (German): {motiv}. " if motiv else
                  "Find a strong, symbolic motif that captures the book's theme. ")
        + "Portrait format, painterly and high quality, calm composition with free space in the upper third. "
          "No text, no letters, no words, no logos, no watermarks."
    )
    ziel = ordner / "titelbild.png"
    schluessel = os.environ.get("OPENAI_API_KEY", "").strip()
    fehler_text = ""
    if schluessel:
        try:
            nutzlast = {"model": "gpt-image-1", "prompt": prompt, "size": "1024x1536", "quality": "high", "n": 1}
            anfrage = urllib.request.Request("https://api.openai.com/v1/images/generations",
                                             data=json.dumps(nutzlast).encode("utf-8"),
                                             headers={"Authorization": f"Bearer {schluessel}",
                                                      "Content-Type": "application/json"})
            with urllib.request.urlopen(anfrage, timeout=240) as antwort:  # noqa: S310
                daten_bild = json.loads(antwort.read().decode("utf-8"))["data"][0]
            if daten_bild.get("b64_json"):
                ziel.write_bytes(base64.b64decode(daten_bild["b64_json"]))
            elif daten_bild.get("url"):
                with urllib.request.urlopen(daten_bild["url"], timeout=120) as bild:  # noqa: S310
                    ziel.write_bytes(bild.read())
        except Exception as fehler:  # noqa: BLE001
            fehler_text = str(fehler)[:160]
    if not ziel.exists() or fehler_text:
        try:   # Rueckfall: der kostenfreie Bilddienst des Orb
            from backend.grafik import bildquellen

            ersatz = bildquellen.bild_erzeugen(prompt, ordner / "titelbild.jpg", breite=1024, hoehe=1536, stil="")
            if ersatz:
                ziel = Path(ersatz)
                fehler_text = ""
        except Exception as fehler:  # noqa: BLE001
            fehler_text = fehler_text or str(fehler)[:160]
    if fehler_text or not ziel.exists():
        raise BuchFehler(f"Das Titelbild liess sich nicht erzeugen ({fehler_text or 'kein Bild erhalten'}).")
    daten["titelbild"] = str(ziel)
    stand = speichern(daten, fokus=daten["titel"])
    return (f"Titelbild erzeugt und als erste Seite ins Buch gesetzt ({ziel.name})." + dokument_hinweis(stand)
            + " Gefaellt es nicht, sag kurz, was anders sein soll - dann ein neues.")


# --- Offenes Dokument: direkt bearbeiten und Marcs Korrekturen uebernehmen ----
# (23.11.2026, abends) Bisher wurde das Dokument bei jeder Aenderung komplett
# aus buch.json neu erzeugt und ins offene Fenster geladen. Das brachte
# OpenOffice zum Absturz, und Marcs eigene Korrekturen im Dokument gingen
# verloren ("ich korrigiere es und sie macht es wieder falsch"). Jetzt:
#   1. vor jeder Aenderung werden Marcs Korrekturen aus dem Dokument in die
#      Buchdaten uebernommen,
#   2. geaendert wird im offenen Dokument NUR der verlangte Abschnitt (plus
#      das Quellenverzeichnis), alles andere bleibt unberuehrt.

_ODF = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
}


def _q(prefix: str, name: str) -> str:
    return "{" + _ODF[prefix] + "}" + name


def _render_inhalt(daten: dict[str, Any]) -> tuple[str, "_Schreiber"]:
    s = _Schreiber(daten)
    koerper = s.inhalt()
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {_NS}>'
            f"{_AUTO}<office:body><office:text>{koerper}</office:text></office:body></office:document-content>"), s


def odt_bloecke(inhalt_xml: str) -> list[dict[str, Any]]:
    """Ueberschriften und Absaetze des Dokuments in Reihenfolge (ohne Titelseite und Verzeichnis)."""

    import xml.etree.ElementTree as ET

    wurzel = ET.fromstring(inhalt_xml.encode("utf-8") if isinstance(inhalt_xml, str) else inhalt_xml)
    eltern: dict[str, str] = {}
    kursiv_stile: set[str] = {"Kursiv"}
    fett_stile: set[str] = {"Fett"}
    for st in wurzel.iter(_q("style", "style")):
        name = st.get(_q("style", "name")) or ""
        if st.get(_q("style", "parent-style-name")):
            eltern[name] = st.get(_q("style", "parent-style-name")) or ""
        for tp in st.iter(_q("style", "text-properties")):
            if tp.get(_q("fo", "font-style")) == "italic":
                kursiv_stile.add(name)
            if tp.get(_q("fo", "font-weight")) in ("bold", "700"):
                fett_stile.add(name)

    def stil(name: str) -> str:
        for _ in range(5):
            if name in eltern and re.fullmatch(r"P\d+", name or ""):
                name = eltern[name]
            else:
                break
        return name or "Standard"

    def text_von(el) -> str:
        teile: list[str] = []

        def lauf(knoten, umschluss: str = "") -> None:
            if knoten.text:
                teile.append(knoten.text)
            for kind in knoten:
                tag = kind.tag
                if tag == _q("text", "s"):
                    teile.append(" " * int(kind.get(_q("text", "c")) or 1))
                elif tag in (_q("text", "tab"), _q("text", "line-break")):
                    teile.append(" ")
                elif tag == _q("text", "span"):
                    name = kind.get(_q("text", "style-name")) or ""
                    zeichen = "**" if name in fett_stile else "*" if name in kursiv_stile else ""
                    innen: list[str] = []
                    alt = len(teile)
                    lauf(kind)
                    innen = teile[alt:]
                    del teile[alt:]
                    inhalt = "".join(innen)
                    teile.append(f"{zeichen}{inhalt}{zeichen}" if zeichen and inhalt.strip() else inhalt)
                elif tag == _q("draw", "frame"):
                    name = kind.get(_q("draw", "name")) or ""
                    m = re.fullmatch(r"Abbildung(\d+)", name)
                    if m:
                        teile.append(f"[BILD: {m.group(1)}]")
                elif tag in (_q("text", "a"), _q("text", "bookmark-ref"), _q("text", "reference-ref")):
                    lauf(kind)
                if kind.tail:
                    teile.append(kind.tail)

        lauf(el)
        return " ".join("".join(teile).split())

    bloecke: list[dict[str, Any]] = []
    koerper = wurzel.find(f".//{_q('office', 'text')}")
    if koerper is None:
        return bloecke
    gestartet = False

    def gehe(knoten, liste: bool = False) -> None:
        nonlocal gestartet
        for kind in knoten:
            tag = kind.tag
            if tag == _q("text", "table-of-content"):
                continue
            if tag == _q("text", "h"):
                gestartet = True
                bloecke.append({"art": "h", "ebene": int(kind.get(_q("text", "outline-level")) or 1),
                                "text": text_von(kind)})
            elif tag == _q("text", "p"):
                if not gestartet:
                    continue
                s = stil(kind.get(_q("text", "style-name")) or "")
                bloecke.append({"art": "p", "stil": "Listenabsatz" if liste else s, "text": text_von(kind)})
            elif tag in (_q("text", "list"), _q("text", "list-item")):
                gehe(kind, liste=True)
            elif tag == _q("text", "section"):
                gehe(kind, liste)

    gehe(koerper)
    return bloecke


def _abschnitt_aus(bloecke: list[dict[str, Any]], ueberschrift: str, *, nur_text: bool = False) -> list[dict[str, Any]] | None:
    ziel = " ".join(ueberschrift.split()).lower()
    for i, b in enumerate(bloecke):
        if b["art"] == "h" and " ".join(b["text"].split()).lower() == ziel:
            aus = []
            for c in bloecke[i + 1:]:
                if c["art"] == "h" and (nur_text or c["ebene"] <= b["ebene"]):
                    break
                aus.append(c)
            return aus
    return None


def _als_op_absaetze(bloecke: list[dict[str, Any]]) -> list[dict[str, str]]:
    aus = []
    for b in bloecke:
        if b["art"] == "h":
            aus.append({"stil": f"Heading {b['ebene']}", "text": b["text"]})
        else:
            stilname = b["stil"].replace("_20_", " ")
            aus.append({"stil": stilname, "text": b["text"]})
    return aus


def _ueberschriften(daten: dict[str, Any], i: int, unterkapitel: str | None) -> str:
    k = daten["kapitel"][i]
    if not unterkapitel:
        return f"{i + 1} {k['titel']}"
    benannt = [t for t, _ in _abschnitte(k["text"]) if t]
    return f"{i + 1}.{benannt.index(unterkapitel) + 1} {unterkapitel}" if unterkapitel in benannt else f"{i + 1} {k['titel']}"


def _zurueck_zu_markup(absaetze: list[dict[str, Any]], zuordnung: list[str]) -> str:
    """Dokumentabsaetze -> Buch-Markup; [n] wird wieder zu [@schluessel]."""

    def verweis(m: "re.Match[str]") -> str:
        teile = [x.strip() for x in m.group(1).split(",")]
        zahlen, zusatz = [], []
        for x in teile:
            if re.fullmatch(r"\d{1,3}", x) and not zusatz:
                zahlen.append(int(x))
            else:
                zusatz.append(x)
        if not zahlen or any(z < 1 or z > len(zuordnung) for z in zahlen):
            return m.group(0)
        stuecke = [f"[@{zuordnung[z - 1]}]" for z in zahlen]
        if zusatz:
            stuecke[-1] = stuecke[-1][:-1] + ", " + ", ".join(zusatz) + "]"
        return "".join(stuecke) if len(stuecke) == 1 else "[" + "; ".join(s[1:-1] for s in stuecke) + "]"

    zeilen = []
    for a in absaetze:
        if a["art"] != "p" or a["stil"] == "Bildunterschrift" or not a["text"].strip():
            continue
        text = re.sub(r"\[(\d{1,3}(?:\s*,\s*[^\]]{1,40})?)\]", verweis, a["text"])
        if a["stil"] == "Zitat":
            text = "> " + text
        elif a["stil"] == "Listenabsatz":
            text = "- " + text
        zeilen.append(text)
    return "\n\n".join(zeilen)


def _bloecke_leer(blöcke) -> bool:
    """True, wenn ein ODT-Abschnitt leer oder nur ein Platzhalter ist."""

    if not blöcke:
        return True
    texte = [str(b.get("text") or "") for b in blöcke if b.get("art") == "p"]
    if not any(" ".join(t.split()) for t in texte):
        return True
    return all(_abschnitt_leer("", t) for t in texte if " ".join(t.split()))


def aus_dokument_uebernehmen(daten: dict[str, Any], dokument_xml: str) -> int:
    """Uebernimmt Marcs Korrekturen aus dem Dokument. Rueckgabe: Zahl geaenderter Abschnitte."""

    try:
        doc = odt_bloecke(dokument_xml)
        ref_xml, schreiber = _render_inhalt(daten)
        ref = odt_bloecke(ref_xml)
    except Exception:  # noqa: BLE001 - lieber nichts uebernehmen als falsch
        return 0
    geaendert = 0
    for i, k in enumerate(daten["kapitel"]):
        zuordnung = schreiber.je_kapitel.get(i + 1, [])
        teile = _abschnitte(k["text"])
        neu_teile = []
        anders = False
        for titel, inhalt in teile:
            kopf = f"{i + 1}.{[t for t, _ in teile if t].index(titel) + 1} {titel}" if titel else f"{i + 1} {k['titel']}"
            im_dok = _abschnitt_aus(doc, kopf, nur_text=True)
            im_ref = _abschnitt_aus(ref, kopf, nur_text=True)
            if im_dok is None or im_ref is None:
                neu_teile.append((titel, inhalt))
                continue
            if _bloecke_leer(im_dok):
                # Ein leeres bzw. Platzhalter-Dokument darf einen gefuellten
                # Buchabschnitt nicht leeren oder ersetzen. Eigene Loeschungen
                # laufen ueber die explizite Buchaktion.
                continue
            vergleich = lambda bl: [(b.get("stil"), b["text"]) for b in bl if b["art"] == "p" and b["text"].strip()]
            if vergleich(im_dok) != vergleich(im_ref):
                neu_teile.append((titel, _zurueck_zu_markup(im_dok, zuordnung)))
                anders = True
            else:
                neu_teile.append((titel, inhalt))
        if anders:
            k["text"] = _zusammensetzen(neu_teile)
            geaendert += 1
    return geaendert


def _live_einspielen(daten: dict[str, Any], ziel: Path, neu: Path, *, fokus: str = "", tippen: bool = False,
                     bereiche: list[tuple[int, str | None]] | None = None) -> str:
    """Bringt eine Aenderung ins OFFENE Dokument: nur die betroffenen Abschnitte, ohne Neuladen.
    Bei Umbauten (neue Kapitel, Reihenfolge, Titel) wird gespeichert, geschlossen und neu geoeffnet."""

    from backend.integrations import office_live

    if bereiche:
        with zipfile.ZipFile(neu) as z:
            bloecke = odt_bloecke(z.read("content.xml").decode("utf-8"))
        ops = []
        for i, unter in bereiche:
            kopf = _ueberschriften(daten, i, unter)
            inhalt = _abschnitt_aus(bloecke, kopf)
            if inhalt is None:
                ops = []
                break
            ops.append({"ueberschrift": kopf, "absaetze": _als_op_absaetze(inhalt), "tippen": tippen})
        verz = f"{len(daten['kapitel']) + 1} Quellen- und Literaturverzeichnis"
        verz_inhalt = _abschnitt_aus(bloecke, verz)
        if any("[BILD:" in a["text"] for op in ops for a in op["absaetze"]):
            ops = []   # Abbildungen lassen sich so nicht einsetzen - dann neu laden
        if ops and verz_inhalt is not None:
            ops.append({"ueberschrift": verz, "absaetze": _als_op_absaetze(verz_inhalt), "tippen": False})
        if ops:
            stand = office_live.bearbeiten(ziel, ops)
            if stand == "OK":
                return "OK"
            if not stand.startswith("FEHLT"):
                return stand   # keine Verbindung o. ae. - nicht noch neu laden
    return office_live.neu_laden(ziel, neu, fokus=fokus or daten.get("titel", ""))


def dokument_pfad(daten: dict[str, Any]) -> Path:
    return ausgabe_ordner() / (re.sub(r'[<>:"/\\|?*]', "", daten["titel"][:60]).strip() + ".odt")


def korrekturen_uebernehmen(daten: dict[str, Any]) -> int:
    """Vor jeder Aenderung: was Marc im Dokument korrigiert hat, gilt."""

    ziel = dokument_pfad(daten)
    if not ziel.exists():
        return 0
    offen = _ist_offen(ziel)
    if offen:
        try:
            from backend.integrations.office_live import speichern as office_speichern

            office_speichern(ziel)   # ungespeicherte Korrekturen sichern
        except Exception:  # noqa: BLE001
            pass
    try:
        geaendert_buch = _dt.datetime.fromisoformat(daten.get("geaendert", "1970-01-01T00:00:00")).timestamp()
    except ValueError:
        geaendert_buch = 0
    if not offen and ziel.stat().st_mtime <= geaendert_buch + 3:
        return 0
    try:
        with zipfile.ZipFile(ziel) as z:
            xml = z.read("content.xml").decode("utf-8")
    except Exception:  # noqa: BLE001
        return 0
    anzahl = aus_dokument_uebernehmen(daten, xml)
    if anzahl:
        with _SPERRE:   # nur die Daten sichern - das Dokument hat die Korrekturen ja schon
            daten["geaendert"] = _dt.datetime.now().isoformat(timespec="seconds")
            _pfad(daten["kurzname"]).write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            from backend.system.logging_setup import get_logger

            get_logger(__name__).info("%d Abschnitt(e) mit Marcs Korrekturen aus dem Dokument uebernommen.", anzahl)
        except Exception:  # noqa: BLE001
            pass
    return anzahl
