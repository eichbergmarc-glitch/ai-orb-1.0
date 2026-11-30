"""Laufend Trainingsdaten fuer Synapses eigenes Modell sammeln (23.11.2026).

Jede gute Antwort der Cloud-Modelle (Claude, OpenAI) wird als Lernbeispiel
festgehalten. Beim naechsten Colab-Lauf lernt das lokale Modell daraus - so
bleibt es aktuell und naehert sich Stil und Qualitaet der Cloud an.

Gespeichert wird in data/training/synapse_gespraeche.jsonl und - falls Google
Drive fuer den Desktop eingerichtet ist - zusaetzlich direkt im Drive-Ordner
"Synapse-Modell", wo das Colab-Notebook die Datei findet.
Nicht gesammelt werden: Antworten mit Werkzeugergebnissen (haengen von
Tagesdaten ab), Fehlermeldungen, sehr kurze oder sehr lange Antworten,
Inhalte mit Passwoertern, Schluesseln, Telefonnummern oder IBANs.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

_SPERRE = threading.Lock()
_CLOUD = re.compile(r"(claude|openai|groq|openrouter|nous|grok|gpt)", re.I)
_PRIVAT = re.compile(
    r"(passwort|password|api[_ -]?key|schl(ü|ue)ssel\s*[:=]|token\s*[:=]|\b(?:CH|DE)\d{2}[ \d]{12,}|"
    r"\+?\d[\d \-/]{8,}\d|sk-[A-Za-z0-9]{10,})", re.I)
_SCHLECHT = re.compile(
    r"(ich habe (?:das|es|die|den) .{0,40}(?:gespeichert|erstellt|geöffnet|geoeffnet)|einen moment|"
    r"konnte .{0,30}nicht|fehlgeschlagen|fehler:|traceback|\[@|<emphasis|<breath|<pause)", re.I)
#: Auftraege und Tagesfragen - deren Antworten haengen von Werkzeugen und vom
#: Tag ab und taugen nicht als Lernstoff.
_AUFTRAG = re.compile(
    r"\b(wetter|news|nachrichten|heute|morgen|gestern|uhr|uhrzeit|termin\w*|mail\w*|kalender|zug|bus|"
    r"verbindung|fahrplan|öffne|oeffne|schreib\w*|buch\w*|kapitel\w*|spiel\w*|tidal|sunrise|fernseh\w*|"
    r"erinner\w*|stopp?|lösch\w*|loesch\w*|speicher\w*|anhang|datei\w*|dokument\w*|bild\w*|kamera|licht|"
    r"romy|ruf\w*|sende\w*|schick\w*|kurs|preis\w*|aktie\w*|wo bin|standort)\b", re.I)
_HOECHSTENS = 20000   # Zeilen; danach werden die aeltesten verworfen


def _orte() -> list[Path]:
    from backend.utils.paths import get_data_dir

    orte = [get_data_dir() / "training" / "synapse_gespraeche.jsonl"]
    for drive in (Path("G:/Meine Ablage/Synapse-Modell"), Path("G:/My Drive/Synapse-Modell"),
                  Path.home() / "Google Drive" / "Synapse-Modell"):
        if drive.is_dir():
            orte.append(drive / "synapse_gespraeche.jsonl")
            break
    return orte


def sammeln(frage: str, antwort: Any, *, persona: str = "") -> bool:
    """Haelt ein gutes Frage-Antwort-Paar fest. Rueckgabe: ob es gesammelt wurde."""

    text = str(getattr(antwort, "response", "") or "").strip()
    anbieter = f"{getattr(antwort, 'provider', '') or ''} {getattr(antwort, 'model', '') or ''}"
    frage = " ".join(str(frage or "").split())
    if not getattr(antwort, "used_llm", False) or not _CLOUD.search(anbieter):
        return False
    if _AUFTRAG.search(frage):
        return False
    if not (8 <= len(frage) <= 1200 and 40 <= len(text) <= 1600):
        return False
    if _PRIVAT.search(frage) or _PRIVAT.search(text) or _SCHLECHT.search(text):
        return False
    if frage.startswith("[") or "[Anhang:" in frage:
        return False
    text = text.replace("ß", "ss")
    zeile = json.dumps({"messages": [{"role": "system", "content": persona or "Du bist Synapse."},
                                     {"role": "user", "content": frage},
                                     {"role": "assistant", "content": text}],
                        "quelle": anbieter.strip(), "zeit": time.strftime("%Y-%m-%d %H:%M")},
                       ensure_ascii=False)
    with _SPERRE:
        for datei in _orte():
            try:
                datei.parent.mkdir(parents=True, exist_ok=True)
                with open(datei, "a", encoding="utf-8") as aus:
                    aus.write(zeile + "\n")
                if datei.stat().st_size > 30_000_000:
                    zeilen = datei.read_text(encoding="utf-8").splitlines()[-_HOECHSTENS:]
                    datei.write_text("\n".join(zeilen) + "\n", encoding="utf-8")
            except OSError:
                continue
    return True


def bestand() -> int:
    datei = _orte()[0]
    if not datei.exists():
        return 0
    with open(datei, encoding="utf-8") as ein:
        return sum(1 for _ in ein)
