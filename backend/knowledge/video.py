"""Erklaervideo aus dem Buch oder einer Textdatei, fertig fuer YouTube (27.11.2026).

Je Abschnitt:
  1. Sprecher: der Text wird vorgelesen (gleiche Bereinigung wie beim Hoerbuch -
     ohne Verweise und Verzeichnisse),
  2. Bilder: ein Sprachmodell entwirft passende Bildmotive zum Inhalt, ein
     Bildmodell malt sie (einheitlicher Stil, keine Schrift, keine echten Personen),
  3. Animation: langsame Kamerafahrten und Zooms ueber die Bilder (Ken-Burns),
     weiche Ueberblendungen, eine Titeltafel je Kapitel.
Am Ende: ein MP4 (1920x1080), Untertitel (.srt) und eine Kapitelliste mit
Zeitmarken fuer die YouTube-Beschreibung (YouTube macht daraus Kapitel).

Kostenlos: lokale Stimme, freier Bilddienst, freies Sprachmodell (Groq/Ollama).
Hochgeladen wird NICHT automatisch - das macht Marc selbst in YouTube Studio.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

BREITE, HOEHE, FPS = 1920, 1080, 25
SEKUNDEN_JE_BILD = 30          # etwa ein neues Bild alle 30 Sekunden Sprechzeit
HOECHSTENS_BILDER = 8          # je Abschnitt
STIL = ("cinematic digital painting, soft volumetric light, rich but calm colour palette, thoughtful and hopeful "
        "atmosphere, highly detailed, 16:9 widescreen composition")
_LAEUFT: dict[str, bool] = {}
_SPERRE = threading.Lock()
_FLAGS = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


class VideoFehler(RuntimeError):
    pass


# --- ffmpeg ------------------------------------------------------------------

def ffmpeg() -> str:
    gefunden = shutil.which("ffmpeg")
    if gefunden:
        return gefunden
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    # Einmalig nachinstallieren (bringt ein fertiges ffmpeg mit, ca. 30 MB)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "imageio-ffmpeg"],
                   check=False, capture_output=True, **_FLAGS)
    try:
        import importlib

        import imageio_ffmpeg  # type: ignore[import-not-found]

        importlib.reload(imageio_ffmpeg)
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as fehler:  # noqa: BLE001
        raise VideoFehler(f"ffmpeg liess sich nicht einrichten ({fehler}).") from fehler


def _ff(*argumente: str) -> None:
    lauf = subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *argumente],
                          capture_output=True, text=True, **_FLAGS)
    if lauf.returncode != 0:
        raise VideoFehler("ffmpeg: " + (lauf.stderr or "")[-400:])


def dauer(datei: Path) -> float:
    lauf = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(datei)], capture_output=True, text=True, **_FLAGS)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", lauf.stderr or "")
    if not m:
        raise VideoFehler(f"Laenge von {datei.name} unbekannt.")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


# --- Bilder ------------------------------------------------------------------

def _motive(titel: str, text: str, anzahl: int) -> list[str]:
    from backend.knowledge.buchprojekt import sprachmodell

    auftrag = (
        f"Du gestaltest Bilder fuer ein Erklaervideo zu einem Sachbuchabschnitt. Entwirf genau {anzahl} "
        "Bildmotive, die dem Ablauf des Textes folgen (erstes Motiv = Anfang des Textes). Jedes Motiv: ein "
        "englischer Bildbeschreibungssatz, konkret und bildhaft (Szene, Gegenstaende, Licht), symbolisch statt "
        "woertlich. KEINE Schrift, Buchstaben, Logos, Diagramme mit Text, keine realen oder bekannten Personen, "
        "keine Gewalt. Antworte als JSON: {\"motive\": [\"...\", ...]}\n\n"
        f"TITEL: {titel}\n\nTEXT:\n{text[:6000]}"
    )
    try:
        roh = sprachmodell([{"role": "user", "content": auftrag}], json_antwort=True, temperatur=0.7,
                           kostenlos=True)
        motive = [str(m).strip() for m in json.loads(roh).get("motive", []) if str(m).strip()]
    except Exception:  # noqa: BLE001
        motive = []
    while len(motive) < anzahl:
        motive.append(f"Symbolic illustration about: {titel}")
    return motive[:anzahl]


def _bild(motiv: str, ziel: Path) -> Path | None:
    """Kostenlos: Bilddienst des Orb (ohne Konto). Mehrere Versuche, er antwortet nicht immer."""

    prompt = f"{motiv}. Style: {STIL}. No text, no letters, no words, no logos, no watermark."
    from backend.grafik import bildquellen

    for versuch in range(4):
        try:
            ersatz = bildquellen.bild_erzeugen(prompt, ziel.with_suffix(".jpg"), breite=1536, hoehe=864, stil="",
                                               zeitlimit=120)
            if ersatz:
                return Path(ersatz)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(8 * (versuch + 1))   # der freie Dienst begrenzt die Anfragen
    return None


def _titeltafel(titel: str, untertitel: str, hintergrund: Path | None, ziel: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    if hintergrund and hintergrund.exists():
        bild = Image.open(hintergrund).convert("RGB")
        bild = bild.resize((BREITE, int(BREITE * bild.height / bild.width)))
        oben = max(0, (bild.height - HOEHE) // 2)
        bild = bild.crop((0, oben, BREITE, oben + HOEHE)) if bild.height >= HOEHE else bild.resize((BREITE, HOEHE))
        bild = bild.filter(ImageFilter.GaussianBlur(14))
        dunkel = Image.new("RGB", (BREITE, HOEHE), (8, 14, 28))
        bild = Image.blend(bild, dunkel, 0.55)
    else:
        bild = Image.new("RGB", (BREITE, HOEHE), (12, 22, 40))
    zeichnen = ImageDraw.Draw(bild)

    def schrift(groesse: int, fett: bool = False):
        for name in (("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf") if fett else
                     ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, groesse)
            except OSError:
                continue
        return ImageFont.load_default()

    def zeilen(text: str, font, breite: int) -> list[str]:
        aus, aktuell = [], ""
        for wort in text.split():
            probe = (aktuell + " " + wort).strip()
            if zeichnen.textlength(probe, font=font) > breite and aktuell:
                aus.append(aktuell)
                aktuell = wort
            else:
                aktuell = probe
        return aus + ([aktuell] if aktuell else [])

    gross, klein = schrift(84, True), schrift(44)
    block = zeilen(titel, gross, BREITE - 300)
    y = HOEHE // 2 - (len(block) * 100) // 2 - (40 if untertitel else 0)
    for z in block:
        w = zeichnen.textlength(z, font=gross)
        zeichnen.text(((BREITE - w) / 2, y), z, font=gross, fill=(245, 245, 245))
        y += 100
    if untertitel:
        y += 20
        for z in zeilen(untertitel, klein, BREITE - 400):
            w = zeichnen.textlength(z, font=klein)
            zeichnen.text(((BREITE - w) / 2, y), z, font=klein, fill=(140, 210, 255))
            y += 56
    bild.save(ziel)
    return ziel


# --- Animation -----------------------------------------------------------------

_BEWEGUNGEN = [
    # (zoom-Ausdruck, x-Ausdruck, y-Ausdruck) - F = Bilder des Clips
    ("1+0.15*on/F", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),                 # langsam hineinzoomen
    ("1.15-0.15*on/F", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"),              # herauszoomen
    ("1.12", "(iw-iw/zoom)*on/F", "ih/2-(ih/zoom/2)"),                       # Fahrt nach rechts
    ("1.12", "(iw-iw/zoom)*(1-on/F)", "ih/2-(ih/zoom/2)"),                   # Fahrt nach links
    ("1+0.1*on/F", "(iw-iw/zoom)*0.3", "(ih-ih/zoom)*(1-on/F)"),             # leicht nach oben
]


def _clip(bild: Path, sekunden: float, nummer: int, ziel: Path, *, ruhig: bool = False) -> Path:
    bilder = max(1, int(round(sekunden * FPS)))
    z, x, y = ("1", "0", "0") if ruhig else _BEWEGUNGEN[nummer % len(_BEWEGUNGEN)]
    z, x, y = (s.replace("F", str(bilder)) for s in (z, x, y))
    blende = min(0.7, sekunden / 4)
    filter_ = (f"scale={BREITE * 2}:{HOEHE * 2}:force_original_aspect_ratio=increase,"
               f"crop={BREITE * 2}:{HOEHE * 2},"
               f"zoompan=z='{z}':x='{x}':y='{y}':d={bilder}:s={BREITE}x{HOEHE}:fps={FPS},"
               f"fade=t=in:st=0:d={blende:.2f},fade=t=out:st={max(0, sekunden - blende):.2f}:d={blende:.2f},"
               "format=yuv420p")
    _ff("-i", str(bild), "-vf", filter_, "-frames:v", str(bilder), "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(ziel))
    return ziel


def _zeit(s: float, srt: bool = False) -> str:
    h, rest = divmod(max(0.0, s), 3600)
    m, sek = divmod(rest, 60)
    if srt:
        return f"{int(h):02d}:{int(m):02d}:{int(sek):02d},{int((sek % 1) * 1000):03d}"
    return f"{int(h)}:{int(m):02d}:{int(sek):02d}" if h else f"{int(m):02d}:{int(sek):02d}"


def _untertitel(text: str, start: float, laenge: float) -> list[tuple[float, float, str]]:
    """Grobe Untertitel: Saetze nach Zeichenanteil auf die Sprechzeit verteilt."""

    saetze = [s.strip() for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if s.strip()]
    gesamt = sum(len(s) for s in saetze) or 1
    aus, t = [], start
    for s in saetze:
        d = laenge * len(s) / gesamt
        for teil in [s[i:i + 84] for i in range(0, len(s), 84)] if len(s) > 84 else [s]:
            dt = d * len(teil) / max(1, len(s))
            aus.append((t, t + dt, teil))
            t += dt
    return aus


# --- Ablauf -------------------------------------------------------------------

def erstellen(titel: str, untertitel: str, spuren: list[tuple[str, str, str]], ordner: Path,
              fortschritt: Path) -> dict[str, Any]:
    from backend.knowledge import hoerbuch

    arbeit = ordner / "arbeit"
    arbeit.mkdir(parents=True, exist_ok=True)
    teile, kapitelmarken, srt = [], [], []
    zeit = 0.0
    vorhandenes_bild: Path | None = None
    for n, (name, ansage, text) in enumerate(spuren, 1):
        fortschritt.write_text(f"Abschnitt {n} von {len(spuren)}: {name} ...", encoding="utf-8")
        sprechtext = hoerbuch._vorlesetext(text) if text else ""
        voll = (ansage + "\n\n" + sprechtext).strip()
        if not voll:
            continue
        # 1. Ton
        ton = arbeit / f"{n:03d}.wav"
        if not ton.exists():   # kostenlos: lokale Stimme
            hoerbuch.sprechen_lokal(voll, ton)
        laenge = dauer(ton)
        # 2. Bilder
        anzahl = 1 if not sprechtext else max(1, min(HOECHSTENS_BILDER, math.ceil(laenge / SEKUNDEN_JE_BILD)))
        bilder: list[Path] = []
        vorhanden = sorted(arbeit.glob(f"{n:03d}-bild-*.*"))
        if len(vorhanden) >= anzahl:
            bilder = vorhanden[:anzahl]
        else:
            for i, motiv in enumerate(_motive(ansage.strip(". ") or titel, sprechtext or titel, anzahl)):
                b = _bild(motiv, arbeit / f"{n:03d}-bild-{i:02d}.png")
                if b:
                    bilder.append(b)
        if not bilder and vorhandenes_bild:
            bilder = [vorhandenes_bild]
        if bilder:
            vorhandenes_bild = bilder[-1]
        # 3. Titeltafel + animierte Bilder, zusammen genau so lang wie der Ton
        clips = []
        tafel_s = min(5.0, max(2.5, laenge * 0.12)) if ansage else 0.0
        if tafel_s:
            if n == 1 and not text:   # Eroeffnung: Buchtitel gross, Untertitel darunter
                tafel = _titeltafel(titel, untertitel, bilder[0] if bilder else None, arbeit / f"{n:03d}-tafel.png")
            else:
                tafel = _titeltafel(ansage.strip(". "), "", bilder[0] if bilder else None,
                                    arbeit / f"{n:03d}-tafel.png")
            clips.append(_clip(tafel, tafel_s, 0, arbeit / f"{n:03d}-c00.mp4", ruhig=True))
        rest = max(1.0, laenge - tafel_s)
        if bilder:
            je = rest / len(bilder)
            for i, b in enumerate(bilder):
                clips.append(_clip(b, je, n + i, arbeit / f"{n:03d}-c{i + 1:02d}.mp4"))
        elif not clips:
            tafel = _titeltafel(titel, "", None, arbeit / f"{n:03d}-tafel.png")
            clips.append(_clip(tafel, laenge, 0, arbeit / f"{n:03d}-c00.mp4", ruhig=True))
        liste = arbeit / f"{n:03d}-liste.txt"
        liste.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
        stumm = arbeit / f"{n:03d}-stumm.mp4"
        _ff("-f", "concat", "-safe", "0", "-i", str(liste), "-c", "copy", str(stumm))
        teil = arbeit / f"{n:03d}-teil.mp4"
        _ff("-i", str(stumm), "-i", str(ton), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
            "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest", str(teil))
        teile.append(teil)
        if ansage:
            kapitelmarken.append(f"{_zeit(zeit)} {ansage.strip('. ')}")
        srt += _untertitel(voll, zeit, laenge)
        zeit += dauer(teil)
    if not teile:
        raise VideoFehler("Kein Text zum Vertonen gefunden.")
    fortschritt.write_text("Fuege alles zu einem Video zusammen ...", encoding="utf-8")
    liste = arbeit / "alle.txt"
    liste.write_text("".join(f"file '{t.as_posix()}'\n" for t in teile), encoding="utf-8")
    name = re.sub(r'[<>:"/\\|?*]', "", titel).strip()[:80] or "Video"
    video = ordner / f"{name}.mp4"
    _ff("-f", "concat", "-safe", "0", "-i", str(liste), "-c", "copy", "-movflags", "+faststart", str(video))
    # YouTube: erste Kapitelmarke muss 00:00 sein
    if kapitelmarken and not kapitelmarken[0].startswith("00:00"):
        kapitelmarken.insert(0, f"00:00 {titel}")
    (ordner / f"{name} - Kapitelmarken fuer YouTube.txt").write_text(
        f"{titel}" + (f" - {untertitel}" if untertitel else "") + "\n\nKapitel:\n" + "\n".join(kapitelmarken)
        + "\n\nSprecher: KI-Stimme. Bilder: KI-generiert.\n", encoding="utf-8")
    (ordner / f"{name}.srt").write_text(
        "\n".join(f"{i}\n{_zeit(a, True)} --> {_zeit(b, True)}\n{t}\n" for i, (a, b, t) in enumerate(srt, 1)),
        encoding="utf-8")
    fortschritt.write_text(f"Fertig: {video.name} ({_zeit(zeit)} lang).", encoding="utf-8")
    return {"video": str(video), "laenge": _zeit(zeit), "abschnitte": len(teile), "ordner": str(ordner)}


def im_hintergrund(titel: str, untertitel: str, spuren: list[tuple[str, str, str]], ordner: Path,
                   danach=None) -> str:
    schluessel = str(ordner)
    with _SPERRE:
        if _LAEUFT.get(schluessel):
            stand = ordner / "fortschritt.txt"
            return "LAEUFT " + (stand.read_text(encoding="utf-8") if stand.exists() else "")
        _LAEUFT[schluessel] = True
    ordner.mkdir(parents=True, exist_ok=True)
    fortschritt = ordner / "fortschritt.txt"

    def lauf() -> None:
        try:
            bericht = erstellen(titel, untertitel, spuren, ordner, fortschritt)
            if danach:
                danach(bericht)
        except Exception as fehler:  # noqa: BLE001
            fortschritt.write_text(f"Abgebrochen: {fehler}", encoding="utf-8")
        finally:
            _LAEUFT[schluessel] = False

    threading.Thread(target=lauf, name="video", daemon=True).start()
    return "GESTARTET"
