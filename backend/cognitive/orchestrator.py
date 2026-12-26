"""Cognitive Orchestrator – die Aufgabenverteilung des Cognitive Core.

Nicht zu verwechseln mit :mod:`backend.orchestrator.orchestrator` (v2): Der
dortige Orchestrator entscheidet über Intent und Provider. Dieser
kognitive Orchestrator arbeitet eine Ebene darüber und verteilt Aufgaben an
die passenden Fach-Engines:

* Geschichtsfrage → History Engine
* Code schreiben → Coding Engine
* Browser öffnen → Desktop Engine
* Recherchieren → Research Engine
* Mehrere Aufgaben → mehrere Engines parallel, Ergebnisse zusammenführen

Der kognitive Orchestrator ruft keine Fachmodule direkt auf; er benennt
lediglich die Zuständigkeiten. Die tatsächliche Ausführung übernimmt das
Agenten-System (:mod:`backend.agents`), das über das Cognitive Core
angesteuert wird.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.orchestrator import intent_classifier as intents
from backend.orchestrator.intent_classifier import IntentResult
from backend.studium.vorlesungs_session import ist_vorlesungssegment
from backend.system.logging_setup import get_logger

logger = get_logger(__name__)

#: Zuordnung von Intent zu zuständiger Engine bzw. zuständigem Agenten.
ENGINE_FOR_INTENT: dict[str, str] = {
    intents.HISTORY: "history",
    intents.CODING: "coding",
    intents.RESEARCH: "research",
    intents.APP_START: "desktop",
    intents.APP_CLOSE: "desktop",
    intents.TERMINAL: "desktop",
    intents.BROWSER: "desktop",
    intents.DESKTOP_CONTROL: "desktop",
    intents.FILE_SEARCH: "desktop",
    intents.SYSTEM_STATUS: "desktop",
    intents.PROJECT: "memory",
    intents.TASK: "memory",
    intents.DOCUMENT: "document",
    intents.PLUGIN: "evolution",
    intents.TRANSPARENCY: "conversation",
    intents.QUESTION: "conversation",
    intents.CHAT: "conversation",
    intents.SMALL_TALK: "conversation",
}

#: Trennwörter, an denen mehrteilige Anfragen zerlegt werden.
_SPLIT_PATTERN = re.compile(
    r"\s+(?:und danach|und dann|danach|anschließend|außerdem|sowie|und)\s+", re.IGNORECASE
)


@dataclass
class SubTask:
    """Eine Teilaufgabe innerhalb einer zusammengesetzten Anfrage."""

    text: str
    engine: str
    order: int = 0
    parallel_safe: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "engine": self.engine,
            "order": self.order,
            "parallel_safe": self.parallel_safe,
        }


@dataclass
class Distribution:
    """Das Ergebnis der Aufgabenverteilung."""

    subtasks: list[SubTask] = field(default_factory=list)
    engines: list[str] = field(default_factory=list)
    parallel: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "subtasks": [task.to_dict() for task in self.subtasks],
            "engines": self.engines,
            "parallel": self.parallel,
        }


class CognitiveOrchestrator:
    """Verteilt Aufgaben auf die zuständigen Engines."""

    def __init__(self, classifier: Any) -> None:
        """
        Args:
            classifier: Der Intent-Klassifikator, mit dem Teilaufgaben
                eingeordnet werden.
        """

        self._classifier = classifier

    def distribute(self, text: str, primary_intent: IntentResult | None = None) -> Distribution:
        """Zerlegt eine Anfrage und ordnet Teilaufgaben Engines zu.

        Args:
            text: Die Benutzereingabe.
            primary_intent: Bereits ermitteltes Hauptintent, falls
                vorhanden (spart eine erneute Klassifikation).

        Returns:
            Die Verteilung inklusive Angabe, ob parallel gearbeitet werden
            kann.
        """

        # Explizite Lern-/Forschungsläufe vor Gesprächs- und Vorlesungsrouting.
        if re.search(
            r"\b(?:lern(?:-?lauf)|forschungs(?:-?lauf))\s+"
            r"(?:starten|starte|beginnen|beginne|ausfuehren|ausführen)\b",
            text,
            re.IGNORECASE,
        ):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="research", order=0, parallel_safe=False)],
                engines=["research"],
                parallel=False,
            )

        # Regieanweisungen eines laufenden Vortrags enthalten viele Bindewoerter
        # und Imperative. Sie sind trotzdem genau EINE inhaltliche Aufgabe.
        # Ohne diese Schranke wurden Teile wie "beende den Abschnitt" als
        # Desktop-Auftrag verteilt und loesten statt des Vortrags eine
        # Sicherheitsbestaetigung aus.
        if ist_vorlesungssegment(text):
            # Historische Erstabschnitte muessen den Visualisierungs-Agenten
            # erreichen; sonst bleibt die Animation im normalen Vortragsweg.
            if "[AI-ORB:VISUALISIERUNG]" in text:
                return Distribution(
                    subtasks=[
                        SubTask(
                            text=text.strip(),
                            engine="research",
                            order=0,
                            parallel_safe=True,
                        ),
                        SubTask(
                            text=text.strip(),
                            engine="visualization",
                            order=1,
                            parallel_safe=True,
                        ),
                    ],
                    engines=["research", "visualization"],
                    parallel=True,
                )
            return Distribution(
                subtasks=[
                    SubTask(
                        text=text.strip(),
                        engine="conversation",
                        order=0,
                        parallel_safe=True,
                    )
                ],
                engines=["conversation"],
                parallel=False,
            )

        # Eine Vorlesung bleibt zuerst Aufgabe des zentralen Gesprächswegs.
        # Fachagenten werden nur zugeschaltet, wenn der Benutzer Recherche
        # oder eine Visualisierung ausdrücklich verlangt. So wartet eine
        # normale Vorlesung nicht auf zwei zusätzliche Agenten.
        lehrveranstaltung = bool(re.search(
            r"\b(?:vorlesung|vortrag|seminar)\b.{0,100}\b(?:über|ueber|zu|zum|zur|thema)\b",
            text,
            re.IGNORECASE,
        ))
        if lehrveranstaltung and re.search(
            r"\b(?:mit quellen|quellenbasiert|recherchiere|recherche|belegte quellen|wissenschaftliche quellen)\b",
            text,
            re.IGNORECASE,
        ):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="research", order=0)],
                engines=["research"],
                parallel=False,
            )
        if lehrveranstaltung and not re.search(
            r"\b(?:animation|animiert|visualisier|visualisierung|folien|präsentation|praesentation|zeitstrahl|karte)\b",
            text,
            re.IGNORECASE,
        ):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="conversation", order=0)],
                engines=["conversation"],
                parallel=False,
            )

        # Explizite Analyse- und Planungsauftraege gehoeren zum Reasoning-Agenten.
        reasoning_terms = (
            "analysiere ", "analysier ", "untersuche ", "vergleiche ",
            "bewerte ", "beurteile ", "entwickle einen plan", "plane ",
            "löse das problem", "loese das problem", "argumentiere ",
        )
        if any(term in text.casefold() for term in reasoning_terms) and not any(term in text.casefold() for term in ("animation", "animiert", "visualisier", "doppelspalt", "als präsentation", "als praesentation")):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="reasoning", order=0)],
                engines=["reasoning"],
                parallel=False,
            )

        # Explizite Visualisierungswuensche an den Fachagenten geben.
        visual_terms = (
            "animation", "animiert", "visualisier", "doppelspalt",
            "experiment darstellen", "experiment zeigen",
            "in einer präsentation", "in einer praesentation",
            "als präsentation", "als praesentation",
            "historische entwicklung darstellen", "historischen verlauf zeigen",
            "zeitstrahl erstellen", "zeitstrahl zeigen",
        )
        if any(term in text.casefold() for term in visual_terms):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="visualization", order=0)],
                engines=["visualization"],
                parallel=False,
            )
        # Bildschirmaufträge gehen an die VisionEngine; deren Freigabedialog
        # bleibt die verbindliche Schranke vor jeder Aufnahme.
        screen_terms = (
            "lies den bildschirm", "bildschirm lesen", "was steht auf meinem bildschirm",
            "was steht auf dem bildschirm", "was ist auf dem bildschirm",
            "was siehst du auf meinem bildschirm", "schau auf meinen bildschirm",
            "lies den text auf dem bildschirm",
        )
        if any(term in text.casefold() for term in screen_terms):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="vision", order=0)],
                engines=["vision"],
                parallel=False,
            )

        # Aktuelle Nachrichten sind ein eigener Fachauftrag und nicht bloß allgemeine Recherche.
        news_terms = (
            "aktuelle nachrichten", "neueste nachrichten", "nachrichten heute",
            "was gibt es neues", "was ist heute passiert", "tagesaktuelle",
            "aktuelle entwicklungen", "news heute", "schlagzeilen",
        )
        if any(term in text.casefold() for term in news_terms):
            return Distribution(
                subtasks=[SubTask(text=text.strip(), engine="news", order=0)],
                engines=["news"],
                parallel=False,
            )

        parts = [part.strip() for part in _SPLIT_PATTERN.split(text) if part.strip()]

        # Sehr kurze Fragmente sind meist keine eigenständigen Aufgaben.
        parts = [part for part in parts if len(part.split()) >= 2] or [text.strip()]

        subtasks: list[SubTask] = []
        for order, part in enumerate(parts):
            if len(parts) == 1 and primary_intent is not None:
                intent = primary_intent
            else:
                intent = self._classifier.classify(part)

            engine = ENGINE_FOR_INTENT.get(intent.intent, "conversation")
            # Desktop-Aktionen dürfen nicht beliebig parallel laufen, da sie
            # den Systemzustand verändern.
            parallel_safe = engine != "desktop"
            subtasks.append(
                SubTask(text=part, engine=engine, order=order, parallel_safe=parallel_safe)
            )

        engines: list[str] = []
        for task in subtasks:
            if task.engine not in engines:
                engines.append(task.engine)

        parallel = len(subtasks) > 1 and all(task.parallel_safe for task in subtasks)

        if len(subtasks) > 1:
            logger.info(
                "Anfrage in %d Teilaufgaben zerlegt (%s, parallel=%s).",
                len(subtasks),
                ", ".join(engines),
                parallel,
            )

        return Distribution(subtasks=subtasks, engines=engines, parallel=parallel)

    @staticmethod
    def merge_results(results: list[dict[str, Any]]) -> str:
        """Führt die Ergebnisse mehrerer Engines zu einer Antwort zusammen.

        Doppelte Inhalte werden entfernt und die Reihenfolge der
        Teilaufgaben bleibt erhalten. Die eigentliche Konfliktauflösung
        übernimmt der Result Merger des Agenten-Systems; diese Funktion
        liefert die einfache Zusammenführung für den Fall, dass kein
        Agenten-Team beteiligt war.
        """

        seen: set[str] = set()
        parts: list[str] = []
        for result in sorted(results, key=lambda item: int(item.get("order", 0))):
            text = str(result.get("response", "")).strip()
            if not text:
                continue
            normalized = text.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            parts.append(text)
        return "\n\n".join(parts)
