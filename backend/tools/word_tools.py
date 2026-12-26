"""Erzeugt echte Word-Dokumente (.docx) ohne externe Paketabhaengigkeit."""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from backend.security.security_engine import SecurityEngine
from backend.system.logging_setup import get_logger
from backend.tools.base_tool import Tool, ToolParameter, ToolResult

logger = get_logger(__name__)
_MAX_CONTENT = 2_000_000


def _slug(text: str) -> str:
    wert = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß_-]+", "-", text.strip().lower())
    return wert.strip("-_")[:70] or "dokument"


def _xml_text(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def _paragraph(text: str, style: str = "", *, bullet: bool = False) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    content = f'<w:r><w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r>'
    if bullet:
        content = f'<w:r><w:t xml:space="preserve">• </w:t></w:r>' + content
    return f"<w:p>{ppr}{content}</w:p>"


def _table_xml(rows: list[list[str]]) -> str:
    """Markdown-Tabelle als echte Word-Tabelle."""
    if not rows:
        return ""
    borders = '<w:tblBorders><w:top w:val="single" w:sz="6" w:color="808080"/><w:left w:val="single" w:sz="6" w:color="808080"/><w:bottom w:val="single" w:sz="6" w:color="808080"/><w:right w:val="single" w:sz="6" w:color="808080"/><w:insideH w:val="single" w:sz="4" w:color="B0B0B0"/><w:insideV w:val="single" w:sz="4" w:color="B0B0B0"/></w:tblBorders>'
    out = ['<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/>' + borders + '</w:tblPr>']
    for ri, row in enumerate(rows):
        out.append("<w:tr>")
        for cell in row:
            shade = '<w:shd w:fill="D9EAF7"/>' if ri == 0 else ""
            bold = '<w:rPr><w:b/></w:rPr>' if ri == 0 else ""
            out.append('<w:tc><w:tcPr><w:tcW w:w="4500" w:type="dxa"/>' + shade + '</w:tcPr><w:p><w:r>' + bold + '<w:t xml:space="preserve">' + _xml_text(cell) + '</w:t></w:r></w:p></w:tc>')
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def _word_body_text_after_toc(root: ET.Element) -> str:
    """Liest ausschließlich den sichtbaren Haupttext hinter dem TOC-Feld."""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    collecting = False
    parts: list[str] = []
    for node in root.iter():
        if node.tag == f"{ns}fldChar" and node.attrib.get(f"{ns}fldCharType") == "end":
            collecting = True
            continue
        if collecting and node.tag == f"{ns}t" and node.text:
            parts.append(node.text)
    return " ".join(parts).strip()


def _document_xml(title: str, content: str, sources: str = "") -> str:
    # Wissenschaftliche Grundstruktur: separates Titelblatt, automatisch
    # aktualisierbares Inhaltsverzeichnis und anschliessender Haupttext.
    # Keine erfundenen Angaben zu Autor, Hochschule oder Betreuer.
    titelblatt = (
        _paragraph(title, "Title")
        + _paragraph("Wissenschaftliche Ausarbeitung", "Subtitle")
        + '<w:p><w:pPr><w:spacing w:before="7200"/></w:pPr></w:p>'
        + _paragraph("Erstellt mit AI-Orb", "CoverMeta")
        + _paragraph(datetime.now().strftime("%d.%m.%Y"), "CoverMeta")
        + '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
    )
    inhaltsverzeichnis = (
        _paragraph("Inhaltsverzeichnis", "Heading1")
        + '<w:p><w:r><w:fldChar w:fldCharType="begin" w:dirty="true"/></w:r>'
        + '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
        + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        + '<w:r><w:t>In Word: Rechtsklick auf das Inhaltsverzeichnis und «Feld aktualisieren» wählen.</w:t></w:r>'
        + '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        + '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
    )
    parts = [titelblatt, inhaltsverzeichnis]
    in_references = False
    lines = content.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            parts.append("<w:p/>")
            i += 1
            continue
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{3,}:?", c.replace(" ", "")) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                parts.append(_table_xml(rows))
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            h = heading.group(2).strip()
            in_references = h.casefold() in {"literaturverzeichnis", "references", "quellen"}
            parts.append(_paragraph(h, f"Heading{len(heading.group(1))}"))
        elif line.casefold() in {"literaturverzeichnis", "references", "quellen"}:
            in_references = True
            parts.append(_paragraph("Literaturverzeichnis", "Heading1"))
        elif in_references:
            parts.append(_paragraph(line, "Reference"))
        elif line.startswith(("- ", "* ", "• ")):
            parts.append(_paragraph(line[2:].strip(), bullet=True))
        else:
            numbered = re.match(r"^\d+[.)]\s+(.+)$", line)
            parts.append(_paragraph(numbered.group(0) if numbered else line))
        i += 1
    if sources.strip():
        parts.append(_paragraph("Literaturverzeichnis", "Heading1"))
        for source in sources.splitlines():
            if source.strip():
                parts.append(_paragraph(source.strip(), "Reference"))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<w:body>' + "".join(parts) +
        '<w:sectPr><w:footerReference w:type="default" r:id="rId3"/>'
        '<w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
        'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        '</w:body></w:document>'
    )

_CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>'''

_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>'''

_DOC_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>
</Relationships>'''

_STYLES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="480" w:lineRule="auto"/><w:jc w:val="left"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr><w:pPr><w:spacing w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/><w:jc w:val="left"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:b/><w:sz w:val="36"/></w:rPr><w:pPr><w:jc w:val="center"/><w:spacing w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="28"/><w:i/></w:rPr><w:pPr><w:jc w:val="center"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="CoverMeta"><w:name w:val="Cover Meta"/><w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="22"/></w:rPr><w:pPr><w:jc w:val="center"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:b/><w:sz w:val="24"/></w:rPr><w:pPr><w:jc w:val="center"/><w:keepNext/><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:b/><w:sz w:val="24"/></w:rPr><w:pPr><w:jc w:val="left"/><w:keepNext/><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:b/><w:i/><w:sz w:val="24"/></w:rPr><w:pPr><w:jc w:val="left"/><w:keepNext/><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:firstLine="0"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Reference"><w:name w:val="Reference"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr><w:pPr><w:spacing w:after="0" w:line="480" w:lineRule="auto"/><w:ind w:left="720" w:hanging="720"/></w:pPr></w:style>
</w:styles>'''


class CreateWordTool(Tool):
    """Legt ein formatiertes, editierbares Word-Dokument an."""

    name = "word_erstellen"
    description = (
        "Erstellt eine echte, editierbare Word-Datei (.docx) aus Titel und "
        "vollstaendigem Inhalt. Benutze dieses Werkzeug immer, wenn der "
        "Benutzer ein Word-Dokument, DOCX oder 'als Word' verlangt. "
        "Wissenschaftliche Dokumente werden standardmaessig im APA-7-Grundlayout formatiert. Ohne Zielpfad "
        "wird unter Dokumente/AI-Orb gespeichert."
    )
    permission = "write_files"
    parameters = (
        ToolParameter("titel", "string", "Titel des Word-Dokuments."),
        ToolParameter("inhalt", "string", "Vollstaendiger Dokumentinhalt."),
        ToolParameter("pfad", "string", "Optionaler Zielpfad mit .docx-Endung.", required=False, default=""),
        ToolParameter("quellen", "string", "Optionale Quellen, eine pro Zeile.", required=False, default=""),
        ToolParameter("ueberschreiben", "boolean", "Bestehende Datei ersetzen.", required=False, default=False),
    )

    def __init__(self, security: SecurityEngine) -> None:
        self._security = security

    @staticmethod
    def _default_path(title: str) -> Path:
        home = Path.home()
        bases = (home / "OneDrive" / "Dokumente", home / "Documents", home / "Desktop")
        base = next((item for item in bases if item.is_dir()), bases[1])
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return base / "AI-Orb" / f"{_slug(title)}-{stamp}.docx"

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        title = str(arguments.get("titel", "") or "").strip()
        content = str(arguments.get("inhalt", "") or "").strip()
        sources = str(arguments.get("quellen", "") or "").strip()
        if not title:
            return ToolResult.failure("Der Word-Titel fehlt.")
        if len(content) < 20:
            return ToolResult.failure("Der Inhalt ist zu kurz fuer ein sinnvolles Word-Dokument.")
        if len(content) > _MAX_CONTENT:
            return ToolResult.failure(f"Der Inhalt ist zu lang (Grenze: {_MAX_CONTENT} Zeichen).")
        requested = str(arguments.get("pfad", "") or "").strip()
        path = Path(requested) if requested else self._default_path(title)
        if path.suffix.lower() != ".docx":
            path = path.with_suffix(".docx")
        decision = self._security.paths.check_write(path)
        if not decision.allowed:
            return ToolResult.failure(decision.reason)
        path = decision.path
        if path.exists() and not bool(arguments.get("ueberschreiben", False)):
            return ToolResult.failure(f"Die Word-Datei gibt es bereits: {path}. Setze 'ueberschreiben' auf true.")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".tmp")
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as docx:
                docx.writestr("[Content_Types].xml", _CONTENT_TYPES)
                docx.writestr("_rels/.rels", _RELS)
                docx.writestr("word/_rels/document.xml.rels", _DOC_RELS)
                docx.writestr("word/styles.xml", _STYLES)
                docx.writestr("word/header1.xml", (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:hdr>'
                ))
                docx.writestr("word/footer1.xml", (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
                    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p></w:ftr>'
                ))
                docx.writestr("word/settings.xml", (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:updateFields w:val="true"/></w:settings>'
                ))
                docx.writestr("word/document.xml", _document_xml(title, content, sources))
                docx.writestr("docProps/core.xml", (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                    'xmlns:dc="http://purl.org/dc/elements/1.1/">'
                    f'<dc:title>{_xml_text(title)}</dc:title><dc:creator>AI-Orb</dc:creator>'
                    '</cp:coreProperties>'
                ))
            # DOCX vor dem endgueltigen Verschieben erneut oeffnen und den
            # tatsaechlich gespeicherten Dokumenttext kontrollieren.
            with zipfile.ZipFile(temporary, "r") as pruefung:
                xml_inhalt = pruefung.read("word/document.xml")
            wurzel = ET.fromstring(xml_inhalt)
            gespeicherter_text = "".join(wurzel.itertext()).strip()
            haupttext = _word_body_text_after_toc(wurzel)
            erwartete_mindestlaenge = min(80, max(20, int(len(content) * 0.5)))
            erwartete_woerter = set(re.findall(r"[^\\W_]{3,}", content.casefold()))
            gespeicherte_woerter = set(re.findall(r"[^\\W_]{3,}", haupttext.casefold()))
            wortabdeckung = (
                len(erwartete_woerter & gespeicherte_woerter) / len(erwartete_woerter)
                if erwartete_woerter else 0.0
            )
            if (
                len(gespeicherter_text) < erwartete_mindestlaenge
                or len(haupttext) < erwartete_mindestlaenge
                or wortabdeckung < 0.65
            ):
                temporary.unlink(missing_ok=True)
                return ToolResult.failure(
                    "Die Word-Datei enthält im Hauptteil nicht den angeforderten Inhalt "
                    f"(Haupttext {len(haupttext)} Zeichen, Wortabdeckung {wortabdeckung:.0%}). "
                    "Die Datei wurde deshalb nicht als erfolgreich gespeichert."
                )
            temporary.replace(path)
        except OSError as error:
            return ToolResult.failure(f"Das Word-Dokument liess sich nicht speichern: {error}")
        except Exception as error:  # noqa: BLE001
            logger.exception("Word-Erzeugung fehlgeschlagen.")
            return ToolResult.failure(f"Die Word-Erzeugung ist fehlgeschlagen: {error}")
        size = path.stat().st_size
        logger.info("Word-Dokument erstellt: %s (%d Bytes).", path, size)
        return ToolResult.success(
            f"Das Word-Dokument wurde erstellt: {path} ({size} Bytes).",
            path=str(path), bytes=size, format="docx",
        )


def build_word_tools(security: SecurityEngine) -> list[Tool]:
    return [CreateWordTool(security)]
