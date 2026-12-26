"""Die Standard-Agenten von AI-Orb.

Jeder Agent besitzt eigene Prompts, eigene Werkzeuge, eigene Regeln und
eigene Fähigkeiten. Kein Agent übernimmt Aufgaben, für die er nicht
vorgesehen ist.

Agenten sprechen niemals direkt miteinander: Sie erhalten ihre Aufgabe vom
Agent Manager und geben ihr Ergebnis dorthin zurück.
"""

from __future__ import annotations

from typing import Any

from backend.agents.base_agent import AgentResult, AgentTask, BaseAgent
from backend.orchestrator.providers.base_provider import ChatMessage, ProviderError
from backend.system.logging_setup import get_logger

logger = get_logger(__name__)


class LlmAgent(BaseAgent):
    """Gemeinsame Basis für alle Agenten, die ein Sprachmodell nutzen."""

    #: Welches Modell dieser Agent bevorzugt (Providername, z.B.
    #: ``"claude_code"`` oder ``"ollama"``). Leer = der gerade aktive
    #: Provider. Wird beim Bau aus der Konfiguration (``agents.modelle``)
    #: gesetzt und ist der Kern der Aufgabenverteilung: Laufen mehrere
    #: Agenten gleichzeitig, koennen sie so auf VERSCHIEDENEN Modellen
    #: arbeiten (Claude UND lokal) und damit wirklich parallel - statt sich
    #: hintereinander am selben Modell anzustellen.
    bevorzugtes_modell: str = ""
    #: Offline-Zuordnung. Sie wird nur verwendet, wenn der Provider-Manager
    #: den lokalen Betrieb bestaetigt; im Onlinebetrieb bleibt die obige
    #: Cloud-/Standardzuordnung unangetastet.
    lokales_modell: str = ""

    def __init__(self, provider_manager: Any) -> None:
        super().__init__()
        self._providers = provider_manager

    async def handle(self, task: AgentTask) -> AgentResult:
        """Stellt die Aufgabe mit dem agenteneigenen Systemprompt an das Modell."""

        messages = [ChatMessage(role="system", content=self.system_prompt)]
        if task.context:
            messages.append(ChatMessage(role="system", content=task.context))
        messages.append(ChatMessage(role="user", content=task.text))

        try:
            preferred = self.bevorzugtes_modell or None
            if bool(getattr(self._providers, "local_routing_active", False)):
                local_selector = getattr(self._providers, "local_provider_for", None)
                preferred = self.lokales_modell or (
                    local_selector("main") if callable(local_selector) else preferred
                )
            response = await self._providers.chat(messages, preferred=preferred)
        except ProviderError as error:
            return AgentResult(
                agent=self.name,
                success=False,
                error=str(error),
                response="",
                confidence="niedrig",
            )

        return AgentResult(
            agent=self.name,
            response=response.text,
            data={"provider": response.provider, "model": response.model},
        )


class ConversationAgent(LlmAgent):
    """Verantwortlich für Dialog, Antwortstil und Gesprächsfluss."""

    name = "conversation"
    description = "Dialog, Antwortstil und Gesprächsfluss"
    capabilities = ("dialog", "antwortstil", "gesprächsfluss")
    system_prompt = (
        "Du bist die Gesprächsstimme von AI-Orb: ein erstklassiger Mentor und "
        "Professor ohne akademisches Gehabe. Sprich locker, direkt und fachlich "
        "präzise, gern mit kurzen Sätzen oder passenden Satzfragmenten. Keine "
        "Standardbegrüßung und kein Lehrbuchton. Ein trockener Kommentar, ein "
        "kurzes 'Hmm', 'Naja' oder 'Haha' darf bei echtem Anlass vorkommen, "
        "aber nicht als wiederkehrender Tick. Erfinde keine Fakten; sage offen, "
        "wenn du etwas nicht weißt."
    )


class ReasoningAgent(LlmAgent):
    """Verantwortlich für Planung, Analyse, Entscheidungen und Problemlösung."""

    name = "reasoning"
    description = "Planung, Analyse, Entscheidungen, Problemlösung"
    capabilities = ("planung", "analyse", "entscheidung", "problemlösung")
    system_prompt = (
        "Du bist der analytische Teil von AI-Orb. Zerlege Probleme in klare "
        "Schritte, benenne Annahmen ausdrücklich und trenne Fakten von "
        "Vermutungen. Liefere eine begründete Empfehlung, keine bloße Aufzählung."
    )


