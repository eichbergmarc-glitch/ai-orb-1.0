"""Hoerbuch aus einem Buchprojekt (27.11.2026).

Marc: "Mach mir aus dem ganzen Buch ein Hoerbuch, in dem ich durch die
Kapitel zappen kann." Ergebnis: ein Ordner "Hoerbuch - <Titel>" mit einer
MP3 je Unterkapitel ("02.3 Robotik.mp3"), sortiert, plus Wiedergabeliste
(.m3u). Jeder Player springt so von Abschnitt zu Abschnitt.

Gesprochen wird kostenlos mit der lokalen Stimme des Orb (weiblich oder
maennlich, wie gewaehlt). Laeuft im Hintergrund; der Stand steht in "fortschritt.txt".
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

_LAEUFT: dict[str, dict[str, Any]] = {}
_SPERRE = threading.Lock()
_MAX_ZEICHEN = 3400   # die Sprach-API nimmt hoechstens 4096 Zeichen je Anfrage

REGIE = ("Sprache: Deutsch (Schweizer Hochdeutsch, ruhig und deutlich). Stimmlage eher tief, warm und resonant. Du liest ein Sachbuch als Hoerbuch vor: "
         "lebendig, zugewandt und gut verstaendlich, wie ein erfahrener Sprecher - nicht wie eine Nachrichtensendung. "
         "Ueberschriften etwas langsamer mit kurzer Pause danach. Natuerliche Pausen an Satz- und Absatzgrenzen, "
         "Betonung auf die tragenden Woerter, keine Effekte, kein Schauspiel.")


#: "2.3 Robotik ........ 12" / "Einleitung   4" - Zeilen eines Inhaltsverzeichnisses
_VERZEICHNISZEILE = re.compile(r"^.{2,120}?(?:\.{3,}|…{2,}|\s{3,}|\t+)\s*\d{1,4}$")
#: Abschnitte, die im Hoerbuch nichts verloren haben
_NICHT_VORLESEN = re.compile(
    r"^(?:\d{1,2}\.?\s+)?(?:inhaltsverzeichnis|inhalt|table of contents|contents|literaturverzeichnis|literatur|"
    r"quellen\w*|quellen- und literaturverzeichnis|bibliographie|bibliografie|literaturangaben|anmerkungen|"
    r"fussnoten|fußnoten|endnoten|register|stichwortverzeichnis|abbildungsverzeichnis|tabellenverzeichnis|"
    r"abkürzungsverzeichnis|abkuerzungsverzeichnis|references|bibliography)\s*$", re.I)


def _vorlesetext(text: str) -> str:
    from backend.knowledge.buchprojekt import _VERWEIS, ohne_sprechmarkup

    t = _VERWEIS.sub("", ohne_sprechmarkup(text))
    t = re.sub(r"\[BILD:\s*\d+\]", "", t)
    t = re.sub(r"\*\*(.+?)\*\*|\*(.+?)\*", lambda m: m.group(1) or m.group(2), t)
    t = re.sub(r"^\s*>\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*-\s+", "", t, flags=re.M)
    # 27.11.2026: Quellenverweise und Verzeichniszeilen nicht vorlesen - das Hoeren wird fluessiger.
    t = re.sub(r"\s*\[\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*(?:\s*,\s*(?:S\.|p\.|Kap\.)[^\]]{0,20})?\]", "", t)
    t = re.sub(r"\s*\((?:vgl\.\s*)?[A-ZÄÖÜ][\w\-ÄÖÜäöüß]+(?:\s+(?:et al\.|u\. a\.|und|&)\s*[A-ZÄÖÜ]?[\w\-äöüß]*)?,?\s+"
               r"(?:\d{4}[a-z]?|o\. ?J\.)(?:\s*[,:]\s*(?:S\.\s*)?\d+(?:\s*[–-]\s*\d+)?\s*f*\.?)?"
               r"(?:\s*;\s*[^()]{2,60}?\d{4}[a-z]?)*\)", "", t)
    t = re.sub(r"(?<=[a-zäöüß.,;:!?])[¹²³⁴⁵⁶⁷⁸⁹⁰]+", "", t)          # hochgestellte Fussnotenzahlen
    t = re.sub(r"\s*(?:unter|siehe|vgl\.)?\s*(?:https?://\S+?|\bdoi:\s*\S+?|\b10\.\d{4,}/\S+?)(?=[.,;:!?)]?(?:\s|$))", "", t)
    t = "\n".join(z for z in t.split("\n") if not _VERZEICHNISZEILE.match(z.strip()))
    t = re.sub(r"[ \t]+([.,;:!?])", r"\1", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _stuecke(text: str) -> list[str]:
    """Teilt an Absatz-, notfalls an Satzgrenzen in API-taugliche Stuecke."""

    stuecke, aktuell = [], ""
    for absatz in re.split(r"\n\s*\n", text):
        teile = [absatz] if len(absatz) <= _MAX_ZEICHEN else re.split(r"(?<=[.!?])\s+", absatz)
        for teil in teile:
            if len(aktuell) + len(teil) + 2 > _MAX_ZEICHEN and aktuell:
                stuecke.append(aktuell)
                aktuell = ""
            aktuell = (aktuell + "\n\n" + teil).strip() if aktuell else teil
    if aktuell:
        stuecke.append(aktuell)
    return stuecke


def _stimme() -> str:
    try:
        from backend.utils.paths import get_data_dir

        datei = get_data_dir() / "voice" / "stimme_wahl.json"
        if datei.exists() and json.loads(datei.read_text(encoding="utf-8")).get("art") == "maennlich":
            return "cedar"
    except Exception:  # noqa: BLE001
        pass
    return "marin"


# --- Kostenlos (27.11.2026): lokale Stimme statt OpenAI ---------------------
_ENGINE: Any = None
_ENGINE_SPERRE = threading.Lock()


def _lokale_engine() -> Any:
    global _ENGINE
    with _ENGINE_SPERRE:
        if _ENGINE is None:
            import tempfile

            from backend.config.config_loader import get_config
            from backend.tts.supertonic_engine import SupertonicEngine

            optionen = dict(get_config().get("voice.output.supertonic", {}) or {})
            optionen["steps"] = max(int(optionen.get("steps", 5)), 8)   # Hoerbuch: lieber etwas sauberer
            _ENGINE = SupertonicEngine(output_directory=Path(tempfile.gettempdir()) / "synapse-hoerbuch",
                                       options=optionen)
            if not _ENGINE.is_available():
                fehler = _ENGINE.installation_hint()
                _ENGINE = None
                raise RuntimeError("Die lokale Stimme ist nicht eingerichtet: " + fehler)
        return _ENGINE


def sprechen_lokal(text: str, ziel: Path) -> Path:
    """Spricht einen Text mit der lokalen (tiefen) Stimme als WAV - kostenlos, auch offline."""

    from backend.tts.base_engine import SpeechRequest

    engine = _lokale_engine()
    teile: list[Path] = []
    absaetze = [a.strip() for a in re.split(r"\n\s*\n", text) if a.strip()]
    stuecke: list[str] = []
    for a in absaetze:   # in handliche Stuecke (je ca. 500 Zeichen, an Satzgrenzen)
        aktuell = ""
        for satz in re.split(r"(?<=[.!?])\s+", a):
            if len(aktuell) + len(satz) > 500 and aktuell:
                stuecke.append(aktuell)
                aktuell = ""
            aktuell = (aktuell + " " + satz).strip()
        if aktuell:
            stuecke.append(aktuell)
    for i, stueck in enumerate(stuecke):
        teil = ziel.with_name(f"{ziel.stem}-{i:04d}.wav")
        ergebnis = engine.synthesize_blocking(SpeechRequest(text=stueck), teil)
        if ergebnis.error:
            raise RuntimeError(ergebnis.error)
        teile.append(teil)
    if not teile:
        raise RuntimeError("Kein Text zum Sprechen.")
    from backend.knowledge.video import _ff

    liste = ziel.with_suffix(".liste.txt")
    # Zwischen Absaetzen eine kleine Atempause
    liste.write_text("".join(f"file '{t.as_posix()}'\n" for t in teile), encoding="utf-8")
    _ff("-f", "concat", "-safe", "0", "-i", str(liste), "-ar", "44100", "-ac", "1", str(ziel))
    for t in teile:
        t.unlink(missing_ok=True)
    liste.unlink(missing_ok=True)
    return ziel


def _sprechen(text: str, stimme: str) -> bytes:
    schluessel = os.environ.get("OPENAI_API_KEY", "").strip()
    if not schluessel:
        raise RuntimeError("Fuer das Hoerbuch fehlt der OpenAI-Zugang (OPENAI_API_KEY).")
    nutzlast = {"model": "gpt-4o-mini-tts", "voice": stimme, "input": text, "instructions": REGIE,
                "response_format": "mp3"}
    letzter: Exception | None = None
    for versuch in range(4):
        try:
            anfrage = urllib.request.Request("https://api.openai.com/v1/audio/speech",
                                             data=json.dumps(nutzlast).encode("utf-8"),
                                             headers={"Authorization": f"Bearer {schluessel}",
                                                      "Content-Type": "application/json"})
            with urllib.request.urlopen(anfrage, timeout=180) as antwort:  # noqa: S310
                return antwort.read()
        except Exception as fehler:  # noqa: BLE001 - Netz wackelt: kurz warten, nochmal
            letzter = fehler
            time.sleep(3 * (versuch + 1))
    raise RuntimeError(f"Sprachdienst nicht erreichbar: {letzter}")


def _dateiname(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "", text).strip()[:80]


def abschnitte_des_buchs(daten: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(Dateiname, Ansage, Text) je Hoerbuch-Spur."""

    from backend.knowledge.buchprojekt import _abschnitte

    spuren = []
    kopf = f"{daten['titel']}." + (f" {daten['untertitel']}." if daten.get("untertitel") else "")
    kopf += f" Von {daten.get('autor', '')}." if daten.get("autor") else ""
    spuren.append(("00 " + _dateiname(daten["titel"]), kopf, ""))
    for n, k in enumerate(daten["kapitel"], 1):
        if _NICHT_VORLESEN.match(k["titel"].strip()):
            continue
        teile = _abschnitte(k["text"])
        benannt = [t for t, _ in teile if t]
        vorspann = "".join(inh for t, inh in teile if not t)
        if not benannt:
            if k["text"].strip():
                spuren.append((f"{n:02d} {_dateiname(k['titel'])}", f"Kapitel {n}. {k['titel']}.", k["text"]))
            continue
        for m, (titel, inhalt) in enumerate([(t, i) for t, i in teile if t], 1):
            if not inhalt.strip():
                continue
            ansage = (f"Kapitel {n}. {k['titel']}. " if m == 1 else "") + f"{n}.{m}. {titel}."
            text = (vorspann + "\n\n" + inhalt) if m == 1 and vorspann.strip() else inhalt
            spuren.append((f"{n:02d}.{m:02d} {_dateiname(titel)}", ansage, text))
    return spuren


