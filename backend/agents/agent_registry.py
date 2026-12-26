"""Agent Registry – Verzeichnis aller registrierten Agenten.

Neue Agenten (Mathematik, CAD, Musik, Video, Finanzen, medizinische
Information …) können jederzeit ergänzt werden. Jeder neue Agent muss
registriert und getestet werden, bevor er Aufgaben erhält.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

from backend.agents.base_agent import AgentTask, BaseAgent
from backend.system.logging_setup import get_logger

logger = get_logger(__name__)


class AgentRegistry:
    """Verwaltet alle bekannten Agenten."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}
        self._tested: set[str] = set()
        self._lock = threading.RLock()

    def register(self, agent: BaseAgent) -> None:
        """Nimmt einen Agenten in das Verzeichnis auf."""

        with self._lock:
            self._agents[agent.name] = agent
        logger.info("Agent registriert: %s (%s)", agent.name, agent.description)

    def unregister(self, name: str) -> bool:
        """Entfernt einen Agenten."""

        with self._lock:
            removed = self._agents.pop(name, None) is not None
            self._tested.discard(name)
        return removed

    def get(self, name: str) -> BaseAgent | None:
        """Gibt einen Agenten zurück."""

        with self._lock:
            return self._agents.get(name)

    def all(self) -> list[BaseAgent]:
        """Alle registrierten Agenten."""

        with self._lock:
            return list(self._agents.values())

    def names(self) -> list[str]:
        """Namen aller registrierten Agenten."""

        with self._lock:
            return sorted(self._agents)

    async def self_test(self, name: str) -> dict[str, Any]:
        """Prüft einen Agenten mit einer harmlosen Testaufgabe.

        Ein Agent gilt erst dann als einsatzbereit, wenn dieser Test
        durchgelaufen ist. Der Test verändert keinen Systemzustand.

        Returns:
            Ein Bericht über den Testlauf.
        """

        agent = self.get(name)
        if agent is None:
            return {"agent": name, "passed": False, "message": "Agent ist nicht registriert."}

        # LLM-Agenten pruefen den echten Modellzugriff, jedoch ausschliesslich
        # ueber Provider, die nachweislich kostenlos oder lokal sind.
        if callable(getattr(agent, "self_test", None)):
            timeout = float(getattr(agent, "self_test_timeout", 30.0))
            started = time.monotonic()
            try:
                probe = await asyncio.wait_for(agent.self_test(), timeout=timeout)
            except asyncio.TimeoutError:
                logger.warning("Selbsttest des Agenten '%s' nach %.1f s abgebrochen.", name, timeout)
                probe = {
                    "passed": False,
                    "message": f"Timeout nach {timeout:.0f} Sekunden.",
                    "timeout_seconds": timeout,
                }
            except Exception as error:  # noqa: BLE001 - ein Agent darf den Gesamtbericht nicht abbrechen.
                logger.exception("Selbsttest des Agenten '%s' fehlgeschlagen.", name)
                probe = {
                    "passed": False,
                    "message": f"{type(error).__name__}: {error}",
                }
            skipped = name == "email" and not bool(probe.get("configured"))
            passed = bool(probe.get("passed")) or skipped
            message = str(probe.get("message", "Modelltest ohne Meldung."))
            if skipped:
                message = (
                    "Übersprungen: Gmail ist optional und wurde nicht eingerichtet. "
                    "Alle anderen Synapse-Funktionen bleiben davon unberührt."
                )
            report = {
                "agent": name,
                "passed": passed,
                "skipped": skipped,
                "status": "skipped" if skipped else ("passed" if passed else "failed"),
                "message": message,
                "duration_seconds": round(time.monotonic() - started, 2),
            }
            for key in (
                "provider", "model", "sources", "content_chars",
                "configured", "authenticated", "topic_extraction",
                "source_systems", "retrieval_errors", "timeout_seconds",
            ):
                if probe.get(key) is not None:
                    report[key] = probe[key]
            preferred = str(getattr(agent, "bevorzugtes_modell", "") or "").strip()
            local = str(getattr(agent, "lokales_modell", "") or "").strip()
            if preferred:
                report["preferred_provider"] = preferred
            if local:
                report["local_provider"] = local
            if passed:
                with self._lock:
                    self._tested.add(name)
            return report
        elif agent.requires_llm:
            passed = bool(agent.system_prompt) and bool(agent.capabilities)
            message = (
                "Schnittstelle, Prompt und Fähigkeiten sind vorhanden; kein echter Modelltest verfügbar."
                if passed
                else "Prompt oder Fähigkeiten fehlen."
            )
        else:
            try:
                result = await asyncio.wait_for(
                    agent.run(AgentTask(text="selbsttest", metadata={"selftest": True})),
                    timeout=15.0,
                )
                passed = result.agent == agent.name and bool(result.success)
                message = (
                    str(result.response or "Der Agent hat den Test bestanden.")
                    if passed else str(result.response or result.error or "Der Agent ist nicht einsatzbereit.")
                )
            except Exception as error:  # noqa: BLE001
                logger.exception("Selbsttest des Agenten '%s' fehlgeschlagen.", name)
                passed = False
                message = f"{type(error).__name__}: {error}"

        if passed:
            with self._lock:
                self._tested.add(name)

        report = {"agent": name, "passed": passed, "message": message}
        if not agent.requires_llm and "result" in locals() and getattr(result, "data", None):
            report["details"] = {
                str(key): value
                for key, value in result.data.items()
                if isinstance(value, (str, int, float, bool)) or value is None
            }
        return report

    def restore_tested(self, reports: list[dict[str, Any]]) -> None:
        """Stellt die bereits für denselben Quellstand geprüften Agenten wieder her."""
        passed = {
            str(report.get("agent", ""))
            for report in (reports or [])
            if isinstance(report, dict) and report.get("passed") and report.get("agent")
        }
        with self._lock:
            self._tested.update(passed)

    def is_tested(self, name: str) -> bool:
        """Ob ein Agent den Selbsttest bestanden hat."""

        with self._lock:
            return name in self._tested

    def describe_all(self) -> list[dict[str, Any]]:
        """Beschreibt alle Agenten für die Transparenzansicht."""

        return [
            {**agent.describe(), "tested": self.is_tested(agent.name)} for agent in self.all()
        ]
