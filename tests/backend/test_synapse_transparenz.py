"""Die Transparenzantwort sagt ehrlich, ob Synapse gerade aktiv ist.

Die Antwort ist eine lokale Auskunft, keine KI-Antwort. Sie darf nicht
verschweigen, dass das trainierte Modell nur Reserve ist, und sie darf
nicht so lang werden, dass sie mitten im Satz abgeschnitten wird.
"""

from __future__ import annotations

from backend.cognitive.cognitive_core import CognitiveCore


class _ProviderStatus:
    def __init__(self, active: str, active_model: str, local: list[str]) -> None:
        self._status = {
            "active": active,
            "active_model": active_model,
            "local_providers": local,
        }

    def status(self) -> dict:
        return self._status


def _antwort(active: str, modell: str, local: list[str]) -> str:
    core = object.__new__(CognitiveCore)
    core._providers = _ProviderStatus(active, modell, local)
    return core.answer_transparency_question(
        "Synapse, nutzt du das eigene trainierte Modell?"
    )


def test_synapse_nicht_aktiv_wird_eindeutig_genannt() -> None:
    antwort = _antwort("openai", "gpt-realtime2.1", ["synapse_lokal"])

    assert "Nein" in antwort
    assert "openai" in antwort.lower()
    assert "gpt-realtime2.1" in antwort
    assert "nicht aktiv" in antwort.lower()


def test_synapse_aktiv_wird_genannt() -> None:
    antwort = _antwort("synapse_lokal", "synapse:latest", ["synapse_lokal"])

    assert "aktiver Ansprechpartner" in antwort
    assert "synapse:latest" in antwort