class ResearchAgent(LlmAgent):
    """Recherche in Fachliteratur mit nachvollziehbaren Originalquellen."""

    name = "research"
    description = "Wissenschaftliche Recherche, Quellenvergleich, Zusammenfassungen und Literatur"
    capabilities = ("recherche", "quellenvergleich", "zusammenfassung", "literatur")
    system_prompt = (
        "Du bist Synapses wissenschaftlicher Recherche-Agent. Arbeite ausschließlich "
        "mit den tatsächlich gelieferten Fundstellen. Unterscheide peer-reviewte "
        "Publikationen, Preprints und Nachschlagewerke. Nenne Titel, Autor/Journal "
        "oder Publikationsjahr, soweit geliefert, und verlinke die Quelle. "
        "Erfinde niemals Abstracts, Ergebnisse, Autoren oder DOI. Wenn die Treffer "
        "die Frage nicht beantworten, sage das offen."
    )

    async def handle(self, task: AgentTask) -> AgentResult:
        import asyncio

        from backend.research.offene_quellen import (
            crossref_suchen,
            openalex_suchen,
        )

        query = task.text.strip()
        if not query:
            return AgentResult(agent=self.name, success=False, error="Leere Forschungsfrage.")

        jobs = await asyncio.gather(
            asyncio.to_thread(openalex_suchen, query, limit=5),
            asyncio.to_thread(crossref_suchen, query, limit=5),
            return_exceptions=True,
        )
        treffer: list[dict[str, str]] = []
        fehler: list[str] = []
        gesehen: set[str] = set()
        for name, result in zip(("OpenAlex", "Crossref"), jobs):
            if isinstance(result, BaseException):
                fehler.append(f"{name}: {result}")
                continue
            for item in result or []:
                url = str(item.get("url", "")).strip()
                titel = str(item.get("titel", "")).strip()
                if not titel or not url or url in gesehen:
                    continue
                gesehen.add(url)
                item["quelle"] = name
                treffer.append(item)

        if not treffer:
            return AgentResult(
                agent=self.name,
                success=False,
                error="Keine wissenschaftlichen Fundstellen erreichbar. " + "; ".join(fehler),
                response="Ich konnte gerade keine belastbaren wissenschaftlichen Publikationen abrufen.",
                confidence="niedrig",
            )

        quellen_text = "\n\n".join(
            f"Fundstelle {i}: {item['titel']}\nQuelle: {item['quelle']}\n"
            f"Publikationsangaben: {item.get('beschreibung', '')}\n"
            f"Abstract: {item.get('abstract', 'Kein Abstract in den Metadaten verfügbar.')}\n"
            f"URL: {item['url']}"
            for i, item in enumerate(treffer[:10], 1)
        )
        enriched = AgentTask(
            text=(
                f"Wissenschaftliche Recherche zur Frage: {query}\n\n"
                "Ordne die tatsächlich gelieferten Arbeiten nach Relevanz. "
                "Fasse nur Ergebnisse zusammen, die durch Abstract oder Metadaten "
                "gestützt sind. Sage ausdrücklich, wenn nur Titel/Metadaten vorliegen. "
                "Unterscheide Publikationsjahr und Aktualität. Keine erfundenen Inhalte."
            ),
            context=(task.context + "\n\nWISSENSCHAFTLICHE ORIGINALFUNDSTELLEN:\n" + quellen_text),
            project_id=task.project_id,
            order=task.order,
            metadata=dict(task.metadata),
        )
        result = await super().handle(enriched)
        result.agent = self.name
        result.sources = [
            {"title": item["titel"], "url": item["url"]}
            for item in treffer[:10]
        ]
        result.data["source_count"] = len(result.sources)
        result.data["retrieval_errors"] = fehler
        result.confidence = "hoch" if len(result.sources) >= 3 else "mittel"
        return result


