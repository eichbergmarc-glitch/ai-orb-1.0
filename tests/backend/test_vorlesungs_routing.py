"""Vorlesungsauftraege muessen Fachrecherche und Visualisierung ausloesen."""

from backend.cognitive.cognitive_core import _lernlautfuehrung_aus
from backend.cognitive.orchestrator import CognitiveOrchestrator


def test_kolonialisierungsvorlesung_startet_recherche_und_visualisierung():
    orchestrator = CognitiveOrchestrator(classifier=None)

    distribution = orchestrator.distribute(
        "Plane eine Vorlesung über die Kolonialisierung."
    )

    assert distribution.engines == ["research", "visualization"]
    assert [task.engine for task in distribution.subtasks] == [
        "research",
        "visualization",
    ]


def test_vorlesung_zum_thema_routet_vor_reasoning():
    orchestrator = CognitiveOrchestrator(classifier=None)

    distribution = orchestrator.distribute(
        "Erstelle eine Vorlesung zum Thema Kolonialisierung."
    )

    assert "research" in distribution.engines
    assert "visualization" in distribution.engines


def test_expliziter_lernlauf_wird_erkannt_und_thema_extrahiert():
    match = _lernlautfuehrung_aus("Lernlauf starten zu Quantenphysik.")

    assert match is not None
    assert match.group(1) == "Quantenphysik"


def test_forschungsrunde_ohne_thema_wird_erkannt():
    match = _lernlautfuehrung_aus("Forschungslauf starten")

    assert match is not None
    assert match.group(1) is None
