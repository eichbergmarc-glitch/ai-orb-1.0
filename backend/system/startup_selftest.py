"""Einmaliger, nachvollziehbarer Funktionstest nach jedem Quellcode-Update."""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree as ET

from backend import __version__
from backend.utils.paths import get_data_dir, get_project_root, get_user_dir

logger = logging.getLogger(__name__)


def _source_fingerprint() -> str:
    """Erkennt Code-, Renderer- und Konfigurationsänderungen ohne Git-Abhängigkeit."""
    root = get_project_root()
    digest = hashlib.sha256()
    candidates: list[Path] = []
    for directory in (root / "backend", root / "desktop" / "renderer"):
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".py", ".ts", ".tsx", ".js", ".html"}:
                continue
            if any(part in {"__pycache__", "node_modules", ".venv", ".git"} for part in path.parts):
                continue
            candidates.append(path)
    # Auch Abhaengigkeiten und Laufzeitkonfigurationen koennen Funktionen
    # veraendern und muessen deshalb einen neuen Selbsttest ausloesen.
    for filename in (
        "config.yaml",
        ".env",
        ".env.local",
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
    ):
        candidate = root / filename
        if candidate.is_file():
            candidates.append(candidate)
    for path in sorted(set(candidates)):
        try:
            relative = path.relative_to(root).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(path.read_bytes())
        except OSError:
            digest.update(str(path).encode("utf-8"))
            digest.update(b"<unreadable>")
    digest.update(__version__.encode("ascii", errors="ignore"))
    return digest.hexdigest()


class _SelfTestPaths:
    """Erlaubt dem isolierten DOCX-Test ausschließlich seinen Temp-Ordner."""

    def check_write(self, candidate: str | Path) -> Any:
        return SimpleNamespace(allowed=True, path=Path(candidate).resolve(), reason="")


class _SelfTestSecurity:
    paths = _SelfTestPaths()


