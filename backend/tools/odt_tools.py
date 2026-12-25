"""Erzeugt echte OpenDocument-Textdateien (.odt) ohne externe Paketabhaengigkeit."""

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
    value = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß_-]+", "-", text.strip().lower())
    return value.strip("-_")[:70] or "dokument"


def _xml_text(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def _paragraph(text: str, style: str = "Text_20_20body") -> str:
    return f'<text:p text:style-name="{style}">{_xml_text(text)}</text:p>'


def _content_xml(title: str, content: str, sources: str = "") -> str:
    parts = [_paragraph(title, "Title")]
    for raw in content.splitlines():
        line = raw.strip()
        if not line:
            parts.append("<text:p/>")
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            parts.append(_paragraph(heading.group(2), f"Heading_20_{len(heading.group(1))}"))
        elif line.startswith(("- ", "* ", "• ")):
            parts.append(_paragraph("• " + line[2:].strip()))
        else:
            parts.append(_paragraph(line))
    if sources.strip():
        parts.append(_paragraph("Quellen", "Heading_20_1"))
        for source in sources.splitlines():
            if source.strip():
                parts.append(_paragraph("• " + source.strip()))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'office:version="1.2"><office:automatic-styles>'
        '<style:style style:name="Title" style:family="paragraph">'
        '<style:text-properties fo:font-size="18pt" fo:font-weight="bold"/>'
        '</style:style>'
        '<style:style style:name="Heading_20_1" style:family="paragraph" style:parent-style-name="Heading">'
        '</style:style>'
        '<style:style style:name="Heading_20_2" style:family="paragraph" style:parent-style-name="Heading">'
        '</style:style>'
        '<style:style style:name="Heading_20_3" style:family="paragraph" style:parent-style-name="Heading">'
        '</style:style>'
        '</office:automatic-styles><office:body><office:text>'
        + "".join(parts) +
        '</office:text></office:body></office:document-content>'
    )


_STYLES_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" office:version="1.2">
<office:styles>
<style:default-style style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.08in"/>
<style:text-properties fo:font-size="11pt" fo:font-family="Liberation Serif"/></style:default-style>
<style:style style:name="Heading" style:family="paragraph"><style:text-properties fo:font-weight="bold" fo:font-size="14pt"/></style:style>
</office:styles></office:document-styles>'''

_MANIFEST_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
<manifest:file-entry manifest:full-path="/" manifest:version="1.2" manifest:media-type="application/vnd.oasis.opendocument.text"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
</manifest:manifest>'''


class CreateOdtTool(Tool):
    """Legt ein formatiertes, editierbares ODT-Dokument an."""

    name = "odt_erstellen"
    description = (
        "Erstellt eine echte, editierbare OpenDocument-Textdatei (.odt) aus Titel und "
        "vollstaendigem Inhalt. Benutze dieses Werkzeug immer, wenn der Benutzer "
        "ODT, OpenDocument, LibreOffice Writer oder 'als ODT' verlangt. "
        "Markdown-Ueberschriften und Listen werden uebernommen. Ohne Zielpfad "
        "wird unter Dokumente/AI-Orb gespeichert."
    )
    permission = "write_files"
    parameters = (
        ToolParameter("titel", "string", "Titel des ODT-Dokuments."),
        ToolParameter("inhalt", "string", "Vollstaendiger Dokumentinhalt."),
        ToolParameter("pfad", "string", "Optionaler Zielpfad mit .odt-Endung.", required=False, default=""),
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
        return base / "AI-Orb" / f"{_slug(title)}-{stamp}.odt"

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        title = str(arguments.get("titel", "") or "").strip()
        content = str(arguments.get("inhalt", "") or "").strip()
        sources = str(arguments.get("quellen", "") or "").strip()
        if not title:
            return ToolResult.failure("Der ODT-Titel fehlt.")
        if len(content) < 20:
            return ToolResult.failure("Der Inhalt ist zu kurz fuer ein sinnvolles ODT-Dokument.")
        if len(content) > _MAX_CONTENT:
            return ToolResult.failure(f"Der Inhalt ist zu lang (Grenze: {_MAX_CONTENT} Zeichen).")
        requested = str(arguments.get("pfad", "") or "").strip()
        path = Path(requested) if requested else self._default_path(title)
        if path.suffix.lower() != ".odt":
            path = path.with_suffix(".odt")
        decision = self._security.paths.check_write(path)
        if not decision.allowed:
            return ToolResult.failure(decision.reason)
        path = decision.path
        if path.exists() and not bool(arguments.get("ueberschreiben", False)):
            return ToolResult.failure(f"Die ODT-Datei gibt es bereits: {path}. Setze 'ueberschreiben' auf true.")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".tmp")
            with zipfile.ZipFile(temporary, "w") as document:
                info = zipfile.ZipInfo("mimetype")
                info.compress_type = zipfile.ZIP_STORED
                document.writestr(info, "application/vnd.oasis.opendocument.text")
                document.writestr("content.xml", _content_xml(title, content, sources), compress_type=zipfile.ZIP_DEFLATED)
                document.writestr("styles.xml", _STYLES_XML, compress_type=zipfile.ZIP_DEFLATED)
                document.writestr("META-INF/manifest.xml", _MANIFEST_XML, compress_type=zipfile.ZIP_DEFLATED)
            temporary.replace(path)
        except OSError as error:
            return ToolResult.failure(f"Das ODT-Dokument liess sich nicht speichern: {error}")
        except Exception as error:  # noqa: BLE001
            logger.exception("ODT-Erzeugung fehlgeschlagen.")
            return ToolResult.failure(f"Die ODT-Erzeugung ist fehlgeschlagen: {error}")
        size = path.stat().st_size
        logger.info("ODT-Dokument erstellt: %s (%d Bytes).", path, size)
        return ToolResult.success(
            f"Das ODT-Dokument wurde erstellt: {path} ({size} Bytes).",
            path=str(path), bytes=size, format="odt",
        )


def build_odt_tools(security: SecurityEngine) -> list[Tool]:
    return [CreateOdtTool(security)]