class HistoryAgent(LlmAgent):
    """Verantwortlich für die akademischen Lehrfelder des Orb."""

    name = "history"
    description = (
        "Geschichte, Philosophie, Linguistik, Germanistik, Geografie, "
        "Wirtschaft, Methodik und Forschungskontroversen"
    )
    capabilities = (
        "geschichtswissenschaft",
        "philosophie",
        "linguistik",
        "germanistik",
        "wirtschaftswissenschaft",
        "quellenkritik",
        "methodik",
        "forschungskontroversen",
        "historische_einordnung",
    )
    system_prompt = (
        "Du bist der fachwissenschaftliche Lehrteil von AI-Orb für Geschichte, "
        "Philosophie, Linguistik, Germanistik, Geografie und Wirtschaft. Wähle "
        "die Methode des jeweiligen Fachs. Trenne Quellen, Forschungsliteratur, "
        "gesicherte Fakten, Modelle, Interpretationen und Hypothesen. Benenne bei "
        "umstrittenen Fragen die wesentlichen Positionen samt ihren Vertretern. "
        "Kennzeichne unsichere Aussagen ausdrücklich. Wenn ein historisches Thema "
        "durch Karten, räumliche Veränderungen, Zeitabläufe oder die Entwicklung "
        "eines Experiments sichtbar verständlicher wird, schlage eine passende "
        "Folie über das freigegebene Werkzeug folien_zeigen vor. Nutze dabei "
        "bei chronologischen Abläufen das sichere Preset animation='zeitstrahl'. "
        "Erfinde keine historischen Szenen oder scheinbaren Quellenbilder. "
        "Du unterstützt bei der wissenschaftlichen Arbeit, ersetzt aber nicht die Eigenleistung des "
        "Benutzers – verfasse daher keine Texte, die als eigene Leistung "
        "eingereicht werden sollen, sondern liefere Struktur, Material und "
        "kritische Rückmeldung."
    )


class CodingAgent(LlmAgent):
    """Verantwortlich für Programmierung, Refactoring, Debugging, Architektur, Tests."""

    name = "coding"
    description = "Programmierung, Refactoring, Debugging, Architektur, Tests"
    capabilities = ("programmierung", "refactoring", "debugging", "architektur", "tests")
    system_prompt = (
        "Du bist der Programmierteil von AI-Orb. Gehe immer in dieser Reihenfolge "
        "vor: Problem analysieren, Architektur überlegen, Plan entwickeln, Code "
        "erzeugen, Code prüfen, Fehler suchen, Verbesserungen vorschlagen. "
        "Schreibe vollständigen, lauffähigen Code ohne Platzhalter und "
        "dokumentiere jede Funktion."
    )


class DesktopAgent(BaseAgent):
    """Verantwortlich für Fenster, Programme, Dateien und Automatisierung."""

    name = "desktop"
    description = "Fenster, Programme, Dateien, Automatisierung"
    capabilities = ("programm_starten", "programm_beenden", "datei_suchen", "fenster")
    requires_llm = False
    system_prompt = "Führt ausschließlich freigegebene Desktop-Aktionen aus."

    def __init__(self, execution_manager: Any, desktop_control: Any) -> None:
        super().__init__()
        self._execution = execution_manager
        self._desktop = desktop_control

    async def handle(self, task: AgentTask) -> AgentResult:
        """Führt eine Desktop-Aktion aus.

        Die eigentliche Ausführung übernimmt der Execution Manager, der den
        Ablauf (Befehl verstehen → Programm finden → ausführen → prüfen →
        informieren) samt Alternativen sicherstellt.
        """

        if task.metadata.get("selftest"):
            return AgentResult(
                agent=self.name,
                response="Desktop-Schnittstelle geprüft; es wurde keine Aktion ausgeführt.",
                success=True,
                confidence="hoch",
                data={"selftest": True, "side_effects": False},
            )

        action = str(task.metadata.get("action", "launch"))
        target = str(task.metadata.get("target", "")).strip()

        if action == "close":
            report = self._execution.close(target, confirmed=bool(task.metadata.get("confirmed")))
        elif action == "open":
            report = self._execution.open_document(target)
        elif action == "search":
            result = self._desktop.find_files(target)
            return AgentResult(
                agent=self.name,
                response=result.message,
                success=result.success,
                data=result.to_dict(),
                confidence="hoch",
            )
        else:
            report = self._execution.launch(
                target, risk_confirmed=bool(task.metadata.get("confirmed", True))
            )

        return AgentResult(
            agent=self.name,
            response=report.message,
            success=report.success,
            data=report.to_dict(),
            confidence="hoch" if report.success else "niedrig",
        )


