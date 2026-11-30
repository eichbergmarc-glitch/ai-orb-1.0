"""Tests fuer Forschungslauf, Stellen-Waechter und Hinweise (28.11.2026) - ohne Netz."""

from __future__ import annotations

import json

from backend.research import forschungslauf as fl
from backend.research import melden as md
from backend.research import stellenwaechter as sw

ARXIV = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
 <entry><id>http://arxiv.org/abs/2611.01234v1</id><published>2026-11-27T10:00:00Z</published>
  <title>Scaling   Laws for
  Tiny Models</title><summary>We study how small language models scale.</summary></entry>
</feed>"""


def test_arxiv_lesen():
    a = fl.arxiv_lesen(ARXIV)[0]
    assert a["id"] == "arxiv:2611.01234v1" and a["titel"] == "Scaling Laws for Tiny Models"
    assert a["url"].startswith("https://arxiv.org/abs/") and a["datum"] == "2026-11-27"
    assert "Vorabdruck" in a["einordnung"]


def test_europepmc_lesen():
    daten = {"resultList": {"result": [
        {"id": "123", "source": "MED", "title": "Tai Chi and balance.", "abstractText": "<h4>Ziel</h4>Text",
         "journalInfo": {"journal": {"title": "BMJ"}}, "firstPublicationDate": "2026-11-20"},
        {"id": "PPR9", "source": "PPR", "title": "Preprint X", "abstractText": "Y"},
    ]}}
    a, b = fl.europepmc_lesen(daten)
    assert a["einordnung"] == "Fachzeitschrift: BMJ" and a["titel"] == "Tai Chi and balance"
    assert a["abstract"] == "Ziel Text" and a["url"] == "https://europepmc.org/article/MED/123"
    assert "Vorabdruck" in b["einordnung"]


def test_openalex_lesen():
    daten = {"results": [{
        "id": "https://openalex.org/W1", "display_name": "Klima", "publication_date": "2026-11-01",
        "abstract_inverted_index": {"Welt": [1], "Die": [0], "erwaermt": [2]},
        "primary_location": {"landing_page_url": "https://doi.org/x", "source": {"type": "journal", "display_name": "Nature"}},
    }]}
    a = fl.openalex_lesen(daten)[0]
    assert a["abstract"] == "Die Welt erwaermt" and a["einordnung"] == "Fachzeitschrift: Nature"
    assert a["id"] == "openalex:W1"


def test_karten_ohne_modell(monkeypatch):
    import backend.knowledge.buchprojekt as bp

    monkeypatch.setattr(bp, "sprachmodell", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    karten = fl.karten_schreiben("KI", [{"titel": "T", "abstract": "A" * 300, "url": "https://x", "datum": "2026-11-27",
                                        "einordnung": "Vorabdruck"}])
    assert karten[0]["art"] == "forschung" and "Einordnung: Vorabdruck" in karten[0]["text"]
    assert "Gebiet: KI" in karten[0]["text"]


def test_karten_mit_modell(monkeypatch):
    import backend.knowledge.buchprojekt as bp

    antwort = json.dumps({"karten": [{"nr": 1, "titel": "Kleine Modelle skalieren", "erkenntnis": "Die Studie zeigt, dass kleine Sprachmodelle gleichmaessig besser werden."}]})
    monkeypatch.setattr(bp, "sprachmodell", lambda *a, **k: antwort)
    karten = fl.karten_schreiben("KI", [{"titel": "Scaling", "abstract": "x" * 300, "url": "https://x", "datum": "", "einordnung": "Vorabdruck", "nachricht": "1"}])
    assert karten[0]["titel"] == "Kleine Modelle skalieren" and karten[0]["art"] == "fachnachricht"


def test_interessen_wachsen(monkeypatch, tmp_path=None):
    import tempfile
    from pathlib import Path

    ordner = Path(tempfile.mkdtemp())
    monkeypatch.setattr(fl, "_ordner", lambda: ordner)
    monkeypatch.setattr(fl, "_config", lambda name, standard: [] if name == "gebiete" else standard)
    for _ in range(3):
        fl.frage_zaehlen("Schwarze Löcher")
    assert "schwarze löcher" in fl.stand_lesen()["dynamisch"]
    assert any(g["name"] == "schwarze löcher" for g in fl.gebiete())


def test_lauf_dedupliziert(monkeypatch):
    import tempfile
    from pathlib import Path

    ordner = Path(tempfile.mkdtemp())
    monkeypatch.setattr(fl, "_ordner", lambda: ordner)
    gemerkt = []

    class B:
        def merke(self, titel, text, **k):
            gemerkt.append(titel)
            return True

    import backend.knowledge.wissensbibliothek as wb

    monkeypatch.setattr(wb, "bibliothek", lambda: B())
    monkeypatch.setattr(fl, "karten_schreiben", lambda g, a: [{"titel": x["titel"], "text": "t", "url": x["url"], "art": "forschung"} for x in a])
    monkeypatch.setattr(fl, "_QUELLEN", {"arxiv": lambda b, n: [{"id": "a1", "titel": "Neu", "abstract": "x" * 250, "url": "https://a", "datum": "", "einordnung": ""}]})
    gebiet = {"name": "KI", "suche": "ai", "quellen": ["arxiv"]}
    stand: dict = {}
    assert len(fl.gebiet_lernen(gebiet, stand)) == 1
    assert fl.gebiet_lernen(gebiet, stand) == []
    assert gemerkt == ["Neu"]


WERTE = dict(sw.STANDARD)


def test_stelle_passt():
    assert sw.passt({"titel": "Lagermitarbeiter/in 100% - Bern", "url": "https://www.jobs.ch/de/stellenangebote/detail/1", "beschreibung": ""}, WERTE)
    assert sw.passt({"titel": "Staplerfahrer (m/w/d)", "url": "https://firma.ch/jobs", "beschreibung": "Langenthal, Pensum 100%"}, WERTE)
    assert sw.passt({"titel": "Call Center Agent Inbound 80%", "url": "https://www.jobup.ch/x", "beschreibung": "Biel"}, WERTE)
    # falscher Ort, kein passender Beruf, Lexikon
    assert not sw.passt({"titel": "Lagerist 100% Zürich", "url": "https://www.jobs.ch/x", "beschreibung": ""}, WERTE)
    assert not sw.passt({"titel": "Informatiker 100% Bern", "url": "https://www.jobs.ch/x", "beschreibung": ""}, WERTE)
    assert not sw.passt({"titel": "Lagerlogistik – Wikipedia", "url": "https://de.wikipedia.org/wiki/Lager", "beschreibung": "Bern"}, WERTE)


def test_anfragen_und_hinweis():
    fragen = sw.anfragen(WERTE)
    assert "Staplerfahrer Stelle Kanton Bern" in fragen
    assert "site:jobs.ch Lagerist Bern" in fragen
    assert "eine neue Stelle" in sw.hinweis_text([{"titel": "Lagerist Bern", "quelle": "jobs.ch", "url": "u"}])
    assert sw.hinweis_text([]) == ""


def test_neue_abgleichen(monkeypatch):
    import tempfile
    from pathlib import Path

    datei = Path(tempfile.mkdtemp()) / "stellen.json"
    monkeypatch.setattr(sw, "_pfad", lambda: datei)
    monkeypatch.setattr(sw, "_config", lambda: dict(sw.STANDARD))
    t = [{"titel": "Lagerist A", "url": "https://a", "text": "", "quelle": "a"}]
    assert len(sw.neue_abgleichen(t)) == 1
    assert sw.neue_abgleichen(t) == []
    assert len(sw.liste(nur_neue=True)) == 1
    sw.als_gezeigt(["https://a"])
    assert sw.liste(nur_neue=True) == []


def test_melden_ruhezeit_und_warteschlange(monkeypatch):
    gesendet = []
    monkeypatch.setattr(md, "_senden", lambda text: gesendet.append(text) or True)
    monkeypatch.setattr(md, "_warteschlange", [])
    assert md.ruhezeit(3) and not md.ruhezeit(12)
    monkeypatch.setattr(md, "ruhezeit", lambda stunde=None: True)
    md.melden("nachts")
    assert gesendet == [] and md._warteschlange == ["nachts"]
    monkeypatch.setattr(md, "ruhezeit", lambda stunde=None: False)
    assert md.offene_senden() == 1 and gesendet == ["nachts"]
