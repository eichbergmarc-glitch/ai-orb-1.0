"""Marcs Schreibstil - gelernt aus seinen eigenen Texten (23.11.2026).

Synapse liest Marcs bisherige Texte (Word, OpenOffice, PDF, Text), misst
handfeste Merkmale (Satzlaenge, Wortwahl, typische Wendungen, Anfuehrungs-
zeichen, ss/ß ...) und laesst daraus ein kurzes Stilprofil formulieren. Dazu
kommen drei kurze Originalpassagen als Muster. Beim Schreiben von Kapiteln
bekommt das Modell Profil und Muster mit - so schreibt es in Marcs Stil statt
im allgemeinen KI-Ton.

Gespeichert unter ``<daten>/buecher/schreibstil.json``.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

ENDUNGEN = (".docx", ".odt", ".txt", ".md", ".pdf", ".rtf")
_STOPP = set("""der die das und oder aber in im ist sind war waren ein eine einer eines einem einen zu zum zur
den dem des mit von vom auf aus bei für fur an am als auch nicht nur noch so wie es er sie wir ich du ihr man sich
dass daß wenn dann wird werden wurde hat haben hatte kann können muss müssen soll sollen diese dieser dieses
mehr sehr schon auch um über ueber nach vor durch was wer wo wie hier dort da doch ja nein kein keine""".split())


def _datei_ablage() -> Path:
    from backend.utils.paths import get_data_dir

    ordner = get_data_dir() / "buecher"
    ordner.mkdir(parents=True, exist_ok=True)
    return ordner / "schreibstil.json"


# --- Texte lesen (ohne Zusatzpakete) ------------------------------------------

def _xml_text(roh: str) -> str:
    roh = re.sub(r"</(w:p|text:p|text:h)>", "\n\n", roh)
    roh = re.sub(r"<(w:tab|text:tab)\s*/>", " ", roh)
    roh = re.sub(r"<[^>]+>", "", roh)
    import html

    return html.unescape(roh)


def text_lesen(pfad: Path) -> str:
    endung = pfad.suffix.lower()
    if endung in (".txt", ".md"):
        return pfad.read_text(encoding="utf-8", errors="replace")
    if endung == ".docx":
        with zipfile.ZipFile(pfad) as z:
            return _xml_text(z.read("word/document.xml").decode("utf-8", errors="replace"))
    if endung == ".odt":
        with zipfile.ZipFile(pfad) as z:
            return _xml_text(z.read("content.xml").decode("utf-8", errors="replace"))
    if endung == ".rtf":
        roh = pfad.read_text(encoding="latin-1", errors="replace")
        return re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", roh)
    if endung == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore[import-not-found]

            return "\n\n".join((seite.extract_text() or "") for seite in PdfReader(str(pfad)).pages[:80])
        except Exception:  # noqa: BLE001 - ohne pypdf keine PDFs
            return ""
    return ""


def kandidaten_ordner() -> list[Path]:
    home = Path.home()
    return [p for p in (home / "OneDrive" / "Dokumente" / "Marc Eichberg", home / "Documents" / "Marc Eichberg",
                        home / "OneDrive" / "Dokumente" / "Diverse Dokumente") if p.is_dir()]


def dateien_finden(pfad: str = "", *, hoechstens: int = 40) -> list[Path]:
    wurzeln = [Path(pfad.strip().strip('"'))] if str(pfad or "").strip() else kandidaten_ordner()
    gefunden: list[Path] = []
    for wurzel in wurzeln:
        if wurzel.is_file() and wurzel.suffix.lower() in ENDUNGEN:
            gefunden.append(wurzel)
            continue
        if not wurzel.is_dir():
            continue
        for datei in sorted(wurzel.rglob("*"), key=lambda p: -p.stat().st_mtime if p.exists() else 0):
            if (datei.is_file() and datei.suffix.lower() in ENDUNGEN and not datei.name.startswith(("~$", ".~lock"))
                    and "Synapse-Buecher" not in str(datei) and datei.stat().st_size < 30_000_000):
                gefunden.append(datei)
            if len(gefunden) >= hoechstens:
                break
    return gefunden


# --- Messen -------------------------------------------------------------------

def _saetze(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ«„\"])", text) if len(s.split()) >= 3]


def messen(texte: list[str]) -> dict[str, Any]:
    gesamt = "\n\n".join(texte)
    saetze = _saetze(gesamt)
    laengen = [len(s.split()) for s in saetze] or [0]
    woerter = re.findall(r"[A-Za-zÄÖÜäöüßéè\-]+", gesamt)
    klein = [w.lower() for w in woerter]
    inhalt = Counter(w for w in klein if len(w) > 4 and w not in _STOPP)
    zweier: Counter = Counter()
    for satz in saetze:   # Wendungen nur innerhalb eines Satzes
        w = [x.lower() for x in re.findall(r"[A-Za-zÄÖÜäöüßéè\-]+", satz)]
        zweier.update(" ".join(p) for p in zip(w, w[1:]) if p[0] not in _STOPP or p[1] not in _STOPP)
    anfaenge = Counter(" ".join(s.split()[:1]).lower().strip("„«\"") for s in saetze)
    absaetze = [a for a in re.split(r"\n\s*\n", gesamt) if len(a.split()) > 8]
    return {
        "woerter": len(woerter), "saetze": len(saetze),
        "satzlaenge_mittel": round(statistics.mean(laengen), 1),
        "satzlaenge_streuung": round(statistics.pstdev(laengen), 1),
        "anteil_lange_saetze": round(sum(1 for x in laengen if x > 25) / max(1, len(laengen)), 2),
        "anteil_kurze_saetze": round(sum(1 for x in laengen if x < 8) / max(1, len(laengen)), 2),
        "absatzlaenge_woerter": round(statistics.mean([len(a.split()) for a in absaetze]), 0) if absaetze else 0,
        "fragen_pro_100_saetze": round(100 * gesamt.count("?") / max(1, len(saetze)), 1),
        "ich_form": sum(klein.count(w) for w in ("ich", "mir", "mich", "mein", "meine")),
        "wir_form": sum(klein.count(w) for w in ("wir", "uns", "unser", "unsere")),
        "man_form": klein.count("man"),
        "scharfes_s": gesamt.count("ß"), "doppel_s_statt_ß": gesamt.count("ss"),
        "anfuehrung": "Guillemets «»" if gesamt.count("«") > gesamt.count("„") else "deutsche „“",
        "haeufige_woerter": [w for w, _ in inhalt.most_common(25)],
        "typische_wendungen": [w for w, n in zweier.most_common(60) if n >= 3][:20],
        "satzanfaenge": [w for w, _ in anfaenge.most_common(12)],
    }


def muster_passagen(texte: list[str], *, anzahl: int = 3, laenge: int = 700) -> list[str]:
    """Kurze, typische Originalabsaetze (mittellang, ohne Listen/Tabellen)."""

    kandidaten = []
    for text in texte:
        for absatz in re.split(r"\n\s*\n", text):
            a = " ".join(absatz.split())
            if 60 <= len(a.split()) <= 160 and a.count("|") < 2 and not re.match(r"^\d", a):
                kandidaten.append(a)
    if not kandidaten:
        return []
    schritt = max(1, len(kandidaten) // anzahl)
    return [k[:laenge] for k in kandidaten[::schritt][:anzahl]]


def _profil_formulieren(werte: dict[str, Any], proben: list[str]) -> str:
    schluessel = os.environ.get("OPENAI_API_KEY", "").split()[0] if os.environ.get("OPENAI_API_KEY") else ""
    if not schluessel:
        return ""
    import urllib.request

    auftrag = (
        "Beschreibe den Schreibstil dieses Autors als verbindliche Stilanleitung fuer eine KI, die in "
        "seinem Namen Buchkapitel schreibt: Ton, Satzbau und Satzrhythmus, Wortwahl, typische Wendungen, "
        "Argumentationsweise, Umgang mit Fachbegriffen und Quellen, Leseransprache, Zeichensetzung, "
        "Schweizer Schreibweise. Danach 5 konkrete Regeln 'So schreibt er' und 5 'Das vermeidet er'. "
        "Hoechstens 250 Woerter, Deutsch, keine Einleitung.\n\nMESSWERTE:\n"
        + json.dumps(werte, ensure_ascii=False) + "\n\nTEXTPROBEN:\n" + "\n---\n".join(proben[:6]))
    try:
        anfrage = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps({"model": "gpt-4.1-mini", "temperature": 0.2,
                             "messages": [{"role": "user", "content": auftrag}]}).encode("utf-8"),
            headers={"Authorization": f"Bearer {schluessel}", "Content-Type": "application/json"})
        with urllib.request.urlopen(anfrage, timeout=90) as antwort:  # noqa: S310
            return json.loads(antwort.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
    except Exception:  # noqa: BLE001
        return ""


def lernen(pfad: str = "") -> dict[str, Any]:
    dateien = dateien_finden(pfad)
    texte, namen = [], []
    for datei in dateien:
        try:
            text = text_lesen(datei)
        except Exception:  # noqa: BLE001
            continue
        if len(text.split()) >= 150:
            texte.append(text)
            namen.append(datei.name)
    if not texte:
        orte = ", ".join(str(p) for p in kandidaten_ordner()) or "keiner gefunden"
        raise ValueError(f"Keine lesbaren Texte gefunden (gesucht: {pfad or orte}). Nenne mir den Ordner "
                         "oder die Datei mit deinen Texten (Word, OpenOffice, PDF oder Text).")
    werte = messen(texte)
    proben = muster_passagen(texte, anzahl=6)
    profil = {
        "quellen": namen[:40], "messwerte": werte, "muster": proben[:3],
        "beschreibung": _profil_formulieren(werte, proben),
    }
    _datei_ablage().write_text(json.dumps(profil, ensure_ascii=False, indent=1), encoding="utf-8")
    return profil


def laden() -> dict[str, Any] | None:
    datei = _datei_ablage()
    if not datei.exists():
        return None
    try:
        return json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def fuer_schreiben(max_zeichen: int = 2600) -> str:
    """Kompakter Stilblock, der beim Schreiben mitgegeben wird."""

    profil = laden()
    if not profil:
        return ("(Marcs Schreibstil ist noch nicht gelernt - biete an, ihn mit schreibstil_lernen "
                "aus seinen Texten zu lernen. Bis dahin: klar, sachlich, Schweizer Schreibweise mit ss.)")
    w = profil.get("messwerte", {})
    teile = ["MARCS SCHREIBSTIL - verbindlich, schreibe so wie er:"]
    if profil.get("beschreibung"):
        teile.append(profil["beschreibung"])
    teile.append(
        f"Messwerte: Satzlaenge im Mittel {w.get('satzlaenge_mittel')} Woerter (Streuung "
        f"{w.get('satzlaenge_streuung')}), Absaetze um {w.get('absatzlaenge_woerter')} Woerter, "
        f"Anfuehrungszeichen {w.get('anfuehrung')}, "
        + ("ss statt ß" if w.get("scharfes_s", 0) == 0 else "mit ß")
        + (f", typische Wendungen: {', '.join(w.get('typische_wendungen', [])[:10])}" if w.get("typische_wendungen") else ""))
    for i, probe in enumerate(profil.get("muster", [])[:2], 1):
        teile.append(f"Muster {i} (Original Marc): {probe}")
    return "\n".join(teile)[:max_zeichen]
