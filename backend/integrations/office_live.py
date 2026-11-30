"""Live-Bearbeitung in OpenOffice/LibreOffice (23.11.2026).

Marc will sehen, wie Synapse im offenen Dokument Text einfuegt oder anpasst.
Dafuer oeffnet der Orb Dokumente mit einer Steuerverbindung (UNO, Port 2002)
und laesst Aenderungen vom Python des Office-Pakets ausfuehren
(office_live_helfer.py): neue Fassung ins selbe Fenster laden, an die
geaenderte Stelle springen, den neuen Text sichtbar hineinschreiben.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PORT = 2002
_ANNAHME = f"socket,host=127.0.0.1,port={PORT};urp;"


def soffice_finden() -> Path | None:
    kandidaten: list[Path] = []
    for basis in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                  os.environ.get("ProgramW6432"), r"C:\Program Files", r"C:\Program Files (x86)"):
        if basis:
            for ordner in ("LibreOffice", "OpenOffice 4", "OpenOffice.org 4", "OpenOffice.org 3"):
                kandidaten.append(Path(basis) / ordner / "program" / "soffice.exe")
    gefunden = shutil.which("soffice") or shutil.which("soffice.exe")
    if gefunden:
        kandidaten.insert(0, Path(gefunden))
    return next((k for k in kandidaten if k.exists()), None)


def _office_python(soffice: Path) -> Path | None:
    for name in ("python.exe", "python"):
        kandidat = soffice.parent / name
        if kandidat.exists():
            return kandidat
    if sys.platform != "win32":   # Linux: das System-Python hat uno
        return Path(sys.executable)
    return None


def oeffnen(pfad: Path) -> bool:
    """Oeffnet ein Dokument so, dass Synapse es danach live bearbeiten kann."""

    soffice = soffice_finden()
    if soffice is None:
        if sys.platform == "win32":
            os.startfile(str(pfad))  # type: ignore[attr-defined]
            return True
        return False
    flags = {"creationflags": 0x00000008} if sys.platform == "win32" else {}   # DETACHED_PROCESS
    subprocess.Popen([str(soffice), f"-accept={_ANNAHME}", "-nologo", "-norestore", str(pfad)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    return True


def live_aktualisieren(ziel: Path, neu: Path, *, fokus: str = "", tippen: bool = False,
                       sekunden: int = 12) -> str:
    """Bringt die neue Fassung ins offene Fenster. Rueckgabe: 'OK', 'NICHT_OFFEN',
    'KEINE_VERBINDUNG', 'KEIN_OFFICE' oder eine Fehlermeldung."""

    soffice = soffice_finden()
    python = _office_python(soffice) if soffice else None
    if python is None:
        return "KEIN_OFFICE"
    # Eine eigene Kopie im Temp-Ordner: Sie wird kurz ins Fenster geladen, damit
    # die Originaldatei frei wird - im Buchordner soll keine zweite Datei liegen.
    zwischen = Path(tempfile.gettempdir()) / f"synapse-{os.getpid()}-{ziel.stem[:40]}.odt"
    shutil.copyfile(neu, zwischen)
    auftrag = Path(tempfile.gettempdir()) / f"synapse-auftrag-{os.getpid()}.json"
    auftrag.write_text(json.dumps({"port": PORT, "ziel": str(ziel), "neu": str(zwischen), "fokus": fokus,
                                   "tippen": tippen, "sekunden": sekunden}), encoding="utf-8")
    helfer = Path(__file__).with_name("office_live_helfer.py")
    umgebung = dict(os.environ)
    for weg in ("PYTHONHOME", "PYTHONPATH"):   # das Office-Python bringt eigene mit
        umgebung.pop(weg, None)
    flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}   # CREATE_NO_WINDOW
    try:
        lauf = subprocess.run([str(python), str(helfer), str(auftrag)], capture_output=True, text=True,
                              timeout=60 + sekunden, env=umgebung, cwd=str(python.parent), **flags)
        ausgabe = (lauf.stdout or "").strip().splitlines()
        return ausgabe[-1] if ausgabe else ("FEHLER " + (lauf.stderr or "")[-300:])
    except subprocess.TimeoutExpired:
        return "FEHLER Zeitueberschreitung"
    finally:
        auftrag.unlink(missing_ok=True)
        zwischen.unlink(missing_ok=True)


def _senden(auftrag: dict, *, zeitlimit: int = 90) -> str:
    soffice = soffice_finden()
    python = _office_python(soffice) if soffice else None
    if python is None:
        return "KEIN_OFFICE"
    datei = Path(tempfile.gettempdir()) / f"synapse-auftrag-{os.getpid()}-{auftrag.get('art', 'x')}.json"
    datei.write_text(json.dumps({"port": PORT, **auftrag}), encoding="utf-8")
    helfer = Path(__file__).with_name("office_live_helfer.py")
    umgebung = dict(os.environ)
    for weg in ("PYTHONHOME", "PYTHONPATH"):
        umgebung.pop(weg, None)
    flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        lauf = subprocess.run([str(python), str(helfer), str(datei)], capture_output=True, text=True,
                              timeout=zeitlimit, env=umgebung, cwd=str(python.parent), **flags)
        ausgabe = (lauf.stdout or "").strip().splitlines()
        return ausgabe[-1] if ausgabe else ("FEHLER " + (lauf.stderr or "")[-300:])
    except subprocess.TimeoutExpired:
        return "FEHLER Zeitueberschreitung"
    finally:
        datei.unlink(missing_ok=True)


def bearbeiten(ziel: Path, ops: list[dict], *, sekunden: int = 12) -> str:
    """Ersetzt im OFFENEN Dokument nur die genannten Abschnitte und speichert es."""

    return _senden({"art": "bearbeiten", "ziel": str(ziel), "ops": ops, "sekunden": sekunden},
                   zeitlimit=60 + sekunden * max(1, len(ops)))


def speichern(ziel: Path) -> str:
    """Speichert Marcs ungespeicherte Aenderungen im offenen Dokument."""

    return _senden({"art": "speichern", "ziel": str(ziel)}, zeitlimit=30)


def neu_laden(ziel: Path, neu: Path, *, fokus: str = "") -> str:
    zwischen = Path(tempfile.gettempdir()) / f"synapse-{os.getpid()}-{ziel.stem[:40]}.odt"
    shutil.copyfile(neu, zwischen)
    try:
        return _senden({"art": "neu_laden", "ziel": str(ziel), "neu": str(zwischen), "fokus": fokus}, zeitlimit=90)
    finally:
        zwischen.unlink(missing_ok=True)
