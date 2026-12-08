"""Dateien, die Marc im Chat anhaengt (23.11.2026).

Hochgeladen wird ueber /anhang/hochladen; die Datei liegt danach in
Dokumente/Synapse-Anhaenge. Synapse kann sie ansehen (Text, Word,
OpenOffice, PDF, Tabellen, Bilder) und eine bearbeitete Fassung daneben
speichern - immer dieselbe Datei "<Name> (bearbeitet)", keine Flut neuer Dateien.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import zipfile
import zlib
from pathlib import Path
from typing import Any

HOECHSTENS_BYTES = 40 * 1024 * 1024
BILDER = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
TEXTE = {".txt", ".md", ".csv", ".tsv", ".json", ".html", ".htm", ".xml", ".py", ".js", ".log", ".yaml", ".yml"}


class AnhangFehler(RuntimeError):
    pass


def ordner() -> Path:
    for basis in (Path.home() / "OneDrive" / "Dokumente", Path.home() / "Documents", Path.home()):
        if basis.exists():
            ziel = basis / "Synapse-Anhaenge"
            ziel.mkdir(parents=True, exist_ok=True)
            return ziel
    raise AnhangFehler("Kein Dokumentordner gefunden.")


def speichern(name: str, daten_b64: str) -> Path:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", Path(str(name or "datei")).name).strip() or "datei"
    try:
        roh = base64.b64decode(str(daten_b64 or "").split(",", 1)[-1], validate=False)
    except (ValueError, TypeError) as fehler:
        raise AnhangFehler("Die Datei kam beschaedigt an.") from fehler
    if not roh:
        raise AnhangFehler("Die Datei ist leer.")
    if len(roh) > HOECHSTENS_BYTES:
        raise AnhangFehler("Die Datei ist groesser als 40 MB.")
    ziel = ordner() / name
    n = 2
    while ziel.exists() and ziel.read_bytes() != roh:
        ziel = ordner() / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    ziel.write_bytes(roh)
    return ziel


def finden(angabe: str = "") -> Path:
    o = ordner()
    dateien = sorted((p for p in o.iterdir() if p.is_file() and not p.name.startswith(".~lock")),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    if not dateien:
        raise AnhangFehler("Es ist noch keine Datei angehaengt.")
    a = str(angabe or "").strip().strip("[]")
    a = re.sub(r"^anhang:\s*", "", a, flags=re.I)
    if not a:
        return dateien[0]
    if Path(a).is_absolute() and Path(a).exists():
        return Path(a)
    for p in dateien:
        if p.name.lower() == a.lower():
            return p
    passend = [p for p in dateien if a.lower() in p.name.lower()]
    if passend:
        return passend[0]
    raise AnhangFehler(f"Keine angehaengte Datei '{a}'. Vorhanden: " + ", ".join(p.name for p in dateien[:8]))


def neueste(maximum: int = 10) -> list[Path]:
    """Die zuletzt geaenderten angehaengten Dateien (fuer Folgeanfragen)."""

    o = ordner()
    dateien = [p for p in o.iterdir() if p.is_file() and not p.name.startswith(".~lock")]
    return sorted(dateien, key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, int(maximum))]


# --- Lesen -------------------------------------------------------------------

def _xlsx(pfad: Path, hoechstens: int) -> str:
    with zipfile.ZipFile(pfad) as z:
        namen = z.namelist()
        geteilt: list[str] = []
        if "xl/sharedStrings.xml" in namen:
            xml = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
            for si in re.findall(r"<si>(.*?)</si>", xml, re.S):
                geteilt.append("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
        blaetter = sorted(n for n in namen if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        aus = []
        for blatt in blaetter:
            xml = z.read(blatt).decode("utf-8", "replace")
            aus.append(f"--- Tabelle {blatt.rsplit('sheet', 1)[-1][:-4]} ---")
            for zeile in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
                werte = []
                for c in re.finditer(r"<c ([^>]*?)(?:/>|>(.*?)</c>)", zeile, re.S):
                    attr, inhalt = c.group(1), c.group(2) or ""
                    v = re.search(r"<v>(.*?)</v>", inhalt, re.S)
                    t = re.search(r"<t[^>]*>(.*?)</t>", inhalt, re.S)
                    if 't="s"' in attr and v:
                        wert = geteilt[int(v.group(1))] if int(v.group(1)) < len(geteilt) else ""
                    else:
                        wert = (t.group(1) if t else v.group(1) if v else "")
                    werte.append(wert)
                aus.append("\t".join(werte))
                if sum(len(x) for x in aus) > hoechstens:
                    return "\n".join(aus)
        import html

        return html.unescape("\n".join(aus))


def _openai(inhalt: list[dict[str, Any]], *, zeitlimit: int = 90) -> str:
    import urllib.request

    schluessel = os.environ.get("OPENAI_API_KEY", "").strip()
    if not schluessel:
        raise AnhangFehler("Fuer Bilder und PDF braucht es den OpenAI-Zugang (OPENAI_API_KEY) - er fehlt.")
    anfrage = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps({"model": "gpt-4.1-mini", "temperature": 0.1,
                         "messages": [{"role": "user", "content": inhalt}]}).encode("utf-8"),
        headers={"Authorization": f"Bearer {schluessel}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(anfrage, timeout=zeitlimit) as antwort:  # noqa: S310
        daten = json.loads(antwort.read().decode("utf-8"))
    return str(daten["choices"][0]["message"]["content"]).strip()


def _bild(pfad: Path, frage: str) -> str:
    art = {"jpg": "jpeg"}.get(pfad.suffix[1:].lower(), pfad.suffix[1:].lower())
    b64 = base64.b64encode(pfad.read_bytes()).decode("ascii")
    auftrag = ("Beschreibe dieses Bild genau auf Deutsch (Schweizer Schreibweise, ss). Gib allen sichtbaren "
               "Text woertlich wieder. Erfinde nichts, was nicht zu sehen ist."
               + (f" Beantworte ausserdem: {frage}" if frage else ""))
    return _openai([{"type": "text", "text": auftrag},
                    {"type": "image_url", "image_url": {"url": f"data:image/{art};base64,{b64}"}}])


def _pdf_text_fallback(pfad: Path, hoechstens: int) -> str:
    """Liest einfache PDFs (ReportLab/Word-Export) ohne pypdf und ohne OpenAI.

    Ein vollstaendiger PDF-Parser waere zu viel; genug ist ein Textpuffer aus
    den Content-Stream-Strings, die /ASCII85Decode + /FlateDecode nutzen. Das
    deckt die ueblichen beruflichen Exporte ab, die mit Text-Ebene statt
    Scan vorliegen. Bei Skana/CJK-Rendern liefert der Aufruf nichts, und der
    Aufrufer faengt dann noch mit dem OpenAI-Bild-Read-Wiederholversuch an.
    """
    try:
        roh = pfad.read_bytes()
    except OSError:
        return ""

    def unescape(text: bytes) -> bytes:
        out = bytearray()
        i = 0
        while i < len(text):
            b = text[i]
            if b == 0x5C and i + 1 < len(text):  # Backslash
                n = text[i + 1]
                ersetzt = {0x6E: 10, 0x72: 13, 0x74: 9, 0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C}
                if n in ersetzt:
                    out.append(ersetzt[n])
                    i += 2
                    continue
                if 0x30 <= n <= 0x37:  # Oktal
                    j = i + 1
                    ziffern = []
                    while j < len(text) and len(ziffern) < 3 and 0x30 <= text[j] <= 0x37:
                        ziffern.append(text[j])
                        j += 1
                    out.append(int("".join(chr(z) for z in ziffern), 8) & 0xFF)
                    i = j
                    continue
                out.append(n)
                i += 2
                continue
            out.append(b)
            i += 1
        return bytes(out)

    def dekodiere(daten: bytes, filterliste: list[str]) -> bytes:
        if "ascii85decode" in filterliste:
            daten = base64.a85decode(daten, adobe=True)
        if "flatedecode" in filterliste:
            daten = zlib.decompress(daten)
        return daten

    teile: list[str] = []
    for objekt in re.finditer(rb"(\d+)\s+0\s+obj(.*?)endobj", roh, re.S):
        körper = objekt.group(2)
        stream = re.search(rb"stream\r?\n", körper)
        if not stream:
            continue
        start = stream.end()
        ende = körper.find(b"endstream", start)
        if ende < 0:
            continue
        rohstream = körper[start:ende].rstrip(b"\r\n")
        filterliste = [x.decode().lower() for x in
                       re.findall(rb"/(ASCII85Decode|FlateDecode)", körper[:stream.start()], re.I)]
        try:
            inhalt = dekodiere(rohstream, filterliste)
        except Exception:  # noqa: BLE001 - nicht dekodierbarer Stream ueberspringen
            continue
        if b"BT" not in inhalt or not (b"Tj" in inhalt or b"TJ" in inhalt):
            continue
        strings = []
        for fund in re.finditer(rb"\((?:\\.|[^\\()])*\)", inhalt, re.S):
            strings.append(unescape(fund.group(0)[1:-1]).decode("cp1252", "replace"))
        if strings:
            teile.append(" ".join(strings))
    text = "\n".join(teile)
    return text[:hoechstens]


def _pdf(pfad: Path, hoechstens: int) -> str:
    try:   # zuerst lokal, falls pypdf vorhanden ist
        from pypdf import PdfReader  # type: ignore[import-not-found]

        text = "\n\n".join((s.extract_text() or "") for s in PdfReader(str(pfad)).pages)
        if len(text.strip()) > 200:
            return text[:hoechstens]
    except Exception:  # noqa: BLE001
        pass
    # 27.11.2026: Ohne pypdf lief bisher nur der OpenAI-Read-Weg. Damit auch
    # ohne API-Schluessel ein Text-PDF (wie das Buchanfang-Addendum) lesbar
    # bleibt, zuerst der lokale Stream-Puffer.
    text = _pdf_text_fallback(pfad, hoechstens)
    if len(text.strip()) > 200:
        return text[:hoechstens]
    b64 = base64.b64encode(pfad.read_bytes()).decode("ascii")
    return _openai([
        {"type": "text", "text": "Gib den vollstaendigen Text dieses PDF woertlich wieder (Absaetze beibehalten, "
                                 "Tabellen als Text). Beschreibe Abbildungen kurz in [eckigen Klammern]. Nichts "
                                 "hinzufuegen, nichts weglassen."},
        {"type": "file", "file": {"filename": pfad.name, "file_data": f"data:application/pdf;base64,{b64}"}},
    ], zeitlimit=180)[:hoechstens]


def lesen(pfad: Path, *, frage: str = "", hoechstens: int = 14000) -> str:
    endung = pfad.suffix.lower()
    if endung in BILDER:
        return _bild(pfad, frage)
    if endung == ".pdf":
        return _pdf(pfad, hoechstens)
    if endung in (".xlsx", ".xlsm"):
        return _xlsx(pfad, hoechstens)[:hoechstens]
    if endung in (".docx", ".odt", ".rtf"):
        from backend.knowledge.schreibstil import text_lesen

        return text_lesen(pfad)[:hoechstens]
    if endung in TEXTE or endung == "":
        roh = pfad.read_bytes()
        for kodierung in ("utf-8", "cp1252", "latin-1"):
            try:
                return roh.decode(kodierung)[:hoechstens]
            except UnicodeDecodeError:
                continue
    raise AnhangFehler(f"Dateien vom Typ {endung or '(ohne Endung)'} kann ich nicht lesen.")


# --- Bearbeitete Fassung schreiben -------------------------------------------

def _x(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _absaetze(text: str) -> list[tuple[str, str]]:
    """(art, text): art = 'h1', 'h2' oder 'p'."""

    aus = []
    for block in re.split(r"\n\s*\n", text.strip()):
        b = block.strip()
        if not b:
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", b)
        if m and "\n" not in b:
            aus.append(("h1" if len(m.group(1)) == 1 else "h2", m.group(2).strip()))
        else:
            aus.append(("p", " ".join(z.strip() for z in b.splitlines())))
    return aus


def _docx(text: str, ziel: Path) -> None:
    koerper = []
    for art, t in _absaetze(text):
        stil = {"h1": "Heading1", "h2": "Heading2"}.get(art)
        ppr = f'<w:pPr><w:pStyle w:val="{stil}"/></w:pPr>' if stil else ""
        koerper.append(f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{_x(t)}</w:t></w:r></w:p>')
    dokument = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                + "".join(koerper) + "</w:body></w:document>")
    stile = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
             '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
             '<w:rPr><w:sz w:val="24"/><w:lang w:val="de-CH"/></w:rPr></w:style>'
             '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
             '<w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>'
             '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
             '<w:pPr><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style></w:styles>')
    with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                   '</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>')
        z.writestr("word/_rels/document.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '</Relationships>')
        z.writestr("word/document.xml", dokument)
        z.writestr("word/styles.xml", stile)


def _odt(text: str, ziel: Path) -> None:
    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
          'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.2"')
    teile = []
    for art, t in _absaetze(text):
        if art == "p":
            teile.append(f'<text:p text:style-name="Text_20_body">{_x(t)}</text:p>')
        else:
            ebene = 1 if art == "h1" else 2
            teile.append(f'<text:h text:style-name="Heading_20_{ebene}" text:outline-level="{ebene}">{_x(t)}</text:h>')
    inhalt = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}><office:body><office:text>'
              + "".join(teile) + "</office:text></office:body></office:document-content>")
    stile = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {ns}><office:styles>'
             '<style:style style:name="Standard" style:family="paragraph"><style:text-properties fo:font-size="12pt" fo:language="de" fo:country="CH"/></style:style>'
             '<style:style style:name="Text_20_body" style:display-name="Text body" style:family="paragraph" style:parent-style-name="Standard">'
             '<style:paragraph-properties fo:margin-bottom="0.25cm" fo:line-height="130%"/></style:style>'
             '<style:style style:name="Heading_20_1" style:display-name="Heading 1" style:family="paragraph" style:parent-style-name="Standard" style:default-outline-level="1">'
             '<style:text-properties fo:font-size="16pt" fo:font-weight="bold"/></style:style>'
             '<style:style style:name="Heading_20_2" style:display-name="Heading 2" style:family="paragraph" style:parent-style-name="Standard" style:default-outline-level="2">'
             '<style:text-properties fo:font-size="14pt" fo:font-weight="bold"/></style:style>'
             "</office:styles></office:document-styles>")
    with zipfile.ZipFile(ziel, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", inhalt, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("styles.xml", stile, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("META-INF/manifest.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                   '<manifest:file-entry manifest:full-path="/" manifest:version="1.2" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                   '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                   '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                   "</manifest:manifest>", compress_type=zipfile.ZIP_DEFLATED)


def bearbeitet_speichern(original: Path, text: str, *, fokus: str = "") -> tuple[Path, str]:
    """Speichert die bearbeitete Fassung neben dem Original. Rueckgabe: (Pfad, Hinweis)."""

    from backend.knowledge.buchprojekt import ohne_sprechmarkup

    text = ohne_sprechmarkup(str(text or "")).strip()
    if not text:
        raise AnhangFehler("Der neue Text ist leer.")
    endung = original.suffix.lower()
    if endung in (".pdf", ".rtf", ".doc") or endung in BILDER:
        endung = ".docx" if endung in (".doc", ".rtf") else ".odt"
    if endung in (".xlsx", ".xlsm"):
        endung = ".csv"
    stamm = re.sub(r"\s*\(bearbeitet\)$", "", original.stem)
    ziel = original.with_name(f"{stamm} (bearbeitet){endung}")
    neu = ziel.with_name(f".synapse-neu-{ziel.name}")
    if endung == ".docx":
        _docx(text, neu)
    elif endung == ".odt":
        _odt(text, neu)
    else:
        neu.write_text(text, encoding="utf-8")
    hinweis = ""
    offen = (ziel.parent / f".~lock.{ziel.name}#").exists()
    if offen and endung in (".docx", ".odt"):
        try:
            from backend.integrations.office_live import live_aktualisieren

            stand = live_aktualisieren(ziel, neu, fokus=fokus, tippen=bool(fokus))
        except Exception as fehler:  # noqa: BLE001
            stand = f"FEHLER {fehler}"
        if stand == "OK":
            neu.unlink(missing_ok=True)
            return ziel, "Im offenen Fenster aktualisiert."
        hinweis = " (Die Datei war offen - schliessen und wieder oeffnen, dann ist die Aenderung drin.)"
    try:
        neu.replace(ziel)
    except PermissionError:
        hinweis = " (Die Datei ist offen und gesperrt - schliessen, dann noch einmal speichern lassen.)"
        neu.unlink(missing_ok=True)
        raise AnhangFehler("Die bearbeitete Datei ist gerade offen und gesperrt." + hinweis) from None
    return ziel, hinweis