def erstellen(daten: dict[str, Any], ordner: Path, *, nur_kapitel: int | None = None,
              spuren: list[tuple[str, str, str]] | None = None) -> dict[str, Any]:
    """Erzeugt die MP3-Dateien (blockierend). Rueckgabe: Bericht."""

    ordner.mkdir(parents=True, exist_ok=True)
    stand = ordner / "fortschritt.txt"
    stimme = _stimme()
    spuren = spuren if spuren is not None else abschnitte_des_buchs(daten)
    if nur_kapitel:
        spuren = [s for s in spuren if s[0].startswith(f"{nur_kapitel:02d}")]
    fertig, fehler = 0, []

    def eine(spur: tuple[str, str, str]) -> str:
        name, ansage, text = spur
        ziel = ordner / f"{name}.mp3"
        voll = ((ansage + "\n\n" + _vorlesetext(text)).strip() if text else ansage).strip()
        if not voll:
            return ziel.name
        # kostenlos: lokale Stimme -> WAV -> MP3
        from backend.knowledge.video import _ff

        wav = ordner / f".{name}.wav"
        sprechen_lokal(voll, wav)
        _ff("-i", str(wav), "-c:a", "libmp3lame", "-q:a", "3", str(ziel))
        wav.unlink(missing_ok=True)
        return ziel.name

    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        auftraege = {pool.submit(eine, s): s for s in spuren}
        for auftrag in concurrent.futures.as_completed(auftraege):
            try:
                auftrag.result()
                fertig += 1
            except Exception as e:  # noqa: BLE001
                fehler.append(f"{auftraege[auftrag][0]}: {e}")
            stand.write_text(f"{fertig} von {len(spuren)} Abschnitten fertig"
                             + (f", {len(fehler)} fehlgeschlagen" if fehler else "") + ".", encoding="utf-8")
    dateien = sorted(p.name for p in ordner.glob("*.mp3"))
    (ordner / f"{_dateiname(daten['titel'])}.m3u").write_text("#EXTM3U\n" + "\n".join(dateien) + "\n",
                                                              encoding="utf-8")
    return {"fertig": fertig, "gesamt": len(spuren), "fehler": fehler, "ordner": str(ordner)}


