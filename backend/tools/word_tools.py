"""Erzeugt echte Word-Dokumente (.docx) ohne externe Paketabhaengigkeit."""

from __future__ import annotations

import re
import zipfile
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


def _document_xml(title: str, content: str, sources: str = "") -> str:
    parts = [_paragraph(title, "Title")]
    for raw in content.splitlines():
        line = raw.strip()
        if not line:
            parts.append("<w:p/>")
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            parts.append(_paragraph(heading.group(2), f"Heading{len(heading.group(1))}"))
            continue
        if line.startswith(("- ", "* ", "• ")):
            parts.append(_paragraph(line[2:].strip(), bullet=True))
            continue
        numbered = re.match(r"^\d+[.)]\s+(.+)$", line)
        if numbered:
            parts.append(_paragraph(numbered.group(0)))
            continue
        parts.append(_paragraph(line))
    if sources.strip():
        parts.append(_paragraph("Quellen", "Heading1"))
        for source in sources.splitlines():
            if source.strip():
                parts.append(_paragraph(source.strip(), bullet=True))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>' + "".join(parts) +
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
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
</Relationships>'''

_STYLES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:rPr><w:sz w:val="22"/></w:rPr><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="36"/></w:rPr><w:pPr><w:spacing w:after="360"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="30"/></w:rPr><w:pPr><w:keepNext/><w:spacing w:before="300" w:after="120"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="26"/></w:rPr><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="100"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="24"/></w:rPr><w:pPr><w:keepNext/></w:pPr></w:style>
</w:styles>'''


class CreateWordTool(Tool):
    """Legt ein formatiertes, editierbares Word-Dokument an."""

    name = "word_erstellen"
    description = (
        "Erstellt eine echte, editierbare Word-Datei (.docx) aus Titel und "
        "vollstaendigem Inhalt. Benutze dieses Werkzeug immer, wenn der "
        "Benutzer ein Word-Dokument, DOCX oder 'als Word' verlangt. "
        "Markdown-Ueberschriften und Listen werden formatiert. Ohne Zielpfad "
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
                docx.writestr("word/document.xml", _document_xml(title, content, sources))
                docx.writestr("docProps/core.xml", (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                    'xmlns:dc="http://purl.org/dc/elements/1.1/">'
                    f'<dc:title>{_xml_text(title)}</dc:title><dc:creator>AI-Orb</dc:creator>'
                    '</cp:coreProperties>'
                ))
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
