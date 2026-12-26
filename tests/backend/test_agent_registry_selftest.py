"""Ein Agent gilt nur dann als bestanden, wenn seine Funktion erfolgreich war."""

from __future__ import annotations

import asyncio

from backend.agents.agent_registry import AgentRegistry
from backend.agents.base_agent import AgentResult, AgentTask, BaseAgent


class _FailingAgent(BaseAgent):
    name = "failing_test_agent"
    requires_llm = False
    capabilities = ("test",)

    async def handle(self, task: AgentTask) -> AgentResult:
        return AgentResult(
            agent=self.name,
            success=False,
            error="Testverbindung nicht verfügbar",
        )


def test_fehlgeschlagener_agent_wird_nicht_als_bereit_markiert():
    registry = AgentRegistry()
    registry.register(_FailingAgent())

    report = asyncio.run(registry.self_test("failing_test_agent"))

    assert report["passed"] is False
    assert registry.is_tested("failing_test_agent") is False
    assert "Testverbindung nicht verfügbar" in report["message"]