def im_hintergrund(daten: dict[str, Any], ordner: Path, *, nur_kapitel: int | None = None,
                   danach=None, spuren: list[tuple[str, str, str]] | None = None) -> str:
    schluessel = str(ordner)
    with _SPERRE:
        if schluessel in _LAEUFT and _LAEUFT[schluessel].get("laeuft"):
            stand = ordner / "fortschritt.txt"
            return "LAEUFT " + (stand.read_text(encoding="utf-8") if stand.exists() else "")
        _LAEUFT[schluessel] = {"laeuft": True}

    def lauf() -> None:
        try:
            bericht = erstellen(daten, ordner, nur_kapitel=nur_kapitel, spuren=spuren)
            _LAEUFT[schluessel].update(bericht)
            if danach:
                danach(bericht)
        except Exception as e:  # noqa: BLE001
            (ordner / "fortschritt.txt").write_text(f"Abgebrochen: {e}", encoding="utf-8")
        finally:
            _LAEUFT[schluessel]["laeuft"] = False

    threading.Thread(target=lauf, name="hoerbuch", daemon=True).start()
    return "GESTARTET"


# --- Hoerbuch aus einer beliebigen Textdatei (27.11.2026) ----------------------

_KAPITELZEILE = re.compile(
    r"^(?:#{1,2}\s+.+|(?:kapitel|teil|buch|abschnitt|prolog|epilog|vorwort|nachwort|einleitung|schluss\w*|"
    r"fazit|anhang|inhaltsverzeichnis|inhalt|literaturverzeichnis|literatur|quellen\w*|bibliographie|bibliografie|"
    r"anmerkungen|fussnoten|fußnoten|endnoten|register)\b[^\n]{0,90}|\d{1,2}(?:\.\d{1,2})?\.?\s+[A-ZÄÖÜ][^\n]{1,90}|[IVXLC]{1,6}\.\s+[A-ZÄÖÜ][^\n]{1,90})$",
    re.I)


