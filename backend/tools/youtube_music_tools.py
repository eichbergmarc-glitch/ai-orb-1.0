"""Oeffnet passende YouTube-Musik im Standardbrowser."""

from __future__ import annotations

import asyncio
import webbrowser
from typing import Any
from urllib.parse import quote_plus

from backend.tools.base_tool import Tool, ToolParameter, ToolResult


class YouTubeMusikTool(Tool):
    """Sucht Musik auf YouTube und oeffnet die Ergebnisse im Browser."""

    name = "youtube_musik"
    description = (
        "Sucht Musik, Songs, Kuenstler oder Playlists auf YouTube und oeffnet "
        "die passende YouTube-Suchergebnisseite im Standardbrowser. Benutze "
        "dieses Werkzeug, wenn der Benutzer Musik auf YouTube hoeren oder "
        "einen bestimmten Song abspielen moechte. YouTube kann vor der "
        "Wiedergabe eine Benutzeraktion verlangen."
    )
    permission = "launch_application"
    parameters = (
        ToolParameter(
            "suchbegriff", "string",
            "Songtitel, Interpret, Musikrichtung oder Playlist, die auf YouTube gesucht werden soll.",
        ),
    )

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        query = str(arguments.get("suchbegriff", "") or "").strip()
        if not query:
            return ToolResult.failure("Bitte nenne einen Song, Interpreten oder Musikstil.")
        if len(query) > 200:
            return ToolResult.failure("Der Suchbegriff ist zu lang.")
        url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
        try:
            opened = await asyncio.to_thread(webbrowser.open, url)
        except Exception as error:  # noqa: BLE001
            return ToolResult.failure(f"YouTube konnte nicht geoeffnet werden: {error}")
        if not opened:
            return ToolResult.failure("Der Standardbrowser liess sich nicht oeffnen.")
        return ToolResult.success(
            f"YouTube-Suche fuer '{query}' im Browser geoeffnet. "
            "Bitte waehle das passende Video; YouTube kann einen Klick zum Starten verlangen.",
            url=url,
        )


def build_youtube_tools() -> list[Tool]:
    return [YouTubeMusikTool()]