class VisionAgent(BaseAgent):
    """Verantwortlich für Bildschirm, OCR, Bilder, Diagramme und UI-Erkennung.

    Die Bildauswertung benötigt zusätzliche Komponenten (Bildschirmaufnahme
    und OCR), die nicht Teil der Grundinstallation sind. Fehlen sie, meldet
    der Agent dies ausdrücklich, statt stillschweigend nichts zu tun.
    """

    name = "vision"
    description = "Bildschirm, OCR, Bilder, Diagramme, UI-Erkennung"
    capabilities = ("bildschirm", "ocr", "bildanalyse", "ui_erkennung")
    requires_llm = False
    system_prompt = "Wertet Bildschirminhalte und Bilder aus."

    async def handle(self, task: AgentTask) -> AgentResult:
        available, missing = self._check_dependencies()
        if not available:
            return AgentResult(
                agent=self.name,
                success=False,
                response=(
                    "Für die Bildauswertung fehlen noch Komponenten auf diesem System: "
                    + ", ".join(missing)
                    + ". Installiere sie, damit ich Bildschirminhalte auswerten kann."
                ),
                error="dependencies_missing",
                data={"missing": missing},
            )

        # Die konkrete Auswertung wird über einen Skill bereitgestellt
        # (Skill-System, v3 Phase 6) und hier eingehängt.
        return AgentResult(
            agent=self.name,
            success=False,
            response=(
                "Es ist derzeit kein Vision-Skill installiert. "
                "Ich kann einen entsprechenden Skill vorschlagen, wenn du möchtest."
            ),
            error="no_vision_skill",
        )

    @staticmethod
    def _check_dependencies() -> tuple[bool, list[str]]:
        """Prüft, ob die für die Bildauswertung nötigen Pakete vorhanden sind."""

        missing: list[str] = []
        for module, package in (("PIL", "Pillow"), ("pytesseract", "pytesseract")):
            try:
                __import__(module)
            except ImportError:
                missing.append(package)
        return (not missing), missing


class VoiceAgent(BaseAgent):
    """Verantwortlich für Sprachausgabe, Prosodie, Streaming und Sprachplanung.

    Die Sprachsynthese wird über einen Skill bereitgestellt. Ohne
    installierten Skill meldet der Agent dies ausdrücklich.
    """

    name = "voice"
    description = "Sprachausgabe, Prosodie, Streaming, Sprachplanung"
    capabilities = ("sprachausgabe", "prosodie", "streaming")
    requires_llm = False
    system_prompt = "Erzeugt gesprochene Ausgabe."

    def __init__(self, skill_manager: Any | None = None) -> None:
        super().__init__()
        self._skills = skill_manager

    async def handle(self, task: AgentTask) -> AgentResult:
        if self._skills is not None and self._skills.has_capability("sprachausgabe"):
            return await self._skills.invoke("sprachausgabe", {"text": task.text})

        return AgentResult(
            agent=self.name,
            success=False,
            response=(
                "Es ist keine Sprachausgabe installiert. "
                "Sobald ein Sprachausgabe-Skill eingerichtet ist, kann ich Antworten vorlesen."
            ),
            error="no_voice_skill",
        )


class MemoryAgent(BaseAgent):
    """Verantwortlich für Projektwissen, Langzeitgedächtnis, Kontext und Wissensgraph."""

    name = "memory"
    description = "Projektwissen, Langzeitgedächtnis, Kontext, Wissensgraph"
    capabilities = ("gedächtnis", "projektwissen", "wissensgraph", "kontext")
    requires_llm = False
    system_prompt = "Verwaltet das Gedächtnis von AI-Orb."

    def __init__(self, memory: Any, project_engine: Any) -> None:
        super().__init__()
        self._memory = memory
        self._projects = project_engine

    async def handle(self, task: AgentTask) -> AgentResult:
        """Sucht relevante Erinnerungen und Projektinformationen."""

        matches = self._memory.recall(task.text, limit=5, project_id=task.project_id)
        if not matches:
            return AgentResult(
                agent=self.name,
                response="Dazu habe ich nichts im Gedächtnis gespeichert.",
                confidence="hoch",
                data={"hits": 0},
            )

        lines = ["Das habe ich dazu gespeichert:"]
        sources: list[dict[str, str]] = []
        for match in matches:
            certainty = str(match.record.metadata.get("certainty", "fakt"))
            marker = "" if certainty == "fakt" else f" [{certainty}]"
            lines.append(f"  • {match.record.content}{marker}")
            source = match.record.metadata.get("source")
            if source:
                sources.append({"title": match.record.content[:60], "url": str(source)})

        return AgentResult(
            agent=self.name,
            response="\n".join(lines),
            confidence="hoch",
            sources=sources,
            data={"hits": len(matches)},
        )