def _ueberschriften_aus_office(pfad: Path) -> list[tuple[str, str]] | None:
    """Kapitel aus den Ueberschrift-Formatvorlagen von .odt/.docx."""

    import html
    import zipfile

    try:
        with zipfile.ZipFile(pfad) as z:
            xml = z.read("content.xml" if pfad.suffix.lower() == ".odt" else "word/document.xml").decode("utf-8")
    except Exception:  # noqa: BLE001
        return None
    bloecke: list[tuple[int, str]] = []   # (Ebene oder 0, Text)
    if pfad.suffix.lower() == ".odt":
        xml = re.sub(r"<text:table-of-content.*?</text:table-of-content>", "", xml, flags=re.S)
        for m in re.finditer(r"<text:(h|p)\b([^>]*)>(.*?)</text:\1>", xml, re.S):
            text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<text:(s|tab|line-break)[^>]*/>", " ", m.group(3))))
            ebene = re.search(r'outline-level="(\d)"', m.group(2)) if m.group(1) == "h" else None
            bloecke.append((int(ebene.group(1)) if ebene else 0, " ".join(text.split())))
    else:
        for m in re.finditer(r"<w:p\b.*?</w:p>", xml, re.S):
            stil = re.search(r'<w:pStyle w:val="([^"]+)"', m.group(0))
            text = html.unescape("".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", m.group(0), re.S)))
            if stil and re.match(r"(toc|verzeichnis|inhaltsverz|contents|tableofcontents)", stil.group(1), re.I):
                continue
            e = re.search(r"(?:heading|berschrift)\s*(\d)", stil.group(1), re.I) if stil else None
            bloecke.append((int(e.group(1)) if e else 0, " ".join(text.split())))
    ebenen = sorted({e for e, _ in bloecke if e})
    if not ebenen:
        return None
    # Kapitelebene: oberste Ebene; gibt es davon nur eine (Buchtitel), die naechste
    oben = ebenen[0]
    if sum(1 for e, _ in bloecke if e == oben) < 2 and len(ebenen) > 1:
        oben = ebenen[1]
    kapitel: list[tuple[str, str]] = []
    titel, inhalt = "", []
    for e, text in bloecke:
        if e and e <= oben:
            if titel or "".join(inhalt).strip():
                kapitel.append((titel, "\n\n".join(inhalt)))
            titel, inhalt = text, []
        elif text:
            inhalt.append(text)
    kapitel.append((titel, "\n\n".join(inhalt)))
    return [k for k in kapitel if k[1].strip() or k[0]]


def kapitel_aus_text(text: str) -> list[tuple[str, str]]:
    zeilen = text.replace("\r\n", "\n").split("\n")
    kapitel: list[tuple[str, str]] = []
    titel, inhalt = "", []
    for i, z in enumerate(zeilen):
        s = z.strip()
        davor_leer = i == 0 or not zeilen[i - 1].strip()
        if s and _VERZEICHNISZEILE.match(s):
            continue   # Zeile eines Inhaltsverzeichnisses - weder Kapitel noch Vorlesetext
        if s and len(s) <= 100 and davor_leer and _KAPITELZEILE.match(s) and not s.endswith((",", ";")):
            if titel or "".join(inhalt).strip():
                kapitel.append((titel, "\n".join(inhalt).strip()))
            titel, inhalt = s.lstrip("# ").strip(), []
        else:
            inhalt.append(z)
    kapitel.append((titel, "\n".join(inhalt).strip()))
    kapitel = [k for k in kapitel if k[1].strip()]
    if len(kapitel) <= 1:   # keine Kapitel erkennbar: in Teile von etwa 2500 Woertern
        absaetze = [a for a in re.split(r"\n\s*\n", text) if a.strip()]
        kapitel, teil, woerter = [], [], 0
        for a in absaetze:
            teil.append(a)
            woerter += len(a.split())
            if woerter >= 2500:
                kapitel.append((f"Teil {len(kapitel) + 1}", "\n\n".join(teil)))
                teil, woerter = [], 0
        if teil:
            kapitel.append((f"Teil {len(kapitel) + 1}" if kapitel else "", "\n\n".join(teil)))
    return kapitel


def spuren_aus_datei(pfad: Path) -> tuple[str, list[tuple[str, str, str]]]:
    kapitel = _ueberschriften_aus_office(pfad) if pfad.suffix.lower() in (".odt", ".docx") else None
    if not kapitel:
        from backend.knowledge.anhaenge import lesen

        kapitel = kapitel_aus_text(lesen(pfad, hoechstens=2_000_000))
    titel = pfad.stem
    spuren: list[tuple[str, str, str]] = []
    nr = 0
    for k_titel, inhalt in kapitel:
        if not inhalt.strip() and not k_titel:
            continue
        if _NICHT_VORLESEN.match(" ".join(str(k_titel).split())):
            continue
        zeilen = [z for z in inhalt.split("\n") if z.strip()]
        if zeilen and sum(1 for z in zeilen if _VERZEICHNISZEILE.match(z.strip())) > 0.6 * len(zeilen):
            continue   # ein Kapitel, das fast nur aus Verzeichniszeilen besteht
        nr += 1
        name = f"{nr:02d} {_dateiname(k_titel) or 'Anfang'}"
        spuren.append((name, f"{k_titel}." if k_titel else "", inhalt))
    return titel, spuren
