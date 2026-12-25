"""Steuert die YouTube-Musikwiedergabe im integrierten Browser."""

from __future__ import annotations

from typing import Any

from backend.browser.steuerung import Browsersteuerung, BrowserNichtBereit
from backend.tools.base_tool import Tool, ToolParameter, ToolResult


class YouTubeMusikTool(Tool):
    """Sucht ein YouTube-Video und startet nach Moeglichkeit die Wiedergabe."""

    name = "youtube_musik"
    description = (
        "Sucht Musik, Songs, Kuenstler oder Playlists auf YouTube, oeffnet "
        "das erste passende Video im integrierten Browser und versucht die "
        "Wiedergabe zu starten. Benutze dieses Werkzeug, wenn der Benutzer "
        "Musik auf YouTube hoeren oder einen bestimmten Song abspielen moechte."
    )
    permission = "launch_application"
    parameters = (
        ToolParameter(
            "suchbegriff", "string",
            "Songtitel, Interpret, Musikrichtung oder Playlist auf YouTube.",
        ),
    )

    def __init__(self, browser: Browsersteuerung) -> None:
        super().__init__()
        self._browser = browser

    async def execute(self, arguments: dict[str, Any]) -> ToolResult:
        query = str(arguments.get("suchbegriff", "") or "").strip()
        if not query:
            return ToolResult.failure("Bitte nenne einen Song, Interpreten oder Musikstil.")
        if len(query) > 200:
            return ToolResult.failure("Der Suchbegriff ist zu lang.")
        try:
            stand = await self._browser.youtube_suchen_und_abspielen(query)
        except BrowserNichtBereit as error:
            return ToolResult.failure(str(error))
        except Exception as error:  # noqa: BLE001
            return ToolResult.failure(f"YouTube-Wiedergabe fehlgeschlagen: {error}")
        return ToolResult.success(
            f"YouTube-Video geoeffnet: {stand['titel']}. "
            "Falls der Ton nicht startet, bitte einmal im Browser auf Wiedergabe klicken.",
            titel=stand["titel"], url=stand["url"],
        )


def build_youtube_tools(browser: Browsersteuerung) -> list[Tool]:
    return [YouTubeMusikTool(browser)]