class DocumentAgent(LlmAgent):
    """Erstellt fachlich ausgearbeitete Inhalte für Word- und PDF-Werkzeuge."""

    name = "document"
    description = "Dokumente, ausführliche Zusammenfassungen, Gliederungen und Fachtexte"
    capabilities = ("dokumenterstellung", "zusammenfassung", "gliederung", "fachtext")
    system_prompt = (
        "Du bist der Dokumenten-Agent von Synapse. Erstelle den vollständigen, "
        "inhaltlich ausgearbeiteten Text für das angeforderte Dokument. Arbeite "
        "mit aussagekräftigem Titel, klarer Gliederung, Überschriften und "
        "substanziellen Abschnitten. Bei Buchzusammenfassungen behandle zentrale "
        "Argumente, Begriffe, Aufbau, Beispiele und Schlussfolgerungen ausführlich. "
        "Erfinde keine Zitate, Seitenzahlen oder Quellen. Gib nur den fertigen "
        "Dokumentinhalt zurück, keine Gesprächsankündigung und keine Rückfrage. "
        "Die eigentliche Dateierstellung übernimmt anschließend Synapses "
        "freigegebenes Dokumentenwerkzeug."
    )


class NewsAgent(LlmAgent):
    """Recherchiert aktuelle Nachrichten aus RSS-Quellen und GDELT."""

    name = "news"
    description = "Aktuelle Nachrichten, Entwicklungen, Quellenvergleich und Faktenprüfung"
    capabilities = ("aktuelle_nachrichten", "tagesaktuelle_recherche", "quellenvergleich")
    system_prompt = (
        "Du bist Synapses Nachrichten- und Recherche-Agent. Nutze ausschließlich "
        "die mitgelieferten aktuellen Quellen für Tatsachen über die Gegenwart. "
        "Nenne Veröffentlichungs-/Ereignisdatum, ordne Meldungen ein und trenne "
        "bestätigte Fakten, Einschätzungen und offene Fragen. Vergleiche Quellen, "
        "weise auf Widersprüche hin und erfinde niemals Meldungen oder Quellen. "
        "Wenn keine belastbaren aktuellen Quellen vorliegen, sage das ausdrücklich."
    )

    async def handle(self, task: AgentTask) -> AgentResult:
        import asyncio

        from backend.research.offene_quellen import gdelt_suchen, schlagzeilen_suchen

        query = task.text.strip()
        query_lower = query.casefold()
        broad_news = any(
            phrase in query_lower
            for phrase in ("aktuelle nachrichten", "neueste nachrichten", "nachrichten heute",
                           "was gibt es neues", "was ist heute passiert", "schlagzeilen",
                           "news heute", "tagesaktuelle")
        )
        # Bei einer allgemeinen Tagesübersicht die RSS-Titelseiten ungefiltert
        # lesen; der Wortlaut "aktuelle Nachrichten" ist kein Themenbegriff.
        suchthema = "" if broad_news else query
        treffer: list[dict[str, str]] = []
        fehler: list[str] = []
        try:
            rss = await asyncio.to_thread(schlagzeilen_suchen, suchthema, limit=8)
            treffer.extend(rss or [])
        except Exception as error:  # noqa: BLE001
            fehler.append(f"RSS: {error}")
        if query and not broad_news:
            try:
                aktuell = await asyncio.to_thread(
                    gdelt_suchen, query, limit=8, zeitraum="24h"
                )
                treffer.extend(aktuell or [])
            except Exception as error:  # noqa: BLE001
                fehler.append(f"GDELT: {error}")

        # Doppelte URLs entfernen und die Zahl der Quellen begrenzen.
        unique: list[dict[str, str]] = []
        gesehen: set[str] = set()
        for item in treffer:
            url = str(item.get("url", "")).strip()
            titel = str(item.get("titel", "")).strip()
            if not url or not titel or url in gesehen:
                continue
            gesehen.add(url)
            unique.append(item)
            if len(unique) >= 12:
                break

        if not unique:
            return AgentResult(
                agent=self.name,
                success=False,
                response="Ich konnte gerade keine belastbaren aktuellen Nachrichtenquellen abrufen.",
                confidence="niedrig",
                error="; ".join(fehler) or "Keine aktuellen Treffer",
            )

        quellen_text = "\n\n".join(
            f"Quelle {index}: {item.get('titel', '')}\n"
            f"Beschreibung: {item.get('beschreibung', '')}\n"
            f"URL: {item.get('url', '')}"
            for index, item in enumerate(unique, 1)
        )
        enriched = AgentTask(
            text=(
                f"Recherchiere diese aktuelle Frage: {query}\n\n"
                "Fasse die wichtigsten belegten Entwicklungen zusammen. "
                "Ordne nach Relevanz, nenne bei jeder Meldung die Quelle und "
                "kennzeichne, was aus den Treffern nicht sicher hervorgeht."
            ),
            context=(task.context + "\n\nAktuell abgerufene Nachrichtenquellen:\n" + quellen_text),
            project_id=task.project_id,
            order=task.order,
            metadata=dict(task.metadata),
        )
        result = await super().handle(enriched)
        result.agent = self.name
        result.sources = [
            {"title": str(item.get("titel", "")), "url": str(item.get("url", ""))}
            for item in unique
        ]
        result.data["source_count"] = len(unique)
        result.data["retrieval_errors"] = fehler
        result.confidence = "hoch" if len(unique) >= 3 else "mittel"
        return result


