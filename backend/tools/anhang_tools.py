"""Werkzeuge fuer Dateien, die Marc im Chat anhaengt (23.11.2026)."""

from __future__ import annotations

import asyncio
import sys
from typing import Any

from backend.system.logging_setup import get_logger
from backend.tools.base_tool import Tool, ToolParameter, ToolResult

logger = get_logger(__name__)


class AnhangAnsehenTool(Tool):
    name = "anhang_ansehen"
    description = (
        "Liest eine Datei, die Marc im Chat angehaengt hat ([Anhang: name]): Text, Word, OpenOffice, PDF, "
        "Excel, CSV oder Bild (Bilder werden beschrieben, sichtbarer Text woertlich). 'datei' = Name aus "
        "[Anhang: ...], leer = die zuletzt angehaengte. 'frage' = was Marc dazu wissen will."
    )
    permission = "read_files"
    parameters = (
        ToolParameter("datei", "string", "Name der angehaengten Datei, leer = die neueste.", required=False, default=""),
        ToolParameter("frage", "string", "Worauf beim Ansehen achten.", required=False, default=""),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.knowledge import anhaenge

        def tun() -> str:
            pfad = anhaenge.finden(str(arguments.get("datei") or ""))
            inhalt = anhaenge.lesen(pfad, frage=str(arguments.get("frage") or ""))
            return (f"ANHANG {pfad.name} ({pfad.stat().st_size // 1024} KB, liegt in {pfad.parent}):\n\n"
                    f"{inhalt}")

        try:
            return ToolResult.success(await asyncio.to_thread(tun))
        except anhaenge.AnhangFehler as fehler:
            return ToolResult.failure(str(fehler))
        except Exception as fehler:  # noqa: BLE001
            logger.exception("Anhang liess sich nicht lesen.")
            return ToolResult.failure(f"Die Datei liess sich nicht lesen: {fehler}")


class AnhangBearbeitenTool(Tool):
    name = "anhang_bearbeiten"
    description = (
        "Speichert eine bearbeitete Fassung einer angehaengten Datei: Du uebergibst den VOLLSTAENDIGEN neuen "
        "Text (Leerzeile = neuer Absatz, '# ' / '## ' = Ueberschrift). Gespeichert wird als '<Name> "
        "(bearbeitet)' im selben Format (Word bleibt Word, OpenOffice bleibt OpenOffice, Text bleibt Text; "
        "PDF und Bilder werden zu OpenOffice) und gleich geoeffnet. Immer dieselbe Datei - bei weiteren "
        "Aenderungen wird sie erneuert, nicht neu angelegt."
    )
    permission = "write_files"
    parameters = (
        ToolParameter("datei", "string", "Name der angehaengten Datei (Original oder bearbeitete Fassung)."),
        ToolParameter("text", "string", "Der vollstaendige neue Text."),
        ToolParameter("stelle", "string", "Ueberschrift oder Satzanfang der geaenderten Stelle (zum Hinspringen).",
                      required=False, default=""),
        ToolParameter("oeffnen", "boolean", "Danach oeffnen.", required=False, default=True),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        from backend.knowledge import anhaenge

        def tun() -> str:
            original = anhaenge.finden(str(arguments.get("datei") or ""))
            ziel, hinweis = anhaenge.bearbeitet_speichern(original, str(arguments.get("text") or ""),
                                                          fokus=str(arguments.get("stelle") or ""))
            offen = (ziel.parent / f".~lock.{ziel.name}#").exists()
            if (arguments.get("oeffnen", True) not in (False, "false", "False", 0) and not offen
                    and sys.platform == "win32"):
                try:
                    if ziel.suffix.lower() in (".odt", ".docx"):
                        from backend.integrations.office_live import oeffnen

                        oeffnen(ziel)
                    else:
                        import os

                        os.startfile(str(ziel))  # type: ignore[attr-defined]
                except OSError:
                    pass
            return f"Bearbeitete Fassung gespeichert: {ziel}.{(' ' + hinweis) if hinweis else ''}"

        try:
            return ToolResult.success(await asyncio.to_thread(tun))
        except anhaenge.AnhangFehler as fehler:
            return ToolResult.failure(str(fehler))
        except Exception as fehler:  # noqa: BLE001
            logger.exception("Anhang liess sich nicht speichern.")
            return ToolResult.failure(f"Das Speichern ging schief: {fehler}")


def build_anhang_tools() -> list[Tool]:
    return [AnhangAnsehenTool(), AnhangBearbeitenTool()]
