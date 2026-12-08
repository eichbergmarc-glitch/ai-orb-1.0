"""Tests fuer den Forschungsbericht auf Nachfrage.

Der Fall aus dem Protokoll: Marc fragt, was Synapse neues gelernt hat. Das
Modell antwortet zynisch, es brauche ein konkretes Thema, statt das
bereits vorhandene Wissen zu nennen. Der Werkzeugengine-Lauf muss das
erkennen, 'forschung_neues' abrufen und die Antwort aus den Daten
formulieren - nicht das Modell raten lassen.
"""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("yaml")


def test_forschungsbericht_angefragt() -> None:
    from backend.tools.forschung_tools import forschungsbericht_angefragt

    assert forschungsbericht_angefragt("Was hast du neues gelernt?")
    assert forschungsbericht_angefragt(
        "Zähl mir diese auch bitte.", "Was hast du neues gelernt?"
    )
    assert not forschungsbericht_angefragt("Starte sofort einen Forschungslauf.")


def test_forschung_neues_nennt_den_erkenntnisteil(monkeypatch) -> None:
    import backend.research.forschungslauf as fl
    from backend.tools.forschung_tools import ForschungNeuesTool

    monkeypatch.setattr(
        fl,
        "neues",
        lambda **kwargs: [
            {
                "tag": "2026-12-08",
                "gebiet": "KI",
                "titel": "Teststudie",
                "url": "https://example.org/a",
                "art": "forschung",
                "text": (
                    "Die Studie zeigt X. "
                    "Einordnung: Fachzeitschrift: Testzeitschrift. "
                    "Gebiet: KI. "
                    "Original: «Teststudie»."
                ),
            }
        ],
    )

    ergebnis = asyncio.run(ForschungNeuesTool().execute({"tage": 7}))

    assert ergebnis.ok
    assert "Die Studie zeigt X" in ergebnis.output
    assert "Einordnung: Fachzeitschrift: Testzeitschrift" in ergebnis.output
    assert "Teststudie" in ergebnis.output


def test_forschungsbericht_trotz_verweigerung() -> None:
    from backend.orchestrator.providers.base_provider import ChatMessage, ProviderResponse
    from backend.tools.base_tool import ToolResult
    from backend.tools.tool_engine import ToolEngine, ToolRun

    class _Registry:
        def all(self) -> bool:
            return True

        def names(self) -> list[str]:
            return ["forschung_neues"]

    class _Provider:
        def __init__(self) -> None:
            self.calls = 0

        async def chat(self, messages):
            self.calls += 1
            return ProviderResponse(
                text="In den letzten 7 Tagen habe ich gelernt: Die Studie zeigt X.",
                provider="test",
                model="test",
            )

    engine = object.__new__(ToolEngine)
    engine._max_rounds = 3
    engine._enabled = True
    engine._registry = _Registry()
    provider = _Provider()
    engine._providers = provider

    async def _execute(call, actor="gespraech"):
        return ToolRun(
            tool=call.tool,
            arguments=call.arguments,
            result=ToolResult.success("- [KI] Teststudie: Die Studie zeigt X."),
        )

    engine._execute = _execute
    antwort = (
        "Ich kann dir keine spezifischen neuen Erkenntnisse berichten, "
        "da ich dafür ein konkretes Thema benötige."
    )
    history = [
        ChatMessage(role="user", content="Was hast du neues gelernt?"),
        ChatMessage(role="assistant", content=antwort),
    ]

    endantwort, laeufe = asyncio.run(
        engine.continue_with_tools(history, antwort, actor="gespraech")
    )

    assert provider.calls == 1
    assert laeufe and laeufe[0].tool == "forschung_neues"
    assert "Die Studie zeigt X" in endantwort
    assert "In den letzten 7 Tagen" in endantwort