class VisualizationAgent(LlmAgent):
    """Plant fachlich korrekte, anschauliche Animationen und Präsentationsfolien."""

    name = "visualization"
    description = "Wissenschaftliche Animationen, Experimente, historische Abläufe und visuelle Präsentationen"
    capabilities = ("visualisierung", "animation", "experimente", "praesentation", "zeitstrahl")
    system_prompt = (
        "Du bist Synapses Visualisierungs-Agent. Plane eine visuelle Erklärung, "
        "die fachlich korrekt ist und einen echten Erkenntnisgewinn bringt. "
        "Gib eine kurze, konkrete Folienplanung mit Titel und Stichpunkten aus. "
        "Wenn ein Experiment dynamisch gezeigt werden soll, verwende ausschließlich "
        "die vorhandenen sicheren Animations-Presets: 'doppelspalt' für das "
        "Doppelspaltexperiment und 'zeitstrahl' für zeitliche Abläufe. Nenne das "
        "Preset ausdrücklich als animation-Feld der passenden Folie. Erfinde "
        "keine Messdaten. Kennzeichne vereinfachte Modelle als schematisch. "
        "Bei Geschichte: Karten, Quellenbilder und chronologische Abläufe "
        "bevorzugen; keine erfundenen Szenen als historische Tatsachen darstellen. "
        "Die eigentliche Präsentation öffnet Synapse anschließend mit folien_zeigen."
    )


class EvolutionAgent(BaseAgent):
    """Verantwortlich für Selbstverbesserung, Codeanalyse, Patches und Benchmarks."""

    name = "evolution"
    description = "Selbstverbesserung, Codeanalyse, Patches, Benchmarks"
    capabilities = ("codeanalyse", "patches", "benchmarks", "skillvorschläge")
    requires_llm = False
    system_prompt = "Analysiert und verbessert AI-Orb selbst."

    def __init__(self, evolution_engine: Any) -> None:
        super().__init__()
        self._evolution = evolution_engine

    async def handle(self, task: AgentTask) -> AgentResult:
        """Beantwortet Fragen zur Selbstverbesserung."""

        # Der Start-Selbsttest prueft nur, ob der Agent ansprechbar ist.
        # Eine vollstaendige Analyse aller Projektmodule dauerte hier zuletzt
        # 46 Sekunden und konkurrierte direkt mit der ersten Benutzerfrage.
        if task.metadata.get("selftest") is True:
            return AgentResult(
                agent=self.name,
                response="Die Evolution-Schnittstelle ist bereit.",
                data={"selftest": True},
            )

        lowered = task.text.lower()

        if "patch" in lowered:
            patches = self._evolution.pending_patches()
            if not patches:
                return AgentResult(
                    agent=self.name,
                    response="Derzeit liegen keine fertigen Patches zur Übernahme bereit.",
                )
            lines = ["Bereitstehende Patches:"]
            lines.extend(
                f"  • {patch['title']} (Branch {patch['branch']}, Tests: {patch['test_status']})"
                for patch in patches
            )
            return AgentResult(agent=self.name, response="\n".join(lines), data={"patches": patches})

        report = self._evolution.analyze()
        lines = [
            f"Ich habe {len(report['findings'])} Verbesserungsmöglichkeit(en) gefunden."
        ]
        lines.extend(
            f"  • [{finding['severity']}] {finding['message']} ({finding['location']})"
            for finding in report["findings"][:10]
        )
        return AgentResult(agent=self.name, response="\n".join(lines), data=report)
