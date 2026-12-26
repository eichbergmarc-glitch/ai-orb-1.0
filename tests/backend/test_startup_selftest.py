"""Regressionstests fuer den einmaligen Start-Selbsttest."""

from __future__ import annotations

import asyncio

from backend.system.startup_selftest import StartupSelfTest, _source_fingerprint


def test_quellfingerabdruck_bleibt_bei_unveraendertem_code_stabil():
    assert _source_fingerprint() == _source_fingerprint()


def test_zeitachsen_animation_wird_tatsaechlich_gerendert():
    result = StartupSelfTest._test_animation()
    assert result["passed"], result["detail"]


def test_praesentationswerkzeug_erzeugt_zeitachsenfolie_ohne_fenster_zu_oeffnen():
    result = asyncio.run(StartupSelfTest()._test_presentation_tool())
    assert result["passed"], result["detail"]
