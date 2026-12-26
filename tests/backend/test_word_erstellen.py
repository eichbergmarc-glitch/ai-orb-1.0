"""Word-Dokumente sind echte, lesbare DOCX-Pakete."""

from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from backend.security.path_guard import PathDecision
from backend.tools.word_tools import CreateWordTool, _word_body_text_after_toc
from backend.orchestrator.orchestrator import _dokument_agent_inhalt_aus, _dokument_mindestlaenge, dokument_titel_aus, will_dokument_erstellen


class _Paths:
    def check_write(self, candidate):  # noqa: ANN001
        return PathDecision(True, Path(candidate).resolve())


class _Security:
    paths = _Paths()


def test_word_werkzeug_erzeugt_gueltige_docx(tmp_path):
    ziel = tmp_path / "bericht.docx"
    result = asyncio.run(
        CreateWordTool(_Security()).execute(
            {
                "titel": "Testbericht",
                "inhalt": "# Einleitung\n\nEin editierbarer Absatz.\n- Erster Punkt",
                "pfad": str(ziel),
            }
        )
    )
    assert result.ok, result.error
    assert zipfile.is_zipfile(ziel)
    with zipfile.ZipFile(ziel) as docx:
        xml = docx.read("word/document.xml")
        root = ET.fromstring(xml)
    text = "".join(node.text or "" for node in root.iter() if node.tag.endswith("}t"))
    haupttext = _word_body_text_after_toc(root)
    assert "Testbericht" in text
    assert "Ein editierbarer Absatz." in text
    assert "Erster Punkt" in text
    assert "Ein editierbarer Absatz." in haupttext
    assert "Erster Punkt" in haupttext
    assert len(haupttext) >= 30


def test_word_werkzeug_ueberschreibt_nicht_ohne_erlaubnis(tmp_path):
    ziel = tmp_path / "bericht.docx"
    ziel.write_bytes(b"bestehende datei")
    result = asyncio.run(
        CreateWordTool(_Security()).execute(
            {"titel": "Test", "inhalt": "Dies ist ein ausreichend langer Inhalt.", "pfad": str(ziel)}
        )
    )
    assert not result.ok
    assert ziel.read_bytes() == b"bestehende datei"


def test_schriftliche_buchzusammenfassung_wird_als_dokument_erkannt():
    auftrag = "Ich möchte eine schriftliche Zusammenfassung des Buches \"Oralität und Literalität\" von Walter Ong."
    assert will_dokument_erstellen(auftrag)
    assert _dokument_mindestlaenge(auftrag) == 4000
    assert "Oralität und Literalität" in dokument_titel_aus(auftrag)


def test_bitte_um_normale_zusammenfassung_bleibt_chatantwort():
    assert not will_dokument_erstellen("Fasse mir das Buch kurz zusammen.")


def test_dokumenten_agent_inhalt_bleibt_vollstaendig_markiert():
    original = (
        "Vorwort\n[AI-ORB-DOKUMENT-INHALT-BEGIN]\n"
        "# Hauptteil\n\nEin vollständiger Absatz mit Argumenten.\n"
        "[AI-ORB-DOKUMENT-INHALT-END]\nNachwort"
    )
    inhalt = _dokument_agent_inhalt_aus(original)
    assert inhalt.startswith("# Hauptteil")
    assert "Ein vollständiger Absatz mit Argumenten." in inhalt
    assert "Vorwort" not in inhalt
    assert "Nachwort" not in inhalt
