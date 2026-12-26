"""Kostenpflichtige Provider duerfen den kostenlosen Subagentenweg nicht erreichen."""

from types import SimpleNamespace

from backend.orchestrator.provider_manager import ProviderManager


def test_free_only_erkennt_lokale_und_explizit_kostenlose_modelle():
    manager = ProviderManager.__new__(ProviderManager)
    manager._providers = {
        "ollama": SimpleNamespace(is_local=True, model="qwen3:8b", settings={}),
        "openrouter_free": SimpleNamespace(
            is_local=False, model="qwen3-4b:free", settings={}
        ),
        "openrouter_paid": SimpleNamespace(
            is_local=False, model="gpt-4.1", settings={}
        ),
        "remote_ollama": SimpleNamespace(
            is_local=True, model="synapse:latest",
            settings={"base_url": "http://synapse-cloud:11434"},
        ),
        "unbekannt": SimpleNamespace(
            is_local=False, model="llama-3.1-8b-instant", settings={}
        ),
    }

    assert manager._is_free_provider("ollama")
    assert manager._is_free_provider("openrouter_free")
    assert not manager._is_free_provider("openrouter_paid")
    assert not manager._is_free_provider("remote_ollama")
    assert not manager._is_free_provider("unbekannt")