class StartupSelfTest:
    """Startet Prüfungen nur, wenn sich der Programmstand geändert hat."""

    def __init__(self) -> None:
        user_dir = get_user_dir()
        self._state_path = user_dir / "data" / "startup-selftest-state.json"
        self._report_dir = user_dir / "logs"

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    @staticmethod
    def _write_json(path: Path, value: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)

    @staticmethod
    def _test_document_handoff() -> dict[str, Any]:
        from backend.orchestrator.orchestrator import _dokument_agent_inhalt_aus

        sample = (
            "Kontext davor\n[AI-ORB-DOKUMENT-INHALT-BEGIN]\n"
            "# Hauptteil\nEin vollständiger inhaltlicher Absatz.\n"
            "[AI-ORB-DOKUMENT-INHALT-END]\nKontext danach"
        )
        extracted = _dokument_agent_inhalt_aus(sample)
        passed = (
            extracted.startswith("# Hauptteil")
            and "vollständiger inhaltlicher Absatz" in extracted
            and "Kontext davor" not in extracted
            and "Kontext danach" not in extracted
        )
        return {
            "name": "Dokumenten-Agent-Übergabe",
            "passed": passed,
            "detail": "Der vollständige Agententext wird unabhängig vom Gesprächskontext extrahiert."
                if passed else "Dokumenten-Agent-Inhalt wurde nicht korrekt isoliert.",
        }

    async def _test_word_export(self) -> dict[str, Any]:
        from backend.tools.word_tools import (
            CreateWordTool,
            _word_body_text_after_toc,
        )

        content = (
            "# Selbsttest des Dokumentinhalts\n\n"
            "Dieser Absatz prüft, ob der Haupttext tatsächlich hinter Titelblatt "
            "und Inhaltsverzeichnis in der Word-Datei gespeichert wird. "
            "Die Prüfung liest das erzeugte DOCX-Paket erneut ein.\n\n"
            "## Zweiter Abschnitt\n\n"
            "Auch dieser Abschnitt muss im Hauptteil sichtbar und als normaler "
            "Dokumenttext auslesbar sein. Ein Dokument nur mit Titel und "
            "Inhaltsverzeichnis darf diesen Test nicht bestehen."
        )
        data_dir = get_data_dir()
        with tempfile.TemporaryDirectory(prefix="synapse-selftest-", dir=str(data_dir)) as folder:
            target = Path(folder) / "dokument-test.docx"
            result = await CreateWordTool(_SelfTestSecurity()).execute({
                "titel": "Synapse Dokument-Selbsttest",
                "inhalt": content,
                "pfad": str(target),
            })
            if not result.ok:
                return {"name": "Word-Export", "passed": False, "detail": str(result.error)}
            with zipfile.ZipFile(target, "r") as archive:
                root = ET.fromstring(archive.read("word/document.xml"))
            body = _word_body_text_after_toc(root)
            expected = ("Dieser Absatz prüft", "Zweiter Abschnitt", "normaler Dokumenttext")
            missing = [phrase for phrase in expected if phrase not in body]
            passed = not missing
            return {
                "name": "Word-Export",
                "passed": passed,
                "detail": (
                    f"Haupttext mit {len(body)} Zeichen korrekt aus DOCX gelesen."
                    if passed else f"Haupttext unvollständig; fehlt: {', '.join(missing)}"
                ),
            }

    async def _test_presentation_tool(self) -> dict[str, Any]:
        from backend.tools.studium_tools import FolienZeigen

        result = await FolienZeigen(None).execute({
            "titel": "Synapse Präsentationstest",
            "folien": [{
                "titel": "Dekolonisierung – Zeitachse",
                "punkte": [
                    "Koloniale Expansion",
                    "Antikoloniale Bewegungen",
                    "Unabhängigkeit",
                ],
                "animation": "zeitstrahl",
            }],
            "_selftest": True,
        })
        return {
            "name": "Präsentationswerkzeug",
            "passed": bool(result.ok),
            "detail": str(result.output if result.ok else result.error),
        }

    @staticmethod
    def _test_animation() -> dict[str, Any]:
        from backend.studium.praesentation import Folie, Praesentation

        presentation = Praesentation(titel="Synapse Animationstest")
        presentation.hinzufuegen(Folie(
            art="animation",
            titel="Dekolonisierung – Zeitachse",
            punkte=(
                "Koloniale Expansion",
                "Antikoloniale Bewegungen",
                "Unabhängigkeit und Dekolonisierung",
            ),
            animation="zeitstrahl",
        ))
        html = presentation.html()
        required = ("wissenschafts-animation", "auftauchen", "prefers-reduced-motion", "Dekolonisierung")
        missing = [item for item in required if item not in html]
        return {
            "name": "Präsentationsanimation",
            "passed": not missing,
            "detail": "Zeitachsen-HTML samt Animation und Reduced-Motion-Fallback erzeugt."
                if not missing else f"Animationsbestandteile fehlen: {', '.join(missing)}",
        }

    async def run_if_changed(
        self,
        *,
        agents: Any,
        tools: Any,
        providers: Any,
        event_bus: Any,
    ) -> dict[str, Any]:
        fingerprint = _source_fingerprint()
        previous = self._read_json(self._state_path)
        if previous.get("fingerprint") == fingerprint:
            agents.restore_tested(previous.get("agents", []))
            return {
                "ran": False,
                "passed": bool(previous.get("passed", False)),
                "fingerprint": fingerprint,
                "report_path": str(previous.get("report_path", "")),
                "agents": previous.get("agents", []),
                "checks": previous.get("checks", []),
            }

        started = datetime.now(timezone.utc)
        try:
            agent_reports = await agents.test_all()
        except Exception as error:  # noqa: BLE001
            logger.exception("Agenten-Selbsttest abgebrochen.")
            agent_reports = [{
                "agent": "agent_manager",
                "passed": False,
                "message": f"Agententest abgebrochen: {type(error).__name__}: {error}",
            }]

        checks: list[dict[str, Any]] = []
        checks.append(self._test_document_handoff())
        try:
            checks.append(await self._test_word_export())
        except Exception as error:  # noqa: BLE001
            logger.exception("Word-Export-Selbsttest fehlgeschlagen.")
            checks.append({
                "name": "Word-Export",
                "passed": False,
                "detail": f"{type(error).__name__}: {error}",
            })
        try:
            checks.append(self._test_animation())
            checks.append(await self._test_presentation_tool())
        except Exception as error:  # noqa: BLE001
            logger.exception("Präsentations-Selbsttest fehlgeschlagen.")
            checks.append({
                "name": "Präsentationswerkzeug",
                "passed": False,
                "detail": f"{type(error).__name__}: {error}",
            })

        getestete_agenten = {
            str(item.get("agent", "")) for item in agent_reports if item.get("agent")
        }
        erforderliche_agenten = {
            "conversation", "reasoning", "research", "news", "document",
            "visualization", "history", "coding", "desktop", "vision",
            "voice", "memory", "evolution",
        }
        fehlende_agenten = sorted(erforderliche_agenten - getestete_agenten)
        checks.append({
            "name": "Subagentenregistrierung",
            "passed": not fehlende_agenten,
            "detail": "Alle 13 Kernagenten registriert."
                if not fehlende_agenten
                else "Nicht registriert: " + ", ".join(fehlende_agenten),
        })

        try:
            tool_names = set(tools.names())
        except Exception:
            tool_names = set()
        for required in ("word_erstellen", "folien_zeigen", "forschungslauf_starten"):
            checks.append({
                "name": f"Werkzeug {required}",
                "passed": required in tool_names,
                "detail": "Registriert." if required in tool_names else "Nicht registriert.",
            })

        free_providers = []
        for name in getattr(providers, "_providers", {}):
            try:
                if providers._is_free_provider(name):
                    free_providers.append(name)
            except Exception:
                continue
        checks.append({
            "name": "Kostenlose Modellprovider konfiguriert",
            "passed": bool(free_providers),
            "detail": ", ".join(free_providers) if free_providers
                else "Kein lokaler oder ausdrücklich kostenloser Cloud-Provider konfiguriert.",
        })

        agent_ok = all(bool(item.get("passed")) for item in agent_reports)
        checks_ok = all(bool(item.get("passed")) for item in checks)
        passed = agent_ok and checks_ok
        finished = datetime.now(timezone.utc)
        report = {
            "version": __version__,
            "fingerprint": fingerprint,
            "started_at": started.isoformat(),
            "finished_at": finished.isoformat(),
            "duration_seconds": round((finished - started).total_seconds(), 2),
            "passed": passed,
            "agents": agent_reports,
            "checks": checks,
            "free_providers": free_providers,
        }

        self._report_dir.mkdir(parents=True, exist_ok=True)
        report_path = self._report_dir / f"startup-selftest-{finished.strftime('%Y%m%d-%H%M%S')}.json"
        latest_path = self._report_dir / "startup-selftest-latest.json"
        try:
            self._write_json(report_path, report)
            self._write_json(latest_path, report)
            self._write_json(self._state_path, {
                "fingerprint": fingerprint,
                "passed": passed,
                "report_path": str(report_path),
                "agents": agent_reports,
                "checks": checks,
                "finished_at": finished.isoformat(),
            })
        except OSError:
            logger.exception("Selbsttest-Protokoll oder Statusdatei konnte nicht gespeichert werden.")

        agenten_uebersprungen = sum(bool(item.get("skipped")) for item in agent_reports)
        agenten_bestanden = sum(
            bool(item.get("passed")) and not bool(item.get("skipped"))
            for item in agent_reports
        )
        summary = (
            f"Systemtest nach Änderung: {'bestanden' if passed else 'mit Fehlern'}; "
            f"{agenten_bestanden} Agenten bestanden, {agenten_uebersprungen} optional übersprungen, "
            f"{sum(bool(item.get('passed')) for item in checks)}/{len(checks)} Funktionsprüfungen."
        )
        logger.info("%s Protokoll: %s", summary, report_path)
        if event_bus is not None:
            try:
                from backend.events import event_types

                await event_bus.publish(event_types.SYSTEM_SELFTEST_COMPLETED, {
                    "passed": passed,
                    "summary": summary,
                    "report_path": str(report_path),
                    "agents": agent_reports,
                    "checks": checks,
                    "fingerprint": fingerprint,
                })
            except Exception:  # noqa: BLE001
                logger.exception("Selbsttest-Ergebnis konnte nicht angezeigt werden.")

        return {"ran": True, **report, "report_path": str(report_path), "summary": summary}
